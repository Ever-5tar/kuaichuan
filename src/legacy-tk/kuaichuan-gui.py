#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
快传 · macOS 图形界面
===============================================================================

设计约束
--------
引擎（kuaichuan-mac.py）保持零依赖单文件不变。本文件只做表现层：按路径
importlib 加载引擎，复用它的协议、身份、分块传输、断点续传、SHA-256 校验与
配对逻辑。因此界面上每一个动作完成后，磁盘上的结果与命令行完全一致。

线程模型
--------
Tk 只能在主线程操作，所有网络与磁盘工作放在两条后台 asyncio 循环里：

    recv_bridge  ← 接收端 Receiver.serve_forever（可随时启停）
    send_bridge  ← 局域网发现 + 批量发送

后台线程一律不碰控件，只把回调投进 self._queue；主线程每 40 ms 排空一次。
把收发拆成两条循环，是为了让「正在等对端配对码」这类阻塞不会冻结接收端。

启动
----
    python3 kuaichuan-gui.py                 # 打开窗口
    python3 kuaichuan-gui.py --home ~/.kc2   # 换成另一套身份（可同机双实例）
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import os
import queue
import sys
import threading
import time
from concurrent.futures import Future
from pathlib import Path
from typing import Any, Callable, List, Optional

import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog

# =============================================================================
# 拖拽支持（可选依赖）
# =============================================================================
# tkinter 自身没有拖放能力，靠 tkdnd 这个 Tcl 扩展。它装在项目内的 vendor
# 目录里，不往系统 Python 里塞东西；缺失时整套界面照常工作，只是不能拖。

VENDOR_DIR = Path(__file__).resolve().parent / "kuaichuan-vendor"
if VENDOR_DIR.is_dir() and str(VENDOR_DIR) not in sys.path:
    sys.path.insert(0, str(VENDOR_DIR))

DND_OK = False
DND_FILES = None
TkinterDnD = None
# tkdnd 2.10 面向 Tcl 8.6 / 9.0。实测在系统自带的 Tcl 8.5 上，注册拖放后第一次
# update() 进程就被终止，所以这里按 Tcl 版本设门控，宁可没有拖拽也不能崩。
if float(tk.TclVersion) >= 8.6:
    try:
        from tkinterdnd2 import DND_FILES, TkinterDnD

        DND_OK = True
    except Exception:
        DND_OK = False

TkBase = TkinterDnD.Tk if DND_OK else tk.Tk

# =============================================================================
# 引擎加载
# =============================================================================

DEFAULT_ENGINE = "kuaichuan-mac.py"


def load_engine(path: Path):
    """按文件路径加载引擎模块（文件名带连字符，无法用 import 语句）。"""
    if not path.is_file():
        raise SystemExit(f"找不到引擎文件：{path}\n可用 --engine 指定，或把本文件与 "
                         f"{DEFAULT_ENGINE} 放在同一目录。")
    spec = importlib.util.spec_from_file_location("kuaichuan_engine", str(path))
    if spec is None or spec.loader is None:
        raise SystemExit(f"无法加载引擎：{path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules["kuaichuan_engine"] = module
    spec.loader.exec_module(module)
    return module


def find_engine(explicit: Optional[str]) -> Path:
    if explicit:
        return Path(explicit).expanduser()
    env = os.environ.get("KC_ENGINE")
    if env:
        return Path(env).expanduser()
    here = Path(__file__).resolve().parent
    for candidate in (here / DEFAULT_ENGINE, here.parent / DEFAULT_ENGINE, Path.home() / DEFAULT_ENGINE):
        if candidate.is_file():
            return candidate
    return here / DEFAULT_ENGINE


# =============================================================================
# 视觉规范
# =============================================================================

BG = "#F4F5F7"          # 窗口底色
SURFACE = "#FFFFFF"     # 卡片
SURFACE_2 = "#FAFBFC"   # 次级填充
BORDER = "#E4E7EC"
BORDER_STRONG = "#CFD4DC"

TEXT = "#15181D"
MUTED = "#565F6C"
# 三级灰在原方案里是 #9BA2AE，实测对白底仅 2.57:1，低于 WCAG AA 的 4.5:1；
# 这里收到 4.5:1 附近，层次改由字号与字重承担，而不是继续压暗对比度。
FAINT = "#6F7784"
DISABLED_FG = "#AEB5C0"

ACCENT = "#1F6FEB"
ACCENT_DARK = "#1A5FD0"
ACCENT_SOFT = "#EDF3FE"

OK = "#16794A"
OK_SOFT = "#E9F6EF"
DANGER = "#C0362C"
DANGER_SOFT = "#FBEBE9"
WARN = "#A96A00"
TRACK = "#E9ECF1"

FAMILY = "PingFang SC"
MONO = "Menlo"

WINDOW_W, WINDOW_H = 1020, 700
RAIL_W = 218


# =============================================================================
# 基础控件
# =============================================================================

class Button(tk.Frame):
    """扁平按钮。

    macOS 上 tk.Button 不服从 bg/fg；而 tk.Label 的 highlight 描边在 Aqua 下根本
    不绘制，纯白底卡片里的次要按钮会彻底"隐身"。所以用 Frame 当 1px 边框、
    内嵌 Label 当按钮面，边框与底色都是实打实的矩形填充。
    """

    STYLES = {
        # kind: (底色, 文字色, 悬停底色, 边框色)
        "primary": (ACCENT, "#FFFFFF", ACCENT_DARK, None),
        "secondary": (SURFACE, TEXT, "#F3F5F8", BORDER_STRONG),
        "ghost": (None, MUTED, "#ECEEF2", None),
        "danger": (None, DANGER, DANGER_SOFT, None),
        "link": (None, ACCENT, ACCENT_SOFT, None),
    }
    # 禁用态单独给底色：主按钮原本禁用后仍是一整块亮蓝，看不出不可点
    DISABLED_BG = {"primary": "#E3E8F1"}

    def __init__(self, master, text, command: Optional[Callable[[], None]] = None,
                 kind: str = "secondary", font=None, padx: int = 14, pady: int = 7,
                 **kw):
        self._kind = kind
        base, fg, hover, border = self.STYLES[kind]
        parent_bg = master.cget("bg")
        self._base = base or parent_bg
        self._hover = hover
        self._fg = fg
        self._border = border
        self._disabled_bg = self.DISABLED_BG.get(kind, self._base)
        self._command = command
        self._enabled = True
        self._pressed = False

        super().__init__(master, bg=(border or self._base), bd=0,
                         highlightthickness=0, takefocus=0, cursor="hand2", **kw)
        self._label = tk.Label(self, text=text, font=font, padx=padx, pady=pady,
                               bg=self._base, fg=fg, bd=0, highlightthickness=0,
                               cursor="hand2")
        self._label.pack(fill="both", expand=True,
                         padx=(1 if border else 0), pady=(1 if border else 0))
        for widget in (self, self._label):
            widget.bind("<Enter>", self._on_enter)
            widget.bind("<Leave>", self._on_leave)
            widget.bind("<ButtonPress-1>", self._on_press)
            widget.bind("<ButtonRelease-1>", self._on_release)

    # -- 状态 --------------------------------------------------------------

    def _paint(self, bg: str, fg: str) -> None:
        self.configure(bg=(self._border or bg))
        self._label.configure(bg=bg, fg=fg)

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        self.configure(cursor="hand2" if enabled else "arrow")
        self._label.configure(cursor="hand2" if enabled else "arrow")
        if enabled:
            self._paint(self._base, self._fg)
        else:
            self._paint(self._disabled_bg, DISABLED_FG)

    def set_text(self, text: str) -> None:
        self._label.configure(text=text)

    def get_text(self) -> str:
        return str(self._label.cget("text"))

    def set_kind(self, kind: str) -> None:
        base, fg, hover, border = self.STYLES[kind]
        parent_bg = self.master.cget("bg")
        self._kind = kind
        self._base = base or parent_bg
        self._hover = hover
        self._fg = fg
        self._border = border
        self._disabled_bg = self.DISABLED_BG.get(kind, self._base)
        # 边框有无决定内层缩进，必须在切换时同时调整
        self._label.pack_configure(padx=(1 if border else 0), pady=(1 if border else 0))
        if self._enabled:
            self._paint(self._base, self._fg)
        else:
            self._paint(self._disabled_bg, DISABLED_FG)

    # -- 事件 --------------------------------------------------------------

    def _on_enter(self, _e) -> None:
        if self._enabled:
            self._paint(self._hover, self._fg)

    def _on_leave(self, _e) -> None:
        if self._enabled:
            self._paint(self._base, self._fg)
        self._pressed = False

    def _on_press(self, _e) -> None:
        self._pressed = self._enabled

    def _on_release(self, event) -> None:
        if not (self._enabled and self._pressed):
            self._pressed = False
            return
        self._pressed = False
        x = event.x_root - self.winfo_rootx()
        y = event.y_root - self.winfo_rooty()
        if 0 <= x <= self.winfo_width() and 0 <= y <= self.winfo_height():
            self._paint(self._hover, self._fg)
            if self._command:
                self._command()


class ProgressBar(tk.Canvas):
    """细进度条。宽度跟随容器，值域 0..1。"""

    def __init__(self, master, height: int = 4, color: str = ACCENT,
                 track: str = TRACK, bg: Optional[str] = None):
        super().__init__(master, height=height, bg=bg or master.cget("bg"),
                         highlightthickness=0, bd=0, takefocus=0, width=1)
        self._value = 0.0
        self._color = color
        self._track = track
        self._h = height
        self.bind("<Configure>", lambda _e: self._draw())

    def set(self, fraction: float) -> None:
        fraction = 0.0 if fraction < 0 else (1.0 if fraction > 1 else fraction)
        if abs(fraction - self._value) < 0.004:
            return
        self._value = fraction
        self._draw()

    def set_colors(self, color: str, track: Optional[str] = None) -> None:
        self._color = color
        if track:
            self._track = track
        self._draw()

    def _round_rect(self, x1, y1, x2, y2, r, **kw):
        if x2 - x1 < 2 * r:
            r = max((x2 - x1) / 2.0, 0.5)
        pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
               x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
               x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
        return self.create_polygon(pts, smooth=True, **kw)

    def _draw(self) -> None:
        self.delete("all")
        w = self.winfo_width()
        h = self.winfo_height()
        if w <= 2 or h <= 1:
            return
        self._round_rect(0, 0, w, h, h / 2.0, fill=self._track, outline="")
        if self._value > 0:
            fw = max(w * self._value, h)
            self._round_rect(0, 0, min(fw, w), h, h / 2.0, fill=self._color, outline="")


class SlimScrollbar(tk.Canvas):
    """6pt 自绘滚动条。

    ttk 的 aqua 滚动条在这里渲染成一条深色实心槽，与浅色界面严重冲突；
    这里画一条细滑块，内容没溢出时不画任何东西。
    """

    def __init__(self, master, command, bg: str = SURFACE, width: int = 6):
        super().__init__(master, width=width, bg=bg, highlightthickness=0, bd=0,
                         takefocus=0, cursor="arrow")
        self._command = command
        self._first, self._last = 0.0, 1.0
        self._drag_y = None
        self._drag_first = 0.0
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<B1-Motion>", self._motion)
        self.bind("<ButtonRelease-1>", self._release)

    # -- 与 yscrollcommand / yview 对接 -----------------------------------

    def set(self, first, last) -> None:
        try:
            self._first, self._last = float(first), float(last)
        except (TypeError, ValueError):
            self._first, self._last = 0.0, 1.0
        self._draw()

    def _geom(self):
        h = self.winfo_height()
        return h, self._first * h, self._last * h

    def _draw(self) -> None:
        self.delete("all")
        h, y0, y1 = self._geom()
        if h <= 4 or self._last - self._first >= 0.999:
            return
        y0 = max(0, min(y0, h - 18))
        y1 = min(h, max(y1, y0 + 18))
        self._round_rect(1, y0, 5, y1, 2, fill="#CDD3DE")

    def _round_rect(self, x1, y1, x2, y2, r, **kw):
        pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
               x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
               x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
        return self.create_polygon(pts, smooth=True, **kw)

    def _press(self, event) -> None:
        h, y0, y1 = self._geom()
        if y0 <= event.y <= y1:
            self._drag_y = event.y
            self._drag_first = self._first
        else:
            span = self._last - self._first
            target = event.y / max(h, 1) - span / 2
            self._command("moveto", str(max(0.0, min(1.0 - span, target))))

    def _motion(self, event) -> None:
        if self._drag_y is None:
            return
        h, _, _ = self._geom()
        if h <= 0:
            return
        span = self._last - self._first
        delta = (event.y - self._drag_y) / h
        self._command("moveto", str(max(0.0, min(1.0 - span, self._drag_first + delta))))

    def _release(self, _event) -> None:
        self._drag_y = None


class ScrollFrame(tk.Frame):
    """可滚动容器：内容少时隐藏滚动条，内容多时自动出现。"""

    def __init__(self, master, bg: str = SURFACE):
        super().__init__(master, bg=bg)
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)

        # width=1：Canvas 默认请求 10cm 宽（约 378px），会把整列撑宽；
        # 实际宽度交给 grid 的 weight 拉伸。
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0, takefocus=0,
                                width=1, height=1)
        self.canvas.grid(row=0, column=0, sticky="nsew")

        self.sb = SlimScrollbar(self, command=self.canvas.yview, bg=bg)
        self.sb.grid(row=0, column=1, sticky="ns", padx=(3, 0))
        self.sb.grid_remove()

        self.inner = tk.Frame(self.canvas, bg=bg)
        self._win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self._on_scroll)

        self.inner.bind("<Configure>", self._on_inner)
        self.canvas.bind("<Configure>", self._on_canvas)
        self.canvas.bind("<Enter>", self._bind_wheel)
        self.canvas.bind("<Leave>", self._unbind_wheel)

    def _on_inner(self, _e=None) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas(self, event) -> None:
        self.canvas.itemconfigure(self._win, width=event.width)
        self._sync_bar()

    def _on_scroll(self, first, last) -> None:
        self.sb.set(first, last)
        self._sync_bar()

    def _sync_bar(self) -> None:
        need = self.inner.winfo_reqheight() > self.canvas.winfo_height() + 1
        if need:
            self.sb.grid()
        else:
            self.sb.grid_remove()
            self.canvas.yview_moveto(0)

    def _bind_wheel(self, _e=None) -> None:
        self.canvas.bind_all("<MouseWheel>", self._wheel)

    def _unbind_wheel(self, _e=None) -> None:
        self.canvas.unbind_all("<MouseWheel>")

    def _wheel(self, event) -> None:
        if self.inner.winfo_reqheight() <= self.canvas.winfo_height() + 1:
            return
        step = -1 if event.delta > 0 else 1
        self.canvas.yview_scroll(step, "units")

    def clear(self) -> None:
        for child in self.inner.winfo_children():
            child.destroy()


class CodeDisplay(tk.Frame):
    """6 位配对码，逐位成块，方便远距离读数。"""

    def __init__(self, master, bg: str = SURFACE):
        super().__init__(master, bg=bg)
        self._cells: List[tk.Label] = []
        for i in range(6):
            cell = tk.Label(self, text="–", font=(MONO, 21), width=2, pady=7,
                            bg="#F1F3F6", fg=FAINT, bd=0, highlightthickness=0)
            cell.pack(side="left", padx=(0 if i == 0 else 5, 0))
            self._cells.append(cell)

    def set_code(self, code: str) -> None:
        for i, cell in enumerate(self._cells):
            if code and i < len(code):
                cell.configure(text=code[i], bg=ACCENT_SOFT, fg=ACCENT)
            else:
                cell.configure(text="–", bg="#F1F3F6", fg=FAINT)


def ext_style(suffix: str):
    """按扩展名给一个小色块配色（前景, 背景）。"""
    s = (suffix or "").lower().lstrip(".")
    if s in {"mov", "mp4", "mkv", "avi", "m4v", "wmv", "flv"}:
        return "#6B3FA0", "#F3EAFE"
    if s in {"jpg", "jpeg", "png", "heic", "gif", "webp", "tif", "tiff", "bmp"}:
        return "#1F7A46", "#E9F6EF"
    if s in {"pdf", "doc", "docx", "txt", "md", "rtf", "pages"}:
        return "#2B4EA8", "#EDF2FE"
    if s in {"zip", "rar", "7z", "tar", "gz", "bz2", "xz"}:
        return "#9A5B12", "#FDF2E5"
    if s in {"xls", "xlsx", "csv", "numbers"}:
        return "#1F7A46", "#E9F6EF"
    if s in {"ppt", "pptx", "key"}:
        return "#A8432A", "#FBEDE8"
    return "#5B6472", "#F1F3F6"


# =============================================================================
# 后台循环桥
# =============================================================================

class AsyncBridge:
    """把一条独立 asyncio 事件循环放到后台线程，并提供线程安全的回调队列。"""

    def __init__(self, name: str):
        self.name = name
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run, name=name, daemon=True)
        self._queue: "queue.Queue" = queue.Queue()
        self._thread.start()

    def _run(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()

    def submit(self, coro) -> Future:
        return asyncio.run_coroutine_threadsafe(coro, self._loop)

    def post(self, fn: Callable[..., None], *args) -> None:
        self._queue.put((fn, args))

    def drain(self) -> None:
        for _ in range(200):
            try:
                fn, args = self._queue.get_nowait()
            except queue.Empty:
                return
            try:
                fn(*args)
            except Exception:
                import traceback
                traceback.print_exc()

    def shutdown(self) -> None:
        try:
            self._loop.call_soon_threadsafe(self._loop.stop)
        except Exception:
            pass


# =============================================================================
# 发送进度适配层
# =============================================================================

class GuiProgress:
    """满足 send_files 对 ui 的鸭子类型要求，把进度留在内存里等主线程取。

    不直接改控件：send_files 在后台循环里每 150 ms 调一次 render()，如果那里
    碰 Tk 会立刻崩。这里只做累加，主线程按 120 ms 轮询快照。
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._rows: "dict[str, dict]" = {}
        self._order: List[str] = []
        self.finished = False

    def add(self, key: str, name: str, size: int) -> None:
        with self._lock:
            if key not in self._rows:
                self._order.append(key)
            self._rows[key] = {
                "key": key, "name": name, "size": int(size), "done": 0,
                "status": "pending", "detail": "", "resumed": 0,
            }

    def begin(self, key: str, resumed_from: int = 0) -> None:
        with self._lock:
            row = self._rows.get(key)
            if row:
                row["status"] = "running"
                row["resumed"] = int(resumed_from)
                row["done"] = max(row["done"], int(resumed_from))

    def advance(self, key: str, nbytes: int) -> None:
        with self._lock:
            row = self._rows.get(key)
            if row:
                row["done"] += int(nbytes)

    def note(self, key: str, message: str) -> None:
        with self._lock:
            row = self._rows.get(key)
            if row:
                row["detail"] = message

    def finish(self, key: str, ok: bool, detail: str = "") -> None:
        with self._lock:
            row = self._rows.get(key)
            if row:
                row["status"] = "done" if ok else "failed"
                row["detail"] = detail
                if ok:
                    row["done"] = row["size"]

    def fail_pending(self, detail: str) -> None:
        """批次在开工前就失败时（例如连不上对端），把还挂着的行标成失败。"""
        with self._lock:
            for row in self._rows.values():
                if row["status"] in ("pending", "running"):
                    row["status"] = "failed"
                    row["detail"] = detail

    def log(self, message: str) -> None:  # 发送侧不用日志区
        pass

    def render(self, force: bool = False) -> None:
        pass

    def close(self) -> None:
        self.finished = True

    def snapshot(self):
        with self._lock:
            rows = [dict(self._rows[k]) for k in self._order]
        return rows


# =============================================================================
# 文件行 / 设备行
# =============================================================================

class FileRow(tk.Frame):
    def __init__(self, master, path: Path, on_remove: Optional[Callable[[Path], None]] = None):
        super().__init__(master, bg=SURFACE)
        self.path = path
        self._on_remove = on_remove
        self._status = "pending"
        self.columnconfigure(1, weight=1)

        fg, bg = ext_style(path.suffix)
        tile = tk.Frame(self, bg=bg, width=38, height=38)
        tile.grid(row=0, column=0, rowspan=2, padx=(0, 12), pady=(2, 2))
        tile.grid_propagate(False)
        label = (path.suffix[1:5] or "FILE").upper()
        tk.Label(tile, text=label, bg=bg, fg=fg, font=(FAMILY, 9, "bold")).place(
            relx=0.5, rely=0.5, anchor="center")

        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        self.size = size

        self.name_label = tk.Label(self, text=path.name, bg=SURFACE, fg=TEXT,
                                   font=(FAMILY, 13), anchor="w")
        self.name_label.grid(row=0, column=1, sticky="ew", pady=(6, 0))
        self._full_name = path.name

        self.meta_label = tk.Label(self, text=human_size(size), bg=SURFACE, fg=FAINT,
                                   font=(FAMILY, 11), anchor="w")
        self.meta_label.grid(row=1, column=1, sticky="w", pady=(0, 8))

        self.status_label = tk.Label(self, text="", bg=SURFACE, fg=FAINT,
                                     font=(FAMILY, 11), anchor="e")
        self.status_label.grid(row=0, column=2, rowspan=2, sticky="e", padx=(12, 8))

        self.remove_btn = Button(self, text="移除", kind="ghost", font=(FAMILY, 11),
                                 padx=8, pady=3, command=self._remove)
        self.remove_btn.grid(row=0, column=3, rowspan=2, sticky="e")

        self.bar = ProgressBar(self, height=3, bg=SURFACE)
        self.bar.grid(row=2, column=0, columnspan=4, sticky="ew", pady=(0, 2))
        self.bar.grid_remove()

    def fit_name(self) -> None:
        """按右侧"移除"按钮的实际位置算可用宽度。

        不在 <Configure> 里响应：文本长短会反过来影响 grid 分配，形成死循环
        （Tk 8.5 下直接卡死在 update()）。改由窗口尺寸变化时统一重排一次。
        """
        try:
            avail = self.remove_btn.winfo_x() - self.name_label.winfo_x() - 10
        except Exception:
            return
        if avail <= 30:
            return
        text = elide(self._full_name, ui_font(13), avail)
        if text != self.name_label.cget("text"):
            self.name_label.configure(text=text)

    def _remove(self) -> None:
        if self._on_remove:
            self._on_remove(self.path)

    def set_state(self, state: dict) -> None:
        status = state.get("status", "pending")
        done = int(state.get("done", 0))
        size = int(state.get("size") or self.size or 0)
        detail = state.get("detail", "")
        self._status = status

        if status == "pending":
            self.status_label.configure(text="等待", fg=FAINT)
            self.bar.grid_remove()
            self.remove_btn.grid()
        elif status == "running":
            frac = (done / size) if size else 0.0
            self.bar.grid()
            self.bar.set(frac)
            self.bar.set_colors(ACCENT)
            resumed = int(state.get("resumed") or 0)
            hint = f"续传 · {int(frac * 100)}%" if resumed else f"{int(frac * 100)}%"
            self.status_label.configure(text=hint, fg=ACCENT)
            self.meta_label.configure(text=f"{human_size(done)} / {human_size(size)}", fg=FAINT)
            self.remove_btn.grid_remove()
        elif status == "done":
            self.bar.grid()
            self.bar.set(1.0)
            self.bar.set_colors(OK)
            self.status_label.configure(text="已完成", fg=OK)
            self.meta_label.configure(text=human_size(size))
            self.remove_btn.grid()
        else:
            self.bar.grid()
            self.bar.set_colors(DANGER)
            self.status_label.configure(text="失败", fg=DANGER)
            self.meta_label.configure(text=detail[:40] or human_size(size), fg=DANGER)
            self.remove_btn.grid()

    def set_busy(self, busy: bool) -> None:
        if busy:
            self.remove_btn.grid_remove()
        elif self._status in ("pending", "done", "failed"):
            self.remove_btn.grid()


class DeviceCard(tk.Frame):
    def __init__(self, master, peer, on_click: Callable[[Any], None], paired: bool):
        super().__init__(master, bg=SURFACE, highlightthickness=1,
                         highlightbackground=BORDER, highlightcolor=BORDER, cursor="hand2")
        self.peer = peer
        self._on_click = on_click
        self._selected = False

        self.dot = tk.Canvas(self, width=16, height=16, bg=SURFACE,
                             highlightthickness=0, bd=0, takefocus=0)
        self.dot.grid(row=0, column=0, rowspan=2, padx=(14, 12), pady=(0, 0))
        self._dot_outline = self.dot.create_oval(2, 2, 14, 14, outline=BORDER_STRONG, width=2)
        self._dot_fill = self.dot.create_oval(5, 5, 11, 11, fill=SURFACE, outline="")

        self.name_label = tk.Label(self, text=peer.name, bg=SURFACE, fg=TEXT,
                                   font=(FAMILY, 13, "bold"), anchor="w", cursor="hand2")
        self.name_label.grid(row=0, column=1, sticky="ew", pady=(9, 0))
        self.columnconfigure(1, weight=1)
        self._full_name = peer.name

        meta = f"{platform_cn(peer.platform)} · {peer.host}:{peer.port}"
        self.meta_label = tk.Label(self, text=meta, bg=SURFACE, fg=FAINT,
                                   font=(FAMILY, 11), anchor="w", cursor="hand2")
        self.meta_label.grid(row=1, column=1, sticky="ew", pady=(0, 9))

        self.badge = tk.Label(self, text="已配对" if paired else "未配对", bg=SURFACE,
                              fg=OK if paired else FAINT, font=(FAMILY, 11),
                              anchor="e", cursor="hand2")
        self.badge.grid(row=0, column=2, rowspan=2, padx=(10, 16))

        for widget in (self, self.dot, self.name_label, self.meta_label, self.badge):
            widget.bind("<Button-1>", self._click)
            widget.bind("<Enter>", self._enter)
            widget.bind("<Leave>", self._leave)

    def fit_name(self) -> None:
        try:
            avail = self.badge.winfo_x() - self.name_label.winfo_x() - 12
        except Exception:
            return
        if avail <= 40:
            return
        text = elide(self._full_name, ui_font(13, "bold"), avail)
        if text != self.name_label.cget("text"):
            self.name_label.configure(text=text)

    def _click(self, _e=None) -> None:
        self._on_click(self)

    def _enter(self, _e=None) -> None:
        if not self._selected:
            self.configure(highlightbackground=BORDER_STRONG)

    def _leave(self, _e=None) -> None:
        if not self._selected:
            self.configure(highlightbackground=BORDER)

    def set_selected(self, selected: bool) -> None:
        self._selected = selected
        bg = ACCENT_SOFT if selected else SURFACE
        border = ACCENT if selected else BORDER
        self.configure(bg=bg, highlightbackground=border, highlightcolor=border)
        for widget in (self.dot, self.name_label, self.meta_label, self.badge):
            widget.configure(bg=bg)
        self.dot.itemconfigure(self._dot_outline, outline=ACCENT if selected else BORDER_STRONG)
        self.dot.itemconfigure(self._dot_fill, fill=ACCENT if selected else bg)


def platform_cn(code: str) -> str:
    return {"darwin": "macOS", "win32": "Windows", "linux": "Linux"}.get(code, code or "未知")


def human_size(num) -> str:
    num = float(num or 0)
    units = ["B", "KB", "MB", "GB", "TB"]
    idx = 0
    while num >= 1024 and idx < len(units) - 1:
        num /= 1024.0
        idx += 1
    if idx == 0:
        return f"{int(num)} B"
    return f"{num:.1f} {units[idx]}"


def human_speed(bps: float) -> str:
    return human_size(bps) + "/s"


def elide(text: str, font, max_width: int) -> str:
    """按实际字宽截断并补省略号，避免长文本被硬裁成半个词。"""
    if max_width <= 0 or font.measure(text) <= max_width:
        return text
    ellipsis = "…"
    low, high = 0, len(text)
    while low < high:
        mid = (low + high + 1) // 2
        if font.measure(text[:mid] + ellipsis) <= max_width:
            low = mid
        else:
            high = mid - 1
    return text[:low] + ellipsis if low else ellipsis


_FONT_CACHE = {}


def ui_font(size: int, weight: str = "normal", family: str = FAMILY):
    """按需缓存测量用字体，避免每行控件各自新建一个 Font 对象。"""
    key = (family, size, weight)
    font = _FONT_CACHE.get(key)
    if font is None:
        font = tkfont.Font(family=family, size=size, weight=weight)
        _FONT_CACHE[key] = font
    return font


# =============================================================================
# 模态输入框
# =============================================================================

class PromptDialog(tk.Toplevel):
    def __init__(self, master, title: str, message: str, initial: str = "",
                 hint: str = "", maxlen: Optional[int] = None, big: bool = False):
        super().__init__(master)
        self.value: Optional[str] = None
        self._maxlen = maxlen
        self.title(title)
        self.configure(bg=SURFACE)
        self.resizable(False, False)
        self.transient(master)

        body = tk.Frame(self, bg=SURFACE)
        body.pack(fill="both", expand=True, padx=22, pady=18)

        tk.Label(body, text=title, bg=SURFACE, fg=TEXT, font=(FAMILY, 14, "bold"),
                 anchor="w").pack(fill="x")
        tk.Label(body, text=message, bg=SURFACE, fg=MUTED, font=(FAMILY, 11),
                 anchor="w", justify="left", wraplength=360).pack(fill="x", pady=(4, 12))

        var = tk.StringVar(value=initial)
        entry = tk.Entry(body, textvariable=var, font=(MONO, 20) if big else (FAMILY, 13),
                         justify="center" if big else "left", relief="flat", bd=0,
                         bg=SURFACE_2, fg=TEXT, insertbackground=TEXT,
                         highlightthickness=1, highlightbackground=BORDER,
                         highlightcolor=ACCENT)
        entry.pack(fill="x", ipady=8 if big else 5)

        if hint:
            tk.Label(body, text=hint, bg=SURFACE, fg=FAINT, font=(FAMILY, 10),
                     anchor="w", justify="left", wraplength=360).pack(fill="x", pady=(6, 0))

        if maxlen:
            def _limit(*_a):
                text = var.get()
                digits = "".join(ch for ch in text if ch.isdigit())[:maxlen]
                if digits != text:
                    var.set(digits)
            var.trace_add("write", _limit)

        btns = tk.Frame(body, bg=SURFACE)
        btns.pack(fill="x", pady=(16, 0))
        Button(btns, text="取消", kind="secondary", font=(FAMILY, 12),
               command=self._cancel).pack(side="right")
        self._ok = Button(btns, text="确定", kind="primary", font=(FAMILY, 12),
                          command=self._confirm)
        self._ok.pack(side="right", padx=(0, 8))

        entry.focus_set()
        if initial:
            entry.select_range(0, "end")
        self.bind("<Return>", lambda _e: self._confirm())
        self.bind("<Escape>", lambda _e: self._cancel())

        self.update_idletasks()
        px, py = master.winfo_rootx(), master.winfo_rooty()
        pw, ph = master.winfo_width(), master.winfo_height()
        w, h = self.winfo_width(), self.winfo_height()
        self.geometry(f"+{px + (pw - w) // 2}+{py + max((ph - h) // 3, 0)}")
        self.grab_set()
        self._entry = entry
        self._var = var

    def _confirm(self) -> None:
        text = self._var.get().strip()
        if not text:
            return
        self.value = text
        self.destroy()

    def _cancel(self) -> None:
        self.value = None
        self.destroy()


# =============================================================================
# 发送页
# =============================================================================

class SendPage(tk.Frame):
    manual_target = None   # 手动输入地址时生效，选中设备卡片后清空

    def __init__(self, master, app):
        super().__init__(master, bg=BG)
        self.app = app
        self.engine = app.engine
        self.files: List[Path] = []
        self.rows: "dict[str, FileRow]" = {}
        self.cards: List[DeviceCard] = []
        self.selected_peer = None
        self.progress: Optional[GuiProgress] = None
        self._speed_meter = self.engine.SpeedMeter()
        self._last_done = 0
        self._busy = False
        self._build()

    # ---------------------------------------------------------------- 构建

    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(3, weight=1)

        # 区段一：目标设备
        head = tk.Frame(self, bg=BG)
        head.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        head.columnconfigure(1, weight=1)
        tk.Label(head, text="发送到", bg=BG, fg=MUTED, font=(FAMILY, 11, "bold")).grid(
            row=0, column=0, sticky="w")
        self.device_hint = tk.Label(head, text="", bg=BG, fg=FAINT, font=(FAMILY, 11))
        self.device_hint.grid(row=0, column=1, sticky="w", padx=(10, 0))
        Button(head, text="手动地址", kind="ghost", font=(FAMILY, 11), padx=8, pady=3,
               command=self.ask_address).grid(row=0, column=2, padx=(0, 6))
        Button(head, text="重新搜索", kind="ghost", font=(FAMILY, 11), padx=8, pady=3,
               command=self.refresh_devices).grid(row=0, column=3)

        dev_box = tk.Frame(self, bg=BG)
        dev_box.grid(row=1, column=0, sticky="ew")
        self.dev_box = dev_box
        dev_box.columnconfigure(0, weight=1)
        self.devices = ScrollFrame(dev_box, bg=BG)
        self.devices.grid(row=0, column=0, sticky="nsew")
        dev_box.configure(height=96)
        dev_box.grid_propagate(False)
        dev_box.rowconfigure(0, weight=1)

        # 空态自己画一张带边框的占位卡，避免"卡片套卡片"的双层边框
        self.empty_devices = tk.Frame(dev_box, bg=SURFACE, highlightthickness=1,
                                      highlightbackground=BORDER)
        self.empty_label = tk.Label(
            self.empty_devices, text="正在搜索同一 Wi-Fi 下的接收端…", bg=SURFACE,
            fg=FAINT, font=(FAMILY, 12))
        self.empty_label.place(relx=0.5, rely=0.5, anchor="center")
        self.empty_devices.place(relx=0, rely=0, relwidth=1, relheight=1)

        # 区段二：待发送文件
        fhead = tk.Frame(self, bg=BG)
        fhead.grid(row=2, column=0, sticky="ew", pady=(18, 8))
        fhead.columnconfigure(1, weight=1)
        tk.Label(fhead, text="待发送", bg=BG, fg=MUTED, font=(FAMILY, 11, "bold")).grid(
            row=0, column=0, sticky="w")
        self.files_hint = tk.Label(fhead, text="尚未选择文件", bg=BG, fg=FAINT,
                                   font=(FAMILY, 11))
        self.files_hint.grid(row=0, column=1, sticky="w", padx=(10, 0))
        Button(fhead, text="清空", kind="ghost", font=(FAMILY, 11), padx=8, pady=3,
               command=self.clear_files).grid(row=0, column=2, padx=(0, 6))
        Button(fhead, text="添加文件夹", kind="secondary", font=(FAMILY, 11), padx=10, pady=3,
               command=self.add_folder).grid(row=0, column=3, padx=(0, 6))
        Button(fhead, text="添加文件", kind="secondary", font=(FAMILY, 11), padx=10, pady=3,
               command=self.add_files).grid(row=0, column=4)

        file_box = tk.Frame(self, bg=SURFACE, highlightthickness=1,
                            highlightbackground=BORDER)
        file_box.grid(row=3, column=0, sticky="nsew")
        file_box.columnconfigure(0, weight=1)
        file_box.rowconfigure(0, weight=1)
        self.file_list = ScrollFrame(file_box, bg=SURFACE)
        self.file_list.grid(row=0, column=0, sticky="nsew", padx=8, pady=8)

        empty_text = ("把文件或文件夹拖到这里\n也支持整个文件夹，子目录会自动展开"
                      if DND_OK else
                      "把要传的文件加进来\n支持多选文件，也支持整个文件夹（自动递归展开）")
        self.empty_files = tk.Label(
            file_box, text=empty_text,
            bg=SURFACE, fg=FAINT, font=(FAMILY, 12), justify="center")
        self.empty_files.place(relx=0.5, rely=0.46, anchor="center")

        # 拖拽落点提示：盖住文件区，松手即加入队列
        self.drop_overlay = tk.Frame(file_box, bg="#F2F7FF",
                                     highlightthickness=2, highlightbackground=ACCENT)
        hint_box = tk.Frame(self.drop_overlay, bg="#F2F7FF")
        hint_box.place(relx=0.5, rely=0.5, anchor="center")
        tk.Label(hint_box, text="松手加入待发送", bg="#F2F7FF", fg=ACCENT,
                 font=(FAMILY, 15, "bold")).pack()
        tk.Label(hint_box, text="多个文件或整个文件夹都可以", bg="#F2F7FF",
                 fg="#46679B", font=(FAMILY, 11)).pack(pady=(4, 0))

        # 区段三：动作条
        action = tk.Frame(self, bg=SURFACE, highlightthickness=1,
                          highlightbackground=BORDER)
        action.grid(row=4, column=0, sticky="ew", pady=(14, 0))
        action.columnconfigure(0, weight=1)
        self.action_status = tk.Label(action, text="选择设备与文件后开始发送", bg=SURFACE,
                                      fg=MUTED, font=(FAMILY, 11), anchor="w")
        # 必须 sticky="ew" 撑满列：否则控件宽度等于文字宽度，省略时算不出真实可用宽度
        self.action_status.grid(row=0, column=0, sticky="ew", padx=16, pady=12)
        self._action_full = ""
        self.send_btn = Button(action, text="开始发送", kind="primary", font=(FAMILY, 13, "bold"),
                               padx=26, pady=8, command=self.start_send)
        self.send_btn.grid(row=0, column=1, padx=14, pady=10)
        self.send_btn.set_enabled(False)

    def show_drop_hint(self, on: bool) -> None:
        if on:
            self.drop_overlay.place(relx=0, rely=0, relwidth=1, relheight=1)
            self.drop_overlay.lift()
        else:
            self.drop_overlay.place_forget()

    def set_action_text(self, text: str, fg: str = MUTED) -> None:
        """动作条文案：设备名可能很长，统一按可用宽度省略，别被按钮裁掉。"""
        self._action_full = text
        self.action_status.configure(text=text, fg=fg)
        self._fit_action_text()

    def _fit_action_text(self, _event=None) -> None:
        full = getattr(self, "_action_full", "")
        if not full:
            return
        try:
            avail = self.send_btn.winfo_x() - self.action_status.winfo_x() - 12
        except Exception:
            return
        if avail <= 40:
            return
        text = elide(full, ui_font(11), avail)
        if text != self.action_status.cget("text"):
            self.action_status.configure(text=text)

    def add_paths(self, paths) -> None:
        """外部入口（拖拽）加入待发送列表。"""
        if self._busy or not paths:
            return
        self._add(list(paths))

    # ---------------------------------------------------------------- 设备

    def refresh_devices(self) -> None:
        if self._busy:
            return
        self.app.discover_devices()

    def set_devices(self, peers) -> None:
        # 每 6 秒轮询一次，设备集合没变就不重建，避免列表闪烁、选中态丢失
        signature = tuple(sorted((p.device_id, p.name, p.host, p.port, p.tls) for p in peers))
        if signature == getattr(self, "_device_sig", None):
            return
        self._device_sig = signature

        keep_id = self.selected_peer.device_id if self.selected_peer is not None else None
        self.devices.clear()
        self.cards = []
        self.selected_peer = None

        for i, peer in enumerate(peers):
            paired = bool(self.app.identity.get_peer(peer.device_id))
            card = DeviceCard(self.devices.inner, peer, self._select_card, paired)
            card.pack(fill="x", pady=(0, 4 if i < len(peers) - 1 else 0))
            self.cards.append(card)
        if peers:
            self.app.schedule_refit()
            self.empty_devices.place_forget()
            for card in self.cards:
                if keep_id and card.peer.device_id == keep_id:
                    self._select_card(card)
                    break
            else:
                if len(peers) == 1:
                    self._select_card(self.cards[0])
            self.device_hint.configure(text=f"发现 {len(peers)} 台")
        else:
            self.empty_label.configure(text="没有发现设备 —— 确认对方已开始接收，且在同一个 Wi-Fi")
            self.empty_devices.place(relx=0, rely=0, relwidth=1, relheight=1)
            self.device_hint.configure(text="")
        self._fit_device_box(len(peers))
        self._update_action_state()

    def _fit_device_box(self, count: int) -> None:
        """设备区高度跟着设备数量走，只有一台时不留下大片空白。"""
        if count <= 0:
            height = 96
        else:
            height = min(152, 76 * count)
        self.dev_box.configure(height=height)

    def _select_card(self, card: DeviceCard) -> None:
        for other in self.cards:
            other.set_selected(other is card)
        self.selected_peer = card.peer
        self.manual_target = None
        self._update_action_state()

    def ask_address(self) -> None:
        dlg = PromptDialog(self.app, "手动输入地址",
                           "在对方接收端窗口里能看到「地址」，格式为 IP:端口。",
                           initial="192.168.1.9:47564",
                           hint="用于路由器开启了 AP 隔离、自动发现失效的情况。")
        self.app.wait_window(dlg)
        raw = dlg.value
        if not raw:
            return
        host, _, port = raw.partition(":")
        try:
            port_num = int(port) if port else 47564
        except ValueError:
            self.app.toast("端口不是数字", error=True)
            return
        if not host:
            self.app.toast("地址格式不对", error=True)
            return

        info = self.engine.DeviceInfo(
            device_id="", name=host, platform="", port=port_num,
            tls=True, fp="", addr=f"{host}:{port_num}")
        self.manual_target = info
        self.selected_peer = None
        for card in self.cards:
            card.set_selected(False)
        self.device_hint.configure(text=f"手动目标 {host}:{port_num}")
        self._update_action_state()

    def target(self):
        if getattr(self, "manual_target", None):
            return self.manual_target
        if self.selected_peer is not None:
            return self.selected_peer.to_info()
        return None

    # ---------------------------------------------------------------- 文件

    def add_files(self) -> None:
        paths = filedialog.askopenfilenames(parent=self, title="选择要发送的文件")
        if paths:
            self._add(list(paths))

    def add_folder(self) -> None:
        folder = filedialog.askdirectory(parent=self, title="选择要发送的文件夹")
        if folder:
            self._add([folder])

    def _add(self, raw_paths) -> None:
        try:
            expanded = self.engine.scan_paths(raw_paths, recursive=True)
        except FileNotFoundError as exc:
            self.app.toast(str(exc), error=True)
            return
        existing = {str(p) for p in self.files}
        added = 0
        for path in expanded:
            if str(path) in existing:
                continue
            self.files.append(path)
            row = FileRow(self.file_list.inner, path, self.remove_file)
            row.pack(fill="x", pady=(0, 2))
            self.rows[str(path)] = row
            added += 1
        if added:
            self.empty_files.place_forget()
            self.app.schedule_refit()
        self._refresh_file_hint()
        self._update_action_state()

    def remove_file(self, path: Path) -> None:
        if self._busy:
            return
        row = self.rows.pop(str(path), None)
        if row is not None:
            row.destroy()
        self.files = [p for p in self.files if str(p) != str(path)]
        if not self.files:
            self.empty_files.place(relx=0.5, rely=0.46, anchor="center")
        self._refresh_file_hint()
        self._update_action_state()

    def clear_files(self) -> None:
        if self._busy:
            return
        for row in self.rows.values():
            row.destroy()
        self.rows.clear()
        self.files = []
        self.empty_files.place(relx=0.5, rely=0.46, anchor="center")
        self._refresh_file_hint()
        self._update_action_state()

    def _refresh_file_hint(self) -> None:
        if not self.files:
            self.files_hint.configure(text="尚未选择文件")
            return
        total = sum(self.rows[str(p)].size for p in self.files if str(p) in self.rows)
        self.files_hint.configure(text=f"{len(self.files)} 个文件 · {human_size(total)}")

    # ---------------------------------------------------------------- 发送

    def _update_action_state(self) -> None:
        if self._busy:
            return
        has_target = self.target() is not None
        has_files = bool(self.files)
        self._refresh_action_button()
        if not has_files:
            self.set_action_text(text="先添加要发送的文件", fg=MUTED)
        elif not has_target:
            self.set_action_text(text="等待选择目标设备", fg=MUTED)
        else:
            name = getattr(self.target(), "name", "目标设备")
            total = sum(self.rows[str(p)].size for p in self.files if str(p) in self.rows)
            self.set_action_text(
                text=f"将发送到 {name} · {len(self.files)} 个文件 · {human_size(total)}", fg=MUTED)

    def _refresh_action_button(self) -> None:
        self.send_btn.set_enabled(self.target() is not None and bool(self.files))

    def start_send(self) -> None:
        if self._busy:
            return
        target = self.target()
        if target is None or not self.files:
            return

        self._busy = True
        self.send_btn.set_enabled(False)
        self.send_btn.set_text("发送中…")
        self.set_action_text(text="正在建立连接…", fg=MUTED)
        for row in self.rows.values():
            row.set_busy(True)

        progress = GuiProgress()
        self.progress = progress
        self._speed_meter = self.engine.SpeedMeter()
        self._last_done = 0
        self.app.discover_pause = True

        fut = self.app.send_bridge.submit(self._run_send(target, list(self.files), progress))
        fut.add_done_callback(lambda f: self.app.send_bridge.post(self._send_done, f))
        self.after(120, self._poll)

    async def _run_send(self, target, files, progress: GuiProgress):
        def code_provider(prompt: str) -> str:
            box: Future = Future()
            self.app.send_bridge.post(self._ask_code, prompt, box)
            try:
                return box.result(timeout=180)
            except Exception:
                raise self.engine.NotAuthorized("已取消配对")

        return await self.engine.send_files(
            target, self.app.identity, files,
            jobs=3, verify=True, ui=progress, code_provider=code_provider,
        )

    def _ask_code(self, prompt: str, box: Future) -> None:
        dlg = PromptDialog(self.app, "输入配对码",
                           "对方接收端窗口上显示的 6 位数字。输一次即可长期免密。",
                           hint="配对码每 5 分钟自动刷新，以对方屏幕当前显示为准。",
                           maxlen=6, big=True)
        self.app.wait_window(dlg)
        if dlg.value:
            box.set_result(dlg.value)
        else:
            box.set_exception(RuntimeError("cancelled"))

    def _poll(self) -> None:
        progress = self.progress
        if progress is None:
            return
        rows = progress.snapshot()
        total_size = 0
        total_done = 0
        for state in rows:
            key = state["key"]
            row = self.rows.get(key)
            if row is not None:
                row.set_state(state)
            total_size += state["size"]
            total_done += min(state["done"], state["size"]) if state["size"] else 0

        delta = total_done - self._last_done
        self._last_done = total_done
        if delta > 0:
            self._speed_meter.add(delta)
        if total_size and any(s["status"] == "running" for s in rows):
            pct = int(total_done * 100 / total_size)
            self.set_action_text(
                text=f"已传输 {pct}% · {human_size(total_done)} / {human_size(total_size)}"
                     f" · {human_speed(self._speed_meter.speed())}",
                fg=ACCENT)

        if not progress.finished:
            self.after(120, self._poll)

    def _send_done(self, fut: Future) -> None:
        self._busy = False
        self.app.discover_pause = False
        self.send_btn.set_text("开始发送")
        for row in self.rows.values():
            row.set_busy(False)
        self._poll()          # 收尾：把最后一批进度落到行上

        exc = fut.exception()
        if exc is not None:
            name = type(exc).__name__
            if name == "NotAuthorized":
                msg = f"未授权：{exc}"
                self.app.toast(msg, error=True)
            elif name == "FingerprintMismatch":
                msg = "指纹不一致，连接可能被劫持，已中止"
                self.app.toast(msg, error=True)
            elif isinstance(exc, (ConnectionError, OSError)):
                msg = f"连不上对端，确认对方接收端还在运行（{exc}）"
                self.app.toast(msg, error=True)
            else:
                msg = f"发送失败：{exc}"
                self.app.toast(msg, error=True)
            self.set_action_text(text=msg, fg=DANGER)
            if self.progress is not None:
                self.progress.fail_pending(msg)
                self._poll()
            self._refresh_action_button()
            return

        jobs = fut.result() or []
        done = [j for j in jobs if j.status == "done"]
        failed = [j for j in jobs if j.status != "done"]
        total = sum(j.size for j in done)
        if failed:
            self.set_action_text(
                text=f"完成 {len(done)} 个，失败 {len(failed)} 个 · 共 {human_size(total)}",
                fg=DANGER)
            self.app.toast(f"{len(failed)} 个文件失败，详情见列表", error=True)
        else:
            self.set_action_text(
                text=f"已全部发送 · {len(done)} 个文件 · {human_size(total)}", fg=OK)
            self.app.toast(f"发送完成 · {human_size(total)}")
        self.app.set_status(f"发送完成：{len(done)}/{len(jobs)} 个文件")
        self._refresh_action_button()


# =============================================================================
# 接收页
# =============================================================================

class ReceivePage(tk.Frame):
    def __init__(self, master, app):
        super().__init__(master, bg=BG)
        self.app = app
        self.engine = app.engine
        self.receiver = None
        self._serve_task = None
        self._dev_seen = -1
        self.dest = str(Path.home() / "Downloads" / "KuaiChuan")
        self._build()

    # ---------------------------------------------------------------- 构建

    def _build(self) -> None:
        self.columnconfigure(0, weight=0, minsize=338)
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)

        left = tk.Frame(self, bg=BG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        left.columnconfigure(0, weight=1)
        left.rowconfigure(1, weight=1)

        left.grid_rowconfigure(0, weight=0)
        left.grid_rowconfigure(1, weight=1)
        left.grid_rowconfigure(2, weight=0)

        # 卡片一：接收开关
        card = tk.Frame(left, bg=SURFACE, highlightthickness=1, highlightbackground=BORDER)
        card.grid(row=0, column=0, sticky="ew")
        inner = tk.Frame(card, bg=SURFACE)
        inner.pack(fill="both", expand=True, padx=18, pady=16)

        head = tk.Frame(inner, bg=SURFACE)
        head.pack(fill="x")
        self.state_dot = tk.Canvas(head, width=8, height=8, bg=SURFACE,
                                   highlightthickness=0, bd=0)
        self._dot = self.state_dot.create_oval(0, 0, 8, 8, fill=FAINT, outline="")
        self.state_dot.pack(side="left", padx=(0, 7))
        self.state_label = tk.Label(head, text="未启动", bg=SURFACE, fg=TEXT,
                                    font=(FAMILY, 13, "bold"))
        self.state_label.pack(side="left")

        tk.Label(inner, text="配对码", bg=SURFACE, fg=FAINT, font=(FAMILY, 10)).pack(
            anchor="w", pady=(14, 6))
        self.code = CodeDisplay(inner, bg=SURFACE)
        self.code.pack(anchor="w")

        count_row = tk.Frame(inner, bg=SURFACE)
        count_row.pack(fill="x", pady=(14, 6))
        self.countdown = ProgressBar(count_row, height=3, bg=SURFACE, color=ACCENT,
                                     track="#DDE1E8")
        self.countdown.pack(side="left", fill="x", expand=True)
        self.count_label = tk.Label(count_row, text="", bg=SURFACE, fg=FAINT,
                                    font=(FAMILY, 10))
        self.count_label.pack(side="left", padx=(8, 0))
        self.code_hint = tk.Label(
            inner, text="启动后这里显示 6 位配对码，对方输入一次即长期有效。",
            bg=SURFACE, fg=FAINT, font=(FAMILY, 10), anchor="w", justify="left",
            wraplength=310)
        self.code_hint.pack(fill="x")

        tk.Frame(inner, bg=BORDER, height=1).pack(fill="x", pady=(14, 12))

        row = tk.Frame(inner, bg=SURFACE)
        row.pack(fill="x")
        tk.Label(row, text="保存到", bg=SURFACE, fg=FAINT, font=(FAMILY, 11)).pack(side="left")
        self.dir_label = tk.Label(row, text=self._short_dir(self.dest), bg=SURFACE,
                                  fg=TEXT, font=(FAMILY, 11), anchor="e")
        self.dir_label.pack(side="right")
        self.dir_label.bind("<Button-1>", lambda _e: self.choose_dir())

        row2 = tk.Frame(inner, bg=SURFACE)
        row2.pack(fill="x", pady=(6, 0))
        tk.Label(row2, text="本机地址", bg=SURFACE, fg=FAINT, font=(FAMILY, 11)).pack(side="left")
        self.addr_label = tk.Label(row2, text="—", bg=SURFACE, fg=TEXT,
                                   font=(MONO, 11), anchor="e")
        self.addr_label.pack(side="right")

        self.toggle_btn = Button(inner, text="开始接收", kind="primary",
                                 font=(FAMILY, 13, "bold"), pady=9,
                                 command=self.toggle)
        self.toggle_btn.pack(fill="x", pady=(16, 0))

        # 卡片二：已授权设备
        dev_card = tk.Frame(left, bg=SURFACE, highlightthickness=1,
                            highlightbackground=BORDER)
        dev_card.grid(row=1, column=0, sticky="nsew", pady=(14, 0))
        dev_card.columnconfigure(0, weight=1)
        dev_card.rowconfigure(1, weight=1)

        dev_head = tk.Frame(dev_card, bg=SURFACE)
        dev_head.grid(row=0, column=0, sticky="ew", padx=18, pady=(14, 6))
        dev_head.columnconfigure(1, weight=1)
        tk.Label(dev_head, text="已授权设备", bg=SURFACE, fg=TEXT,
                 font=(FAMILY, 12, "bold")).grid(row=0, column=0, sticky="w")
        self.dev_count = tk.Label(dev_head, text="", bg=SURFACE, fg=FAINT,
                                  font=(FAMILY, 11))
        self.dev_count.grid(row=0, column=1, sticky="w", padx=(8, 0))

        self.dev_list = ScrollFrame(dev_card, bg=SURFACE)
        self.dev_list.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 12))

        # 卡片三：记录
        log_card = tk.Frame(self, bg=SURFACE, highlightthickness=1,
                            highlightbackground=BORDER)
        log_card.grid(row=0, column=1, sticky="nsew")
        log_card.columnconfigure(0, weight=1)
        log_card.rowconfigure(1, weight=1)

        log_head = tk.Frame(log_card, bg=SURFACE)
        log_head.grid(row=0, column=0, sticky="ew", padx=18, pady=(14, 8))
        log_head.columnconfigure(1, weight=1)
        tk.Label(log_head, text="接收记录", bg=SURFACE, fg=TEXT,
                 font=(FAMILY, 12, "bold")).grid(row=0, column=0, sticky="w")
        Button(log_head, text="清空", kind="ghost", font=(FAMILY, 11), padx=8, pady=2,
               command=self.clear_log).grid(row=0, column=2)

        wrap = tk.Frame(log_card, bg=SURFACE)
        wrap.grid(row=1, column=0, sticky="nsew", padx=18, pady=(0, 16))
        wrap.columnconfigure(0, weight=1)
        wrap.rowconfigure(0, weight=1)

        self.log = tk.Text(wrap, bg=SURFACE_2, fg=TEXT, font=(FAMILY, 11), relief="flat",
                           bd=0, highlightthickness=1, highlightbackground=BORDER,
                           wrap="word", padx=10, pady=8, spacing1=1, spacing3=3,
                           insertwidth=0, cursor="arrow")
        self.log.grid(row=0, column=0, sticky="nsew")
        sb = SlimScrollbar(wrap, command=self.log.yview, bg=SURFACE)
        sb.grid(row=0, column=1, sticky="ns", padx=(2, 0))
        self.log.configure(yscrollcommand=sb.set)
        self.log.tag_configure("time", foreground=FAINT)
        self.log.tag_configure("body", foreground=TEXT)
        self.log.tag_configure("ok", foreground=OK)
        self.log.tag_configure("err", foreground=DANGER)
        self.log.tag_configure("sys", foreground=ACCENT)
        self.log.configure(state="disabled")

    @staticmethod
    def _short_dir(path: str) -> str:
        home = str(Path.home())
        return path.replace(home, "~") if path.startswith(home) else path

    # ---------------------------------------------------------------- 控制

    def is_running(self) -> bool:
        return self.receiver is not None

    def toggle(self) -> None:
        if self.receiver is None:
            self.start()
        else:
            self.stop()

    def start(self) -> None:
        dest = Path(self.dest).expanduser()
        try:
            dest.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.app.toast(f"目录不可用：{exc}", error=True)
            return
        self.toggle_btn.set_enabled(False)
        self.toggle_btn.set_text("启动中…")
        self.state_label.configure(text="启动中…")
        fut = self.app.recv_bridge.submit(self._start_recv(dest))
        fut.add_done_callback(lambda f: self.app.recv_bridge.post(self._start_finished, f))

    async def _start_recv(self, dest: Path):
        receiver = self.engine.Receiver(
            self.app.identity, dest,
            log=lambda msg: self.app.recv_bridge.post(self.append_log, msg))
        await receiver.start()
        # 引擎把「配对成功 / 配对码轮换」这类关键事件走 stderr，GUI 里没有终端，
        # 接到日志区才看得到
        receiver._notice = lambda msg: self.app.recv_bridge.post(self.append_log, msg, "sys")
        self.receiver = receiver
        self._serve_task = asyncio.ensure_future(receiver.serve_forever())
        return receiver

    def _start_finished(self, fut: Future) -> None:
        exc = fut.exception()
        if exc is not None:
            self.receiver = None
            self.toggle_btn.set_enabled(True)
            self.toggle_btn.set_text("开始接收")
            self.state_label.configure(text="启动失败")
            self.app.toast(f"启动失败：{exc}", error=True)
            self.append_log(f"启动失败：{exc}", level="err")
            return
        receiver = fut.result()
        self.toggle_btn.set_enabled(True)
        self.toggle_btn.set_text("停止接收")
        self.toggle_btn.set_kind("secondary")
        self.state_label.configure(text="正在接收")
        self.state_dot.itemconfigure(self._dot, fill=OK)
        self.addr_label.configure(text=f"{self.app.local_ip()}:{receiver.port}")
        self.code_hint.configure(text="把这个码告诉对方，输入一次以后就不用了。")
        self.append_log(f"接收端已启动，监听 {self.app.local_ip()}:{receiver.port}", level="sys")
        self.app.refresh_identity()
        self.app.set_status(f"接收中 · {self.app.local_ip()}:{receiver.port}", dot=OK)
        self._refresh_devices()

    def stop(self) -> None:
        self.toggle_btn.set_enabled(False)
        self.toggle_btn.set_text("停止中…")
        fut = self.app.recv_bridge.submit(self._stop_recv())
        fut.add_done_callback(lambda f: self.app.recv_bridge.post(self._stop_finished))

    async def _stop_recv(self) -> None:
        if self._serve_task is not None:
            self._serve_task.cancel()
            try:
                await self._serve_task
            except (asyncio.CancelledError, Exception):
                pass
            self._serve_task = None
        if self.receiver is not None:
            try:
                await self.receiver.stop()
            except Exception:
                pass
            self.receiver = None

    def _stop_finished(self) -> None:
        self.toggle_btn.set_enabled(True)
        self.toggle_btn.set_text("开始接收")
        self.toggle_btn.set_kind("primary")
        self.state_label.configure(text="未启动")
        self.state_dot.itemconfigure(self._dot, fill=FAINT)
        self.code.set_code("")
        self.countdown.set(0)
        self.addr_label.configure(text="—")
        self.code_hint.configure(text="启动后这里显示 6 位配对码，对方输入一次即长期有效。")
        self.append_log("接收端已停止", level="sys")
        self.app.set_status("就绪", dot=FAINT)

    def choose_dir(self) -> None:
        folder = filedialog.askdirectory(parent=self, title="选择接收目录",
                                         initialdir=self.dest)
        if folder:
            self.dest = folder
            self.dir_label.configure(text=self._short_dir(folder))
            if self.receiver is not None:
                self.append_log("保存目录已改，重启接收端后生效", level="err")

    # ---------------------------------------------------------------- 展示

    def tick(self) -> None:
        if self.receiver is not None:
            gate = self.receiver.gate
            if gate.enabled:
                code = gate.code
                self.code.set_code(code)
                ttl = float(getattr(gate, "ttl", 300) or 300)
                left = gate.seconds_left()
                self.countdown.set(left / ttl)
                self.count_label.configure(text=f"{left}s")
            else:
                self.code.set_code("")
                self.count_label.configure(text="")
                self.code_hint.configure(text="配对功能已关闭，只接受已授权设备。")
            # 新设备配对成功时引擎只往 stderr 打一行，这里按数量变化刷新列表
            count = len(self.app.identity.authorized_devices)
            if count != self._dev_seen:
                self._refresh_devices()
        else:
            self.countdown.set(0)
            self.count_label.configure(text="")

    def append_log(self, message: str, level: str = "") -> None:
        if not message.strip():
            return
        if message.startswith("  "):
            # 引擎启动横幅（7 行缩进文本）；GUI 在 _start_finished 里已有等价摘要
            return
        stamp = time.strftime("%H:%M:%S")
        tag = level
        if not tag:
            if "完成" in message:
                tag = "ok"
            elif "失败" in message or "错误" in message or "warn" in message:
                tag = "err"
            elif message.startswith("[配对]") or message.startswith("[续传]"):
                tag = "sys"
            else:
                tag = "body"
        self.log.configure(state="normal")
        self.log.insert("end", f"{stamp}  ", ("time",))
        self.log.insert("end", message.strip() + "\n", (tag,))
        lines = int(self.log.index("end-1c").split(".")[0])
        if lines > 500:
            self.log.delete("1.0", f"{lines - 500}.0")
        self.log.see("end")
        self.log.configure(state="disabled")
        if "新设备已授权" in message:
            self._refresh_devices()

    def clear_log(self) -> None:
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def _refresh_devices(self) -> None:
        self.dev_list.clear()
        devices = self.app.identity.authorized_devices
        self._dev_seen = len(devices)
        if not devices:
            tk.Label(self.dev_list.inner, text="还没有授权任何设备",
                     bg=SURFACE, fg=FAINT, font=(FAMILY, 11)).pack(pady=10)
            self.dev_count.configure(text="")
            return
        self.dev_count.configure(text=f"{len(devices)} 台")
        for device_id, record in devices.items():
            row = tk.Frame(self.dev_list.inner, bg=SURFACE)
            row.pack(fill="x", pady=(0, 2))
            row.columnconfigure(0, weight=1)
            tk.Label(row, text=record.get("name") or "未知设备", bg=SURFACE, fg=TEXT,
                     font=(FAMILY, 12), anchor="w").grid(row=0, column=0, sticky="w",
                                                         padx=(4, 0), pady=(5, 0))
            tk.Label(row, text=device_id, bg=SURFACE, fg=FAINT, font=(MONO, 10),
                     anchor="w").grid(row=1, column=0, sticky="w", padx=(4, 0), pady=(0, 5))
            Button(row, text="撤销", kind="danger", font=(FAMILY, 11), padx=6, pady=2,
                   command=lambda d=device_id, n=record.get("name"): self.revoke(d, n)
                   ).grid(row=0, column=1, rowspan=2, sticky="e", padx=(8, 4))

    def revoke(self, device_id: str, name: str) -> None:
        self.app.identity.revoke_token(device_id)
        self._refresh_devices()
        self.append_log(f"已撤销 {name or device_id} 的上传权限", level="err")


# =============================================================================
# 主窗口
# =============================================================================

class App(TkBase):
    def __init__(self, engine, home: Optional[str] = None, selftest: bool = False):
        super().__init__()
        self.engine = engine
        self.selftest = selftest
        self.identity = engine.Identity(Path(home).expanduser() if home else None)
        self.discover_pause = False

        self.title("快传")
        self.configure(bg=BG)
        self._set_icon()
        self.minsize(940, 640)
        self._center(WINDOW_W, WINDOW_H)

        self.recv_bridge = AsyncBridge("kc-recv")
        self.send_bridge = AsyncBridge("kc-send")
        self._pumping = True

        self._init_fonts()
        self._build()
        self._setup_dnd()
        self._pump()

        self.protocol("WM_DELETE_WINDOW", self.on_close)
        if not selftest:
            self.after(200, self.discover_devices)
            self.after(6000, self._auto_refresh)
            self.after(150, self._bring_front)

    def _bring_front(self) -> None:
        """从终端或 .app 启动时把窗口提到最前，避免"开了但没看见"。"""
        try:
            self.lift()
            self.attributes("-topmost", True)
            self.focus_force()
            self.after(400, lambda: self.attributes("-topmost", False))
        except Exception:
            pass

    # ---------------------------------------------------------------- 基础

    def _init_fonts(self) -> None:
        families = set(tkfont.families(self))
        family = FAMILY if FAMILY in families else "Helvetica Neue"
        self.f_title = tkfont.Font(family=family, size=20, weight="bold")
        self.f_sub = tkfont.Font(family=family, size=12)
        self.f_me_name = tkfont.Font(family=family, size=12, weight="bold")

    def _display_name(self) -> str:
        """侧栏宽度固定，长设备名按真实字宽截断，不让它顶到「改名」上。"""
        return elide(self.identity.name, self.f_me_name, RAIL_W - 36 - 6)

    def refresh_identity(self) -> None:
        """证书在首次启动接收端时才生成，指纹要等那之后才拿得到。"""
        self.me_name.configure(text=self._display_name())
        fp = (self.identity.fingerprint or "").replace("sha256:", "")[:16]
        self.me_fp.configure(text=f"指纹 {fp or '—'}")

    def _set_icon(self) -> None:
        """窗口图标。macOS 上 Dock 图标由 .app 包的 icns 决定，这里主要是兜底
        与跨平台一致；Tk 8.5 不支持 PNG，失败就静默跳过。"""
        for candidate in (Path(__file__).resolve().parent / "kuaichuan-icon.png",
                          Path.home() / "kuaichuan-icon.png"):
            if not candidate.is_file():
                continue
            try:
                self._icon_image = tk.PhotoImage(file=str(candidate))
                self.iconphoto(True, self._icon_image)
                self.iconname("快传")
            except Exception:
                pass
            return

    def _center(self, width: int, height: int) -> None:
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w = min(width, sw - 80)
        h = min(height, sh - 120)
        self.geometry(f"{w}x{h}+{max((sw - w) // 2, 0)}+{max((sh - h) // 4, 0)}")

    def _build(self) -> None:
        self.columnconfigure(0, weight=0)
        self.columnconfigure(1, weight=0)
        self.columnconfigure(2, weight=1)
        self.rowconfigure(0, weight=1)

        rail = tk.Frame(self, bg=SURFACE, width=RAIL_W)
        rail.grid(row=0, column=0, sticky="ns")
        rail.grid_propagate(False)
        rail.columnconfigure(0, weight=1)

        brand = tk.Frame(rail, bg=SURFACE)
        brand.grid(row=0, column=0, sticky="ew", padx=20, pady=(22, 18))
        tk.Label(brand, text="快传", bg=SURFACE, fg=TEXT, font=self.f_title,
                 anchor="w").pack(fill="x")
        tk.Label(brand, text="局域网直传 · 不经云端", bg=SURFACE, fg=FAINT,
                 font=(FAMILY, 10), anchor="w").pack(fill="x", pady=(2, 0))

        self.nav_send = NavItem(rail, "发送文件", lambda: self.show_page(0))
        self.nav_send.grid(row=1, column=0, sticky="ew", pady=(0, 2))
        self.nav_recv = NavItem(rail, "接收文件", lambda: self.show_page(1))
        self.nav_recv.grid(row=2, column=0, sticky="ew")

        rail.rowconfigure(3, weight=1)

        me = tk.Frame(rail, bg=SURFACE)
        me.grid(row=4, column=0, sticky="ew", padx=18, pady=(0, 16))
        tk.Frame(me, bg=BORDER, height=1).pack(fill="x", pady=(0, 12))

        head = tk.Frame(me, bg=SURFACE)
        head.pack(fill="x")
        head.columnconfigure(0, weight=1)
        tk.Label(head, text="本机", bg=SURFACE, fg=FAINT, font=(FAMILY, 10)).grid(
            row=0, column=0, sticky="w")
        Button(head, text="改名", kind="link", font=(FAMILY, 10), padx=2, pady=0,
               command=self.rename_device).grid(row=0, column=1, sticky="e")

        self.me_name = tk.Label(me, text=self._display_name(), bg=SURFACE, fg=TEXT,
                                font=self.f_me_name, anchor="w")
        self.me_name.pack(fill="x", pady=(5, 0))
        self.me_id = tk.Label(me, text=f"ID {self.identity.device_id}", bg=SURFACE,
                              fg=FAINT, font=(MONO, 10), anchor="w")
        self.me_id.pack(fill="x", pady=(4, 0))
        fp = (self.identity.fingerprint or "").replace("sha256:", "")[:16]
        self.me_fp = tk.Label(me, text=f"指纹 {fp or '—'}", bg=SURFACE, fg=FAINT,
                              font=(MONO, 10), anchor="w")
        self.me_fp.pack(fill="x", pady=(2, 0))

        tk.Frame(self, bg=BORDER, width=1).grid(row=0, column=1, sticky="ns")

        main = tk.Frame(self, bg=BG)
        main.grid(row=0, column=2, sticky="nsew")
        main.columnconfigure(0, weight=1)
        main.rowconfigure(1, weight=1)

        header = tk.Frame(main, bg=BG)
        header.grid(row=0, column=0, sticky="ew", padx=26, pady=(22, 14))
        self.page_title = tk.Label(header, text="发送文件", bg=BG, fg=TEXT,
                                   font=(FAMILY, 17, "bold"), anchor="w")
        self.page_title.pack(anchor="w")
        self.page_sub = tk.Label(header, text="", bg=BG, fg=MUTED,
                                 font=(FAMILY, 11), anchor="w")
        self.page_sub.pack(anchor="w", pady=(2, 0))

        body = tk.Frame(main, bg=BG)
        body.grid(row=1, column=0, sticky="nsew", padx=26, pady=(0, 10))
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)

        self.send_page = SendPage(body, self)
        self.recv_page = ReceivePage(body, self)
        for page in (self.send_page, self.recv_page):
            page.grid(row=0, column=0, sticky="nsew")

        bar = tk.Frame(main, bg=BG)
        bar.grid(row=2, column=0, sticky="ew")
        tk.Frame(bar, bg=BORDER, height=1).pack(fill="x")
        inner = tk.Frame(bar, bg=BG)
        inner.pack(fill="x", padx=26, pady=8)
        self.status_dot = tk.Canvas(inner, width=7, height=7, bg=BG,
                                    highlightthickness=0, bd=0)
        self._status_oval = self.status_dot.create_oval(0, 0, 7, 7, fill=FAINT, outline="")
        self.status_dot.pack(side="left", padx=(0, 7))
        self.status_label = tk.Label(inner, text="就绪", bg=BG, fg=MUTED, font=(FAMILY, 11))
        self.status_label.pack(side="left")
        self.engine_label = tk.Label(
            inner, text=f"v{self.engine.APP_VERSION} · SHA-256 校验已启用",
            bg=BG, fg=FAINT, font=(FAMILY, 10))
        self.engine_label.pack(side="right")

        self.show_page(0)

        self._last_size = (0, 0)
        self.bind("<Configure>", self._on_root_configure)
        self.after(80, self._refit_all)

        self.bind("<Command-o>", lambda _e: self.send_page.add_files())
        self.bind("<Command-Shift-O>", lambda _e: self.send_page.add_folder())
        self.bind("<Command-r>", lambda _e: self.discover_devices())
        self.bind("<Command-1>", lambda _e: self.show_page(0))
        self.bind("<Command-2>", lambda _e: self.show_page(1))
        self.bind("<Command-Return>", lambda _e: self.send_page.start_send())

    def show_page(self, index: int) -> None:
        self._current_page = index
        if index == 0:
            self.send_page.tkraise()
            self.nav_send.set_active(True)
            self.nav_recv.set_active(False)
            self.page_title.configure(text="发送文件")
            self.page_sub.configure(text="选择文件，点一下发出去。接收端会校验 SHA-256。")
        else:
            self.recv_page.tkraise()
            self.nav_send.set_active(False)
            self.nav_recv.set_active(True)
            self.recv_page.tick()
            self.recv_page._refresh_devices()
            self.page_title.configure(text="接收文件")
            self.page_sub.configure(text="把配对码给对方，文件落在本机。窗口关掉就停止接收。")

    # ---------------------------------------------------------------- 拖拽

    def _on_root_configure(self, event) -> None:
        if event.widget is not self:
            return
        size = (event.width, event.height)
        if size == self._last_size:
            return
        self._last_size = size
        self.after_idle(self._refit_all)

    def schedule_refit(self) -> None:
        """新增行/卡片后等布局落定再重算一次省略文本。"""
        self.after_idle(self._refit_all)

    def _refit_all(self) -> None:
        """窗口尺寸变化后统一重算一次省略文本。

        分散在各控件的 <Configure> 里做会形成"文本变短→宽度变大→文本变长"的
        反馈环；改成由窗口统一驱动，只跑一遍。
        先 update_idletasks 让 grid 完成本轮几何计算，否则拿到的还是旧坐标。
        """
        try:
            self.update_idletasks()
            for row in self.send_page.rows.values():
                row.fit_name()
            for card in self.send_page.cards:
                card.fit_name()
            self.send_page._fit_action_text()
        except Exception:
            pass

    def _setup_dnd(self) -> None:
        if not DND_OK:
            return
        try:
            self.drop_target_register(DND_FILES)
            self.dnd_bind("<<Drop>>", self._on_drop)
            self.dnd_bind("<<DropEnter>>", self._on_drag_enter)
            self.dnd_bind("<<DropLeave>>", self._on_drag_leave)
        except Exception:
            pass

    def _on_drag_enter(self, _event):
        if not self._pumping:
            return "refuse"
        if getattr(self, "_current_page", 0) != 0:
            self.show_page(0)   # 拖到接收页时自动切回来，让落点可见
        self.send_page.show_drop_hint(True)
        return "copy"

    def _on_drag_leave(self, _event):
        self.send_page.show_drop_hint(False)
        return "copy"

    def _on_drop(self, event):
        self.send_page.show_drop_hint(False)
        try:
            paths = [p for p in self.tk.splitlist(event.data) if p]
        except Exception:
            paths = [event.data] if event.data else []
        if paths and not self.send_page._busy:
            self.show_page(0)
            self.send_page.add_paths(paths)
            self.toast(f"已加入 {len(paths)} 项，点「开始发送」")
        return "copy"

    # ---------------------------------------------------------------- 设备发现

    def discover_devices(self) -> None:
        if getattr(self, "_discovering", False):
            return
        self._discovering = True
        fut = self.send_bridge.submit(self._discover())
        fut.add_done_callback(lambda f: self.send_bridge.post(self._discovered, f))

    async def _discover(self):
        return await self.engine.discover(timeout=1.4, device_id=self.identity.device_id)

    def _discovered(self, fut: Future) -> None:
        self._discovering = False
        exc = fut.exception()
        if exc is not None:
            self.send_page.set_devices([])
            return
        peers = [p for p in (fut.result() or []) if p.device_id != self.identity.device_id]
        self.send_page.set_devices(peers)

    def _auto_refresh(self) -> None:
        if not self._pumping:
            return
        if not self.discover_pause and not self.send_page._busy:
            self.discover_devices()
        self.after(6000, self._auto_refresh)

    # ---------------------------------------------------------------- 状态

    def set_status(self, text: str, dot: str = FAINT) -> None:
        self.status_label.configure(text=text)
        self.status_dot.itemconfigure(self._status_oval, fill=dot)

    def toast(self, text: str, error: bool = False) -> None:
        self.set_status(text, DANGER if error else OK)

    def local_ip(self) -> str:
        return self.engine.local_ip()

    def rename_device(self) -> None:
        dlg = PromptDialog(self, "修改设备名", "对方在设备列表里看到的就是这个名字。",
                           initial=self.identity.name)
        self.wait_window(dlg)
        if dlg.value and dlg.value != self.identity.name:
            self.identity.rename(dlg.value)
            self.me_name.configure(text=self._display_name())
            self.toast(f"设备名已改为 {self.identity.name}")

    # ---------------------------------------------------------------- 生命周期

    def _pump(self) -> None:
        if not self._pumping:
            return
        self.recv_bridge.drain()
        self.send_bridge.drain()
        try:
            self._tick_once()
        except Exception:
            import traceback
            traceback.print_exc()
        self.after(40, self._pump)

    def _tick_once(self) -> None:
        now = time.monotonic()
        if now - getattr(self, "_last_tick", 0) >= 0.5:
            self._last_tick = now
            self.recv_page.tick()

    def on_close(self) -> None:
        self._pumping = False
        try:
            if self.recv_page.receiver is not None:
                fut = self.recv_bridge.submit(self.recv_page._stop_recv())
                fut.result(timeout=2.0)
        except Exception:
            pass
        try:
            self.recv_bridge.shutdown()
            self.send_bridge.shutdown()
        except Exception:
            pass
        self.destroy()


class NavItem(tk.Frame):
    def __init__(self, master, text: str, command: Callable[[], None]):
        super().__init__(master, bg=SURFACE, cursor="hand2")
        self.columnconfigure(1, weight=1)
        self._command = command
        self._active = False

        self.indicator = tk.Frame(self, bg=SURFACE, width=3)
        self.indicator.grid(row=0, column=0, sticky="ns")
        self.label = tk.Label(self, text=text, bg=SURFACE, fg=MUTED,
                              font=(FAMILY, 13), anchor="w", padx=16, pady=9,
                              cursor="hand2")
        self.label.grid(row=0, column=1, sticky="ew")

        for widget in (self, self.label, self.indicator):
            widget.bind("<Button-1>", lambda _e: self._command())
            widget.bind("<Enter>", self._enter)
            widget.bind("<Leave>", self._leave)

    def _enter(self, _e=None) -> None:
        if not self._active:
            self.configure(bg="#F7F8FA")
            self.label.configure(bg="#F7F8FA")

    def _leave(self, _e=None) -> None:
        if not self._active:
            self.configure(bg=SURFACE)
            self.label.configure(bg=SURFACE)

    def set_active(self, active: bool) -> None:
        self._active = active
        bg = ACCENT_SOFT if active else SURFACE
        self.configure(bg=bg)
        self.label.configure(bg=bg, fg=ACCENT if active else MUTED,
                             font=(FAMILY, 13, "bold") if active else (FAMILY, 13))
        self.indicator.configure(bg=ACCENT if active else bg)


# =============================================================================
# 自检：不依赖肉眼，直接读控件几何
# =============================================================================

def run_selftest(app: App) -> int:
    app.update_idletasks()
    app.update()
    app.update_idletasks()
    app.update()

    checks = [
        ("侧栏", app.winfo_children()[0]),
        ("发送页", app.send_page),
        ("接收页", app.recv_page),
        ("发送按钮", app.send_page.send_btn),
        ("文件区", app.send_page.file_list),
        ("设备区", app.send_page.devices),
        ("接收按钮", app.recv_page.toggle_btn),
        ("记录区", app.recv_page.log),
    ]
    ok = True
    print(f"{'控件':<10}{'宽':>8}{'高':>8}{'x':>7}{'y':>7}")
    for name, widget in checks:
        w, h = widget.winfo_width(), widget.winfo_height()
        x, y = widget.winfo_rootx(), widget.winfo_rooty()
        flag = "" if (w > 20 and h > 10) else "  <-- 异常"
        if flag:
            ok = False
        print(f"{name:<10}{w:>8}{h:>8}{x:>7}{y:>7}{flag}")

    print(f"\n窗口尺寸 {app.winfo_width()}x{app.winfo_height()}")
    print("布局自检:", "通过" if ok else "存在异常")
    app._pumping = False
    app.destroy()
    return 0 if ok else 1


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="快传 · macOS 图形界面")
    parser.add_argument("--engine", help="引擎文件路径，默认同目录的 kuaichuan-mac.py")
    parser.add_argument("--home", help="配置目录，默认 ~/.kuaichuan")
    parser.add_argument("--selftest", action="store_true", help="构建界面并输出布局几何后退出")
    parser.add_argument("--page", type=int, choices=(1, 2), default=1,
                        help="启动后显示第几页：1 发送，2 接收")
    args = parser.parse_args(argv)

    # 苹果自带的 Tk 8.5 已弃用，且与当前布局组合会让 Tcl 的几何计算陷入死循环
    # （表现为窗口出现后立刻无响应）。宁可明确拒绝，也不给出一个卡死的界面。
    if float(tk.TclVersion) < 8.6:
        message = (f"快传界面需要 Tk 8.6 或更高版本，当前为 Tk {tk.TclVersion}。\n"
                   "推荐执行：brew install python-tk@3.15\n"
                   "或安装 python.org 的官方 Python（自带 Tk 8.6+）。")
        print(message, file=sys.stderr)
        if not sys.stdout.isatty():
            try:
                import subprocess
                subprocess.run(
                    ["osascript", "-e",
                     'display alert "无法启动快传" message '
                     '"需要 Tk 8.6 或更高版本。请执行 brew install python-tk@3.15。" '
                     "as critical"],
                    check=False)
            except Exception:
                pass
        return 2

    engine = load_engine(find_engine(args.engine))
    app = App(engine, home=args.home, selftest=args.selftest)
    if args.selftest:
        return run_selftest(app)
    if args.page == 2:
        app.show_page(1)
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
