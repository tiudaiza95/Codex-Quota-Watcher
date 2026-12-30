"""iOS 18 Dark Mode Desktop GUI + System Tray app for Codex Quota Watcher."""

from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import datetime
import json
import math
from pathlib import Path
import queue
import sys
import threading
import time
from tkinter import filedialog
import traceback
from typing import Any
import winsound

import customtkinter as ctk
from PIL import Image, ImageDraw
import pystray

import codex_quota_watcher as cw

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
ICON_ICO_PATH = BASE_DIR / "app_icon.ico"
ICON_PNG_PATH = BASE_DIR / "app_icon.png"
GUI_ERROR_LOG = BASE_DIR / "gui_error.log"

# iOS 18 Dark Mode Design Tokens
IOS_BG = "#000000"
IOS_CARD = "#1C1C1E"
IOS_CARD_ALT = "#242426"
IOS_INSET = "#0E0E10"
IOS_ELEVATED = "#2C2C2E"
IOS_HOVER = "#3A3A3C"
IOS_DOCK = "#161618"
IOS_SEP = "#2C2C2E"

IOS_BLUE = "#0A84FF"
IOS_BLUE_HOVER = "#0071E3"
IOS_GREEN = "#30D158"
IOS_GREEN_HOVER = "#24B84A"
IOS_AMBER = "#FF9F0A"
IOS_AMBER_HOVER = "#E08900"
IOS_RED = "#FF453A"
IOS_RED_HOVER = "#D9382E"

IOS_TEXT = "#FFFFFF"
IOS_TEXT_SOFT = "#E5E5EA"
IOS_SUB = "#8E8E93"
IOS_MUTED = "#636366"
IOS_BORDER_SUBTLE = "#28282B"
IOS_CYAN = "#64D2FF"

IOS_ICON_NAMES = (
    "chevron_down",
    "chevron_right",
    "pin",
    "pause",
    "play",
    "scan",
    "send",
    "open_app",
    "tab_home",
    "tab_prompt",
    "tab_history",
    "tab_settings",
)


def _draw_rounded_cap(draw: ImageDraw.ImageDraw, x: float, y: float, r: float, color: str) -> None:
    draw.ellipse((x - r, y - r, x + r, y + r), fill=color)


def _draw_thick_polyline(
    draw: ImageDraw.ImageDraw,
    pts: list[tuple[float, float]],
    color: str,
    width: float,
    closed: bool = False,
) -> None:
    w_int = max(1, int(round(width)))
    r = width / 2.0
    seq = list(pts) + ([pts[0]] if closed else [])
    for i in range(len(seq) - 1):
        draw.line([seq[i], seq[i + 1]], fill=color, width=w_int)
    for x, y in pts:
        _draw_rounded_cap(draw, x, y, r, color)


def make_ios_icon(name: str, color: str, size: int = 20) -> ctk.CTkImage:
    """Render a crisp 4x-supersampled SF-Symbol-inspired vector icon as a CTkImage."""
    scale = 4
    s = size * scale
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    stroke = max(2.0, s * 0.095)

    def P(nx: float, ny: float) -> tuple[float, float]:
        return (nx * s, ny * s)

    if name == "chevron_down":
        _draw_thick_polyline(draw, [P(0.24, 0.38), P(0.50, 0.64), P(0.76, 0.38)], color, stroke * 1.05)
    elif name == "chevron_right":
        _draw_thick_polyline(draw, [P(0.38, 0.24), P(0.64, 0.50), P(0.38, 0.76)], color, stroke * 1.1)
    elif name == "pin":
        # Monochrome SF-Symbol pushpin: head, tapered shaft, collar crossbar, needle
        draw.rounded_rectangle([0.34 * s, 0.14 * s, 0.66 * s, 0.27 * s], radius=0.05 * s, fill=color)
        draw.polygon([P(0.39, 0.26), P(0.61, 0.26), P(0.64, 0.52), P(0.36, 0.52)], fill=color)
        _draw_thick_polyline(draw, [P(0.24, 0.54), P(0.76, 0.54)], color, stroke * 1.05)
        _draw_thick_polyline(draw, [P(0.50, 0.54), P(0.50, 0.87)], color, stroke * 0.95)
    elif name == "pause":
        rad = 0.06 * s
        draw.rounded_rectangle([0.30 * s, 0.21 * s, 0.43 * s, 0.79 * s], radius=rad, fill=color)
        draw.rounded_rectangle([0.57 * s, 0.21 * s, 0.70 * s, 0.79 * s], radius=rad, fill=color)
    elif name == "play":
        tri = [P(0.32, 0.21), P(0.76, 0.50), P(0.32, 0.79)]
        draw.polygon(tri, fill=color)
        _draw_thick_polyline(draw, tri, color, stroke * 0.7, closed=True)
    elif name == "scan":
        draw.ellipse([0.16 * s, 0.16 * s, 0.68 * s, 0.68 * s], outline=color, width=max(1, int(round(stroke))))
        _draw_thick_polyline(draw, [P(0.62, 0.62), P(0.84, 0.84)], color, stroke * 1.05)
    elif name == "send":
        _draw_thick_polyline(draw, [P(0.23, 0.77), P(0.74, 0.26)], color, stroke)
        _draw_thick_polyline(draw, [P(0.38, 0.26), P(0.74, 0.26), P(0.74, 0.62)], color, stroke)
    elif name == "open_app":
        _draw_thick_polyline(draw, [P(0.52, 0.24), P(0.22, 0.24), P(0.22, 0.78), P(0.76, 0.78), P(0.76, 0.48)], color, stroke * 0.95)
        _draw_thick_polyline(draw, [P(0.46, 0.54), P(0.80, 0.20)], color, stroke * 0.95)
        _draw_thick_polyline(draw, [P(0.56, 0.20), P(0.80, 0.20), P(0.80, 0.44)], color, stroke * 0.95)
    elif name == "tab_home":
        _draw_thick_polyline(draw, [P(0.16, 0.48), P(0.50, 0.18), P(0.84, 0.48)], color, stroke)
        _draw_thick_polyline(draw, [P(0.25, 0.43), P(0.25, 0.82), P(0.75, 0.82), P(0.75, 0.43)], color, stroke)
        _draw_thick_polyline(draw, [P(0.43, 0.82), P(0.43, 0.60), P(0.57, 0.60), P(0.57, 0.82)], color, stroke * 0.85)
    elif name == "tab_prompt":
        _draw_thick_polyline(draw, [P(0.56, 0.22), P(0.22, 0.22), P(0.22, 0.80), P(0.80, 0.80), P(0.80, 0.46)], color, stroke * 0.92)
        _draw_thick_polyline(draw, [P(0.44, 0.56), P(0.82, 0.18)], color, stroke * 1.05)
    elif name == "tab_history":
        draw.ellipse([0.15 * s, 0.15 * s, 0.85 * s, 0.85 * s], outline=color, width=max(1, int(round(stroke))))
        _draw_thick_polyline(draw, [P(0.50, 0.30), P(0.50, 0.52), P(0.66, 0.61)], color, stroke * 0.95)
    elif name == "tab_settings":
        cx, cy = 0.50 * s, 0.50 * s
        for i in range(8):
            ang = i * (math.pi / 4.0)
            x1 = cx + math.cos(ang) * 0.25 * s
            y1 = cy + math.sin(ang) * 0.25 * s
            x2 = cx + math.cos(ang) * 0.37 * s
            y2 = cy + math.sin(ang) * 0.37 * s
            _draw_thick_polyline(draw, [(x1, y1), (x2, y2)], color, stroke * 1.25)
        draw.ellipse([0.23 * s, 0.23 * s, 0.77 * s, 0.77 * s], outline=color, width=max(1, int(round(stroke * 1.05))))
        draw.ellipse([0.39 * s, 0.39 * s, 0.61 * s, 0.61 * s], outline=color, width=max(1, int(round(stroke * 0.85))))

    small = img.resize((size, size), resample=Image.Resampling.LANCZOS)
    return ctk.CTkImage(light_image=small, dark_image=small, size=(size, size))

STATUS_META: dict[str, tuple[str, str]] = {
    "STARTING": (IOS_BLUE, "Khởi động"),
    "WATCHING": (IOS_GREEN, "Đang canh"),
    "COUNTDOWN": (IOS_BLUE, "Đếm ngược"),
    "SLEEPING": (IOS_CYAN, "Ngủ S3"),
    "CLI_RUNNING": (IOS_CYAN, "CLI đang chạy"),
    "BUFFER": (IOS_AMBER, "Đệm an toàn"),
    "UNLOCKING": (IOS_AMBER, "Chờ mở khóa"),
    "PAUSED": (IOS_SUB, "Tạm dừng"),
    "WAITING_WINDOW": (IOS_RED, "Chờ cửa sổ"),
}


def play_gentle_chime(kind: str) -> None:
    """Play a gentle chime in a background thread without blocking UI."""

    def _play() -> None:
        try:
            if kind == "success":
                winsound.Beep(880, 140)
                winsound.Beep(1175, 180)
                winsound.Beep(1568, 240)
            else:
                winsound.Beep(740, 160)
                winsound.Beep(587, 200)
        except Exception:
            pass

    threading.Thread(target=_play, daemon=True).start()


def _rects_intersect(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    return not (a[2] <= b[0] or a[0] >= b[2] or a[3] <= b[1] or a[1] >= b[3])


def _get_hwnd_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    try:
        rect = cw.RECT()
        if cw.user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
    except Exception:
        pass
    return None


class CodexWatcherApp(ctk.CTk):
    """Compact iOS 18 Dark Mode control panel & tray watcher for Codex / Antigravity / Custom windows."""

    def __init__(
        self,
        config_path: Path = CONFIG_PATH,
        start_engine: bool = True,
        start_tray: bool = True,
        smoke_test: bool = False,
    ) -> None:
        super().__init__()
        cw.init_dpi_awareness()

        self.config_path = config_path
        self.config_data: dict[str, Any] = cw.load_config(self.config_path)
        self.logger = cw.setup_logging(self.config_data.get("log_file"))
        self.smoke_test = smoke_test
        self._closing = False
        self._tray_notified_once = False
        self._tray_icon: pystray.Icon | None = None
        self._ui_queue: queue.Queue[tuple[str, tuple[Any, ...]]] = queue.Queue()

        self._current_wake_dt: datetime.datetime | None = None
        self._countdown_total_seconds: float = 0.0
        self._status_code: str = "WATCHING"
        self._was_visible_before_ocr = False
        self._always_on_top = False
        self._active_tab = "home"
        self._active_hist_seg = "Hôm nay"
        self._toast_after_id: str | None = None
        self._poll_after_id: str | None = None
        self._tick_after_id: str | None = None
        self._last_diag: dict[str, Any] = {}
        self._preflight_win: ctk.CTkToplevel | None = None

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title("Codex Quota Watcher")
        self.configure(fg_color=IOS_BG)

        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        win_w = 416
        win_h = min(730, max(600, screen_h - 84))
        self.minsize(388, min(600, win_h))
        pos_x = max(12, screen_w - win_w - 18)
        pos_y = max(8, min(18, (screen_h - win_h) // 3))
        self.geometry(f"{win_w}x{win_h}+{pos_x}+{pos_y}")

        if ICON_ICO_PATH.exists():
            try:
                self.iconbitmap(str(ICON_ICO_PATH))
            except Exception:
                pass

        self.engine = cw.WatcherEngine(
            config=self.config_data,
            logger=self.logger,
            config_path=self.config_path,
            on_status=lambda code, title, sub, wake, cnt: self._enqueue("status", code, title, sub, wake, cnt),
            on_log=lambda lvl, msg: self._enqueue("log", lvl, msg),
            on_notify=lambda title, msg, kind: self._enqueue("notify", title, msg, kind),
            on_history_update=lambda: self._enqueue("history"),
            on_scan_result=lambda diag: self._enqueue("diag", diag),
            on_quota_update=lambda info: self._enqueue("quota", info),
            before_ocr_capture=self._before_ocr_capture_from_worker,
            after_ocr_capture=self._after_ocr_capture_from_worker,
        )

        self._build_ui()
        self._load_config_into_widgets()
        self._refresh_history_view()
        self._render_diagnostic(self.engine.get_last_diagnostic())
        try:
            init_q = cw.quota_snapshot_to_dict(cw.read_codex_local_quota(self.config_data), self.config_data)
            self._render_quota_telemetry(init_q)
        except Exception:
            self._render_quota_telemetry({"available": False})
        self.protocol("WM_DELETE_WINDOW", self._on_window_close)

        if smoke_test:
            self.withdraw()

        if start_tray and ICON_PNG_PATH.exists():
            self._start_tray_icon()

        if start_engine:
            self.engine.start()

        self._poll_after_id = self.after(150, self._poll_ui_queue)
        if self._tick_after_id is not None:
            try:
                self.after_cancel(self._tick_after_id)
            except Exception:
                pass
            self._tick_after_id = None
        self._tick_after_id = self.after(300, self._tick_countdown_label)

    # ------------------------------------------------------------------ UI Build
    def _enqueue(self, kind: str, *args: Any) -> None:
        self._ui_queue.put((kind, args))

    def _font(self, size: int, weight: str = "normal", family: str = "Segoe UI") -> ctk.CTkFont:
        return ctk.CTkFont(family=family, size=size, weight=weight)

    def _build_icons(self) -> None:
        self._icons: dict[str, ctk.CTkImage] = {
            "chevron_down": make_ios_icon("chevron_down", IOS_TEXT_SOFT, size=18),
            "chevron_right_blue": make_ios_icon("chevron_right", IOS_BLUE, size=13),
            "pin_idle": make_ios_icon("pin", IOS_TEXT_SOFT, size=16),
            "pin_active": make_ios_icon("pin", IOS_TEXT, size=16),
            "pause_dark": make_ios_icon("pause", "#000000", size=18),
            "play_dark": make_ios_icon("play", "#000000", size=18),
            "scan_blue": make_ios_icon("scan", IOS_BLUE, size=20),
            "send_green": make_ios_icon("send", IOS_GREEN, size=20),
            "open_white": make_ios_icon("open_app", IOS_TEXT, size=20),
            "tab_home_on": make_ios_icon("tab_home", IOS_BLUE, size=18),
            "tab_home_off": make_ios_icon("tab_home", IOS_SUB, size=18),
            "tab_prompt_on": make_ios_icon("tab_prompt", IOS_BLUE, size=18),
            "tab_prompt_off": make_ios_icon("tab_prompt", IOS_SUB, size=18),
            "tab_history_on": make_ios_icon("tab_history", IOS_BLUE, size=18),
            "tab_history_off": make_ios_icon("tab_history", IOS_SUB, size=18),
            "tab_settings_on": make_ios_icon("tab_settings", IOS_BLUE, size=18),
            "tab_settings_off": make_ios_icon("tab_settings", IOS_SUB, size=18),
        }

    def _build_ui(self) -> None:
        self._build_icons()
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

        # Page container above bottom dock
        self.page_host = ctk.CTkFrame(self, fg_color=IOS_BG, corner_radius=0)
        self.page_host.grid(row=0, column=0, sticky="nsew")
        self.page_host.grid_rowconfigure(0, weight=1)
        self.page_host.grid_columnconfigure(0, weight=1)

        self.pages: dict[str, ctk.CTkFrame] = {}
        self.pages["home"] = self._build_home_page(self.page_host)
        self.pages["prompt"] = self._build_prompt_page(self.page_host)
        self.pages["history"] = self._build_history_page(self.page_host)
        self.pages["settings"] = self._build_settings_page(self.page_host)

        # Floating transient toast pill
        self.toast_label = ctk.CTkLabel(
            self,
            text="",
            font=self._font(12, "bold"),
            fg_color=IOS_GREEN,
            text_color="#000000",
            corner_radius=14,
            height=28,
            padx=14,
        )

        # Bottom iOS Tab Dock
        dock_wrap = ctk.CTkFrame(self, fg_color=IOS_DOCK, corner_radius=0, height=56)
        dock_wrap.grid(row=1, column=0, sticky="ew")
        dock_wrap.grid_propagate(False)

        ctk.CTkFrame(dock_wrap, fg_color=IOS_SEP, height=1, corner_radius=0).pack(fill="x", side="top")

        dock_inner = ctk.CTkFrame(dock_wrap, fg_color="transparent")
        dock_inner.pack(fill="both", expand=True, padx=6, pady=(3, 4))
        for i in range(4):
            dock_inner.grid_columnconfigure(i, weight=1)

        self._nav_buttons: dict[str, ctk.CTkButton] = {}
        nav_items = [
            ("home", "Trang chủ"),
            ("prompt", "Prompt"),
            ("history", "Lịch sử"),
            ("settings", "Cài đặt"),
        ]
        for idx, (key, label) in enumerate(nav_items):
            btn = ctk.CTkButton(
                dock_inner,
                text=label,
                image=self._icons[f"tab_{key}_off"],
                compound="top",
                height=46,
                corner_radius=12,
                fg_color="transparent",
                hover_color="#1F1F22",
                text_color=IOS_SUB,
                font=self._font(10, "bold"),
                command=lambda k=key: self._switch_tab(k),
            )
            btn.grid(row=0, column=idx, sticky="nsew", padx=2)
            self._nav_buttons[key] = btn

        self._switch_tab("home")

    def _switch_tab(self, key: str) -> None:
        self._active_tab = key
        for name, frame in self.pages.items():
            if name == key:
                frame.grid(row=0, column=0, sticky="nsew")
            else:
                frame.grid_forget()
        for name, btn in self._nav_buttons.items():
            if name == key:
                btn.configure(text_color=IOS_BLUE, fg_color="transparent", image=self._icons[f"tab_{name}_on"])
            else:
                btn.configure(text_color=IOS_SUB, fg_color="transparent", image=self._icons[f"tab_{name}_off"])

    def _show_toast(self, text: str, color: str = IOS_GREEN) -> None:
        if self._closing:
            return
        if self._toast_after_id is not None:
            try:
                self.after_cancel(self._toast_after_id)
            except Exception:
                pass
            self._toast_after_id = None
        self.toast_label.configure(text=text, fg_color=color, text_color="#000000" if color != IOS_RED else "#FFFFFF")
        self.toast_label.place(relx=0.5, rely=0.89, anchor="center")
        self.toast_label.lift()

        def _hide() -> None:
            self._toast_after_id = None
            try:
                self.toast_label.place_forget()
            except Exception:
                pass

        self._toast_after_id = self.after(2000, _hide)

    # ------------------------------------------------------------------ TAB 1: HOME
    def _build_home_page(self, parent: Any) -> ctk.CTkFrame:
        page = ctk.CTkFrame(parent, fg_color=IOS_BG, corner_radius=0)

        # Large Title Header
        hdr = ctk.CTkFrame(page, fg_color="transparent")
        hdr.pack(fill="x", padx=14, pady=(10, 6))

        title_col = ctk.CTkFrame(hdr, fg_color="transparent")
        title_col.pack(side="left")
        ctk.CTkLabel(
            title_col,
            text="Quota Watcher",
            font=self._font(22, "bold"),
            text_color=IOS_TEXT,
        ).pack(anchor="w")
        ctk.CTkLabel(
            title_col,
            text="Tự động canh hồi & tiếp tục tác vụ",
            font=self._font(11),
            text_color=IOS_SUB,
        ).pack(anchor="w")

        icon_bar = ctk.CTkFrame(hdr, fg_color="transparent")
        icon_bar.pack(side="right", pady=(4, 0))

        self.pin_btn = ctk.CTkButton(
            icon_bar,
            text="",
            image=self._icons["pin_idle"],
            width=34,
            height=34,
            corner_radius=17,
            fg_color=IOS_CARD,
            hover_color=IOS_ELEVATED,
            border_width=1,
            border_color=IOS_BORDER_SUBTLE,
            command=self._toggle_always_on_top,
        )
        self.pin_btn.pack(side="left", padx=(0, 6))

        self.tray_btn = ctk.CTkButton(
            icon_bar,
            text="",
            image=self._icons["chevron_down"],
            width=34,
            height=34,
            corner_radius=17,
            fg_color=IOS_CARD,
            hover_color=IOS_ELEVATED,
            border_width=1,
            border_color=IOS_BORDER_SUBTLE,
            command=self._hide_to_tray,
        )
        self.tray_btn.pack(side="left")

        # Live Activity Hero Card
        hero = ctk.CTkFrame(
            page,
            fg_color=IOS_CARD,
            corner_radius=20,
            border_width=1,
            border_color=IOS_BORDER_SUBTLE,
        )
        hero.pack(fill="x", padx=14, pady=(0, 8))

        top_row = ctk.CTkFrame(hero, fg_color="transparent")
        top_row.pack(fill="x", padx=12, pady=(10, 2))

        status_pill = ctk.CTkFrame(
            top_row,
            fg_color=IOS_ELEVATED,
            corner_radius=12,
            border_width=1,
            border_color="#38383A",
        )
        status_pill.pack(side="left")
        self.dot_label = ctk.CTkLabel(
            status_pill,
            text="●",
            font=self._font(11),
            text_color=IOS_GREEN,
            width=12,
        )
        self.dot_label.pack(side="left", padx=(9, 4), pady=3)
        self.status_label = ctk.CTkLabel(
            status_pill,
            text="Đang canh quota",
            font=self._font(11, "bold"),
            text_color=IOS_TEXT,
        )
        self.status_label.pack(side="left", padx=(0, 9), pady=3)

        self.mode_pill = ctk.CTkLabel(
            top_row,
            text="Telemetry + OCR",
            font=self._font(10, "bold"),
            text_color=IOS_CYAN,
            fg_color="#162230",
            corner_radius=10,
            padx=8,
            pady=3,
        )
        self.mode_pill.pack(side="right")

        target_pill_wrap = ctk.CTkFrame(
            hero,
            fg_color="#122133",
            corner_radius=10,
            border_width=1,
            border_color="#1E3A5F",
        )
        target_pill_wrap.pack(anchor="w", padx=12, pady=(5, 1))
        self.target_badge = ctk.CTkLabel(
            target_pill_wrap,
            text="Mục tiêu: Codex • Chế độ OCR",
            font=self._font(10, "bold"),
            text_color=IOS_BLUE,
            fg_color="transparent",
            padx=9,
            pady=2,
        )
        self.target_badge.pack()

        self.countdown_label = ctk.CTkLabel(
            hero,
            text="00:00:00",
            font=self._font(38, "bold", family="Consolas"),
            text_color=IOS_GREEN,
        )
        self.countdown_label.pack(pady=(5, 2))

        self.countdown_progress = ctk.CTkProgressBar(
            hero,
            height=4,
            corner_radius=2,
            fg_color="#2A2A2E",
            progress_color=IOS_GREEN,
        )
        self.countdown_progress.set(1.0)
        self.countdown_progress.pack(fill="x", padx=16, pady=(0, 6))

        self.subtitle_label = ctk.CTkLabel(
            hero,
            text="Đang quét kép (Telemetry + OCR)...",
            font=self._font(11),
            text_color=IOS_SUB,
            wraplength=350,
            justify="center",
        )
        self.subtitle_label.pack(padx=12, pady=(0, 8))

        # Live 5-hour & Weekly Quota Telemetry Strip
        quota_strip = ctk.CTkFrame(
            hero,
            fg_color=IOS_INSET,
            corner_radius=14,
            border_width=1,
            border_color="#262629",
        )
        quota_strip.pack(fill="x", padx=12, pady=(0, 8))
        quota_strip.grid_columnconfigure(0, weight=1)
        quota_strip.grid_columnconfigure(1, weight=0)
        quota_strip.grid_columnconfigure(2, weight=1)

        q5 = ctk.CTkFrame(quota_strip, fg_color="transparent")
        q5.grid(row=0, column=0, padx=(10, 8), pady=8, sticky="ew")
        q5_top = ctk.CTkFrame(q5, fg_color="transparent")
        q5_top.pack(fill="x")
        ctk.CTkLabel(q5_top, text="Hạn mức 5 giờ", font=self._font(10, "bold"), text_color=IOS_SUB).pack(side="left")
        self.five_hour_val_lbl = ctk.CTkLabel(q5_top, text="—", font=self._font(11, "bold"), text_color=IOS_TEXT_SOFT)
        self.five_hour_val_lbl.pack(side="right")
        self.five_hour_bar = ctk.CTkProgressBar(q5, height=5, corner_radius=3, fg_color=IOS_ELEVATED, progress_color=IOS_GREEN)
        self.five_hour_bar.set(0.0)
        self.five_hour_bar.pack(fill="x", pady=(4, 3))
        self.five_hour_reset_lbl = ctk.CTkLabel(q5, text="Hồi: —", font=self._font(10), text_color=IOS_MUTED, anchor="w")
        self.five_hour_reset_lbl.pack(fill="x")

        ctk.CTkFrame(quota_strip, fg_color="#262629", width=1).grid(row=0, column=1, sticky="ns", pady=9)

        qw = ctk.CTkFrame(quota_strip, fg_color="transparent")
        qw.grid(row=0, column=2, padx=(8, 10), pady=8, sticky="ew")
        qw_top = ctk.CTkFrame(qw, fg_color="transparent")
        qw_top.pack(fill="x")
        ctk.CTkLabel(qw_top, text="Hạn mức tuần", font=self._font(10, "bold"), text_color=IOS_SUB).pack(side="left")
        self.weekly_val_lbl = ctk.CTkLabel(qw_top, text="—", font=self._font(11, "bold"), text_color=IOS_TEXT_SOFT)
        self.weekly_val_lbl.pack(side="right")
        self.weekly_bar = ctk.CTkProgressBar(qw, height=5, corner_radius=3, fg_color=IOS_ELEVATED, progress_color=IOS_BLUE)
        self.weekly_bar.set(0.0)
        self.weekly_bar.pack(fill="x", pady=(4, 3))
        self.weekly_reset_lbl = ctk.CTkLabel(qw, text="Hồi: —", font=self._font(10), text_color=IOS_MUTED, anchor="w")
        self.weekly_reset_lbl.pack(fill="x")

        metrics_row = ctk.CTkFrame(hero, fg_color="transparent")
        metrics_row.pack(fill="x", padx=12, pady=(0, 10))
        metrics_row.grid_columnconfigure(0, weight=1)
        metrics_row.grid_columnconfigure(1, weight=1)

        sess_wrap = ctk.CTkFrame(metrics_row, fg_color=IOS_INSET, corner_radius=10, border_width=1, border_color="#262629")
        sess_wrap.grid(row=0, column=0, padx=(0, 4), sticky="ew")
        self.session_pill = ctk.CTkLabel(
            sess_wrap,
            text="Phiên: 0 / 10",
            font=self._font(11, "bold"),
            fg_color="transparent",
            text_color=IOS_TEXT_SOFT,
            height=26,
        )
        self.session_pill.pack(fill="x", padx=6, pady=1)

        today_wrap = ctk.CTkFrame(metrics_row, fg_color=IOS_INSET, corner_radius=10, border_width=1, border_color="#262629")
        today_wrap.grid(row=0, column=1, padx=(4, 0), sticky="ew")
        self.today_pill = ctk.CTkLabel(
            today_wrap,
            text="Hôm nay: 0 lần",
            font=self._font(11, "bold"),
            fg_color="transparent",
            text_color=IOS_GREEN,
            height=26,
        )
        self.today_pill.pack(fill="x", padx=6, pady=1)

        # Primary Action Pill CTA
        self.toggle_btn = ctk.CTkButton(
            page,
            text="  Tạm dừng canh",
            image=self._icons["pause_dark"],
            compound="left",
            height=44,
            corner_radius=22,
            fg_color=IOS_AMBER,
            hover_color=IOS_AMBER_HOVER,
            text_color="#000000",
            font=self._font(14, "bold"),
            command=self._on_toggle_pause,
        )
        self.toggle_btn.pack(fill="x", padx=14, pady=(0, 8))

        # 3 Control Center Tiles
        tiles = ctk.CTkFrame(page, fg_color="transparent")
        tiles.pack(fill="x", padx=14, pady=(0, 8))
        for i in range(3):
            tiles.grid_columnconfigure(i, weight=1)

        self.scan_btn = ctk.CTkButton(
            tiles,
            text="Quét ngay",
            image=self._icons["scan_blue"],
            compound="top",
            height=66,
            corner_radius=16,
            fg_color=IOS_CARD,
            hover_color=IOS_ELEVATED,
            border_width=1,
            border_color="#2A2A2E",
            text_color=IOS_BLUE,
            font=self._font(11, "bold"),
            command=self._on_scan_now,
        )
        self.scan_btn.grid(row=0, column=0, padx=(0, 4), sticky="ew")

        self.send_btn = ctk.CTkButton(
            tiles,
            text="Gửi ngay",
            image=self._icons["send_green"],
            compound="top",
            height=66,
            corner_radius=16,
            fg_color=IOS_CARD,
            hover_color=IOS_ELEVATED,
            border_width=1,
            border_color="#2A2A2E",
            text_color=IOS_GREEN,
            font=self._font(11, "bold"),
            command=self._on_send_now,
        )
        self.send_btn.grid(row=0, column=1, padx=4, sticky="ew")

        self.focus_btn = ctk.CTkButton(
            tiles,
            text="Mở Codex",
            image=self._icons["open_white"],
            compound="top",
            height=66,
            corner_radius=16,
            fg_color=IOS_CARD,
            hover_color=IOS_ELEVATED,
            border_width=1,
            border_color="#2A2A2E",
            text_color=IOS_TEXT,
            font=self._font(11, "bold"),
            command=self._on_focus_target,
        )
        self.focus_btn.grid(row=0, column=2, padx=(4, 0), sticky="ew")

        # Recent Activity Card + Energy Status + Quick Diagnostic Jump
        recent = ctk.CTkFrame(
            page,
            fg_color=IOS_CARD,
            corner_radius=16,
            border_width=1,
            border_color=IOS_BORDER_SUBTLE,
        )
        recent.pack(fill="both", expand=True, padx=14, pady=(0, 8))

        rec_hdr = ctk.CTkFrame(recent, fg_color="transparent")
        rec_hdr.pack(fill="x", padx=14, pady=(12, 4))
        ctk.CTkLabel(
            rec_hdr,
            text="HOẠT ĐỘNG GẦN ĐÂY",
            font=self._font(11, "bold"),
            text_color=IOS_SUB,
        ).pack(side="left")

        ctk.CTkButton(
            rec_hdr,
            text="Chẩn đoán OCR",
            image=self._icons["chevron_right_blue"],
            compound="right",
            height=24,
            width=114,
            corner_radius=12,
            fg_color="#1A2636",
            hover_color="#223347",
            text_color=IOS_BLUE,
            font=self._font(10, "bold"),
            command=self._jump_to_diagnostics,
        ).pack(side="right")

        ctk.CTkButton(
            rec_hdr,
            text="Kiểm tra",
            height=24,
            width=74,
            corner_radius=12,
            fg_color="#122B20",
            hover_color="#1A3E2E",
            text_color=IOS_GREEN,
            font=self._font(10, "bold"),
            command=self._open_preflight_dialog,
        ).pack(side="right", padx=(0, 6))

        self.recent_title_lbl = ctk.CTkLabel(
            recent,
            text="Chưa có phiên hồi quota nào hôm nay",
            font=self._font(13, "bold"),
            text_color=IOS_TEXT_SOFT,
            anchor="w",
        )
        self.recent_title_lbl.pack(fill="x", padx=14, pady=(4, 1))

        self.recent_sub_lbl = ctk.CTkLabel(
            recent,
            text="Mọi lần tự động gửi lệnh thành công sẽ xuất hiện tại đây.",
            font=self._font(11),
            text_color=IOS_SUB,
            anchor="w",
            wraplength=340,
            justify="left",
        )
        self.recent_sub_lbl.pack(fill="x", padx=14, pady=(0, 8))

        self.awake_pill_wrap = ctk.CTkFrame(recent, fg_color="#112217", corner_radius=10)
        self.awake_pill_wrap.pack(fill="x", padx=12, pady=(2, 10))
        self.awake_indicator = ctk.CTkLabel(
            self.awake_pill_wrap,
            text="Chống Sleep: BẬT • Tắt màn khi chờ",
            font=self._font(11, "bold"),
            text_color=IOS_GREEN,
            anchor="w",
        )
        self.awake_indicator.pack(fill="x", padx=10, pady=6)

        return page

    # ------------------------------------------------------------------ TAB 2: PROMPT
    def _build_prompt_page(self, parent: Any) -> ctk.CTkFrame:
        page = ctk.CTkFrame(parent, fg_color=IOS_BG, corner_radius=0)

        hdr = ctk.CTkFrame(page, fg_color="transparent")
        hdr.pack(fill="x", padx=16, pady=(16, 10))
        ctk.CTkLabel(hdr, text="Prompt", font=self._font(26, "bold"), text_color=IOS_TEXT).pack(anchor="w")
        ctk.CTkLabel(
            hdr,
            text="Chọn đoạn chat mục tiêu và nội dung tự gửi khi hết quota",
            font=self._font(12),
            text_color=IOS_SUB,
        ).pack(anchor="w")

        # Target Chat Card
        chat_card = ctk.CTkFrame(page, fg_color=IOS_CARD, corner_radius=18, border_width=1, border_color=IOS_SEP)
        chat_card.pack(fill="x", padx=16, pady=(0, 12))
        ctk.CTkLabel(
            chat_card,
            text="TÊN ĐOẠN CHAT MỤC TIÊU",
            font=self._font(11, "bold"),
            text_color=IOS_SUB,
        ).pack(anchor="w", padx=14, pady=(12, 6))
        self.target_chat_entry = ctk.CTkEntry(
            chat_card,
            height=38,
            corner_radius=12,
            fg_color=IOS_INSET,
            border_width=1,
            border_color=IOS_SEP,
            text_color=IOS_TEXT,
            placeholder_text="Để trống = dùng đoạn chat đang mở",
            font=self._font(13),
        )
        self.target_chat_entry.pack(fill="x", padx=14, pady=(0, 6))
        self.target_chat_entry.bind("<FocusOut>", lambda _e: self._on_target_chat_typed())
        self.target_chat_entry.bind("<Return>", lambda _e: self._on_target_chat_typed())

        self.target_thread_lbl = ctk.CTkLabel(
            chat_card,
            text="Thread ID: Tự động chọn theo đoạn chat mở / gần nhất",
            font=self._font(10),
            text_color=IOS_CYAN,
            anchor="w",
        )
        self.target_thread_lbl.pack(fill="x", padx=14, pady=(0, 4))

        # Quick-pick recent threads from ~/.codex/state_5.sqlite
        quick_hdr = ctk.CTkFrame(chat_card, fg_color="transparent")
        quick_hdr.pack(fill="x", padx=14, pady=(2, 4))
        ctk.CTkLabel(
            quick_hdr,
            text="Chọn nhanh từ Codex",
            font=self._font(10, "bold"),
            text_color=IOS_SUB,
        ).pack(side="left")
        ctk.CTkButton(
            quick_hdr,
            text="Làm mới",
            width=62,
            height=22,
            corner_radius=11,
            fg_color=IOS_ELEVATED,
            hover_color=IOS_HOVER,
            text_color=IOS_CYAN,
            font=self._font(10, "bold"),
            command=self._refresh_recent_threads_ui,
        ).pack(side="right")
        ctk.CTkButton(
            quick_hdr,
            text="Xóa (chat mở)",
            width=82,
            height=22,
            corner_radius=11,
            fg_color=IOS_INSET,
            hover_color=IOS_ELEVATED,
            text_color=IOS_SUB,
            font=self._font(10),
            command=lambda: self._pick_target_chat(""),
        ).pack(side="right", padx=(0, 6))

        self.recent_threads_frame = ctk.CTkFrame(chat_card, fg_color="transparent")
        self.recent_threads_frame.pack(fill="x", padx=14, pady=(0, 4))
        self._refresh_recent_threads_ui()

        ctk.CTkLabel(
            chat_card,
            text="Tool sẽ kiểm tra tiêu đề & thanh bên trái trước khi dán prompt.",
            font=self._font(11),
            text_color=IOS_MUTED,
        ).pack(anchor="w", padx=14, pady=(0, 10))

        # Prompt Editor Card
        prompt_card = ctk.CTkFrame(page, fg_color=IOS_CARD, corner_radius=18, border_width=1, border_color=IOS_SEP)
        prompt_card.pack(fill="both", expand=True, padx=16, pady=(0, 12))

        phdr = ctk.CTkFrame(prompt_card, fg_color="transparent")
        phdr.pack(fill="x", padx=14, pady=(12, 6))
        ctk.CTkLabel(
            phdr,
            text="NỘI DUNG GỬI TIẾP TỤC",
            font=self._font(11, "bold"),
            text_color=IOS_SUB,
        ).pack(side="left")

        self.prompt_count_pill = ctk.CTkLabel(
            phdr,
            text="0 ký tự",
            font=self._font(11, "bold"),
            fg_color=IOS_ELEVATED,
            text_color=IOS_BLUE,
            corner_radius=10,
            padx=8,
            pady=2,
        )
        self.prompt_count_pill.pack(side="right")

        self.prompt_entry = ctk.CTkTextbox(
            prompt_card,
            height=280,
            corner_radius=14,
            fg_color=IOS_INSET,
            border_width=1,
            border_color=IOS_SEP,
            text_color=IOS_TEXT_SOFT,
            font=self._font(12),
            wrap="word",
        )
        self.prompt_entry.pack(fill="both", expand=True, padx=14, pady=(0, 10))
        self.prompt_entry.bind("<KeyRelease>", lambda _e: self._update_prompt_count())

        btn_row = ctk.CTkFrame(prompt_card, fg_color="transparent")
        btn_row.pack(fill="x", padx=14, pady=(0, 12))
        btn_row.grid_columnconfigure(0, weight=1)
        btn_row.grid_columnconfigure(1, weight=1)
        btn_row.grid_columnconfigure(2, weight=1)

        ctk.CTkButton(
            btn_row,
            text="Dán Clipboard",
            height=34,
            corner_radius=17,
            fg_color=IOS_ELEVATED,
            hover_color=IOS_HOVER,
            text_color=IOS_TEXT,
            font=self._font(11, "bold"),
            command=self._paste_clipboard_to_prompt,
        ).grid(row=0, column=0, padx=(0, 4), sticky="ew")

        ctk.CTkButton(
            btn_row,
            text="Mẫu mặc định",
            height=34,
            corner_radius=17,
            fg_color=IOS_ELEVATED,
            hover_color=IOS_HOVER,
            text_color=IOS_TEXT_SOFT,
            font=self._font(11, "bold"),
            command=self._reset_prompt_default,
        ).grid(row=0, column=1, padx=4, sticky="ew")

        ctk.CTkButton(
            btn_row,
            text="Lưu Prompt",
            height=34,
            corner_radius=17,
            fg_color=IOS_BLUE,
            hover_color=IOS_BLUE_HOVER,
            text_color=IOS_TEXT,
            font=self._font(11, "bold"),
            command=self._save_config_from_widgets,
        ).grid(row=0, column=2, padx=(4, 0), sticky="ew")

        return page

    # ------------------------------------------------------------------ TAB 3: HISTORY / LOG / DIAGNOSTICS
    def _build_history_page(self, parent: Any) -> ctk.CTkFrame:
        page = ctk.CTkFrame(parent, fg_color=IOS_BG, corner_radius=0)

        hdr = ctk.CTkFrame(page, fg_color="transparent")
        hdr.pack(fill="x", padx=16, pady=(16, 10))
        ctk.CTkLabel(hdr, text="Hoạt động", font=self._font(26, "bold"), text_color=IOS_TEXT).pack(anchor="w")

        self.hist_seg = ctk.CTkSegmentedButton(
            page,
            values=["Hôm nay", "Nhật ký", "Chẩn đoán OCR"],
            selected_color=IOS_BLUE,
            selected_hover_color=IOS_BLUE_HOVER,
            unselected_color=IOS_CARD,
            unselected_hover_color=IOS_ELEVATED,
            fg_color=IOS_CARD,
            text_color=IOS_TEXT,
            corner_radius=14,
            height=34,
            font=self._font(12, "bold"),
            command=self._on_hist_seg_changed,
        )
        self.hist_seg.pack(fill="x", padx=16, pady=(0, 10))
        self.hist_seg.set("Hôm nay")

        self.hist_body = ctk.CTkFrame(page, fg_color="transparent")
        self.hist_body.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        self.hist_body.grid_rowconfigure(0, weight=1)
        self.hist_body.grid_columnconfigure(0, weight=1)

        # Subview 1: Today History
        self.sub_today = ctk.CTkFrame(self.hist_body, fg_color=IOS_CARD, corner_radius=18, border_width=1, border_color=IOS_SEP)
        self.history_box = ctk.CTkTextbox(
            self.sub_today,
            fg_color=IOS_INSET,
            text_color=IOS_TEXT_SOFT,
            font=self._font(11, family="Consolas"),
            corner_radius=12,
            wrap="word",
        )
        self.history_box.pack(fill="both", expand=True, padx=10, pady=(10, 8))
        self.history_box.configure(state="disabled")

        hist_bar = ctk.CTkFrame(self.sub_today, fg_color="transparent")
        hist_bar.pack(fill="x", padx=10, pady=(0, 10))
        ctk.CTkButton(
            hist_bar,
            text="Làm mới",
            width=92,
            height=30,
            corner_radius=15,
            fg_color=IOS_ELEVATED,
            hover_color=IOS_HOVER,
            font=self._font(11, "bold"),
            command=self._refresh_history_view,
        ).pack(side="left")
        ctk.CTkButton(
            hist_bar,
            text="Xóa lịch sử",
            width=98,
            height=30,
            corner_radius=15,
            fg_color="#3A1D1D",
            hover_color="#522626",
            text_color=IOS_RED,
            font=self._font(11, "bold"),
            command=self._clear_history,
        ).pack(side="right")

        # Subview 2: Live Logs
        self.sub_log = ctk.CTkFrame(self.hist_body, fg_color=IOS_CARD, corner_radius=18, border_width=1, border_color=IOS_SEP)
        self.log_box = ctk.CTkTextbox(
            self.sub_log,
            fg_color=IOS_INSET,
            text_color="#CBD5E1",
            font=self._font(11, family="Consolas"),
            corner_radius=12,
            wrap="word",
        )
        self.log_box.pack(fill="both", expand=True, padx=10, pady=(10, 8))
        self.log_box.configure(state="disabled")

        log_bar = ctk.CTkFrame(self.sub_log, fg_color="transparent")
        log_bar.pack(fill="x", padx=10, pady=(0, 10))
        ctk.CTkButton(
            log_bar,
            text="Xóa nhật ký",
            width=102,
            height=30,
            corner_radius=15,
            fg_color=IOS_ELEVATED,
            hover_color=IOS_HOVER,
            font=self._font(11, "bold"),
            command=self._clear_log,
        ).pack(side="right")

        # Subview 3: OCR Diagnostics
        self.sub_diag = ctk.CTkFrame(self.hist_body, fg_color=IOS_CARD, corner_radius=18, border_width=1, border_color=IOS_SEP)
        self.diag_meta_lbl = ctk.CTkLabel(
            self.sub_diag,
            text="Chưa có dữ liệu quét OCR.",
            font=self._font(11),
            text_color=IOS_TEXT_SOFT,
            justify="left",
            anchor="w",
            wraplength=340,
        )
        self.diag_meta_lbl.pack(fill="x", padx=14, pady=(12, 6))

        self.diag_box = ctk.CTkTextbox(
            self.sub_diag,
            fg_color=IOS_INSET,
            text_color=IOS_TEXT_SOFT,
            font=self._font(11, family="Consolas"),
            corner_radius=12,
            wrap="word",
        )
        self.diag_box.pack(fill="both", expand=True, padx=10, pady=(0, 8))
        self.diag_box.configure(state="disabled")

        diag_bar = ctk.CTkFrame(self.sub_diag, fg_color="transparent")
        diag_bar.pack(fill="x", padx=10, pady=(0, 10))
        ctk.CTkButton(
            diag_bar,
            text="Quét chẩn đoán ngay",
            height=34,
            corner_radius=17,
            fg_color=IOS_BLUE,
            hover_color=IOS_BLUE_HOVER,
            font=self._font(12, "bold"),
            command=self._on_scan_now,
        ).pack(fill="x")

        self._on_hist_seg_changed("Hôm nay")
        return page

    def _on_hist_seg_changed(self, value: str) -> None:
        self._active_hist_seg = value
        mapping = {
            "Hôm nay": self.sub_today,
            "Nhật ký": self.sub_log,
            "Chẩn đoán OCR": self.sub_diag,
        }
        for name, frame in mapping.items():
            if name == value:
                frame.grid(row=0, column=0, sticky="nsew")
            else:
                frame.grid_forget()

    def _jump_to_diagnostics(self) -> None:
        self._switch_tab("history")
        self.hist_seg.set("Chẩn đoán OCR")
        self._on_hist_seg_changed("Chẩn đoán OCR")

    # ------------------------------------------------------------------ TAB 4: SETTINGS
    def _build_settings_page(self, parent: Any) -> ctk.CTkFrame:
        page = ctk.CTkFrame(parent, fg_color=IOS_BG, corner_radius=0)

        hdr = ctk.CTkFrame(page, fg_color="transparent")
        hdr.pack(fill="x", padx=16, pady=(16, 8))
        ctk.CTkLabel(hdr, text="Cài đặt", font=self._font(26, "bold"), text_color=IOS_TEXT).pack(side="left")
        self.save_status_lbl = ctk.CTkLabel(
            hdr,
            text="",
            font=self._font(11, "bold"),
            text_color=IOS_GREEN,
        )
        self.save_status_lbl.pack(side="right", pady=(8, 0))

        scroll = ctk.CTkScrollableFrame(page, fg_color=IOS_BG, corner_radius=0)
        scroll.pack(fill="both", expand=True, padx=10, pady=(0, 6))

        # Section 1: Target App
        self._add_section_header(scroll, "ỨNG DỤNG MỤC TIÊU")
        c_app = self._make_group_card(scroll)

        row_app = ctk.CTkFrame(c_app, fg_color="transparent")
        row_app.pack(fill="x", padx=14, pady=(10, 4))
        ctk.CTkLabel(row_app, text="Ứng dụng", font=self._font(13), text_color=IOS_TEXT).pack(anchor="w", pady=(0, 6))
        self.target_app_var = ctk.StringVar(value="Codex")
        self.target_menu = ctk.CTkSegmentedButton(
            row_app,
            values=["Codex", "Antigravity", "Tùy chỉnh"],
            variable=self.target_app_var,
            selected_color=IOS_BLUE,
            selected_hover_color=IOS_BLUE_HOVER,
            unselected_color=IOS_INSET,
            unselected_hover_color=IOS_ELEVATED,
            fg_color=IOS_INSET,
            text_color=IOS_TEXT,
            corner_radius=10,
            height=30,
            font=self._font(11, "bold"),
            command=self._on_target_app_changed,
        )
        self.target_menu.pack(fill="x", pady=(0, 4))

        ctk.CTkFrame(c_app, fg_color=IOS_SEP, height=1).pack(fill="x", padx=14)
        ctk.CTkLabel(c_app, text="Tiêu đề cửa sổ tùy chỉnh", font=self._font(11), text_color=IOS_SUB).pack(
            anchor="w", padx=14, pady=(8, 2)
        )
        self.custom_title_entry = ctk.CTkEntry(
            c_app,
            height=32,
            corner_radius=10,
            fg_color=IOS_INSET,
            border_color=IOS_SEP,
            placeholder_text="Ví dụ: Cursor hoặc Windsurf",
        )
        self.custom_title_entry.pack(fill="x", padx=14, pady=(0, 8))
        self.custom_title_entry.bind("<FocusOut>", lambda _e: self._save_config_from_widgets())

        ctk.CTkFrame(c_app, fg_color=IOS_SEP, height=1).pack(fill="x", padx=14)
        ctk.CTkLabel(c_app, text="Đường dẫn Codex (trống = tự dò)", font=self._font(11), text_color=IOS_SUB).pack(
            anchor="w", padx=14, pady=(8, 2)
        )
        exe_row = ctk.CTkFrame(c_app, fg_color="transparent")
        exe_row.pack(fill="x", padx=14, pady=(0, 12))
        self.codex_exe_entry = ctk.CTkEntry(
            exe_row,
            height=32,
            corner_radius=10,
            fg_color=IOS_INSET,
            border_color=IOS_SEP,
            placeholder_text="Tự tìm ChatGPT.exe / chatgpt-desktop.exe",
        )
        self.codex_exe_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.codex_exe_entry.bind("<FocusOut>", lambda _e: self._save_config_from_widgets())
        ctk.CTkButton(
            exe_row,
            text="Chọn...",
            width=68,
            height=32,
            corner_radius=10,
            fg_color=IOS_ELEVATED,
            hover_color=IOS_HOVER,
            font=self._font(11, "bold"),
            command=self._browse_codex_exe,
        ).pack(side="right")

        # Section 1.5: Quota Telemetry & Pre-emptive Threshold
        self._add_section_header(scroll, "HẠN MỨC & NGƯỠNG TỰ CANH")
        c_tel = self._make_group_card(scroll)

        self.local_telemetry_var = ctk.BooleanVar(value=True)
        self.auto_retry_app_lock_var = ctk.BooleanVar(value=True)
        self.auto_close_dup_var = ctk.BooleanVar(value=True)
        self.close_desktop_for_cli_var = ctk.BooleanVar(value=False)
        self.cli_full_access_var = ctk.BooleanVar(value=True)
        self._add_ios_switch_row(c_tel, "Đọc % hạn mức trực tiếp từ Codex", self.local_telemetry_var, add_sep=True)

        ctk.CTkLabel(
            c_tel,
            text="Phương thức gửi lệnh (Codex)",
            font=self._font(12),
            text_color=IOS_TEXT_SOFT,
        ).pack(anchor="w", padx=14, pady=(8, 4))
        self.send_method_seg = ctk.CTkSegmentedButton(
            c_tel,
            values=["Tự động", "Chỉ CLI", "Chỉ GUI"],
            selected_color=IOS_BLUE,
            selected_hover_color=IOS_BLUE_HOVER,
            unselected_color=IOS_INSET,
            unselected_hover_color=IOS_ELEVATED,
            fg_color=IOS_INSET,
            text_color=IOS_TEXT,
            corner_radius=10,
            height=30,
            font=self._font(11, "bold"),
            command=lambda _v: self._save_config_from_widgets(),
        )
        self.send_method_seg.pack(fill="x", padx=14, pady=(0, 4))
        self.send_method_seg.set("Tự động")
        ctk.CTkLabel(
            c_tel,
            text="Tự động: ưu tiên Zero-UI CLI (codex.exe) khi không khóa; đang mở Desktop sẽ fallback GUI.",
            font=self._font(10),
            text_color=IOS_MUTED,
            wraplength=330,
            justify="left",
        ).pack(anchor="w", padx=14, pady=(0, 8))
        ctk.CTkFrame(c_tel, fg_color=IOS_SEP, height=1).pack(fill="x", padx=14)
        self._add_ios_switch_row(c_tel, "Đóng Codex Desktop để chạy CLI ngầm", self.close_desktop_for_cli_var, add_sep=True)
        self._add_ios_switch_row(c_tel, "Giữ quyền Toàn quyền khi chạy CLI", self.cli_full_access_var, add_sep=True)

        ctk.CTkLabel(
            c_tel,
            text="Tự hẹn giờ hồi khi hạn mức 5h còn ≤",
            font=self._font(12),
            text_color=IOS_TEXT_SOFT,
        ).pack(anchor="w", padx=14, pady=(8, 4))
        self.threshold_seg = ctk.CTkSegmentedButton(
            c_tel,
            values=["Tắt (0%)", "5%", "10%", "15%"],
            selected_color=IOS_BLUE,
            selected_hover_color=IOS_BLUE_HOVER,
            unselected_color=IOS_INSET,
            unselected_hover_color=IOS_ELEVATED,
            fg_color=IOS_INSET,
            text_color=IOS_TEXT,
            corner_radius=10,
            height=30,
            font=self._font(11, "bold"),
            command=lambda _v: self._save_config_from_widgets(),
        )
        self.threshold_seg.pack(fill="x", padx=14, pady=(0, 4))
        self.threshold_seg.set("5%")
        ctk.CTkLabel(
            c_tel,
            text="VD: chọn 5% → khi còn ≤ 5% tool tự đếm ngược tới giờ hồi chính xác mà không cần đợi khóa 0%.",
            font=self._font(10),
            text_color=IOS_MUTED,
            wraplength=330,
            justify="left",
        ).pack(anchor="w", padx=14, pady=(0, 8))
        ctk.CTkFrame(c_tel, fg_color=IOS_SEP, height=1).pack(fill="x", padx=14)
        self._add_ios_switch_row(c_tel, "Tự bấm 'Thử lại' khi mở ở app khác", self.auto_retry_app_lock_var, add_sep=True)
        self._add_ios_switch_row(c_tel, "Tự đóng bản Codex trùng nếu bị khóa chat", self.auto_close_dup_var, add_sep=False)

        # Section 2: Timing & Verification
        self._add_section_header(scroll, "THỜI GIAN & XÁC NHẬN")
        c_time = self._make_group_card(scroll)
        num_grid = ctk.CTkFrame(c_time, fg_color="transparent")
        num_grid.pack(fill="x", padx=10, pady=10)
        num_grid.grid_columnconfigure(0, weight=1)
        num_grid.grid_columnconfigure(1, weight=1)

        self.buffer_entry = self._add_labeled_entry(num_grid, "Buffer sau hồi (giây)", 0, 0)
        self.retry_unlock_entry = self._add_labeled_entry(num_grid, "Thử mở trễ (giây)", 0, 1)
        self.poll_entry = self._add_labeled_entry(num_grid, "Chu kỳ quét (giây)", 1, 0)
        self.max_wait_entry = self._add_labeled_entry(num_grid, "Chờ tối đa (phút)", 1, 1)
        self.max_retries_entry = self._add_labeled_entry(num_grid, "Số phiên tối đa (0=∞)", 2, 0)
        self.verify_wait_entry = self._add_labeled_entry(num_grid, "Chờ xác nhận (giây)", 2, 1)

        # Section 3: Power & Display
        self._add_section_header(scroll, "NĂNG LƯỢNG & MÀN HÌNH")
        c_pwr = self._make_group_card(scroll)

        self.sleep_var = ctk.BooleanVar(value=True)
        self.allow_display_off_var = ctk.BooleanVar(value=True)
        self.force_display_off_var = ctk.BooleanVar(value=True)
        self.eco_power_var = ctk.BooleanVar(value=True)
        self.s3_sleep_var = ctk.BooleanVar(value=False)
        self.auto_open_var = ctk.BooleanVar(value=True)
        self.tray_var = ctk.BooleanVar(value=True)
        self.notify_var = ctk.BooleanVar(value=True)
        self.auto_min_var = ctk.BooleanVar(value=True)
        self.auto_recover_var = ctk.BooleanVar(value=True)
        self.check_net_var = ctk.BooleanVar(value=True)
        self.save_diag_var = ctk.BooleanVar(value=True)

        self._add_ios_switch_row(c_pwr, "Giữ máy thức (chống Sleep)", self.sleep_var, add_sep=True)
        self._add_ios_switch_row(c_pwr, "Cho phép tắt màn hình khi chờ", self.allow_display_off_var, add_sep=True)
        self._add_ios_switch_row(c_pwr, "Ép tắt màn hình ngay khi đếm ngược", self.force_display_off_var, add_sep=True)
        self._add_ios_switch_row(c_pwr, "Hạ sang Power saver khi đếm ngược", self.eco_power_var, add_sep=True)
        self._add_ios_switch_row(c_pwr, "Ngủ thật S3 & tự tỉnh trước 2 phút", self.s3_sleep_var, add_sep=True)

        ctk.CTkLabel(
            c_pwr,
            text="Nếu quá giờ chờ (TIMEOUT):",
            font=self._font(12),
            text_color=IOS_TEXT_SOFT,
        ).pack(anchor="w", padx=14, pady=(8, 4))
        self.timeout_action_seg = ctk.CTkSegmentedButton(
            c_pwr,
            values=["Không", "Ngủ S3", "Tắt máy"],
            selected_color=IOS_RED,
            selected_hover_color=IOS_RED_HOVER,
            unselected_color=IOS_INSET,
            unselected_hover_color=IOS_ELEVATED,
            fg_color=IOS_INSET,
            text_color=IOS_TEXT,
            corner_radius=10,
            height=30,
            font=self._font(11, "bold"),
            command=lambda _v: self._save_config_from_widgets(),
        )
        self.timeout_action_seg.pack(fill="x", padx=14, pady=(0, 8))
        self.timeout_action_seg.set("Không")

        warn_box = ctk.CTkFrame(c_pwr, fg_color="#2B2210", corner_radius=12)
        warn_box.pack(fill="x", padx=12, pady=(2, 12))
        ctk.CTkLabel(
            warn_box,
            text="⚠  Hãy tắt khóa màn hình (Lock Screen) & đặt 'Require sign-in on wakeup = Never' khi bật Tắt màn hình / Ngủ S3.",
            font=self._font(11),
            text_color=IOS_AMBER,
            wraplength=330,
            justify="left",
        ).pack(anchor="w", padx=10, pady=8)

        # Section 4: Utilities
        self._add_section_header(scroll, "TIỆN ÍCH")
        c_util = self._make_group_card(scroll)
        self._add_ios_switch_row(c_util, "Tự mở Codex khi khởi chạy", self.auto_open_var, add_sep=True)
        self._add_ios_switch_row(c_util, "Thu nhỏ xuống khay hệ thống", self.tray_var, add_sep=True)
        self._add_ios_switch_row(c_util, "Thông báo Windows + Âm báo", self.notify_var, add_sep=True)
        self._add_ios_switch_row(c_util, "Tự thu nhỏ khi chụp mss", self.auto_min_var, add_sep=True)
        self._add_ios_switch_row(c_util, "Tự làm mới Codex khi gửi treo (Ctrl+R)", self.auto_recover_var, add_sep=True)
        self._add_ios_switch_row(c_util, "Kiểm tra mạng trước khi gửi lệnh", self.check_net_var, add_sep=True)
        self._add_ios_switch_row(c_util, "Lưu hộp đen chẩn đoán khi gặp lỗi", self.save_diag_var, add_sep=False)

        ctk.CTkButton(
            scroll,
            text="Lưu tất cả cài đặt",
            height=42,
            corner_radius=21,
            fg_color=IOS_BLUE,
            hover_color=IOS_BLUE_HOVER,
            font=self._font(13, "bold"),
            command=self._save_config_from_widgets,
        ).pack(fill="x", padx=6, pady=(12, 14))

        return page

    def _add_section_header(self, parent: Any, text: str) -> None:
        ctk.CTkLabel(
            parent,
            text=text,
            font=self._font(11, "bold"),
            text_color=IOS_SUB,
        ).pack(anchor="w", padx=14, pady=(10, 4))

    def _make_group_card(self, parent: Any) -> ctk.CTkFrame:
        card = ctk.CTkFrame(parent, fg_color=IOS_CARD, corner_radius=16, border_width=1, border_color=IOS_SEP)
        card.pack(fill="x", padx=6, pady=(0, 4))
        return card

    def _add_ios_switch_row(self, parent: Any, text: str, var: ctk.BooleanVar, add_sep: bool = True) -> None:
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=9)
        ctk.CTkLabel(row, text=text, font=self._font(13), text_color=IOS_TEXT_SOFT).pack(side="left")
        ctk.CTkSwitch(
            row,
            text="",
            width=46,
            variable=var,
            progress_color=IOS_GREEN,
            fg_color=IOS_ELEVATED,
            button_color=IOS_TEXT,
            button_hover_color=IOS_TEXT_SOFT,
            command=self._save_config_from_widgets,
        ).pack(side="right")
        if add_sep:
            ctk.CTkFrame(parent, fg_color=IOS_SEP, height=1).pack(fill="x", padx=14)

    def _add_labeled_entry(self, parent: Any, label: str, row: int, col: int) -> ctk.CTkEntry:
        wrap = ctk.CTkFrame(parent, fg_color="transparent")
        wrap.grid(row=row, column=col, padx=4, pady=4, sticky="ew")
        ctk.CTkLabel(wrap, text=label, font=self._font(11), text_color=IOS_SUB).pack(anchor="w", pady=(0, 2))
        ent = ctk.CTkEntry(
            wrap,
            height=32,
            corner_radius=10,
            fg_color=IOS_INSET,
            border_color=IOS_SEP,
            text_color=IOS_TEXT,
            font=self._font(12, "bold"),
        )
        ent.pack(fill="x")
        ent.bind("<FocusOut>", lambda _e: self._save_config_from_widgets())
        return ent

    # ------------------------------------------------------------------ Config & Helpers
    def _load_config_into_widgets(self) -> None:
        c = self.config_data
        app_val = str(c.get("target_app", "Codex"))
        if app_val not in ("Codex", "Antigravity", "Tùy chỉnh"):
            app_val = "Codex"
        self.target_app_var.set(app_val)
        self.target_menu.set(app_val)
        self.custom_title_entry.delete(0, "end")
        self.custom_title_entry.insert(0, str(c.get("custom_window_title", "")))
        self.target_chat_entry.delete(0, "end")
        self.target_chat_entry.insert(0, str(c.get("target_chat_name", "")))

        self.prompt_entry.delete("1.0", "end")
        self.prompt_entry.insert("1.0", str(c.get("resume_prompt", cw.DEFAULT_CONFIG["resume_prompt"])))
        self._update_prompt_count()

        fields = [
            (self.buffer_entry, int(c.get("buffer_seconds", 90))),
            (self.retry_unlock_entry, int(c.get("retry_unlock_interval_seconds", 30))),
            (self.poll_entry, int(c.get("poll_interval_seconds", 15))),
            (self.max_wait_entry, int(c.get("max_unlock_wait_minutes", 45))),
            (self.max_retries_entry, int(c.get("max_retries", 10))),
            (self.verify_wait_entry, int(c.get("verify_wait_seconds", 9))),
        ]
        for ent, val in fields:
            ent.delete(0, "end")
            ent.insert(0, str(val))

        self.tray_var.set(bool(c.get("minimize_to_tray", True)))
        self.local_telemetry_var.set(bool(c.get("enable_local_quota_telemetry", True)))
        sm = str(c.get("send_method", "auto")).strip().lower()
        sm_rev = {"auto": "Tự động", "cli_only": "Chỉ CLI", "gui_only": "Chỉ GUI"}
        self.send_method_seg.set(sm_rev.get(sm, "Tự động"))
        self.close_desktop_for_cli_var.set(bool(c.get("close_codex_desktop_for_cli", False)))
        self.cli_full_access_var.set(bool(c.get("cli_inherit_full_access", True)))
        self.auto_retry_app_lock_var.set(bool(c.get("auto_click_retry_on_app_lock", True)))
        self.auto_close_dup_var.set(bool(c.get("auto_close_duplicate_codex_on_lock", True)))
        thr_val = int(round(float(c.get("low_quota_threshold_percent", 5))))
        thr_rev = {0: "Tắt (0%)", 5: "5%", 10: "10%", 15: "15%"}
        self.threshold_seg.set(thr_rev.get(thr_val, "5%"))
        self.sleep_var.set(bool(c.get("prevent_sleep", True)))
        allow_off = c.get("allow_display_off_while_waiting")
        if allow_off is None:
            allow_off = not bool(c.get("keep_display_on", False))
        self.allow_display_off_var.set(bool(allow_off))
        self.force_display_off_var.set(bool(c.get("force_display_off_in_countdown", True)))
        self.eco_power_var.set(bool(c.get("eco_power_plan_in_countdown", True)))
        self.s3_sleep_var.set(bool(c.get("s3_sleep_wake_in_countdown", False)))
        t_act = str(c.get("timeout_power_action", "none")).strip().lower()
        t_rev = {"none": "Không", "sleep": "Ngủ S3", "shutdown": "Tắt máy"}
        self.timeout_action_seg.set(t_rev.get(t_act, "Không"))
        self.auto_open_var.set(bool(c.get("auto_open_codex_on_startup", True)))
        self.codex_exe_entry.delete(0, "end")
        self.codex_exe_entry.insert(0, str(c.get("codex_exe_path", "")))
        self.notify_var.set(bool(c.get("enable_notifications", True)))
        self.auto_min_var.set(bool(c.get("auto_minimize_before_ocr", True)))
        self.auto_recover_var.set(bool(c.get("auto_recover_frozen_codex", True)))
        self.check_net_var.set(bool(c.get("check_internet_before_send", True)))
        self.save_diag_var.set(bool(c.get("save_failure_diagnostics", True)))
        self._update_target_labels()
        self._update_counter_label(self.engine.success_count)

    def _on_target_chat_typed(self) -> None:
        self.config_data["target_thread_id"] = ""
        self._save_config_from_widgets()

    def _pick_target_chat(self, name: str, thread_id: str = "") -> None:
        self.target_chat_entry.delete(0, "end")
        if name:
            self.target_chat_entry.insert(0, name)
        self.config_data["target_thread_id"] = (thread_id or "").strip()
        self._save_config_from_widgets()
        if not self.smoke_test:
            self._show_toast("Đã ghim đoạn chat ✓" if name else "Đã chuyển về chat đang mở", IOS_BLUE)

    def _refresh_recent_threads_ui(self) -> None:
        for child in self.recent_threads_frame.winfo_children():
            child.destroy()
        threads = cw.list_recent_codex_threads(self.config_data, limit=4)
        if not threads:
            ctk.CTkLabel(
                self.recent_threads_frame,
                text="Chưa đọc được danh sách đoạn chat từ ~/.codex",
                font=self._font(10),
                text_color=IOS_MUTED,
            ).pack(anchor="w", pady=2)
            return
        for th in threads:
            lbl = th["label"]
            tid = str(th.get("id") or "")
            lock_tag = "[Mở] " if th.get("is_locked") else ""
            short = lbl if len(lbl) <= 30 else (lbl[:27] + "...")
            ctk.CTkButton(
                self.recent_threads_frame,
                text=f"{lock_tag}{short}  ({th['updated_str']})",
                height=26,
                corner_radius=10,
                fg_color=IOS_INSET,
                hover_color=IOS_ELEVATED,
                text_color=IOS_TEXT_SOFT,
                font=self._font(10),
                anchor="w",
                command=lambda n=lbl, t=tid: self._pick_target_chat(n, t),
            ).pack(fill="x", pady=2)

    def _open_preflight_dialog(self) -> None:
        if self._preflight_win is not None and self._preflight_win.winfo_exists():
            self._preflight_win.lift()
            return
        win = ctk.CTkToplevel(self)
        self._preflight_win = win
        win.title("Kiểm tra trước khi treo máy")
        win.configure(fg_color=IOS_BG)
        win.geometry("420x520")
        win.transient(self)

        hdr = ctk.CTkFrame(win, fg_color="transparent")
        hdr.pack(fill="x", padx=16, pady=(14, 6))
        ctk.CTkLabel(hdr, text="Kiểm tra trước khi treo máy", font=self._font(18, "bold"), text_color=IOS_TEXT).pack(anchor="w")
        score_lbl = ctk.CTkLabel(hdr, text="Đang kiểm tra 8 tiêu chí...", font=self._font(12, "bold"), text_color=IOS_BLUE)
        score_lbl.pack(anchor="w", pady=(2, 0))

        body = ctk.CTkScrollableFrame(win, fg_color=IOS_BG, corner_radius=0)
        body.pack(fill="both", expand=True, padx=12, pady=(4, 8))

        def _populate(results: list[dict[str, str]]) -> None:
            if not win.winfo_exists():
                return
            for ch in body.winfo_children():
                ch.destroy()
            ok_cnt = sum(1 for r in results if r.get("level") == "ok")
            score_color = IOS_GREEN if ok_cnt == len(results) else (IOS_AMBER if ok_cnt >= 5 else IOS_RED)
            score_lbl.configure(text=f"Sẵn sàng: {ok_cnt}/{len(results)} đạt chuẩn", text_color=score_color)
            icon_map = {"ok": ("✓", IOS_GREEN, "#112217"), "warn": ("!", IOS_AMBER, "#2B2210"), "fail": ("✕", IOS_RED, "#3A1D1D")}
            for item in results:
                sym, col, bg = icon_map.get(item.get("level", "warn"), ("?", IOS_SUB, IOS_CARD))
                card = ctk.CTkFrame(body, fg_color=IOS_CARD, corner_radius=12, border_width=1, border_color=IOS_SEP)
                card.pack(fill="x", pady=4, padx=2)
                row = ctk.CTkFrame(card, fg_color="transparent")
                row.pack(fill="x", padx=10, pady=8)
                ctk.CTkLabel(
                    row,
                    text=sym,
                    width=24,
                    height=24,
                    corner_radius=12,
                    fg_color=bg,
                    text_color=col,
                    font=self._font(12, "bold"),
                ).pack(side="left", padx=(0, 10))
                txt_col = ctk.CTkFrame(row, fg_color="transparent")
                txt_col.pack(side="left", fill="x", expand=True)
                ctk.CTkLabel(txt_col, text=item.get("name", ""), font=self._font(12, "bold"), text_color=IOS_TEXT, anchor="w").pack(fill="x")
                ctk.CTkLabel(
                    txt_col,
                    text=item.get("detail", ""),
                    font=self._font(11),
                    text_color=IOS_SUB,
                    anchor="w",
                    wraplength=310,
                    justify="left",
                ).pack(fill="x")

        def _run_async() -> None:
            score_lbl.configure(text="Đang kiểm tra 8 tiêu chí...", text_color=IOS_BLUE)
            def _bg() -> None:
                res = cw.run_preflight_check(self.config_data)
                try:
                    if win.winfo_exists():
                        win.after(0, lambda r=res: _populate(r))
                except Exception:
                    pass
            threading.Thread(target=_bg, daemon=True).start()

        btn_bar = ctk.CTkFrame(win, fg_color="transparent")
        btn_bar.pack(fill="x", padx=16, pady=(0, 12))
        btn_bar.grid_columnconfigure(0, weight=1)
        btn_bar.grid_columnconfigure(1, weight=1)
        ctk.CTkButton(
            btn_bar,
            text="Chạy lại",
            height=34,
            corner_radius=17,
            fg_color=IOS_BLUE,
            hover_color=IOS_BLUE_HOVER,
            font=self._font(12, "bold"),
            command=_run_async,
        ).grid(row=0, column=0, padx=(0, 5), sticky="ew")
        ctk.CTkButton(
            btn_bar,
            text="Đóng",
            height=34,
            corner_radius=17,
            fg_color=IOS_ELEVATED,
            hover_color=IOS_HOVER,
            font=self._font(12, "bold"),
            command=win.destroy,
        ).grid(row=0, column=1, padx=(5, 0), sticky="ew")

        _run_async()

    def _update_prompt_count(self) -> None:
        txt = self.prompt_entry.get("1.0", "end").strip()
        self.prompt_count_pill.configure(text=f"{len(txt):,} ký tự".replace(",", "."))

    def _paste_clipboard_to_prompt(self) -> None:
        try:
            clip = self.clipboard_get()
        except Exception:
            clip = ""
        if clip:
            self.prompt_entry.delete("1.0", "end")
            self.prompt_entry.insert("1.0", clip)
            self._update_prompt_count()
            self._show_toast("Đã dán từ Clipboard", IOS_BLUE)

    def _reset_prompt_default(self) -> None:
        self.prompt_entry.delete("1.0", "end")
        self.prompt_entry.insert("1.0", cw.DEFAULT_CONFIG["resume_prompt"])
        self._update_prompt_count()
        self._show_toast("Đã khôi phục mẫu mặc định", IOS_AMBER)

    def _browse_codex_exe(self) -> None:
        picked = filedialog.askopenfilename(
            title="Chọn file thực thi Codex / Shortcut",
            filetypes=[("Ứng dụng / Shortcut", "*.exe;*.lnk"), ("Tất cả tệp", "*.*")],
        )
        if picked:
            self.codex_exe_entry.delete(0, "end")
            self.codex_exe_entry.insert(0, picked)
            self._save_config_from_widgets()

    @staticmethod
    def _parse_int(entry: ctk.CTkEntry, default: int, min_val: int = 0) -> int:
        try:
            return max(min_val, int(entry.get().strip()))
        except Exception:
            return default

    def _save_config_from_widgets(self) -> None:
        c = self.config_data
        c["target_app"] = self.target_app_var.get()
        c["custom_window_title"] = self.custom_title_entry.get().strip()
        c["target_chat_name"] = self.target_chat_entry.get().strip()
        prompt_val = self.prompt_entry.get("1.0", "end").strip()
        if prompt_val:
            c["resume_prompt"] = prompt_val
        c["buffer_seconds"] = self._parse_int(self.buffer_entry, 90, 0)
        c["retry_unlock_interval_seconds"] = self._parse_int(self.retry_unlock_entry, 30, 5)
        c["poll_interval_seconds"] = self._parse_int(self.poll_entry, 15, 3)
        c["max_unlock_wait_minutes"] = self._parse_int(self.max_wait_entry, 45, 1)
        c["max_retries"] = self._parse_int(self.max_retries_entry, 10, 0)
        c["verify_wait_seconds"] = self._parse_int(self.verify_wait_entry, 9, 3)
        c["minimize_to_tray"] = bool(self.tray_var.get())
        c["enable_local_quota_telemetry"] = bool(self.local_telemetry_var.get())
        sm_map = {"Tự động": "auto", "Chỉ CLI": "cli_only", "Chỉ GUI": "gui_only"}
        c["send_method"] = sm_map.get(self.send_method_seg.get(), "auto")
        c["close_codex_desktop_for_cli"] = bool(self.close_desktop_for_cli_var.get())
        c["cli_inherit_full_access"] = bool(self.cli_full_access_var.get())
        c["auto_click_retry_on_app_lock"] = bool(self.auto_retry_app_lock_var.get())
        c["auto_close_duplicate_codex_on_lock"] = bool(self.auto_close_dup_var.get())
        thr_map = {"Tắt (0%)": 0, "5%": 5, "10%": 10, "15%": 15}
        c["low_quota_threshold_percent"] = thr_map.get(self.threshold_seg.get(), 5)
        c["prevent_sleep"] = bool(self.sleep_var.get())
        allow_off = bool(self.allow_display_off_var.get())
        c["allow_display_off_while_waiting"] = allow_off
        c["keep_display_on"] = not allow_off
        c["force_display_off_in_countdown"] = bool(self.force_display_off_var.get())
        c["eco_power_plan_in_countdown"] = bool(self.eco_power_var.get())
        c["s3_sleep_wake_in_countdown"] = bool(self.s3_sleep_var.get())
        t_map = {"Không": "none", "Ngủ S3": "sleep", "Tắt máy": "shutdown"}
        c["timeout_power_action"] = t_map.get(self.timeout_action_seg.get(), "none")
        c["auto_open_codex_on_startup"] = bool(self.auto_open_var.get())
        c["codex_exe_path"] = self.codex_exe_entry.get().strip()
        c["enable_notifications"] = bool(self.notify_var.get())
        c["enable_sound"] = bool(self.notify_var.get())
        c["auto_minimize_before_ocr"] = bool(self.auto_min_var.get())
        c["auto_recover_frozen_codex"] = bool(self.auto_recover_var.get())
        c["check_internet_before_send"] = bool(self.check_net_var.get())
        c["save_failure_diagnostics"] = bool(self.save_diag_var.get())

        with self.config_path.open("w", encoding="utf-8") as f:
            json.dump(c, f, ensure_ascii=False, indent=2)

        self.engine.update_config(c)
        self._update_target_labels()
        self._update_counter_label(self.engine.success_count)
        self._update_prompt_count()
        self.save_status_lbl.configure(text=f"Đã lưu ✓ {datetime.datetime.now().strftime('%H:%M:%S')}")
        if not self.smoke_test:
            self._show_toast("Đã lưu ✓", IOS_GREEN)

    def _on_target_app_changed(self, value: str) -> None:
        self.target_app_var.set(value)
        self._save_config_from_widgets()

    def _update_target_labels(self) -> None:
        app = str(self.config_data.get("target_app") or "Codex")
        chat = str(self.config_data.get("target_chat_name") or "").strip()
        tid = str(self.config_data.get("target_thread_id") or "").strip()
        sm = str(self.config_data.get("send_method") or "auto").strip().lower()
        if app.lower() == "codex":
            pill_map = {"auto": "CLI → GUI", "cli_only": "Zero-UI CLI", "gui_only": "Telemetry + OCR"}
            self.mode_pill.configure(text=pill_map.get(sm, "CLI → GUI"))
        else:
            self.mode_pill.configure(text="OCR")
        if hasattr(self, "target_thread_lbl"):
            if tid:
                self.target_thread_lbl.configure(text=f"Thread ID: {tid}")
            elif chat:
                self.target_thread_lbl.configure(text="Thread ID: Tự khớp theo tên đoạn chat đã ghim")
            else:
                self.target_thread_lbl.configure(text="Thread ID: Tự động chọn theo đoạn chat mở / gần nhất")
        if chat:
            short_chat = chat if len(chat) <= 22 else (chat[:19] + "...")
            self.target_badge.configure(text=f"Mục tiêu: {app} • Chat: {short_chat}")
        else:
            self.target_badge.configure(text=f"Mục tiêu: {app} • Chế độ OCR")
        self.focus_btn.configure(text=f"Mở {app}")
        if self.config_data.get("prevent_sleep", True):
            parts = ["Chống Sleep: BẬT"]
            if self.config_data.get("allow_display_off_while_waiting", True):
                parts.append("Tắt màn khi chờ")
            else:
                parts.append("Luôn sáng màn")
            if self.config_data.get("eco_power_plan_in_countdown", True):
                parts.append("Eco")
            if self.config_data.get("s3_sleep_wake_in_countdown", False):
                parts.append("S3")
            t_act = str(self.config_data.get("timeout_power_action") or "none").lower()
            if t_act == "sleep":
                parts.append("TIMEOUT: Ngủ")
            elif t_act == "shutdown":
                parts.append("TIMEOUT: Tắt")
            self.awake_indicator.configure(text=" • ".join(parts), text_color=IOS_GREEN)
            self.awake_pill_wrap.configure(fg_color="#112217")
        else:
            self.awake_indicator.configure(text="Chống Sleep: TẮT", text_color=IOS_SUB)
            self.awake_pill_wrap.configure(fg_color="#1A1A1D")

    def _update_counter_label(self, session_ok: int) -> None:
        max_r = int(self.config_data.get("max_retries", 10))
        max_txt = str(max_r) if max_r > 0 else "∞"
        today_ok = len(
            [r for r in self.engine.history.get_today_records() if r.get("status") in ("THÀNH CÔNG", "DRY-RUN")]
        )
        self.session_pill.configure(text=f"Phiên: {session_ok} / {max_txt}")
        self.today_pill.configure(text=f"Hôm nay: {today_ok} lần")

    def _toggle_always_on_top(self) -> None:
        self._always_on_top = not self._always_on_top
        try:
            self.attributes("-topmost", self._always_on_top)
        except Exception:
            pass
        if self._always_on_top:
            self.pin_btn.configure(fg_color=IOS_BLUE, border_color=IOS_BLUE, image=self._icons["pin_active"])
            self._show_toast("Đã ghim luôn ở trên", IOS_BLUE)
        else:
            self.pin_btn.configure(fg_color=IOS_CARD, border_color=IOS_BORDER_SUBTLE, image=self._icons["pin_idle"])
            self._show_toast("Đã bỏ ghim", IOS_SUB)

    # ------------------------------------------------------------------ Actions
    def _on_toggle_pause(self) -> None:
        paused = self.engine.toggle_pause()
        self._apply_toggle_btn_style(paused)

    def _apply_toggle_btn_style(self, paused: bool) -> None:
        if paused:
            self.toggle_btn.configure(
                text="  Bật tự động canh",
                image=self._icons["play_dark"],
                fg_color=IOS_GREEN,
                hover_color=IOS_GREEN_HOVER,
                text_color="#000000",
            )
        else:
            self.toggle_btn.configure(
                text="  Tạm dừng canh",
                image=self._icons["pause_dark"],
                fg_color=IOS_AMBER,
                hover_color=IOS_AMBER_HOVER,
                text_color="#000000",
            )

    def _on_scan_now(self) -> None:
        self.engine.trigger_scan_now()
        self._show_toast("Đang quét OCR...", IOS_BLUE)

    def _on_send_now(self) -> None:
        self.engine.trigger_send_now()
        self._show_toast("Đã yêu cầu gửi thử", IOS_GREEN)

    def _on_focus_target(self) -> None:
        def _worker() -> None:
            ok, msg = self.engine.ensure_target_ready(launch_if_missing=True)
            self._enqueue("log", "INFO" if ok else "WARNING", msg)

        threading.Thread(target=_worker, daemon=True).start()

    # ------------------------------------------------------------------ Log / History / Diagnostics
    def _append_log_line(self, level: str, msg: str) -> None:
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {msg}\n"
        self.log_box.configure(state="normal")
        self.log_box.insert("end", line)
        lines = int(self.log_box.index("end-1c").split(".")[0])
        if lines > 400:
            self.log_box.delete("1.0", f"{lines - 350}.0")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _clear_log(self) -> None:
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")

    def _refresh_history_view(self) -> None:
        today_records = self.engine.history.get_today_records()
        all_records = self.engine.history.get_all_records()
        self.history_box.configure(state="normal")
        self.history_box.delete("1.0", "end")
        if not today_records:
            self.history_box.insert("end", "Chưa có lần hồi quota & gửi lệnh nào trong ngày hôm nay.\n")
            self.recent_title_lbl.configure(text="Chưa có phiên hồi quota nào hôm nay")
            self.recent_sub_lbl.configure(text="Mọi lần tự động gửi lệnh thành công sẽ xuất hiện tại đây.")
        else:
            latest = today_records[-1]
            self.recent_title_lbl.configure(
                text=f"{latest.get('status')} • {latest.get('target_app')} lúc {latest.get('time')}"
            )
            self.recent_sub_lbl.configure(
                text=f"Hồi {latest.get('reset_time')} → Gửi {latest.get('wake_time')} • {latest.get('attempts')} lần thử"
            )
            self.history_box.insert("end", f"HÔM NAY ({len(today_records)} phiên)\n" + "─" * 34 + "\n\n")
            for idx, r in enumerate(reversed(today_records), start=1):
                note = str(r.get("note", ""))
                if len(note) > 120:
                    note = note[:117] + "..."
                self.history_box.insert(
                    "end",
                    f"{idx:02d}. [{r.get('time')}] {r.get('target_app')}  •  {r.get('status')}\n"
                    f"    Hồi: {r.get('reset_time')} → Gửi: {r.get('wake_time')} ({r.get('attempts')} lần thử)\n"
                    f"    {note}\n\n",
                )
        if len(all_records) > len(today_records):
            self.history_box.insert("end", f"(Tổng lưu trữ nhiều ngày: {len(all_records)} bản ghi)\n")
        self.history_box.configure(state="disabled")
        self._update_counter_label(self.engine.success_count)

    def _clear_history(self) -> None:
        self.engine.history.clear_all()
        self._refresh_history_view()

    def _render_quota_telemetry(self, info: dict[str, Any]) -> None:
        if not info or not info.get("available"):
            self.five_hour_val_lbl.configure(text="—", text_color=IOS_MUTED)
            self.five_hour_bar.set(0.0)
            self.five_hour_bar.configure(progress_color=IOS_MUTED)
            self.five_hour_reset_lbl.configure(text="Hồi: —")
            self.weekly_val_lbl.configure(text="—", text_color=IOS_MUTED)
            self.weekly_bar.set(0.0)
            self.weekly_bar.configure(progress_color=IOS_MUTED)
            self.weekly_reset_lbl.configure(text="Hồi: —")
            return

        rem5 = float(info.get("five_hour_remaining", 0.0))
        exp5 = bool(info.get("five_hour_expired", False))
        if exp5:
            c5 = IOS_GREEN
            self.five_hour_val_lbl.configure(text="100%", text_color=c5)
            self.five_hour_bar.set(1.0)
            self.five_hour_bar.configure(progress_color=c5)
            self.five_hour_reset_lbl.configure(text="Đã hồi (chờ lượt mới)")
        else:
            c5 = IOS_RED if rem5 <= 10 else (IOS_AMBER if rem5 <= 25 else IOS_GREEN)
            self.five_hour_val_lbl.configure(text=f"{rem5:.0f}%", text_color=c5)
            self.five_hour_bar.set(max(0.0, min(1.0, rem5 / 100.0)))
            self.five_hour_bar.configure(progress_color=c5)
            self.five_hour_reset_lbl.configure(text=f"Hồi {info.get('five_hour_reset_str', '—')}")

        rem_w = info.get("weekly_remaining")
        if rem_w is None:
            self.weekly_val_lbl.configure(text="—", text_color=IOS_MUTED)
            self.weekly_bar.set(0.0)
            self.weekly_reset_lbl.configure(text="Hồi: —")
        else:
            rw = float(rem_w)
            cw_col = IOS_RED if rw <= 10 else (IOS_AMBER if rw <= 25 else IOS_BLUE)
            self.weekly_val_lbl.configure(text=f"{rw:.0f}%", text_color=cw_col)
            self.weekly_bar.set(max(0.0, min(1.0, rw / 100.0)))
            self.weekly_bar.configure(progress_color=cw_col)
            self.weekly_reset_lbl.configure(
                text="Đã hồi tuần" if info.get("weekly_expired") else f"Hồi {info.get('weekly_reset_str', '—')}"
            )

    def _render_diagnostic(self, diag: dict[str, Any]) -> None:
        self._last_diag = diag or {}
        if not self._last_diag:
            self.diag_meta_lbl.configure(text="Chưa có dữ liệu quét OCR. Bấm 'Quét chẩn đoán ngay' để kiểm tra.")
            return
        meta = (
            f"Lần quét: {self._last_diag.get('timestamp', '—')}  •  Nguồn: {self._last_diag.get('capture_source', '—')}\n"
            f"Cửa sổ: {self._last_diag.get('window_title', '—')}\n"
            f"Telemetry: {self._last_diag.get('quota_summary', '—')}\n"
            f"Trạng thái: {self._last_diag.get('lock_status', '—')}\n"
            f"Kết quả OCR: {self._last_diag.get('notice_summary', '—')}"
        )
        self.diag_meta_lbl.configure(text=meta)
        self.diag_box.configure(state="normal")
        self.diag_box.delete("1.0", "end")
        banner = self._last_diag.get("banner_text") or "(Trống)"
        inp = self._last_diag.get("input_text") or "(Trống)"
        self.diag_box.insert("end", "── VÙNG THẺ NỔI / MODAL ──\n" + banner + "\n\n")
        self.diag_box.insert("end", "── VÙNG Ô NHẬP LIỆU ──\n" + inp + "\n")
        self.diag_box.configure(state="disabled")

    # ------------------------------------------------------------------ Polling / Countdown
    def _poll_ui_queue(self) -> None:
        if self._closing:
            return
        while True:
            try:
                kind, args = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            if kind == "log":
                self._append_log_line(args[0], args[1])
            elif kind == "diag":
                self._render_diagnostic(args[0])
            elif kind == "quota":
                self._render_quota_telemetry(args[0])
            elif kind == "status":
                code, title, sub, wake_dt, cnt = args
                self._status_code = code
                if wake_dt != self._current_wake_dt:
                    self._current_wake_dt = wake_dt
                    if wake_dt is not None:
                        rem = max(1.0, (wake_dt - datetime.datetime.now()).total_seconds())
                        self._countdown_total_seconds = rem
                    else:
                        self._countdown_total_seconds = 0.0
                color, _ = STATUS_META.get(code, (IOS_BLUE, code))
                self.dot_label.configure(text_color=color)
                self.status_label.configure(text=title)
                self.subtitle_label.configure(text=sub)
                self._update_counter_label(cnt)
                self._apply_toggle_btn_style(code == "PAUSED")
            elif kind == "history":
                self._refresh_history_view()
            elif kind == "notify":
                title, msg, nkind = args
                if self.config_data.get("enable_notifications", True):
                    if self._tray_icon:
                        try:
                            self._tray_icon.notify(msg, title)
                        except Exception:
                            pass
                    if self.config_data.get("enable_sound", True):
                        play_gentle_chime(nkind)

        self._poll_after_id = self.after(150, self._poll_ui_queue)

    def _tick_countdown_label(self) -> None:
        if self._closing:
            return
        if self._status_code in ("COUNTDOWN", "BUFFER") and self._current_wake_dt is not None:
            rem = max(0.0, (self._current_wake_dt - datetime.datetime.now()).total_seconds())
            rem_i = int(rem)
            hrs = rem_i // 3600
            mins = (rem_i % 3600) // 60
            secs = rem_i % 60
            accent = IOS_AMBER if self._status_code == "BUFFER" else IOS_BLUE
            self.countdown_label.configure(text=f"{hrs:02d}:{mins:02d}:{secs:02d}", text_color=accent)
            frac = 1.0 if self._countdown_total_seconds <= 0 else min(1.0, max(0.0, rem / self._countdown_total_seconds))
            self.countdown_progress.configure(progress_color=accent)
            self.countdown_progress.set(frac)
        elif self._status_code == "SLEEPING":
            self.countdown_label.configure(text="NGỦ S3", text_color=IOS_CYAN)
            self.countdown_progress.configure(progress_color=IOS_CYAN)
            self.countdown_progress.set(0.35)
        elif self._status_code == "CLI_RUNNING":
            self.countdown_label.configure(text="CLI CHẠY", text_color=IOS_CYAN)
            self.countdown_progress.configure(progress_color=IOS_CYAN)
            self.countdown_progress.set(0.75)
        elif self._status_code == "UNLOCKING":
            self.countdown_label.configure(text="CHỜ MỞ", text_color=IOS_AMBER)
            self.countdown_progress.configure(progress_color=IOS_AMBER)
            self.countdown_progress.set(0.5)
        elif self._status_code == "PAUSED":
            self.countdown_label.configure(text="TẠM DỪNG", text_color=IOS_SUB)
            self.countdown_progress.configure(progress_color=IOS_SUB)
            self.countdown_progress.set(0.0)
        elif self._status_code == "WAITING_WINDOW":
            self.countdown_label.configure(text="CHỜ APP", text_color=IOS_RED)
            self.countdown_progress.configure(progress_color=IOS_RED)
            self.countdown_progress.set(0.15)
        else:
            self.countdown_label.configure(text="00:00:00", text_color=IOS_GREEN)
            self.countdown_progress.configure(progress_color=IOS_GREEN)
            self.countdown_progress.set(1.0)
        if self._tick_after_id is not None:
            try:
                self.after_cancel(self._tick_after_id)
            except Exception:
                pass
            self._tick_after_id = None
        self._tick_after_id = self.after(300, self._tick_countdown_label)

    # ------------------------------------------------------------------ Overlap-aware auto-minimize
    def _before_ocr_capture_from_worker(self) -> None:
        if self._closing:
            return
        target_win = cw.find_codex_window(self.config_data)
        target_rect = target_win.rect if target_win else None
        ev = threading.Event()

        def _hide() -> None:
            try:
                if self.state() == "withdrawn":
                    self._was_visible_before_ocr = False
                    return
                if target_rect is not None:
                    my_rect = _get_hwnd_rect(int(self.winfo_id()))
                    if my_rect is None:
                        x, y = self.winfo_rootx(), self.winfo_rooty()
                        my_rect = (x, y, x + self.winfo_width(), y + self.winfo_height())
                    if not _rects_intersect(my_rect, target_rect):
                        self._was_visible_before_ocr = False
                        return
                self._was_visible_before_ocr = True
                self.withdraw()
            finally:
                ev.set()

        self.after(0, _hide)
        ev.wait(timeout=1.0)

    def _after_ocr_capture_from_worker(self) -> None:
        if self._closing:
            return
        if not self._was_visible_before_ocr:
            return
        ev = threading.Event()

        def _restore() -> None:
            try:
                if self._was_visible_before_ocr and not self._closing:
                    self.deiconify()
                    self._was_visible_before_ocr = False
            finally:
                ev.set()

        self.after(0, _restore)
        ev.wait(timeout=1.0)

    # ------------------------------------------------------------------ System Tray
    def _start_tray_icon(self) -> None:
        try:
            img = Image.open(ICON_PNG_PATH)
            menu = pystray.Menu(
                pystray.MenuItem("Hiện app", lambda _icon, _item: self.after(0, self._show_from_tray), default=True),
                pystray.MenuItem("Bật / Tạm dừng canh", lambda _icon, _item: self.after(0, self._on_toggle_pause)),
                pystray.MenuItem("Quét OCR ngay", lambda _icon, _item: self.after(0, self._on_scan_now)),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Thoát", lambda _icon, _item: self.after(0, self.quit_app)),
            )
            self._tray_icon = pystray.Icon("codex_quota_watcher", img, "Codex Quota Watcher", menu)
            self._tray_icon.run_detached()
        except Exception as e:
            self.logger.warning("Không khởi tạo được System Tray: %s", e)
            self._tray_icon = None

    def _show_from_tray(self) -> None:
        if self._closing:
            return
        self.deiconify()
        self.lift()

    def _hide_to_tray(self) -> None:
        self.withdraw()
        if self._tray_icon and not self._tray_notified_once:
            self._tray_notified_once = True
            try:
                self._tray_icon.notify("App đang chạy ngầm ở khay hệ thống.", "Codex Quota Watcher")
            except Exception:
                pass

    def _on_window_close(self) -> None:
        if self.config_data.get("minimize_to_tray", True) and self._tray_icon is not None:
            self._hide_to_tray()
        else:
            self.quit_app()

    def quit_app(self) -> None:
        if self._closing:
            return
        self._closing = True
        for aid in (self._poll_after_id, self._tick_after_id, self._toast_after_id):
            if aid is not None:
                try:
                    self.after_cancel(aid)
                except Exception:
                    pass
        try:
            self.engine.stop()
        except Exception:
            pass
        if self._tray_icon is not None:
            try:
                self._tray_icon.stop()
            except Exception:
                pass
            self._tray_icon = None
        try:
            self.destroy()
        except Exception:
            pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Codex Quota Watcher GUI")
    parser.add_argument("--smoke-test", action="store_true", help="Khởi tạo UI kiểm tra rồi thoát ngay")
    args = parser.parse_args(argv)

    try:
        app = CodexWatcherApp(
            config_path=CONFIG_PATH,
            start_engine=not args.smoke_test,
            start_tray=True,
            smoke_test=args.smoke_test,
        )
        if args.smoke_test:
            app.update_idletasks()
            app.quit_app()
            return 0
        app.mainloop()
        return 0
    except Exception:
        with GUI_ERROR_LOG.open("a", encoding="utf-8") as f:
            f.write(f"\n[{datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}]\n")
            f.write(traceback.format_exc())
        raise


if __name__ == "__main__":
    raise SystemExit(main())
