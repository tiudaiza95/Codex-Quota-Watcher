"""Codex Desktop auto quota-watcher and resume runner for Windows."""

from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import datetime
import difflib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from typing import Any, Callable
import unicodedata
import urllib.error
import urllib.request
import winreg

import mss
import numpy as np
import psutil
import pyautogui
import pyperclip

if sys.stdout is not None and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if sys.stderr is not None and hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

pyautogui.FAILSAFE = False
pyautogui.PAUSE = 0.15

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = BASE_DIR / "config.json"

DEFAULT_CONFIG: dict[str, Any] = {
    "mode": "ocr",
    "backend": "ocr",
    "target_app": "Codex",
    "custom_window_title": "",
    "target_chat_name": "",
    "target_thread_id": "",
    "send_method": "auto",
    "codex_cli_path": "",
    "close_codex_desktop_for_cli": False,
    "cli_inherit_full_access": True,
    "ocr_sidebar_width_ratio": 0.28,
    "poll_interval_seconds": 15,
    "buffer_seconds": 90,
    "retry_unlock_interval_seconds": 30,
    "max_unlock_wait_minutes": 45,
    "verify_wait_seconds": 9,
    "max_retries": 10,
    "post_action_cooldown_seconds": 15,
    "stale_banner_ignore_minutes": 15,
    "fallback_wait_minutes": 5,
    "ocr_banner_zone_ratio": 0.52,
    "ocr_check_center_modal": True,
    "ocr_input_zone_ratio": 0.22,
    "ocr_chat_zone_top_ratio": 0.25,
    "ocr_banner_only_for_quota": True,
    "ocr_scan_bottom_ratio": 0.55,
    "uia_min_text_chars": 50,
    "ocr_use_printwindow": True,
    "enable_local_quota_telemetry": True,
    "low_quota_threshold_percent": 5,
    "auto_click_retry_on_app_lock": True,
    "auto_close_duplicate_codex_on_lock": True,
    "codex_state_dir": "",
    "minimize_to_tray": False,
    "prevent_sleep": True,
    "allow_display_off_while_waiting": True,
    "keep_display_on": False,
    "force_display_off_in_countdown": True,
    "force_display_off_idle_seconds": 180,
    "eco_power_plan_in_countdown": True,
    "s3_sleep_wake_in_countdown": False,
    "s3_sleep_min_wait_minutes": 15,
    "s3_wake_lead_seconds": 120,
    "timeout_power_action": "none",
    "auto_recover_frozen_codex": True,
    "check_internet_before_send": True,
    "save_failure_diagnostics": True,
    "failure_diagnostics_max_keep": 10,
    "wake_display_before_reset_seconds": 30,
    "wake_display_settle_seconds": 2.0,
    "auto_open_codex_on_startup": True,
    "codex_exe_path": "",
    "codex_launch_wait_timeout_seconds": 25,
    "enable_notifications": True,
    "enable_sound": True,
    "auto_minimize_before_ocr": True,
    "cdp_url": "http://127.0.0.1:9222",
    "process_names": ["ChatGPT.exe", "Codex.exe"],
    "window_title_keywords": ["Codex", "ChatGPT"],
    "retry_button_labels": [
        "Thử lại",
        "Tiếp tục",
        "Tiếp tục tác vụ",
        "Retry",
        "Continue",
        "Try again",
        "Thử lại ngay",
    ],
    "input_placeholders": [
        "Làm việc với Codex",
        "Làm việc với ChatGPT",
        "Yêu cầu thay đổi tiếp theo",
        "Yêu cầu những thay đổi tiếp theo",
        "Hỏi Codex bất cứ điều gì",
        "Hỏi ChatGPT bất cứ điều gì",
        "Hỏi ChatGPT",
        "Hỏi gì cũng được",
        "Yêu cầu Codex làm bất cứ điều gì",
        "Giao việc cho ChatGPT Work",
        "Ask for follow-up changes",
        "Work with ChatGPT",
        "Work with Codex",
        "Ask Codex",
        "Ask anything",
        "Message",
    ],
    "resume_prompt": "Tiếp tục hoàn thành phần việc đang dang dở ở bước trước.",
    "lock_indicator_keywords": [
        "đặt lại mức sử dụng",
        "dat lai muc su dung",
        "reset usage",
        "hết lượt sử dụng",
        "het ludt su dung",
        "hết hạn mức sử dụng",
        "het han muc su dung",
        "het han mfc",
        "het han mtfc",
        "han mfc su dung",
        "dung het mfc",
        "da het han",
        "dùng hết mức sử dụng",
        "dung het muc su dung",
        "dùng hết hạn mức",
        "dung het han muc",
        "thêm mức sử dụng",
        "yêu cầu tăng mức sử dụng",
        "dùng lượt đặt lại",
        "đặt lại giới hạn sử dụng",
        "nhận thêm lượt sử dụng",
        "chờ đến",
        "đợi đến",
        "cho den",
        "chd den",
        "hạn mức của bạn",
        "giới hạn mức sử dụng",
        "usage limit",
        "rate limit",
        "out of usage",
        "use reset",
    ],
    "quota_keywords": [
        "hạn mức của bạn",
        "hạn mức sử dụng",
        "hết hạn mức sử dụng",
        "het han muc su dung",
        "het han mfc",
        "het han mtfc",
        "han mfc su dung",
        "dung het mfc",
        "da het han",
        "dùng hết mức sử dụng",
        "dung het muc su dung",
        "dùng hết hạn mức",
        "dung het han muc",
        "được đặt lại vào",
        "sẽ được đặt lại vào",
        "đặt lại vào lúc",
        "đặt lại sau",
        "thử lại sau",
        "đạt giới hạn sử dụng",
        "đạt đến giới hạn sử dụng",
        "hết lượt sử dụng",
        "hết lượt sử dụng codex",
        "het ludt su dung",
        "giới hạn sử dụng",
        "hết giới hạn sử dụng",
        "chờ đến",
        "đợi đến",
        "cho den",
        "chd den",
        "đặt lại vào",
        "đặt lại lúc",
        "thử lại vào",
        "thử lại lúc",
        "usage limit",
        "rate limit",
        "out of usage",
        "exhausted",
        "try again at",
        "try again in",
        "resets at",
        "resets in",
        "hit your limit",
        "reached your limit",
    ],
    "ocr_fallback_input_rel_x": 0.55,
    "ocr_fallback_input_offset_from_bottom": 90,
    "history_file": "history.json",
    "log_file": "watcher.log",
}


OVERNIGHT_PRESETS: dict[str, dict[str, Any]] = {
    "Ban ngày": {
        "send_method": "auto",
        "prevent_sleep": True,
        "allow_display_off_while_waiting": False,
        "keep_display_on": True,
        "force_display_off_in_countdown": False,
        "eco_power_plan_in_countdown": False,
        "s3_sleep_wake_in_countdown": False,
        "close_codex_desktop_for_cli": False,
        "timeout_power_action": "none",
    },
    "Treo đêm": {
        "send_method": "auto",
        "prevent_sleep": True,
        "allow_display_off_while_waiting": True,
        "keep_display_on": False,
        "force_display_off_in_countdown": True,
        "eco_power_plan_in_countdown": True,
        "s3_sleep_wake_in_countdown": False,
        "close_codex_desktop_for_cli": False,
        "timeout_power_action": "sleep",
    },
    "Ngủ sâu S3": {
        "send_method": "cli_only",
        "prevent_sleep": True,
        "allow_display_off_while_waiting": True,
        "keep_display_on": False,
        "force_display_off_in_countdown": True,
        "eco_power_plan_in_countdown": True,
        "s3_sleep_wake_in_countdown": True,
        "close_codex_desktop_for_cli": True,
        "timeout_power_action": "shutdown",
    },
}


def apply_preset_to_config(config: dict[str, Any], preset_name: str) -> dict[str, Any]:
    """Return a copy of config with the named overnight preset applied (preserving prompt/chat)."""
    preset = OVERNIGHT_PRESETS.get(preset_name)
    out = dict(config)
    if preset:
        out.update(preset)
    return out


def detect_active_preset(config: dict[str, Any]) -> str:
    """Return matching preset name ('Ban ngày' | 'Treo đêm' | 'Ngủ sâu S3') or 'Tùy chỉnh'."""
    for name, vals in OVERNIGHT_PRESETS.items():
        if all(
            (str(config.get(k)).strip().lower() == str(v).strip().lower())
            if isinstance(v, str)
            else (bool(config.get(k, v)) is bool(v))
            for k, v in vals.items()
        ):
            return name
    return "Tùy chỉnh"


def get_configured_mode(config: dict[str, Any], forced: str | None = None) -> str:
    """Resolve active mode from CLI override or config.json ('mode' / 'backend')."""
    return str(forced or config.get("mode") or config.get("backend") or "ocr").lower()

EXCLUDED_TERMINAL_PROCESSES = {
    "cmd.exe",
    "conhost.exe",
    "powershell.exe",
    "pwsh.exe",
    "windowsterminal.exe",
    "python.exe",
    "pythonw.exe",
    "code.exe",
    "antigravity.exe",
}

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002
SW_SHOW = 5
SW_RESTORE = 9
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
HWND_BROADCAST = 0xFFFF
WM_SYSCOMMAND = 0x0112
SC_MONITORPOWER = 0xF170
MONITOR_OFF = 2
CREATE_NO_WINDOW = 0x08000000
POWER_SAVER_GUID = "a1841308-3541-4fab-bc81-f71556f20b4a"
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
UOI_NAME = 2

ATTACHMENT_PILL_MARKERS = (
    "van ban da dan",
    "ban da dan",
    "pasted text",
    "pasted.txt",
    "da dan.txt",
)

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


@dataclass
class WindowInfo:
    hwnd: int
    pid: int
    process_name: str
    exe_path: str
    title: str
    class_name: str
    rect: tuple[int, int, int, int]
    is_minimized: bool


@dataclass
class QuotaNotice:
    matched_keyword: str
    raw_time_str: str | None
    hour: int | None
    minute: int | None
    snippet: str
    match_pos: int
    relative_seconds: int | None = None


@dataclass
class OCRBox:
    text: str
    norm_text: str
    compact_text: str
    score: float
    cx_screen: int
    cy_screen: int
    top_screen: int


@dataclass
class ZoneSnapshot:
    banner_text: str
    banner_boxes: list[OCRBox]
    input_text: str
    input_boxes: list[OCRBox]
    chat_text: str
    chat_boxes: list[OCRBox]
    chat_thumb: np.ndarray
    capture_source: str = ""
    window_rect: tuple[int, int, int, int] = (0, 0, 0, 0)


@dataclass
class VerifyResult:
    verified: bool
    input_cleared: bool
    no_new_quota: bool
    chat_changed: bool
    detail: str
    lock_reason: str = ""


def init_dpi_awareness() -> None:
    """Enable per-monitor DPI awareness so UIA/MSS/PyAutoGUI coordinates align."""
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass


def load_config(path: Path) -> dict[str, Any]:
    """Load config.json merged on top of defaults."""
    cfg = dict(DEFAULT_CONFIG)
    if path.exists():
        with path.open("r", encoding="utf-8") as f:
            user_cfg = json.load(f)
        cfg.update(user_cfg)
    return cfg


def setup_logging(log_file: str | None) -> logging.Logger:
    """Configure console + UTF-8 file logging."""
    logger = logging.getLogger("codex_quota_watcher")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()

    fmt = logging.Formatter("[%(asctime)s] %(levelname)s: %(message)s", "%Y-%m-%d %H:%M:%S")

    if sys.stdout is not None:
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(fmt)
        logger.addHandler(sh)

    if log_file:
        log_path = Path(log_file)
        if not log_path.is_absolute():
            log_path = BASE_DIR / log_path
        fh = logging.FileHandler(log_path, encoding="utf-8")
        fh.setFormatter(fmt)
        logger.addHandler(fh)

    return logger


def normalize_text(text: str) -> str:
    """Strip Vietnamese diacritics, map đ->d, lowercase, and collapse spaces."""
    if not text:
        return ""
    text = text.replace("đ", "d").replace("Đ", "d")
    nfd = unicodedata.normalize("NFD", text)
    stripped = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    lowered = stripped.lower()
    return re.sub(r"\s+", " ", lowered).strip()


def compact_text(text: str) -> str:
    """Normalize text and remove all whitespace (handles OCR space-dropping)."""
    return re.sub(r"\s+", "", normalize_text(text))


RESET_COMPLETED_PHRASES = (
    "gioi han su dung da duoc dat lai",
    "gioi han su dung da dat lai",
    "gioi han su dung da",
    "gidi han su dung da",
    "da dat lai gioi han su dung",
    "usage limits reset",
    "usage limit has been reset",
    "bay gio ban co the tiep tuc tac vu",
)

MODAL_LOCK_PHRASES = (
    "het han muc su dung",
    "het han mfc",
    "het han mtfc",
    "han mfc su dung",
    "dung het mfc",
    "da het han",
    "cho den",
    "chd den",
    "doi den",
    "dung luot dat lai",
    "dat lai han muc",
    "dung het muc su dung",
    "dung het han muc",
    "dat gioi han su dung",
    "het luot su dung",
    "out of usage",
    "use reset",
    "rate limit",
)


def is_reset_completed_message(text: str) -> bool:
    """Return True if a line announces that quota has already been reset/unlocked."""
    norm = normalize_text(text)
    comp = compact_text(text)
    if not norm:
        return False
    for phrase in RESET_COMPLETED_PHRASES:
        if phrase in norm or phrase.replace(" ", "") in comp:
            return True
    return False


def _filter_reset_completed_lines(text: str) -> str:
    if not text:
        return ""
    kept = [ln for ln in text.splitlines() if not is_reset_completed_message(ln)]
    return "\n".join(kept)


TIME_ANCHORED_RE = re.compile(
    r"(?:dat\s*lai|th[ui][r]?\s*lai|reset[s]?|try\s*again|available(?:\s*again)?|tiep\s*tuc|ch[od]\s*den|d[o0d]i\s*den|until)"
    r"(?:[^\n\r]{0,28}?)"
    r"(?<!\d)(\d{1,2})\s*[:h.]\s*(\d{2})\s*(am|pm|sa|ch)?(?=\D|$)"
)
TIME_GENERAL_RE = re.compile(r"(?<!\d)(\d{1,2})\s*[:h.]\s*(\d{2})\s*(am|pm|sa|ch)?(?=\D|$)")
RELATIVE_DURATION_RE = re.compile(
    r"(?:dat\s*lai\s*sau|thu[r]?\s*lai\s*sau|resets?\s*in|try\s*again\s*in)\s*"
    r"(?:(\d+)\s*(?:ngay|day|days|d)\b[\s,]*)?"
    r"(?:(\d+)\s*(?:gio|hour|hours|hr|hrs|h)\b[\s,]*)?"
    r"(?:(\d+)\s*(?:phut|minute|minutes|min|mins|m)\b)?"
)


def _extract_relative_seconds_near(haystack: str, start: int, end: int) -> tuple[str | None, int | None]:
    ctx_start = max(0, start - 30)
    ctx_end = min(len(haystack), end + 120)
    window = haystack[ctx_start:ctx_end]
    for match in RELATIVE_DURATION_RE.finditer(window):
        d = int(match.group(1) or 0)
        h = int(match.group(2) or 0)
        m = int(match.group(3) or 0)
        total = d * 86400 + h * 3600 + m * 60
        if 0 < total <= 7 * 86400:
            return match.group(0).strip(), total
    return None, None


def _parse_hour_minute(hour_str: str, min_str: str, meridiem: str | None) -> tuple[int, int] | None:
    hour = int(hour_str)
    minute = int(min_str)
    if not (0 <= minute <= 59):
        return None
    if meridiem:
        m = meridiem.lower()
        if not (1 <= hour <= 12):
            return None
        if m in ("am", "sa"):
            hour = 0 if hour == 12 else hour
        elif m in ("pm", "ch"):
            hour = 12 if hour == 12 else hour + 12
    elif not (0 <= hour <= 23):
        return None
    return hour, minute


def _extract_time_near(haystack: str, start: int, end: int) -> tuple[str | None, int | None, int | None]:
    ctx_start = max(0, start - 60)
    ctx_end = min(len(haystack), end + 180)
    window = haystack[ctx_start:ctx_end]

    for pattern in (TIME_ANCHORED_RE, TIME_GENERAL_RE):
        for match in pattern.finditer(window):
            parsed = _parse_hour_minute(match.group(1), match.group(2), match.group(3))
            if parsed is not None:
                return match.group(0).strip(), parsed[0], parsed[1]
    return None, None, None


def _collect_keyword_notices(
    haystack: str,
    keywords: list[str],
    resume_prompt_form: str,
    use_compact: bool,
) -> list[QuotaNotice]:
    if not haystack:
        return []
    last_prompt_pos = haystack.rfind(resume_prompt_form) if resume_prompt_form else -1
    matches: list[tuple[int, int, str]] = []
    for kw in keywords:
        kw_form = compact_text(kw) if use_compact else normalize_text(kw)
        if not kw_form or (use_compact and len(kw_form) < 7):
            continue
        for m in re.finditer(re.escape(kw_form), haystack):
            matches.append((m.start(), m.end(), kw))
    if not matches:
        return []

    matches.sort(key=lambda item: (item[0], item[1]))
    if last_prompt_pos >= 0:
        matches = [m for m in matches if m[0] > last_prompt_pos]
        if not matches:
            return []

    out: list[QuotaNotice] = []
    for start, end, raw_kw in matches:
        raw_time, hour, minute = _extract_time_near(haystack, start, end)
        rel_seconds: int | None = None
        if hour is None and minute is None and not use_compact:
            rel_str, rel_seconds = _extract_relative_seconds_near(haystack, start, end)
            if rel_str and rel_seconds:
                raw_time = rel_str
        snippet = haystack[max(0, start - 30) : min(len(haystack), end + 100)].strip()
        out.append(
            QuotaNotice(
                matched_keyword=raw_kw,
                raw_time_str=raw_time,
                hour=hour,
                minute=minute,
                snippet=snippet,
                match_pos=start,
                relative_seconds=rel_seconds,
            )
        )
    return out


def parse_quota_notice(
    text: str,
    config: dict[str, Any],
    resume_prompt: str | None = None,
) -> QuotaNotice | None:
    """Detect the most recent quota-limit message and parse its reset HH:MM or relative duration."""
    filtered = _filter_reset_completed_lines(text)
    norm = normalize_text(filtered)
    if not norm:
        return None
    compact = compact_text(filtered)
    keywords = config.get("quota_keywords") or DEFAULT_CONFIG["quota_keywords"]
    norm_prompt = normalize_text(resume_prompt) if resume_prompt else ""
    compact_prompt = compact_text(resume_prompt) if resume_prompt else ""

    notices = _collect_keyword_notices(norm, keywords, norm_prompt, use_compact=False)
    compact_notices = _collect_keyword_notices(compact, keywords, compact_prompt, use_compact=True)
    all_notices = notices + compact_notices
    if not all_notices:
        return None

    timed = [n for n in all_notices if n.hour is not None and n.minute is not None]
    if timed:
        return timed[-1]
    rel_timed = [n for n in all_notices if n.relative_seconds is not None and n.relative_seconds > 0]
    if rel_timed:
        return rel_timed[-1]
    return all_notices[-1]


OPEN_IN_OTHER_APP_PHRASES = (
    "dang mo trong ung dung khac",
    "trong ung dung khac",
    "trong ing dung khac",
    "dong o do de tiep tuc",
    "de tiep tuc o day",
    "tao nhanh cuoc tro chuyen",
    "open in another app",
    "close it there",
)


def is_open_in_another_app(text: str) -> bool:
    """Detect Codex's 'Đang mở trong ứng dụng khác' lock banner (including noisy OCR)."""
    if not text:
        return False
    norm = normalize_text(text)
    comp = compact_text(text)
    for phrase in OPEN_IN_OTHER_APP_PHRASES:
        if phrase in norm or phrase.replace(" ", "") in comp:
            return True
    return False


@dataclass
class CodexQuotaSnapshot:
    source_file: str
    event_timestamp: datetime.datetime
    limit_id: str
    plan_type: str
    primary_used_percent: float
    primary_remaining_percent: float
    primary_window_minutes: int
    primary_resets_at: datetime.datetime | None
    primary_resets_epoch: int | None
    primary_expired: bool
    secondary_used_percent: float | None
    secondary_remaining_percent: float | None
    secondary_window_minutes: int | None
    secondary_resets_at: datetime.datetime | None
    secondary_resets_epoch: int | None
    secondary_expired: bool
    rate_limit_reached_type: str | None = None


def _parse_iso_to_local_naive(ts_raw: str | None) -> datetime.datetime:
    if ts_raw:
        try:
            iso = ts_raw.strip()
            if iso.endswith("Z"):
                iso = iso[:-1] + "+00:00"
            dt = datetime.datetime.fromisoformat(iso)
            if dt.tzinfo is not None:
                return dt.astimezone().replace(tzinfo=None)
            return dt
        except Exception:
            pass
    return datetime.datetime.fromtimestamp(0)


def _extract_latest_rate_limit_from_rollout(path: Path) -> tuple[datetime.datetime, dict[str, Any]] | None:
    try:
        size = path.stat().st_size
    except OSError:
        return None
    if size <= 0:
        return None

    for tail_bytes in (262144, 1048576):
        try:
            with path.open("rb") as f:
                f.seek(max(0, size - tail_bytes))
                chunk = f.read().decode("utf-8", errors="replace")
        except OSError:
            return None

        best: tuple[datetime.datetime, dict[str, Any]] | None = None
        for line in reversed(chunk.splitlines()):
            if "rate_limits" not in line:
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            payload = obj.get("payload") if isinstance(obj.get("payload"), dict) else {}
            rl = payload.get("rate_limits") or obj.get("rate_limits")
            if not isinstance(rl, dict):
                continue
            primary = rl.get("primary")
            if not isinstance(primary, dict) or "used_percent" not in primary:
                continue
            ts = _parse_iso_to_local_naive(obj.get("timestamp"))
            if best is None or ts > best[0] or (ts == best[0] and rl.get("limit_id") == "codex"):
                best = (ts, rl)
                break
        if best is not None:
            return best
        if size <= tail_bytes:
            break
    return None


def read_codex_local_quota(
    config: dict[str, Any],
    now: datetime.datetime | None = None,
) -> CodexQuotaSnapshot | None:
    """Read live Codex 5-hour & weekly rate_limits directly from local ~/.codex state (read-only)."""
    if not config.get("enable_local_quota_telemetry", True):
        return None
    if str(config.get("target_app") or "Codex").strip().lower() != "codex":
        return None

    override = str(config.get("codex_state_dir") or "").strip()
    codex_dir = Path(override) if override else (Path.home() / ".codex")
    if not codex_dir.exists():
        return None

    now_local = now or datetime.datetime.now()
    candidates: list[Path] = []
    seen_paths: set[str] = set()

    def _add_candidate(raw_path: Path | str | None) -> None:
        if not raw_path:
            return
        s = str(raw_path).strip()
        if s.startswith("\\\\?\\"):
            s = s[4:]
        if not s:
            return
        key = s.lower()
        if key in seen_paths:
            return
        p = Path(s)
        try:
            if p.exists() and p.is_file():
                seen_paths.add(key)
                candidates.append(p)
        except OSError:
            pass

    # 1. Read-only query to state_5.sqlite (NTFS mtime lags behind open rollout files)
    db_path = codex_dir / "state_5.sqlite"
    if db_path.exists():
        con: sqlite3.Connection | None = None
        try:
            uri = f"file:{db_path.as_posix()}?mode=ro"
            con = sqlite3.connect(uri, uri=True, timeout=0.5)
            rows = con.execute("SELECT rollout_path FROM threads ORDER BY updated_at DESC LIMIT 8").fetchall()
            for (rpath,) in rows:
                _add_candidate(rpath)
        except Exception:
            pass
        finally:
            if con is not None:
                try:
                    con.close()
                except Exception:
                    pass

    # 2. Supplement with recent rollout-*.jsonl files from today/yesterday (or rglob fallback)
    sess_dir = codex_dir / "sessions"
    if sess_dir.exists():
        recent_fs: list[Path] = []
        for delta_days in (0, 1):
            d = now_local.date() - datetime.timedelta(days=delta_days)
            day_dir = sess_dir / f"{d.year:04d}" / f"{d.month:02d}" / f"{d.day:02d}"
            if day_dir.exists():
                try:
                    recent_fs.extend(day_dir.glob("rollout-*.jsonl"))
                except OSError:
                    pass
        if len(recent_fs) < 2:
            try:
                recent_fs = list(sess_dir.rglob("rollout-*.jsonl"))
            except OSError:
                recent_fs = []
        recent_fs.sort(key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)
        for p in recent_fs[:6]:
            _add_candidate(p)

    best_entry: tuple[datetime.datetime, int, Path, dict[str, Any]] | None = None
    for path in candidates:
        res = _extract_latest_rate_limit_from_rollout(path)
        if res is None:
            continue
        ts, rl = res
        pref = 1 if rl.get("limit_id") == "codex" else 0
        if best_entry is None or (ts, pref) > (best_entry[0], best_entry[1]):
            best_entry = (ts, pref, path, rl)

    if best_entry is None:
        return None

    ev_ts, _, src_path, rl = best_entry
    primary = rl["primary"]
    p_used = float(primary.get("used_percent") or 0.0)
    p_win = int(primary.get("window_minutes") or 300)
    p_epoch_raw = primary.get("resets_at")
    p_epoch = int(p_epoch_raw) if p_epoch_raw is not None else None
    p_reset_dt = datetime.datetime.fromtimestamp(p_epoch) if p_epoch is not None else None
    p_expired = bool(p_reset_dt is not None and p_reset_dt <= now_local)
    p_rem = 100.0 if p_expired else round(max(0.0, min(100.0, 100.0 - p_used)), 1)

    sec = rl.get("secondary")
    s_used: float | None = None
    s_rem: float | None = None
    s_win: int | None = None
    s_epoch: int | None = None
    s_reset_dt: datetime.datetime | None = None
    s_expired = False
    if isinstance(sec, dict) and "used_percent" in sec:
        s_used = float(sec.get("used_percent") or 0.0)
        s_win = int(sec.get("window_minutes") or 10080)
        s_epoch_raw = sec.get("resets_at")
        s_epoch = int(s_epoch_raw) if s_epoch_raw is not None else None
        s_reset_dt = datetime.datetime.fromtimestamp(s_epoch) if s_epoch is not None else None
        s_expired = bool(s_reset_dt is not None and s_reset_dt <= now_local)
        s_rem = 100.0 if s_expired else round(max(0.0, min(100.0, 100.0 - s_used)), 1)

    reached_raw = rl.get("rate_limit_reached_type")
    reached_str = str(reached_raw) if reached_raw else None

    return CodexQuotaSnapshot(
        source_file=src_path.name,
        event_timestamp=ev_ts,
        limit_id=str(rl.get("limit_id") or "codex"),
        plan_type=str(rl.get("plan_type") or ""),
        primary_used_percent=round(p_used, 1),
        primary_remaining_percent=p_rem,
        primary_window_minutes=p_win,
        primary_resets_at=p_reset_dt,
        primary_resets_epoch=p_epoch,
        primary_expired=p_expired,
        secondary_used_percent=round(s_used, 1) if s_used is not None else None,
        secondary_remaining_percent=s_rem,
        secondary_window_minutes=s_win,
        secondary_resets_at=s_reset_dt,
        secondary_resets_epoch=s_epoch,
        secondary_expired=s_expired,
        rate_limit_reached_type=reached_str,
    )


def quota_snapshot_to_dict(snap: CodexQuotaSnapshot | None, config: dict[str, Any]) -> dict[str, Any]:
    """Serialize CodexQuotaSnapshot into a UI-ready dictionary."""
    threshold = max(0.0, min(50.0, float(config.get("low_quota_threshold_percent", 5))))
    if snap is None:
        return {"available": False, "threshold": threshold}
    return {
        "available": True,
        "five_hour_remaining": snap.primary_remaining_percent,
        "five_hour_used": snap.primary_used_percent,
        "five_hour_reset_str": snap.primary_resets_at.strftime("%H:%M:%S") if snap.primary_resets_at else "—",
        "five_hour_expired": snap.primary_expired,
        "weekly_remaining": snap.secondary_remaining_percent,
        "weekly_used": snap.secondary_used_percent,
        "weekly_reset_str": snap.secondary_resets_at.strftime("%d/%m %H:%M") if snap.secondary_resets_at else "—",
        "weekly_expired": snap.secondary_expired,
        "plan_type": snap.plan_type,
        "updated_str": snap.event_timestamp.strftime("%H:%M:%S"),
        "threshold": threshold,
        "source_file": snap.source_file,
    }


def evaluate_local_quota_trigger(
    snap: CodexQuotaSnapshot | None,
    config: dict[str, Any],
    now: datetime.datetime | None = None,
    last_handled_reset_epoch: int | None = None,
) -> tuple[bool, datetime.datetime | None, str, int | None]:
    """Return (should_trigger, reset_dt, reason, reset_epoch) based on live local quota telemetry."""
    if snap is None:
        return False, None, "", None

    # Weekly exhausted check
    if (
        snap.secondary_resets_at is not None
        and not snap.secondary_expired
        and snap.secondary_remaining_percent is not None
        and snap.secondary_remaining_percent <= 0.0
        and snap.secondary_resets_epoch != last_handled_reset_epoch
    ):
        return True, snap.secondary_resets_at, "Hết hạn mức hằng tuần (0%)", snap.secondary_resets_epoch

    threshold = max(0.0, min(50.0, float(config.get("low_quota_threshold_percent", 5))))
    if (
        snap.primary_resets_at is not None
        and not snap.primary_expired
        and snap.primary_resets_epoch != last_handled_reset_epoch
    ):
        if snap.rate_limit_reached_type or snap.primary_remaining_percent <= 0.0:
            return True, snap.primary_resets_at, "Hết hạn mức 5 giờ (0%)", snap.primary_resets_epoch
        if threshold > 0 and snap.primary_remaining_percent <= threshold:
            return (
                True,
                snap.primary_resets_at,
                f"Hạn mức 5h còn {snap.primary_remaining_percent:.0f}% (≤ ngưỡng {threshold:.0f}%)",
                snap.primary_resets_epoch,
            )

    return False, None, "", None


def should_cancel_preemptive_countdown(
    qsnap_live: CodexQuotaSnapshot | None,
    cfg: dict[str, Any],
) -> bool:
    """Decide whether an active preemptive low-quota countdown should be canceled.

    CRITICAL: Never cancel when primary_expired is True — that means resets_at has
    already passed and we are inside the safety buffer waiting to resume!
    """
    if not cfg.get("enable_local_quota_telemetry", True):
        return True
    if qsnap_live is None:
        return False
    if qsnap_live.primary_expired:
        return False
    threshold = max(0.0, min(50.0, float(cfg.get("low_quota_threshold_percent", 5))))
    if qsnap_live.rate_limit_reached_type or qsnap_live.primary_remaining_percent <= 0.0:
        return False
    if threshold <= 0.0 or qsnap_live.primary_remaining_percent > threshold:
        return True
    return False


def get_codex_latest_activity_epoch(config: dict[str, Any]) -> float:
    """Return latest local Codex thread/rate-limit activity timestamp as a UNIX epoch float."""
    if not config.get("enable_local_quota_telemetry", True):
        return 0.0
    if str(config.get("target_app") or "Codex").strip().lower() != "codex":
        return 0.0
    override = str(config.get("codex_state_dir") or "").strip()
    codex_dir = Path(override) if override else (Path.home() / ".codex")
    best = 0.0
    db_path = codex_dir / "state_5.sqlite"
    if db_path.exists():
        con: sqlite3.Connection | None = None
        try:
            uri = f"file:{db_path.as_posix()}?mode=ro"
            con = sqlite3.connect(uri, uri=True, timeout=0.5)
            row = con.execute("SELECT MAX(updated_at) FROM threads").fetchone()
            if row and row[0] is not None:
                val = float(row[0])
                if val > 1e11:
                    val /= 1000.0
                best = max(best, val)
        except Exception:
            pass
        finally:
            if con is not None:
                try:
                    con.close()
                except Exception:
                    pass
    try:
        qsnap = read_codex_local_quota(config)
        if qsnap is not None:
            best = max(best, qsnap.event_timestamp.timestamp())
    except Exception:
        pass
    return best


def has_future_ocr_reset(
    banner_text: str,
    config: dict[str, Any],
    now: datetime.datetime | None = None,
) -> bool:
    """Return True if banner_text specifies a reset time strictly in the future (> 60s from now)."""
    if not banner_text:
        return False
    notice = parse_quota_notice(banner_text, config, resume_prompt=None)
    if notice is None:
        return False
    if notice.relative_seconds is not None and notice.relative_seconds > 60:
        return True
    if notice.hour is not None and notice.minute is not None:
        now_local = now or datetime.datetime.now()
        cand = now_local.replace(hour=notice.hour, minute=notice.minute, second=0, microsecond=0)
        diff_s = (cand - now_local).total_seconds()
        if diff_s < -12 * 3600:
            cand += datetime.timedelta(days=1)
        elif diff_s > 12 * 3600:
            cand -= datetime.timedelta(days=1)
        diff_s = (cand - now_local).total_seconds()
        if -7200 <= diff_s <= 60:
            return False
        if 60 < diff_s <= 10 * 3600:
            return True
    return False


def compute_wake_time(
    hour: int,
    minute: int,
    now: datetime.datetime,
    buffer_seconds: int = 90,
) -> tuple[datetime.datetime, datetime.datetime]:
    """Compute reset time (rolling over to tomorrow if HH:MM < current HH:MM) + buffer."""
    reset_dt = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if (hour, minute) < (now.hour, now.minute):
        reset_dt += datetime.timedelta(days=1)
    wake_dt = reset_dt + datetime.timedelta(seconds=buffer_seconds)
    return reset_dt, wake_dt


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


def get_last_input_tick() -> int:
    """Return raw Windows GetLastInputInfo tick (dwTime) for change-detection."""
    try:
        lii = LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if not user32.GetLastInputInfo(ctypes.byref(lii)):
            return 0
        return int(lii.dwTime)
    except Exception:
        return 0


def get_user_idle_seconds() -> float:
    """Return seconds elapsed since the last keyboard/mouse input on Windows."""
    try:
        lii = LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if not user32.GetLastInputInfo(ctypes.byref(lii)):
            return 9999.0
        now_tick = int(kernel32.GetTickCount64() & 0xFFFFFFFF) if hasattr(kernel32, "GetTickCount64") else int(kernel32.GetTickCount() & 0xFFFFFFFF)
        elapsed_ms = (now_tick - int(lii.dwTime)) & 0xFFFFFFFF
        return elapsed_ms / 1000.0
    except Exception:
        return 9999.0


class KeepAwake:
    """Prevent Windows system sleep and optionally wake/release display via SetThreadExecutionState."""

    def __init__(self) -> None:
        self.active = False
        self.display_held = False

    def enable(self, keep_display: bool = True) -> int:
        flags = ES_CONTINUOUS | ES_SYSTEM_REQUIRED
        if keep_display:
            flags |= ES_DISPLAY_REQUIRED
        res = int(kernel32.SetThreadExecutionState(flags))
        self.active = res != 0
        self.display_held = bool(keep_display and self.active)
        return res

    def pulse_display_on(self, keep_system: bool = True) -> int:
        """Wake monitor with ES_DISPLAY_REQUIRED + harmless VK_F15 + 1px relative mouse nudge."""
        flags = ES_CONTINUOUS | ES_DISPLAY_REQUIRED
        if keep_system:
            flags |= ES_SYSTEM_REQUIRED
        res = int(kernel32.SetThreadExecutionState(flags))
        try:
            kernel32.SetThreadExecutionState(ES_DISPLAY_REQUIRED)
            # Harmless F15 key tap + 1px relative mouse nudge back-and-forth to wake monitor
            user32.keybd_event(0x7E, 0, 0, 0)
            user32.keybd_event(0x7E, 0, 2, 0)
            user32.mouse_event(0x0001, 1, 0, 0, 0)
            user32.mouse_event(0x0001, -1, 0, 0, 0)
        except Exception:
            pass
        self.active = res != 0
        self.display_held = res != 0
        return res

    def release_display_hold(self, keep_system: bool = True) -> int:
        """Release ES_DISPLAY_REQUIRED so monitor can sleep while system stays awake if keep_system=True."""
        self.display_held = False
        if keep_system:
            flags = ES_CONTINUOUS | ES_SYSTEM_REQUIRED
            res = int(kernel32.SetThreadExecutionState(flags))
            self.active = res != 0
            return res
        return self.disable()

    def disable(self) -> int:
        res = int(kernel32.SetThreadExecutionState(ES_CONTINUOUS))
        self.active = False
        self.display_held = False
        return res

    def turn_off_monitor_now(self) -> bool:
        """Release display hold and actively power off monitor via WM_SYSCOMMAND/SC_MONITORPOWER."""
        try:
            self.release_display_hold(keep_system=self.active)
            user32.PostMessageW(HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER, MONITOR_OFF)
            return True
        except Exception:
            return False


class PowerPlanController:
    """Temporarily switch Windows to Power saver during long waits and always restore original plan."""

    _GUID_RE = re.compile(r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})")

    def __init__(self) -> None:
        self.saved_guid: str | None = None

    @classmethod
    def get_active_scheme_guid(cls) -> str | None:
        try:
            proc = subprocess.run(
                ["powercfg", "/getactivescheme"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
                creationflags=CREATE_NO_WINDOW,
            )
            if proc.returncode != 0:
                return None
            m = cls._GUID_RE.search(proc.stdout or "")
            return m.group(1).lower() if m else None
        except Exception:
            return None

    @staticmethod
    def has_power_saver_scheme() -> bool:
        try:
            proc = subprocess.run(
                ["powercfg", "/list"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
                creationflags=CREATE_NO_WINDOW,
            )
            return POWER_SAVER_GUID in (proc.stdout or "").lower()
        except Exception:
            return False

    def enter_eco_mode(self) -> tuple[bool, str]:
        if not self.has_power_saver_scheme():
            return False, "Máy chưa có gói Power saver (a1841308-...)."
        current = self.get_active_scheme_guid()
        if not current:
            return False, "Không đọc được gói điện hiện tại."
        if current == POWER_SAVER_GUID:
            return True, "Đang ở sẵn gói Power saver."
        if self.saved_guid is None:
            self.saved_guid = current
        try:
            proc = subprocess.run(
                ["powercfg", "/setactive", POWER_SAVER_GUID],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
                creationflags=CREATE_NO_WINDOW,
            )
            if proc.returncode == 0:
                return True, f"Đã chuyển sang Power saver (sẽ trả lại {self.saved_guid})."
            err = (proc.stderr or proc.stdout or "").strip()
            self.saved_guid = None
            return False, f"powercfg /setactive lỗi ({proc.returncode}): {err}"
        except Exception as e:
            self.saved_guid = None
            return False, f"Lỗi khi chuyển Power saver: {e}"

    def restore_original_plan(self) -> tuple[bool, str]:
        guid = self.saved_guid
        if not guid:
            return True, ""
        try:
            proc = subprocess.run(
                ["powercfg", "/setactive", guid],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
                creationflags=CREATE_NO_WINDOW,
            )
            self.saved_guid = None
            if proc.returncode == 0:
                return True, f"Đã khôi phục gói điện gốc ({guid})."
            err = (proc.stderr or proc.stdout or "").strip()
            return False, f"Không khôi phục được gói điện gốc ({guid}): {err}"
        except Exception as e:
            self.saved_guid = None
            return False, f"Lỗi khi khôi phục gói điện gốc: {e}"


def parse_s3_wake_capability(powercfg_a_out: str, rtcrwake_out: str) -> tuple[bool, bool, str]:
    """Parse `powercfg /a` and `RTCWAKE` query outputs into (s3_supported, rtc_wake_enabled, summary)."""
    available_block = (powercfg_a_out or "").split("not available")[0]
    s3_ok = "standby (s3)" in available_block.lower()

    rtc_ok = False
    for line in (rtcrwake_out or "").splitlines():
        low = line.lower()
        if "current ac power setting index" in low:
            m = re.search(r"0x([0-9a-f]+)", low)
            if m:
                val = int(m.group(1), 16)
                rtc_ok = val in (1, 2)
                break

    if s3_ok and rtc_ok:
        return True, True, "S3 + Wake Timer sẵn sàng"
    if s3_ok and not rtc_ok:
        return True, False, "Hỗ trợ S3 nhưng Wake Timer AC đang tắt"
    return False, rtc_ok, "Máy không hỗ trợ Standby (S3)"


def check_s3_wake_capability() -> tuple[bool, bool, str]:
    """Inspect Windows S3 sleep support and AC RTC wake timer setting."""
    try:
        p_a = subprocess.run(
            ["powercfg", "/a"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            creationflags=CREATE_NO_WINDOW,
        )
        p_w = subprocess.run(
            ["powercfg", "/query", "SCHEME_CURRENT", "SUB_SLEEP", "RTCWAKE"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            creationflags=CREATE_NO_WINDOW,
        )
        return parse_s3_wake_capability(p_a.stdout or "", p_w.stdout or "")
    except Exception as e:
        return False, False, f"Không kiểm tra được S3/Wake Timer: {e}"


def sleep_pc_with_wake_timer(wait_seconds: float, logger: logging.Logger) -> tuple[bool, str]:
    """Set a hardware resume waitable timer and enter S3 Standby (DisableWakeEvent=False)."""
    if wait_seconds < 30:
        return False, "Thời gian chờ < 30s -> bỏ qua ngủ S3."
    handle = kernel32.CreateWaitableTimerW(None, True, None)
    if not handle:
        return False, "CreateWaitableTimerW thất bại."
    try:
        due_time = ctypes.c_longlong(-int(wait_seconds * 10_000_000))
        ok = kernel32.SetWaitableTimer(handle, ctypes.byref(due_time), 0, None, None, True)
        if not ok:
            return False, "SetWaitableTimer(fResume=True) thất bại."
        wake_at = datetime.datetime.now() + datetime.timedelta(seconds=wait_seconds)
        logger.info("Đưa máy vào ngủ thật S3; hẹn tự tỉnh lúc %s.", wake_at.strftime("%H:%M:%S"))
        res = bool(
            ctypes.windll.powrprof.SetSuspendState(
                ctypes.c_bool(False), ctypes.c_bool(False), ctypes.c_bool(False)
            )
        )
        if not res:
            return False, "SetSuspendState trả về False."
        return True, f"Đã tỉnh dậy sau giấc ngủ S3 (hẹn {wake_at.strftime('%H:%M:%S')})."
    except Exception as e:
        return False, f"Lỗi khi ngủ S3 kèm Wake Timer: {e}"
    finally:
        try:
            kernel32.CancelWaitableTimer(handle)
        except Exception:
            pass
        try:
            kernel32.CloseHandle(handle)
        except Exception:
            pass


def execute_timeout_power_action(
    action: str,
    stop_event: threading.Event,
    logger: logging.Logger,
) -> tuple[bool, str]:
    """Optional fail-safe power action when unlock wait hits TIMEOUT."""
    act = str(action or "none").strip().lower()
    if act not in ("sleep", "shutdown"):
        return False, ""
    if act == "shutdown":
        msg = (
            "Codex Quota Watcher: Quá thời gian chờ mở khóa (TIMEOUT), tự tắt máy sau 60s "
            "để tiết kiệm điện. Chạy shutdown /a để hủy."
        )
        try:
            proc = subprocess.run(
                ["shutdown", "/s", "/t", "60", "/c", msg],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
                creationflags=CREATE_NO_WINDOW,
            )
            if proc.returncode == 0:
                logger.warning("Đã hẹn tắt máy sau 60s do TIMEOUT (dùng 'shutdown /a' để hủy).")
                return True, "Đã hẹn tắt máy sau 60s (chạy 'shutdown /a' để hủy)."
            return False, f"Lệnh shutdown lỗi ({proc.returncode}): {(proc.stderr or proc.stdout or '').strip()}"
        except Exception as e:
            return False, f"Lỗi gọi shutdown: {e}"

    # action == "sleep": wait 30s interruptibly; cancel if user touches mouse/keyboard
    logger.warning("TIMEOUT -> sẽ tự đưa máy vào Sleep sau 30s nếu không có thao tác người dùng...")
    end_t = time.monotonic() + 30.0
    while time.monotonic() < end_t:
        if stop_event.is_set():
            return False, "Đã hủy tự Sleep vì ứng dụng đang đóng."
        time.sleep(min(0.5, max(0.05, end_t - time.monotonic())))
    if get_user_idle_seconds() < 25.0:
        logger.info("Phát hiện người dùng đang thao tác -> hủy tự Sleep sau TIMEOUT.")
        return False, "Đã hủy tự Sleep do người dùng đang thao tác máy."
    try:
        ok = bool(
            ctypes.windll.powrprof.SetSuspendState(
                ctypes.c_bool(False), ctypes.c_bool(False), ctypes.c_bool(False)
            )
        )
        return ok, "Đã đưa máy vào Sleep do TIMEOUT." if ok else "SetSuspendState trả về False."
    except Exception as e:
        return False, f"Lỗi khi tự Sleep sau TIMEOUT: {e}"


def check_internet_connection(timeout: float = 2.5) -> bool:
    """Fast TCP:443 reachability check before submitting a resume prompt."""
    for host in ("api.openai.com", "1.1.1.1", "8.8.8.8"):
        sock: socket.socket | None = None
        try:
            sock = socket.create_connection((host, 443), timeout=timeout)
            return True
        except OSError:
            continue
        finally:
            if sock is not None:
                try:
                    sock.close()
                except Exception:
                    pass
    return False


def _clean_thread_label(name: str, title: str, first_msg: str, cwd: str) -> str:
    cand = (name or "").strip()
    if not cand:
        raw_title = (title or "").strip()
        if raw_title.lower().startswith("# files pasted by the user"):
            m_q = re.search(r'"([^"]+)"', raw_title)
            cand = m_q.group(1).strip() if m_q else ""
        else:
            cand = raw_title
    if not cand:
        cand = (first_msg or "").strip()
    cand = re.sub(r"\s+", " ", cand).strip()
    if not cand and cwd:
        clean_cwd = cwd.replace("\\\\?\\", "")
        cand = Path(clean_cwd).name or clean_cwd
    if len(cand) > 56:
        cand = cand[:53].rstrip() + "..."
    return cand


def discover_codex_cli_executable(config: dict[str, Any]) -> str | None:
    """Locate codex.exe CLI binary (config override -> running proc -> AppData newest -> PATH)."""
    override = str(config.get("codex_cli_path") or "").strip()
    if override and Path(override).exists():
        return override

    try:
        for proc in psutil.process_iter(["name", "exe"]):
            name = (proc.info.get("name") or "").lower()
            exe = proc.info.get("exe") or ""
            if name == "codex.exe" and exe and Path(exe).exists():
                return exe
    except Exception:
        pass

    local_app = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
    bin_root = local_app / "OpenAI" / "Codex" / "bin"
    if bin_root.exists():
        try:
            cands = list(bin_root.glob("*/codex.exe"))
            cands.sort(key=lambda p: p.stat().st_mtime if p.exists() else 0.0, reverse=True)
            for c in cands:
                if c.is_file():
                    return str(c)
        except OSError:
            pass

    for cmd_name in ("codex.exe", "codex"):
        found = shutil.which(cmd_name)
        if found:
            return found
    return None


def is_thread_writer_locked(codex_dir: Path, thread_id: str) -> bool:
    """Return True if ~/.codex/thread-writer-locks/<thread_id>.lock is held exclusively."""
    tid = (thread_id or "").strip()
    if not tid:
        return False
    lock_file = codex_dir / "thread-writer-locks" / f"{tid}.lock"
    if not lock_file.exists():
        return False
    GENERIC_READ = 0x80000000
    OPEN_EXISTING = 3
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
    try:
        old_restype = getattr(kernel32.CreateFileW, "restype", None)
        kernel32.CreateFileW.restype = ctypes.c_void_p
        h = kernel32.CreateFileW(str(lock_file), GENERIC_READ, 0, None, OPEN_EXISTING, 0, None)
        if old_restype is not None:
            pass
        if h == INVALID_HANDLE_VALUE or h is None:
            err = int(kernel32.GetLastError())
            return err in (32, 33)
        kernel32.CloseHandle(ctypes.c_void_p(h))
        return False
    except Exception:
        return False


def get_actively_locked_thread_ids(codex_dir: Path) -> list[str]:
    """Return UUID stems of thread-writer-locks currently held exclusively by Codex Desktop."""
    lock_dir = codex_dir / "thread-writer-locks"
    if not lock_dir.exists():
        return []
    try:
        files = sorted(
            lock_dir.glob("*.lock"),
            key=lambda p: p.stat().st_mtime if p.exists() else 0.0,
            reverse=True,
        )
    except OSError:
        return []
    out: list[str] = []
    for lf in files:
        if lf.name.startswith("."):
            continue
        tid = lf.stem
        if is_thread_writer_locked(codex_dir, tid):
            out.append(tid)
    return out


def get_codex_pinned_thread_ids(codex_dir: Path) -> list[str]:
    """Read thread IDs pinned in Codex Desktop UI from .codex-global-state.sqlite (read-only)."""
    ordered: list[str] = []
    seen: set[str] = set()

    def _add_id(val: Any) -> None:
        s = str(val or "").strip()
        if s and s not in seen:
            seen.add(s)
            ordered.append(s)

    gs_path = codex_dir / ".codex-global-state.sqlite"
    if gs_path.exists():
        con: sqlite3.Connection | None = None
        try:
            uri = f"file:{gs_path.as_posix()}?mode=ro"
            con = sqlite3.connect(uri, uri=True, timeout=0.5)
            rows = con.execute(
                "SELECT value FROM settings WHERE key IN ('pinned-thread-ids', 'app-server-pinned-thread-order-v1')"
            ).fetchall()
            for (raw_val,) in rows:
                try:
                    parsed = json.loads(str(raw_val or "[]"))
                except Exception:
                    continue
                if isinstance(parsed, list):
                    for item in parsed:
                        _add_id(item)
        except Exception:
            pass
        finally:
            if con is not None:
                try:
                    con.close()
                except Exception:
                    pass

    if not ordered:
        db_path = codex_dir / "state_5.sqlite"
        if db_path.exists():
            con2: sqlite3.Connection | None = None
            try:
                uri2 = f"file:{db_path.as_posix()}?mode=ro"
                con2 = sqlite3.connect(uri2, uri=True, timeout=0.5)
                cols = {str(r[1]) for r in con2.execute("PRAGMA table_info(threads)").fetchall()}
                if "is_pinned" in cols and "id" in cols:
                    for (tid,) in con2.execute(
                        "SELECT id FROM threads WHERE COALESCE(is_pinned, 0) = 1 ORDER BY updated_at DESC"
                    ).fetchall():
                        _add_id(tid)
            except Exception:
                pass
            finally:
                if con2 is not None:
                    try:
                        con2.close()
                    except Exception:
                        pass
    return ordered


def list_recent_codex_threads(config: dict[str, Any], limit: int = 6) -> list[dict[str, Any]]:
    """Read recent non-archived, non-subagent Codex threads from state_5.sqlite (read-only)."""
    override = str(config.get("codex_state_dir") or "").strip()
    codex_dir = Path(override) if override else (Path.home() / ".codex")
    db_path = codex_dir / "state_5.sqlite"
    if not db_path.exists():
        return []
    con: sqlite3.Connection | None = None
    try:
        uri = f"file:{db_path.as_posix()}?mode=ro"
        con = sqlite3.connect(uri, uri=True, timeout=0.5)
        cols = {str(r[1]) for r in con.execute("PRAGMA table_info(threads)").fetchall()}
        if "id" not in cols or "updated_at" not in cols:
            return []

        def col_expr(col: str, default: str = "''") -> str:
            return f"COALESCE({col}, {default})" if col in cols else default

        where_parts: list[str] = []
        if "archived" in cols:
            where_parts.append("COALESCE(archived, 0) = 0")
        if "source" in cols:
            where_parts.append("LOWER(COALESCE(source, '')) NOT LIKE '%subagent%'")
        where_sql = f"WHERE {' AND '.join(where_parts)}" if where_parts else ""
        sql = (
            f"SELECT id, {col_expr('name')}, {col_expr('title')}, "
            f"{col_expr('first_user_message')}, updated_at, {col_expr('cwd')}, "
            f"{col_expr('approval_mode')}, {col_expr('sandbox_policy')} "
            f"FROM threads {where_sql} ORDER BY updated_at DESC LIMIT ?"
        )
        pinned_set = set(get_codex_pinned_thread_ids(codex_dir))
        rows = con.execute(sql, (max(1, int(limit)),)).fetchall()
        results: list[dict[str, Any]] = []
        for tid, name, title, first_msg, updated_at, cwd, app_mode, sb_policy in rows:
            tid_s = str(tid)
            label = _clean_thread_label(str(name), str(title), str(first_msg), str(cwd))
            try:
                uval = float(updated_at or 0)
                if uval > 1e11:
                    uval /= 1000.0
                ustr = datetime.datetime.fromtimestamp(uval).strftime("%d/%m %H:%M") if uval > 0 else "—"
            except Exception:
                ustr = "—"
            results.append(
                {
                    "id": tid_s,
                    "label": label or tid_s[:8],
                    "updated_str": ustr,
                    "cwd": str(cwd).replace("\\\\?\\", ""),
                    "approval_mode": str(app_mode or ""),
                    "sandbox_policy": str(sb_policy or ""),
                    "is_locked": is_thread_writer_locked(codex_dir, tid_s),
                    "is_pinned": tid_s in pinned_set,
                    "raw_title": str(title or ""),
                    "raw_name": str(name or ""),
                }
            )
        return results
    except Exception:
        return []
    finally:
        if con is not None:
            try:
                con.close()
            except Exception:
                pass


def resolve_target_codex_thread(config: dict[str, Any]) -> dict[str, Any] | None:
    """Resolve the target Codex thread dict: UUID -> chat name -> actively locked -> most recent."""
    override = str(config.get("codex_state_dir") or "").strip()
    codex_dir = Path(override) if override else (Path.home() / ".codex")
    threads = list_recent_codex_threads(config, limit=30)
    if not threads:
        return None

    target_tid = str(config.get("target_thread_id") or "").strip()
    if target_tid:
        for th in threads:
            if th["id"] == target_tid:
                return th

    target_name = str(config.get("target_chat_name") or "").strip()
    if target_name:
        norm_t = normalize_text(target_name)
        scored: list[tuple[float, dict[str, Any]]] = []
        for th in threads:
            best = 0.0
            for field in (th.get("label", ""), th.get("raw_name", ""), th.get("raw_title", "")):
                nf = normalize_text(str(field))
                if not nf:
                    continue
                if norm_t in nf or (len(nf) >= 6 and nf in norm_t):
                    best = max(best, 0.98)
                else:
                    r = difflib.SequenceMatcher(None, norm_t, nf).ratio()
                    best = max(best, r)
            if best >= 0.72:
                scored.append((best, th))
        if scored:
            scored.sort(key=lambda item: item[0], reverse=True)
            return scored[0][1]
        return None

    pinned_ids = get_codex_pinned_thread_ids(codex_dir)
    if pinned_ids:
        for pid in pinned_ids:
            for th in threads:
                if th["id"] == pid:
                    return th

    locked_ids = get_actively_locked_thread_ids(codex_dir)
    if locked_ids:
        locked_set = set(locked_ids)
        for lid in locked_ids:
            for th in threads:
                if th["id"] == lid and th["id"] in locked_set:
                    return th

    return threads[0]


@dataclass
class CodexCLIRunResult:
    status: str  # started | completed | quota_locked | writer_locked | error
    detail: str
    process: subprocess.Popen | None = None
    thread_id: str = ""
    last_message: str = ""


def build_codex_cli_resume_command(cli_exe: str, thread: dict[str, Any], config: dict[str, Any]) -> list[str]:
    """Build `codex exec resume` command reading UTF-8 prompt from stdin."""
    cmd = [cli_exe, "exec", "resume", "--skip-git-repo-check", "--json"]
    if (
        config.get("cli_inherit_full_access", True)
        and str(thread.get("approval_mode") or "").strip().lower() == "never"
        and "disabled" in str(thread.get("sandbox_policy") or "").strip().lower()
    ):
        cmd.append("--dangerously-bypass-approvals-and-sandbox")
    cmd.extend([str(thread["id"]), "-"])
    return cmd


def classify_cli_error_text(text: str) -> str:
    """Classify CLI stderr/error JSON text into writer_locked, quota_locked, or error."""
    norm = normalize_text(text)
    if any(
        m in norm
        for m in (
            "already open in another app",
            "writer lock",
            "thread-writer-lock",
            "locked by another",
            "dang mo trong ung dung khac",
        )
    ):
        return "writer_locked"
    if any(
        m in norm
        for m in (
            "usage limit",
            "rate limit",
            "rate_limit",
            "429",
            "out of usage",
            "het luot su dung",
            "het han muc",
            "try again at",
            "resets at",
        )
    ):
        return "quota_locked"
    return "error"


def start_codex_cli_resume(
    cli_exe: str,
    thread: dict[str, Any],
    prompt: str,
    config: dict[str, Any],
    logger: logging.Logger,
    stop_event: threading.Event,
    on_finish: Callable[[int, str], None] | None = None,
    startup_timeout: float = 30.0,
) -> CodexCLIRunResult:
    """Launch `codex exec resume` cleanly via stdin UTF-8 and stream JSONL until turn starts."""
    tid = str(thread.get("id") or "")
    cmd = build_codex_cli_resume_command(cli_exe, thread, config)
    cwd_raw = str(thread.get("cwd") or "").replace("\\\\?\\", "").strip()
    valid_cwd = cwd_raw if (cwd_raw and Path(cwd_raw).is_dir()) else None
    pre_activity = get_codex_latest_activity_epoch(config)

    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=valid_cwd,
            creationflags=CREATE_NO_WINDOW,
        )
    except Exception as e:
        return CodexCLIRunResult("error", f"Không khởi chạy được codex.exe: {e}", thread_id=tid)

    try:
        if proc.stdin is not None:
            proc.stdin.write(prompt.encode("utf-8"))
            proc.stdin.flush()
            proc.stdin.close()
    except Exception as e:
        try:
            proc.terminate()
        except Exception:
            pass
        return CodexCLIRunResult("error", f"Lỗi gửi prompt vào stdin CLI: {e}", thread_id=tid)

    state_lock = threading.Lock()
    state: dict[str, Any] = {
        "confirmed_started": False,
        "thread_started_at": None,
        "fatal_error": "",
        "last_message": "",
        "stdout_lines": [],
        "stderr_lines": [],
        "finished": False,
    }
    started_ev = threading.Event()

    def _read_stdout() -> None:
        if proc.stdout is None:
            return
        try:
            for raw_line in iter(proc.stdout.readline, b""):
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                with state_lock:
                    state["stdout_lines"].append(line)
                    if len(state["stdout_lines"]) > 120:
                        state["stdout_lines"] = state["stdout_lines"][-100:]
                try:
                    ev = json.loads(line)
                except Exception:
                    continue
                if not isinstance(ev, dict):
                    continue
                etype = str(ev.get("type") or "").lower()
                if etype in ("turn.started", "item.started", "item.completed", "turn.completed"):
                    item = ev.get("item")
                    if etype == "item.completed" and isinstance(item, dict) and item.get("type") == "agent_message":
                        msg_txt = str(item.get("text") or "").strip()
                        if msg_txt:
                            with state_lock:
                                state["last_message"] = msg_txt
                    with state_lock:
                        state["confirmed_started"] = True
                    started_ev.set()
                elif etype == "thread.started":
                    with state_lock:
                        if state["thread_started_at"] is None:
                            state["thread_started_at"] = time.monotonic()
                elif etype in ("error", "turn.failed"):
                    err_obj = ev.get("error")
                    err_msg = ""
                    if isinstance(err_obj, dict):
                        err_msg = str(err_obj.get("message") or err_obj)
                    else:
                        err_msg = str(ev.get("message") or err_obj or line)
                    with state_lock:
                        state["fatal_error"] = err_msg
                    started_ev.set()
        except Exception:
            pass

    def _read_stderr() -> None:
        if proc.stderr is None:
            return
        try:
            for raw_line in iter(proc.stderr.readline, b""):
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                with state_lock:
                    state["stderr_lines"].append(line)
                    if len(state["stderr_lines"]) > 120:
                        state["stderr_lines"] = state["stderr_lines"][-100:]
        except Exception:
            pass

    t_out = threading.Thread(target=_read_stdout, daemon=True, name="CodexCLIStdout")
    t_err = threading.Thread(target=_read_stderr, daemon=True, name="CodexCLIStderr")
    t_out.start()
    t_err.start()

    def _wait_bg() -> None:
        rc = proc.wait()
        t_out.join(timeout=2.0)
        t_err.join(timeout=2.0)
        for pipe in (proc.stdout, proc.stderr):
            if pipe is not None:
                try:
                    pipe.close()
                except Exception:
                    pass
        with state_lock:
            state["finished"] = True
            lmsg = str(state["last_message"] or "")
        if on_finish is not None:
            try:
                on_finish(rc, lmsg)
            except Exception:
                pass

    threading.Thread(target=_wait_bg, daemon=True, name="CodexCLIWaiter").start()

    deadline = time.monotonic() + max(5.0, float(startup_timeout))
    while time.monotonic() < deadline and not stop_event.is_set():
        with state_lock:
            fatal = str(state["fatal_error"])
            confirmed = bool(state["confirmed_started"])
            ts_at = state["thread_started_at"]
            lmsg = str(state["last_message"])
        if fatal:
            cls = classify_cli_error_text(fatal)
            return CodexCLIRunResult(cls, fatal[:240], process=None, thread_id=tid, last_message=lmsg)
        if confirmed:
            return CodexCLIRunResult(
                "started",
                f"Đã xác nhận Codex CLI bắt đầu lượt chạy mới trên thread {tid[:8]}.",
                process=proc,
                thread_id=tid,
                last_message=lmsg,
            )
        rc = proc.poll()
        if rc is not None:
            t_out.join(timeout=1.5)
            t_err.join(timeout=1.5)
            with state_lock:
                combined = "\n".join(state["stderr_lines"] + state["stdout_lines"][-20:])
                lmsg = str(state["last_message"])
            if rc == 0:
                return CodexCLIRunResult(
                    "completed",
                    f"Codex CLI đã hoàn tất lượt chạy trên thread {tid[:8]}.",
                    process=None,
                    thread_id=tid,
                    last_message=lmsg,
                )
            cls = classify_cli_error_text(combined)
            snippet = (combined.strip().splitlines()[-1] if combined.strip() else f"exit code {rc}")[:240]
            return CodexCLIRunResult(cls, snippet, process=None, thread_id=tid, last_message=lmsg)
        if ts_at is not None and (time.monotonic() - ts_at) >= 3.0:
            return CodexCLIRunResult(
                "started",
                f"Codex CLI đã gắn thread {tid[:8]} và đang chạy ổn định.",
                process=proc,
                thread_id=tid,
            )
        started_ev.wait(timeout=0.2)

    if proc.poll() is None and get_codex_latest_activity_epoch(config) > pre_activity:
        return CodexCLIRunResult(
            "started",
            f"Codex CLI đang chạy và đã cập nhật hoạt động thread {tid[:8]}.",
            process=proc,
            thread_id=tid,
        )
    if proc.poll() is None:
        try:
            proc.terminate()
        except Exception:
            pass
    with state_lock:
        combined = "\n".join(state["stderr_lines"] + state["stdout_lines"][-10:])
    cls = classify_cli_error_text(combined) if combined else "error"
    msg = combined.strip()[:240] if combined.strip() else "Quá thời gian chờ Codex CLI khởi động lượt chạy."
    return CodexCLIRunResult(cls, msg, process=None, thread_id=tid)


def save_failure_diagnostic_bundle(
    base_dir: Path,
    stage: str,
    attempt: int,
    reason: str,
    snap: ZoneSnapshot | None,
    bgr_img: np.ndarray | None,
    quota_summary: str,
    max_keep: int = 10,
) -> Path | None:
    """Save compact black-box text + optional PNG snapshot on repeated Bước A/C failures."""
    try:
        out_dir = base_dir / "debug_failures"
        out_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        safe_stage = re.sub(r"[^a-zA-Z0-9_-]", "_", stage or "err")
        stem = f"{ts}_{safe_stage}_try{attempt}"
        txt_path = out_dir / f"{stem}.txt"
        body = (
            f"Timestamp: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"Stage: {stage}\n"
            f"Attempt: {attempt}\n"
            f"Reason: {reason}\n"
            f"Quota: {quota_summary}\n"
            f"WindowRect: {snap.window_rect if snap else '—'}\n"
            f"CaptureSource: {snap.capture_source if snap else '—'}\n"
            f"\n--- BANNER TEXT ---\n{snap.banner_text if snap else '(None)'}\n"
            f"\n--- INPUT TEXT ---\n{snap.input_text if snap else '(None)'}\n"
            f"\n--- CHAT TEXT ---\n{snap.chat_text if snap else '(None)'}\n"
        )
        txt_path.write_text(body, encoding="utf-8")

        if bgr_img is not None and isinstance(bgr_img, np.ndarray) and bgr_img.size > 0 and bgr_img.ndim == 3:
            from PIL import Image

            rgb = bgr_img[:, :, ::-1]
            Image.fromarray(rgb).save(out_dir / f"{stem}.png")

        keep = max(1, int(max_keep))
        txt_files = sorted(out_dir.glob("*.txt"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old_txt in txt_files[keep:]:
            old_png = old_txt.with_suffix(".png")
            try:
                old_txt.unlink(missing_ok=True)
            except OSError:
                pass
            try:
                old_png.unlink(missing_ok=True)
            except OSError:
                pass
        return txt_path
    except Exception:
        return None


def check_windows_lock_screen_risk() -> tuple[bool, str]:
    """Check whether Windows screensaver lock is enabled for the current user."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop") as key:
            active_val = "0"
            secure_val = "0"
            try:
                active_val = str(winreg.QueryValueEx(key, "ScreenSaveActive")[0]).strip()
            except OSError:
                pass
            try:
                secure_val = str(winreg.QueryValueEx(key, "ScreenSaverIsSecure")[0]).strip()
            except OSError:
                pass
            if active_val == "1" and secure_val == "1":
                return False, "Đang bật trình bảo vệ màn hình có khóa (Lock Screen)."
            if active_val == "1":
                return True, "ScreenSaver đang bật nhưng không đặt mật khẩu khóa."
            return True, "ScreenSaver đang tắt (an toàn cho tự động hóa GUI)."
    except Exception as e:
        return False, f"Không đọc được cấu hình Lock Screen: {e}"


def run_preflight_check(config: dict[str, Any]) -> list[dict[str, str]]:
    """Run a 7-point unattended overnight readiness check."""
    checks: list[dict[str, str]] = []
    app_name = str(config.get("target_app") or "Codex")

    # 1. Codex processes
    proc_names, _, _, _ = resolve_target_config(config)
    procs = find_codex_processes(proc_names) if app_name.lower() == "codex" else []
    if app_name.lower() == "codex":
        if len(procs) == 1:
            checks.append({"name": "1. Tiến trình Codex", "level": "ok", "detail": f"1 phiên sạch (PID {procs[0]['pid']})."})
        elif len(procs) == 0:
            checks.append({"name": "1. Tiến trình Codex", "level": "warn", "detail": "Đang tắt (tool sẽ tự mở khi tới giờ)."})
        else:
            pids = ", ".join(str(p["pid"]) for p in procs)
            checks.append({"name": "1. Tiến trình Codex", "level": "warn", "detail": f"Có {len(procs)} tiến trình ({pids}) -> dễ trùng khóa."})
    else:
        win = find_codex_window(config, include_hidden=True)
        checks.append({
            "name": f"1. Cửa sổ {app_name}",
            "level": "ok" if win else "warn",
            "detail": f"Đã thấy '{win.title}'" if win else f"Chưa thấy cửa sổ {app_name}.",
        })

    # 2. Local telemetry
    qsnap = read_codex_local_quota(config)
    if qsnap is not None:
        r_str = qsnap.primary_resets_at.strftime("%H:%M:%S") if qsnap.primary_resets_at else "—"
        w_str = f" • Tuần {qsnap.secondary_remaining_percent:.0f}%" if qsnap.secondary_remaining_percent is not None else ""
        checks.append({
            "name": "2. Telemetry cục bộ",
            "level": "ok",
            "detail": f"5h còn {qsnap.primary_remaining_percent:.0f}% (hồi {r_str}){w_str}.",
        })
    else:
        checks.append({"name": "2. Telemetry cục bộ", "level": "warn", "detail": "Không đọc được ~/.codex (chỉ dựa vào OCR)."})

    # 3. Prompt
    prompt = str(config.get("resume_prompt") or "").strip()
    if not prompt:
        checks.append({"name": "3. Prompt tiếp tục", "level": "fail", "detail": "Prompt đang trống!"})
    elif len(prompt) > 400:
        checks.append({
            "name": "3. Prompt tiếp tục",
            "level": "ok",
            "detail": f"{len(prompt):,} ký tự (đã bật bảo vệ thẻ 'Văn bản đã dán.txt').".replace(",", "."),
        })
    else:
        checks.append({"name": "3. Prompt tiếp tục", "level": "ok", "detail": f"{len(prompt)} ký tự."})

    # 4. Target chat pinned (Watcher config OR Codex Desktop "Đã ghim")
    tchat = str(config.get("target_chat_name") or "").strip()
    ttid = str(config.get("target_thread_id") or "").strip()
    if tchat or ttid:
        if app_name.lower() == "codex":
            matched_thread = resolve_target_codex_thread(config)
            if matched_thread is not None:
                checks.append({
                    "name": "4. Đoạn chat mục tiêu",
                    "level": "ok",
                    "detail": f"Đã ghim trong Watcher: '{tchat or matched_thread['label']}' (Thread {matched_thread['id'][:8]}).",
                })
            else:
                override = str(config.get("codex_state_dir") or "").strip()
                codex_dir = Path(override) if override else (Path.home() / ".codex")
                pinned_ids = get_codex_pinned_thread_ids(codex_dir)
                live_pin = None
                if pinned_ids:
                    all_threads = list_recent_codex_threads(config, limit=30)
                    for pid in pinned_ids:
                        for th in all_threads:
                            if th["id"] == pid:
                                live_pin = th
                                break
                        if live_pin is not None:
                            break
                if live_pin is not None:
                    detail = (
                        f"Ghim cũ '{tchat or ttid[:8]}' không còn trong Codex "
                        f"(Codex đang ghim: '{live_pin['label']}'). Hãy gỡ ghim cũ để tự theo Codex."
                    )
                else:
                    detail = (
                        f"Ghim cũ '{tchat or ttid[:8]}' không còn tồn tại trong Codex. "
                        "Hãy gỡ ghim cũ ở tab Prompt để tự theo đoạn chat đang mở."
                    )
                checks.append({
                    "name": "4. Đoạn chat mục tiêu",
                    "level": "fail",
                    "detail": detail,
                    "action": "clear_stale_pin",
                })
        else:
            checks.append({
                "name": "4. Đoạn chat mục tiêu",
                "level": "ok",
                "detail": f"Đã ghim trong Watcher: '{tchat or ttid[:8]}'.",
            })
    elif app_name.lower() == "codex":
        override = str(config.get("codex_state_dir") or "").strip()
        codex_dir = Path(override) if override else (Path.home() / ".codex")
        pinned_ids = get_codex_pinned_thread_ids(codex_dir)
        pinned_thread = None
        if pinned_ids:
            all_threads = list_recent_codex_threads(config, limit=30)
            for pid in pinned_ids:
                for th in all_threads:
                    if th["id"] == pid:
                        pinned_thread = th
                        break
                if pinned_thread is not None:
                    break
        if pinned_thread is not None:
            checks.append({
                "name": "4. Đoạn chat mục tiêu",
                "level": "ok",
                "detail": f"Đã nhận đoạn chat 'Đã ghim' từ Codex: '{pinned_thread['label']}'.",
            })
        else:
            checks.append({
                "name": "4. Đoạn chat mục tiêu",
                "level": "warn",
                "detail": "Chưa ghim (hãy ghim trong Codex Desktop hoặc chọn ở tab Prompt).",
            })
    else:
        checks.append({
            "name": "4. Đoạn chat mục tiêu",
            "level": "warn",
            "detail": "Chưa ghim (sẽ gửi vào đoạn chat đang mở).",
        })

    # 5. Internet
    net_ok = check_internet_connection(timeout=2.5)
    checks.append({
        "name": "5. Kết nối Internet",
        "level": "ok" if net_ok else "fail",
        "detail": "Kết nối tốt tới OpenAI / DNS." if net_ok else "Không kết nối được Internet (TCP 443).",
    })

    # 6. Power & display savings
    parts: list[str] = []
    lvl = "ok"
    if config.get("allow_display_off_while_waiting", True) and config.get("force_display_off_in_countdown", True):
        parts.append("Ép tắt màn")
    elif config.get("allow_display_off_while_waiting", True):
        parts.append("Tắt màn mềm")
    else:
        parts.append("Giữ màn sáng")
    if config.get("eco_power_plan_in_countdown", True):
        parts.append("Power saver")
    if config.get("s3_sleep_wake_in_countdown", False):
        s3_ok, rtc_ok, s3_msg = check_s3_wake_capability()
        parts.append(f"S3 ({s3_msg})")
        if not (s3_ok and rtc_ok):
            lvl = "warn"
    t_act = str(config.get("timeout_power_action") or "none").lower()
    if t_act in ("sleep", "shutdown"):
        parts.append(f"TIMEOUT: {'Ngủ S3' if t_act == 'sleep' else 'Tắt máy'}")
    checks.append({"name": "6. Năng lượng & Màn hình", "level": lvl, "detail": " • ".join(parts)})

    # 7. Windows lock screen
    lock_ok, lock_msg = check_windows_lock_screen_risk()
    checks.append({
        "name": "7. Khóa màn hình Windows",
        "level": "ok" if lock_ok else "warn",
        "detail": lock_msg,
    })

    # 8. Zero-UI CLI (codex.exe exec resume)
    send_method = str(config.get("send_method") or "auto").strip().lower()
    if app_name.lower() != "codex":
        checks.append({
            "name": "8. Gửi trực tiếp CLI",
            "level": "ok",
            "detail": f"Ứng dụng {app_name} dùng chế độ GUI OCR.",
        })
    elif send_method == "gui_only":
        checks.append({
            "name": "8. Gửi trực tiếp CLI",
            "level": "warn",
            "detail": "Đang chọn 'Chỉ GUI' (không dùng codex.exe).",
        })
    else:
        cli_exe = discover_codex_cli_executable(config)
        thread = resolve_target_codex_thread(config)
        if not cli_exe:
            checks.append({
                "name": "8. Gửi trực tiếp CLI",
                "level": "fail" if send_method == "cli_only" else "warn",
                "detail": "Không tìm thấy codex.exe -> sẽ dùng dự phòng GUI.",
            })
        elif not thread:
            if tchat or ttid:
                detail = (
                    "Đoạn chat ghim cũ trong Watcher không còn trong Codex "
                    "-> không khớp được thread CLI (hãy gỡ ghim cũ ở mục 4)."
                )
            else:
                detail = "Thấy codex.exe nhưng chưa khớp thread mục tiêu."
            checks.append({
                "name": "8. Gửi trực tiếp CLI",
                "level": "warn",
                "detail": detail,
            })
        else:
            lock_note = "đang mở trên Desktop" if thread.get("is_locked") else "đã nhả khóa (chạy Zero-UI ngay!)"
            checks.append({
                "name": "8. Gửi trực tiếp CLI",
                "level": "ok",
                "detail": f"Chế độ '{send_method}' • Thread {thread['id'][:8]} ({lock_note}).",
            })
    return checks


def discover_codex_executable(config: dict[str, Any]) -> str | None:
    """Find Codex (or target app) executable/shortcut from config override or standard Windows paths."""
    override = str(config.get("codex_exe_path") or "").strip()
    if override and Path(override).exists():
        return override

    target_app = str(config.get("target_app") or "Codex").strip().lower()
    local_app = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
    desktop_dir = Path.home() / "Desktop"

    if target_app == "antigravity":
        candidates = [
            desktop_dir / "Antigravity.lnk",
            local_app / "Programs" / "Antigravity" / "Antigravity.exe",
        ]
        for cand in candidates:
            if cand.exists():
                return str(cand)
        return None

    if target_app in ("tùy chỉnh", "tuy chinh", "custom"):
        return None

    # Codex Desktop candidates — prefer native MSIX activation (single-instance context with Start Menu)
    candidates: list[str] = []
    lnk_cand = desktop_dir / "ChatGPT.lnk"
    if lnk_cand.exists():
        candidates.append(str(lnk_cand))

    winapps_root = Path(r"C:\Program Files\WindowsApps")
    winapps_exes: list[Path] = []
    if winapps_root.exists():
        try:
            for pkg_dir in sorted(winapps_root.glob("OpenAI.Codex_*"), reverse=True):
                parts = pkg_dir.name.split("_")
                if len(parts) >= 2:
                    suffix = parts[-1]
                    candidates.append(f"shell:AppsFolder\\OpenAI.Codex_{suffix}!App")
                winapps_exes.append(pkg_dir / "app" / "ChatGPT.exe")
        except Exception:
            pass

    candidates.append(str(local_app / "Microsoft" / "WindowsApps" / "chatgpt-desktop.exe"))
    candidates.extend(str(p) for p in winapps_exes)

    for cand in candidates:
        if cand.lower().startswith("shell:appsfolder\\"):
            return cand
        try:
            if Path(cand).exists():
                return cand
        except Exception:
            continue
    return None


def discover_codex_msix_launcher(config: dict[str, Any], exe_path_hint: str = "") -> str | None:
    """Return a single-instance MSIX AUMID or .lnk shortcut to wake a tray-hidden Codex window.

    Never returns raw chatgpt-desktop.exe or app\\ChatGPT.exe to avoid duplicate instances or
    bypassing Electron's native single-instance window restore handler.
    """
    hint = (exe_path_hint or "").strip()
    if hint and "openai.codex_" in hint.lower():
        for part in Path(hint).parts:
            if part.lower().startswith("openai.codex_"):
                parts = part.split("_")
                if len(parts) >= 2 and parts[-1]:
                    return f"shell:AppsFolder\\OpenAI.Codex_{parts[-1]}!App"

    desktop_lnk = Path.home() / "Desktop" / "ChatGPT.lnk"
    if desktop_lnk.exists():
        return str(desktop_lnk)

    appdata = Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming")))
    start_menu = appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    for name in ("ChatGPT.lnk", "Codex.lnk"):
        cand = start_menu / name
        if cand.exists():
            return str(cand)

    winapps_root = Path(r"C:\Program Files\WindowsApps")
    if winapps_root.exists():
        try:
            for pkg_dir in sorted(winapps_root.glob("OpenAI.Codex_*"), reverse=True):
                parts = pkg_dir.name.split("_")
                if len(parts) >= 2 and parts[-1]:
                    return f"shell:AppsFolder\\OpenAI.Codex_{parts[-1]}!App"
        except Exception:
            pass

    override = str(config.get("codex_exe_path") or "").strip()
    if override:
        ov_lower = override.lower()
        if ov_lower.startswith("shell:appsfolder\\"):
            return override
        if ov_lower.endswith(".lnk") and Path(override).exists():
            return override
    return None


def launch_executable(exe_path: str) -> None:
    """Launch target Windows executable, .lnk shortcut, or MSIX AppsFolder AUMID cleanly."""
    if exe_path.lower().startswith("shell:appsfolder\\"):
        subprocess.Popen(["explorer.exe", exe_path])
        return
    os.startfile(exe_path)


def get_current_desktop_name() -> str:
    """Read-only diagnostic helper returning the current thread's Windows desktop name."""
    try:
        hdesk = user32.GetThreadDesktop(kernel32.GetCurrentThreadId())
        if not hdesk:
            return "<unknown>"
        buf = ctypes.create_unicode_buffer(256)
        needed = wintypes.DWORD()
        ok = user32.GetUserObjectInformationW(
            hdesk, UOI_NAME, buf, ctypes.sizeof(buf), ctypes.byref(needed)
        )
        return buf.value if ok else "<unknown>"
    except Exception:
        return "<unknown>"


def find_codex_processes(process_names: list[str]) -> list[dict[str, Any]]:
    """Return running main Codex Desktop GUI process entries (excluding CLI daemons & services)."""
    target_names = {n.lower() for n in process_names}
    results: list[dict[str, Any]] = []
    for proc in psutil.process_iter(["pid", "name", "exe", "cmdline"]):
        try:
            name = (proc.info.get("name") or "").lower()
            exe = proc.info.get("exe") or ""
            exe_l = exe.lower()
            cmdline = " ".join(proc.info.get("cmdline") or [])
            cmd_l = cmdline.lower()

            if any(tok in name for tok in ("sandbox", "service", "crashpad", "node_repl")):
                continue
            if name == "codex.exe" and (
                "\\openai\\codex\\bin\\" in exe_l
                or "/openai/codex/bin/" in exe_l
                or any(
                    tok in cmd_l
                    for tok in ("app-server", "exec-server", "mcp-server", " --stdio", " exec ", " queue ")
                )
            ):
                continue

            if (name in target_names or ("openai.codex" in exe_l and name in ("chatgpt.exe", "codex.exe"))) and (
                "--type=" not in cmd_l
            ):
                results.append(
                    {
                        "pid": proc.info["pid"],
                        "name": proc.info.get("name") or "",
                        "exe": exe,
                        "cmdline": cmdline,
                    }
                )
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return results


def resolve_target_config(config: dict[str, Any]) -> tuple[list[str], list[str], list[str], str]:
    """Return (process_names, title_keywords, input_placeholders, custom_filter) for target_app."""
    app = str(config.get("target_app") or "Codex").strip().lower()
    if app == "antigravity":
        return (
            ["Antigravity.exe"],
            ["Antigravity"],
            ["Ask anything", "Message", "Chat", "Nhập tin nhắn"],
            "",
        )
    if app in ("tùy chỉnh", "tuy chinh", "custom"):
        custom = str(config.get("custom_window_title") or "").strip()
        return (
            [],
            [custom] if custom else [],
            list(config.get("input_placeholders") or DEFAULT_CONFIG["input_placeholders"]),
            custom.lower(),
        )
    return (
        list(config.get("process_names") or DEFAULT_CONFIG["process_names"]),
        list(config.get("window_title_keywords") or DEFAULT_CONFIG["window_title_keywords"]),
        list(config.get("input_placeholders") or DEFAULT_CONFIG["input_placeholders"]),
        "",
    )


def cleanup_duplicate_codex_instances(active_pid: int, config: dict[str, Any]) -> list[int]:
    """Close duplicate main Codex/ChatGPT processes that hold conflicting thread-writer-locks."""
    target_app = str(config.get("target_app") or "Codex").strip().lower()
    if target_app != "codex":
        return []
    proc_names = list(config.get("process_names") or DEFAULT_CONFIG["process_names"])
    procs = find_codex_processes(proc_names)
    pids = {int(p["pid"]) for p in procs}
    if len(pids) < 2 or int(active_pid) not in pids:
        return []

    active_tree: set[int] = {int(active_pid)}
    try:
        for ch in psutil.Process(int(active_pid)).children(recursive=True):
            active_tree.add(int(ch.pid))
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        pass

    killed: list[int] = []
    for pid in sorted(pids):
        if pid in active_tree:
            continue
        try:
            parent = psutil.Process(pid)
            children = parent.children(recursive=True)
            for ch in children:
                try:
                    ch.terminate()
                except Exception:
                    pass
            parent.terminate()
            psutil.wait_procs(children + [parent], timeout=2.5)
            killed.append(pid)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return killed


def find_codex_window(config: dict[str, Any], include_hidden: bool = False) -> WindowInfo | None:
    """Locate the target Desktop window (Codex, Antigravity, or Custom) on the current desktop."""
    own_pid = os.getpid()
    raw_proc_names, raw_title_kws, _, custom_filter = resolve_target_config(config)
    proc_names = {n.lower() for n in raw_proc_names}
    title_kws = [kw.lower() for kw in raw_title_kws if kw]
    target_app = str(config.get("target_app") or "Codex").strip().lower()
    candidates: list[tuple[int, WindowInfo]] = []

    EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def enum_cb(hwnd: int, _lparam: int) -> bool:
        is_vis = bool(user32.IsWindowVisible(hwnd))
        if not is_vis and not include_hidden:
            return True
        pid_val = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_val))
        pid = int(pid_val.value)
        if pid == own_pid:
            return True

        try:
            proc = psutil.Process(pid)
            pname = proc.name()
            exe_path = proc.exe()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            return True

        pname_lower = pname.lower()
        if pname_lower in EXCLUDED_TERMINAL_PROCESSES and not (
            target_app == "antigravity" and pname_lower == "antigravity.exe"
        ):
            return True

        tlen = user32.GetWindowTextLengthW(hwnd)
        title_buf = ctypes.create_unicode_buffer(tlen + 1)
        if tlen > 0:
            user32.GetWindowTextW(hwnd, title_buf, tlen + 1)
        title = title_buf.value.strip()

        cls_buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls_buf, 256)
        cls_name = cls_buf.value

        rect = RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        width = rect.right - rect.left
        height = rect.bottom - rect.top
        is_min = bool(user32.IsIconic(hwnd))
        title_lower = title.lower()
        if not is_vis:
            if cls_name != "Chrome_WidgetWin_1" or not (
                title_lower in ("chatgpt", "codex") or "codex" in title_lower
            ):
                return True
        elif not is_min and (width < 200 or height < 200):
            return True

        score = 0
        exe_lower = exe_path.lower()
        if title_lower == "skydive":
            return True
        if target_app in ("tùy chỉnh", "tuy chinh", "custom"):
            if not custom_filter:
                return True
            if custom_filter in title_lower or custom_filter in pname_lower:
                score += 90
            else:
                return True
        elif target_app == "antigravity":
            if pname_lower in proc_names or "antigravity" in title_lower:
                score += 95
            else:
                return True
        else:
            if "openai.codex" in exe_lower and pname_lower in proc_names:
                score += 100
            elif pname_lower in proc_names and any(kw in title_lower for kw in title_kws):
                score += 70
            elif "codex" in title_lower:
                score += 40
            else:
                return True

        if "codex" in title_lower or title_lower == "chatgpt":
            score += 20
        if is_vis:
            score += 15
        if not is_min:
            score += 5
        if width > 0 and height > 0:
            score += min(30, (width * height) // 50000)

        candidates.append(
            (
                score,
                WindowInfo(
                    hwnd=hwnd,
                    pid=pid,
                    process_name=pname,
                    exe_path=exe_path,
                    title=title,
                    class_name=cls_name,
                    rect=(rect.left, rect.top, rect.right, rect.bottom),
                    is_minimized=is_min,
                ),
            )
        )
        return True

    user32.EnumWindows(EnumProc(enum_cb), 0)
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1]


find_target_window = find_codex_window


def activate_window(hwnd: int) -> bool:
    """Restore (only if minimized) and safely bring a visible target window to foreground."""
    if not hwnd or not user32.IsWindow(hwnd):
        return False
    if not user32.IsWindowVisible(hwnd):
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
        time.sleep(0.25)

    fg_hwnd = int(user32.GetForegroundWindow())
    if fg_hwnd != int(hwnd):
        cur_tid = int(kernel32.GetCurrentThreadId())
        fg_tid = int(user32.GetWindowThreadProcessId(fg_hwnd, None)) if fg_hwnd else 0
        target_tid = int(user32.GetWindowThreadProcessId(hwnd, None))
        attached_fg = False
        attached_target = False
        try:
            if fg_tid and fg_tid != cur_tid:
                try:
                    attached_fg = bool(
                        user32.AttachThreadInput(
                            wintypes.DWORD(cur_tid), wintypes.DWORD(fg_tid), wintypes.BOOL(True)
                        )
                    )
                except Exception:
                    attached_fg = False
            if target_tid and target_tid != cur_tid and target_tid != fg_tid:
                try:
                    attached_target = bool(
                        user32.AttachThreadInput(
                            wintypes.DWORD(cur_tid), wintypes.DWORD(target_tid), wintypes.BOOL(True)
                        )
                    )
                except Exception:
                    attached_target = False
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
        finally:
            if attached_target:
                try:
                    user32.AttachThreadInput(
                        wintypes.DWORD(cur_tid), wintypes.DWORD(target_tid), wintypes.BOOL(False)
                    )
                except Exception:
                    pass
            if attached_fg:
                try:
                    user32.AttachThreadInput(
                        wintypes.DWORD(cur_tid), wintypes.DWORD(fg_tid), wintypes.BOOL(False)
                    )
                except Exception:
                    pass

        if int(user32.GetForegroundWindow()) != int(hwnd):
            user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE)
            time.sleep(0.05)
            user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE)
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)

    time.sleep(0.35)
    return True


def paste_and_submit(prompt: str, expected_hwnd: int | None = None) -> bool:
    """Paste UTF-8 text into focused input (verifying foreground HWND first) and press Enter."""
    if expected_hwnd is not None:
        fg = int(user32.GetForegroundWindow())
        if fg != int(expected_hwnd):
            activate_window(expected_hwnd)
            fg = int(user32.GetForegroundWindow())
            if fg != int(expected_hwnd):
                return False

    prev_clip: str | None = None
    try:
        prev_clip = pyperclip.paste()
    except Exception:
        prev_clip = None

    try:
        pyperclip.copy(prompt)
        time.sleep(0.10)
        pyautogui.hotkey("ctrl", "a")
        time.sleep(0.08)
        pyautogui.hotkey("ctrl", "v")
        time.sleep(1.25 if len(prompt) > 400 else 0.35)
        pyautogui.press("enter")
        time.sleep(0.55)
        return True
    finally:
        if prev_clip is not None:
            try:
                pyperclip.copy(prev_clip)
            except Exception:
                pass


def _is_label_match(norm_candidate: str, norm_labels: list[str]) -> bool:
    if not norm_candidate or len(norm_candidate) > 40:
        return False
    cand_c = re.sub(r"\s+", "", norm_candidate)
    if cand_c in ("datlaimucsudung", "resetusage"):
        return False
    for lbl in norm_labels:
        if norm_candidate == lbl or norm_candidate.startswith(lbl + " "):
            return True
        lbl_c = re.sub(r"\s+", "", lbl)
        if cand_c == lbl_c:
            return True
        if (
            len(lbl_c) >= 5
            and len(cand_c) <= 18
            and abs(len(cand_c) - len(lbl_c)) <= 2
            and difflib.SequenceMatcher(None, cand_c, lbl_c).ratio() >= 0.75
        ):
            return True
    return False


def match_chat_name_score(box: OCRBox, target_chat_name: str) -> float:
    """Return similarity score [0..1] between an OCRBox and target_chat_name."""
    norm_t = normalize_text(target_chat_name)
    comp_t = compact_text(target_chat_name)
    if not norm_t or not box.norm_text:
        return 0.0
    if norm_t in box.norm_text:
        return 1.0
    # Truncated sidebar title (e.g., "Lam Game Tien...")
    clean_box_n = box.norm_text.rstrip(".… ").strip()
    if len(clean_box_n) >= 6 and clean_box_n in norm_t:
        return 0.96
    clean_box_c = re.sub(r"[^a-z0-9]", "", box.compact_text)
    clean_t_c = re.sub(r"[^a-z0-9]", "", comp_t)
    if clean_t_c and clean_t_c in clean_box_c:
        return 0.95
    if len(clean_box_c) >= 6 and clean_box_c in clean_t_c:
        return 0.93

    t_tokens = [tok for tok in norm_t.split() if len(tok) >= 2]
    b_tokens = [tok for tok in clean_box_n.split() if len(tok) >= 2]
    token_ratio = 0.0
    if t_tokens and b_tokens:
        overlap = sum(1 for tok in t_tokens if any(tok in bt or bt in tok for bt in b_tokens))
        token_ratio = overlap / len(t_tokens)

    seq_ratio = difflib.SequenceMatcher(None, clean_box_c, clean_t_c).ratio() if (clean_box_c and clean_t_c) else 0.0
    best = max(token_ratio, seq_ratio)
    return best if best >= 0.72 else 0.0


def is_quota_locked(banner_text: str, config: dict[str, Any]) -> tuple[bool, str]:
    """Check if the lower floating-banner zone currently shows an active quota lock or reset card."""
    if not banner_text:
        return False, ""
    filtered = _filter_reset_completed_lines(banner_text)
    if not filtered.strip():
        return False, ""
    notice = parse_quota_notice(filtered, config, resume_prompt=None)
    if notice:
        return True, f"{notice.matched_keyword} ({notice.raw_time_str or 'chưa rõ giờ'})"

    norm = normalize_text(filtered)
    comp = compact_text(filtered)
    lock_kws = config.get("lock_indicator_keywords") or DEFAULT_CONFIG["lock_indicator_keywords"]
    for kw in lock_kws:
        nk = normalize_text(kw)
        ck = compact_text(kw)
        if nk and nk in norm:
            return True, kw
        if ck and len(ck) >= 7 and ck in comp:
            return True, kw
    return False, ""


def _unique_significant_words(words: list[str], min_len: int = 4) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for w in words:
        clean = re.sub(r"[^a-z0-9]", "", w)
        if len(clean) >= min_len and clean not in seen:
            seen.add(clean)
            out.append(clean)
    return out


def is_prompt_still_in_input(input_text: str, prompt: str, placeholders: list[str]) -> bool:
    """Return True if input box still contains prompt text or a Codex pasted-text attachment pill."""
    if not input_text or not input_text.strip():
        return False
    norm_in = normalize_text(input_text)
    comp_in = compact_text(input_text)

    # Check Codex attachment pill (e.g. "Văn bản đã dán.txt") BEFORE placeholder check,
    # because the placeholder stays visible underneath an unsubmitted attachment pill.
    if any(m in norm_in or m.replace(" ", "") in comp_in for m in ATTACHMENT_PILL_MARKERS):
        return True
    if ".txt" in norm_in and ("dan" in norm_in or "pasted" in norm_in):
        return True

    norm_prompt = normalize_text(prompt)
    comp_prompt = compact_text(prompt)

    if len(comp_prompt) >= 12 and (comp_prompt[:14] in comp_in or comp_prompt[-16:] in comp_in):
        return True

    raw_words = norm_prompt.split()
    tokens_2 = [t for t in raw_words if len(t) >= 2]
    if len(raw_words) <= 60:
        matched_tokens = sum(1 for t in tokens_2 if t in norm_in)
        if len(tokens_2) >= 3 and matched_tokens >= max(3, int(len(tokens_2) * 0.4)):
            return True
    else:
        edge_words = _unique_significant_words(raw_words[:30] + raw_words[-30:], min_len=4)
        matched_edge = sum(1 for w in edge_words if w in norm_in)
        if len(edge_words) >= 4 and matched_edge >= 3:
            return True

    for ph in placeholders:
        nph = normalize_text(ph)
        cph = compact_text(ph)
        if nph and nph in norm_in:
            return False
        if cph and len(cph) >= 6 and (cph in comp_in or difflib.SequenceMatcher(None, comp_in, cph).ratio() >= 0.78):
            return False
    return False


def evaluate_send_verification(
    pre: ZoneSnapshot,
    post: ZoneSnapshot,
    prompt: str,
    config: dict[str, Any],
) -> VerifyResult:
    """Verify Step C: input cleared + no new quota banner + visible chat/processing change."""
    _, _, placeholders, _ = resolve_target_config(config)
    input_cleared = not is_prompt_still_in_input(post.input_text, prompt, placeholders)
    pre_locked, pre_lock_reason = is_quota_locked(pre.banner_text, config)
    locked, lock_reason = is_quota_locked(post.banner_text, config)

    pre_chat_n = normalize_text(pre.chat_text)
    post_chat_n = normalize_text(post.chat_text)
    norm_prompt_words = normalize_text(prompt).split()
    if len(norm_prompt_words) <= 60:
        prompt_tokens = [t for t in norm_prompt_words if len(t) >= 3]
        prompt_in_chat = len(prompt_tokens) >= 3 and sum(1 for t in prompt_tokens if t in post_chat_n) >= max(
            3, int(len(prompt_tokens) * 0.45)
        )
    else:
        edge_sig = _unique_significant_words(norm_prompt_words[:35] + norm_prompt_words[-35:], min_len=4)
        prompt_in_chat = len(edge_sig) >= 4 and sum(1 for w in edge_sig if w in post_chat_n) >= 4

    processing_markers = (
        "dang suy nghi",
        "thinking",
        "generating",
        "dung lai",
        "stop",
        "dang xu ly",
        "tam dung",
        "working",
    )
    processing_started = any(m in post_chat_n and m not in pre_chat_n for m in processing_markers)
    text_diff = (
        bool(post_chat_n)
        and difflib.SequenceMatcher(None, pre_chat_n, post_chat_n).ratio() < 0.95
    )

    thumb_diff = 0.0
    if pre.chat_thumb.size > 0 and pre.chat_thumb.shape == post.chat_thumb.shape:
        thumb_diff = float(np.mean(np.abs(post.chat_thumb.astype(np.float32) - pre.chat_thumb.astype(np.float32))))

    chat_changed = prompt_in_chat or processing_started or text_diff or (thumb_diff > 2.0)
    stale_same_lock = (
        locked
        and pre_locked
        and normalize_text(lock_reason) == normalize_text(pre_lock_reason)
        and not has_future_ocr_reset(post.banner_text, config)
        and input_cleared
        and chat_changed
    )
    no_new_quota = (not locked) or stale_same_lock
    verified = input_cleared and no_new_quota and chat_changed

    reasons: list[str] = []
    if not input_cleared:
        reasons.append("ô nhập liệu vẫn còn prompt")
    if not no_new_quota:
        reasons.append(f"vẫn còn/xuất hiện lại thẻ quota ({lock_reason})")
    if not chat_changed:
        reasons.append(f"vùng chat chưa thấy thay đổi (diff={thumb_diff:.2f})")
    detail = "Xác nhận gửi thành công!" if verified else "; ".join(reasons)
    return VerifyResult(
        verified=verified,
        input_cleared=input_cleared,
        no_new_quota=no_new_quota,
        chat_changed=chat_changed,
        detail=detail,
        lock_reason=lock_reason,
    )


class BaseBackend:
    name: str = "base"

    def __init__(self, config: dict[str, Any], logger: logging.Logger) -> None:
        self.config = config
        self.logger = logger

    def probe(self) -> tuple[bool, str]:
        raise NotImplementedError

    def read_text(self) -> str:
        raise NotImplementedError

    def click_retry_button(self, labels: list[str]) -> str | None:
        raise NotImplementedError

    def send_prompt(self, prompt: str, placeholders: list[str]) -> bool:
        raise NotImplementedError

    def close(self) -> None:
        pass


class UIABackend(BaseBackend):
    name = "uia"

    def __init__(self, config: dict[str, Any], logger: logging.Logger) -> None:
        super().__init__(config, logger)
        self.win: WindowInfo | None = None

    def _walk_controls(
        self,
        root_ctrl: Any,
        max_depth: int | None = None,
        max_nodes: int = 12000,
        budget_s: float = 8.0,
        collect_details: bool = False,
    ):
        deadline = time.monotonic() + budget_s
        stack: list[tuple[Any, int]] = [(root_ctrl, 0)]
        texts: list[str] = []
        seen_texts: set[str] = set()
        details: list[tuple[int, str, str]] = []
        buttons: list[tuple[int, str, Any, tuple[int, int, int, int]]] = []
        edits: list[tuple[int, str, Any, tuple[int, int, int, int]]] = []
        has_doc_or_edit = False
        nodes = 0

        while stack and nodes < max_nodes and time.monotonic() < deadline:
            ctrl, depth = stack.pop()
            nodes += 1
            try:
                ctype = ctrl.ControlTypeName
                name = (ctrl.Name or "").strip()
            except Exception:
                continue

            if ctype in ("DocumentControl", "EditControl"):
                has_doc_or_edit = True

            val_text = ""
            try:
                if ctype in ("EditControl", "TextControl", "DocumentControl"):
                    vp = ctrl.GetValuePattern()
                    if vp:
                        val_text = (vp.Value or "").strip()
            except Exception:
                pass

            legacy_texts: list[str] = []
            try:
                lp = ctrl.GetLegacyIAccessiblePattern()
                if lp:
                    for attr in (lp.Name, lp.Value, lp.Description):
                        if attr and str(attr).strip():
                            legacy_texts.append(str(attr).strip())
            except Exception:
                pass

            doc_text = ""
            if ctype in ("DocumentControl", "TextControl", "EditControl"):
                try:
                    tp = ctrl.GetTextPattern()
                    if tp and tp.DocumentRange:
                        raw_doc = (tp.DocumentRange.GetText(50000) or "").strip()
                        if raw_doc:
                            doc_text = raw_doc
                except Exception:
                    pass

            for candidate in [name, val_text, doc_text, *legacy_texts]:
                if candidate and candidate not in seen_texts:
                    seen_texts.add(candidate)
                    texts.append(candidate)
                    if collect_details:
                        details.append((depth, ctype, candidate))

            try:
                rect = ctrl.BoundingRectangle
                box = (rect.left, rect.top, rect.right, rect.bottom)
                w = rect.right - rect.left
                h = rect.bottom - rect.top
                is_enabled = bool(ctrl.IsEnabled)
                is_offscreen = bool(ctrl.IsOffscreen)
            except Exception:
                box = (0, 0, 0, 0)
                w = h = 0
                is_enabled = False
                is_offscreen = True

            if is_enabled and not is_offscreen and w > 8 and h > 8:
                if ctype in ("ButtonControl", "HyperlinkControl") and name:
                    buttons.append((box[1], name, ctrl, box))
                elif ctype in ("EditControl", "DocumentControl"):
                    edits.append((box[1], f"{name} {val_text}".strip(), ctrl, box))

            if max_depth is None or depth < max_depth:
                try:
                    children = ctrl.GetChildren()
                    for child in reversed(children):
                        stack.append((child, depth + 1))
                except Exception:
                    continue

        if collect_details:
            return texts, buttons, edits, has_doc_or_edit, details
        return texts, buttons, edits, has_doc_or_edit

    def _scan_window(self, max_depth: int | None = None, max_nodes: int = 12000, budget_s: float = 8.0):
        import uiautomation as auto

        self.win = find_codex_window(self.config)
        if not self.win:
            return None
        root = auto.ControlFromHandle(self.win.hwnd)
        return self._walk_controls(root, max_depth=max_depth, max_nodes=max_nodes, budget_s=budget_s)

    def dump_all_text(self) -> tuple[WindowInfo | None, list[tuple[int, str, str]], str]:
        """Deep unlimited-depth UIA walk for diagnostics."""
        import uiautomation as auto

        self.win = find_codex_window(self.config)
        if not self.win:
            return None, [], ""
        root = auto.ControlFromHandle(self.win.hwnd)
        texts, _, _, _, details = self._walk_controls(
            root, max_depth=None, max_nodes=20000, budget_s=10.0, collect_details=True
        )
        return self.win, details, "\n".join(texts)

    def probe(self) -> tuple[bool, str]:
        try:
            import uiautomation as _  # noqa: F401
        except Exception as e:
            return False, f"Không import được uiautomation: {e}"

        self.win = find_codex_window(self.config)
        if not self.win:
            return False, "Không tìm thấy cửa sổ Codex Desktop trên desktop hiện tại."

        res = self._scan_window()
        if not res:
            return False, "Không mở được UIA tree của cửa sổ Codex."
        texts, _, _, _ = res
        if len(texts) <= 4:
            time.sleep(0.8)
            res = self._scan_window()
            if res:
                texts, _, _, _ = res

        non_title = [
            t
            for t in texts
            if t != self.win.title
            and normalize_text(t)
            not in {"minimize", "maximize", "restore", "close", "system", "thu nho", "phong to", "dong"}
        ]
        total_chars = sum(len(t) for t in non_title)
        if texts:
            return True, f"Đọc được {len(non_title)} phần tử UIA ({total_chars} ký tự nội dung)."
        return False, "UI Automation không đọc được phần tử text nào từ cửa sổ Codex."

    def read_text(self) -> str:
        res = self._scan_window()
        if not res:
            return ""
        texts, _, _, _ = res
        return "\n".join(texts)

    def click_retry_button(self, labels: list[str]) -> str | None:
        norm_labels = [normalize_text(l) for l in labels if normalize_text(l)]
        res = self._scan_window()
        if not res or not self.win:
            return None
        _, buttons, _, _ = res
        matched = [b for b in buttons if _is_label_match(normalize_text(b[1]), norm_labels)]
        if not matched:
            return None

        # Bottom-most matching button in conversation.
        _, label, ctrl, box = max(matched, key=lambda item: item[0])
        activate_window(self.win.hwnd)
        try:
            ip = ctrl.GetInvokePattern()
            if ip:
                ip.Invoke()
                return label
        except Exception:
            pass
        cx = (box[0] + box[2]) // 2
        cy = (box[1] + box[3]) // 2
        pyautogui.click(cx, cy)
        return label

    def send_prompt(self, prompt: str, placeholders: list[str]) -> bool:
        self.win = find_codex_window(self.config)
        if not self.win:
            return False
        activate_window(self.win.hwnd)
        res = self._scan_window()
        if not res:
            return False
        _, _, edits, _ = res
        norm_phs = [normalize_text(p) for p in placeholders if normalize_text(p)]

        target = None
        for top, label, ctrl, box in edits:
            nl = normalize_text(label)
            if any(ph in nl for ph in norm_phs):
                if target is None or top > target[0]:
                    target = (top, label, ctrl, box)

        if target is None and edits:
            win_top = self.win.rect[1]
            win_bot = self.win.rect[3]
            threshold_y = win_top + int((win_bot - win_top) * 0.6)
            wide_bottom = [e for e in edits if e[0] >= threshold_y and (e[3][2] - e[3][0]) >= 150]
            if wide_bottom:
                target = max(wide_bottom, key=lambda item: item[0])
            else:
                target = max(edits, key=lambda item: item[0])

        if target is None:
            return False

        _, _, _, box = target
        cx = (box[0] + box[2]) // 2
        cy = (box[1] + box[3]) // 2
        pyautogui.click(cx, cy)
        time.sleep(0.2)
        paste_and_submit(prompt)
        return True


class CDPBackend(BaseBackend):
    name = "cdp"

    def __init__(self, config: dict[str, Any], logger: logging.Logger) -> None:
        super().__init__(config, logger)
        self.cdp_url = str(config.get("cdp_url", "http://127.0.0.1:9222")).rstrip("/")
        self._pw = None
        self._browser = None
        self._page = None

    def _http_probe(self) -> tuple[bool, str]:
        url = f"{self.cdp_url}/json/version"
        try:
            with urllib.request.urlopen(url, timeout=1.5) as resp:
                if resp.status == 200:
                    return True, "CDP endpoint phản hồi 200."
                return False, f"CDP HTTP status {resp.status}"
        except Exception as e:
            return False, f"Không kết nối được {url} ({e})"

    def _ensure_page(self):
        from playwright.sync_api import sync_playwright

        if self._page is not None:
            try:
                _ = self._page.url
                return self._page
            except Exception:
                self.close()

        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.connect_over_cdp(self.cdp_url)
        best_page = None
        best_len = -1
        for ctx in self._browser.contexts:
            for page in ctx.pages:
                if page.url.startswith("devtools://"):
                    continue
                try:
                    txt_len = page.evaluate("() => (document.body && document.body.innerText || '').length")
                except Exception:
                    txt_len = 0
                if txt_len > best_len:
                    best_len = txt_len
                    best_page = page
        self._page = best_page
        return self._page

    def probe(self) -> tuple[bool, str]:
        ok, msg = self._http_probe()
        if not ok:
            return False, msg
        try:
            page = self._ensure_page()
            if not page:
                self.close()
                return False, "CDP mở nhưng chưa có page nội dung nào."
            text = self.read_text()
            return True, f"Kết nối Playwright CDP thành công ({len(text)} ký tự)."
        except Exception as e:
            self.close()
            return False, f"Lỗi Playwright CDP: {e}"

    def read_text(self) -> str:
        page = self._ensure_page()
        if not page:
            return ""
        return str(page.evaluate("() => (document.body ? document.body.innerText : '')") or "")

    def click_retry_button(self, labels: list[str]) -> str | None:
        page = self._ensure_page()
        if not page:
            return None
        win = find_codex_window(self.config)
        if win:
            activate_window(win.hwnd)

        norm_labels = [normalize_text(l) for l in labels if normalize_text(l)]
        js = """
        (normLabels) => {
            const norm = (s) => (s || '').replace(/[đĐ]/g, 'd').normalize('NFD').replace(/[\\u0300-\\u036f]/g, '').toLowerCase().replace(/\\s+/g, ' ').trim();
            const els = Array.from(document.querySelectorAll('button, [role="button"], a'));
            let best = null;
            let bestTop = -1;
            for (const el of els) {
                if (el.disabled || el.getAttribute('aria-disabled') === 'true') continue;
                const r = el.getBoundingClientRect();
                if (r.width < 8 || r.height < 8) continue;
                const style = window.getComputedStyle(el);
                if (style.display === 'none' || style.visibility === 'hidden') continue;
                const txt = (el.innerText || el.getAttribute('aria-label') || '').trim();
                const nt = norm(txt);
                if (!nt || nt.length > 40) continue;
                if (normLabels.some(l => nt === l || nt.startsWith(l + ' '))) {
                    if (r.top >= bestTop) {
                        bestTop = r.top;
                        best = { el, txt };
                    }
                }
            }
            if (!best) return null;
            best.el.click();
            return best.txt;
        }
        """
        return page.evaluate(js, norm_labels)

    def send_prompt(self, prompt: str, placeholders: list[str]) -> bool:
        page = self._ensure_page()
        if not page:
            return False
        win = find_codex_window(self.config)
        if win:
            activate_window(win.hwnd)

        norm_phs = [normalize_text(p) for p in placeholders if normalize_text(p)]
        js = """
        (normPhs) => {
            const norm = (s) => (s || '').replace(/[đĐ]/g, 'd').normalize('NFD').replace(/[\\u0300-\\u036f]/g, '').toLowerCase().replace(/\\s+/g, ' ').trim();
            const els = Array.from(document.querySelectorAll('textarea, [contenteditable="true"], [role="textbox"]'));
            let matched = null;
            let matchedTop = -1;
            let fallback = null;
            let fallbackTop = -1;
            for (const el of els) {
                const r = el.getBoundingClientRect();
                if (r.width < 50 || r.height < 16) continue;
                const style = window.getComputedStyle(el);
                if (style.display === 'none' || style.visibility === 'hidden') continue;
                const meta = norm([el.getAttribute('placeholder'), el.getAttribute('aria-label'), el.dataset.placeholder, el.innerText].filter(Boolean).join(' '));
                if (normPhs.some(p => meta.includes(p)) && r.top >= matchedTop) {
                    matchedTop = r.top;
                    matched = el;
                }
                if (r.top >= fallbackTop) {
                    fallbackTop = r.top;
                    fallback = el;
                }
            }
            const target = matched || fallback;
            if (!target) return null;
            target.focus();
            const r = target.getBoundingClientRect();
            return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
        }
        """
        coords = page.evaluate(js, norm_phs)
        if not coords:
            return False
        page.mouse.click(coords["x"], coords["y"])
        page.keyboard.press("Control+A")
        page.keyboard.press("Backspace")
        page.keyboard.insert_text(prompt)
        time.sleep(0.25)
        page.keyboard.press("Enter")
        return True

    def close(self) -> None:
        try:
            if self._browser is not None:
                self._browser.close()
        except Exception:
            pass
        try:
            if self._pw is not None:
                self._pw.stop()
        except Exception:
            pass
        self._page = None
        self._browser = None
        self._pw = None


class OCRBackend(BaseBackend):
    name = "ocr"

    def __init__(self, config: dict[str, Any], logger: logging.Logger) -> None:
        super().__init__(config, logger)
        self._ocr = None
        self.last_boxes: list[OCRBox] = []
        self.last_capture_source: str = ""

    def _get_ocr(self):
        if self._ocr is None:
            from rapidocr_onnxruntime import RapidOCR

            self._ocr = RapidOCR()
        return self._ocr

    def extract_text_from_image(
        self,
        bgr_image: np.ndarray,
        origin_x: int = 0,
        origin_y: int = 0,
    ) -> tuple[str, list[OCRBox]]:
        """Run RapidOCR on an image array and return joined text + screen-mapped boxes."""
        ocr = self._get_ocr()
        result, _ = ocr(bgr_image)
        boxes: list[OCRBox] = []
        lines: list[str] = []
        if result:
            for item in result:
                poly, text, score = item[0], str(item[1]).strip(), float(item[2])
                if not text:
                    continue
                xs = [float(p[0]) for p in poly]
                ys = [float(p[1]) for p in poly]
                cx = origin_x + int(sum(xs) / len(xs))
                cy = origin_y + int(sum(ys) / len(ys))
                top_y = origin_y + int(min(ys))
                boxes.append(
                    OCRBox(
                        text=text,
                        norm_text=normalize_text(text),
                        compact_text=compact_text(text),
                        score=score,
                        cx_screen=cx,
                        cy_screen=cy,
                        top_screen=top_y,
                    )
                )
                lines.append(text)
        boxes.sort(key=lambda b: (b.top_screen, b.cx_screen))
        self.last_boxes = boxes
        return "\n".join(lines), boxes

    def _capture_window_printwindow(self, win: WindowInfo) -> tuple[np.ndarray, int, int] | None:
        """Capture window offscreen via Win32 PrintWindow(PW_RENDERFULLCONTENT) to avoid occlusion."""
        width = win.rect[2] - win.rect[0]
        height = win.rect[3] - win.rect[1]
        if width <= 0 or height <= 0:
            return None

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD),
                ("biWidth", wintypes.LONG),
                ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD),
            ]

        class BITMAPINFO(ctypes.Structure):
            _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]

        gdi32 = ctypes.windll.gdi32
        wnd_dc = user32.GetWindowDC(win.hwnd)
        if not wnd_dc:
            return None
        mem_dc = gdi32.CreateCompatibleDC(wnd_dc)
        bmp = gdi32.CreateCompatibleBitmap(wnd_dc, width, height)
        old_bmp = gdi32.SelectObject(mem_dc, bmp) if (mem_dc and bmp) else None
        try:
            if not mem_dc or not bmp:
                return None
            ok = user32.PrintWindow(win.hwnd, mem_dc, 2)
            if not ok:
                return None
            bmi = BITMAPINFO()
            bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
            bmi.bmiHeader.biWidth = width
            bmi.bmiHeader.biHeight = -height
            bmi.bmiHeader.biPlanes = 1
            bmi.bmiHeader.biBitCount = 32
            bmi.bmiHeader.biCompression = 0
            buf = ctypes.create_string_buffer(width * height * 4)
            rows = gdi32.GetDIBits(mem_dc, bmp, 0, height, buf, ctypes.byref(bmi), 0)
            if rows != height:
                return None
            arr = np.frombuffer(buf, dtype=np.uint8).reshape((height, width, 4))[:, :, :3].copy()
            if arr.size == 0 or float(arr.std()) <= 3.0:
                return None
            return arr, win.rect[0], win.rect[1]
        except Exception:
            return None
        finally:
            if mem_dc and old_bmp:
                gdi32.SelectObject(mem_dc, old_bmp)
            if bmp:
                gdi32.DeleteObject(bmp)
            if mem_dc:
                gdi32.DeleteDC(mem_dc)
            user32.ReleaseDC(win.hwnd, wnd_dc)

    def _capture_mss_bgr(self, win: WindowInfo) -> tuple[np.ndarray, int, int]:
        with mss.mss() as sct:
            virt = sct.monitors[0]
            v_left, v_top = virt["left"], virt["top"]
            v_right = v_left + virt["width"]
            v_bottom = v_top + virt["height"]

            left = max(v_left, win.rect[0])
            top = max(v_top, win.rect[1])
            right = min(v_right, win.rect[2])
            bottom = min(v_bottom, win.rect[3])
            width = max(1, right - left)
            height = max(1, bottom - top)

            shot = sct.grab({"left": left, "top": top, "width": width, "height": height})
            arr = np.array(shot)[:, :, :3]
            return arr, left, top

    def _main_pane_left_x(self, width: int) -> int:
        if width >= 1000 and str(self.config.get("target_app") or "Codex").strip().lower() == "codex":
            return int(width * 0.20)
        return 0

    def scan_banner_zone(
        self,
        full_bgr: np.ndarray,
        origin_x: int = 0,
        origin_y: int = 0,
    ) -> tuple[str, list[OCRBox]]:
        """Scan ONLY the lower main-pane floating-banner + input zone (excluding left sidebar)."""
        h, w = full_bgr.shape[:2]
        x0 = self._main_pane_left_x(w)
        banner_ratio = min(0.8, max(0.25, float(self.config.get("ocr_banner_zone_ratio", 0.52))))
        split_y = int(h * (1.0 - banner_ratio))
        if split_y <= 20 or (h - split_y) < 40:
            return self.extract_text_from_image(full_bgr[:, x0:, :], origin_x=origin_x + x0, origin_y=origin_y)
        banner_bgr = full_bgr[split_y:, x0:, :]
        return self.extract_text_from_image(banner_bgr, origin_x=origin_x + x0, origin_y=origin_y + split_y)

    def scan_image_regions(
        self,
        full_bgr: np.ndarray,
        origin_x: int = 0,
        origin_y: int = 0,
    ) -> tuple[str, list[OCRBox]]:
        """Scan floating-banner bottom region first; ignore upper history when ocr_banner_only_for_quota=True."""
        if self.config.get("ocr_banner_only_for_quota", True):
            banner_text, banner_boxes = self.scan_banner_zone(full_bgr, origin_x=origin_x, origin_y=origin_y)
            self.last_boxes = banner_boxes
            return banner_text, banner_boxes

        h = full_bgr.shape[0]
        bottom_ratio = min(0.9, max(0.25, float(self.config.get("ocr_scan_bottom_ratio", 0.55))))
        split_y = int(h * (1.0 - bottom_ratio))
        if split_y <= 20 or (h - split_y) < 40:
            return self.extract_text_from_image(full_bgr, origin_x=origin_x, origin_y=origin_y)

        bottom_bgr = full_bgr[split_y:, :, :]
        bottom_text, bottom_boxes = self.extract_text_from_image(
            bottom_bgr, origin_x=origin_x, origin_y=origin_y + split_y
        )
        notice = parse_quota_notice(
            bottom_text, self.config, resume_prompt=self.config.get("resume_prompt")
        )
        if notice:
            self.last_boxes = bottom_boxes
            return bottom_text, bottom_boxes

        top_bgr = full_bgr[:split_y, :, :]
        _, top_boxes = self.extract_text_from_image(top_bgr, origin_x=origin_x, origin_y=origin_y)
        combined = sorted(top_boxes + bottom_boxes, key=lambda b: (b.top_screen, b.cx_screen))
        self.last_boxes = combined
        return "\n".join(b.text for b in combined), combined

    @staticmethod
    def _make_thumb(bgr: np.ndarray) -> np.ndarray:
        if bgr.size == 0:
            return np.zeros((96, 160), dtype=np.uint8)
        from PIL import Image

        gray = np.mean(bgr, axis=2).astype(np.uint8)
        pil_img = Image.fromarray(gray).resize((160, 96))
        return np.array(pil_img, dtype=np.uint8)

    def analyze_zones_from_image(
        self,
        full_bgr: np.ndarray,
        origin_x: int = 0,
        origin_y: int = 0,
        capture_source: str = "",
        window_rect: tuple[int, int, int, int] = (0, 0, 0, 0),
    ) -> ZoneSnapshot:
        """Extract banner, input, and chat zones from a full window BGR image."""
        h, w = full_bgr.shape[:2]
        x0 = self._main_pane_left_x(w)
        banner_ratio = min(0.8, max(0.25, float(self.config.get("ocr_banner_zone_ratio", 0.52))))
        input_ratio = min(0.45, max(0.12, float(self.config.get("ocr_input_zone_ratio", 0.22))))
        chat_top_ratio = min(0.6, max(0.05, float(self.config.get("ocr_chat_zone_top_ratio", 0.25))))

        banner_split_y = max(0, int(h * (1.0 - banner_ratio)))
        input_split_y = max(banner_split_y, int(h * (1.0 - input_ratio)))
        chat_top_y = min(input_split_y, int(h * chat_top_ratio))

        banner_text, banner_boxes = self.extract_text_from_image(
            full_bgr[banner_split_y:, x0:, :], origin_x=origin_x + x0, origin_y=origin_y + banner_split_y
        )

        # Codex 26.1215+ may render a centered reset modal above the bottom banner zone
        if self.config.get("ocr_check_center_modal", True) and not is_quota_locked(banner_text, self.config)[0]:
            my0, my1 = int(h * 0.20), int(h * 0.62)
            mx0, mx1 = max(x0, int(w * 0.20)), int(w * 0.86)
            if (my1 - my0) >= 60 and (mx1 - mx0) >= 120:
                modal_text, modal_boxes = self.extract_text_from_image(
                    full_bgr[my0:my1, mx0:mx1, :], origin_x=origin_x + mx0, origin_y=origin_y + my0
                )
                modal_filtered = _filter_reset_completed_lines(modal_text)
                m_norm = normalize_text(modal_filtered)
                m_comp = compact_text(modal_filtered)
                if any(p in m_norm or p.replace(" ", "") in m_comp for p in MODAL_LOCK_PHRASES):
                    banner_boxes = sorted(modal_boxes + banner_boxes, key=lambda b: (b.top_screen, b.cx_screen))
                    banner_text = "\n".join(b.text for b in banner_boxes)
        input_screen_y = origin_y + input_split_y
        input_boxes = [b for b in banner_boxes if b.top_screen >= input_screen_y]
        if not input_boxes:
            # Also OCR strict input crop if needed
            _, input_boxes = self.extract_text_from_image(
                full_bgr[input_split_y:, x0:, :], origin_x=origin_x + x0, origin_y=origin_y + input_split_y
            )
        input_text = "\n".join(b.text for b in input_boxes)

        chat_crop = full_bgr[chat_top_y:input_split_y, x0:, :]
        if chat_crop.shape[0] >= 30:
            chat_text, chat_boxes = self.extract_text_from_image(
                chat_crop, origin_x=origin_x + x0, origin_y=origin_y + chat_top_y
            )
        else:
            chat_text, chat_boxes = "", []

        self.last_boxes = banner_boxes
        self.last_capture_source = capture_source
        return ZoneSnapshot(
            banner_text=banner_text,
            banner_boxes=banner_boxes,
            input_text=input_text,
            input_boxes=input_boxes,
            chat_text=chat_text,
            chat_boxes=chat_boxes,
            chat_thumb=self._make_thumb(chat_crop),
            capture_source=capture_source,
            window_rect=window_rect,
        )

    def capture_window_image(self, win: WindowInfo, prefer_mss: bool = False) -> tuple[np.ndarray, int, int, str]:
        """Capture target window BGR image via PrintWindow or mss."""
        if not prefer_mss and self.config.get("ocr_use_printwindow", True) and not win.is_minimized:
            pw_res = self._capture_window_printwindow(win)
            if pw_res is not None and pw_res[0].size > 0:
                return pw_res[0], pw_res[1], pw_res[2], "PrintWindow"
        arr, ox, oy = self._capture_mss_bgr(win)
        if arr.size > 0:
            return arr, ox, oy, "mss"
        if self.config.get("ocr_use_printwindow", True) and not win.is_minimized:
            pw_res = self._capture_window_printwindow(win)
            if pw_res is not None and pw_res[0].size > 0:
                return pw_res[0], pw_res[1], pw_res[2], "PrintWindow"
        return np.zeros((0, 0, 3), dtype=np.uint8), win.rect[0], win.rect[1], ""

    def capture_zones(self, win: WindowInfo | None = None, prefer_mss: bool = True) -> ZoneSnapshot | None:
        """Capture and analyze banner, input, and chat zones for the active target window."""
        target = win or find_codex_window(self.config)
        if not target:
            return None
        if target.is_minimized:
            activate_window(target.hwnd)
            target = find_codex_window(self.config) or target
        arr, ox, oy, src = self.capture_window_image(target, prefer_mss=prefer_mss)
        if arr.size == 0:
            return None
        snap = self.analyze_zones_from_image(
            arr, origin_x=ox, origin_y=oy, capture_source=src, window_rect=target.rect
        )
        # If PrintWindow came back almost empty, retry once with mss
        if src == "PrintWindow" and len(snap.banner_boxes) < 2:
            m_arr, mx, my = self._capture_mss_bgr(target)
            if m_arr.size > 0:
                snap = self.analyze_zones_from_image(
                    m_arr, origin_x=mx, origin_y=my, capture_source="mss", window_rect=target.rect
                )
        return snap

    def probe(self) -> tuple[bool, str]:
        win = find_codex_window(self.config)
        if not win:
            return False, "Không tìm thấy cửa sổ Codex Desktop trên desktop hiện tại."
        try:
            self._get_ocr()
            if win.is_minimized:
                return True, f"RapidOCR sẵn sàng (cửa sổ '{win.title}' đang thu nhỏ, sẽ khôi phục khi quét)."
            text = self.read_text()
            if not self.last_capture_source:
                return False, "Ảnh chụp cửa sổ Codex bị rỗng."
            return (
                True,
                f"RapidOCR sẵn sàng (cửa sổ '{win.title}', nguồn {self.last_capture_source}, đọc được {len(self.last_boxes)} dòng / {len(text)} ký tự).",
            )
        except Exception as e:
            return False, f"Lỗi khởi tạo OCR: {e}"

    def read_text(self) -> str:
        win = find_codex_window(self.config)
        if not win:
            return ""
        if win.is_minimized:
            activate_window(win.hwnd)
            win = find_codex_window(self.config) or win

        pw_text = ""
        pw_boxes: list[OCRBox] = []
        pw_notice = None
        used_pw = False

        if self.config.get("ocr_use_printwindow", True):
            pw_res = self._capture_window_printwindow(win)
            if pw_res is not None and pw_res[0].size > 0:
                used_pw = True
                pw_text, pw_boxes = self.scan_image_regions(pw_res[0], origin_x=pw_res[1], origin_y=pw_res[2])
                pw_notice = parse_quota_notice(
                    pw_text, self.config, resume_prompt=self.config.get("resume_prompt")
                )
                if pw_notice is not None and len(pw_boxes) >= 2:
                    self.last_capture_source = "PrintWindow"
                    return pw_text

        mss_arr, mx, my = self._capture_mss_bgr(win)
        if mss_arr.size > 0:
            mss_text, mss_boxes = self.scan_image_regions(mss_arr, origin_x=mx, origin_y=my)
            mss_notice = parse_quota_notice(
                mss_text, self.config, resume_prompt=self.config.get("resume_prompt")
            )
            if not used_pw or mss_notice is not None or len(mss_boxes) >= len(pw_boxes):
                self.last_capture_source = "mss"
                self.last_boxes = mss_boxes
                return mss_text

        self.last_capture_source = "PrintWindow" if used_pw else ""
        self.last_boxes = pw_boxes
        return pw_text

    def find_matching_boxes(self, boxes: list[OCRBox], targets: list[str], exact_short: bool) -> list[OCRBox]:
        norm_targets = [normalize_text(t) for t in targets if normalize_text(t)]
        compact_targets = [compact_text(t) for t in targets if compact_text(t)]
        if exact_short:
            return [b for b in boxes if _is_label_match(b.norm_text, norm_targets)]
        matched: list[OCRBox] = []
        for b in boxes:
            if (
                any(t in b.norm_text for t in norm_targets)
                or any(ct in b.compact_text for ct in compact_targets)
                or any(
                    len(ct) >= 6
                    and len(b.compact_text) <= len(ct) + 8
                    and difflib.SequenceMatcher(None, b.compact_text, ct).ratio() >= 0.78
                    for ct in compact_targets
                )
            ):
                matched.append(b)
        return matched

    def click_retry_button(self, labels: list[str]) -> str | None:
        win = find_codex_window(self.config)
        if not win:
            return None
        activate_window(win.hwnd)
        self.read_text()
        matched = self.find_matching_boxes(self.last_boxes, labels, exact_short=True)
        if not matched:
            return None
        best = max(matched, key=lambda b: b.top_screen)
        pyautogui.click(best.cx_screen, best.cy_screen)
        return best.text

    def send_prompt(self, prompt: str, placeholders: list[str]) -> bool:
        return self.send_prompt_safe(prompt, placeholders)

    @staticmethod
    def _find_blue_send_button(full_bgr: np.ndarray, origin_x: int = 0, origin_y: int = 0) -> tuple[int, int] | None:
        if full_bgr.size == 0 or full_bgr.ndim != 3:
            return None
        h, w = full_bgr.shape[:2]
        x0, x1 = int(w * 0.72), int(w * 0.96)
        y0, y1 = max(0, h - 110), max(1, h - 14)
        if x1 <= x0 or y1 <= y0:
            return None
        roi = full_bgr[y0:y1, x0:x1, :]
        b, g, r = roi[:, :, 0], roi[:, :, 1], roi[:, :, 2]
        mask = (b > 175) & (r < 95) & (g > 75) & (g < 185)
        cnt = int(mask.sum())
        if 120 <= cnt <= 4000:
            ys, xs = np.where(mask)
            return origin_x + x0 + int(xs.mean()), origin_y + y0 + int(ys.mean())
        return None

    def send_prompt_safe(self, prompt: str, placeholders: list[str] | None = None) -> bool:
        """Click input box twice for reliable Electron focus, paste UTF-8 via Ctrl+V, Enter, and verify submit."""
        win = find_codex_window(self.config)
        if not win:
            return False
        activate_window(win.hwnd)
        win = find_codex_window(self.config) or win

        if placeholders is None:
            _, _, placeholders, _ = resolve_target_config(self.config)

        snap = self.capture_zones(win, prefer_mss=True)
        boxes = snap.banner_boxes if snap else self.last_boxes

        win_top = win.rect[1]
        win_bot = win.rect[3]
        bottom_threshold = win_top + int((win_bot - win_top) * 0.55)
        bottom_boxes = [b for b in boxes if b.top_screen >= bottom_threshold]
        matched = self.find_matching_boxes(bottom_boxes, placeholders, exact_short=False)

        if matched:
            target = max(matched, key=lambda b: b.top_screen)
            click_x, click_y = target.cx_screen, target.cy_screen
        else:
            rel_x = float(self.config.get("ocr_fallback_input_rel_x", 0.55))
            off_y = int(self.config.get("ocr_fallback_input_offset_from_bottom", 90))
            click_x = win.rect[0] + int((win.rect[2] - win.rect[0]) * rel_x)
            click_y = max(win.rect[1] + 50, win.rect[3] - off_y)

        # Double-click focus sequence ensures both Chromium window & Lexical/ProseMirror editor take focus
        activate_window(win.hwnd)
        pyautogui.click(click_x, click_y)
        time.sleep(0.15)
        pyautogui.click(click_x, click_y)
        time.sleep(0.18)
        if not paste_and_submit(prompt, expected_hwnd=win.hwnd):
            self.logger.warning(
                "Hủy dán prompt vì cửa sổ đích (HWND=%s) không còn giữ focus (tránh dán nhầm ứng dụng khác).",
                win.hwnd,
            )
            return False

        # Wait for Codex to finish turning long prompts into attachment pills & check if still stuck
        time.sleep(2.0)
        post_input_snap = self.capture_zones(win, prefer_mss=True)
        if post_input_snap and is_prompt_still_in_input(post_input_snap.input_text, prompt, placeholders):
            if int(user32.GetForegroundWindow()) != int(win.hwnd):
                activate_window(win.hwnd)
            if int(user32.GetForegroundWindow()) == int(win.hwnd):
                pyautogui.click(click_x, click_y)
                time.sleep(0.15)
                pyautogui.press("enter")
                time.sleep(0.9)
            post_input_snap2 = self.capture_zones(win, prefer_mss=True)
            if post_input_snap2 and is_prompt_still_in_input(post_input_snap2.input_text, prompt, placeholders):
                if int(user32.GetForegroundWindow()) != int(win.hwnd):
                    activate_window(win.hwnd)
                if int(user32.GetForegroundWindow()) == int(win.hwnd):
                    btn_pt = None
                    try:
                        m_arr, mx, my, _ = self.capture_window_image(win, prefer_mss=True)
                        btn_pt = self._find_blue_send_button(m_arr, origin_x=mx, origin_y=my)
                    except Exception:
                        btn_pt = None
                    if btn_pt is not None:
                        pyautogui.click(btn_pt[0], btn_pt[1])
                    else:
                        win_w = win.rect[2] - win.rect[0]
                        send_x = win.rect[0] + min(win_w - 65, int(win_w * 0.88))
                        send_y = max(win.rect[1] + 60, win.rect[3] - 48)
                        pyautogui.click(send_x, send_y)
                    time.sleep(0.4)
        return True

    def analyze_target_chat_in_image(
        self,
        full_bgr: np.ndarray,
        target_chat_name: str,
        origin_x: int = 0,
        origin_y: int = 0,
    ) -> tuple[bool, bool, OCRBox | None]:
        """Check whether target_chat_name is active in header or clickable in left sidebar.

        Returns (found, already_active, sidebar_box).
        """
        if not target_chat_name or not target_chat_name.strip() or full_bgr.size == 0:
            return True, True, None

        h, w = full_bgr.shape[:2]
        sidebar_ratio = min(0.40, max(0.16, float(self.config.get("ocr_sidebar_width_ratio", 0.28))))
        header_x0 = int(w * 0.22)
        header_y1 = max(40, int(h * 0.14))

        # 1. Check main-pane top header first (already on target chat?)
        # Split wide header into <=800px chunks so RapidOCR does not downscale small 14px title text
        if w - header_x0 >= 80:
            chunk_w = 800
            stride = 650
            x_cur = header_x0
            while x_cur < w:
                x_end = min(w, x_cur + chunk_w)
                _, hdr_boxes = self.extract_text_from_image(
                    full_bgr[:header_y1, x_cur:x_end, :],
                    origin_x=origin_x + x_cur,
                    origin_y=origin_y,
                )
                for box in hdr_boxes:
                    if match_chat_name_score(box, target_chat_name) >= 0.72:
                        return True, True, None
                if x_end >= w:
                    break
                x_cur += stride

        # 2. Check left sidebar list
        sidebar_x1 = min(max(260, int(w * sidebar_ratio)), int(w * 0.40))
        sidebar_y0 = int(h * 0.04)
        if sidebar_x1 >= 80 and h - sidebar_y0 >= 60:
            _, side_boxes = self.extract_text_from_image(
                full_bgr[sidebar_y0:, :sidebar_x1, :],
                origin_x=origin_x,
                origin_y=origin_y + sidebar_y0,
            )
            scored = [(match_chat_name_score(b, target_chat_name), b) for b in side_boxes]
            scored = [item for item in scored if item[0] >= 0.72]
            if scored:
                scored.sort(key=lambda item: (item[0], -item[1].top_screen), reverse=True)
                return True, False, scored[0][1]

        return False, False, None

    def ensure_target_chat_selected(self, win: WindowInfo, target_chat_name: str) -> tuple[bool, str]:
        """Verify target chat is open or click it in sidebar. If target_chat_name is empty, keep current."""
        target = (target_chat_name or "").strip()
        if not target:
            return True, "Để trống tên đoạn chat -> dùng đoạn chat đang mở."

        arr, ox, oy, _ = self.capture_window_image(win, prefer_mss=True)
        if arr.size == 0:
            return False, "Không chụp được ảnh cửa sổ để kiểm tra đoạn chat mục tiêu."

        found, already_active, sidebar_box = self.analyze_target_chat_in_image(
            arr, target, origin_x=ox, origin_y=oy
        )
        if already_active:
            return True, f"Đang mở sẵn đúng đoạn chat '{target}'."
        if found and sidebar_box is not None:
            pyautogui.click(sidebar_box.cx_screen, sidebar_box.cy_screen)
            time.sleep(1.5)
            return (
                True,
                f"Đã chuyển sang đoạn chat '{sidebar_box.text}' tại ({sidebar_box.cx_screen}, {sidebar_box.cy_screen}).",
            )
        return (
            False,
            f"Không tìm thấy đoạn chat '{target}' trên tiêu đề/sidebar -> bỏ qua để tránh gửi nhầm.",
        )


class HybridBackend(BaseBackend):
    """Combines UIA and OCR: checks UIA first, automatically scans OCR if UIA misses quota."""

    name = "hybrid"

    def __init__(self, config: dict[str, Any], logger: logging.Logger) -> None:
        super().__init__(config, logger)
        self.uia = UIABackend(config, logger)
        self.ocr = OCRBackend(config, logger)
        self._uia_ok = False
        self._ocr_ok = False

    def probe(self) -> tuple[bool, str]:
        ocr_ok, ocr_msg = self.ocr.probe()
        uia_ok, uia_msg = self.uia.probe()
        self._ocr_ok = ocr_ok
        self._uia_ok = uia_ok
        if ocr_ok or uia_ok:
            return True, f"Hybrid (OCR={'OK' if ocr_ok else 'OFF'}: {ocr_msg} | UIA={'OK' if uia_ok else 'OFF'}: {uia_msg})"
        return False, f"Cả UIA và OCR đều không khả dụng ({ocr_msg})"

    def read_text(self) -> str:
        uia_text = ""
        if self._uia_ok:
            try:
                uia_text = self.uia.read_text()
                if parse_quota_notice(uia_text, self.config, resume_prompt=self.config.get("resume_prompt")):
                    return uia_text
            except Exception:
                uia_text = ""

        if self._ocr_ok:
            ocr_text = self.ocr.read_text()
            if uia_text and ocr_text:
                return f"{uia_text}\n{ocr_text}"
            return ocr_text or uia_text
        return uia_text

    def click_retry_button(self, labels: list[str]) -> str | None:
        if self._ocr_ok:
            clicked = self.ocr.click_retry_button(labels)
            if clicked:
                return clicked
        if self._uia_ok:
            return self.uia.click_retry_button(labels)
        return None

    def send_prompt(self, prompt: str, placeholders: list[str]) -> bool:
        if self._ocr_ok and self.ocr.send_prompt(prompt, placeholders):
            return True
        if self._uia_ok:
            return self.uia.send_prompt(prompt, placeholders)
        return False

    def close(self) -> None:
        self.uia.close()
        self.ocr.close()


def select_backend(
    config: dict[str, Any],
    logger: logging.Logger,
    forced: str | None = None,
    exclude: set[str] | None = None,
) -> BaseBackend | None:
    """Select backend based on configured mode ('ocr' default, 'hybrid', 'auto', 'cdp', 'uia')."""
    mode = get_configured_mode(config, forced=forced)
    mapping = {
        "ocr": OCRBackend,
        "hybrid": HybridBackend,
        "uia": UIABackend,
        "cdp": CDPBackend,
    }
    if mode == "auto":
        order = ["cdp", "hybrid"]
    else:
        order = [mode]
    excluded = exclude or set()

    for idx, key in enumerate(order, start=1):
        if key in excluded:
            continue
        cls = mapping.get(key)
        if not cls:
            logger.error("Mode/Backend không hợp lệ: %s", key)
            continue
        backend = cls(config, logger)
        ok, detail = backend.probe()
        prefix = f"Cách {idx}" if len(order) > 1 else f"Mode ({key})"
        if ok:
            logger.info("[%s - %s] SẴN SÀNG: %s", prefix, key.upper(), detail)
            return backend
        logger.warning("[%s - %s] Không khả dụng: %s", prefix, key.upper(), detail)
        backend.close()
    return None


def log_desktop_diagnostic(config: dict[str, Any], logger: logging.Logger) -> None:
    """Explain cleanly if Codex process is running on another desktop session/station."""
    procs = find_codex_processes(config.get("process_names", DEFAULT_CONFIG["process_names"]))
    desktop = get_current_desktop_name()
    if procs:
        pids = ", ".join(str(p["pid"]) for p in procs)
        logger.error(
            "Tìm thấy tiến trình Codex đang chạy (PID: %s), nhưng không thấy cửa sổ trên desktop hiện tại ('%s'). "
            "Nếu bạn đang chạy từ terminal sandbox/service, hãy bấm đúp test_read_codex.bat hoặc start_watcher.bat trên desktop Windows chính.",
            pids,
            desktop,
        )
    else:
        logger.error(
            "Không tìm thấy tiến trình Codex Desktop nào đang chạy (desktop hiện tại: '%s'). Hãy mở Codex trước khi chạy watcher.",
            desktop,
        )


class HistoryStore:
    """Persist daily quota reset & verified resume history in JSON."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()

    def _read_all_unlocked(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        try:
            with self.path.open("r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def _write_all_unlocked(self, items: list[dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=2)

    def add_record(
        self,
        target_app: str,
        reset_time: str,
        wake_time: str,
        attempts: int,
        status: str,
        note: str = "",
        now: datetime.datetime | None = None,
    ) -> dict[str, Any]:
        ts = now or datetime.datetime.now()
        entry = {
            "timestamp": ts.strftime("%Y-%m-%d %H:%M:%S"),
            "date": ts.date().isoformat(),
            "time": ts.strftime("%H:%M:%S"),
            "target_app": target_app,
            "reset_time": reset_time,
            "wake_time": wake_time,
            "attempts": attempts,
            "status": status,
            "note": note,
        }
        with self._lock:
            items = self._read_all_unlocked()
            items.append(entry)
            self._write_all_unlocked(items[-500:])
        return entry

    def get_today_records(self, today: datetime.date | None = None) -> list[dict[str, Any]]:
        day_str = (today or datetime.date.today()).isoformat()
        with self._lock:
            return [item for item in self._read_all_unlocked() if item.get("date") == day_str]

    def get_all_records(self) -> list[dict[str, Any]]:
        with self._lock:
            return self._read_all_unlocked()

    def clear_all(self) -> None:
        with self._lock:
            self._write_all_unlocked([])


class WatcherEngine:
    """Thread-safe quota watcher with countdown, Verify-until-Success, and GUI/Tray hooks."""

    def __init__(
        self,
        config: dict[str, Any],
        logger: logging.Logger,
        config_path: Path = DEFAULT_CONFIG_PATH,
        on_status: Callable[[str, str, str, datetime.datetime | None, int], None] | None = None,
        on_log: Callable[[str, str], None] | None = None,
        on_notify: Callable[[str, str, str], None] | None = None,
        on_history_update: Callable[[], None] | None = None,
        on_scan_result: Callable[[dict[str, Any]], None] | None = None,
        on_quota_update: Callable[[dict[str, Any]], None] | None = None,
        before_ocr_capture: Callable[[], None] | None = None,
        after_ocr_capture: Callable[[], None] | None = None,
        dry_run: bool = False,
        forced_mode: str | None = None,
    ) -> None:
        self.config = dict(config)
        self.logger = logger
        self.config_path = config_path
        self.on_status = on_status
        self.on_log = on_log
        self.on_notify = on_notify
        self.on_history_update = on_history_update
        self.on_scan_result = on_scan_result
        self.on_quota_update = on_quota_update
        self.before_ocr_capture = before_ocr_capture
        self.after_ocr_capture = after_ocr_capture
        self.dry_run = dry_run
        self.forced_mode = forced_mode

        hist_cfg = Path(str(self.config.get("history_file") or "history.json"))
        hist_path = hist_cfg if hist_cfg.is_absolute() else (self.config_path.parent / hist_cfg)
        self.history = HistoryStore(hist_path)
        self.keep_awake = KeepAwake()
        self.power_plan = PowerPlanController()
        self._active_cli_proc: subprocess.Popen | None = None
        self._active_cli_thread_label: str = ""

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._scan_now_event = threading.Event()
        self._send_now_event = threading.Event()
        self._thread: threading.Thread | None = None

        self.success_count = 0
        self.is_paused = False
        self.is_running = False
        self.last_diagnostic: dict[str, Any] = {}
        self.last_quota_info: dict[str, Any] = {}

    def get_last_diagnostic(self) -> dict[str, Any]:
        with self._lock:
            return dict(self.last_diagnostic)

    def get_last_quota_info(self) -> dict[str, Any]:
        with self._lock:
            return dict(self.last_quota_info)

    def _refresh_local_quota(self, cfg: dict[str, Any]) -> CodexQuotaSnapshot | None:
        qsnap = read_codex_local_quota(cfg)
        info = quota_snapshot_to_dict(qsnap, cfg)
        with self._lock:
            self.last_quota_info = info
        if self.on_quota_update:
            try:
                self.on_quota_update(dict(info))
            except Exception:
                pass
        return qsnap

    def _record_diagnostic(
        self,
        snap: ZoneSnapshot | None,
        win: WindowInfo | None,
        notice: QuotaNotice | None,
        locked: bool,
        lock_reason: str,
    ) -> None:
        if notice is not None:
            if notice.hour is not None and notice.minute is not None:
                nsum = f"Phát hiện ({notice.matched_keyword}) -> {notice.hour:02d}:{notice.minute:02d}"
            elif notice.relative_seconds:
                nsum = f"Phát hiện ({notice.matched_keyword}) -> +{notice.relative_seconds // 60} phút"
            else:
                nsum = f"Phát hiện ({notice.matched_keyword}) -> chưa rõ giờ"
        else:
            nsum = "Không thấy thông báo hết quota"

        banner_str = (snap.banner_text if snap else "").strip()
        other_app = is_open_in_another_app(banner_str) if banner_str else False
        if locked:
            lock_status = f"ĐANG KHÓA ({lock_reason})"
        elif other_app:
            lock_status = "Đang mở trong ứng dụng khác"
        else:
            lock_status = "Sẵn sàng / Không khóa"

        qi = self.get_last_quota_info()
        if qi.get("available"):
            q_sum = (
                f"5h còn {qi['five_hour_remaining']:.0f}% (hồi {qi['five_hour_reset_str']})"
                + (
                    f" • Tuần còn {qi['weekly_remaining']:.0f}%"
                    if qi.get("weekly_remaining") is not None
                    else ""
                )
            )
        else:
            q_sum = "Chưa có dữ liệu % nội bộ"

        diag = {
            "timestamp": datetime.datetime.now().strftime("%H:%M:%S"),
            "capture_source": snap.capture_source if snap else "—",
            "window_title": win.title if win else "—",
            "window_rect": str(snap.window_rect if snap else (win.rect if win else "—")),
            "banner_text": banner_str,
            "input_text": (snap.input_text if snap else "").strip(),
            "lock_status": lock_status,
            "open_in_other_app": other_app,
            "notice_summary": nsum,
            "quota_summary": q_sum,
        }
        with self._lock:
            self.last_diagnostic = diag
        if self.on_scan_result:
            try:
                self.on_scan_result(dict(diag))
            except Exception:
                pass

    def _log(self, level: str, msg: str) -> None:
        if level == "WARNING":
            self.logger.warning(msg)
        elif level == "ERROR":
            self.logger.error(msg)
        else:
            self.logger.info(msg)
        if self.on_log:
            try:
                self.on_log(level, msg)
            except Exception:
                pass

    def _status(
        self,
        code: str,
        title: str,
        subtitle: str = "",
        wake_dt: datetime.datetime | None = None,
    ) -> None:
        if self.on_status:
            try:
                self.on_status(code, title, subtitle, wake_dt, self.success_count)
            except Exception:
                pass

    def _notify(self, title: str, msg: str, kind: str) -> None:
        if self.on_notify:
            try:
                self.on_notify(title, msg, kind)
            except Exception:
                pass

    def update_config(self, new_cfg: dict[str, Any]) -> None:
        with self._lock:
            self.config.update(new_cfg)
            self._apply_keep_awake()

    def _get_cfg(self) -> dict[str, Any]:
        with self._lock:
            return dict(self.config)

    def _apply_keep_awake(self, force_display_on: bool = False) -> None:
        if self.config.get("prevent_sleep", True):
            keep_display = force_display_on or (not self.config.get("allow_display_off_while_waiting", True))
            self.keep_awake.enable(keep_display=keep_display)
        else:
            self.keep_awake.disable()

    def _wake_display_if_needed(self, cfg: dict[str, Any], reason: str, force: bool = False) -> None:
        if not cfg.get("allow_display_off_while_waiting", True):
            return
        if self.keep_awake.display_held:
            return
        # Avoid nudging mouse or logging spam while user is actively using the PC
        if not force and get_user_idle_seconds() < 45.0:
            return
        keep_sys = bool(cfg.get("prevent_sleep", True))
        self.keep_awake.pulse_display_on(keep_system=keep_sys)
        settle = max(0.0, float(cfg.get("wake_display_settle_seconds", 2.0)))
        self._log("INFO", f"Đánh thức màn hình ({reason}), chờ {settle:.0f}s cho màn hình sáng hẳn...")
        if settle > 0:
            self._sleep_interruptible(settle, break_on_pause=False)

    def _release_display_if_allowed(self, cfg: dict[str, Any]) -> None:
        if cfg.get("allow_display_off_while_waiting", True):
            self.keep_awake.release_display_hold(keep_system=bool(cfg.get("prevent_sleep", True)))

    def ensure_target_ready(self, launch_if_missing: bool = True) -> tuple[bool, str]:
        """Restore/focus target window (including hidden-to-tray), or launch cleanly if missing."""
        cfg = self._get_cfg()
        app_name = str(cfg.get("target_app") or "Codex")
        win = find_codex_window(cfg, include_hidden=False)
        if win:
            activate_window(win.hwnd)
            return True, f"Đã khôi phục và đưa cửa sổ '{win.title}' lên phía trước."

        hidden_win = find_codex_window(cfg, include_hidden=True)
        if hidden_win:
            is_electron_or_codex = (app_name.lower() == "codex") or (
                hidden_win.class_name == "Chrome_WidgetWin_1"
            )
            if is_electron_or_codex:
                msix_launcher = discover_codex_msix_launcher(cfg, exe_path_hint=hidden_win.exe_path)
                if not msix_launcher:
                    return (
                        False,
                        f"Cửa sổ {app_name} đang ẩn trong khay hệ thống — hãy bấm icon trên khay hệ thống hoặc Start Menu để mở lại (tránh đóng băng giao diện).",
                    )
                self._log(
                    "INFO",
                    f"Cửa sổ {app_name} đang ẩn trong khay hệ thống -> đánh thức qua MSIX: {msix_launcher}",
                )
                try:
                    launch_executable(msix_launcher)
                except Exception as e:
                    return False, f"Lỗi khi đánh thức {app_name} qua MSIX ({msix_launcher}): {e}"

                deadline = time.monotonic() + 8.0
                while time.monotonic() < deadline and not self._stop_event.is_set():
                    vis_win = find_codex_window(cfg, include_hidden=False)
                    if vis_win:
                        time.sleep(0.3)
                        activate_window(vis_win.hwnd)
                        return (
                            True,
                            f"Đã đánh thức cửa sổ '{vis_win.title}' từ khay hệ thống qua MSIX (giữ nguyên thao tác chuột/phím).",
                        )
                    time.sleep(0.4)
                return (
                    False,
                    f"Đã gửi tín hiệu đánh thức {app_name} từ khay hệ thống nhưng cửa sổ chưa hiện.",
                )

            user32.ShowWindow(hidden_win.hwnd, SW_SHOW)
            time.sleep(0.2)
            activate_window(hidden_win.hwnd)
            return (
                True,
                f"Đã khôi phục cửa sổ '{hidden_win.title}' từ khay hệ thống.",
            )

        if not launch_if_missing:
            return False, f"Không tìm thấy cửa sổ {app_name} trên desktop hiện tại."

        exe_path = discover_codex_executable(cfg)
        if not exe_path:
            return (
                False,
                f"Không tìm thấy file thực thi {app_name}. Hãy chọn đường dẫn trong tab Cấu hình.",
            )

        self._log("INFO", f"Chưa thấy {app_name} chạy -> đang khởi chạy: {exe_path}")
        try:
            launch_executable(exe_path)
        except Exception as e:
            return False, f"Lỗi khi mở {app_name} ({exe_path}): {e}"

        timeout_s = max(5, int(cfg.get("codex_launch_wait_timeout_seconds", 25)))
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline and not self._stop_event.is_set():
            win = find_codex_window(cfg)
            if win:
                time.sleep(2.0)
                activate_window(win.hwnd)
                return True, f"Đã khởi chạy và đưa '{win.title}' lên phía trước."
            time.sleep(1.0)

        return False, f"Đã khởi chạy {app_name} nhưng quá {timeout_s}s vẫn chưa thấy cửa sổ chính."

    def focus_target_window(self, launch_if_missing: bool = True) -> tuple[bool, str]:
        return self.ensure_target_ready(launch_if_missing=launch_if_missing)

    def start(self, start_paused: bool = False) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        if start_paused:
            self._pause_event.set()
            self.is_paused = True
        else:
            self._pause_event.clear()
            self.is_paused = False
        self.is_running = True
        self._thread = threading.Thread(target=self._loop, name="WatcherEngineThread", daemon=True)
        self._thread.start()

    def pause(self) -> None:
        self._pause_event.set()
        self.is_paused = True
        self.power_plan.restore_original_plan()
        self._log("INFO", "Đã tạm dừng canh quota.")
        self._status("PAUSED", "Đã tạm dừng", "Bấm 'Bật canh' để tiếp tục theo dõi")

    def resume(self) -> None:
        self._pause_event.clear()
        self.is_paused = False
        self._log("INFO", "Đã tiếp tục canh quota.")
        self._status("WATCHING", "Đang canh quota", "Đang quét định kỳ...")

    def toggle_pause(self) -> bool:
        if self._pause_event.is_set():
            self.resume()
            return False
        self.pause()
        return True

    def trigger_scan_now(self) -> None:
        self._scan_now_event.set()

    def trigger_send_now(self) -> None:
        self._send_now_event.set()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=4.0)
        self.power_plan.restore_original_plan()
        self.keep_awake.disable()
        self.is_running = False

    def _sleep_interruptible(self, seconds: float, break_on_pause: bool = False) -> str:
        end_t = time.monotonic() + max(0.0, seconds)
        while time.monotonic() < end_t:
            if self._stop_event.is_set():
                return "stop"
            if self._send_now_event.is_set():
                return "send_now"
            if self._scan_now_event.is_set():
                return "scan_now"
            if break_on_pause and self._pause_event.is_set():
                return "paused"
            time.sleep(min(0.25, max(0.05, end_t - time.monotonic())))
        return "timeout"

    def _capture_zones_safe(
        self,
        ocr_backend: OCRBackend,
        cfg: dict[str, Any],
        prefer_mss: bool = True,
        keep_display_held: bool = False,
    ) -> ZoneSnapshot | None:
        minimized = False
        try:
            win = find_codex_window(cfg)
            if not win:
                return None

            # Try offscreen PrintWindow FIRST without waking the monitor (prevents overnight wake spam!)
            if not prefer_mss and cfg.get("ocr_use_printwindow", True) and not win.is_minimized:
                pw_res = ocr_backend._capture_window_printwindow(win)
                if pw_res is not None and pw_res[0].size > 0:
                    snap = ocr_backend.analyze_zones_from_image(
                        pw_res[0], origin_x=pw_res[1], origin_y=pw_res[2], capture_source="PrintWindow", window_rect=win.rect
                    )
                    if len(snap.banner_boxes) >= 2:
                        return snap

            # If PrintWindow failed during passive background polling while screen is allowed off & telemetry is on,
            # skip waking the display just to grab mss (monitor wakes at reset-30s and during Bước A/B/C).
            if (
                not prefer_mss
                and cfg.get("allow_display_off_while_waiting", True)
                and cfg.get("enable_local_quota_telemetry", True)
                and get_user_idle_seconds() >= 45.0
            ):
                return None

            if prefer_mss:
                self._wake_display_if_needed(cfg, "trước khi quét OCR")
            if cfg.get("auto_minimize_before_ocr", True) and self.before_ocr_capture:
                self.before_ocr_capture()
                minimized = True
                time.sleep(0.16)
            win = find_codex_window(cfg) or win
            return ocr_backend.capture_zones(win, prefer_mss=True)
        finally:
            if minimized and self.after_ocr_capture:
                self.after_ocr_capture()
            if not keep_display_held:
                self._release_display_if_allowed(cfg)

    def _maybe_save_failure_bundle(
        self,
        ocr_backend: OCRBackend,
        win: WindowInfo | None,
        cfg: dict[str, Any],
        stage: str,
        attempt: int,
        reason: str,
        snap: ZoneSnapshot | None,
    ) -> None:
        if self.dry_run or not cfg.get("save_failure_diagnostics", True):
            return
        if not (attempt in (2, 5, 8) or (attempt > 8 and attempt % 5 == 0)):
            return
        bgr_img: np.ndarray | None = None
        if win is not None:
            try:
                arr, _, _, _ = ocr_backend.capture_window_image(win, prefer_mss=True)
                if isinstance(arr, np.ndarray) and arr.size > 0:
                    bgr_img = arr
            except Exception:
                bgr_img = None
        qi = self.get_last_quota_info()
        qsum = (
            f"5h còn {qi['five_hour_remaining']:.0f}% (hồi {qi['five_hour_reset_str']})"
            if qi.get("available")
            else "—"
        )
        saved = save_failure_diagnostic_bundle(
            base_dir=self.config_path.parent,
            stage=stage,
            attempt=attempt,
            reason=reason,
            snap=snap,
            bgr_img=bgr_img,
            quota_summary=qsum,
            max_keep=int(cfg.get("failure_diagnostics_max_keep", 10)),
        )
        if saved is not None:
            self._log("INFO", f"[Hộp đen] Đã lưu ảnh + OCR chẩn đoán: {saved.name}")

    def is_cli_turn_running(self) -> bool:
        """Return True if a background Zero-UI `codex exec resume` process is still running."""
        proc = self._active_cli_proc
        return bool(proc is not None and proc.poll() is None)

    def close_codex_desktop_for_cli_unlock(
        self, cfg: dict[str, Any], target_tid: str, timeout: float = 6.0
    ) -> bool:
        """Close main Codex Desktop GUI processes cleanly so thread-writer-lock is released for CLI."""
        override = str(cfg.get("codex_state_dir") or "").strip()
        codex_dir = Path(override) if override else (Path.home() / ".codex")
        proc_names, _, _, _ = resolve_target_config(cfg)
        procs = find_codex_processes(proc_names)
        for pinfo in procs:
            try:
                proc = psutil.Process(int(pinfo["pid"]))
                children = proc.children(recursive=True)
                for ch in children:
                    try:
                        ch.terminate()
                    except Exception:
                        pass
                proc.terminate()
                psutil.wait_procs(children + [proc], timeout=3.0)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        deadline = time.monotonic() + max(1.0, timeout)
        while time.monotonic() < deadline:
            if not is_thread_writer_locked(codex_dir, target_tid):
                return True
            time.sleep(0.25)
        return not is_thread_writer_locked(codex_dir, target_tid)

    def _try_cli_direct_send(
        self,
        cfg: dict[str, Any],
        prompt: str,
        reset_label: str,
        wake_label: str,
        attempt: int,
    ) -> tuple[str, str]:
        """Attempt Zero-UI direct resume via `codex exec resume`. Returns (outcome, detail)."""
        target_app = str(cfg.get("target_app") or "Codex")
        send_method = str(cfg.get("send_method") or "auto").strip().lower()
        if target_app.lower() != "codex" or send_method not in ("auto", "cli_only"):
            return "fallback_gui", ""

        cli_exe = discover_codex_cli_executable(cfg)
        if not cli_exe:
            return ("retry" if send_method == "cli_only" else "fallback_gui"), "Không tìm thấy codex.exe."

        thread = resolve_target_codex_thread(cfg)
        if not thread:
            return (
                ("retry" if send_method == "cli_only" else "fallback_gui"),
                "Không tìm thấy thread Codex mục tiêu trong state_5.sqlite.",
            )

        override = str(cfg.get("codex_state_dir") or "").strip()
        codex_dir = Path(override) if override else (Path.home() / ".codex")
        tid = str(thread["id"])
        tlabel = str(thread.get("label") or tid[:8])

        if is_thread_writer_locked(codex_dir, tid):
            if send_method == "cli_only" or cfg.get("close_codex_desktop_for_cli", False):
                if not self.dry_run:
                    self._log(
                        "INFO",
                        f"[CLI - Lần #{attempt}] Thread {tid[:8]} đang bị Codex Desktop giữ khóa -> đóng tạm Desktop để giải phóng...",
                    )
                    unlocked = self.close_codex_desktop_for_cli_unlock(cfg, tid)
                    if not unlocked:
                        return "retry", f"Thread {tid[:8]} vẫn chưa nhả khóa sau khi đóng Desktop."
            else:
                self._log(
                    "INFO",
                    f"[CLI - Lần #{attempt}] Thread {tid[:8]} đang mở trong Codex Desktop -> chuyển sang gửi GUI.",
                )
                return "fallback_gui", "Thread đang mở trong Codex Desktop."

        if self.dry_run:
            self.success_count += 1
            self.history.add_record(target_app, reset_label, wake_label, attempt, "DRY-RUN (CLI)", f"[{tid[:8]}] {prompt}")
            if self.on_history_update:
                self.on_history_update()
            return "success", f"[DRY-RUN] Giả lập gửi Zero-UI CLI vào thread {tid[:8]}."

        self._log("INFO", f"[CLI - Lần #{attempt}] Đang gửi Zero-UI vào thread {tid[:8]} ('{tlabel}')...")

        def _on_cli_done(rc: int, last_msg: str) -> None:
            short = (last_msg.splitlines()[-1] if last_msg else "")[:120]
            if rc == 0:
                self._log("INFO", f"[CLI Hoàn tất] Thread {tid[:8]} kết thúc (exit=0). {short}")
            else:
                self._log("WARNING", f"[CLI Kết thúc lỗi] Thread {tid[:8]} exit={rc}. {short}")

        res = start_codex_cli_resume(
            cli_exe=cli_exe,
            thread=thread,
            prompt=prompt,
            config=cfg,
            logger=self.logger,
            stop_event=self._stop_event,
            on_finish=_on_cli_done,
        )
        if res.status in ("started", "completed"):
            self._active_cli_proc = res.process
            self._active_cli_thread_label = f"{tlabel} ({tid[:8]})"
            self.success_count += 1
            self._log("INFO", f"[THÀNH CÔNG #{self.success_count} - Zero-UI CLI] {res.detail}")
            self.history.add_record(
                target_app=target_app,
                reset_time=reset_label,
                wake_time=wake_label,
                attempts=attempt,
                status="THÀNH CÔNG (CLI)",
                note=f"[{tid[:8]}] {prompt}",
            )
            if self.on_history_update:
                self.on_history_update()
            self._notify(
                "Đã tiếp tục bằng Zero-UI CLI!",
                f"Phiên #{self.success_count} đã chạy ngầm trên thread {tid[:8]}.",
                "success",
            )
            return "success", res.detail

        if res.status == "quota_locked":
            return "quota_locked", f"CLI báo hết quota: {res.detail}"
        if send_method == "cli_only":
            return "retry", f"CLI lỗi ({res.status}): {res.detail}"
        self._log("WARNING", f"[CLI] {res.detail} -> tự động dự phòng sang gửi GUI.")
        return "fallback_gui", res.detail

    def _run_verify_until_success(
        self,
        ocr_backend: OCRBackend,
        reset_label: str,
        wake_label: str,
        manual_trigger: bool = False,
    ) -> bool:
        cfg = self._get_cfg()
        retry_interval = max(5, int(cfg.get("retry_unlock_interval_seconds", 30)))
        max_wait_min = max(1, int(cfg.get("max_unlock_wait_minutes", 45)))
        verify_wait = max(3, int(cfg.get("verify_wait_seconds", 9)))
        prompt = str(cfg.get("resume_prompt", DEFAULT_CONFIG["resume_prompt"]))
        _, _, placeholders, _ = resolve_target_config(cfg)
        target_app = str(cfg.get("target_app") or "Codex")

        deadline = time.monotonic() + (max_wait_min * 60)
        attempt = 0
        send_fail_streak = 0

        try:
            while not self._stop_event.is_set():
                if not manual_trigger and self._pause_event.is_set():
                    return False
                if time.monotonic() > deadline:
                    self._log(
                        "WARNING",
                        f"Hết thời gian chờ mở khóa tối đa ({max_wait_min} phút) mà chưa gửi thành công.",
                    )
                    self.history.add_record(
                        target_app=target_app,
                        reset_time=reset_label,
                        wake_time=wake_label,
                        attempts=attempt,
                        status="TIMEOUT",
                        note=f"Quá {max_wait_min} phút chưa xác nhận được mở khóa",
                    )
                    if self.on_history_update:
                        self.on_history_update()
                    timeout_action = str(cfg.get("timeout_power_action") or "none").strip().lower()
                    if not manual_trigger and not self.dry_run and timeout_action in ("sleep", "shutdown"):
                        label_act = "Tự tắt máy" if timeout_action == "shutdown" else "Tự Sleep"
                        self._notify(
                            f"TIMEOUT - {label_act}",
                            f"Quá {max_wait_min}p chưa gửi được lệnh. Đang kích hoạt {label_act} để tiết kiệm điện.",
                            "quota",
                        )
                        _, act_msg = execute_timeout_power_action(timeout_action, self._stop_event, self.logger)
                        if act_msg:
                            self._log("WARNING", act_msg)
                    return False

                attempt += 1
                self._status(
                    "UNLOCKING",
                    "Đang chờ mở khóa & gửi lệnh",
                    f"Chu kỳ kiểm tra #{attempt} (mỗi {retry_interval}s, tối đa {max_wait_min}p)",
                    None,
                )

                # Tầng 0 (không cần đánh thức màn hình): kiểm tra telemetry + mạng + thử Zero-UI CLI trước
                qsnap_early = read_codex_local_quota(cfg)
                if (
                    qsnap_early is not None
                    and not qsnap_early.primary_expired
                    and qsnap_early.primary_remaining_percent <= 0.0
                    and qsnap_early.primary_resets_at is not None
                    and (qsnap_early.primary_resets_at - datetime.datetime.now()).total_seconds() > 15
                ):
                    rem_s = int((qsnap_early.primary_resets_at - datetime.datetime.now()).total_seconds())
                    self._log(
                        "INFO",
                        f"[Lần #{attempt}] Telemetry báo 5h còn 0% (còn {rem_s}s tới {qsnap_early.primary_resets_at.strftime('%H:%M:%S')}), thử lại sau {retry_interval}s...",
                    )
                    self._release_display_if_allowed(cfg)
                    self._sleep_interruptible(retry_interval, break_on_pause=not manual_trigger)
                    continue

                if not self.dry_run and cfg.get("check_internet_before_send", True) and not check_internet_connection():
                    self._log(
                        "WARNING",
                        f"[Lần #{attempt}] Mất kết nối Internet -> chờ có mạng lại sau {retry_interval}s...",
                    )
                    self._release_display_if_allowed(cfg)
                    self._sleep_interruptible(retry_interval, break_on_pause=not manual_trigger)
                    continue

                send_method = str(cfg.get("send_method") or "auto").strip().lower()
                if target_app.lower() == "codex" and send_method in ("auto", "cli_only"):
                    cli_outcome, cli_detail = self._try_cli_direct_send(cfg, prompt, reset_label, wake_label, attempt)
                    if cli_outcome == "success":
                        return True
                    if cli_outcome in ("quota_locked", "retry"):
                        self._log("WARNING", f"[CLI - Lần #{attempt}] {cli_detail}. Thử lại sau {retry_interval}s...")
                        self._maybe_save_failure_bundle(
                            ocr_backend, None, cfg, f"cli_{cli_outcome}", attempt, cli_detail, None
                        )
                        self._release_display_if_allowed(cfg)
                        self._sleep_interruptible(retry_interval, break_on_pause=not manual_trigger)
                        continue

                self._wake_display_if_needed(cfg, f"kiểm tra mở khóa #{attempt}")

                # Bước A: Focus cửa sổ (hoặc tự mở lại nếu đã tắt) và chụp OCR kiểm tra thẻ nổi vùng dưới
                win = find_codex_window(cfg)
                if not win and cfg.get("auto_open_codex_on_startup", True):
                    self._log(
                        "INFO",
                        f"[Bước A - Lần #{attempt}] Cửa sổ {target_app} đang đóng -> tự động mở lại...",
                    )
                    ok_open, msg_open = self.ensure_target_ready(launch_if_missing=True)
                    self._log("INFO" if ok_open else "WARNING", msg_open)
                    if ok_open:
                        sig_open = self._sleep_interruptible(3.0, break_on_pause=False)
                        if sig_open == "stop":
                            return False
                        win = find_codex_window(cfg)
                if not win:
                    self._log("WARNING", f"Không tìm thấy cửa sổ {target_app}. Thử lại sau {retry_interval}s...")
                    self._release_display_if_allowed(cfg)
                    self._sleep_interruptible(retry_interval, break_on_pause=not manual_trigger)
                    continue

                activate_window(win.hwnd)
                target_chat = str(cfg.get("target_chat_name") or "").strip()
                if target_chat:
                    ok_chat, chat_msg = ocr_backend.ensure_target_chat_selected(win, target_chat)
                    self._log("INFO" if ok_chat else "WARNING", chat_msg)
                    if not ok_chat:
                        self._release_display_if_allowed(cfg)
                        self._sleep_interruptible(retry_interval, break_on_pause=not manual_trigger)
                        continue

                pre = self._capture_zones_safe(ocr_backend, cfg, prefer_mss=True, keep_display_held=True)
                if not pre:
                    self._log("WARNING", f"Không chụp được vùng OCR. Thử lại sau {retry_interval}s...")
                    self._release_display_if_allowed(cfg)
                    self._sleep_interruptible(retry_interval, break_on_pause=not manual_trigger)
                    continue

                if is_open_in_another_app(pre.banner_text):
                    if cfg.get("auto_click_retry_on_app_lock", True):
                        retry_boxes = ocr_backend.find_matching_boxes(
                            pre.banner_boxes, ["Thử lại", "Thir lai", "Retry"], exact_short=True
                        )
                        if retry_boxes:
                            rb = max(retry_boxes, key=lambda b: b.top_screen)
                            self._log(
                                "INFO",
                                f"[Bước A - Lần #{attempt}] Đoạn chat đang mở ở app khác -> tự bấm '{rb.text}' để chiếm lại...",
                            )
                            pyautogui.click(rb.cx_screen, rb.cy_screen)
                            time.sleep(2.0)
                            recap = self._capture_zones_safe(ocr_backend, cfg, prefer_mss=True, keep_display_held=True)
                            if recap:
                                pre = recap
                    if is_open_in_another_app(pre.banner_text) and cfg.get("auto_close_duplicate_codex_on_lock", True):
                        killed = cleanup_duplicate_codex_instances(win.pid, cfg)
                        if killed:
                            self._log(
                                "INFO",
                                f"[Bước A - Lần #{attempt}] Phát hiện ChatGPT.exe chạy trùng (PID {killed}) gây giữ khóa -> đã đóng bản trùng, thử bấm 'Thử lại'...",
                            )
                            time.sleep(1.5)
                            retry_boxes_2 = ocr_backend.find_matching_boxes(
                                pre.banner_boxes, ["Thử lại", "Thir lai", "Retry"], exact_short=True
                            )
                            if retry_boxes_2:
                                rb2 = max(retry_boxes_2, key=lambda b: b.top_screen)
                                pyautogui.click(rb2.cx_screen, rb2.cy_screen)
                                time.sleep(2.0)
                            recap2 = self._capture_zones_safe(ocr_backend, cfg, prefer_mss=True, keep_display_held=True)
                            if recap2:
                                pre = recap2
                    if is_open_in_another_app(pre.banner_text):
                        self._log(
                            "WARNING",
                            f"[Bước A - Lần #{attempt}] Đoạn chat đang mở trong ứng dụng khác -> chờ chu kỳ tiếp theo ({retry_interval}s)...",
                        )
                        self._maybe_save_failure_bundle(
                            ocr_backend, win, cfg, "stepA_app_lock", attempt, "Đang mở trong ứng dụng khác", pre
                        )
                        self._release_display_if_allowed(cfg)
                        self._sleep_interruptible(retry_interval, break_on_pause=not manual_trigger)
                        continue

                composer_ready = bool(
                    ocr_backend.find_matching_boxes(pre.input_boxes or pre.banner_boxes, placeholders, exact_short=False)
                )
                qsnap_now = read_codex_local_quota(cfg)
                telemetry_hard_locked = bool(
                    qsnap_now is not None
                    and not qsnap_now.primary_expired
                    and qsnap_now.primary_remaining_percent <= 0.0
                    and qsnap_now.primary_resets_at is not None
                    and (qsnap_now.primary_resets_at - datetime.datetime.now()).total_seconds() > 15
                )
                if telemetry_hard_locked:
                    rem_s = int((qsnap_now.primary_resets_at - datetime.datetime.now()).total_seconds())
                    self._log(
                        "INFO",
                        f"[Bước A - Lần #{attempt}] Telemetry báo 5h còn 0% (còn {rem_s}s tới {qsnap_now.primary_resets_at.strftime('%H:%M:%S')}), thử lại sau {retry_interval}s...",
                    )
                    self._release_display_if_allowed(cfg)
                    self._sleep_interruptible(retry_interval, break_on_pause=not manual_trigger)
                    continue

                locked, lock_reason = is_quota_locked(pre.banner_text, cfg)
                if locked:
                    future_ocr = has_future_ocr_reset(pre.banner_text, cfg)
                    can_probe_send = (not future_ocr) and (
                        composer_ready
                        or attempt >= 2
                        or (
                            qsnap_now is not None
                            and (qsnap_now.primary_expired or qsnap_now.primary_remaining_percent > 0.0)
                        )
                    )
                    if can_probe_send:
                        self._log(
                            "INFO",
                            f"[Bước A - Lần #{attempt}] Thấy thẻ/chữ quota cũ ({lock_reason}) nhưng đã qua giờ hồi hoặc ô nhập đã mở -> tiến hành gửi thử để xác minh thật!",
                        )
                    else:
                        self._log(
                            "INFO",
                            f"[Bước A - Lần #{attempt}] {target_app} chưa mở quota ({lock_reason}), thử lại sau {retry_interval}s...",
                        )
                        self._maybe_save_failure_bundle(
                            ocr_backend, win, cfg, "stepA_quota_lock", attempt, lock_reason, pre
                        )
                        self._release_display_if_allowed(cfg)
                        self._sleep_interruptible(retry_interval, break_on_pause=not manual_trigger)
                        continue

                # Kiểm tra mạng trước khi gửi lệnh để tránh gửi vào lúc mất mạng
                if not self.dry_run and cfg.get("check_internet_before_send", True) and not check_internet_connection():
                    self._log(
                        "WARNING",
                        f"[Bước B - Lần #{attempt}] Mất kết nối Internet -> chờ có mạng lại sau {retry_interval}s...",
                    )
                    self._release_display_if_allowed(cfg)
                    self._sleep_interruptible(retry_interval, break_on_pause=not manual_trigger)
                    continue

                # Bước B: Đã mở khóa -> Gửi prompt
                self._log("INFO", f"[Bước B - Lần #{attempt}] Không còn thẻ khóa chặn gửi -> đang dán & gửi prompt...")
                if self.dry_run:
                    self._log("INFO", f"[DRY-RUN] Giả lập gửi prompt '{prompt}' thành công.")
                    self.success_count += 1
                    self.history.add_record(target_app, reset_label, wake_label, attempt, "DRY-RUN", prompt)
                    if self.on_history_update:
                        self.on_history_update()
                    return True

                pre_activity_ts = get_codex_latest_activity_epoch(cfg)
                send_started_ts = time.time()
                sent_ok = ocr_backend.send_prompt_safe(prompt, placeholders)
                if sent_ok is False:
                    send_fail_streak += 1
                    self._log(
                        "WARNING",
                        f"[Bước B - Lần #{attempt}] Không gửi được (mất focus cửa sổ) -> thử lại sau {retry_interval}s...",
                    )
                    self._maybe_save_failure_bundle(
                        ocr_backend, win, cfg, "stepB_focus_lost", attempt, "Mất focus trước khi dán prompt", pre
                    )
                    self._release_display_if_allowed(cfg)
                    self._sleep_interruptible(retry_interval, break_on_pause=not manual_trigger)
                    continue

                # Bước C: Chờ 8-10s rồi xác nhận kép (OCR + Telemetry Codex)
                self._log("INFO", f"[Bước C - Lần #{attempt}] Chờ {verify_wait}s để xác nhận tin nhắn đã gửi...")
                sig = self._sleep_interruptible(verify_wait, break_on_pause=False)
                if sig == "stop":
                    return False

                win_after = find_codex_window(cfg)
                if win_after:
                    activate_window(win_after.hwnd)
                post = self._capture_zones_safe(ocr_backend, cfg, prefer_mss=True, keep_display_held=True)
                if not post:
                    self._log("WARNING", f"[Bước C] Không chụp được ảnh sau gửi. Thử lại sau {retry_interval}s...")
                    self._release_display_if_allowed(cfg)
                    self._sleep_interruptible(retry_interval, break_on_pause=not manual_trigger)
                    continue

                vr = evaluate_send_verification(pre, post, prompt, cfg)
                post_activity_ts = get_codex_latest_activity_epoch(cfg)
                post_qsnap = read_codex_local_quota(cfg)
                telemetry_turn_accepted = (
                    post_activity_ts > max(pre_activity_ts, send_started_ts - 2.0)
                    and not (
                        post_qsnap is not None
                        and bool(post_qsnap.rate_limit_reached_type)
                        and post_qsnap.event_timestamp.timestamp() >= send_started_ts - 2.0
                    )
                )
                verified_ok = vr.verified or (
                    telemetry_turn_accepted
                    and vr.input_cleared
                    and not has_future_ocr_reset(post.banner_text, cfg)
                )
                if verified_ok:
                    self.success_count += 1
                    via = "OCR" if vr.verified else "Telemetry + ô nhập trống"
                    self._log(
                        "INFO",
                        f"[THÀNH CÔNG #{self.success_count}] Đã xác nhận gửi tiếp tục thành công ({via}, sau {attempt} lần kiểm tra)!",
                    )
                    self.history.add_record(
                        target_app=target_app,
                        reset_time=reset_label,
                        wake_time=wake_label,
                        attempts=attempt,
                        status="THÀNH CÔNG",
                        note=prompt,
                    )
                    if self.on_history_update:
                        self.on_history_update()
                    self._notify(
                        "Đã gửi tiếp tục thành công!",
                        f"Phiên #{self.success_count} ({target_app}) đã tiếp tục công việc.",
                        "success",
                    )
                    return True

                self._log(
                    "WARNING",
                    f"[Bước C - Chưa đạt] {vr.detail}. Thử lại sau {retry_interval}s...",
                )
                send_fail_streak += 1
                self._maybe_save_failure_bundle(
                    ocr_backend, win_after or win, cfg, "stepC_verify_fail", attempt, vr.detail, post
                )
                if not self.dry_run and cfg.get("auto_recover_frozen_codex", True):
                    if send_fail_streak == 3:
                        rw = find_codex_window(cfg)
                        if rw:
                            activate_window(rw.hwnd)
                            if int(user32.GetForegroundWindow()) == int(rw.hwnd):
                                pyautogui.hotkey("ctrl", "r")
                                self._log(
                                    "INFO",
                                    "Đã gửi Ctrl+R làm mới giao diện Codex sau 3 lần gửi chưa phản hồi...",
                                )
                                self._sleep_interruptible(4.0, break_on_pause=False)
                    elif send_fail_streak == 5 and target_app.lower() == "codex":
                        rw = find_codex_window(cfg)
                        if rw:
                            self._log(
                                "WARNING",
                                "Codex vẫn chưa phản hồi sau 5 lần gửi -> khởi động lại sạch Codex 1 lần...",
                            )
                            try:
                                proc = psutil.Process(rw.pid)
                                children = proc.children(recursive=True)
                                for ch in children:
                                    try:
                                        ch.terminate()
                                    except Exception:
                                        pass
                                proc.terminate()
                                psutil.wait_procs(children + [proc], timeout=4.0)
                            except Exception:
                                pass
                            self._sleep_interruptible(2.0, break_on_pause=False)
                            self.ensure_target_ready(launch_if_missing=True)
                            self._sleep_interruptible(4.0, break_on_pause=False)
                self._release_display_if_allowed(cfg)
                self._sleep_interruptible(retry_interval, break_on_pause=not manual_trigger)

            return False
        finally:
            self._release_display_if_allowed(cfg)

    def _run_immediate_scan(self, ocr_backend: OCRBackend) -> None:
        cfg = self._get_cfg()
        self._log("INFO", "Đang quét OCR tức thì trên cửa sổ mục tiêu...")
        qsnap = self._refresh_local_quota(cfg)
        if qsnap is not None:
            w_part = (
                f" | Tuần còn {qsnap.secondary_remaining_percent:.0f}%"
                if qsnap.secondary_remaining_percent is not None
                else ""
            )
            r_part = qsnap.primary_resets_at.strftime("%H:%M:%S") if qsnap.primary_resets_at else "—"
            self._log(
                "INFO",
                f"Telemetry nội bộ: 5h còn {qsnap.primary_remaining_percent:.0f}% (hồi {r_part}){w_part}.",
            )
        win = find_codex_window(cfg)
        snap = self._capture_zones_safe(ocr_backend, cfg, prefer_mss=False)
        if not snap:
            self._record_diagnostic(None, win, None, False, "")
            self._log("WARNING", "Không tìm thấy hoặc không chụp được cửa sổ mục tiêu.")
            return
        lines = [ln for ln in snap.banner_text.splitlines() if ln.strip()]
        self._log(
            "INFO",
            f"Quét OCR xong ({snap.capture_source}): {len(lines)} dòng vùng thẻ nổi/nhập liệu.",
        )
        for ln in lines[:12]:
            self._log("INFO", f"  OCR> {ln}")
        notice = parse_quota_notice(snap.banner_text, cfg, resume_prompt=None)
        locked, reason = is_quota_locked(snap.banner_text, cfg)
        self._record_diagnostic(snap, win, notice, locked, reason)
        if notice and notice.hour is not None and notice.minute is not None:
            buf_s = int(cfg.get("buffer_seconds", 90))
            reset_dt, wake_dt = compute_wake_time(notice.hour, notice.minute, datetime.datetime.now(), buf_s)
            self._log(
                "INFO",
                f"Phát hiện quota ({notice.matched_keyword}): hồi {reset_dt.strftime('%H:%M')} -> dự kiến chạy {wake_dt.strftime('%H:%M:%S')}.",
            )
        elif notice and notice.relative_seconds:
            buf_s = int(cfg.get("buffer_seconds", 90))
            wake_dt = datetime.datetime.now() + datetime.timedelta(seconds=notice.relative_seconds + buf_s)
            self._log(
                "INFO",
                f"Phát hiện quota ({notice.matched_keyword}): hồi sau {notice.relative_seconds // 60} phút -> dự kiến chạy {wake_dt.strftime('%H:%M:%S')}.",
            )
        else:
            if locked:
                self._log("INFO", f"Phát hiện trạng thái khóa quota: {reason}")
            else:
                self._log("INFO", "Không thấy thẻ báo hết quota ở vùng nửa dưới cửa sổ.")

    def _loop(self) -> None:
        ocr_backend = OCRBackend(self._get_cfg(), self.logger)
        self._apply_keep_awake()

        init_cfg = self._get_cfg()
        if (
            init_cfg.get("auto_open_codex_on_startup", True)
            and not self._pause_event.is_set()
            and str(init_cfg.get("send_method") or "auto").strip().lower() != "cli_only"
        ):
            app_name = str(init_cfg.get("target_app") or "Codex")
            self._status("STARTING", f"Đang mở {app_name}...", "Tự động khôi phục / khởi chạy cửa sổ mục tiêu", None)
            ok, msg = self.ensure_target_ready(launch_if_missing=True)
            self._log("INFO" if ok else "WARNING", msg)
            target_chat = str(init_cfg.get("target_chat_name") or "").strip()
            if ok and target_chat:
                win = find_codex_window(init_cfg)
                if win:
                    ok_chat, chat_msg = ocr_backend.ensure_target_chat_selected(win, target_chat)
                    self._log("INFO" if ok_chat else "WARNING", chat_msg)

        self._status("WATCHING", "Đang canh quota", "Khởi động bộ quét kép (Telemetry + OCR)...", None)
        self._refresh_local_quota(init_cfg)

        last_handled_hm: tuple[int, int] | None = None
        last_handled_at: datetime.datetime | None = None
        last_handled_reset_epoch: int | None = None
        banner_cleared_since_action = True

        try:
            while not self._stop_event.is_set():
                cfg = self._get_cfg()
                ocr_backend.config = cfg
                self._apply_keep_awake()

                if self._send_now_event.is_set():
                    self._send_now_event.clear()
                    self._log("INFO", "Người dùng bấm [Thử gửi lệnh ngay]...")
                    self._run_verify_until_success(
                        ocr_backend,
                        reset_label="Thủ công",
                        wake_label=datetime.datetime.now().strftime("%H:%M:%S"),
                        manual_trigger=True,
                    )
                    if self._pause_event.is_set():
                        self._status("PAUSED", "Đã tạm dừng", "Bấm 'Bật canh' để tiếp tục theo dõi", None)
                    else:
                        self._status("WATCHING", "Đang canh quota", "Đã quay lại canh bình thường", None)
                    continue

                if self._scan_now_event.is_set():
                    self._scan_now_event.clear()
                    self._run_immediate_scan(ocr_backend)
                    continue

                if self._pause_event.is_set():
                    self._status("PAUSED", "Đã tạm dừng", "Bấm 'Bật canh' để tiếp tục theo dõi", None)
                    self._sleep_interruptible(0.5)
                    continue

                if self.is_cli_turn_running():
                    self._refresh_local_quota(cfg)
                    self._status(
                        "CLI_RUNNING",
                        "Codex CLI đang chạy ngầm",
                        f"Đang thực thi trên: {self._active_cli_thread_label}",
                        None,
                    )
                    self._sleep_interruptible(max(5, int(cfg.get("poll_interval_seconds", 15))), break_on_pause=True)
                    continue

                poll_interval = max(3, int(cfg.get("poll_interval_seconds", 15)))
                buffer_seconds = max(0, int(cfg.get("buffer_seconds", 90)))
                max_retries = int(cfg.get("max_retries", 10))
                stale_ignore_min = max(1, int(cfg.get("stale_banner_ignore_minutes", 15)))
                fallback_wait_min = max(1, int(cfg.get("fallback_wait_minutes", 5)))
                cooldown = max(3, int(cfg.get("post_action_cooldown_seconds", 15)))

                qsnap = self._refresh_local_quota(cfg)
                now = datetime.datetime.now()
                local_trig, local_reset_dt, local_reason, local_epoch = evaluate_local_quota_trigger(
                    qsnap, cfg, now, last_handled_reset_epoch
                )

                win_now = find_codex_window(cfg)
                snap = self._capture_zones_safe(ocr_backend, cfg, prefer_mss=False)
                if not snap and not local_trig:
                    app_name = str(cfg.get("target_app") or "Codex")
                    self._record_diagnostic(None, win_now, None, False, "")
                    s_method = str(cfg.get("send_method") or "auto").strip().lower()
                    if (
                        qsnap is not None
                        and app_name.lower() == "codex"
                        and s_method in ("auto", "cli_only")
                        and discover_codex_cli_executable(cfg)
                    ):
                        self._status(
                            "WATCHING",
                            "Đang canh quota",
                            f"Telemetry • 5h còn {qsnap.primary_remaining_percent:.0f}% • Sẵn sàng Zero-UI CLI",
                            None,
                        )
                    else:
                        self._status("WAITING_WINDOW", f"Chưa thấy {app_name}", "Đang chờ cửa sổ mở...", None)
                    self._sleep_interruptible(poll_interval, break_on_pause=True)
                    continue

                notice = parse_quota_notice(snap.banner_text, cfg, resume_prompt=None) if snap else None
                # Ignore vague untimed OCR quota hits when local Codex telemetry proves >15% quota remains
                if (
                    notice is not None
                    and notice.hour is None
                    and notice.minute is None
                    and not notice.relative_seconds
                    and qsnap is not None
                    and not qsnap.primary_expired
                    and qsnap.primary_remaining_percent > 15.0
                    and not qsnap.rate_limit_reached_type
                ):
                    notice = None
                locked_now, lock_reason_now = is_quota_locked(snap.banner_text, cfg) if snap else (False, "")
                self._record_diagnostic(snap, win_now, notice, locked_now, lock_reason_now)

                reset_dt: datetime.datetime | None = None
                active_reset_epoch: int | None = None
                is_preemptive_threshold = False

                if notice:
                    if (
                        not banner_cleared_since_action
                        and notice.hour is not None
                        and notice.minute is not None
                        and last_handled_hm == (notice.hour, notice.minute)
                        and last_handled_at is not None
                        and (now - last_handled_at).total_seconds() < stale_ignore_min * 60
                    ):
                        self._sleep_interruptible(poll_interval, break_on_pause=True)
                        continue

                    if notice.hour is not None and notice.minute is not None:
                        reset_dt, wake_dt = compute_wake_time(notice.hour, notice.minute, now, buffer_seconds=buffer_seconds)
                        # Upgrade to exact second-level reset timestamp from local telemetry if close (<= 180s)
                        if (
                            qsnap is not None
                            and qsnap.primary_resets_at is not None
                            and not qsnap.primary_expired
                            and abs((qsnap.primary_resets_at - reset_dt).total_seconds()) <= 180
                        ):
                            reset_dt = qsnap.primary_resets_at
                            wake_dt = reset_dt + datetime.timedelta(seconds=buffer_seconds)
                            active_reset_epoch = qsnap.primary_resets_epoch
                        reset_str = reset_dt.strftime("%H:%M:%S")
                        wake_str = wake_dt.strftime("%H:%M:%S")
                        self._log(
                            "INFO",
                            f"PHÁT HIỆN HẾT QUOTA ({notice.matched_keyword}) -> Giờ hồi: {reset_str} | Hẹn chạy (+{buffer_seconds}s): {wake_str}",
                        )
                    elif notice.relative_seconds and notice.relative_seconds > 0:
                        reset_dt = now + datetime.timedelta(seconds=notice.relative_seconds)
                        wake_dt = reset_dt + datetime.timedelta(seconds=buffer_seconds)
                        reset_str = reset_dt.strftime("%H:%M:%S")
                        wake_str = wake_dt.strftime("%H:%M:%S")
                        self._log(
                            "INFO",
                            f"PHÁT HIỆN HẾT QUOTA ({notice.matched_keyword}) -> Hồi sau {notice.relative_seconds // 60}p ({reset_str}) | Hẹn chạy (+{buffer_seconds}s): {wake_str}",
                        )
                    else:
                        wake_dt = now + datetime.timedelta(minutes=fallback_wait_min) + datetime.timedelta(seconds=buffer_seconds)
                        reset_str = f"+{fallback_wait_min}p"
                        wake_str = wake_dt.strftime("%H:%M:%S")
                        self._log(
                            "INFO",
                            f"PHÁT HIỆN HẾT QUOTA ({notice.matched_keyword}) không rõ HH:MM -> Chờ đến {wake_str}.",
                        )
                elif local_trig and local_reset_dt is not None:
                    reset_dt = local_reset_dt
                    wake_dt = reset_dt + datetime.timedelta(seconds=buffer_seconds)
                    active_reset_epoch = local_epoch
                    is_preemptive_threshold = bool(
                        qsnap is not None
                        and qsnap.primary_remaining_percent > 0.0
                        and not qsnap.rate_limit_reached_type
                    )
                    reset_str = reset_dt.strftime("%H:%M:%S")
                    wake_str = wake_dt.strftime("%H:%M:%S")
                    self._log(
                        "INFO",
                        f"PHÁT HIỆN NGƯỠNG HẠN MỨC ({local_reason}) -> Giờ hồi chính xác: {reset_str} | Hẹn chạy (+{buffer_seconds}s): {wake_str}",
                    )
                else:
                    banner_cleared_since_action = True
                    if snap and is_open_in_another_app(snap.banner_text):
                        sub_txt = "Lưu ý: đoạn chat đang mở ở ứng dụng khác"
                    elif qsnap is not None:
                        src_label = snap.capture_source if snap else "Telemetry"
                        sub_txt = f"{src_label} • 5h còn {qsnap.primary_remaining_percent:.0f}% • Chưa chạm ngưỡng"
                    else:
                        sub_txt = f"Quét {snap.capture_source if snap else 'OCR'} • Chưa thấy hết quota"
                    self._status("WATCHING", "Đang canh quota", sub_txt, None)
                    self._sleep_interruptible(poll_interval, break_on_pause=True)
                    continue

                self._notify(
                    "Đã hẹn giờ hồi quota!",
                    f"Giờ hồi: {reset_str} • Tự gửi tiếp lúc {wake_str}",
                    "quota",
                )

                # Đếm ngược tới wake_dt (tối ưu điện năng: Eco plan + ép tắt màn hình + tùy chọn ngủ thật S3)
                self._release_display_if_allowed(cfg)
                wake_before_s = max(5.0, float(cfg.get("wake_display_before_reset_seconds", 30)))
                woke_before_reset = False
                canceled_by_telemetry = False
                eco_entered = False
                s3_slept_this_cycle = False
                monitor_off_input_tick: int | None = None
                active_buffer_s = buffer_seconds
                last_live_refresh = time.monotonic()
                try:
                    while not self._stop_event.is_set():
                        if self._pause_event.is_set() or self._send_now_event.is_set():
                            break
                        if self._scan_now_event.is_set():
                            self._scan_now_event.clear()
                            self._run_immediate_scan(ocr_backend)
                        cur_cfg = self._get_cfg()
                        cfg_buf = max(0, int(cur_cfg.get("buffer_seconds", buffer_seconds)))
                        if reset_dt is not None and cfg_buf != active_buffer_s:
                            active_buffer_s = cfg_buf
                            buffer_seconds = cfg_buf
                            wake_dt = reset_dt + datetime.timedelta(seconds=cfg_buf)
                            wake_str = wake_dt.strftime("%H:%M:%S")
                            self._log("INFO", f"Đã cập nhật buffer mới (+{cfg_buf}s) -> hẹn gửi lúc {wake_str}.")
                        if not cur_cfg.get("eco_power_plan_in_countdown", True) and self.power_plan.saved_guid:
                            ok_r, msg_r = self.power_plan.restore_original_plan()
                            eco_entered = False
                            if msg_r:
                                self._log("INFO" if ok_r else "WARNING", msg_r)
                        if time.monotonic() - last_live_refresh >= 15.0:
                            last_live_refresh = time.monotonic()
                            qsnap_live = self._refresh_local_quota(cur_cfg)
                            if is_preemptive_threshold:
                                if should_cancel_preemptive_countdown(qsnap_live, cur_cfg):
                                    self._log(
                                        "INFO",
                                        "Hủy đếm ngược chủ động do ngưỡng % thay đổi hoặc hạn mức đã được đặt lại.",
                                    )
                                    canceled_by_telemetry = True
                                    break
                        rem = (wake_dt - datetime.datetime.now()).total_seconds()
                        if rem <= 0:
                            break

                        if not self.dry_run and rem > 120:
                            if not eco_entered and cur_cfg.get("eco_power_plan_in_countdown", True):
                                eco_entered = True
                                ok_eco, msg_eco = self.power_plan.enter_eco_mode()
                                if msg_eco:
                                    self._log("INFO" if ok_eco else "WARNING", msg_eco)

                            if (
                                cur_cfg.get("s3_sleep_wake_in_countdown", False)
                                and not s3_slept_this_cycle
                                and rem > max(5, int(cur_cfg.get("s3_sleep_min_wait_minutes", 15))) * 60
                                and get_user_idle_seconds() >= 45.0
                            ):
                                lead_s = max(60, int(cur_cfg.get("s3_wake_lead_seconds", 120)))
                                sleep_dur = rem - lead_s
                                if sleep_dur >= 60:
                                    s3_slept_this_cycle = True
                                    self._status(
                                        "SLEEPING",
                                        "Đang ngủ S3 tiết kiệm điện",
                                        f"Tự tỉnh trước giờ hồi {lead_s}s • Hồi lúc {reset_str}",
                                        wake_dt,
                                    )
                                    self.keep_awake.disable()
                                    ok_s3, msg_s3 = sleep_pc_with_wake_timer(sleep_dur, self.logger)
                                    self._log("INFO" if ok_s3 else "WARNING", msg_s3)
                                    self.power_plan.restore_original_plan()
                                    eco_entered = False
                                    self._apply_keep_awake(force_display_on=False)
                                    if ok_s3 and cur_cfg.get("check_internet_before_send", True):
                                        net_deadline = time.monotonic() + 20.0
                                        while time.monotonic() < net_deadline and not self._stop_event.is_set():
                                            if check_internet_connection(timeout=1.8):
                                                break
                                            self._sleep_interruptible(2.0, break_on_pause=False)
                                    continue

                            idle_off_s = max(30, int(cur_cfg.get("force_display_off_idle_seconds", 180)))
                            cur_tick = get_last_input_tick()
                            if (
                                cur_cfg.get("allow_display_off_while_waiting", True)
                                and cur_cfg.get("force_display_off_in_countdown", True)
                                and get_user_idle_seconds() >= idle_off_s
                                and cur_tick != monitor_off_input_tick
                            ):
                                if self.keep_awake.turn_off_monitor_now():
                                    monitor_off_input_tick = cur_tick
                                    self._log(
                                        "INFO",
                                        f"Máy rỗi {idle_off_s}s -> đã ép tắt màn hình để tiết kiệm điện (SC_MONITORPOWER).",
                                    )

                        if (
                            cur_cfg.get("allow_display_off_while_waiting", True)
                            and not woke_before_reset
                            and rem <= wake_before_s
                        ):
                            woke_before_reset = True
                            self.power_plan.restore_original_plan()
                            self._wake_display_if_needed(cur_cfg, f"trước giờ hồi quota {int(wake_before_s)}s", force=True)
                        self._apply_keep_awake(force_display_on=woke_before_reset)
                        if reset_dt is not None and datetime.datetime.now() >= reset_dt:
                            self._status(
                                "BUFFER",
                                "Đang chờ đệm an toàn",
                                f"Đã qua giờ hồi {reset_str} • Chờ +{buffer_seconds}s buffer (bấm 'Gửi ngay' để gửi luôn)",
                                wake_dt,
                            )
                        else:
                            self._status(
                                "COUNTDOWN",
                                "Đang đếm ngược hồi quota",
                                f"Hồi lúc {reset_str} • Bắt đầu kiểm tra lúc {wake_str}",
                                wake_dt,
                            )
                        self._sleep_interruptible(min(1.0, rem), break_on_pause=True)
                finally:
                    self.power_plan.restore_original_plan()

                if self._stop_event.is_set():
                    break
                if self._pause_event.is_set() or self._send_now_event.is_set() or canceled_by_telemetry:
                    continue

                # Đếm ngược về 0 -> Vào chu kỳ Verify-until-Success
                ok = self._run_verify_until_success(ocr_backend, reset_str, wake_str, manual_trigger=False)
                if ok:
                    if notice is not None and notice.hour is not None and notice.minute is not None:
                        last_handled_hm = (notice.hour, notice.minute)
                    if active_reset_epoch is not None:
                        last_handled_reset_epoch = active_reset_epoch
                    last_handled_at = datetime.datetime.now()
                    banner_cleared_since_action = False
                    if max_retries > 0 and self.success_count >= max_retries:
                        self._log("INFO", f"Đã hoàn thành giới hạn {max_retries} phiên. Chuyển sang Tạm dừng.")
                        self.pause()
                        continue
                self._sleep_interruptible(cooldown, break_on_pause=True)
        finally:
            self.power_plan.restore_original_plan()
            self.keep_awake.disable()
            ocr_backend.close()
            self.is_running = False
            self._log("INFO", "WatcherEngine đã dừng và tắt chống Sleep.")


def countdown_until(
    wake_dt: datetime.datetime,
    keep_awake: KeepAwake,
    keep_display: bool,
    logger: logging.Logger,
) -> None:
    """Display a live single-line countdown until wake_dt while preventing sleep."""
    last_refresh = 0.0
    while True:
        now = datetime.datetime.now()
        remaining = (wake_dt - now).total_seconds()
        if remaining <= 0:
            break
        if time.monotonic() - last_refresh >= 30.0:
            keep_awake.enable(keep_display=keep_display)
            last_refresh = time.monotonic()
        hrs = int(remaining // 3600)
        mins = int((remaining % 3600) // 60)
        secs = int(remaining % 60)
        print(
            f"\r[Đang đếm ngược] Còn {hrs:02d}:{mins:02d}:{secs:02d} -> mở khóa lúc {wake_dt.strftime('%H:%M:%S')} (giữ máy thức)   ",
            end="",
            flush=True,
        )
        time.sleep(min(1.0, remaining))
    print("", flush=True)
    logger.info("Đã đến mốc hồi quota + buffer (%s).", wake_dt.strftime("%Y-%m-%d %H:%M:%S"))


def perform_resume_action(backend: BaseBackend, config: dict[str, Any], logger: logging.Logger, dry_run: bool) -> bool:
    """Try clicking a Retry/Continue button first; otherwise type resume_prompt into input."""
    retry_labels = config.get("retry_button_labels", DEFAULT_CONFIG["retry_button_labels"])
    placeholders = config.get("input_placeholders", DEFAULT_CONFIG["input_placeholders"])
    prompt = config.get("resume_prompt", DEFAULT_CONFIG["resume_prompt"])

    if dry_run:
        logger.info("[DRY-RUN] Sẽ tìm nút %s; nếu không có sẽ nhập prompt '%s'.", retry_labels, prompt)
        return True

    clicked = backend.click_retry_button(retry_labels)
    if clicked:
        logger.info("Đã bấm nút khôi phục: '%s'.", clicked)
        return True

    logger.info("Không thấy nút Thử lại/Tiếp tục -> nhập prompt vào ô chat...")
    sent = backend.send_prompt(prompt, placeholders)
    if sent:
        logger.info("Đã gửi prompt tiếp tục thành công: '%s'.", prompt)
        return True

    logger.warning("Không gửi được prompt qua backend '%s'.", backend.name)
    return False


def run_dump_uia(config: dict[str, Any], logger: logging.Logger) -> int:
    """Dump all deep UIA text nodes from Codex window and diagnose whether quota text is exposed."""
    uia = UIABackend(config, logger)
    try:
        win, details, full_text = uia.dump_all_text()
        if not win:
            log_desktop_diagnostic(config, logger)
            return 2

        logger.info(
            "UIA dump cửa sổ '%s' (HWND=%s, PID=%s): %d node có text, tổng %d ký tự.",
            win.title,
            win.hwnd,
            win.pid,
            len(details),
            len(full_text),
        )
        print("\n=== TOÀN BỘ TEXT UIA ĐỌC ĐƯỢC (KHÔNG GIỚI HẠN DEPTH) ===")
        for idx, (depth, ctype, txt) in enumerate(details, start=1):
            print(f"  [{idx:03d}] depth={depth:02d} {ctype}: {txt}")
        print("=== HẾT UIA DUMP ===\n")

        norm = normalize_text(full_text)
        notice = parse_quota_notice(full_text, config, resume_prompt=config.get("resume_prompt"))
        has_quota_hint = bool(notice) or ("het luot su dung" in norm) or ("03:53" in norm)
        if has_quota_hint:
            logger.info("KẾT LUẬN UIA: Có nhìn thấy nội dung thông báo quota bên trong UIA tree.")
        else:
            logger.warning(
                "KẾT LUẬN UIA: KHÔNG thấy 'hết lượt sử dụng' hay mốc giờ quota trong UIA tree -> UIA chỉ đọc được vỏ app/sidebar, cần dùng OCR (Cách 3)!"
            )
        return 0
    finally:
        uia.close()


def run_test_read(config: dict[str, Any], logger: logging.Logger, forced_backend: str | None) -> int:
    """Probe backend, print ALL extracted text from Codex window, detect quota & UI targets."""
    backend = select_backend(config, logger, forced=forced_backend)
    if not backend:
        log_desktop_diagnostic(config, logger)
        return 2

    try:
        text = backend.read_text()
        lines = [line for line in text.splitlines() if line.strip()]
        ocr_ref = backend.ocr if isinstance(backend, HybridBackend) else (backend if isinstance(backend, OCRBackend) else None)
        src_note = f", nguồn={ocr_ref.last_capture_source}" if ocr_ref and ocr_ref.last_capture_source else ""
        logger.info("Đọc thành công qua '%s'%s: %d dòng, %d ký tự.", backend.name.upper(), src_note, len(lines), len(text))

        print("\n=== TOÀN BỘ TEXT ĐỌC ĐƯỢC TỪ CODEX ===")
        print("\n".join(lines) if lines else "(Trống)")
        print("=== HẾT TEXT ===\n")

        if ocr_ref and ocr_ref.last_boxes:
            retry_boxes = ocr_ref.find_matching_boxes(
                ocr_ref.last_boxes, config.get("retry_button_labels", DEFAULT_CONFIG["retry_button_labels"]), exact_short=True
            )
            input_boxes = ocr_ref.find_matching_boxes(
                ocr_ref.last_boxes, config.get("input_placeholders", DEFAULT_CONFIG["input_placeholders"]), exact_short=False
            )
            if retry_boxes:
                rb = max(retry_boxes, key=lambda b: b.top_screen)
                logger.info("Tìm thấy nút khôi phục (OCR): '%s' tại (%d, %d).", rb.text, rb.cx_screen, rb.cy_screen)
            else:
                logger.info("Không thấy nút Thử lại/Tiếp tục trong OCR -> sẽ dùng ô nhập liệu.")
            if input_boxes:
                ib = max(input_boxes, key=lambda b: b.top_screen)
                logger.info("Tìm thấy ô nhập liệu (OCR): '%s' tại (%d, %d).", ib.text, ib.cx_screen, ib.cy_screen)

        notice = parse_quota_notice(text, config, resume_prompt=config.get("resume_prompt"))
        if notice:
            logger.info(
                "PHÁT HIỆN HẾT QUOTA: keyword='%s', raw_time='%s', parsed=%s:%s",
                notice.matched_keyword,
                notice.raw_time_str,
                f"{notice.hour:02d}" if notice.hour is not None else "None",
                f"{notice.minute:02d}" if notice.minute is not None else "None",
            )
            if notice.hour is not None and notice.minute is not None:
                buffer_s = int(config.get("buffer_seconds", 90))
                reset_dt, wake_dt = compute_wake_time(
                    notice.hour,
                    notice.minute,
                    datetime.datetime.now(),
                    buffer_s,
                )
                logger.info(
                    "Bắt đúng giờ hồi=%s | Hẹn giờ chạy tiếp (+%ds buffer)=%s",
                    reset_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    buffer_s,
                    wake_dt.strftime("%Y-%m-%d %H:%M:%S"),
                )
        else:
            logger.info("Hiện tại không thấy thông báo hết quota trong cửa sổ Codex.")
        return 0
    finally:
        backend.close()


def run_watch_loop(config: dict[str, Any], logger: logging.Logger, forced_backend: str | None, dry_run: bool) -> int:
    """Main monitoring loop: scan every poll_interval_seconds, countdown on quota, resume, repeat."""
    backend = select_backend(config, logger, forced=forced_backend)
    if not backend:
        log_desktop_diagnostic(config, logger)
        return 2

    poll_interval = max(3, int(config.get("poll_interval_seconds", 15)))
    buffer_seconds = max(0, int(config.get("buffer_seconds", 90)))
    max_retries = int(config.get("max_retries", 10))
    cooldown = max(3, int(config.get("post_action_cooldown_seconds", 15)))
    stale_ignore_min = max(1, int(config.get("stale_banner_ignore_minutes", 15)))
    fallback_wait_min = max(1, int(config.get("fallback_wait_minutes", 5)))
    keep_display = bool(config.get("keep_display_on", True))
    resume_prompt = str(config.get("resume_prompt", DEFAULT_CONFIG["resume_prompt"]))

    keep_awake = KeepAwake()
    res_awake = keep_awake.enable(keep_display=keep_display)
    logger.info(
        "Bật chống Sleep Windows (SetThreadExecutionState=%s, keep_display=%s). Quét mỗi %ds, buffer +%ds, max_retries=%s.",
        hex(res_awake),
        keep_display,
        poll_interval,
        buffer_seconds,
        max_retries if max_retries > 0 else "không giới hạn",
    )

    resume_count = 0
    last_handled_hm: tuple[int, int] | None = None
    last_handled_at: datetime.datetime | None = None
    banner_cleared_since_action = True
    uia_empty_streak = 0
    min_uia_chars = int(config.get("uia_min_text_chars", 50))
    allow_auto_fallback = (forced_backend or config.get("backend") or "auto").lower() == "auto"

    try:
        while True:
            keep_awake.enable(keep_display=keep_display)
            try:
                text = backend.read_text()
            except Exception as e:
                logger.warning("Lỗi khi đọc bằng '%s': %s. Thử chọn lại backend...", backend.name, e)
                backend.close()
                backend = select_backend(config, logger, forced=forced_backend)
                if not backend:
                    log_desktop_diagnostic(config, logger)
                    time.sleep(poll_interval)
                    continue
                text = backend.read_text()

            if backend.name == "uia" and allow_auto_fallback:
                if len(text.strip()) <= min_uia_chars:
                    uia_empty_streak += 1
                    if uia_empty_streak >= 2:
                        logger.warning(
                            "UIA chỉ đọc được %d ký tự trong %d lần quét liên tiếp -> tự chuyển sang CDP/OCR.",
                            len(text.strip()),
                            uia_empty_streak,
                        )
                        fallback_backend = select_backend(config, logger, forced=None, exclude={"uia"})
                        if fallback_backend:
                            backend.close()
                            backend = fallback_backend
                            uia_empty_streak = 0
                            text = backend.read_text()
                else:
                    uia_empty_streak = 0

            notice = parse_quota_notice(text, config, resume_prompt=resume_prompt)
            if not notice:
                banner_cleared_since_action = True
                logger.info("Đang theo dõi (%s) - chưa thấy thông báo hết quota.", backend.name.upper())
                time.sleep(poll_interval)
                continue

            now = datetime.datetime.now()
            if (
                not banner_cleared_since_action
                and notice.hour is not None
                and notice.minute is not None
                and last_handled_hm == (notice.hour, notice.minute)
                and last_handled_at is not None
                and (now - last_handled_at).total_seconds() < stale_ignore_min * 60
            ):
                logger.info(
                    "Bỏ qua banner cũ %02d:%02d (chưa biến mất sau lần resume vừa rồi).",
                    notice.hour,
                    notice.minute,
                )
                time.sleep(poll_interval)
                continue

            if notice.hour is not None and notice.minute is not None:
                reset_dt, wake_dt = compute_wake_time(notice.hour, notice.minute, now, buffer_seconds=buffer_seconds)
                logger.info(
                    "PHÁT HIỆN HẾT QUOTA (%s) -> Giờ hồi: %s | Giờ chạy (+%ds): %s",
                    notice.matched_keyword,
                    reset_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    buffer_seconds,
                    wake_dt.strftime("%Y-%m-%d %H:%M:%S"),
                )
            else:
                wake_dt = now + datetime.timedelta(minutes=fallback_wait_min) + datetime.timedelta(seconds=buffer_seconds)
                logger.info(
                    "PHÁT HIỆN HẾT QUOTA (%s) nhưng không rõ HH:MM -> Chờ dự phòng %d phút +%ds đến %s.",
                    notice.matched_keyword,
                    fallback_wait_min,
                    buffer_seconds,
                    wake_dt.strftime("%Y-%m-%d %H:%M:%S"),
                )

            countdown_until(wake_dt, keep_awake, keep_display, logger)
            ok = perform_resume_action(backend, config, logger, dry_run=dry_run)
            if ok:
                resume_count += 1
                last_handled_hm = (notice.hour, notice.minute) if notice.hour is not None and notice.minute is not None else None
                last_handled_at = datetime.datetime.now()
                banner_cleared_since_action = False
                logger.info("Hoàn tất lần tự tiếp tục #%d/%s.", resume_count, max_retries if max_retries > 0 else "∞")
                if max_retries > 0 and resume_count >= max_retries:
                    logger.info("Đã đạt giới hạn max_retries=%d. Dừng watcher.", max_retries)
                    return 0
            time.sleep(cooldown)
    except KeyboardInterrupt:
        logger.info("Người dùng nhấn Ctrl+C. Đang dừng watcher...")
        return 0
    finally:
        keep_awake.disable()
        backend.close()
        logger.info("Đã tắt chế độ giữ máy thức và giải phóng tài nguyên.")


def main(argv: list[str] | None = None) -> int:
    init_dpi_awareness()
    parser = argparse.ArgumentParser(description="Tự động canh hồi quota cho Codex Desktop trên Windows.")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="Đường dẫn file config.json")
    parser.add_argument(
        "--mode",
        "--backend",
        dest="mode",
        choices=["ocr", "hybrid", "auto", "uia", "cdp"],
        help="Ép chọn chế độ/backend (mặc định đọc từ config.json)",
    )
    parser.add_argument("--test-once", "--test-read", dest="test_once", action="store_true", help="Quét thử 1 lần rồi thoát")
    parser.add_argument("--dump-uia", action="store_true", help="In toàn bộ cây text UIA không giới hạn depth để chẩn đoán")
    parser.add_argument("--dry-run", action="store_true", help="Canh và đếm ngược nhưng không click/gửi phím thật")
    args = parser.parse_args(argv)

    config = load_config(Path(args.config))
    logger = setup_logging(config.get("log_file"))

    if args.dump_uia:
        return run_dump_uia(config, logger)
    if args.test_once:
        return run_test_read(config, logger, args.mode)
    return run_watch_loop(config, logger, args.mode, args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
