/** Honesty labels used by the guided tour. Every scene and concept element carries one. */
export type BuildStatus = 'built' | 'partial' | 'simulated' | 'design'

export const STATUS_LABEL: Record<BuildStatus, string> = {
  built: 'BUILT',
  partial: 'PARTIAL',
  simulated: 'SIMULATED',
  design: 'DESIGN ONLY'
}

export const STATUS_MEANING: Record<BuildStatus, string> = {
  built: 'Running code in the API. You will see it work in this session.',
  partial: 'Running, but narrower than the design. The gap is named on screen.',
  simulated: 'The algorithm is real; the input is synthesised or replayed from a public dataset.',
  design: 'Specified and planned, not implemented. Shown as a concept illustration.'
}
