import type { BuildStatus } from './status'

/** Copied from the seed in backend/app/main.py. Status is the status of the agent that would read the sensor. */
export const SEEDED_SENSORS = [
  { id: 'CAM-NORTH-04', kind: 'optical', name: 'Perimeter optical + thermal CAM-04', status: 'built' },
  { id: 'CAM-WEST-01', kind: 'optical', name: 'Harbor boundary CCTV tower 1', status: 'built' },
  { id: 'RAD-NORTH-02', kind: 'radar', name: 'Ground Doppler pulse radar GS-02', status: 'built' },
  { id: 'ACS-NORTH-06', kind: 'acoustic', name: 'Acoustic tripwire array #6', status: 'built' },
  { id: 'GND-NORTH-05', kind: 'ground', name: 'Ground pump-station telemetry', status: 'built' },
  { id: 'RAD-WEST-01', kind: 'radar', name: 'Coastal surface radar 1', status: 'built' },
  { id: 'ACS-EAST-01', kind: 'acoustic', name: 'Acoustic tripwire array #7', status: 'built' }
] as const satisfies readonly { id: string; kind: string; name: string; status: BuildStatus }[]
