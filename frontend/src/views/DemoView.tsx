import { useState } from 'react'
import { Presentation } from 'lucide-react'
import { ViewHeader } from '../components/ui'
import { startTour } from '../features/tour/tourStore'
import LiveRunner from '../features/demo/LiveRunner'
import RecordedWalkthrough from '../features/demo/RecordedWalkthrough'
import '../features/demo/demo.css'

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
            <button type="button" className="btn btn--sm btn--primary" data-testid="mode-tour" onClick={() => startTour(0)}>
              <Presentation size={14} aria-hidden="true" /> Guided tour
            </button>
          </div>
        }
      />
      <div className="tour-hero" data-testid="tour-hero">
        <div>
          <strong>Guided tour</strong>
          <p className="dim">
            A 14-scene walkthrough across every tab. Each scene is labelled BUILT, PARTIAL, SIMULATED or DESIGN ONLY. Keys: Right or
            Space next, Left back, P autoplay, B blackout, 1-0 jump, Esc exit.
          </p>
        </div>
        <button type="button" className="btn btn--primary" onClick={() => startTour(0)}>
          <Presentation size={14} aria-hidden="true" /> Start tour
        </button>
      </div>
      <div className="demo-stage" data-testid="demo-stage">
        {mode === 'recorded' ? <RecordedWalkthrough /> : <LiveRunner />}
      </div>
    </div>
  )
}
