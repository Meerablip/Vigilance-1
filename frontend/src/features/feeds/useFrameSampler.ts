import { useCallback } from 'react'

export type FrameSource = HTMLVideoElement | HTMLImageElement | MediaStream

export interface SampleOptions {
  /** Longest side of the captured frame in px; the model input is 960 so more is wasted upload. */
  maxSide?: number
  quality?: number
}

export class FrameCaptureError extends Error {
  constructor(message: string) {
    super(message)
    this.name = 'FrameCaptureError'
  }
}

const streamVideos = new WeakMap<MediaStream, HTMLVideoElement>()

async function videoForStream(stream: MediaStream): Promise<HTMLVideoElement> {
  let video = streamVideos.get(stream)
  if (!video) {
    video = document.createElement('video')
    video.muted = true
    video.playsInline = true
    video.srcObject = stream
    streamVideos.set(stream, video)
    await video.play().catch(() => undefined)
  }
  if (video.readyState < 2) {
    const v = video
    await new Promise<void>((resolve, reject) => {
      const timer = setTimeout(() => reject(new FrameCaptureError('Stream produced no frames')), 5000)
      v.addEventListener(
        'loadeddata',
        () => {
          clearTimeout(timer)
          resolve()
        },
        { once: true }
      )
    })
  }
  return video
}

export function sourceSize(el: HTMLVideoElement | HTMLImageElement): { w: number; h: number } | null {
  if (typeof HTMLVideoElement !== 'undefined' && el instanceof HTMLVideoElement) {
    return el.readyState >= 2 && el.videoWidth > 0 ? { w: el.videoWidth, h: el.videoHeight } : null
  }
  const img = el as HTMLImageElement
  return img.complete && img.naturalWidth > 0 ? { w: img.naturalWidth, h: img.naturalHeight } : null
}

export function isFrameReady(source: FrameSource | null): boolean {
  if (!source) return false
  if (typeof MediaStream !== 'undefined' && source instanceof MediaStream) return source.active
  return sourceSize(source as HTMLVideoElement | HTMLImageElement) !== null
}

/** Draws the current frame of a video, image or MediaStream onto an offscreen canvas and encodes it as JPEG. */
export async function captureFrame(source: FrameSource, options: SampleOptions = {}): Promise<Blob> {
  const { maxSide = 1280, quality = 0.85 } = options
  const el = typeof MediaStream !== 'undefined' && source instanceof MediaStream ? await videoForStream(source) : source
  const size = sourceSize(el as HTMLVideoElement | HTMLImageElement)
  if (!size) throw new FrameCaptureError('Source has no decoded frame yet')
  const scale = Math.min(1, maxSide / Math.max(size.w, size.h))
  const w = Math.max(1, Math.round(size.w * scale))
  const h = Math.max(1, Math.round(size.h * scale))
  try {
    if (typeof OffscreenCanvas !== 'undefined') {
      const canvas = new OffscreenCanvas(w, h)
      const ctx = canvas.getContext('2d')
      if (!ctx) throw new FrameCaptureError('2D canvas is unavailable')
      ctx.drawImage(el as CanvasImageSource, 0, 0, w, h)
      return await canvas.convertToBlob({ type: 'image/jpeg', quality })
    }
    const canvas = document.createElement('canvas')
    canvas.width = w
    canvas.height = h
    const ctx = canvas.getContext('2d')
    if (!ctx) throw new FrameCaptureError('2D canvas is unavailable')
    ctx.drawImage(el as CanvasImageSource, 0, 0, w, h)
    return await new Promise<Blob>((resolve, reject) => {
      canvas.toBlob(
        (blob) => (blob ? resolve(blob) : reject(new FrameCaptureError('Canvas produced no JPEG'))),
        'image/jpeg',
        quality
      )
    })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'SecurityError') {
      throw new FrameCaptureError('Frame capture blocked: source is cross-origin without CORS headers')
    }
    throw error
  }
}

/** Returns a stable `capture()` that yields a JPEG Blob, or null while the source has no frame. */
export function useFrameSampler(getSource: () => FrameSource | null, options: SampleOptions = {}) {
  const { maxSide, quality } = options
  return useCallback(async (): Promise<Blob | null> => {
    const source = getSource()
    if (!source || !isFrameReady(source)) return null
    return captureFrame(source, { maxSide, quality })
  }, [getSource, maxSide, quality])
}
