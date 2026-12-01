import { useCallback, useEffect, useState } from 'react'
import { NAV, pageFromPath, pathForPage } from '../config/navigation'
import type { PageId } from '../types/api'

/** Minimal history-API router: `/` opens Operations, other views have their own paths. */
export function useRoute() {
  const [page, setPage] = useState<PageId>(() => pageFromPath(window.location.pathname))

  useEffect(() => {
    const onPop = () => setPage(pageFromPath(window.location.pathname))
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])

  useEffect(() => {
    const label = NAV.find((n) => n.id === page)?.label ?? ''
    document.title = `VIGILANCE - ${label}`
  }, [page])

  const navigate = useCallback((next: PageId) => {
    const path = pathForPage(next)
    if (window.location.pathname !== path) window.history.pushState({}, '', path)
    setPage(next)
  }, [])

  return { page, navigate }
}
