const HF_BASE = 'https://huggingface.co/datasets/thebenmerlin/vigil-footage/resolve/main/'

export interface AerialSource {
  id: string
  label: string
  kind: 'video' | 'image'
  url: string
  /** Same-origin copy used when the remote file cannot be loaded. */
  fallbackUrl?: string
}

/** Verified aerial footage from the HF dataset. All are served with CORS, so canvas capture works with crossOrigin="anonymous". */
export const AERIAL_SOURCES: readonly AerialSource[] = [
  { id: 'a1_highway_aerial', label: 'Highway aerial (video)', kind: 'video', url: `${HF_BASE}a1_highway_aerial.mp4` },
  { id: 'a57_junction_aerial', label: 'Junction aerial (video)', kind: 'video', url: `${HF_BASE}a57_junction_aerial.mp4` },
  {
    id: 'visdrone_sample',
    label: 'VisDrone sample (still)',
    kind: 'image',
    url: `${HF_BASE}visdrone_sample.jpg`,
    fallbackUrl: '/videos/visdrone_sample.jpg'
  }
]

export const DEFAULT_AERIAL_ID = AERIAL_SOURCES[0].id
export const STILL_AERIAL_ID = 'visdrone_sample'

export function findAerial(id: string): AerialSource {
  return AERIAL_SOURCES.find((s) => s.id === id) ?? AERIAL_SOURCES[0]
}
