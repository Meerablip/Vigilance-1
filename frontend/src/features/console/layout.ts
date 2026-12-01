export const CONSOLE_DEFAULT_WIDTH = 480
export const CONSOLE_MIN_WIDTH = 320
export const CONSOLE_KEY_STEP = 24

/** The drawer can be dragged out to half the viewport, never below its minimum. */
export function maxConsoleWidth(viewportWidth: number): number {
  return Math.max(CONSOLE_MIN_WIDTH, Math.floor(viewportWidth * 0.5))
}

export function clampConsoleWidth(width: number, viewportWidth: number): number {
  return Math.min(Math.max(Math.round(width), CONSOLE_MIN_WIDTH), maxConsoleWidth(viewportWidth))
}
