import { scopeFor } from '../config/viewScope'
import type { PageId } from '../types/api'

/** Declares whether the active view shows live data, simulator output, demo records or local-only state. */
export default function ScopeBadge({ page }: { page: PageId }) {
  const scope = scopeFor(page)
  return (
    <span className="badge" data-testid="scope-badge" data-scope={scope.scope} title={scope.detail}>
      <span className="dot" />
      {scope.label}
    </span>
  )
}
