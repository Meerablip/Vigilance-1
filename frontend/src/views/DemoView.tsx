import { Presentation } from 'lucide-react'
import { ViewHeader } from '../components/ui'
import LiveRunner from '../features/demo/LiveRunner'
import { startTour } from '../features/tour/tourStore'
import '../features/demo/demo.css'

/** The guided tour launcher on top, and the live drone-footage runner (with demo-incident cleanup) below it. */
export default function DemoView() {
  return (
    <div className="view" data-testid="demo-view">
      <ViewHeader page="demo" />
      <div className="tour-hero" data-testid="tour-hero">
        <div>
          <strong>Guided tour</strong>
          <p className="dim">
            A 16-scene walkthrough across every tab, with a spotlight on the real screens. Keys: Right or Space next, Left back,
            P autoplay, B blackout, 1-0 jump, Esc exit.
          </p>
        </div>
        <button type="button" className="btn btn--primary" data-testid="mode-tour" onClick={() => startTour(0)}>
          <Presentation size={14} aria-hidden="true" /> Start tour
        </button>
      </div>
      <div className="demo-stage" data-testid="demo-stage">
        <LiveRunner />
      </div>
    </div>
  )
}
