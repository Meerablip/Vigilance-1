import type { Citation, PageId } from '../../types/api'

/** Where a citation lives in the UI: incidents -> Incidents, audit entries -> Audit, model card/reports -> Model Health. */
export function citationTarget(citation: Citation): PageId | null {
  switch (citation.type) {
    case 'incident':
      return 'incidents'
    case 'audit':
      return 'audit'
    case 'model_card':
      return 'model_health'
    default:
      return null
  }
}

/** [INC-2026-XXXXXX], [AUDIT] or [MODEL_CARD]; the full id and label stay in the tooltip. */
export function citationChipLabel(citation: Citation): string {
  switch (citation.type) {
    case 'incident':
      return `[${citation.id}]`
    case 'audit':
      return '[AUDIT]'
    case 'model_card':
      return '[MODEL_CARD]'
    default:
      return `[${citation.type.toUpperCase()}]`
  }
}
