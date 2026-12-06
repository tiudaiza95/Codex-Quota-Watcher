"""Modern Dark Mode Desktop GUI + System Tray app for Codex Quota Watcher."""

from __future__ import annotations

import argparse
import datetime
import json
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
from PIL import Image
import pystray

import codex_quota_watcher as cw

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
ICON_ICO_PATH = BASE_DIR / "app_icon.ico"
ICON_PNG_PATH = BASE_DIR / "app_icon.png"
GUI_ERROR_LOG = BASE_DIR / "gui_error.log"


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


class CodexWatcherApp(ctk.CTk):
    """Compact Dark Mode control panel & tray watcher for Codex / Antigravity / Custom windows."""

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
        self._status_code: str = "WATCHING"
        self._was_visible_before_ocr = False

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title("Codex Quota Watcher")
        self.configure(fg_color="#0B1120")
        self.minsize(400, 650)

        # Position cleanly at top-right corner so Codex bottom banner/input are never covered
        win_w, win_h = 435, 725
        screen_w = self.winfo_screenwidth()
        pos_x = max(16, screen_w - win_w - 22)
        self.geometry(f"{win_w}x{win_h}+{pos_x}+22")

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
            before_ocr_capture=self._before_ocr_capture_from_worker,
            after_ocr_capture=self._after_ocr_capture_from_worker,
        )

        self._build_ui()
        self._load_config_into_widgets()
        self._refresh_history_view()
        self.protocol("WM_DELETE_WINDOW", self._on_window_close)

        if smoke_test:
            self.withdraw()

        if start_tray and ICON_PNG_PATH.exists():
            self._start_tray_icon()

        if start_engine:
            self.engine.start()

        self.after(150, self._poll_ui_queue)
        self.after(400, self._tick_countdown_label)

    def _enqueue(self, kind: str, *args: Any) -> None:
        self._ui_queue.put((kind, args))

    def _build_ui(self) -> None:
        # Header bar
        header = ctk.CTkFrame(self, fg_color="#111827", corner_radius=12, border_width=1, border_color="#1E293B")
        header.pack(fill="x", padx=12, pady=(12, 8))

        title_col = ctk.CTkFrame(header, fg_color="transparent")
        title_col.pack(side="left", padx=12, pady=10)
        ctk.CTkLabel(
            title_col,
            text="Codex Quota Watcher",
            font=ctk.CTkFont(family="Segoe UI", size=17, weight="bold"),
            text_color="#F8FAFC",
        ).pack(anchor="w")
        self.target_badge = ctk.CTkLabel(
            title_col,
            text="Mục tiêu: Codex • Chế độ OCR",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color="#38BDF8",
        )
        self.target_badge.pack(anchor="w")

        self.tray_btn = ctk.CTkButton(
            header,
            text="Xuống khay",
            width=88,
            height=30,
            corner_radius=8,
            fg_color="#1E293B",
            hover_color="#334155",
            text_color="#E2E8F0",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            command=self._hide_to_tray,
        )
        self.tray_btn.pack(side="right", padx=12)

        # Status & Countdown Card
        card = ctk.CTkFrame(self, fg_color="#111827", corner_radius=14, border_width=1, border_color="#1E293B")
        card.pack(fill="x", padx=12, pady=(0, 8))

        status_row = ctk.CTkFrame(card, fg_color="transparent")
        status_row.pack(fill="x", padx=14, pady=(12, 2))
        self.dot_label = ctk.CTkLabel(status_row, text="●", font=ctk.CTkFont(size=16), text_color="#10B981")
        self.dot_label.pack(side="left", padx=(0, 6))
        self.status_label = ctk.CTkLabel(
            status_row,
            text="Đang canh quota",
            font=ctk.CTkFont(family="Segoe UI", size=16, weight="bold"),
            text_color="#F8FAFC",
        )
        self.status_label.pack(side="left")

        self.countdown_label = ctk.CTkLabel(
            card,
            text="00:00:00",
            font=ctk.CTkFont(family="Consolas", size=34, weight="bold"),
            text_color="#38BDF8",
        )
        self.countdown_label.pack(pady=(2, 0))

        self.subtitle_label = ctk.CTkLabel(
            card,
            text="Đang quét vùng thẻ nổi mỗi 15 giây...",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color="#94A3B8",
            wraplength=390,
        )
        self.subtitle_label.pack(padx=12, pady=(2, 8))

        self.counter_label = ctk.CTkLabel(
            card,
            text="Đã tiếp tục thành công: 0 / 10  •  Hôm nay: 0 lần",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            fg_color="#0F172A",
            corner_radius=8,
            text_color="#10B981",
            height=28,
        )
        self.counter_label.pack(fill="x", padx=14, pady=(0, 12))

        # 2x2 Quick Control Buttons
        btn_grid = ctk.CTkFrame(self, fg_color="transparent")
        btn_grid.pack(fill="x", padx=12, pady=(0, 8))
        btn_grid.grid_columnconfigure(0, weight=1)
        btn_grid.grid_columnconfigure(1, weight=1)

        self.toggle_btn = ctk.CTkButton(
            btn_grid,
            text="Tạm dừng canh",
            height=36,
            corner_radius=10,
            fg_color="#D97706",
            hover_color="#B45309",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            command=self._on_toggle_pause,
        )
        self.toggle_btn.grid(row=0, column=0, padx=(0, 4), pady=(0, 6), sticky="ew")

        self.scan_btn = ctk.CTkButton(
            btn_grid,
            text="Quét OCR ngay",
            height=36,
            corner_radius=10,
            fg_color="#2563EB",
            hover_color="#1D4ED8",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            command=self._on_scan_now,
        )
        self.scan_btn.grid(row=0, column=1, padx=(4, 0), pady=(0, 6), sticky="ew")

        self.send_btn = ctk.CTkButton(
            btn_grid,
            text="Thử gửi lệnh ngay",
            height=36,
            corner_radius=10,
            fg_color="#059669",
            hover_color="#047857",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            command=self._on_send_now,
        )
        self.send_btn.grid(row=1, column=0, padx=(0, 4), sticky="ew")

        self.focus_btn = ctk.CTkButton(
            btn_grid,
            text="Mở cửa sổ Codex",
            height=36,
            corner_radius=10,
            fg_color="#1E293B",
            hover_color="#334155",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            command=self._on_focus_target,
        )
        self.focus_btn.grid(row=1, column=1, padx=(4, 0), sticky="ew")

        # Main Tabview: Log | Cấu hình | Lịch sử
        self.tabs = ctk.CTkTabview(
            self,
            fg_color="#111827",
            segmented_button_fg_color="#0F172A",
            segmented_button_selected_color="#2563EB",
            segmented_button_selected_hover_color="#1D4ED8",
            segmented_button_unselected_color="#0F172A",
            segmented_button_unselected_hover_color="#1E293B",
            corner_radius=12,
            border_width=1,
            border_color="#1E293B",
        )
        self.tabs.pack(fill="both", expand=True, padx=12, pady=(0, 12))

        tab_log = self.tabs.add("Log")
        tab_cfg = self.tabs.add("Cấu hình")
        tab_hist = self.tabs.add("Lịch sử")

        # --- TAB 1: LOG ---
        self.log_box = ctk.CTkTextbox(
            tab_log,
            fg_color="#0B1120",
            text_color="#CBD5E1",
            font=ctk.CTkFont(family="Consolas", size=11),
            corner_radius=8,
            wrap="word",
        )
        self.log_box.pack(fill="both", expand=True, padx=4, pady=(4, 6))
        self.log_box.configure(state="disabled")

        log_bar = ctk.CTkFrame(tab_log, fg_color="transparent")
        log_bar.pack(fill="x", padx=4, pady=(0, 4))
        self.awake_indicator = ctk.CTkLabel(
            log_bar,
            text="Chống Sleep: BẬT",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color="#10B981",
        )
        self.awake_indicator.pack(side="left")
        ctk.CTkButton(
            log_bar,
            text="Xóa log",
            width=76,
            height=26,
            corner_radius=6,
            fg_color="#1E293B",
            hover_color="#334155",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            command=self._clear_log,
        ).pack(side="right")

        # --- TAB 2: CẤU HÌNH ---
        cfg_scroll = ctk.CTkScrollableFrame(tab_cfg, fg_color="transparent")
        cfg_scroll.pack(fill="both", expand=True, padx=2, pady=2)

        ctk.CTkLabel(cfg_scroll, text="Ứng dụng mục tiêu:", font=ctk.CTkFont(size=12, weight="bold")).pack(
            anchor="w", pady=(4, 2)
        )
        self.target_app_var = ctk.StringVar(value="Codex")
        self.target_menu = ctk.CTkOptionMenu(
            cfg_scroll,
            values=["Codex", "Antigravity", "Tùy chỉnh"],
            variable=self.target_app_var,
            fg_color="#1E293B",
            button_color="#2563EB",
            command=self._on_target_app_changed,
        )
        self.target_menu.pack(fill="x", pady=(0, 6))

        ctk.CTkLabel(cfg_scroll, text="Tên cửa sổ tùy chỉnh (nếu chọn Tùy chỉnh):", font=ctk.CTkFont(size=11)).pack(
            anchor="w", pady=(0, 2)
        )
        self.custom_title_entry = ctk.CTkEntry(cfg_scroll, placeholder_text="Ví dụ: Cursor hoặc Windsurf")
        self.custom_title_entry.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(
            cfg_scroll,
            text="Tên đoạn chat mục tiêu (để trống = đoạn chat đang mở):",
            font=ctk.CTkFont(size=12, weight="bold"),
        ).pack(anchor="w", pady=(0, 2))
        self.target_chat_entry = ctk.CTkEntry(
            cfg_scroll,
            fg_color="#0B1120",
            border_color="#334155",
            placeholder_text="Ví dụ: Làm Game Tiến Lên (trống = chat hiện tại)",
        )
        self.target_chat_entry.pack(fill="x", pady=(0, 8))
        self.target_chat_entry.bind("<FocusOut>", lambda _e: self._save_config_from_widgets())

        ctk.CTkLabel(cfg_scroll, text="Prompt tự gửi tiếp tục:", font=ctk.CTkFont(size=12, weight="bold")).pack(
            anchor="w", pady=(0, 2)
        )
        self.prompt_entry = ctk.CTkTextbox(cfg_scroll, height=58, fg_color="#0B1120", border_width=1, border_color="#334155")
        self.prompt_entry.pack(fill="x", pady=(0, 8))

        num_grid = ctk.CTkFrame(cfg_scroll, fg_color="transparent")
        num_grid.pack(fill="x", pady=(0, 8))
        num_grid.grid_columnconfigure(0, weight=1)
        num_grid.grid_columnconfigure(1, weight=1)

        self.buffer_entry = self._add_labeled_entry(num_grid, "Buffer (giây):", 0, 0)
        self.retry_unlock_entry = self._add_labeled_entry(num_grid, "Thử lại mở trễ (giây):", 0, 1)
        self.poll_entry = self._add_labeled_entry(num_grid, "Chu kỳ quét (giây):", 1, 0)
        self.max_wait_entry = self._add_labeled_entry(num_grid, "Chờ mở tối đa (phút):", 1, 1)
        self.max_retries_entry = self._add_labeled_entry(num_grid, "Số phiên tối đa (0=∞):", 2, 0)
        self.verify_wait_entry = self._add_labeled_entry(num_grid, "Chờ xác nhận (giây):", 2, 1)

        # Feature Toggles
        self.tray_var = ctk.BooleanVar(value=True)
        self.sleep_var = ctk.BooleanVar(value=True)
        self.allow_display_off_var = ctk.BooleanVar(value=True)
        self.auto_open_var = ctk.BooleanVar(value=True)
        self.notify_var = ctk.BooleanVar(value=True)
        self.auto_min_var = ctk.BooleanVar(value=True)

        ctk.CTkSwitch(
            cfg_scroll,
            text="Giữ máy thức (chống Sleep)",
            variable=self.sleep_var,
            progress_color="#10B981",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            command=self._save_config_from_widgets,
        ).pack(anchor="w", pady=4)

        ctk.CTkSwitch(
            cfg_scroll,
            text="Cho phép tắt màn hình khi chờ",
            variable=self.allow_display_off_var,
            progress_color="#10B981",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            command=self._save_config_from_widgets,
        ).pack(anchor="w", pady=(4, 1))

        ctk.CTkLabel(
            cfg_scroll,
            text="Lưu ý: Tắt tự động khóa màn hình (Lock Screen) trong Windows nếu dùng chế độ tắt màn hình khi chờ.",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color="#F59E0B",
            wraplength=355,
            justify="left",
        ).pack(anchor="w", padx=(6, 4), pady=(0, 6))

        ctk.CTkSwitch(
            cfg_scroll,
            text="Tự mở Codex khi khởi chạy app",
            variable=self.auto_open_var,
            progress_color="#10B981",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            command=self._save_config_from_widgets,
        ).pack(anchor="w", pady=4)

        ctk.CTkLabel(
            cfg_scroll,
            text="Đường dẫn Codex (để trống = tự dò):",
            font=ctk.CTkFont(size=11),
        ).pack(anchor="w", pady=(2, 2))
        exe_row = ctk.CTkFrame(cfg_scroll, fg_color="transparent")
        exe_row.pack(fill="x", pady=(0, 6))
        self.codex_exe_entry = ctk.CTkEntry(
            exe_row,
            height=28,
            fg_color="#0B1120",
            border_color="#334155",
            placeholder_text="Tự động tìm ChatGPT.exe / chatgpt-desktop.exe",
        )
        self.codex_exe_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        ctk.CTkButton(
            exe_row,
            text="Chọn...",
            width=66,
            height=28,
            fg_color="#1E293B",
            hover_color="#334155",
            font=ctk.CTkFont(size=11),
            command=self._browse_codex_exe,
        ).pack(side="right")

        for label_txt, var in [
            ("Thu nhỏ xuống khay hệ thống (System Tray)", self.tray_var),
            ("Thông báo Windows + Âm báo nhẹ", self.notify_var),
            ("Tự thu nhỏ app trước khi chụp OCR", self.auto_min_var),
        ]:
            sw = ctk.CTkSwitch(
                cfg_scroll,
                text=label_txt,
                variable=var,
                progress_color="#10B981",
                font=ctk.CTkFont(family="Segoe UI", size=12),
                command=self._save_config_from_widgets,
            )
            sw.pack(anchor="w", pady=4)

        save_row = ctk.CTkFrame(cfg_scroll, fg_color="transparent")
        save_row.pack(fill="x", pady=(10, 4))
        ctk.CTkButton(
            save_row,
            text="Lưu cấu hình",
            height=34,
            fg_color="#2563EB",
            hover_color="#1D4ED8",
            font=ctk.CTkFont(size=12, weight="bold"),
            command=self._save_config_from_widgets,
        ).pack(side="left", fill="x", expand=True)

        self.save_status_lbl = ctk.CTkLabel(cfg_scroll, text="", font=ctk.CTkFont(size=11), text_color="#10B981")
        self.save_status_lbl.pack(anchor="w", pady=(2, 4))

        # --- TAB 3: LỊCH SỬ ---
        self.history_box = ctk.CTkTextbox(
            tab_hist,
            fg_color="#0B1120",
            text_color="#E2E8F0",
            font=ctk.CTkFont(family="Consolas", size=11),
            corner_radius=8,
            wrap="word",
        )
        self.history_box.pack(fill="both", expand=True, padx=4, pady=(4, 6))
        self.history_box.configure(state="disabled")

        hist_bar = ctk.CTkFrame(tab_hist, fg_color="transparent")
        hist_bar.pack(fill="x", padx=4, pady=(0, 4))
        ctk.CTkButton(
            hist_bar,
            text="Làm mới",
            width=84,
            height=26,
            fg_color="#1E293B",
            hover_color="#334155",
            font=ctk.CTkFont(size=11),
            command=self._refresh_history_view,
        ).pack(side="left")
        ctk.CTkButton(
            hist_bar,
            text="Xóa lịch sử",
            width=88,
            height=26,
            fg_color="#7F1D1D",
            hover_color="#991B1B",
            font=ctk.CTkFont(size=11),
            command=self._clear_history,
        ).pack(side="right")

    @staticmethod
    def _add_labeled_entry(parent: Any, label: str, row: int, col: int) -> ctk.CTkEntry:
        wrap = ctk.CTkFrame(parent, fg_color="transparent")
        wrap.grid(row=row, column=col, padx=4, pady=3, sticky="ew")
        ctk.CTkLabel(wrap, text=label, font=ctk.CTkFont(size=11)).pack(anchor="w")
        ent = ctk.CTkEntry(wrap, height=28, fg_color="#0B1120", border_color="#334155")
        ent.pack(fill="x")
        return ent

    def _load_config_into_widgets(self) -> None:
        c = self.config_data
        self.target_app_var.set(str(c.get("target_app", "Codex")))
        self.custom_title_entry.delete(0, "end")
        self.custom_title_entry.insert(0, str(c.get("custom_window_title", "")))
        self.target_chat_entry.delete(0, "end")
        self.target_chat_entry.insert(0, str(c.get("target_chat_name", "")))

        self.prompt_entry.delete("1.0", "end")
        self.prompt_entry.insert("1.0", str(c.get("resume_prompt", cw.DEFAULT_CONFIG["resume_prompt"])))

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
        self.sleep_var.set(bool(c.get("prevent_sleep", True)))
        allow_off = c.get("allow_display_off_while_waiting")
        if allow_off is None:
            allow_off = not bool(c.get("keep_display_on", False))
        self.allow_display_off_var.set(bool(allow_off))
        self.auto_open_var.set(bool(c.get("auto_open_codex_on_startup", True)))
        self.codex_exe_entry.delete(0, "end")
        self.codex_exe_entry.insert(0, str(c.get("codex_exe_path", "")))
        self.notify_var.set(bool(c.get("enable_notifications", True)))
        self.auto_min_var.set(bool(c.get("auto_minimize_before_ocr", True)))
        self._update_target_labels()
        self._update_counter_label(self.engine.success_count)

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
        c["prevent_sleep"] = bool(self.sleep_var.get())
        allow_off = bool(self.allow_display_off_var.get())
        c["allow_display_off_while_waiting"] = allow_off
        c["keep_display_on"] = not allow_off
        c["auto_open_codex_on_startup"] = bool(self.auto_open_var.get())
        c["codex_exe_path"] = self.codex_exe_entry.get().strip()
        c["enable_notifications"] = bool(self.notify_var.get())
        c["enable_sound"] = bool(self.notify_var.get())
        c["auto_minimize_before_ocr"] = bool(self.auto_min_var.get())

        with self.config_path.open("w", encoding="utf-8") as f:
            json.dump(c, f, ensure_ascii=False, indent=2)

        self.engine.update_config(c)
        self._update_target_labels()
        self._update_counter_label(self.engine.success_count)
        self.save_status_lbl.configure(text=f"Đã lưu cấu hình lúc {datetime.datetime.now().strftime('%H:%M:%S')}")

    def _on_target_app_changed(self, _value: str) -> None:
        self._save_config_from_widgets()

    def _update_target_labels(self) -> None:
        app = str(self.config_data.get("target_app") or "Codex")
        chat = str(self.config_data.get("target_chat_name") or "").strip()
        if chat:
            short_chat = chat if len(chat) <= 22 else (chat[:19] + "...")
            self.target_badge.configure(text=f"Mục tiêu: {app} • Chat: {short_chat}")
        else:
            self.target_badge.configure(text=f"Mục tiêu: {app} • Chế độ OCR")
        self.focus_btn.configure(text=f"Mở cửa sổ {app}")
        if self.config_data.get("prevent_sleep", True):
            disp = (
                " • Tắt màn khi chờ"
                if self.config_data.get("allow_display_off_while_waiting", True)
                else " • Luôn sáng màn"
            )
            self.awake_indicator.configure(text=f"Chống Sleep: BẬT{disp}", text_color="#10B981")
        else:
            self.awake_indicator.configure(text="Chống Sleep: TẮT", text_color="#94A3B8")

    def _update_counter_label(self, session_ok: int) -> None:
        max_r = int(self.config_data.get("max_retries", 10))
        max_txt = str(max_r) if max_r > 0 else "∞"
        today_ok = len(
            [r for r in self.engine.history.get_today_records() if r.get("status") in ("THÀNH CÔNG", "DRY-RUN")]
        )
        self.counter_label.configure(
            text=f"Đã tiếp tục thành công: {session_ok} / {max_txt}  •  Hôm nay: {today_ok} lần"
        )

    def _on_toggle_pause(self) -> None:
        paused = self.engine.toggle_pause()
        if paused:
            self.toggle_btn.configure(text="Bật canh", fg_color="#10B981", hover_color="#059669")
        else:
            self.toggle_btn.configure(text="Tạm dừng canh", fg_color="#D97706", hover_color="#B45309")

    def _on_scan_now(self) -> None:
        self.engine.trigger_scan_now()

    def _on_send_now(self) -> None:
        self.engine.trigger_send_now()

    def _on_focus_target(self) -> None:
        def _worker() -> None:
            ok, msg = self.engine.ensure_target_ready(launch_if_missing=True)
            self._enqueue("log", "INFO" if ok else "WARNING", msg)

        threading.Thread(target=_worker, daemon=True).start()

    def _append_log_line(self, level: str, msg: str) -> None:
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {msg}\n"
        self.log_box.configure(state="normal")
        self.log_box.insert("end", line)
        # Keep log buffer bounded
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
        else:
            self.history_box.insert("end", f"=== LỊCH SỬ HÔM NAY ({len(today_records)} lần) ===\n\n")
            for idx, r in enumerate(reversed(today_records), start=1):
                self.history_box.insert(
                    "end",
                    f"{idx:02d}. [{r.get('time')}] {r.get('target_app')} | {r.get('status')}\n"
                    f"    Hồi: {r.get('reset_time')} -> Gửi: {r.get('wake_time')} (Thử {r.get('attempts')} lần)\n"
                    f"    Prompt: {r.get('note', '')}\n\n",
                )
        if len(all_records) > len(today_records):
            self.history_box.insert("end", f"(Tổng lịch sử lưu trữ nhiều ngày: {len(all_records)} bản ghi)\n")
        self.history_box.configure(state="disabled")
        self._update_counter_label(self.engine.success_count)

    def _clear_history(self) -> None:
        self.engine.history.clear_all()
        self._refresh_history_view()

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
            elif kind == "status":
                code, title, sub, wake_dt, cnt = args
                self._status_code = code
                self._current_wake_dt = wake_dt
                colors = {
                    "STARTING": "#38BDF8",
                    "WATCHING": "#10B981",
                    "COUNTDOWN": "#38BDF8",
                    "UNLOCKING": "#F59E0B",
                    "PAUSED": "#94A3B8",
                    "WAITING_WINDOW": "#EF4444",
                }
                self.dot_label.configure(text_color=colors.get(code, "#38BDF8"))
                self.status_label.configure(text=title)
                self.subtitle_label.configure(text=sub)
                self._update_counter_label(cnt)
                if code == "PAUSED":
                    self.toggle_btn.configure(text="Bật canh", fg_color="#10B981", hover_color="#059669")
                else:
                    self.toggle_btn.configure(text="Tạm dừng canh", fg_color="#D97706", hover_color="#B45309")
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

        self.after(150, self._poll_ui_queue)

    def _tick_countdown_label(self) -> None:
        if self._closing:
            return
        if self._status_code == "COUNTDOWN" and self._current_wake_dt is not None:
            rem = max(0, int((self._current_wake_dt - datetime.datetime.now()).total_seconds()))
            hrs = rem // 3600
            mins = (rem % 3600) // 60
            secs = rem % 60
            self.countdown_label.configure(text=f"{hrs:02d}:{mins:02d}:{secs:02d}", text_color="#38BDF8")
        elif self._status_code == "UNLOCKING":
            self.countdown_label.configure(text="CHỜ MỞ", text_color="#F59E0B")
        elif self._status_code == "PAUSED":
            self.countdown_label.configure(text="TẠM DỪNG", text_color="#94A3B8")
        else:
            self.countdown_label.configure(text="00:00:00", text_color="#10B981")
        self.after(300, self._tick_countdown_label)

    # --- Auto-minimize before OCR without stealing Codex focus ---
    def _before_ocr_capture_from_worker(self) -> None:
        if self._closing:
            return
        ev = threading.Event()

        def _hide() -> None:
            try:
                self._was_visible_before_ocr = self.state() != "withdrawn"
                if self._was_visible_before_ocr:
                    self.withdraw()
            finally:
                ev.set()

        self.after(0, _hide)
        ev.wait(timeout=1.0)

    def _after_ocr_capture_from_worker(self) -> None:
        if self._closing:
            return
        ev = threading.Event()

        def _restore() -> None:
            try:
                if self._was_visible_before_ocr and not self._closing:
                    self.deiconify()
            finally:
                ev.set()

        self.after(0, _restore)
        ev.wait(timeout=1.0)

    # --- System Tray ---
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
