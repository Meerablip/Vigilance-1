"""Acoustic agent: pretrained Audio Spectrogram Transformer (AudioSet, 527 classes) run through ONNX Runtime.

Model: onnx-community/ast-finetuned-audioset-10-10-0.4593-ONNX (int8), pinned revision. Not trained here.
Features replicate transformers' ASTFeatureExtractor: Kaldi fbank (htk_compat, hanning, 128 mel bins,
25 ms / 10 ms, no dither, no energy), padded to 1024 frames, normalised (x - mean) / (2 * std).
"""
import io
import json
import threading
import time
import wave
from typing import Any, Dict, List, Optional

import numpy as np

REPO = "onnx-community/ast-finetuned-audioset-10-10-0.4593-ONNX"
REVISION = "2fe67046c486b8b8bc90a7b469239b2dec822f72"
FILENAME = "onnx/model_quantized.onnx"
SR = 16000
N_MELS = 128
MAX_FRAMES = 1024
MEAN, STD = -4.2677393, 4.5689974
MAX_AUDIO_BYTES = 8 * 1024 * 1024

# AudioSet label -> perimeter category and how much it suggests a threat (0..1).
CATEGORIES = [
    ("weapon", 0.95, ("gunshot", "gunfire", "explosion", "machine gun", "artillery", "burst, pop")),
    ("aircraft", 0.75, ("helicopter", "aircraft", "airplane", "drone", "propeller", "jet engine")),
    ("vehicle", 0.6, ("vehicle", "engine", "car", "truck", "motorcycle", "motor", "idling", "accelerating", "traffic")),
    ("person", 0.65, ("walk, footsteps", "footsteps", "run", "shuffle", "speech", "shout", "yell", "whispering", "crowd")),
    ("tools", 0.55, ("chainsaw", "drill", "sawing", "hammer", "power tool", "cutting")),
    ("wildlife", 0.1, ("dog", "bark", "bird", "animal", "insect", "cattle", "livestock", "howl")),
    ("weather", 0.05, ("rain", "wind", "thunder", "water", "stream")),
]


class AudioError(ValueError):
    pass


def decode_wav(data: bytes) -> np.ndarray:
    """PCM WAV bytes -> mono float32 in [-1, 1] at 16 kHz (linear-interpolation resample)."""
    if not data or len(data) > MAX_AUDIO_BYTES:
        raise AudioError("audio must be a non-empty WAV under 8 MB")
    try:
        with wave.open(io.BytesIO(data)) as w:
            ch, width, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
            raw = w.readframes(n)
    except (wave.Error, EOFError) as exc:
        raise AudioError(f"not a PCM WAV file: {exc}")
    if width == 1:
        x = (np.frombuffer(raw, np.uint8).astype(np.float32) - 128.0) / 128.0
    elif width == 2:
        x = np.frombuffer(raw, "<i2").astype(np.float32) / 32768.0
    elif width == 4:
        x = np.frombuffer(raw, "<i4").astype(np.float32) / 2147483648.0
    else:
        raise AudioError(f"unsupported sample width {width}")
    x = x.reshape(-1, ch).mean(axis=1)
    if rate != SR:
        t_out = np.arange(int(len(x) * SR / rate)) / SR
        x = np.interp(t_out, np.arange(len(x)) / rate, x).astype(np.float32)
    if len(x) < 400:
        raise AudioError("audio is shorter than one 25 ms frame")
    return x


def _mel(f):
    return 1127.0 * np.log(1.0 + np.asarray(f) / 700.0)


def _mel_banks(n_fft: int = 512, low: float = 20.0, high: float = SR / 2) -> np.ndarray:
    n_bins = n_fft // 2
    mel_low, mel_high = _mel(low), _mel(high)
    delta = (mel_high - mel_low) / (N_MELS + 1)
    bin_mel = _mel(np.arange(n_bins) * SR / n_fft)
    b = np.arange(N_MELS)[:, None]
    left, center, right = mel_low + b * delta, mel_low + (b + 1) * delta, mel_low + (b + 2) * delta
    up = (bin_mel - left) / (center - left)
    down = (right - bin_mel) / (right - center)
    banks = np.maximum(0.0, np.minimum(up, down))
    return np.pad(banks, ((0, 0), (0, 1)))  # Kaldi pads the Nyquist bin with zero weight


_BANKS = _mel_banks()


def fbank(x: np.ndarray) -> np.ndarray:
    """Kaldi-compatible log-mel filterbank, shape (frames, 128)."""
    flen, shift, n_fft = 400, 160, 512
    n_frames = 1 + (len(x) - flen) // shift
    idx = np.arange(flen)[None, :] + shift * np.arange(n_frames)[:, None]
    frames = x[idx].astype(np.float64)
    frames -= frames.mean(axis=1, keepdims=True)
    frames = np.concatenate([frames[:, :1] * (1 - 0.97), frames[:, 1:] - 0.97 * frames[:, :-1]], axis=1)
    frames *= np.hanning(flen)
    power = np.abs(np.fft.rfft(frames, n=n_fft)) ** 2
    mel = power @ _BANKS.T
    return np.log(np.maximum(mel, np.finfo(np.float32).eps)).astype(np.float32)


def features(x: np.ndarray) -> np.ndarray:
    fb = fbank(x)[:MAX_FRAMES]
    if fb.shape[0] < MAX_FRAMES:
        fb = np.pad(fb, ((0, MAX_FRAMES - fb.shape[0]), (0, 0)))
    return ((fb - MEAN) / (STD * 2))[None].astype(np.float32)


def categorize(label: str):
    low = label.lower()
    for name, weight, keys in CATEGORIES:
        if any(k in low for k in keys):
            return name, weight
    return "other", 0.2


class AcousticAgent:
    def __init__(self):
        self._lock = threading.Lock()
        self._session = None
        self._labels: Optional[Dict[int, str]] = None
        self._input = None

    def _ensure(self):
        if self._session is not None:
            return
        with self._lock:
            if self._session is not None:
                return
            import onnxruntime as ort
            from huggingface_hub import hf_hub_download

            path = hf_hub_download(REPO, FILENAME, revision=REVISION)
            cfg = json.load(open(hf_hub_download(REPO, "config.json", revision=REVISION)))
            self._labels = {int(k): v for k, v in cfg["id2label"].items()}
            sess = ort.InferenceSession(path, providers=["CPUExecutionProvider"])
            self._input = sess.get_inputs()[0].name
            self._session = sess

    def classify(self, wav_bytes: bytes, top_k: int = 5) -> Dict[str, Any]:
        x = decode_wav(wav_bytes)
        self._ensure()
        t0 = time.perf_counter()
        logits = self._session.run(None, {self._input: features(x)})[0][0]
        ms = (time.perf_counter() - t0) * 1000
        probs = 1.0 / (1.0 + np.exp(-logits))
        order = np.argsort(-probs)[:top_k]
        top: List[Dict[str, Any]] = []
        for i in order:
            cat, weight = categorize(self._labels[int(i)])
            top.append({"label": self._labels[int(i)], "prob": round(float(probs[i]), 4), "category": cat, "threat_weight": weight})
        lead = next((t for t in top if t["category"] not in ("other",)), top[0])
        score = float(min(1.0, lead["prob"] * 1.6)) * lead["threat_weight"]
        return {
            "model": {"repo": REPO, "revision": REVISION[:8], "file": FILENAME},
            "duration_s": round(len(x) / SR, 2),
            "inference_ms": round(ms, 1),
            "top": top,
            "category": lead["category"],
            "label": lead["label"],
            "confidence": lead["prob"],
            "threat_score": round(score, 3),
            "present": lead["category"] not in ("wildlife", "weather", "other") and lead["prob"] >= 0.15,
        }


agent = AcousticAgent()
