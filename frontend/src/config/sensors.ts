import type { BuildStatus } from './status'

/** Copied from the seed in backend/app/main.py. Status is the status of the agent that would read the sensor. */
export const SEEDED_SENSORS = [
  { id: 'CAM-NORTH-04', kind: 'optical', name: 'Perimeter optical + thermal CAM-04', status: 'partial' },
  { id: 'CAM-WEST-01', kind: 'optical', name: 'Harbor boundary CCTV tower 1', status: 'partial' },
  { id: 'RAD-NORTH-02', kind: 'radar', name: 'Ground Doppler pulse radar GS-02', status: 'design' },
  { id: 'RAD-WEST-01', kind: 'radar', name: 'Coastal surface radar 1', status: 'design' },
  { id: 'ACS-EAST-01', kind: 'acoustic', name: 'Acoustic tripwire array #7', status: 'design' }
] as const satisfies readonly { id: string; kind: string; name: string; status: BuildStatus }[]
