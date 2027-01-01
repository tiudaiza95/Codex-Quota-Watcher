"""iOS 18 Dark Mode Desktop GUI + System Tray app for Codex Quota Watcher."""

from __future__ import annotations

import argparse
import ctypes
import datetime
import json
import math
from pathlib import Path
import queue
import threading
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
IOS_DOCK = "#141416"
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
    "power",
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

PRESET_NAMES = ("Ban ngày", "Treo đêm", "Ngủ sâu S3")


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
        draw.rounded_rectangle([0.34 * s, 0.14 * s, 0.66 * s, 0.27 * s], radius=0.05 * s, fill=color)
        draw.polygon([P(0.39, 0.26), P(0.61, 0.26), P(0.64, 0.52), P(0.36, 0.52)], fill=color)
        _draw_thick_polyline(draw, [P(0.24, 0.54), P(0.76, 0.54)], color, stroke * 1.05)
        _draw_thick_polyline(draw, [P(0.50, 0.54), P(0.50, 0.87)], color, stroke * 0.95)
    elif name == "power":
        cx, cy = 0.50 * s, 0.54 * s
        r = 0.30 * s
        w_int = max(1, int(round(stroke * 1.05)))
        draw.arc([cx - r, cy - r, cx + r, cy + r], start=310, end=230, fill=color, width=w_int)
        r_mid = r - w_int / 2.0
        for deg in (310, 230):
            rad = math.radians(deg)
            _draw_rounded_cap(draw, cx + math.cos(rad) * r_mid, cy + math.sin(rad) * r_mid, w_int / 2.0, color)
        _draw_thick_polyline(draw, [P(0.50, 0.16), P(0.50, 0.50)], color, stroke * 1.05)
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


def _style_textbox_ios(tb: ctk.CTkTextbox, hide_x_scroll: bool = True) -> None:
    """Apply subtle dark iOS scrollbar styling and permanently suppress redundant horizontal scrollbar."""
    try:
        tb.configure(scrollbar_button_color="#2C2C2E", scrollbar_button_hover_color="#48484A")
    except Exception:
        pass
    if hide_x_scroll:
        try:
            tb._hide_x_scrollbar = True
            tb._x_scrollbar.grid_forget()
            tb._x_scrollbar.grid = lambda *_a, **_kw: None  # prevent CTk 100ms loop from re-mapping it
        except Exception:
            pass


def _apply_window_dark_chrome(win: Any) -> None:
    """Enable Windows dark titlebar (attr 20, fallback 19) and set app icon."""
    try:
        if ICON_ICO_PATH.exists():
            win.iconbitmap(str(ICON_ICO_PATH))
    except Exception:
        pass
    try:
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
        val = ctypes.c_int(1)
        res = ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val), ctypes.sizeof(val))
        if res != 0:
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 19, ctypes.byref(val), ctypes.sizeof(val))
    except Exception:
        pass


def acquire_single_instance_mutex(
    name: str = "Local\\CodexQuotaWatcher_SingleInstance_v1",
    focus_existing: bool = True,
) -> int | None:
    """Create a named Win32 mutex to prevent launching duplicate GUI watchers."""
    k32 = ctypes.windll.kernel32
    u32 = ctypes.windll.user32
    k32.CreateMutexW.restype = ctypes.c_void_p
    handle = k32.CreateMutexW(None, False, name)
    if not handle:
        return None
    if int(k32.GetLastError()) == 183:  # ERROR_ALREADY_EXISTS
        k32.CloseHandle(ctypes.c_void_p(handle))
        if focus_existing:
            try:
                hwnd = u32.FindWindowW(None, "Codex Quota Watcher")
                if hwnd:
                    u32.ShowWindow(hwnd, cw.SW_SHOW)
                    u32.ShowWindow(hwnd, cw.SW_RESTORE)
                    u32.SetForegroundWindow(hwnd)
            except Exception:
                pass
        return None
    return int(handle)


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
        self._adv_expanded = False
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
        win_h = min(720, max(620, screen_h - 80))
        self.minsize(388, 600)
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
            "chevron_down": make_ios_icon("chevron_down", IOS_TEXT_SOFT, size=16),
            "chevron_right_blue": make_ios_icon("chevron_right", IOS_BLUE, size=12),
            "chevron_right_sub": make_ios_icon("chevron_right", IOS_SUB, size=13),
            "pin_idle": make_ios_icon("pin", IOS_TEXT_SOFT, size=15),
            "pin_active": make_ios_icon("pin", IOS_TEXT, size=15),
            "power_red": make_ios_icon("power", IOS_RED, size=15),
            "pause_dark": make_ios_icon("pause", "#000000", size=17),
            "play_dark": make_ios_icon("play", "#000000", size=17),
            "scan_blue": make_ios_icon("scan", IOS_BLUE, size=18),
            "send_green": make_ios_icon("send", IOS_GREEN, size=18),
            "open_white": make_ios_icon("open_app", IOS_TEXT, size=18),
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

        self.page_host = ctk.CTkFrame(self, fg_color=IOS_BG, corner_radius=0)
        self.page_host.grid(row=0, column=0, sticky="nsew")
        self.page_host.grid_rowconfigure(0, weight=1)
        self.page_host.grid_columnconfigure(0, weight=1)

        self.pages: dict[str, ctk.CTkFrame] = {
            "home": self._build_home_page(self.page_host),
            "prompt": self._build_prompt_page(self.page_host),
            "history": self._build_history_page(self.page_host),
            "settings": self._build_settings_page(self.page_host),
        }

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
        dock_wrap = ctk.CTkFrame(self, fg_color=IOS_DOCK, corner_radius=0, height=54)
        dock_wrap.grid(row=1, column=0, sticky="ew")
        dock_wrap.grid_propagate(False)
        ctk.CTkFrame(dock_wrap, fg_color=IOS_SEP, height=1, corner_radius=0).pack(fill="x", side="top")

        dock_inner = ctk.CTkFrame(dock_wrap, fg_color="transparent")
        dock_inner.pack(fill="both", expand=True, padx=6, pady=(2, 3))
        for i in range(4):
            dock_inner.grid_columnconfigure(i, weight=1)

        self._nav_buttons: dict[str, ctk.CTkButton] = {}
        for idx, (key, label) in enumerate(
            [("home", "Trang chủ"), ("prompt", "Prompt"), ("history", "Lịch sử"), ("settings", "Cài đặt")]
        ):
            btn = ctk.CTkButton(
                dock_inner,
                text=label,
                image=self._icons[f"tab_{key}_off"],
                compound="top",
                height=44,
                corner_radius=10,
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
            on = name == key
            btn.configure(
                text_color=IOS_BLUE if on else IOS_SUB,
                fg_color="transparent",
                image=self._icons[f"tab_{name}_{'on' if on else 'off'}"],
            )

    def _show_toast(self, text: str, color: str = IOS_GREEN) -> None:
        if self._closing:
            return
        if self._toast_after_id is not None:
            try:
                self.after_cancel(self._toast_after_id)
            except Exception:
                pass
            self._toast_after_id = None
        self.toast_label.configure(
            text=text, fg_color=color, text_color="#000000" if color != IOS_RED else "#FFFFFF"
        )
        self.toast_label.place(relx=0.5, rely=0.88, anchor="center")
        self.toast_label.lift()

        def _hide() -> None:
            self._toast_after_id = None
            try:
                self.toast_label.place_forget()
            except Exception:
                pass

        self._toast_after_id = self.after(1800, _hide)

    # ------------------------------------------------------------------ TAB 1: HOME
    def _build_home_page(self, parent: Any) -> ctk.CTkFrame:
        page = ctk.CTkFrame(parent, fg_color=IOS_BG, corner_radius=0)

        # Compact iOS Header (42px)
        hdr = ctk.CTkFrame(page, fg_color="transparent")
        hdr.pack(fill="x", padx=14, pady=(8, 6))
        ctk.CTkLabel(hdr, text="Quota Watcher", font=self._font(17, "bold"), text_color=IOS_TEXT).pack(side="left")

        right_bar = ctk.CTkFrame(hdr, fg_color="transparent")
        right_bar.pack(side="right")

        ctk.CTkButton(
            right_bar,
            text="Kiểm tra",
            height=28,
            width=64,
            corner_radius=14,
            fg_color="#122B20",
            hover_color="#1A3E2E",
            border_width=1,
            border_color="#1E4D37",
            text_color=IOS_GREEN,
            font=self._font(11, "bold"),
            command=self._open_preflight_dialog,
        ).pack(side="left", padx=(0, 5))

        self.pin_btn = ctk.CTkButton(
            right_bar,
            text="",
            image=self._icons["pin_idle"],
            width=30,
            height=30,
            corner_radius=15,
            border_spacing=0,
            fg_color=IOS_CARD,
            hover_color=IOS_ELEVATED,
            border_width=1,
            border_color=IOS_BORDER_SUBTLE,
            command=self._toggle_always_on_top,
        )
        self.pin_btn.pack(side="left", padx=(0, 4))

        self.tray_btn = ctk.CTkButton(
            right_bar,
            text="",
            image=self._icons["chevron_down"],
            width=30,
            height=30,
            corner_radius=15,
            border_spacing=0,
            fg_color=IOS_CARD,
            hover_color=IOS_ELEVATED,
            border_width=1,
            border_color=IOS_BORDER_SUBTLE,
            command=self._hide_to_tray,
        )
        self.tray_btn.pack(side="left", padx=(0, 4))

        self.quit_btn = ctk.CTkButton(
            right_bar,
            text="",
            image=self._icons["power_red"],
            width=30,
            height=30,
            corner_radius=15,
            border_spacing=0,
            fg_color="#331818",
            hover_color="#4D2222",
            border_width=1,
            border_color="#5C2828",
            command=self.quit_app,
        )
        self.quit_btn.pack(side="left")

        # Live Activity Hero Card
        hero = ctk.CTkFrame(
            page,
            fg_color=IOS_CARD,
            corner_radius=20,
            border_width=1,
            border_color=IOS_BORDER_SUBTLE,
        )
        hero.pack(fill="x", padx=14, pady=(0, 6))

        top_row = ctk.CTkFrame(hero, fg_color="transparent")
        top_row.pack(fill="x", padx=12, pady=(8, 0))

        status_pill = ctk.CTkFrame(
            top_row,
            fg_color=IOS_ELEVATED,
            corner_radius=12,
            border_width=1,
            border_color="#38383A",
        )
        status_pill.pack(side="left")
        self.dot_label = ctk.CTkLabel(status_pill, text="●", font=self._font(10), text_color=IOS_GREEN, width=11)
        self.dot_label.pack(side="left", padx=(9, 4), pady=2)
        self.status_label = ctk.CTkLabel(status_pill, text="Đang canh quota", font=self._font(11, "bold"), text_color=IOS_TEXT)
        self.status_label.pack(side="left", padx=(0, 9), pady=2)

        self.mode_pill = ctk.CTkLabel(
            top_row,
            text="CLI → GUI",
            font=self._font(10, "bold"),
            text_color=IOS_CYAN,
            fg_color="#162230",
            corner_radius=10,
            padx=8,
            pady=2,
        )
        self.mode_pill.pack(side="right")

        self.countdown_label = ctk.CTkLabel(
            hero,
            text="00:00:00",
            font=self._font(34, "bold", family="Consolas"),
            text_color=IOS_GREEN,
        )
        self.countdown_label.pack(pady=(4, 2))

        self.countdown_progress = ctk.CTkProgressBar(
            hero,
            height=4,
            corner_radius=2,
            fg_color="#2A2A2E",
            progress_color=IOS_GREEN,
        )
        self.countdown_progress.set(1.0)
        self.countdown_progress.pack(fill="x", padx=14, pady=(0, 3))

        self.subtitle_label = ctk.CTkLabel(
            hero,
            text="Đang quét kép (Telemetry + OCR)...",
            font=self._font(11),
            text_color=IOS_SUB,
            wraplength=356,
            justify="center",
        )
        self.subtitle_label.pack(padx=12, pady=(0, 6))

        # Fixed-height Dual Quota Strip (prevents CTkFrame empty vertical expansion!)
        quota_strip = ctk.CTkFrame(
            hero,
            fg_color=IOS_INSET,
            corner_radius=14,
            border_width=1,
            border_color="#262629",
            height=60,
        )
        quota_strip.pack(fill="x", padx=12, pady=(0, 6))
        quota_strip.pack_propagate(False)

        q5 = ctk.CTkFrame(quota_strip, fg_color="transparent")
        q5.pack(side="left", fill="both", expand=True, padx=(10, 8), pady=5)
        q5_top = ctk.CTkFrame(q5, fg_color="transparent")
        q5_top.pack(fill="x")
        ctk.CTkLabel(q5_top, text="Hạn mức 5 giờ", font=self._font(10, "bold"), text_color=IOS_SUB).pack(side="left")
        self.five_hour_val_lbl = ctk.CTkLabel(q5_top, text="—", font=self._font(11, "bold"), text_color=IOS_TEXT_SOFT)
        self.five_hour_val_lbl.pack(side="right")
        self.five_hour_bar = ctk.CTkProgressBar(q5, height=5, corner_radius=3, fg_color=IOS_ELEVATED, progress_color=IOS_GREEN)
        self.five_hour_bar.set(0.0)
        self.five_hour_bar.pack(fill="x", pady=(4, 2))
        self.five_hour_reset_lbl = ctk.CTkLabel(q5, text="Hồi: —", font=self._font(10), text_color=IOS_MUTED, anchor="w")
        self.five_hour_reset_lbl.pack(fill="x")

        ctk.CTkFrame(quota_strip, fg_color="#262629", width=1).pack(side="left", fill="y", pady=10)

        qw = ctk.CTkFrame(quota_strip, fg_color="transparent")
        qw.pack(side="left", fill="both", expand=True, padx=(8, 10), pady=5)
        qw_top = ctk.CTkFrame(qw, fg_color="transparent")
        qw_top.pack(fill="x")
        ctk.CTkLabel(qw_top, text="Hạn mức tuần", font=self._font(10, "bold"), text_color=IOS_SUB).pack(side="left")
        self.weekly_val_lbl = ctk.CTkLabel(qw_top, text="—", font=self._font(11, "bold"), text_color=IOS_TEXT_SOFT)
        self.weekly_val_lbl.pack(side="right")
        self.weekly_bar = ctk.CTkProgressBar(qw, height=5, corner_radius=3, fg_color=IOS_ELEVATED, progress_color=IOS_BLUE)
        self.weekly_bar.set(0.0)
        self.weekly_bar.pack(fill="x", pady=(4, 2))
        self.weekly_reset_lbl = ctk.CTkLabel(qw, text="Hồi: —", font=self._font(10), text_color=IOS_MUTED, anchor="w")
        self.weekly_reset_lbl.pack(fill="x")

        # Bottom compact target + counters row (tap badge to jump to Prompt tab)
        meta_row = ctk.CTkFrame(hero, fg_color="transparent")
        meta_row.pack(fill="x", padx=12, pady=(0, 8))
        self.target_badge = ctk.CTkLabel(
            meta_row,
            text="Codex • Tự động",
            font=self._font(10, "bold"),
            text_color=IOS_BLUE,
            fg_color="#122133",
            corner_radius=9,
            padx=8,
            pady=3,
            cursor="hand2",
        )
        self.target_badge.pack(side="left")
        self.target_badge.bind("<Button-1>", lambda _e: self._switch_tab("prompt"))

        self.today_pill = ctk.CTkLabel(
            meta_row,
            text="Hôm nay: 0",
            font=self._font(10, "bold"),
            fg_color=IOS_INSET,
            text_color=IOS_GREEN,
            corner_radius=9,
            padx=8,
            pady=3,
        )
        self.today_pill.pack(side="right")

        self.session_pill = ctk.CTkLabel(
            meta_row,
            text="Phiên: 0/10",
            font=self._font(10, "bold"),
            fg_color=IOS_INSET,
            text_color=IOS_TEXT_SOFT,
            corner_radius=9,
            padx=8,
            pady=3,
        )
        self.session_pill.pack(side="right", padx=(0, 5))

        # 1-Tap Overnight Preset Card
        preset_card = ctk.CTkFrame(
            page,
            fg_color=IOS_CARD,
            corner_radius=16,
            border_width=1,
            border_color=IOS_BORDER_SUBTLE,
        )
        preset_card.pack(fill="x", padx=14, pady=(0, 6))

        p_hdr = ctk.CTkFrame(preset_card, fg_color="transparent")
        p_hdr.pack(fill="x", padx=12, pady=(6, 3))
        ctk.CTkLabel(p_hdr, text="CHẾ ĐỘ TREO MÁY", font=self._font(10, "bold"), text_color=IOS_SUB).pack(side="left")
        self.preset_state_lbl = ctk.CTkLabel(p_hdr, text="Treo đêm", font=self._font(10, "bold"), text_color=IOS_CYAN)
        self.preset_state_lbl.pack(side="right")

        self.home_preset_seg = ctk.CTkSegmentedButton(
            preset_card,
            values=list(PRESET_NAMES),
            selected_color=IOS_BLUE,
            selected_hover_color=IOS_BLUE_HOVER,
            unselected_color=IOS_INSET,
            unselected_hover_color=IOS_ELEVATED,
            fg_color=IOS_INSET,
            text_color=IOS_TEXT,
            corner_radius=10,
            height=28,
            font=self._font(11, "bold"),
            command=self._apply_preset,
        )
        self.home_preset_seg.pack(fill="x", padx=10, pady=(0, 5))

        self.awake_pill_wrap = ctk.CTkFrame(preset_card, fg_color="#112217", corner_radius=9, height=22)
        self.awake_pill_wrap.pack(fill="x", padx=10, pady=(0, 6))
        self.awake_pill_wrap.pack_propagate(False)
        self.awake_indicator = ctk.CTkLabel(
            self.awake_pill_wrap,
            text="Chống Sleep: BẬT • Tắt màn khi chờ • Eco",
            font=self._font(10, "bold"),
            text_color=IOS_GREEN,
            anchor="w",
        )
        self.awake_indicator.pack(fill="both", expand=True, padx=9)

        # Primary CTA Pill
        self.toggle_btn = ctk.CTkButton(
            page,
            text="  Tạm dừng canh",
            image=self._icons["pause_dark"],
            compound="left",
            height=40,
            corner_radius=20,
            fg_color=IOS_AMBER,
            hover_color=IOS_AMBER_HOVER,
            text_color="#000000",
            font=self._font(13, "bold"),
            command=self._on_toggle_pause,
        )
        self.toggle_btn.pack(fill="x", padx=14, pady=(0, 6))

        # 3 Control Center Quick Tiles
        tiles = ctk.CTkFrame(page, fg_color="transparent")
        tiles.pack(fill="x", padx=14, pady=(0, 6))
        for i in range(3):
            tiles.grid_columnconfigure(i, weight=1)

        self.scan_btn = ctk.CTkButton(
            tiles,
            text="Quét ngay",
            image=self._icons["scan_blue"],
            compound="top",
            height=52,
            corner_radius=14,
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
            height=52,
            corner_radius=14,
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
            height=52,
            corner_radius=14,
            fg_color=IOS_CARD,
            hover_color=IOS_ELEVATED,
            border_width=1,
            border_color="#2A2A2E",
            text_color=IOS_TEXT,
            font=self._font(11, "bold"),
            command=self._on_focus_target,
        )
        self.focus_btn.grid(row=0, column=2, padx=(4, 0), sticky="ew")

        # Compact Recent Activity Card (guaranteed fully visible even at 400x640!)
        recent = ctk.CTkFrame(
            page,
            fg_color=IOS_CARD,
            corner_radius=15,
            border_width=1,
            border_color=IOS_BORDER_SUBTLE,
        )
        recent.pack(fill="x", padx=14, pady=(0, 6))

        rec_hdr = ctk.CTkFrame(recent, fg_color="transparent")
        rec_hdr.pack(fill="x", padx=12, pady=(6, 1))
        ctk.CTkLabel(rec_hdr, text="GẦN ĐÂY", font=self._font(10, "bold"), text_color=IOS_SUB).pack(side="left")
        ctk.CTkButton(
            rec_hdr,
            text="Chẩn đoán",
            image=self._icons["chevron_right_blue"],
            compound="right",
            height=22,
            width=86,
            corner_radius=11,
            fg_color="#1A2636",
            hover_color="#223347",
            text_color=IOS_BLUE,
            font=self._font(10, "bold"),
            command=self._jump_to_diagnostics,
        ).pack(side="right")

        self.recent_title_lbl = ctk.CTkLabel(
            recent,
            text="Chưa có phiên hồi quota nào hôm nay",
            font=self._font(12, "bold"),
            text_color=IOS_TEXT_SOFT,
            anchor="w",
        )
        self.recent_title_lbl.pack(fill="x", padx=12, pady=(1, 0))

        self.recent_sub_lbl = ctk.CTkLabel(
            recent,
            text="Mọi lần tự động gửi lệnh thành công sẽ hiển thị tại đây.",
            font=self._font(10),
            text_color=IOS_SUB,
            anchor="w",
        )
        self.recent_sub_lbl.pack(fill="x", padx=12, pady=(0, 7))

        return page

    # ------------------------------------------------------------------ TAB 2: PROMPT
    def _build_prompt_page(self, parent: Any) -> ctk.CTkFrame:
        page = ctk.CTkFrame(parent, fg_color=IOS_BG, corner_radius=0)

        hdr = ctk.CTkFrame(page, fg_color="transparent")
        hdr.pack(fill="x", padx=14, pady=(10, 8))
        ctk.CTkLabel(hdr, text="Prompt & Đoạn chat", font=self._font(21, "bold"), text_color=IOS_TEXT).pack(anchor="w")

        # Target Chat Card
        chat_card = ctk.CTkFrame(page, fg_color=IOS_CARD, corner_radius=16, border_width=1, border_color=IOS_SEP)
        chat_card.pack(fill="x", padx=14, pady=(0, 8))

        c_hdr = ctk.CTkFrame(chat_card, fg_color="transparent")
        c_hdr.pack(fill="x", padx=12, pady=(9, 4))
        ctk.CTkLabel(c_hdr, text="ĐOẠN CHAT MỤC TIÊU", font=self._font(10, "bold"), text_color=IOS_SUB).pack(side="left")
        ctk.CTkButton(
            c_hdr,
            text="Làm mới",
            width=60,
            height=22,
            corner_radius=11,
            fg_color=IOS_ELEVATED,
            hover_color=IOS_HOVER,
            text_color=IOS_CYAN,
            font=self._font(10, "bold"),
            command=self._refresh_recent_threads_ui,
        ).pack(side="right")

        inp_row = ctk.CTkFrame(chat_card, fg_color="transparent")
        inp_row.pack(fill="x", padx=12, pady=(0, 4))
        self.target_chat_entry = ctk.CTkEntry(
            inp_row,
            height=34,
            corner_radius=10,
            fg_color=IOS_INSET,
            border_width=1,
            border_color=IOS_SEP,
            text_color=IOS_TEXT,
            placeholder_text="Để trống = dùng đoạn chat đang mở",
            font=self._font(12),
        )
        self.target_chat_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.target_chat_entry.bind("<FocusOut>", lambda _e: self._on_target_chat_typed())
        self.target_chat_entry.bind("<Return>", lambda _e: self._on_target_chat_typed())
        ctk.CTkButton(
            inp_row,
            text="×",
            width=32,
            height=34,
            corner_radius=10,
            fg_color=IOS_INSET,
            hover_color=IOS_ELEVATED,
            text_color=IOS_SUB,
            font=self._font(14, "bold"),
            command=lambda: self._pick_target_chat("", ""),
        ).pack(side="right")

        self.target_thread_lbl = ctk.CTkLabel(
            chat_card,
            text="Thread ID: Tự động chọn theo đoạn chat mở / gần nhất",
            font=self._font(10),
            text_color=IOS_CYAN,
            anchor="w",
        )
        self.target_thread_lbl.pack(fill="x", padx=12, pady=(0, 4))

        self.recent_threads_frame = ctk.CTkFrame(chat_card, fg_color="transparent")
        self.recent_threads_frame.pack(fill="x", padx=12, pady=(0, 9))
        self._refresh_recent_threads_ui()

        # Prompt Editor Card — pack btn_row at bottom FIRST so buttons NEVER get clipped!
        prompt_card = ctk.CTkFrame(page, fg_color=IOS_CARD, corner_radius=16, border_width=1, border_color=IOS_SEP)
        prompt_card.pack(fill="both", expand=True, padx=14, pady=(0, 8))

        phdr = ctk.CTkFrame(prompt_card, fg_color="transparent")
        phdr.pack(fill="x", side="top", padx=12, pady=(9, 4))
        ctk.CTkLabel(phdr, text="NỘI DUNG GỬI TIẾP TỤC", font=self._font(10, "bold"), text_color=IOS_SUB).pack(side="left")
        self.prompt_count_pill = ctk.CTkLabel(
            phdr,
            text="0 ký tự",
            font=self._font(10, "bold"),
            fg_color=IOS_ELEVATED,
            text_color=IOS_BLUE,
            corner_radius=9,
            padx=8,
            pady=2,
        )
        self.prompt_count_pill.pack(side="right")

        btn_row = ctk.CTkFrame(prompt_card, fg_color="transparent")
        btn_row.pack(fill="x", side="bottom", padx=12, pady=(4, 10))
        for i in range(3):
            btn_row.grid_columnconfigure(i, weight=1)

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

        self.prompt_entry = ctk.CTkTextbox(
            prompt_card,
            height=110,
            corner_radius=12,
            fg_color=IOS_INSET,
            border_width=1,
            border_color=IOS_SEP,
            text_color=IOS_TEXT_SOFT,
            font=self._font(11),
            wrap="word",
        )
        _style_textbox_ios(self.prompt_entry)
        self.prompt_entry.pack(fill="both", expand=True, padx=12, pady=(0, 4))
        self.prompt_entry.bind("<KeyRelease>", lambda _e: self._update_prompt_count())

        return page

    # ------------------------------------------------------------------ TAB 3: HISTORY / LOG / DIAGNOSTICS
    def _build_history_page(self, parent: Any) -> ctk.CTkFrame:
        page = ctk.CTkFrame(parent, fg_color=IOS_BG, corner_radius=0)

        hdr = ctk.CTkFrame(page, fg_color="transparent")
        hdr.pack(fill="x", padx=14, pady=(10, 8))
        ctk.CTkLabel(hdr, text="Hoạt động", font=self._font(21, "bold"), text_color=IOS_TEXT).pack(anchor="w")

        self.hist_seg = ctk.CTkSegmentedButton(
            page,
            values=["Hôm nay", "Nhật ký", "Chẩn đoán OCR"],
            selected_color=IOS_BLUE,
            selected_hover_color=IOS_BLUE_HOVER,
            unselected_color=IOS_CARD,
            unselected_hover_color=IOS_ELEVATED,
            fg_color=IOS_CARD,
            text_color=IOS_TEXT,
            corner_radius=12,
            height=32,
            font=self._font(11, "bold"),
            command=self._on_hist_seg_changed,
        )
        self.hist_seg.pack(fill="x", padx=14, pady=(0, 8))
        self.hist_seg.set("Hôm nay")

        self.hist_body = ctk.CTkFrame(page, fg_color="transparent")
        self.hist_body.pack(fill="both", expand=True, padx=14, pady=(0, 8))
        self.hist_body.grid_rowconfigure(0, weight=1)
        self.hist_body.grid_columnconfigure(0, weight=1)

        # Subview 1: Today & Recent History (iOS Cards instead of raw Notepad text)
        self.sub_today = ctk.CTkFrame(self.hist_body, fg_color=IOS_CARD, corner_radius=16, border_width=1, border_color=IOS_SEP)
        hist_bar = ctk.CTkFrame(self.sub_today, fg_color="transparent")
        hist_bar.pack(fill="x", side="bottom", padx=10, pady=(4, 10))
        ctk.CTkButton(
            hist_bar,
            text="Làm mới",
            width=90,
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
            width=96,
            height=30,
            corner_radius=15,
            fg_color="#3A1D1D",
            hover_color="#522626",
            text_color=IOS_RED,
            font=self._font(11, "bold"),
            command=self._clear_history,
        ).pack(side="right")

        self.history_scroll = ctk.CTkScrollableFrame(
            self.sub_today,
            fg_color="transparent",
            corner_radius=0,
            scrollbar_button_color="#2C2C2E",
            scrollbar_button_hover_color="#48484A",
        )
        self.history_scroll.pack(fill="both", expand=True, padx=6, pady=(6, 2))

        # Subview 2: Live Logs (color-coded, copy button, no horizontal scrollbar)
        self.sub_log = ctk.CTkFrame(self.hist_body, fg_color=IOS_CARD, corner_radius=16, border_width=1, border_color=IOS_SEP)
        log_bar = ctk.CTkFrame(self.sub_log, fg_color="transparent")
        log_bar.pack(fill="x", side="bottom", padx=10, pady=(4, 10))
        ctk.CTkButton(
            log_bar,
            text="Sao chép",
            width=92,
            height=30,
            corner_radius=15,
            fg_color=IOS_ELEVATED,
            hover_color=IOS_HOVER,
            font=self._font(11, "bold"),
            command=self._copy_log,
        ).pack(side="left")
        ctk.CTkButton(
            log_bar,
            text="Xóa nhật ký",
            width=102,
            height=30,
            corner_radius=15,
            fg_color="#3A1D1D",
            hover_color="#522626",
            text_color=IOS_RED,
            font=self._font(11, "bold"),
            command=self._clear_log,
        ).pack(side="right")

        self.log_box = ctk.CTkTextbox(
            self.sub_log,
            height=120,
            fg_color=IOS_INSET,
            text_color="#CBD5E1",
            font=self._font(11, family="Consolas"),
            corner_radius=12,
            wrap="word",
        )
        _style_textbox_ios(self.log_box)
        try:
            self.log_box._textbox.tag_config("ok", foreground=IOS_GREEN)
            self.log_box._textbox.tag_config("warn", foreground=IOS_AMBER)
            self.log_box._textbox.tag_config("err", foreground=IOS_RED)
            self.log_box._textbox.tag_config("info", foreground="#CBD5E1")
        except Exception:
            pass
        self.log_box.pack(fill="both", expand=True, padx=10, pady=(10, 4))
        self.log_box.configure(state="disabled")

        # Subview 3: OCR Diagnostics
        self.sub_diag = ctk.CTkFrame(self.hist_body, fg_color=IOS_CARD, corner_radius=16, border_width=1, border_color=IOS_SEP)
        diag_meta_card = ctk.CTkFrame(self.sub_diag, fg_color=IOS_INSET, corner_radius=12, border_width=1, border_color="#262629")
        diag_meta_card.pack(fill="x", side="top", padx=10, pady=(10, 4))
        self.diag_meta_lbl = ctk.CTkLabel(
            diag_meta_card,
            text="Chưa có dữ liệu quét OCR.",
            font=self._font(11),
            text_color=IOS_TEXT_SOFT,
            justify="left",
            anchor="w",
            wraplength=330,
        )
        self.diag_meta_lbl.pack(fill="x", padx=10, pady=8)

        diag_bar = ctk.CTkFrame(self.sub_diag, fg_color="transparent")
        diag_bar.pack(fill="x", side="bottom", padx=10, pady=(4, 10))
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

        self.diag_box = ctk.CTkTextbox(
            self.sub_diag,
            height=120,
            fg_color=IOS_INSET,
            text_color=IOS_TEXT_SOFT,
            font=self._font(11, family="Consolas"),
            corner_radius=12,
            wrap="word",
        )
        _style_textbox_ios(self.diag_box)
        self.diag_box.pack(fill="both", expand=True, padx=10, pady=(2, 4))
        self.diag_box.configure(state="disabled")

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

    # ------------------------------------------------------------------ TAB 4: SETTINGS (Simple + Collapsible Advanced)
    def _build_settings_page(self, parent: Any) -> ctk.CTkFrame:
        page = ctk.CTkFrame(parent, fg_color=IOS_BG, corner_radius=0)

        hdr = ctk.CTkFrame(page, fg_color="transparent")
        hdr.pack(fill="x", padx=14, pady=(10, 4))
        ctk.CTkLabel(hdr, text="Cài đặt", font=self._font(21, "bold"), text_color=IOS_TEXT).pack(side="left")
        self.save_status_lbl = ctk.CTkLabel(hdr, text="Tự động lưu ✓", font=self._font(10, "bold"), text_color=IOS_GREEN)
        self.save_status_lbl.pack(side="right", pady=(4, 0))

        scroll = ctk.CTkScrollableFrame(
            page,
            fg_color=IOS_BG,
            corner_radius=0,
            scrollbar_button_color="#2C2C2E",
            scrollbar_button_hover_color="#48484A",
        )
        scroll.pack(fill="both", expand=True, padx=8, pady=(0, 4))

        # Section 1: THIẾT LẬP CHÍNH
        self._add_section_header(scroll, "THIẾT LẬP CHÍNH")
        c_main = self._make_group_card(scroll)

        ctk.CTkLabel(c_main, text="Chế độ treo máy 1 chạm", font=self._font(12), text_color=IOS_TEXT_SOFT).pack(
            anchor="w", padx=12, pady=(10, 4)
        )
        self.settings_preset_seg = ctk.CTkSegmentedButton(
            c_main,
            values=list(PRESET_NAMES),
            selected_color=IOS_BLUE,
            selected_hover_color=IOS_BLUE_HOVER,
            unselected_color=IOS_INSET,
            unselected_hover_color=IOS_ELEVATED,
            fg_color=IOS_INSET,
            text_color=IOS_TEXT,
            corner_radius=10,
            height=30,
            font=self._font(11, "bold"),
            command=self._apply_preset,
        )
        self.settings_preset_seg.pack(fill="x", padx=12, pady=(0, 8))
        ctk.CTkFrame(c_main, fg_color=IOS_SEP, height=1).pack(fill="x", padx=12)

        ctk.CTkLabel(c_main, text="Phương thức gửi (Codex)", font=self._font(12), text_color=IOS_TEXT_SOFT).pack(
            anchor="w", padx=12, pady=(8, 4)
        )
        self.send_method_seg = ctk.CTkSegmentedButton(
            c_main,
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
        self.send_method_seg.pack(fill="x", padx=12, pady=(0, 3))
        ctk.CTkLabel(
            c_main,
            text="Tự động: ưu tiên gửi ngầm CLI khi đóng Codex, tự dùng giao diện nếu Codex đang mở.",
            font=self._font(10),
            text_color=IOS_MUTED,
            wraplength=332,
            justify="left",
        ).pack(anchor="w", padx=12, pady=(0, 8))
        ctk.CTkFrame(c_main, fg_color=IOS_SEP, height=1).pack(fill="x", padx=12)

        ctk.CTkLabel(c_main, text="Tự hẹn giờ hồi khi hạn mức 5h còn ≤", font=self._font(12), text_color=IOS_TEXT_SOFT).pack(
            anchor="w", padx=12, pady=(8, 4)
        )
        self.threshold_seg = ctk.CTkSegmentedButton(
            c_main,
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
        self.threshold_seg.pack(fill="x", padx=12, pady=(0, 10))
        self.threshold_seg.set("5%")

        # Section 2: TIẾT KIỆM ĐIỆN & AN TOÀN
        self._add_section_header(scroll, "TIẾT KIỆM ĐIỆN & AN TOÀN")
        c_pwr = self._make_group_card(scroll)

        self.sleep_var = ctk.BooleanVar(value=True)
        self.allow_display_off_var = ctk.BooleanVar(value=True)
        self.force_display_off_var = ctk.BooleanVar(value=True)
        self.eco_power_var = ctk.BooleanVar(value=True)
        self.s3_sleep_var = ctk.BooleanVar(value=False)

        self._add_ios_switch_row(c_pwr, "Giữ máy thức (chống Sleep)", self.sleep_var, add_sep=True)
        self._add_ios_switch_row(c_pwr, "Cho phép tắt màn hình khi chờ", self.allow_display_off_var, add_sep=True)
        self._add_ios_switch_row(c_pwr, "Ép tắt màn hình ngay khi đếm ngược", self.force_display_off_var, add_sep=True)
        self._add_ios_switch_row(c_pwr, "Hạ sang Power saver khi đếm ngược", self.eco_power_var, add_sep=True)
        self._add_ios_switch_row(c_pwr, "Ngủ thật S3 & tự tỉnh trước 2 phút", self.s3_sleep_var, add_sep=True)

        ctk.CTkLabel(c_pwr, text="Nếu quá giờ chờ (TIMEOUT):", font=self._font(12), text_color=IOS_TEXT_SOFT).pack(
            anchor="w", padx=12, pady=(8, 4)
        )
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
        self.timeout_action_seg.pack(fill="x", padx=12, pady=(0, 8))
        self.timeout_action_seg.set("Không")

        warn_box = ctk.CTkFrame(c_pwr, fg_color="#2B2210", corner_radius=10)
        warn_box.pack(fill="x", padx=10, pady=(0, 10))
        ctk.CTkLabel(
            warn_box,
            text="⚠  Đặt 'Require sign-in on wakeup = Never' nếu bật Tắt màn hình / Ngủ S3.",
            font=self._font(10),
            text_color=IOS_AMBER,
            wraplength=330,
            justify="left",
        ).pack(anchor="w", padx=9, pady=6)

        # Section 3: CÀI ĐẶT NÂNG CAO (Collapsible Accordion — hidden by default)
        self.adv_toggle_btn = ctk.CTkButton(
            scroll,
            text="Cài đặt nâng cao (Thời gian, CLI, Ứng dụng khác)   ▸",
            height=38,
            corner_radius=14,
            fg_color=IOS_CARD,
            hover_color=IOS_ELEVATED,
            border_width=1,
            border_color=IOS_SEP,
            text_color=IOS_TEXT_SOFT,
            font=self._font(12, "bold"),
            anchor="w",
            command=self._toggle_advanced_settings,
        )
        self.adv_toggle_btn.pack(fill="x", padx=6, pady=(10, 4))

        self.advanced_body = ctk.CTkFrame(scroll, fg_color="transparent")

        # Advanced group A: Timing numbers
        self._add_section_header(self.advanced_body, "THỜI GIAN & XÁC NHẬN")
        c_time = self._make_group_card(self.advanced_body)
        num_grid = ctk.CTkFrame(c_time, fg_color="transparent")
        num_grid.pack(fill="x", padx=8, pady=8)
        num_grid.grid_columnconfigure(0, weight=1)
        num_grid.grid_columnconfigure(1, weight=1)
        self.buffer_entry = self._add_labeled_entry(num_grid, "Buffer sau hồi (giây)", 0, 0)
        self.retry_unlock_entry = self._add_labeled_entry(num_grid, "Thử mở trễ (giây)", 0, 1)
        self.poll_entry = self._add_labeled_entry(num_grid, "Chu kỳ quét (giây)", 1, 0)
        self.max_wait_entry = self._add_labeled_entry(num_grid, "Chờ tối đa (phút)", 1, 1)
        self.max_retries_entry = self._add_labeled_entry(num_grid, "Số phiên tối đa (0=∞)", 2, 0)
        self.verify_wait_entry = self._add_labeled_entry(num_grid, "Chờ xác nhận (giây)", 2, 1)
        self.idle_off_entry = self._add_labeled_entry(num_grid, "Tắt màn sau rỗi (giây)", 3, 0)

        # Advanced group B: CLI & Utilities switches
        self._add_section_header(self.advanced_body, "TÙY CHỌN CLI & TIỆN ÍCH")
        c_util = self._make_group_card(self.advanced_body)
        self.local_telemetry_var = ctk.BooleanVar(value=True)
        self.close_desktop_for_cli_var = ctk.BooleanVar(value=False)
        self.cli_full_access_var = ctk.BooleanVar(value=True)
        self.auto_retry_app_lock_var = ctk.BooleanVar(value=True)
        self.auto_close_dup_var = ctk.BooleanVar(value=True)
        self.auto_open_var = ctk.BooleanVar(value=True)
        self.tray_var = ctk.BooleanVar(value=False)
        self.notify_var = ctk.BooleanVar(value=True)
        self.auto_min_var = ctk.BooleanVar(value=True)
        self.auto_recover_var = ctk.BooleanVar(value=True)
        self.check_net_var = ctk.BooleanVar(value=True)
        self.save_diag_var = ctk.BooleanVar(value=True)

        self._add_ios_switch_row(c_util, "Đọc % hạn mức trực tiếp từ Codex", self.local_telemetry_var, add_sep=True)
        self._add_ios_switch_row(c_util, "Đóng Codex Desktop để chạy CLI ngầm", self.close_desktop_for_cli_var, add_sep=True)
        self._add_ios_switch_row(c_util, "Giữ quyền Toàn quyền khi chạy CLI", self.cli_full_access_var, add_sep=True)
        self._add_ios_switch_row(c_util, "Tự bấm 'Thử lại' khi mở ở app khác", self.auto_retry_app_lock_var, add_sep=True)
        self._add_ios_switch_row(c_util, "Tự đóng bản Codex trùng nếu bị khóa", self.auto_close_dup_var, add_sep=True)
        self._add_ios_switch_row(c_util, "Tự mở Codex khi khởi chạy", self.auto_open_var, add_sep=True)
        self._add_ios_switch_row(c_util, "Bấm × thu xuống khay (thay vì thoát)", self.tray_var, add_sep=True)
        self._add_ios_switch_row(c_util, "Thông báo Windows + Âm báo", self.notify_var, add_sep=True)
        self._add_ios_switch_row(c_util, "Tự ẩn cửa sổ khi chụp màn hình", self.auto_min_var, add_sep=True)
        self._add_ios_switch_row(c_util, "Tự làm mới Codex khi treo (Ctrl+R)", self.auto_recover_var, add_sep=True)
        self._add_ios_switch_row(c_util, "Kiểm tra mạng trước khi gửi lệnh", self.check_net_var, add_sep=True)
        self._add_ios_switch_row(c_util, "Lưu hộp đen chẩn đoán khi lỗi", self.save_diag_var, add_sep=False)

        # Advanced group C: Target App
        self._add_section_header(self.advanced_body, "ỨNG DỤNG MỤC TIÊU")
        c_app = self._make_group_card(self.advanced_body)
        self.target_app_var = ctk.StringVar(value="Codex")
        self.target_menu = ctk.CTkSegmentedButton(
            c_app,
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
        self.target_menu.pack(fill="x", padx=12, pady=(10, 6))
        ctk.CTkLabel(c_app, text="Tiêu đề cửa sổ tùy chỉnh", font=self._font(10), text_color=IOS_SUB).pack(
            anchor="w", padx=12, pady=(2, 2)
        )
        self.custom_title_entry = ctk.CTkEntry(
            c_app,
            height=30,
            corner_radius=9,
            fg_color=IOS_INSET,
            border_color=IOS_SEP,
            placeholder_text="Ví dụ: Cursor hoặc Windsurf",
        )
        self.custom_title_entry.pack(fill="x", padx=12, pady=(0, 6))
        self.custom_title_entry.bind("<FocusOut>", lambda _e: self._save_config_from_widgets())
        ctk.CTkLabel(c_app, text="Đường dẫn Codex (trống = tự dò)", font=self._font(10), text_color=IOS_SUB).pack(
            anchor="w", padx=12, pady=(2, 2)
        )
        exe_row = ctk.CTkFrame(c_app, fg_color="transparent")
        exe_row.pack(fill="x", padx=12, pady=(0, 10))
        self.codex_exe_entry = ctk.CTkEntry(
            exe_row,
            height=30,
            corner_radius=9,
            fg_color=IOS_INSET,
            border_color=IOS_SEP,
            placeholder_text="Tự tìm ChatGPT.exe",
        )
        self.codex_exe_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.codex_exe_entry.bind("<FocusOut>", lambda _e: self._save_config_from_widgets())
        ctk.CTkButton(
            exe_row,
            text="Chọn...",
            width=64,
            height=30,
            corner_radius=9,
            fg_color=IOS_ELEVATED,
            hover_color=IOS_HOVER,
            font=self._font(11, "bold"),
            command=self._browse_codex_exe,
        ).pack(side="right")

        ctk.CTkButton(
            scroll,
            text="Thoát Codex Quota Watcher",
            height=38,
            corner_radius=14,
            fg_color="#2A1515",
            hover_color="#3F1D1D",
            border_width=1,
            border_color="#5C2828",
            text_color=IOS_RED,
            font=self._font(12, "bold"),
            command=self.quit_app,
        ).pack(fill="x", padx=6, pady=(10, 4))

        ctk.CTkFrame(scroll, fg_color="transparent", height=10).pack()

        return page

    def _toggle_advanced_settings(self) -> None:
        self._adv_expanded = not self._adv_expanded
        if self._adv_expanded:
            self.adv_toggle_btn.configure(text="Cài đặt nâng cao (Thời gian, CLI, Ứng dụng khác)   ▾")
            self.advanced_body.pack(fill="x", padx=0, pady=(0, 4))
        else:
            self.adv_toggle_btn.configure(text="Cài đặt nâng cao (Thời gian, CLI, Ứng dụng khác)   ▸")
            self.advanced_body.pack_forget()

    def _add_section_header(self, parent: Any, text: str) -> None:
        ctk.CTkLabel(parent, text=text, font=self._font(10, "bold"), text_color=IOS_SUB).pack(
            anchor="w", padx=12, pady=(8, 4)
        )

    def _make_group_card(self, parent: Any) -> ctk.CTkFrame:
        card = ctk.CTkFrame(parent, fg_color=IOS_CARD, corner_radius=15, border_width=1, border_color=IOS_SEP)
        card.pack(fill="x", padx=6, pady=(0, 4))
        return card

    def _add_ios_switch_row(self, parent: Any, text: str, var: ctk.BooleanVar, add_sep: bool = True) -> None:
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=12, pady=8)
        ctk.CTkLabel(row, text=text, font=self._font(12), text_color=IOS_TEXT_SOFT).pack(side="left")
        ctk.CTkSwitch(
            row,
            text="",
            width=44,
            variable=var,
            progress_color=IOS_GREEN,
            fg_color=IOS_ELEVATED,
            button_color=IOS_TEXT,
            button_hover_color=IOS_TEXT_SOFT,
            command=self._save_config_from_widgets,
        ).pack(side="right")
        if add_sep:
            ctk.CTkFrame(parent, fg_color=IOS_SEP, height=1).pack(fill="x", padx=12)

    def _add_labeled_entry(self, parent: Any, label: str, row: int, col: int) -> ctk.CTkEntry:
        wrap = ctk.CTkFrame(parent, fg_color="transparent")
        wrap.grid(row=row, column=col, padx=4, pady=3, sticky="ew")
        ctk.CTkLabel(wrap, text=label, font=self._font(10), text_color=IOS_SUB).pack(anchor="w", pady=(0, 2))
        ent = ctk.CTkEntry(
            wrap,
            height=30,
            corner_radius=9,
            fg_color=IOS_INSET,
            border_color=IOS_SEP,
            text_color=IOS_TEXT,
            font=self._font(12, "bold"),
        )
        ent.pack(fill="x")
        ent.bind("<FocusOut>", lambda _e: self._save_config_from_widgets())
        return ent

    # ------------------------------------------------------------------ Presets & Config
    def _apply_preset(self, preset_name: str) -> None:
        if preset_name not in cw.OVERNIGHT_PRESETS:
            return
        updated = cw.apply_preset_to_config(self.config_data, preset_name)
        self.config_data.update(updated)
        self._load_config_into_widgets()
        self._save_config_from_widgets(silent_toast=True)
        if not self.smoke_test:
            self._show_toast(f"Đã bật chế độ {preset_name} ✓", IOS_BLUE)

    def _sync_preset_highlight(self) -> None:
        active = cw.detect_active_preset(self.config_data)
        self.preset_state_lbl.configure(text=active, text_color=IOS_CYAN if active != "Tùy chỉnh" else IOS_SUB)
        if active in PRESET_NAMES:
            self.home_preset_seg.set(active)
            self.settings_preset_seg.set(active)
        else:
            self.home_preset_seg.set("")
            self.settings_preset_seg.set("")

    @staticmethod
    def _set_entry_value(entry: ctk.CTkEntry, value: str) -> None:
        if value:
            entry.delete(0, "end")
            entry.insert(0, value)
        else:
            if entry.get():
                entry.delete(0, "end")
            try:
                entry._activate_placeholder()
            except Exception:
                pass

    def _load_config_into_widgets(self) -> None:
        c = self.config_data
        app_val = str(c.get("target_app", "Codex"))
        if app_val not in ("Codex", "Antigravity", "Tùy chỉnh"):
            app_val = "Codex"
        self.target_app_var.set(app_val)
        self.target_menu.set(app_val)
        self._set_entry_value(self.custom_title_entry, str(c.get("custom_window_title", "")))
        self._set_entry_value(self.target_chat_entry, str(c.get("target_chat_name", "")))

        self.prompt_entry.delete("1.0", "end")
        self.prompt_entry.insert("1.0", str(c.get("resume_prompt", cw.DEFAULT_CONFIG["resume_prompt"])))
        self._update_prompt_count()

        for ent, val in [
            (self.buffer_entry, int(c.get("buffer_seconds", 90))),
            (self.retry_unlock_entry, int(c.get("retry_unlock_interval_seconds", 30))),
            (self.poll_entry, int(c.get("poll_interval_seconds", 15))),
            (self.max_wait_entry, int(c.get("max_unlock_wait_minutes", 45))),
            (self.max_retries_entry, int(c.get("max_retries", 10))),
            (self.verify_wait_entry, int(c.get("verify_wait_seconds", 9))),
            (self.idle_off_entry, int(c.get("force_display_off_idle_seconds", 180))),
        ]:
            ent.delete(0, "end")
            ent.insert(0, str(val))

        self.tray_var.set(bool(c.get("minimize_to_tray", False)))
        self.local_telemetry_var.set(bool(c.get("enable_local_quota_telemetry", True)))
        sm = str(c.get("send_method", "auto")).strip().lower()
        sm_rev = {"auto": "Tự động", "cli_only": "Chỉ CLI", "gui_only": "Chỉ GUI"}
        self.send_method_seg.set(sm_rev.get(sm, "Tự động"))
        self.close_desktop_for_cli_var.set(bool(c.get("close_codex_desktop_for_cli", False)))
        self.cli_full_access_var.set(bool(c.get("cli_inherit_full_access", True)))
        self.auto_retry_app_lock_var.set(bool(c.get("auto_click_retry_on_app_lock", True)))
        self.auto_close_dup_var.set(bool(c.get("auto_close_duplicate_codex_on_lock", True)))
        thr_val = int(round(float(c.get("low_quota_threshold_percent", 5))))
        self.threshold_seg.set({0: "Tắt (0%)", 5: "5%", 10: "10%", 15: "15%"}.get(thr_val, "5%"))
        self.sleep_var.set(bool(c.get("prevent_sleep", True)))
        allow_off = c.get("allow_display_off_while_waiting")
        if allow_off is None:
            allow_off = not bool(c.get("keep_display_on", False))
        self.allow_display_off_var.set(bool(allow_off))
        self.force_display_off_var.set(bool(c.get("force_display_off_in_countdown", True)))
        self.eco_power_var.set(bool(c.get("eco_power_plan_in_countdown", True)))
        self.s3_sleep_var.set(bool(c.get("s3_sleep_wake_in_countdown", False)))
        t_act = str(c.get("timeout_power_action", "none")).strip().lower()
        self.timeout_action_seg.set({"none": "Không", "sleep": "Ngủ S3", "shutdown": "Tắt máy"}.get(t_act, "Không"))
        self.auto_open_var.set(bool(c.get("auto_open_codex_on_startup", True)))
        self._set_entry_value(self.codex_exe_entry, str(c.get("codex_exe_path", "")))
        self.notify_var.set(bool(c.get("enable_notifications", True)))
        self.auto_min_var.set(bool(c.get("auto_minimize_before_ocr", True)))
        self.auto_recover_var.set(bool(c.get("auto_recover_frozen_codex", True)))
        self.check_net_var.set(bool(c.get("check_internet_before_send", True)))
        self.save_diag_var.set(bool(c.get("save_failure_diagnostics", True)))
        self._update_target_labels()
        self._update_counter_label(self.engine.success_count)
        self._sync_preset_highlight()

    def _on_target_chat_typed(self) -> None:
        self.config_data["target_thread_id"] = ""
        self._save_config_from_widgets()

    def _pick_target_chat(self, name: str, thread_id: str = "") -> None:
        self._set_entry_value(self.target_chat_entry, name)
        self.config_data["target_thread_id"] = (thread_id or "").strip()
        self._save_config_from_widgets(silent_toast=True)
        self._refresh_recent_threads_ui()
        if not self.smoke_test:
            self._show_toast("Đã ghim đoạn chat ✓" if name else "Đã chuyển về chat đang mở", IOS_BLUE)

    def _refresh_recent_threads_ui(self) -> None:
        for child in self.recent_threads_frame.winfo_children():
            child.destroy()
        threads = cw.list_recent_codex_threads(self.config_data, limit=3)
        if not threads:
            ctk.CTkLabel(
                self.recent_threads_frame,
                text="Chưa đọc được danh sách đoạn chat từ ~/.codex",
                font=self._font(10),
                text_color=IOS_MUTED,
            ).pack(anchor="w", pady=2)
            return
        sel_tid = str(self.config_data.get("target_thread_id") or "").strip()
        for th in threads:
            lbl = th["label"]
            tid = str(th.get("id") or "")
            is_active = bool(sel_tid and tid == sel_tid) or (not sel_tid and bool(th.get("is_pinned")))
            tags = ""
            if th.get("is_pinned"):
                tags += "[Ghim] "
            if th.get("is_locked"):
                tags += "[Mở] "
            short = lbl if len(lbl) <= 27 else (lbl[:24] + "...")
            ctk.CTkButton(
                self.recent_threads_frame,
                text=f"{tags}{short}  ({th['updated_str']})",
                height=26,
                corner_radius=9,
                fg_color="#122133" if is_active else IOS_INSET,
                hover_color="#1A2F47" if is_active else IOS_ELEVATED,
                border_width=1 if is_active else 0,
                border_color=IOS_BLUE if is_active else IOS_INSET,
                text_color=IOS_TEXT if is_active else IOS_TEXT_SOFT,
                font=self._font(10, "bold" if is_active else "normal"),
                anchor="w",
                command=lambda n=lbl, t=tid: self._pick_target_chat(n, t),
            ).pack(fill="x", pady=2)

    def _open_preflight_dialog(self) -> None:
        if self._preflight_win is not None and self._preflight_win.winfo_exists():
            self._preflight_win.lift()
            return
        win = ctk.CTkToplevel(self)
        win.withdraw()
        self._preflight_win = win
        win.title("Kiểm tra trước khi treo máy")
        win.configure(fg_color=IOS_BG)
        dw, dh = 420, 540
        win.transient(self)

        hdr = ctk.CTkFrame(win, fg_color="transparent")
        hdr.pack(fill="x", padx=16, pady=(14, 6))
        ctk.CTkLabel(hdr, text="Kiểm tra trước khi treo máy", font=self._font(18, "bold"), text_color=IOS_TEXT).pack(anchor="w")
        score_lbl = ctk.CTkLabel(hdr, text="Đang kiểm tra 8 tiêu chí...", font=self._font(12, "bold"), text_color=IOS_BLUE)
        score_lbl.pack(anchor="w", pady=(2, 0))

        body = ctk.CTkScrollableFrame(
            win,
            fg_color=IOS_BG,
            corner_radius=0,
            scrollbar_button_color="#2C2C2E",
            scrollbar_button_hover_color="#48484A",
        )
        body.pack(fill="both", expand=True, padx=12, pady=(4, 8))

        def _populate(results: list[dict[str, str]]) -> None:
            if not win.winfo_exists():
                return
            for ch in body.winfo_children():
                ch.destroy()
            ok_cnt = sum(1 for r in results if r.get("level") == "ok")
            score_color = IOS_GREEN if ok_cnt == len(results) else (IOS_AMBER if ok_cnt >= 6 else IOS_RED)
            score_lbl.configure(text=f"Sẵn sàng: {ok_cnt}/{len(results)} đạt chuẩn", text_color=score_color)
            icon_map = {"ok": ("✓", IOS_GREEN, "#112217"), "warn": ("!", IOS_AMBER, "#2B2210"), "fail": ("✕", IOS_RED, "#3A1D1D")}
            for item in results:
                sym, col, bg = icon_map.get(item.get("level", "warn"), ("?", IOS_SUB, IOS_CARD))
                card = ctk.CTkFrame(body, fg_color=IOS_CARD, corner_radius=12, border_width=1, border_color=IOS_SEP)
                card.pack(fill="x", pady=4, padx=2)
                row = ctk.CTkFrame(card, fg_color="transparent")
                row.pack(fill="x", padx=10, pady=8)
                badge = ctk.CTkFrame(row, width=28, height=28, corner_radius=14, fg_color=bg)
                badge.pack(side="left", padx=(0, 10))
                badge.pack_propagate(False)
                ctk.CTkLabel(
                    badge, text=sym, fg_color="transparent", text_color=col, font=self._font(13, "bold")
                ).pack(expand=True)
                txt_col = ctk.CTkFrame(row, fg_color="transparent")
                txt_col.pack(side="left", fill="x", expand=True)
                ctk.CTkLabel(txt_col, text=item.get("name", ""), font=self._font(12, "bold"), text_color=IOS_TEXT, anchor="w").pack(fill="x")
                ctk.CTkLabel(
                    txt_col, text=item.get("detail", ""), font=self._font(11), text_color=IOS_SUB, anchor="w", wraplength=310, justify="left"
                ).pack(fill="x")
            has_stale = any(r.get("action") == "clear_stale_pin" for r in results)
            if has_stale:
                fix_bar.pack(fill="x", padx=16, pady=(0, 8), before=btn_bar)
            else:
                fix_bar.pack_forget()

        pf_queue: queue.Queue[list[dict[str, str]]] = queue.Queue()

        def _poll_result() -> None:
            if not win.winfo_exists():
                return
            try:
                res = pf_queue.get_nowait()
            except queue.Empty:
                win.after(80, _poll_result)
                return
            _populate(res)

        def _run_async() -> None:
            score_lbl.configure(text="Đang kiểm tra 8 tiêu chí...", text_color=IOS_BLUE)
            cfg_snapshot = dict(self.config_data)

            def _bg() -> None:
                try:
                    res = cw.run_preflight_check(cfg_snapshot)
                except Exception as e:
                    res = [{"name": "Lỗi kiểm tra", "level": "fail", "detail": str(e)}]
                pf_queue.put(res)

            threading.Thread(target=_bg, daemon=True).start()
            win.after(80, _poll_result)

        def _clear_stale_pin_and_recheck() -> None:
            self._pick_target_chat("", "")
            fix_bar.pack_forget()
            _run_async()

        fix_bar = ctk.CTkFrame(win, fg_color="transparent")
        ctk.CTkButton(
            fix_bar,
            text="Gỡ ghim cũ → Theo đoạn chat đang ghim trong Codex",
            height=34,
            corner_radius=17,
            fg_color=IOS_AMBER,
            hover_color=IOS_AMBER_HOVER,
            text_color="#000000",
            font=self._font(11, "bold"),
            command=_clear_stale_pin_and_recheck,
        ).pack(fill="x")

        btn_bar = ctk.CTkFrame(win, fg_color="transparent")
        btn_bar.pack(fill="x", padx=16, pady=(0, 12))
        btn_bar.grid_columnconfigure(0, weight=1)
        btn_bar.grid_columnconfigure(1, weight=1)
        ctk.CTkButton(
            btn_bar, text="Chạy lại", height=34, corner_radius=17, fg_color=IOS_BLUE, hover_color=IOS_BLUE_HOVER, font=self._font(12, "bold"), command=_run_async
        ).grid(row=0, column=0, padx=(0, 5), sticky="ew")
        ctk.CTkButton(
            btn_bar, text="Đóng", height=34, corner_radius=17, fg_color=IOS_ELEVATED, hover_color=IOS_HOVER, font=self._font(12, "bold"), command=win.destroy
        ).grid(row=0, column=1, padx=(5, 0), sticky="ew")

        # Center dialog over main window and apply dark titlebar BEFORE showing
        try:
            self.update_idletasks()
            px = self.winfo_rootx() + max(0, (self.winfo_width() - dw) // 2)
            py = self.winfo_rooty() + max(0, (self.winfo_height() - dh) // 2)
            win.geometry(f"{dw}x{dh}+{max(8, px)}+{max(8, py)}")
        except Exception:
            win.geometry(f"{dw}x{dh}")
        win.update_idletasks()
        _apply_window_dark_chrome(win)
        win.deiconify()
        win.after(220, lambda: _apply_window_dark_chrome(win) if win.winfo_exists() else None)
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

    def _save_config_from_widgets(self, silent_toast: bool = False) -> None:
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
        c["force_display_off_idle_seconds"] = self._parse_int(self.idle_off_entry, 180, 30)
        c["minimize_to_tray"] = bool(self.tray_var.get())
        c["enable_local_quota_telemetry"] = bool(self.local_telemetry_var.get())
        c["send_method"] = {"Tự động": "auto", "Chỉ CLI": "cli_only", "Chỉ GUI": "gui_only"}.get(
            self.send_method_seg.get(), "auto"
        )
        c["close_codex_desktop_for_cli"] = bool(self.close_desktop_for_cli_var.get())
        c["cli_inherit_full_access"] = bool(self.cli_full_access_var.get())
        c["auto_click_retry_on_app_lock"] = bool(self.auto_retry_app_lock_var.get())
        c["auto_close_duplicate_codex_on_lock"] = bool(self.auto_close_dup_var.get())
        c["low_quota_threshold_percent"] = {"Tắt (0%)": 0, "5%": 5, "10%": 10, "15%": 15}.get(
            self.threshold_seg.get(), 5
        )
        c["prevent_sleep"] = bool(self.sleep_var.get())
        allow_off = bool(self.allow_display_off_var.get())
        c["allow_display_off_while_waiting"] = allow_off
        c["keep_display_on"] = not allow_off
        c["force_display_off_in_countdown"] = bool(self.force_display_off_var.get())
        c["eco_power_plan_in_countdown"] = bool(self.eco_power_var.get())
        c["s3_sleep_wake_in_countdown"] = bool(self.s3_sleep_var.get())
        c["timeout_power_action"] = {"Không": "none", "Ngủ S3": "sleep", "Tắt máy": "shutdown"}.get(
            self.timeout_action_seg.get(), "none"
        )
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
        self._sync_preset_highlight()
        self.save_status_lbl.configure(text=f"Đã lưu ✓ {datetime.datetime.now().strftime('%H:%M:%S')}")
        if not self.smoke_test and not silent_toast:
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
            self.mode_pill.configure(
                text={"auto": "CLI → GUI", "cli_only": "Zero-UI CLI", "gui_only": "Telemetry + OCR"}.get(sm, "CLI → GUI")
            )
            mode_short = {"auto": "Tự động", "cli_only": "CLI", "gui_only": "OCR"}.get(sm, "Tự động")
        else:
            self.mode_pill.configure(text="OCR")
            mode_short = "OCR"

        if hasattr(self, "target_thread_lbl"):
            if app.lower() == "codex" and (tid or chat):
                try:
                    matched = cw.resolve_target_codex_thread(self.config_data)
                except Exception:
                    matched = None
                if matched is None:
                    self.target_thread_lbl.configure(
                        text="⚠ Ghim cũ không còn trong Codex — bấm × để tự theo Codex",
                        text_color=IOS_AMBER,
                    )
                elif tid:
                    self.target_thread_lbl.configure(text=f"Thread ID: {tid}", text_color=IOS_CYAN)
                else:
                    self.target_thread_lbl.configure(
                        text=f"Thread ID: {matched['id'][:8]} (khớp theo tên)",
                        text_color=IOS_CYAN,
                    )
            elif tid:
                self.target_thread_lbl.configure(text=f"Thread ID: {tid}", text_color=IOS_CYAN)
            elif chat:
                self.target_thread_lbl.configure(
                    text="Thread ID: Tự khớp theo tên đoạn chat đã ghim",
                    text_color=IOS_CYAN,
                )
            else:
                self.target_thread_lbl.configure(
                    text="Thread ID: Tự động theo đoạn chat đang ghim / mở",
                    text_color=IOS_CYAN,
                )

        if chat:
            short_chat = chat if len(chat) <= 18 else (chat[:15] + "...")
            self.target_badge.configure(text=f"{app} • Chat: {short_chat}")
        elif app.lower() == "codex":
            pinned_lbl = ""
            try:
                ov = str(self.config_data.get("codex_state_dir") or "").strip()
                cdir = Path(ov) if ov else (Path.home() / ".codex")
                pids = cw.get_codex_pinned_thread_ids(cdir)
                if pids:
                    for th in cw.list_recent_codex_threads(self.config_data, limit=15):
                        if th["id"] == pids[0]:
                            pinned_lbl = th["label"]
                            break
            except Exception:
                pinned_lbl = ""
            if pinned_lbl:
                sp = pinned_lbl if len(pinned_lbl) <= 15 else (pinned_lbl[:12] + "...")
                self.target_badge.configure(text=f"{app} • Ghim: {sp}")
            else:
                self.target_badge.configure(text=f"{app} • {mode_short}")
        else:
            self.target_badge.configure(text=f"{app} • {mode_short}")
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
            [r for r in self.engine.history.get_today_records() if r.get("status") in ("THÀNH CÔNG", "THÀNH CÔNG (CLI)", "DRY-RUN", "DRY-RUN (CLI)")]
        )
        self.session_pill.configure(text=f"Phiên: {session_ok}/{max_txt}")
        self.today_pill.configure(text=f"Hôm nay: {today_ok}")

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
        low = (level or "").upper()
        if low == "ERROR":
            tag = "err"
        elif low == "WARNING":
            tag = "warn"
        elif "THÀNH CÔNG" in msg or "✓" in msg:
            tag = "ok"
        else:
            tag = "info"
        self.log_box.configure(state="normal")
        try:
            self.log_box._textbox.insert("end", line, tag)
        except Exception:
            self.log_box.insert("end", line)
        lines = int(self.log_box.index("end-1c").split(".")[0])
        if lines > 400:
            self.log_box.delete("1.0", f"{lines - 350}.0")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _copy_log(self) -> None:
        txt = self.log_box.get("1.0", "end").strip()
        if not txt:
            return
        try:
            self.clipboard_clear()
            self.clipboard_append(txt)
            self._show_toast("Đã sao chép nhật ký ✓", IOS_BLUE)
        except Exception:
            pass

    def _clear_log(self) -> None:
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")

    def _render_history_card(self, parent: Any, rec: dict[str, Any], show_date: bool = False) -> None:
        status = str(rec.get("status") or "—")
        if "THÀNH CÔNG" in status:
            dot_col, bg_col = IOS_GREEN, "#112217"
        elif "TIMEOUT" in status or "LỖI" in status:
            dot_col, bg_col = IOS_RED, "#2E1515"
        else:
            dot_col, bg_col = IOS_AMBER, "#2B2210"

        card = ctk.CTkFrame(parent, fg_color=IOS_INSET, corner_radius=12, border_width=1, border_color="#262629")
        card.pack(fill="x", padx=4, pady=3)

        top = ctk.CTkFrame(card, fg_color="transparent")
        top.pack(fill="x", padx=10, pady=(7, 2))
        badge = ctk.CTkFrame(top, fg_color=bg_col, corner_radius=8)
        badge.pack(side="left")
        ctk.CTkLabel(badge, text=f"● {status}", font=self._font(10, "bold"), text_color=dot_col).pack(padx=7, pady=1)

        ts_lbl = str(rec.get("date") or "")[5:].replace("-", "/") + " " if show_date else ""
        ctk.CTkLabel(
            top,
            text=f"{ts_lbl}{rec.get('time', '—')}",
            font=self._font(10, "bold", family="Consolas"),
            text_color=IOS_SUB,
        ).pack(side="right")

        ctk.CTkLabel(
            card,
            text=f"{rec.get('target_app', 'Codex')}  •  Hồi {rec.get('reset_time', '—')} → Gửi {rec.get('wake_time', '—')}  •  {rec.get('attempts', 0)} lần",
            font=self._font(10),
            text_color=IOS_TEXT_SOFT,
            anchor="w",
        ).pack(fill="x", padx=10, pady=(0, 1))

        note = str(rec.get("note") or "").replace("\n", " ").strip()
        if note:
            short = note if len(note) <= 58 else (note[:55] + "...")
            ctk.CTkLabel(card, text=short, font=self._font(10), text_color=IOS_MUTED, anchor="w").pack(
                fill="x", padx=10, pady=(0, 6)
            )
        else:
            ctk.CTkFrame(card, fg_color="transparent", height=5).pack()

    def _refresh_history_view(self) -> None:
        today_records = self.engine.history.get_today_records()
        all_records = self.engine.history.get_all_records()
        for child in self.history_scroll.winfo_children():
            child.destroy()

        if not today_records:
            empty = ctk.CTkFrame(self.history_scroll, fg_color=IOS_INSET, corner_radius=12, border_width=1, border_color="#262629")
            empty.pack(fill="x", padx=4, pady=(4, 6))
            ctk.CTkLabel(
                empty,
                text="Hôm nay chưa có phiên tự gửi nào",
                font=self._font(12, "bold"),
                text_color=IOS_TEXT_SOFT,
            ).pack(anchor="w", padx=12, pady=(10, 2))
            ctk.CTkLabel(
                empty,
                text="Khi đến giờ hồi quota, từng phiên sẽ hiển thị dạng thẻ tại đây.",
                font=self._font(10),
                text_color=IOS_SUB,
            ).pack(anchor="w", padx=12, pady=(0, 10))
            self.recent_title_lbl.configure(text="Chưa có phiên hồi quota nào hôm nay")
            self.recent_sub_lbl.configure(text="Mọi lần tự động gửi lệnh thành công sẽ hiển thị tại đây.")
        else:
            latest = today_records[-1]
            self.recent_title_lbl.configure(
                text=f"{latest.get('status')} • {latest.get('target_app')} lúc {latest.get('time')}"
            )
            self.recent_sub_lbl.configure(
                text=f"Hồi {latest.get('reset_time')} → Gửi {latest.get('wake_time')} • {latest.get('attempts')} lần thử"
            )
            ctk.CTkLabel(
                self.history_scroll,
                text=f"HÔM NAY ({len(today_records)} PHIÊN)",
                font=self._font(10, "bold"),
                text_color=IOS_SUB,
                anchor="w",
            ).pack(fill="x", padx=8, pady=(2, 2))
            for r in reversed(today_records):
                self._render_history_card(self.history_scroll, r, show_date=False)

        today_str = datetime.date.today().isoformat()
        past_records = [r for r in all_records if r.get("date") != today_str]
        if past_records:
            ctk.CTkLabel(
                self.history_scroll,
                text=f"CÁC NGÀY TRƯỚC ({len(past_records)})",
                font=self._font(10, "bold"),
                text_color=IOS_SUB,
                anchor="w",
            ).pack(fill="x", padx=8, pady=(8, 2))
            for r in reversed(past_records[-10:]):
                self._render_history_card(self.history_scroll, r, show_date=True)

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
            self.weekly_reset_lbl.configure(text="Hồi: —")
            return

        rem5 = float(info.get("five_hour_remaining", 0.0))
        if bool(info.get("five_hour_expired", False)):
            self.five_hour_val_lbl.configure(text="100%", text_color=IOS_GREEN)
            self.five_hour_bar.set(1.0)
            self.five_hour_bar.configure(progress_color=IOS_GREEN)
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
                    self._countdown_total_seconds = (
                        max(1.0, (wake_dt - datetime.datetime.now()).total_seconds()) if wake_dt is not None else 0.0
                    )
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
            accent = IOS_AMBER if self._status_code == "BUFFER" else IOS_BLUE
            self.countdown_label.configure(
                text=f"{rem_i // 3600:02d}:{(rem_i % 3600) // 60:02d}:{rem_i % 60:02d}", text_color=accent
            )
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
        if self._closing or not self._was_visible_before_ocr:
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
        if self.config_data.get("minimize_to_tray", False) and self._tray_icon is not None:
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

    mutex_handle: int | None = None
    if not args.smoke_test:
        mutex_handle = acquire_single_instance_mutex()
        if mutex_handle is None:
            return 0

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
    finally:
        if mutex_handle is not None:
            try:
                ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(mutex_handle))
            except Exception:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
