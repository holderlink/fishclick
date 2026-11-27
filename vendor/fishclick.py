#!/usr/bin/env python3
"""
FishClick — window-relative screenshots and clicks for Windows agents.

The problem this solves:
  An agent takes a screenshot (1920x1200), but the app window is 1536x960 at
  some offset. Clicking the screenshot coordinates misses. FishClick captures
  the *client area* and clicks in the same client-relative coordinate system,
  so screenshot pixel (x, y) == click target (x, y).

Windows only. No network, no telemetry. MIT licensed.
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as w
import json
import os
import sys
import time
from dataclasses import dataclass, asdict
from typing import Optional

user32 = ctypes.WinDLL("user32", use_last_error=True)

# Keep Chinese titles readable when stdout is a pipe or a UTF-8 terminal.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

# ---------------------------------------------------------------- DPI aware
def _set_dpi_aware() -> None:
    fn = getattr(user32, "SetProcessDpiAwarenessContext", None)
    if fn is not None:
        try:
            fn(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2
            return
        except Exception:
            pass
    try:
        shcore = ctypes.WinDLL("shcore", use_last_error=True)
        shcore.SetProcessDpiAwareness(2)  # PER_MONITOR_AWARE
        return
    except Exception:
        pass
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass


_set_dpi_aware()

# ------------------------------------------------------------------- types
class RECT(ctypes.Structure):
    _fields_ = [("left", w.LONG), ("top", w.LONG), ("right", w.LONG), ("bottom", w.LONG)]


class POINT(ctypes.Structure):
    _fields_ = [("x", w.LONG), ("y", w.LONG)]


user32.GetWindowRect.argtypes = [w.HWND, ctypes.POINTER(RECT)]
user32.GetWindowRect.restype = w.BOOL
user32.GetClientRect.argtypes = [w.HWND, ctypes.POINTER(RECT)]
user32.GetClientRect.restype = w.BOOL
user32.ClientToScreen.argtypes = [w.HWND, ctypes.POINTER(POINT)]
user32.ClientToScreen.restype = w.BOOL
user32.GetWindowTextLengthW.argtypes = [w.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.IsWindowVisible.argtypes = [w.HWND]
user32.IsWindowVisible.restype = w.BOOL
user32.IsIconic.argtypes = [w.HWND]
user32.IsIconic.restype = w.BOOL
user32.ShowWindow.argtypes = [w.HWND, ctypes.c_int]
user32.ShowWindow.restype = w.BOOL
user32.SetForegroundWindow.argtypes = [w.HWND]
user32.SetForegroundWindow.restype = w.BOOL
user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.SetCursorPos.restype = w.BOOL
user32.mouse_event.argtypes = [w.DWORD, w.DWORD, w.DWORD, w.DWORD, ctypes.c_void_p]
user32.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
user32.GetWindowThreadProcessId.restype = w.DWORD
user32.SetWindowPos.argtypes = [w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]

WNDENUMPROC = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
user32.EnumWindows.argtypes = [WNDENUMPROC, w.LPARAM]
user32.EnumWindows.restype = w.BOOL


@dataclass
class Window:
    hwnd: int
    title: str
    pid: int
    rect: tuple[int, int, int, int]       # window rect (screen coords)
    client: tuple[int, int]               # client width, height
    origin: tuple[int, int]               # client origin in screen coords
    dpi: int

    @property
    def size(self) -> tuple[int, int]:
        return self.client

    @property
    def dpi_scale(self) -> float:
        return round(self.dpi / 96.0, 3)


def client_to_screen(origin: tuple[int, int], rel: tuple[int, int]) -> tuple[int, int]:
    """Convert client-relative pixels to absolute screen pixels."""
    return (int(origin[0]) + int(rel[0]), int(origin[1]) + int(rel[1]))


def norm_to_rel(norm: tuple[float, float], size: tuple[int, int]) -> tuple[int, int]:
    """Convert normalized 0..1 coordinates to client-relative pixels.

    The last valid pixel is size - 1; 1.0 must not point one pixel outside the
    client area.
    """
    w = max(int(size[0]) - 1, 0)
    h = max(int(size[1]) - 1, 0)
    x = min(max(round(float(norm[0]) * int(size[0])), 0), w)
    y = min(max(round(float(norm[1]) * int(size[1])), 0), h)
    return (x, y)


def _get_window(hwnd: int, title: str) -> Optional[Window]:
    r = RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return None
    c = RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(c)):
        return None
    pt = POINT(0, 0)
    if not user32.ClientToScreen(hwnd, ctypes.byref(pt)):
        return None
    pid = w.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    dpi_fn = getattr(user32, "GetDpiForWindow", None)
    dpi = 96
    if dpi_fn is not None:
        try:
            dpi = int(dpi_fn(hwnd)) or 96
        except Exception:
            dpi = 96
    return Window(
        hwnd=int(hwnd),
        title=title,
        pid=int(pid.value),
        rect=(r.left, r.top, r.right, r.bottom),
        client=(c.right - c.left, c.bottom - c.top),
        origin=(pt.x, pt.y),
        dpi=dpi,
    )


def enumerate_windows() -> list[Window]:
    found: list[Window] = []

    def cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        title = buf.value.strip()
        if not title:
            return True
        win = _get_window(hwnd, title)
        if win is not None:
            found.append(win)
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return found


def find_windows(title: str, exact: bool = False) -> list[Window]:
    key = title.casefold()
    wins = enumerate_windows()
    if exact:
        return [x for x in wins if x.title.casefold() == key]
    return [x for x in wins if key in x.title.casefold()]


def pick_window(title: Optional[str] = None, exact: bool = False, hwnd: Optional[int] = None) -> Window:
    if hwnd is not None:
        for x in enumerate_windows():
            if x.hwnd == hwnd:
                return x
        print(f"未找到 HWND {hwnd:#x} 的可见窗口", file=sys.stderr)
        sys.exit(2)
    if not title:
        print("需要 --title 或 --hwnd", file=sys.stderr)
        sys.exit(2)
    wins = find_windows(title, exact=exact)
    if not wins:
        print(f"未找到标题包含 {title!r} 的窗口。可用窗口：", file=sys.stderr)
        for x in sorted(enumerate_windows(), key=lambda z: z.title.lower())[:30]:
            print(f"  [{x.hwnd:#x}] {x.title}  ({x.client[0]}x{x.client[1]} @ {x.origin})", file=sys.stderr)
        sys.exit(2)
    if len(wins) > 1:
        print(f"标题 {title!r} 匹配到 {len(wins)} 个窗口，请写得更具体或加 --exact：", file=sys.stderr)
        for x in wins:
            print(f"  [{x.hwnd:#x}] {x.title}", file=sys.stderr)
        sys.exit(2)
    return wins[0]


# ------------------------------------------------------------------ actions
def activate(win: Window, delay: float = 0.25) -> None:
    if user32.IsIconic(win.hwnd):
        user32.ShowWindow(win.hwnd, 9)  # SW_RESTORE
        time.sleep(0.15)
    user32.SetForegroundWindow(win.hwnd)
    # Some windows refuse the first SetForegroundWindow; nudge them to top.
    user32.SetWindowPos(win.hwnd, 0, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
    user32.SetForegroundWindow(win.hwnd)
    time.sleep(delay)


def click_screen(x: int, y: int, button: str = "left") -> None:
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.03)
    if button == "right":
        down, up = 0x0008, 0x0010
    else:
        down, up = 0x0002, 0x0004
    user32.mouse_event(down, 0, 0, 0, None)
    user32.mouse_event(up, 0, 0, 0, None)


def uia_click(hwnd: int, name: str) -> None:
    try:
        import uiautomation as auto  # type: ignore
    except ImportError:
        print("需要 UI Automation：pip install uiautomation", file=sys.stderr)
        sys.exit(3)
    root = auto.ControlFromHandle(int(hwnd))
    ctrl = root.Control(Name=name)
    if not ctrl.Exists(1):
        ctrl = root.Control(SubName=name)
    if not ctrl.Exists(1):
        print(f"UI Automation 里找不到 {name!r}", file=sys.stderr)
        sys.exit(3)
    ctrl.Click()


def take_shot(win: Window, out: str, grid: int = 0) -> str:
    try:
        from PIL import ImageGrab, ImageDraw
    except ImportError:
        print("截图需要 Pillow：pip install pillow", file=sys.stderr)
        sys.exit(3)
    x, y = win.origin
    cw, ch = win.client
    img = ImageGrab.grab(bbox=(x, y, x + cw, y + ch), all_screens=True)
    if grid and grid > 0:
        draw = ImageDraw.Draw(img)
        for gx in range(0, cw, grid):
            draw.line([(gx, 0), (gx, ch)], fill=(255, 80, 80), width=1)
            draw.text((gx + 2, 2), str(gx), fill=(255, 220, 120))
        for gy in range(0, ch, grid):
            draw.line([(0, gy), (cw, gy)], fill=(255, 80, 80), width=1)
            draw.text((2, gy + 2), str(gy), fill=(255, 220, 120))
    os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)
    img.save(out)
    return out


# --------------------------------------------------------------------- CLI
def cmd_list(args) -> None:
    wins = sorted(enumerate_windows(), key=lambda x: x.title.lower())
    if args.json:
        print(json.dumps([asdict(x) for x in wins], ensure_ascii=False, indent=2))
        return
    print(f"{'HWND':>10}  {'PID':>7}  {'CLIENT':>11}  {'ORIGIN':>13}  TITLE")
    for x in wins:
        title = x.title if len(x.title) <= 70 else x.title[:67] + "..."
        print(f"{x.hwnd:#010x}  {x.pid:>7}  {x.client[0]:>5}x{x.client[1]:<5}  "
              f"{x.origin[0]:>5},{x.origin[1]:<6}  {title}")


def cmd_info(args) -> None:
    win = pick_window(args.title, args.exact, getattr(args, "hwnd", None))
    if user32.IsIconic(win.hwnd):
        print("窗口当前是最小化的，几何信息不可靠；先恢复窗口再跑 info。", file=sys.stderr)
        sys.exit(2)
    data = asdict(win)
    data["dpi_scale"] = win.dpi_scale
    data["formula"] = "screen = (origin_x + rel_x, origin_y + rel_y)"
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    print(f"title       : {win.title}")
    print(f"hwnd        : {win.hwnd:#x}")
    print(f"pid         : {win.pid}")
    print(f"window rect : {win.rect}")
    print(f"client      : {win.client[0]}x{win.client[1]}")
    print(f"origin      : {win.origin}")
    print(f"dpi         : {win.dpi} ({win.dpi_scale:.2f}x)")
    print("formula     : screen = (origin_x + rel_x, origin_y + rel_y)")
    print("note        : shot pixel (0,0) == client (0,0); pass those pixels to --rel")


def cmd_shot(args) -> None:
    win = pick_window(args.title, args.exact, getattr(args, "hwnd", None))
    if user32.IsIconic(win.hwnd):
        print("窗口当前是最小化的，截不到画面；先恢复窗口再跑 shot。", file=sys.stderr)
        sys.exit(2)
    path = take_shot(win, args.out, grid=args.grid)
    print(f"saved       : {path}")
    print(f"client      : {win.client[0]}x{win.client[1]}")
    print(f"origin      : {win.origin}")
    print("use         : click --rel <pixel_x> <pixel_y> (same pixels as this image)")


def cmd_click(args) -> None:
    win = pick_window(args.title, args.exact, getattr(args, "hwnd", None))
    if not args.no_activate:
        activate(win, delay=args.delay)
        # Restoring a minimized window changes its origin and size; read the
        # geometry again after activation or the click lands at -32000.
        refreshed = _get_window(win.hwnd, win.title)
        if refreshed is not None:
            win = refreshed
    if user32.IsIconic(win.hwnd):
        print("窗口仍是最小化的；去掉 --no-activate 让工具先恢复窗口，或手动恢复后再点。", file=sys.stderr)
        sys.exit(2)
    if args.uia:
        uia_click(win.hwnd, args.uia)
        print(f"uia click   : {args.uia!r}")
        return
    if args.norm:
        rx, ry = norm_to_rel(args.norm, win.client)
    else:
        rx, ry = args.rel
    sx, sy = client_to_screen(win.origin, (rx, ry))
    print(f"client rel  : ({rx}, {ry})")
    print(f"screen      : ({sx}, {sy})")
    if args.dry_run:
        print("dry-run     : no click sent")
        return
    click_screen(sx, sy, button=args.button)
    print("clicked")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="fishclick",
        description="Window-relative screenshots and clicks for Windows agents.",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    ls = sub.add_parser("list", help="list visible windows")
    ls.add_argument("--json", action="store_true")
    ls.set_defaults(func=cmd_list)

    info = sub.add_parser("info", help="show window/client geometry and DPI")
    info.add_argument("--title")
    info.add_argument("--hwnd", type=lambda s: int(s, 0))
    info.add_argument("--exact", action="store_true")
    info.add_argument("--json", action="store_true")
    info.set_defaults(func=cmd_info)

    shot = sub.add_parser("shot", help="capture the client area to PNG")
    shot.add_argument("--title")
    shot.add_argument("--hwnd", type=lambda s: int(s, 0))
    shot.add_argument("--exact", action="store_true")
    shot.add_argument("--out", default="shot.png")
    shot.add_argument("--grid", type=int, default=0, help="draw a grid every N px (0 = off)")
    shot.set_defaults(func=cmd_shot)

    click = sub.add_parser("click", help="click by client-relative coords or UI Automation name")
    click.add_argument("--title")
    click.add_argument("--hwnd", type=lambda s: int(s, 0))
    click.add_argument("--exact", action="store_true")
    g = click.add_mutually_exclusive_group(required=True)
    g.add_argument("--rel", nargs=2, type=int, metavar=("X", "Y"), help="client-relative pixels")
    g.add_argument("--norm", nargs=2, type=float, metavar=("X", "Y"), help="normalized 0..1")
    g.add_argument("--uia", metavar="NAME", help="click UI Automation element by name")
    click.add_argument("--button", choices=["left", "right"], default="left")
    click.add_argument("--delay", type=float, default=0.25)
    click.add_argument("--dry-run", action="store_true")
    click.add_argument("--no-activate", action="store_true")
    click.set_defaults(func=cmd_click)

    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    args.func(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
