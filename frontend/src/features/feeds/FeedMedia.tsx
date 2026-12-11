import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import type { FrameSource } from './useFrameSampler'

interface Props {
  kind: 'video' | 'image' | null
  src: string | null
  stream: MediaStream | null
  /** Reports the element frames are sampled from. */
  onElement: (el: FrameSource | null) => void
  onError: () => void
  /** Start playing as soon as the media loads. Bundled footage waits for the viewer to press play. */
  autoPlay?: boolean
  /** True while the video is actually playing (not paused, not ended, not buffering at the start). */
  onPlayingChange?: (playing: boolean) => void
  poster?: string
  children?: ReactNode
}

/** Media stage sized to the media's own aspect ratio, so normalized overlay coordinates map 1:1 onto it. */
export default function FeedMedia({ kind, src, stream, onElement, onError, autoPlay = true, onPlayingChange, poster, children }: Props) {
  const [ratio, setRatio] = useState(16 / 9)
  const video = useRef<HTMLVideoElement | null>(null)

  useEffect(() => {
    if (video.current) video.current.srcObject = stream
  }, [stream, kind])

  useEffect(() => () => onElement(null), [onElement])

  const stageStyle = { aspectRatio: String(ratio), width: `min(100%, ${(62 * ratio).toFixed(2)}vh)` }
  const setSize = (w: number, h: number) => {
    if (w > 0 && h > 0) setRatio(w / h)
  }

  return (
    <div className="feed-stage" style={stageStyle} data-testid="feed-stage">
      {kind === 'video' && (
        <video
          key={src ?? 'stream'}
          ref={(el) => {
            video.current = el
            if (el && stream) el.srcObject = stream
            onElement(el)
          }}
          className="feed-media"
          src={src ?? undefined}
          crossOrigin="anonymous"
          data-testid="feed-video"
          autoPlay={autoPlay}
          poster={poster}
          muted
          loop={!stream}
          playsInline
          controls={!stream}
          onLoadedMetadata={(e) => setSize(e.currentTarget.videoWidth, e.currentTarget.videoHeight)}
          onPlaying={() => onPlayingChange?.(true)}
          onPause={() => onPlayingChange?.(false)}
          onEnded={() => onPlayingChange?.(false)}
          onError={onError}
        />
      )}
      {kind === 'image' && src && (
        <img
          key={src}
          ref={onElement}
          className="feed-media"
          src={src}
          crossOrigin="anonymous"
          alt="Aerial frame under analysis"
          onLoad={(e) => setSize(e.currentTarget.naturalWidth, e.currentTarget.naturalHeight)}
          onError={onError}
        />
      )}
      {!kind && <div className="feed-empty">Select an aerial source, upload a file, or start a capture</div>}
      {children}
    </div>
  )
}
