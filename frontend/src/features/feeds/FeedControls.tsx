import { useRef } from 'react'
import { AERIAL_SOURCES } from './aerialSources'
import type { FeedSource, SourceMode } from './useFeedSource'

const MODE_LABEL: Record<SourceMode, string> = {
  hf: 'HF AERIAL',
  file: 'UPLOAD',
  camera: 'CAMERA',
  screen: 'SCREEN'
}

interface Props {
  source: FeedSource
  modes?: readonly SourceMode[]
  showAuto?: boolean
  confThreshold: number
  onConfThreshold: (value: number) => void
  auto: boolean
  onAuto: (value: boolean) => void
  busy: boolean
  canDetect: boolean
  onDetect: () => void
}

export default function FeedControls({
  source,
  modes = ['hf', 'file', 'camera', 'screen'],
  showAuto = true,
  confThreshold,
  onConfThreshold,
  auto,
  onAuto,
  busy,
  canDetect,
  onDetect
}: Props) {
  const picker = useRef<HTMLInputElement>(null)

  return (
    <div className="toolbar" data-testid="feed-controls">
      <div className="row" role="group" aria-label="Feed source">
        {modes.map((m) => (
          <button
            key={m}
            type="button"
            className={`btn btn--sm${source.mode === m ? ' btn--active' : ''}`}
            aria-pressed={source.mode === m}
            onClick={() => (m === 'file' ? picker.current?.click() : source.setMode(m))}
          >
            {MODE_LABEL[m]}
          </button>
        ))}
        <input
          ref={picker}
          type="file"
          accept="image/*,video/mp4,video/webm"
          className="sr-only"
          aria-label="Upload aerial image or video"
          data-testid="feed-file-input"
          onChange={(e) => {
            const picked = e.target.files?.[0]
            if (picked) source.selectFile(picked)
            e.target.value = ''
          }}
        />
      </div>
      {source.mode === 'hf' && (
        <label className="field">
          <span>Footage</span>
          <select className="select" value={source.hfId} onChange={(e) => source.selectHf(e.target.value)}>
            {AERIAL_SOURCES.map((s) => (
              <option key={s.id} value={s.id}>
                {s.label}
              </option>
            ))}
          </select>
        </label>
      )}
      <label className="field">
        <span>Conf threshold {confThreshold.toFixed(2)}</span>
        <input
          type="range"
          min={0}
          max={1}
          step={0.01}
          value={confThreshold}
          onChange={(e) => onConfThreshold(Number(e.target.value))}
        />
      </label>
      <button type="button" className="btn btn--primary" disabled={!canDetect || busy} onClick={onDetect}>
        {busy ? 'DETECTING' : 'DETECT NOW'}
      </button>
      {showAuto && (
        <button
          type="button"
          className={`btn${auto ? ' btn--active' : ''}`}
          aria-pressed={auto}
          disabled={!canDetect}
          onClick={() => onAuto(!auto)}
        >
          AUTO {auto ? 'ON' : 'OFF'}
        </button>
      )}
    </div>
  )
}
