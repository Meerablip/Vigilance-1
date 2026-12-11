import { useCallback, useEffect, useRef, useState } from 'react'
import { errorMessage } from '../../api/client'
import { DEFAULT_AERIAL_ID, STILL_AERIAL_ID, findAerial } from './aerialSources'

export type SourceMode = 'hf' | 'file' | 'camera' | 'screen'

interface LocalFile {
  url: string
  kind: 'video' | 'image'
  name: string
}

export interface FeedSource {
  mode: SourceMode
  hfId: string
  kind: 'video' | 'image' | null
  src: string | null
  stream: MediaStream | null
  label: string
  error: string | null
  notice: string | null
  setMode: (mode: SourceMode) => void
  selectHf: (id: string) => void
  selectFile: (file: File) => void
  onMediaError: () => void
}

/** Owns the active media source: HF aerial footage, a local file, a camera or a screen share. Releases object URLs and tracks on change. */
export function useFeedSource(initial: SourceMode = 'hf'): FeedSource {
  const [mode, setModeState] = useState<SourceMode>(initial)
  const [hfId, setHfId] = useState(DEFAULT_AERIAL_ID)
  const [usingFallback, setUsingFallback] = useState(false)
  const [file, setFile] = useState<LocalFile | null>(null)
  const [stream, setStream] = useState<MediaStream | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const streamRef = useRef<MediaStream | null>(null)
  const fileRef = useRef<LocalFile | null>(null)

  const stopStream = useCallback(() => {
    streamRef.current?.getTracks().forEach((t) => t.stop())
    streamRef.current = null
    setStream(null)
  }, [])

  useEffect(
    () => () => {
      streamRef.current?.getTracks().forEach((t) => t.stop())
      if (fileRef.current) URL.revokeObjectURL(fileRef.current.url)
    },
    []
  )

  const startCapture = useCallback(
    async (next: 'camera' | 'screen') => {
      stopStream()
      setError(null)
      setNotice(null)
      try {
        const devices = navigator.mediaDevices
        if (!devices) throw new Error('Media devices require a secure context (HTTPS)')
        const media =
          next === 'camera'
            ? await devices.getUserMedia({ video: true, audio: false })
            : await devices.getDisplayMedia({ video: true, audio: false })
        media.getVideoTracks()[0]?.addEventListener('ended', () => {
          if (streamRef.current === media) stopStream()
        })
        streamRef.current = media
        setStream(media)
        setModeState(next)
      } catch (e) {
        setError(`${next === 'camera' ? 'Camera' : 'Screen share'} unavailable: ${errorMessage(e)}`)
      }
    },
    [stopStream]
  )

  const setMode = useCallback(
    (next: SourceMode) => {
      setError(null)
      setNotice(null)
      if (next === 'camera' || next === 'screen') {
        void startCapture(next)
        return
      }
      stopStream()
      setModeState(next)
    },
    [startCapture, stopStream]
  )

  const selectHf = useCallback((id: string) => {
    setHfId(id)
    setUsingFallback(false)
    setError(null)
    setNotice(null)
  }, [])

  const selectFile = useCallback(
    (picked: File) => {
      if (fileRef.current) URL.revokeObjectURL(fileRef.current.url)
      stopStream()
      const next: LocalFile = {
        url: URL.createObjectURL(picked),
        kind: picked.type.startsWith('video/') ? 'video' : 'image',
        name: picked.name
      }
      fileRef.current = next
      setFile(next)
      setModeState('file')
      setError(null)
      setNotice(null)
    },
    [stopStream]
  )

  const onMediaError = useCallback(() => {
    if (mode !== 'hf') {
      setError('The selected media could not be decoded')
      return
    }
    const source = findAerial(hfId)
    if (source.kind === 'image' && source.fallbackUrl && !usingFallback) {
      setUsingFallback(true)
      setNotice('Remote still unavailable; using the bundled copy')
    } else if (source.kind === 'video') {
      setHfId(STILL_AERIAL_ID)
      setUsingFallback(false)
      setNotice('This video could not be decoded by the browser; showing a still frame instead')
    } else {
      setError('Aerial source could not be loaded')
    }
  }, [mode, hfId, usingFallback])

  const aerial = findAerial(hfId)
  let kind: FeedSource['kind'] = null
  let src: string | null = null
  let label = 'No source'
  if (mode === 'hf') {
    kind = aerial.kind
    src = usingFallback && aerial.fallbackUrl ? aerial.fallbackUrl : aerial.url
    label = aerial.label
  } else if (mode === 'file' && file) {
    kind = file.kind
    src = file.url
    label = file.name
  } else if ((mode === 'camera' || mode === 'screen') && stream) {
    kind = 'video'
    label = mode === 'camera' ? 'Browser camera' : 'Screen share'
  }

  return { mode, hfId, kind, src, stream, label, error, notice, setMode, selectHf, selectFile, onMediaError }
}
