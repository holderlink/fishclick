/**
 * FishClick DSH Host plugin.
 *
 * Registers two model-facing tools that wrap the bundled `fishclick.py` CLI:
 *   - fishclick_window: list / info / shot
 *   - fishclick_click:  click by client-relative pixels, normalized coords, or UIA name
 *
 * The point is the coordinate contract: a screenshot of the window client area
 * and a click on that same client-relative pixel use one coordinate system.
 */
import { execFile } from 'node:child_process'
import { promisify } from 'node:util'
import { existsSync } from 'node:fs'
import path from 'node:path'
import os from 'node:os'
import { fileURLToPath } from 'node:url'

const execFileAsync = promisify(execFile)
const HERE = path.dirname(fileURLToPath(import.meta.url))
const SCRIPT = path.join(HERE, 'vendor', 'fishclick.py')
const MAX_CHARS = 12000

export const name = 'fishclick'
export const inject = ['tools']

function pythonCandidates() {
  const bundled = process.env.USERPROFILE
    ? path.join(process.env.USERPROFILE, '.dsh', 'dsh-runtimes', 'dsh-primary-runtime', 'dependencies', 'python', 'python.exe')
    : undefined
  return [process.env.FISHCLICK_PYTHON, bundled, 'python', 'python3']
    .filter(Boolean)
    .filter((candidate, index, all) => all.indexOf(candidate) === index)
    .filter((candidate) => !path.isAbsolute(candidate) || existsSync(candidate))
}

let cachedPython

async function runWithPython(command, args, signal) {
  try {
    const { stdout, stderr } = await execFileAsync(command, [SCRIPT, ...args], {
      timeout: 30000,
      windowsHide: true,
      maxBuffer: 4 * 1024 * 1024,
      encoding: 'utf8',
      signal,
    })
    return (stdout || stderr || '').trim()
  } catch (error) {
    const detail = [error?.stdout, error?.stderr].filter(Boolean).join('\n').trim()
    const wrapped = new Error(detail || error?.message || 'fishclick failed')
    wrapped.code = error?.code
    throw wrapped
  }
}

async function runFishClick(args, signal) {
  const candidates = cachedPython ? [cachedPython] : pythonCandidates()
  let lastError
  for (const candidate of candidates) {
    try {
      const text = await runWithPython(candidate, args, signal)
      cachedPython = candidate
      return text
    } catch (error) {
      lastError = error
      // The Windows Store python.exe alias often exists but cannot run scripts.
      if (error?.code === 'ENOENT' || error?.code === 'EACCES' || candidate === 'python' || candidate === 'python3') {
        continue
      }
      throw error
    }
  }
  throw lastError ?? new Error('no Python interpreter found; set FISHCLICK_PYTHON')
}

function truncate(text) {
  if (text.length <= MAX_CHARS) return text
  return `${text.slice(0, MAX_CHARS)}\n…[truncated ${text.length - MAX_CHARS} chars]`
}

function targetArgs(args) {
  if (typeof args.hwnd === 'number' && Number.isFinite(args.hwnd)) {
    return ['--hwnd', String(Math.trunc(args.hwnd))]
  }
  if (typeof args.title === 'string' && args.title.trim() !== '') {
    return ['--title', args.title]
  }
  throw new Error('pass either title (substring) or hwnd (from fishclick_window list)')
}

const targetProperties = {
  title: {
    type: 'string',
    description: "Window title substring. Use fishclick_window action='list' first. Not needed when hwnd is set.",
  },
  hwnd: {
    type: 'integer',
    description: 'Window handle from fishclick_window list, e.g. 132178. Wins over title when both are set.',
  },
}

const windowTool = {
  name: 'fishclick_window',
  description:
    "Inspect or capture a Windows window by its client area. action='list' shows visible windows with HWND, client size and origin; action='info' shows geometry and DPI; action='shot' saves the client area to a PNG and returns its path. Screenshot pixel (x,y) is exactly the client-relative coordinate that fishclick_click --rel accepts, so do not rescale between seeing and clicking.",
  parameters: {
    type: 'object',
    additionalProperties: false,
    required: ['action'],
    properties: {
      action: {
        type: 'string',
        enum: ['list', 'info', 'shot'],
        description: "list = visible windows; info = geometry/DPI; shot = capture client area to PNG.",
      },
      ...targetProperties,
      out: {
        type: 'string',
        description: "PNG output path for action='shot'. Absolute path preferred; defaults to a temp file.",
      },
      grid: {
        type: 'integer',
        description: "For action='shot', draw a labelled coordinate grid every N pixels. 0 or omitted = no grid.",
      },
    },
  },
  output: {
    schema: { type: 'string' },
    render(_args, value) {
      return [{ type: 'text', text: String(value) }]
    },
  },
  async execute(args, exec) {
    if (args.action === 'list') {
      return truncate(await runFishClick(['list'], exec.signal))
    }
    const target = targetArgs(args)
    if (args.action === 'info') {
      return truncate(await runFishClick(['info', ...target], exec.signal))
    }
    if (args.action === 'shot') {
      const out = args.out
        ? path.resolve(args.out)
        : path.join(os.tmpdir(), `fishclick-shot-${Date.now()}.png`)
      const extra = ['shot', ...target, '--out', out]
      if (typeof args.grid === 'number' && args.grid > 0) {
        extra.push('--grid', String(Math.trunc(args.grid)))
      }
      return truncate(await runFishClick(extra, exec.signal))
    }
    throw new Error(`unknown action: ${String(args.action)}`)
  },
}

const clickTool = {
  name: 'fishclick_click',
  description:
    "Click inside a Windows window using client-relative pixels from a fishclick_window shot. Use rel_x/rel_y for pixels measured on that shot, norm_x/norm_y for 0..1, or uia for a UI Automation control name. Activate (default true) brings the window forward first. dry_run prints the screen coordinate without clicking. Coordinates are not screen coordinates and must not be scaled.",
  parameters: {
    type: 'object',
    additionalProperties: false,
    required: [],
    properties: {
      ...targetProperties,
      rel_x: { type: 'integer', description: 'Client-relative pixel X from fishclick_window shot.' },
      rel_y: { type: 'integer', description: 'Client-relative pixel Y from fishclick_window shot.' },
      norm_x: { type: 'number', description: 'Normalized X, 0..1, relative to client width.' },
      norm_y: { type: 'number', description: 'Normalized Y, 0..1, relative to client height.' },
      uia: {
        type: 'string',
        description: 'UI Automation control name to click instead of coordinates. Requires the optional uiautomation Python package.',
      },
      button: { type: 'string', enum: ['left', 'right'], description: 'Mouse button, default left.' },
      dry_run: { type: 'boolean', description: 'Print the computed screen coordinate but do not click.' },
      activate: { type: 'boolean', description: 'Bring the window to the foreground before clicking, default true.' },
    },
  },
  output: {
    schema: { type: 'string' },
    render(_args, value) {
      return [{ type: 'text', text: String(value) }]
    },
  },
  async execute(args, exec) {
    const target = targetArgs(args)
    const hasRel = Number.isFinite(args.rel_x) && Number.isFinite(args.rel_y)
    const hasNorm = Number.isFinite(args.norm_x) && Number.isFinite(args.norm_y)
    const hasUia = typeof args.uia === 'string' && args.uia.trim() !== ''
    const modes = [hasRel, hasNorm, hasUia].filter(Boolean).length
    if (modes !== 1) {
      throw new Error('pass exactly one of: rel_x+rel_y, norm_x+norm_y, or uia')
    }
    const extra = ['click', ...target]
    if (hasRel) extra.push('--rel', String(Math.trunc(args.rel_x)), String(Math.trunc(args.rel_y)))
    if (hasNorm) extra.push('--norm', String(args.norm_x), String(args.norm_y))
    if (hasUia) extra.push('--uia', args.uia)
    if (args.button === 'right') extra.push('--button', 'right')
    if (args.dry_run === true) extra.push('--dry-run')
    if (args.activate === false) extra.push('--no-activate')
    return truncate(await runFishClick(extra, exec.signal))
  },
}

export function apply(ctx) {
  ctx.effect(() => ctx.tools.register(windowTool))
  ctx.effect(() => ctx.tools.register(clickTool))
}
