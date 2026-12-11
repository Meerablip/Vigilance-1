import type { Polygon } from '../../types/api'

export interface AerialSource {
  id: string
  label: string
  kind: 'video' | 'image'
  url: string
  /** Restricted zone drawn over this footage so the tripwire has something to guard. */
  zone: Polygon
  /** One line on what happens in the clip. */
  scenario: string
  /** Same-origin copy used when the media cannot be loaded. */
  fallbackUrl?: string
}

/**
 * Real drone footage (VisDrone2019-VID, real time, 25 fps) bundled with the app, so playback needs no network and the
 * canvas can always read frames. Credits: public/videos/ATTRIBUTION.md.
 */
export const AERIAL_SOURCES: readonly AerialSource[] = [
  {
    id: 'access_road',
    label: 'Access road - vehicle approach',
    kind: 'video',
    url: '/videos/access-road.mp4',
    zone: [[0.36, 0.5], [0.64, 0.5], [0.72, 1.0], [0.28, 1.0]],
    scenario: 'A vehicle drives down the access lane and enters the restricted zone.'
  },
  {
    id: 'night_junction',
    label: 'Night junction - pedestrians and vehicles',
    kind: 'video',
    url: '/videos/night-junction.mp4',
    zone: [[0.0, 0.62], [0.45, 0.62], [0.45, 1.0], [0.0, 1.0]],
    scenario: 'Pedestrians cross a lit junction next to moving traffic; the zone covers the crossing.'
  },
  {
    id: 'courtyard',
    label: 'Courtyard - personnel in the open',
    kind: 'video',
    url: '/videos/courtyard.mp4',
    zone: [[0.55, 0.55], [1.0, 0.55], [1.0, 1.0], [0.55, 1.0]],
    scenario: 'People move around an open courtyard; the zone covers the right-hand half of the ground.'
  },
  {
    id: 'visdrone_sample',
    label: 'Dense scene (still frame)',
    kind: 'image',
    url: '/videos/visdrone_sample.jpg',
    zone: [[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]],
    scenario: 'A single VisDrone frame.'
  }
]

export const DEFAULT_AERIAL_ID = AERIAL_SOURCES[0].id
export const STILL_AERIAL_ID = 'visdrone_sample'

export function findAerial(id: string): AerialSource {
  return AERIAL_SOURCES.find((s) => s.id === id) ?? AERIAL_SOURCES[0]
}
