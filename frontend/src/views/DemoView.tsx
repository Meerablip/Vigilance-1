import { useState } from 'react'
import { ViewHeader } from '../components/ui'
import LiveRunner from '../features/demo/LiveRunner'
import RecordedWalkthrough from '../features/demo/RecordedWalkthrough'

type Mode = 'recorded' | 'live'

const MODES: ReadonlyArray<{ id: Mode; label: string }> = [
  { id: 'recorded', label: 'Recorded walkthrough' },
  { id: 'live', label: 'Live aerial runner' }
]

/** Two clearly separated modes: a saved run replayed offline (RECORDED) and real detections on the live Space (LIVE). */
export default function DemoView() {
  const [mode, setMode] = useState<Mode>('recorded')

  return (
    <div className="view" data-testid="demo-view" data-mode={mode}>
      <ViewHeader
        page="demo"
        actions={
          <div className="row" role="group" aria-label="Demo mode">
            {MODES.map((m) => (
              <button
                key={m.id}
                type="button"
                className={`btn btn--sm${mode === m.id ? ' btn--active' : ''}`}
                aria-pressed={mode === m.id}
                data-testid={`mode-${m.id}`}
                onClick={() => setMode(m.id)}
              >
                {m.label}
              </button>
            ))}
          </div>
        }
      />
      <div className="demo-stage" data-testid="demo-stage">
        {mode === 'recorded' ? <RecordedWalkthrough /> : <LiveRunner />}
      </div>
    </div>
  )
}
