/** Honesty labels used by the guided tour. Every scene and concept element carries one. */
export type BuildStatus = 'built' | 'partial' | 'simulated' | 'design'

export const STATUS_LABEL: Record<BuildStatus, string> = {
  built: 'BUILT',
  partial: 'PARTIAL',
  simulated: 'SIMULATED',
  design: 'DESIGN ONLY'
}

export const STATUS_MEANING: Record<BuildStatus, string> = {
  built: 'Running code. You will see it work live in this session.',
  partial: 'Running, but narrower than the design. The gap is named on screen.',
  simulated: 'A deterministic stand-in. Nothing leaves the API process.',
  design: 'Specified and planned, not implemented. Shown as a concept illustration.'
}
