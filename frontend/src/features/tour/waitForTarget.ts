const sel = (id: string) => `[data-testid="${id}"]`

/** Resolves the first element with this testid, waiting for lazy views to mount; null after the timeout. */
export function waitForTarget(id: string, timeoutMs = 4000): Promise<HTMLElement | null> {
  const found = document.querySelector<HTMLElement>(sel(id))
  if (found) return Promise.resolve(found)
  return new Promise((resolve) => {
    const obs = new MutationObserver(() => {
      const el = document.querySelector<HTMLElement>(sel(id))
      if (el) {
        obs.disconnect()
        clearTimeout(timer)
        resolve(el)
      }
    })
    const timer = setTimeout(() => {
      obs.disconnect()
      resolve(null)
    }, timeoutMs)
    obs.observe(document.body, { childList: true, subtree: true })
  })
}
