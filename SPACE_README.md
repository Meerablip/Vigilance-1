---
title: Vigilance
sdk: docker
app_port: 7860
pinned: false
license: agpl-3.0
---

# Vigilance

Single-origin Docker Space: a FastAPI backend with an ONNX Runtime aerial-object detector (Vigil,
YOLO11s fine-tuned on VisDrone) serving the built React console on port `7860`.

The model weights are not part of this Space. The backend downloads `best.onnx` (and an optional
`manifest.json` carrying the isotonic calibration curve) from the Hugging Face model repo named by
`HF_MODEL_REPO` at the revision named by `HF_MODEL_REVISION`, then refuses to serve it unless its
SHA-256 equals `VIGIL_ONNX_SHA256`.

## Required Space secrets

Set these under **Settings -> Variables and secrets**. Nothing secret is stored in this repository.

| Name | Purpose |
| --- | --- |
| `DATABASE_URL` | PostgreSQL connection URL (Neon). SQLite is only allowed locally via `ALLOW_SQLITE_FALLBACK=1`. |
| `JWT_SECRET_KEY` | Signing key for access tokens. Required outside `VIGILANCE_ENV=dev`. |
| `HF_MODEL_REPO` | Model repo to download from, e.g. `<namespace>/Vigil`. |
| `HF_MODEL_REVISION` | Pinned commit SHA (or tag) of the model repo. Prefer a commit SHA over `main`. |
| `VIGIL_ONNX_SHA256` | Expected SHA-256 of `best.onnx`; a mismatch is a hard error. |

Set `VIGILANCE_ENV=prod` as a Space variable so the JWT key is mandatory.

## Verify a deployment

```bash
python scripts/smoke_space.py --base-url https://<owner>-vigilance.hf.space
```

Checks `/`, `/api/health`, `/api/model` and a real `POST /api/cv/detect`, and exits non-zero on any failure.

## Scope

The detector was trained and evaluated on aerial (drone-view) imagery only. Results on ground-level,
thermal or night-vision footage are not validated. Evaluation numbers are rendered from the project's
`ml/reports/*.json`, not stated here.

Ultralytics YOLO11 code and weights are AGPL-3.0 unless a separate Ultralytics enterprise license applies.
