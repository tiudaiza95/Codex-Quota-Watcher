import datetime
import json
import logging
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import codex_quota_watcher as cw
import codex_watcher_gui as cgui


class QuotaParserTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = dict(cw.DEFAULT_CONFIG)

    def test_vietnamese_diacritics_variants(self) -> None:
        cases = [
            ("Bạn đã đạt giới hạn sử dụng. Đặt lại vào 03:53.", 3, 53),
            ("Hết lượt sử dụng, thử lại vào 23:15 để tiếp tục.", 23, 15),
            ("Bạn đã đạt đến giới hạn sử dụng. Thử lại lúc 3:53 CH.", 15, 53),
            ("Hết giới hạn sử dụng. Đặt lại vào 03h53.", 3, 53),
        ]
        for text, exp_h, exp_m in cases:
            with self.subTest(text=text):
                notice = cw.parse_quota_notice(text, self.cfg)
                self.assertIsNotNone(notice)
                self.assertEqual((notice.hour, notice.minute), (exp_h, exp_m))

    def test_english_variants(self) -> None:
        cases = [
            ("You've hit your usage limit. Try again at 3:53 AM.", 3, 53),
            ("Usage limit reached. Resets at 14:30.", 14, 30),
            ("Rate limit reached. Try again at 11:05 PM.", 23, 5),
            ("You reached your limit, resets at 12:10 AM.", 0, 10),
        ]
        for text, exp_h, exp_m in cases:
            with self.subTest(text=text):
                notice = cw.parse_quota_notice(text, self.cfg)
                self.assertIsNotNone(notice)
                self.assertEqual((notice.hour, notice.minute), (exp_h, exp_m))

    def test_unaccented_ocr_noisy_vietnamese(self) -> None:
        text = "Ban da dat gioi han su dung. Dat lai vao 03.53"
        notice = cw.parse_quota_notice(text, self.cfg)
        self.assertIsNotNone(notice)
        self.assertEqual((notice.hour, notice.minute), (3, 53))

    def test_space_dropped_ocr_strings(self) -> None:
        cases = [
            "Hạn mức của bạn sẽ được đặt lại vào 03:53",
            "Hanmuccuabansedudcdatlaivao03:53",
            "Hanmtfccuabansedugcdatlaivao03:53",
        ]
        now = datetime.datetime(2026, 11, 29, 0, 58, 0)
        for text in cases:
            with self.subTest(text=text):
                notice = cw.parse_quota_notice(text, self.cfg)
                self.assertIsNotNone(notice, f"Failed on: {text!r}")
                self.assertEqual((notice.hour, notice.minute), (3, 53))
                reset_dt, wake_dt = cw.compute_wake_time(notice.hour, notice.minute, now, buffer_seconds=90)
                self.assertEqual(reset_dt.strftime("%H:%M:%S"), "03:53:00")
                self.assertEqual(wake_dt.strftime("%H:%M:%S"), "03:54:30")

    def test_default_mode_is_ocr_and_hybrid_falls_back(self) -> None:
        logger = logging.getLogger("test_mode")
        loaded = cw.load_config(Path(__file__).resolve().parent / "config.json")
        self.assertEqual(cw.get_configured_mode(loaded), "ocr")

        fake_win = cw.WindowInfo(
            hwnd=12345,
            pid=14828,
            process_name="ChatGPT.exe",
            exe_path="C:\\Program Files\\WindowsApps\\OpenAI.Codex\\app\\ChatGPT.exe",
            title="ChatGPT",
            class_name="Chrome_WidgetWin_1",
            rect=(0, 0, 1920, 1040),
            is_minimized=False,
        )
        with mock.patch.object(cw.OCRBackend, "probe", return_value=(True, "OCR ready")):
            selected = cw.select_backend(loaded, logger)
        self.assertIsNotNone(selected)
        self.assertEqual(selected.name, "ocr")

        # Hybrid mode: UIA returns 544 chars of sidebar/chrome text without quota, OCR catches banner
        hybrid = cw.HybridBackend(loaded, logger)
        with mock.patch.object(hybrid.ocr, "probe", return_value=(True, "OCR ready")):
            with mock.patch.object(hybrid.uia, "probe", return_value=(True, "39 nodes / 544 chars")):
                ok, _ = hybrid.probe()
        self.assertTrue(ok)
        shell_only_uia = "\n".join([f"Sidebar thread item {i}" for i in range(25)])
        ocr_banner = "Ban da het ludt su dung Codex va Cong viec - Han muc cua ban se dudc dat lai vao 03:53"
        with mock.patch("codex_quota_watcher.find_codex_window", return_value=fake_win):
            with mock.patch.object(hybrid.uia, "read_text", return_value=shell_only_uia):
                with mock.patch.object(hybrid.ocr, "read_text", return_value=ocr_banner):
                    combined = hybrid.read_text()
        notice = cw.parse_quota_notice(combined, loaded)
        self.assertIsNotNone(notice)
        self.assertEqual((notice.hour, notice.minute), (3, 53))
        _, wake_dt = cw.compute_wake_time(notice.hour, notice.minute, datetime.datetime(2026, 11, 29, 1, 15, 0), 90)
        self.assertEqual(wake_dt.strftime("%H:%M:%S"), "03:54:30")

    def test_rollover_and_buffer(self) -> None:
        # 23:10 -> 03:53 rolls over to next day + 90s buffer
        now1 = datetime.datetime(2026, 11, 29, 23, 10, 0)
        reset1, wake1 = cw.compute_wake_time(3, 53, now1, buffer_seconds=90)
        self.assertEqual(reset1, datetime.datetime(2026, 11, 30, 3, 53, 0))
        self.assertEqual(wake1, datetime.datetime(2026, 11, 30, 3, 54, 30))

        # 00:44 -> 03:53 stays today + 90s buffer
        now2 = datetime.datetime(2026, 11, 29, 0, 44, 0)
        reset2, wake2 = cw.compute_wake_time(3, 53, now2, buffer_seconds=90)
        self.assertEqual(reset2, datetime.datetime(2026, 11, 29, 3, 53, 0))
        self.assertEqual(wake2, datetime.datetime(2026, 11, 29, 3, 54, 30))

        # 03:53:20 -> 03:53 stays today so +90s buffer finishes at 03:54:30
        now3 = datetime.datetime(2026, 11, 29, 3, 53, 20)
        reset3, wake3 = cw.compute_wake_time(3, 53, now3, buffer_seconds=90)
        self.assertEqual(reset3, datetime.datetime(2026, 11, 29, 3, 53, 0))
        self.assertEqual(wake3, datetime.datetime(2026, 11, 29, 3, 54, 30))

    def test_false_positive_and_stale_history(self) -> None:
        self.assertIsNone(cw.parse_quota_notice("12:34 Hello world\n09:15 Finished task", self.cfg))

        multi = (
            "Bạn đã đạt giới hạn sử dụng. Đặt lại vào 01:20.\n"
            "Tiếp tục hoàn thành phần việc đang dang dở ở bước trước.\n"
            "Bạn đã đạt giới hạn sử dụng. Đặt lại vào 04:45."
        )
        notice = cw.parse_quota_notice(multi, self.cfg, resume_prompt=self.cfg["resume_prompt"])
        self.assertIsNotNone(notice)
        self.assertEqual((notice.hour, notice.minute), (4, 45))

        stale_only = (
            "Bạn đã đạt giới hạn sử dụng. Đặt lại vào 01:20.\n"
            "Tiếp tục hoàn thành phần việc đang dang dở ở bước trước.\n"
            "Đang xử lý tác vụ..."
        )
        self.assertIsNone(cw.parse_quota_notice(stale_only, self.cfg, resume_prompt=self.cfg["resume_prompt"]))

    def test_keep_awake_win32(self) -> None:
        ka = cw.KeepAwake()
        res_on = ka.enable(keep_display=True)
        self.assertNotEqual(res_on, 0)
        self.assertTrue(ka.active)
        res_off = ka.disable()
        self.assertNotEqual(res_off, 0)
        self.assertFalse(ka.active)


class RapidOCREndToEndTests(unittest.TestCase):
    @staticmethod
    def _render_ui_image(
        lines: list[tuple[int, int, str]],
        bg: tuple[int, int, int] = (255, 255, 255),
        fg: tuple[int, int, int] = (20, 20, 20),
        font_size: int = 28,
    ) -> np.ndarray:
        img = Image.new("RGB", (900, 500), color=bg)
        draw = ImageDraw.Draw(img)
        font_path = Path(r"C:\Windows\Fonts\segoeui.ttf")
        font = ImageFont.truetype(str(font_path), font_size) if font_path.exists() else ImageFont.load_default()
        for x, y, text in lines:
            draw.text((x, y), text, fill=fg, font=font)
        # Convert RGB -> BGR numpy array matching mss capture format
        return np.array(img)[:, :, ::-1].copy()

    def test_rapidocr_vietnamese_and_english_images(self) -> None:
        logger = logging.getLogger("test_ocr")
        backend = cw.OCRBackend(cw.DEFAULT_CONFIG, logger)

        vi_img = self._render_ui_image([
            (40, 120, "Bạn đã đạt giới hạn sử dụng. Đặt lại vào 03:53"),
            (40, 200, "Thử lại"),
            (40, 420, "Làm việc với Codex"),
        ])
        vi_text, vi_boxes = backend.extract_text_from_image(vi_img)
        vi_notice = cw.parse_quota_notice(vi_text, cw.DEFAULT_CONFIG)
        self.assertIsNotNone(vi_notice, f"OCR text was: {vi_text!r}")
        self.assertEqual((vi_notice.hour, vi_notice.minute), (3, 53))

        retry_boxes = backend.find_matching_boxes(vi_boxes, cw.DEFAULT_CONFIG["retry_button_labels"], exact_short=True)
        self.assertTrue(retry_boxes, f"Expected retry box in {vi_boxes}")
        input_boxes = backend.find_matching_boxes(vi_boxes, cw.DEFAULT_CONFIG["input_placeholders"], exact_short=False)
        self.assertTrue(input_boxes, f"Expected input box in {vi_boxes}")

        en_img = self._render_ui_image([
            (40, 120, "You've reached your usage limit. Try again at 04:15"),
            (40, 200, "Retry"),
            (40, 420, "Work with Codex"),
        ])
        en_text, en_boxes = backend.extract_text_from_image(en_img)
        en_notice = cw.parse_quota_notice(en_text, cw.DEFAULT_CONFIG)
        self.assertIsNotNone(en_notice, f"OCR text was: {en_text!r}")
        self.assertEqual((en_notice.hour, en_notice.minute), (4, 15))
        en_retry = backend.find_matching_boxes(en_boxes, cw.DEFAULT_CONFIG["retry_button_labels"], exact_short=True)
        self.assertTrue(en_retry, f"Expected Retry box in {en_boxes}")

    def test_rapidocr_codex_realistic_sizes_light_and_dark(self) -> None:
        logger = logging.getLogger("test_ocr_real")
        backend = cw.OCRBackend(cw.DEFAULT_CONFIG, logger)
        now = datetime.datetime(2026, 11, 29, 0, 58, 0)

        for mode, bg, fg in [("LIGHT", (255, 255, 255), (30, 30, 30)), ("DARK", (24, 24, 27), (228, 228, 231))]:
            for sz in (13, 15, 18):
                with self.subTest(mode=mode, font_size=sz):
                    img = self._render_ui_image(
                        [
                            (40, 120, "Hạn mức của bạn sẽ được đặt lại vào 03:53"),
                            (40, 200, "Thử lại"),
                            (40, 420, "Làm việc với Codex"),
                        ],
                        bg=bg,
                        fg=fg,
                        font_size=sz,
                    )
                    text, boxes = backend.extract_text_from_image(img)
                    notice = cw.parse_quota_notice(text, cw.DEFAULT_CONFIG)
                    self.assertIsNotNone(notice, f"{mode} {sz}px OCR text was: {text!r}")
                    self.assertEqual((notice.hour, notice.minute), (3, 53))
                    _, wake_dt = cw.compute_wake_time(notice.hour, notice.minute, now, buffer_seconds=90)
                    self.assertEqual(wake_dt.strftime("%H:%M:%S"), "03:54:30")
                    retry_boxes = backend.find_matching_boxes(boxes, cw.DEFAULT_CONFIG["retry_button_labels"], exact_short=True)
                    self.assertTrue(retry_boxes, f"{mode} {sz}px missing retry box in {boxes}")
                    input_boxes = backend.find_matching_boxes(boxes, cw.DEFAULT_CONFIG["input_placeholders"], exact_short=False)
                    self.assertTrue(input_boxes, f"{mode} {sz}px missing input box in {boxes}")

    def test_rapidocr_1920x1040_bottom_half_crop_exact_codex_banner(self) -> None:
        logger = logging.getLogger("test_ocr_1080p")
        backend = cw.OCRBackend(cw.DEFAULT_CONFIG, logger)
        now = datetime.datetime(2026, 11, 29, 1, 15, 0)
        font_path = Path(r"C:\Windows\Fonts\segoeui.ttf")
        font = ImageFont.truetype(str(font_path), 14) if font_path.exists() else ImageFont.load_default()
        font_sm = ImageFont.truetype(str(font_path), 13) if font_path.exists() else ImageFont.load_default()

        for mode, bg, fg, banner_bg in [
            ("DARK", (24, 24, 27), (244, 244, 245), (39, 39, 42)),
            ("LIGHT", (255, 255, 255), (24, 24, 27), (244, 244, 245)),
        ]:
            with self.subTest(mode=mode):
                img = Image.new("RGB", (1920, 1040), color=bg)
                draw = ImageDraw.Draw(img)
                for i in range(15):
                    draw.text((20, 60 + i * 36), f"Cuoc tro chuyen so {i+1}", fill=(160, 160, 170), font=font_sm)
                draw.rounded_rectangle([420, 820, 1480, 895], radius=12, fill=banner_bg)
                draw.text(
                    (445, 838),
                    "Bạn đã hết lượt sử dụng Codex và Công việc - Hạn mức của bạn sẽ được đặt lại vào 03:53.",
                    fill=fg,
                    font=font,
                )
                draw.text((1382, 852), "Thử lại", fill=fg, font=font)
                draw.rounded_rectangle([420, 915, 1480, 1005], radius=16, fill=banner_bg)
                draw.text((445, 938), "Làm việc với Codex", fill=(140, 140, 150), font=font)

                bgr = np.array(img)[:, :, ::-1].copy()
                text, boxes = backend.scan_image_regions(bgr, origin_x=0, origin_y=0)
                notice = cw.parse_quota_notice(text, cw.DEFAULT_CONFIG)
                self.assertIsNotNone(notice, f"{mode} 1080p OCR text: {text!r}")
                self.assertEqual((notice.hour, notice.minute), (3, 53))
                _, wake_dt = cw.compute_wake_time(notice.hour, notice.minute, now, buffer_seconds=90)
                self.assertEqual(wake_dt.strftime("%H:%M:%S"), "03:54:30")

                retry_boxes = backend.find_matching_boxes(boxes, cw.DEFAULT_CONFIG["retry_button_labels"], exact_short=True)
                self.assertTrue(retry_boxes, f"{mode} missing retry box in {boxes}")
                self.assertGreater(retry_boxes[0].cy_screen, 500)

                input_boxes = backend.find_matching_boxes(boxes, cw.DEFAULT_CONFIG["input_placeholders"], exact_short=False)
                self.assertTrue(input_boxes, f"{mode} missing input box in {boxes}")
                self.assertGreater(input_boxes[0].cy_screen, 500)

    def test_floating_banner_ignores_old_upper_chat_history(self) -> None:
        logger = logging.getLogger("test_banner_only")
        cfg = dict(cw.DEFAULT_CONFIG)
        cfg["ocr_banner_only_for_quota"] = True
        backend = cw.OCRBackend(cfg, logger)
        font_path = Path(r"C:\Windows\Fonts\segoeui.ttf")
        font = ImageFont.truetype(str(font_path), 14) if font_path.exists() else ImageFont.load_default()

        img = Image.new("RGB", (1920, 1040), color=(24, 24, 27))
        draw = ImageDraw.Draw(img)
        # Old historical quota message in TOP 25% of window
        draw.text(
            (445, 180),
            "Bạn đã hết lượt sử dụng Codex và Công việc - Hạn mức của bạn sẽ được đặt lại vào 01:20.",
            fill=(244, 244, 245),
            font=font,
        )
        # Clean bottom floating-banner zone (only input placeholder)
        draw.rounded_rectangle([420, 915, 1480, 1005], radius=16, fill=(39, 39, 42))
        draw.text((445, 938), "Làm việc với Codex", fill=(140, 140, 150), font=font)

        bgr = np.array(img)[:, :, ::-1].copy()
        text, _ = backend.scan_image_regions(bgr, origin_x=0, origin_y=0)
        self.assertIsNone(cw.parse_quota_notice(text, cfg))

    def test_verify_until_success_step_a_locked_then_step_b_c_verified(self) -> None:
        logger = logging.getLogger("test_verify")
        cfg = dict(cw.DEFAULT_CONFIG)
        prompt = cfg["resume_prompt"]
        backend = cw.OCRBackend(cfg, logger)

        # Bước A: detects both text lock and "Đặt lại mức sử dụng" button
        locked1, _ = cw.is_quota_locked("Ban da het luot su dung Codex", cfg)
        self.assertTrue(locked1)
        locked2, _ = cw.is_quota_locked("Đặt lại mức sử dụng", cfg)
        self.assertTrue(locked2)
        self.assertFalse(cw.is_quota_locked("Làm việc với Codex", cfg)[0])

        # Never treat "Đặt lại mức sử dụng" as a retry button
        self.assertFalse(cw._is_label_match("dat lai muc su dung", ["dat lai", "thu lai"]))

        # Synthetic 1920x1040 before (pre) and after (post) images run through real RapidOCR
        font_path = Path(r"C:\Windows\Fonts\segoeui.ttf")
        font = ImageFont.truetype(str(font_path), 14) if font_path.exists() else ImageFont.load_default()

        pre_img = Image.new("RGB", (1920, 1040), color=(24, 24, 27))
        d1 = ImageDraw.Draw(pre_img)
        d1.text((445, 420), "Trước đó: đã xong bước phân tích file.", fill=(228, 228, 231), font=font)
        d1.rounded_rectangle([420, 915, 1480, 1005], radius=16, fill=(39, 39, 42))
        d1.text((445, 938), "Làm việc với Codex", fill=(140, 140, 150), font=font)
        pre_snap = backend.analyze_zones_from_image(np.array(pre_img)[:, :, ::-1].copy())

        # Case 1: Unchanged post == pre -> must fail verification
        vr_same = cw.evaluate_send_verification(pre_snap, pre_snap, prompt, cfg)
        self.assertFalse(vr_same.verified)
        self.assertFalse(vr_same.chat_changed)

        # Case 2: Prompt still sitting in input box -> must fail verification
        stuck_snap = cw.ZoneSnapshot(
            banner_text="Làm việc với Codex",
            banner_boxes=[],
            input_text=prompt,
            input_boxes=[],
            chat_text=pre_snap.chat_text + "\nnew text",
            chat_boxes=[],
            chat_thumb=pre_snap.chat_thumb + 10,
        )
        vr_stuck = cw.evaluate_send_verification(pre_snap, stuck_snap, prompt, cfg)
        self.assertFalse(vr_stuck.verified)
        self.assertFalse(vr_stuck.input_cleared)

        # Case 3: Real RapidOCR post image where input is cleared and prompt + thinking appear in chat
        post_img = Image.new("RGB", (1920, 1040), color=(24, 24, 27))
        d2 = ImageDraw.Draw(post_img)
        d2.text((445, 420), "Trước đó: đã xong bước phân tích file.", fill=(228, 228, 231), font=font)
        d2.text((445, 620), prompt, fill=(244, 244, 245), font=font)
        d2.text((445, 680), "Đang suy nghĩ...", fill=(160, 160, 175), font=font)
        d2.rounded_rectangle([420, 915, 1480, 1005], radius=16, fill=(39, 39, 42))
        d2.text((445, 938), "Làm việc với Codex", fill=(140, 140, 150), font=font)
        post_snap = backend.analyze_zones_from_image(np.array(post_img)[:, :, ::-1].copy())

        vr_ok = cw.evaluate_send_verification(pre_snap, post_snap, prompt, cfg)
        self.assertTrue(vr_ok.verified, f"Expected verified=True, got: {vr_ok}")

    def test_target_app_presets_and_history_store(self) -> None:
        cfg_ag = dict(cw.DEFAULT_CONFIG, target_app="Antigravity")
        procs, titles, _, _ = cw.resolve_target_config(cfg_ag)
        self.assertIn("Antigravity.exe", procs)
        self.assertIn("Antigravity", titles)

        cfg_custom = dict(cw.DEFAULT_CONFIG, target_app="Tùy chỉnh", custom_window_title="Cursor")
        _, titles_c, _, custom_f = cw.resolve_target_config(cfg_custom)
        self.assertEqual(titles_c, ["Cursor"])
        self.assertEqual(custom_f, "cursor")

        with tempfile.TemporaryDirectory() as tmp:
            hs = cw.HistoryStore(Path(tmp) / "history.json")
            today = datetime.datetime(2026, 11, 29, 1, 30, 0)
            yesterday = datetime.datetime(2026, 11, 28, 22, 0, 0)
            hs.add_record("Codex", "22:00", "22:01:30", 1, "THÀNH CÔNG", "old", now=yesterday)
            hs.add_record("Codex", "03:53", "03:54:30", 2, "THÀNH CÔNG", "new", now=today)
            self.assertEqual(len(hs.get_all_records()), 2)
            todays = hs.get_today_records(today=today.date())
            self.assertEqual(len(todays), 1)
            self.assertEqual(todays[0]["reset_time"], "03:53")

    def test_gui_startup_and_pythonw_stdout_none_safety(self) -> None:
        # Simulate pythonw.exe where sys.stdout is None
        with mock.patch.object(sys, "stdout", None):
            logger = cw.setup_logging(None)
            self.assertIsNotNone(logger)

        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg = dict(cw.DEFAULT_CONFIG)
            cfg["history_file"] = str(Path(tmp) / "history.json")
            cfg["log_file"] = ""
            cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

            app = cgui.CodexWatcherApp(
                config_path=cfg_path,
                start_engine=False,
                start_tray=False,
                smoke_test=True,
            )
            try:
                app._append_log_line("INFO", "Test UTF-8 Tiếng Việt")
                app._save_config_from_widgets()
                saved = json.loads(cfg_path.read_text(encoding="utf-8"))
                self.assertEqual(saved["target_app"], "Codex")
                app.engine.history.add_record("Codex", "03:53", "03:54:30", 1, "THÀNH CÔNG", "test")
                app._refresh_history_view()
                app.update_idletasks()
            finally:
                app.quit_app()

    def test_smart_display_wake_flags_and_release(self) -> None:
        ka = cw.KeepAwake()
        res_sys = ka.enable(keep_display=False)
        self.assertNotEqual(res_sys, 0)
        self.assertTrue(ka.active)
        self.assertFalse(ka.display_held)

        with mock.patch.object(cw.user32, "keybd_event") as mk_key, mock.patch.object(cw.user32, "mouse_event") as mk_mouse:
            res_pulse = ka.pulse_display_on(keep_system=True)
        self.assertNotEqual(res_pulse, 0)
        self.assertTrue(ka.display_held)
        self.assertGreaterEqual(mk_key.call_count, 2)
        self.assertGreaterEqual(mk_mouse.call_count, 2)

        res_rel = ka.release_display_hold(keep_system=True)
        self.assertNotEqual(res_rel, 0)
        self.assertTrue(ka.active)
        self.assertFalse(ka.display_held)
        ka.disable()

    def test_discover_codex_executable_and_override(self) -> None:
        found = cw.discover_codex_executable(cw.DEFAULT_CONFIG)
        self.assertIsNotNone(found)
        is_aumid = found.lower().startswith("shell:appsfolder\\")
        self.assertTrue(is_aumid or Path(found).exists(), f"Detected Codex launcher invalid: {found}")
        # Must prefer native MSIX shortcut / AppsFolder over chatgpt-desktop.exe alias
        self.assertFalse(found.lower().endswith("chatgpt-desktop.exe"), f"Should prefer MSIX launcher over alias: {found}")

        with tempfile.TemporaryDirectory() as tmp:
            fake_exe = Path(tmp) / "MyCodex.exe"
            fake_exe.write_text("stub", encoding="utf-8")
            cfg_override = dict(cw.DEFAULT_CONFIG, codex_exe_path=str(fake_exe))
            self.assertEqual(cw.discover_codex_executable(cfg_override), str(fake_exe))

    def test_ensure_target_ready_focuses_or_launches(self) -> None:
        logger = logging.getLogger("test_auto_open")
        fake_win = cw.WindowInfo(
            hwnd=9999,
            pid=14828,
            process_name="ChatGPT.exe",
            exe_path="C:\\Program Files\\WindowsApps\\OpenAI.Codex\\app\\ChatGPT.exe",
            title="ChatGPT",
            class_name="Chrome_WidgetWin_1",
            rect=(0, 0, 1280, 800),
            is_minimized=False,
        )
        with tempfile.TemporaryDirectory() as tmp:
            cfg = dict(
                cw.DEFAULT_CONFIG,
                history_file=str(Path(tmp) / "h.json"),
                send_method="gui_only",
                codex_state_dir=str(tmp),
            )
            engine = cw.WatcherEngine(cfg, logger, config_path=Path(tmp) / "config.json")

            # Branch 1: window already open -> activate without launching
            with mock.patch("codex_quota_watcher.find_codex_window", return_value=fake_win):
                with mock.patch("codex_quota_watcher.activate_window", return_value=True) as mk_act:
                    with mock.patch("codex_quota_watcher.launch_executable") as mk_launch:
                        ok, _ = engine.ensure_target_ready(launch_if_missing=True)
            self.assertTrue(ok)
            mk_act.assert_called_once_with(9999)
            mk_launch.assert_not_called()

            # Branch 2: window missing -> launch once, then find and activate
            with mock.patch("codex_quota_watcher.discover_codex_executable", return_value="C:\\Fake\\ChatGPT.exe"):
                with mock.patch("codex_quota_watcher.launch_executable") as mk_launch:
                    with mock.patch("codex_quota_watcher.find_codex_window", side_effect=[None, None, fake_win]):
                        with mock.patch("codex_quota_watcher.activate_window", return_value=True) as mk_act:
                            with mock.patch("codex_quota_watcher.time.sleep"):
                                ok2, _ = engine.ensure_target_ready(launch_if_missing=True)
            self.assertTrue(ok2)
            mk_launch.assert_called_once_with("C:\\Fake\\ChatGPT.exe")
            mk_act.assert_called_once_with(9999)

    def test_gui_smart_wake_and_auto_open_toggles_save(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg = dict(cw.DEFAULT_CONFIG)
            cfg["history_file"] = str(Path(tmp) / "history.json")
            cfg["log_file"] = ""
            cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

            app = cgui.CodexWatcherApp(
                config_path=cfg_path,
                start_engine=False,
                start_tray=False,
                smoke_test=True,
            )
            try:
                self.assertTrue(app.sleep_var.get())
                self.assertTrue(app.allow_display_off_var.get())
                self.assertTrue(app.auto_open_var.get())
                self.assertIn("Tắt màn khi chờ", app.awake_indicator.cget("text"))

                app.allow_display_off_var.set(False)
                app.auto_open_var.set(False)
                app.codex_exe_entry.insert(0, "C:\\Custom\\Codex.exe")
                app.target_chat_entry.insert(0, "Làm Game Tiến Lên")
                app._save_config_from_widgets()

                saved = json.loads(cfg_path.read_text(encoding="utf-8"))
                self.assertFalse(saved["allow_display_off_while_waiting"])
                self.assertTrue(saved["keep_display_on"])
                self.assertFalse(saved["auto_open_codex_on_startup"])
                self.assertEqual(saved["codex_exe_path"], "C:\\Custom\\Codex.exe")
                self.assertEqual(saved["target_chat_name"], "Làm Game Tiến Lên")
                self.assertIn("Chat: Làm Game Tiến Lên", app.target_badge.cget("text"))
                self.assertIn("Luôn sáng màn", app.awake_indicator.cget("text"))
            finally:
                app.quit_app()

    def test_target_chat_selection_empty_and_sidebar_rapidocr(self) -> None:
        logger = logging.getLogger("test_chat_select")
        backend = cw.OCRBackend(cw.DEFAULT_CONFIG, logger)
        fake_win = cw.WindowInfo(
            hwnd=12345,
            pid=14828,
            process_name="ChatGPT.exe",
            exe_path="C:\\Program Files\\WindowsApps\\OpenAI.Codex\\app\\ChatGPT.exe",
            title="ChatGPT",
            class_name="Chrome_WidgetWin_1",
            rect=(0, 0, 1920, 1040),
            is_minimized=False,
        )

        # Empty target_chat_name -> defaults to currently open chat
        ok_empty, msg_empty = backend.ensure_target_chat_selected(fake_win, "")
        self.assertTrue(ok_empty)
        self.assertIn("đang mở", msg_empty)

        # Render 1920x1040 Codex-like window with left sidebar + main header
        font_path = Path(r"C:\Windows\Fonts\segoeui.ttf")
        font = ImageFont.truetype(str(font_path), 14) if font_path.exists() else ImageFont.load_default()
        img = Image.new("RGB", (1920, 1040), color=(24, 24, 27))
        draw = ImageDraw.Draw(img)
        draw.rectangle([0, 0, 320, 1040], fill=(18, 18, 21))
        for idx, title in enumerate(["Sửa lỗi API", "Làm Game Tiến Lên", "Tối ưu giao diện", "Viết báo cáo"]):
            draw.text((28, 120 + idx * 44), title, fill=(228, 228, 231), font=font)
        # Active chat title in top header of main pane
        draw.text((460, 28), "Sửa lỗi API", fill=(244, 244, 245), font=font)
        bgr = np.array(img)[:, :, ::-1].copy()

        # Already active in header
        found_a, active_a, box_a = backend.analyze_target_chat_in_image(bgr, "Sửa lỗi API")
        self.assertTrue(found_a)
        self.assertTrue(active_a)
        self.assertIsNone(box_a)

        # Found in left sidebar
        found_b, active_b, box_b = backend.analyze_target_chat_in_image(bgr, "Làm Game Tiến Lên")
        self.assertTrue(found_b)
        self.assertFalse(active_b)
        self.assertIsNotNone(box_b)
        self.assertLess(box_b.cx_screen, 450)

        # Not found
        found_c, active_c, box_c = backend.analyze_target_chat_in_image(bgr, "Không tồn tại xyz")
        self.assertFalse(found_c)
        self.assertFalse(active_c)
        self.assertIsNone(box_c)

    def test_codex_26_1215_new_quota_strings_and_false_lock_guard(self) -> None:
        cfg = dict(cw.DEFAULT_CONFIG)
        cases = [
            ("Bạn đã dùng hết mức sử dụng cho đến 19:19", 19, 19),
            ("Bạn đã hết hạn mức sử dụng. Chờ đến 03:53", 3, 53),
            ("Đặt lại vào 23 thg 12 lúc 03:53", 3, 53),
            ("Bạn đã đạt giới hạn sử dụng. Hãy thêm credit hoặc nâng cấp gói, thử lại vào 21:40.", 21, 40),
        ]
        for text, exp_h, exp_m in cases:
            with self.subTest(text=text):
                notice = cw.parse_quota_notice(text, cfg)
                self.assertIsNotNone(notice, f"Failed on: {text!r}")
                self.assertEqual((notice.hour, notice.minute), (exp_h, exp_m))
                locked, _ = cw.is_quota_locked(text, cfg)
                self.assertTrue(locked)

        rel_notice = cw.parse_quota_notice("Đặt lại sau 2 giờ 15 phút", cfg)
        self.assertIsNotNone(rel_notice)
        self.assertEqual(rel_notice.relative_seconds, 8100)

        # False-lock guard: reset-completed phrases must NOT trigger quota lock
        for ok_text in (
            "Giới hạn sử dụng đã được đặt lại",
            "Bây giờ bạn có thể tiếp tục tác vụ",
            "Usage limits reset",
        ):
            with self.subTest(ok_text=ok_text):
                self.assertIsNone(cw.parse_quota_notice(ok_text, cfg))
                locked, _ = cw.is_quota_locked(ok_text, cfg)
                self.assertFalse(locked)

    def test_long_prompt_4000_chars_input_and_verify(self) -> None:
        cfg = dict(cw.DEFAULT_CONFIG)
        _, _, placeholders, _ = cw.resolve_target_config(cfg)
        header = "Hãy thực hiện tái kiểm toán hồi quy đầy đủ trên bundle nguồn v1.8.5. "
        body = "Kiểm tra tỉnh thành và đặc khu Việt Nam sau sáp nhập theo chế độ 2cap và 3cap. " * 45
        tail = "Kết luận thẳng GO hoặc NO-GO cho việc bật tạo đơn thật tại cuối báo cáo."
        long_prompt = header + body + tail
        self.assertGreater(len(long_prompt), 3500)

        # Scrolled input box showing only the tail must be detected as still stuck in input
        self.assertTrue(cw.is_prompt_still_in_input(tail, long_prompt, placeholders))
        # New Codex 26.1215 placeholders must mean cleared
        self.assertFalse(cw.is_prompt_still_in_input("Yêu cầu thay đổi tiếp theo", long_prompt, placeholders))
        self.assertFalse(cw.is_prompt_still_in_input("Làm việc với ChatGPT", long_prompt, placeholders))

        pre_snap = cw.ZoneSnapshot(
            banner_text="Yêu cầu thay đổi tiếp theo",
            banner_boxes=[],
            input_text="Yêu cầu thay đổi tiếp theo",
            input_boxes=[],
            chat_text="Đã xong bước trước.",
            chat_boxes=[],
            chat_thumb=np.zeros((96, 160), dtype=np.uint8),
        )
        post_working = cw.ZoneSnapshot(
            banner_text="Yêu cầu thay đổi tiếp theo",
            banner_boxes=[],
            input_text="Yêu cầu thay đổi tiếp theo",
            input_boxes=[],
            chat_text="Đã xong bước trước.\n" + tail + "\nĐang xử lý…",
            chat_boxes=[],
            chat_thumb=np.zeros((96, 160), dtype=np.uint8),
        )
        vr = cw.evaluate_send_verification(pre_snap, post_working, long_prompt, cfg)
        self.assertTrue(vr.verified, f"Expected verified=True, got: {vr}")

    def test_center_modal_rapidocr_codex_26_1215(self) -> None:
        logger = logging.getLogger("test_modal_261215")
        cfg = dict(cw.DEFAULT_CONFIG)
        backend = cw.OCRBackend(cfg, logger)
        font_path = Path(r"C:\Windows\Fonts\segoeui.ttf")
        font_lg = ImageFont.truetype(str(font_path), 18) if font_path.exists() else ImageFont.load_default()
        font_md = ImageFont.truetype(str(font_path), 15) if font_path.exists() else ImageFont.load_default()

        img = Image.new("RGB", (1920, 1040), color=(24, 24, 27))
        draw = ImageDraw.Draw(img)
        # Centered modal in y: 20%..62% (208..644)
        draw.rounded_rectangle([620, 300, 1300, 480], radius=20, fill=(39, 39, 42))
        draw.text((665, 340), "Bạn đã hết hạn mức sử dụng", fill=(244, 244, 245), font=font_lg)
        draw.text((665, 390), "Chờ đến 19:19 để tiếp tục dùng Codex.", fill=(212, 212, 216), font=font_md)
        # Clean bottom input box with Codex 26.1215 placeholder
        draw.rounded_rectangle([420, 915, 1480, 1005], radius=16, fill=(39, 39, 42))
        draw.text((445, 940), "Yêu cầu thay đổi tiếp theo", fill=(161, 161, 170), font=font_md)

        bgr = np.array(img)[:, :, ::-1].copy()
        snap = backend.analyze_zones_from_image(bgr, origin_x=0, origin_y=0, capture_source="synthetic")
        notice = cw.parse_quota_notice(snap.banner_text, cfg)
        self.assertIsNotNone(notice, f"Modal OCR text: {snap.banner_text!r}")
        self.assertEqual((notice.hour, notice.minute), (19, 19))
        now = datetime.datetime(2026, 12, 21, 16, 15, 0)
        _, wake_dt = cw.compute_wake_time(notice.hour, notice.minute, now, buffer_seconds=90)
        self.assertEqual(wake_dt.strftime("%H:%M:%S"), "19:20:30")

    def test_idle_seconds_and_skydive_excluded(self) -> None:
        idle_s = cw.get_user_idle_seconds()
        self.assertIsInstance(idle_s, float)
        self.assertGreaterEqual(idle_s, 0.0)

        # Ensure find_codex_window skips Skydive companion window
        def fake_enum(cb, _lparam):
            cb(1111, 0)
            return True

        fake_proc = mock.MagicMock()
        fake_proc.name.return_value = "ChatGPT.exe"
        fake_proc.exe.return_value = r"C:\Program Files\WindowsApps\OpenAI.Codex_26.1215\app\ChatGPT.exe"

        def fake_get_text(hwnd, buf, n):
            buf.value = "Skydive"
            return len("Skydive")

        def fake_get_rect(hwnd, ptr):
            r = ctypes.cast(ptr, ctypes.POINTER(cw.RECT)).contents
            r.left, r.top, r.right, r.bottom = 0, 0, 1200, 800
            return 1

        import ctypes
        with mock.patch.object(cw.user32, "EnumWindows", side_effect=fake_enum), \
             mock.patch.object(cw.user32, "IsWindowVisible", return_value=1), \
             mock.patch.object(cw.user32, "IsIconic", return_value=0), \
             mock.patch.object(cw.user32, "GetWindowTextLengthW", return_value=7), \
             mock.patch.object(cw.user32, "GetWindowTextW", side_effect=fake_get_text), \
             mock.patch.object(cw.user32, "GetWindowRect", side_effect=fake_get_rect), \
             mock.patch.object(cw.user32, "GetWindowThreadProcessId", side_effect=lambda h, p: setattr(ctypes.cast(p, ctypes.POINTER(cw.wintypes.DWORD)).contents, "value", 999999)), \
             mock.patch("codex_quota_watcher.psutil.Process", return_value=fake_proc):
            self.assertIsNone(cw.find_codex_window(cw.DEFAULT_CONFIG))

    def test_read_codex_local_quota_real_schema_and_expired_window(self) -> None:
        import sqlite3

        with tempfile.TemporaryDirectory() as tmp:
            codex_dir = Path(tmp) / ".codex"
            sess_dir = codex_dir / "sessions" / "2026" / "12" / "22"
            sess_dir.mkdir(parents=True)
            rollout = sess_dir / "rollout-2026-12-22T13-27-30-test.jsonl"

            now = datetime.datetime(2026, 12, 22, 19, 55, 0)
            future_epoch = int((now + datetime.timedelta(hours=3, minutes=39)).timestamp())
            past_epoch = int((now - datetime.timedelta(minutes=30)).timestamp())
            weekly_epoch = int((now + datetime.timedelta(days=5)).timestamp())

            lines = [
                json.dumps({
                    "timestamp": "2026-12-22T12:13:17.728Z",
                    "payload": {
                        "rate_limits": {
                            "limit_id": "codex",
                            "primary": {"used_percent": 95.0, "window_minutes": 300, "resets_at": future_epoch},
                            "secondary": {"used_percent": 59.0, "window_minutes": 10080, "resets_at": weekly_epoch},
                            "plan_type": "plus",
                            "rate_limit_reached_type": None,
                        }
                    },
                }),
                json.dumps({
                    "timestamp": "2026-12-22T12:13:18.000Z",
                    "payload": {
                        "rate_limits": {
                            "limit_id": "premium",
                            "primary": None,
                            "secondary": None,
                            "plan_type": "plus",
                        }
                    },
                }),
            ]
            rollout.write_text("\n".join(lines), encoding="utf-8")

            # Store path with Windows extended \\?\ prefix inside state_5.sqlite
            db = codex_dir / "state_5.sqlite"
            con = sqlite3.connect(str(db))
            con.execute("CREATE TABLE threads (id TEXT, rollout_path TEXT, updated_at INTEGER)")
            con.execute("INSERT INTO threads VALUES (?, ?, ?)", ("t1", "\\\\?\\" + str(rollout), 1797941598))
            con.commit()
            con.close()

            cfg = dict(cw.DEFAULT_CONFIG, codex_state_dir=str(codex_dir), low_quota_threshold_percent=5)
            snap = cw.read_codex_local_quota(cfg, now=now)
            self.assertIsNotNone(snap)
            self.assertEqual(snap.limit_id, "codex")
            self.assertEqual(snap.primary_used_percent, 95.0)
            self.assertEqual(snap.primary_remaining_percent, 5.0)
            self.assertEqual(snap.secondary_remaining_percent, 41.0)
            self.assertFalse(snap.primary_expired)

            # Threshold 5% triggers
            trig, rdt, reason, ep = cw.evaluate_local_quota_trigger(snap, cfg, now=now, last_handled_reset_epoch=None)
            self.assertTrue(trig)
            self.assertIsNotNone(rdt)
            self.assertEqual(ep, future_epoch)
            self.assertIn("5%", reason)

            # Already handled epoch -> no re-trigger
            trig_dup, _, _, _ = cw.evaluate_local_quota_trigger(snap, cfg, now=now, last_handled_reset_epoch=future_epoch)
            self.assertFalse(trig_dup)

            # Threshold 0% -> does NOT trigger at 5% remaining
            cfg_off = dict(cfg, low_quota_threshold_percent=0)
            trig_off, _, _, _ = cw.evaluate_local_quota_trigger(snap, cfg_off, now=now)
            self.assertFalse(trig_off)

            # Expired window -> remaining becomes 100%, never triggers
            rollout_exp = sess_dir / "rollout-expired.jsonl"
            rollout_exp.write_text(json.dumps({
                "timestamp": "2026-12-22T12:50:00.000Z",
                "payload": {
                    "rate_limits": {
                        "limit_id": "codex",
                        "primary": {"used_percent": 100.0, "window_minutes": 300, "resets_at": past_epoch},
                        "secondary": {"used_percent": 50.0, "window_minutes": 10080, "resets_at": weekly_epoch},
                        "plan_type": "plus",
                    }
                },
            }), encoding="utf-8")
            con = sqlite3.connect(str(db))
            con.execute("INSERT INTO threads VALUES (?, ?, ?)", ("t2", str(rollout_exp), 1797942000))
            con.commit()
            con.close()
            snap_exp = cw.read_codex_local_quota(cfg, now=now)
            self.assertIsNotNone(snap_exp)
            self.assertTrue(snap_exp.primary_expired)
            self.assertEqual(snap_exp.primary_remaining_percent, 100.0)
            trig_exp, _, _, _ = cw.evaluate_local_quota_trigger(snap_exp, cfg, now=now)
            self.assertFalse(trig_exp)

    def test_open_in_another_app_detection_vietnamese_and_ocr_noise(self) -> None:
        self.assertTrue(cw.is_open_in_another_app("Đang mở trong ứng dụng khác\nĐóng ở đó để tiếp tục ở đây."))
        self.assertTrue(cw.is_open_in_another_app("Dang md trong ing dung khac\nThir lai\nDong  do de tiep tuc o day."))
        self.assertTrue(cw.is_open_in_another_app("This chat is open in another app. Close it there."))
        self.assertFalse(cw.is_open_in_another_app("Làm việc với Codex\nToàn quyền tiếp cận"))

    def test_gui_telemetry_and_threshold_controls(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg = dict(cw.DEFAULT_CONFIG)
            cfg["history_file"] = str(Path(tmp) / "history.json")
            cfg["log_file"] = ""
            cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

            app = cgui.CodexWatcherApp(
                config_path=cfg_path,
                start_engine=False,
                start_tray=False,
                smoke_test=True,
            )
            try:
                self.assertTrue(app.local_telemetry_var.get())
                self.assertTrue(app.auto_retry_app_lock_var.get())
                self.assertTrue(app.auto_close_dup_var.get())
                self.assertEqual(app.threshold_seg.get(), "5%")

                app._render_quota_telemetry({
                    "available": True,
                    "five_hour_remaining": 5.0,
                    "five_hour_used": 95.0,
                    "five_hour_reset_str": "23:34:01",
                    "five_hour_expired": False,
                    "weekly_remaining": 41.0,
                    "weekly_used": 59.0,
                    "weekly_reset_str": "28/12 14:19",
                    "weekly_expired": False,
                })
                self.assertEqual(app.five_hour_val_lbl.cget("text"), "5%")
                self.assertEqual(app.weekly_val_lbl.cget("text"), "41%")
                self.assertIn("23:34:01", app.five_hour_reset_lbl.cget("text"))

                app.threshold_seg.set("10%")
                app.auto_close_dup_var.set(False)
                app._save_config_from_widgets()
                saved = json.loads(cfg_path.read_text(encoding="utf-8"))
                self.assertEqual(saved["low_quota_threshold_percent"], 10)
                self.assertFalse(saved["auto_close_duplicate_codex_on_lock"])
            finally:
                app.quit_app()

    def test_host_codex_local_quota_smoke(self) -> None:
        if not (Path.home() / ".codex").exists():
            self.skipTest("No local .codex dir")
        snap = cw.read_codex_local_quota(cw.DEFAULT_CONFIG)
        self.assertIsNotNone(snap)
        self.assertGreaterEqual(snap.primary_remaining_percent, 0.0)
        self.assertLessEqual(snap.primary_remaining_percent, 100.0)

    def test_preemptive_countdown_not_canceled_during_buffer_after_reset(self) -> None:
        now = datetime.datetime(2026, 12, 22, 23, 34, 15)
        cfg_5 = dict(cw.DEFAULT_CONFIG, enable_local_quota_telemetry=True, low_quota_threshold_percent=5)
        cfg_0 = dict(cw.DEFAULT_CONFIG, enable_local_quota_telemetry=True, low_quota_threshold_percent=0)
        cfg_off = dict(cw.DEFAULT_CONFIG, enable_local_quota_telemetry=False, low_quota_threshold_percent=5)

        def make_snap(remaining: float, expired: bool, reached: str | None = None) -> cw.CodexQuotaSnapshot:
            return cw.CodexQuotaSnapshot(
                source_file="rollout.jsonl",
                event_timestamp=now,
                limit_id="codex",
                plan_type="plus",
                primary_used_percent=100.0 - remaining,
                primary_remaining_percent=remaining,
                primary_window_minutes=300,
                primary_resets_at=now + (datetime.timedelta(seconds=-14) if expired else datetime.timedelta(hours=1)),
                primary_resets_epoch=int(now.timestamp()),
                primary_expired=expired,
                secondary_used_percent=50.0,
                secondary_remaining_percent=50.0,
                secondary_window_minutes=10080,
                secondary_resets_at=now + datetime.timedelta(days=5),
                secondary_resets_epoch=int((now + datetime.timedelta(days=5)).timestamp()),
                secondary_expired=False,
                rate_limit_reached_type=reached,
            )

        # CRITICAL: Inside +90s buffer after resets_at (primary_expired=True) -> MUST NOT cancel
        self.assertFalse(cw.should_cancel_preemptive_countdown(make_snap(100.0, expired=True), cfg_5))
        # Still below threshold & not expired -> keep counting down
        self.assertFalse(cw.should_cancel_preemptive_countdown(make_snap(5.0, expired=False), cfg_5))
        # User set threshold to 0% -> cancel
        self.assertTrue(cw.should_cancel_preemptive_countdown(make_snap(5.0, expired=False), cfg_0))
        # Quota recovered early above threshold -> cancel
        self.assertTrue(cw.should_cancel_preemptive_countdown(make_snap(85.0, expired=False), cfg_5))
        # Telemetry disabled -> cancel
        self.assertTrue(cw.should_cancel_preemptive_countdown(make_snap(5.0, expired=False), cfg_off))

    def test_verify_until_success_auto_launches_closed_codex(self) -> None:
        logger = logging.getLogger("test_auto_launch_verify")
        fake_win = cw.WindowInfo(
            hwnd=54321,
            pid=9999,
            process_name="ChatGPT.exe",
            exe_path=r"C:\Program Files\WindowsApps\OpenAI.Codex\app\ChatGPT.exe",
            title="ChatGPT",
            class_name="Chrome_WidgetWin_1",
            rect=(0, 0, 1280, 800),
            is_minimized=False,
        )
        unlocked_snap = cw.ZoneSnapshot(
            banner_text="Làm việc với Codex",
            banner_boxes=[],
            input_text="Làm việc với Codex",
            input_boxes=[],
            chat_text="Xin chào",
            chat_boxes=[],
            chat_thumb=np.zeros((96, 160), dtype=np.uint8),
            capture_source="mss",
            window_rect=(0, 0, 1280, 800),
        )
        with tempfile.TemporaryDirectory() as tmp:
            cfg = dict(
                cw.DEFAULT_CONFIG,
                history_file=str(Path(tmp) / "h.json"),
                codex_state_dir=str(Path(tmp) / "empty_codex"),
                send_method="gui_only",
                auto_open_codex_on_startup=True,
                target_chat_name="",
            )
            engine = cw.WatcherEngine(cfg, logger, config_path=Path(tmp) / "config.json", dry_run=True)
            ocr_backend = mock.MagicMock()

            with mock.patch("codex_quota_watcher.find_codex_window", side_effect=[None, fake_win]), \
                 mock.patch.object(engine, "ensure_target_ready", return_value=(True, "Đã mở")) as mk_ready, \
                 mock.patch.object(engine, "_capture_zones_safe", return_value=unlocked_snap), \
                 mock.patch.object(engine, "_sleep_interruptible", return_value="timeout"), \
                 mock.patch("codex_quota_watcher.activate_window", return_value=True):
                ok = engine._run_verify_until_success(ocr_backend, "23:34:01", "23:35:31", manual_trigger=False)

            self.assertTrue(ok)
            mk_ready.assert_called_once_with(launch_if_missing=True)

    def test_ensure_target_ready_wakes_hidden_codex_tray_via_msix_never_raw_sw_show(self) -> None:
        logger = logging.getLogger("test_hidden_restore")
        hidden_win = cw.WindowInfo(
            hwnd=7777,
            pid=5660,
            process_name="ChatGPT.exe",
            exe_path=r"C:\Program Files\WindowsApps\OpenAI.Codex_26.325.31654.0_x64__2p2nqsd0c76g0\app\ChatGPT.exe",
            title="ChatGPT",
            class_name="Chrome_WidgetWin_1",
            rect=(0, 0, 1280, 800),
            is_minimized=False,
        )
        visible_win = cw.WindowInfo(
            hwnd=7777,
            pid=5660,
            process_name="ChatGPT.exe",
            exe_path=r"C:\Program Files\WindowsApps\OpenAI.Codex_26.325.31654.0_x64__2p2nqsd0c76g0\app\ChatGPT.exe",
            title="ChatGPT",
            class_name="Chrome_WidgetWin_1",
            rect=(0, 0, 1280, 800),
            is_minimized=False,
        )
        with tempfile.TemporaryDirectory() as tmp:
            cfg = dict(
                cw.DEFAULT_CONFIG,
                history_file=str(Path(tmp) / "h.json"),
                send_method="gui_only",
                codex_state_dir=str(tmp),
            )
            engine = cw.WatcherEngine(cfg, logger, config_path=Path(tmp) / "config.json")
            calls = {"vis": 0}

            def fake_find(_cfg, include_hidden=False):
                if include_hidden:
                    return hidden_win
                calls["vis"] += 1
                return visible_win if calls["vis"] >= 2 else None

            with mock.patch("codex_quota_watcher.find_codex_window", side_effect=fake_find), \
                 mock.patch("codex_quota_watcher.user32.ShowWindow") as mk_sw, \
                 mock.patch("codex_quota_watcher.activate_window", return_value=True) as mk_act, \
                 mock.patch("codex_quota_watcher.launch_executable") as mk_launch, \
                 mock.patch("codex_quota_watcher.time.sleep"):
                ok, msg = engine.ensure_target_ready(launch_if_missing=True)

            self.assertTrue(ok)
            self.assertIn("MSIX", msg)
            mk_launch.assert_called_once_with("shell:AppsFolder\\OpenAI.Codex_2p2nqsd0c76g0!App")
            for call_args in mk_sw.call_args_list:
                self.assertNotEqual(call_args.args[1], cw.SW_SHOW)
            mk_act.assert_called_once_with(7777)

    def test_activate_window_refuses_hidden_window_and_never_sends_fake_alt(self) -> None:
        with mock.patch("codex_quota_watcher.user32.IsWindow", return_value=1), \
             mock.patch("codex_quota_watcher.user32.IsWindowVisible", return_value=0), \
             mock.patch("codex_quota_watcher.user32.ShowWindow") as mk_sw, \
             mock.patch("codex_quota_watcher.user32.keybd_event") as mk_key:
            ok_hidden = cw.activate_window(12345)
        self.assertFalse(ok_hidden)
        mk_sw.assert_not_called()
        mk_key.assert_not_called()

        with mock.patch("codex_quota_watcher.user32.IsWindow", return_value=1), \
             mock.patch("codex_quota_watcher.user32.IsWindowVisible", return_value=1), \
             mock.patch("codex_quota_watcher.user32.IsIconic", return_value=0), \
             mock.patch("codex_quota_watcher.user32.GetForegroundWindow", side_effect=[999, 12345]), \
             mock.patch("codex_quota_watcher.kernel32.GetCurrentThreadId", return_value=10), \
             mock.patch("codex_quota_watcher.user32.GetWindowThreadProcessId", side_effect=[20, 30]), \
             mock.patch("codex_quota_watcher.user32.AttachThreadInput", return_value=1), \
             mock.patch("codex_quota_watcher.user32.BringWindowToTop", return_value=1), \
             mock.patch("codex_quota_watcher.user32.SetForegroundWindow", return_value=1), \
             mock.patch("codex_quota_watcher.user32.keybd_event") as mk_key, \
             mock.patch("codex_quota_watcher.time.sleep"):
            ok_vis = cw.activate_window(12345)
        self.assertTrue(ok_vis)
        mk_key.assert_not_called()

    def test_gui_direct_quit_button_and_close_quits_by_default(self) -> None:
        import codex_watcher_gui as gui

        self.assertFalse(cw.DEFAULT_CONFIG["minimize_to_tray"])
        icon = gui.make_ios_icon("power", gui.IOS_RED, 15)
        self.assertIsInstance(icon, gui.ctk.CTkImage)

        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg = dict(cw.DEFAULT_CONFIG)
            cfg["history_file"] = str(Path(tmp) / "h.json")
            cfg["log_file"] = ""
            cfg_path.write_text(json.dumps(cfg), encoding="utf-8")

            app = gui.CodexWatcherApp(
                config_path=cfg_path,
                start_engine=False,
                start_tray=False,
                smoke_test=True,
            )
            try:
                self.assertTrue(hasattr(app, "quit_btn"))
                self.assertFalse(app.tray_var.get())
                app._on_window_close()
                self.assertTrue(app._closing)
            finally:
                app.quit_app()

    def test_cleanup_duplicate_codex_only_closes_inactive_pid(self) -> None:
        fake_procs = [
            {"pid": 100, "name": "ChatGPT.exe", "exe": "C:\\ChatGPT.exe", "cmdline": "C:\\ChatGPT.exe"},
            {"pid": 200, "name": "ChatGPT.exe", "exe": "C:\\ChatGPT.exe", "cmdline": "C:\\ChatGPT.exe"},
        ]
        proc_100 = mock.MagicMock()
        child_100 = mock.MagicMock()
        proc_100.children.return_value = [child_100]
        proc_200 = mock.MagicMock()

        def fake_proc_cls(pid: int):
            return proc_100 if pid == 100 else proc_200

        with mock.patch("codex_quota_watcher.find_codex_processes", return_value=fake_procs), \
             mock.patch("codex_quota_watcher.psutil.Process", side_effect=fake_proc_cls), \
             mock.patch("codex_quota_watcher.psutil.wait_procs"):
            killed = cw.cleanup_duplicate_codex_instances(200, cw.DEFAULT_CONFIG)

        self.assertEqual(killed, [100])
        child_100.terminate.assert_called_once()
        proc_100.terminate.assert_called_once()
        proc_200.terminate.assert_not_called()

    def test_ios_vector_icons_render_non_empty(self) -> None:
        for name in cgui.IOS_ICON_NAMES:
            with self.subTest(icon=name):
                ctk_img = cgui.make_ios_icon(name, "#0A84FF", size=20)
                self.assertEqual(ctk_img.cget("size"), (20, 20))
                pil_img = ctk_img._light_image
                self.assertEqual(pil_img.size, (20, 20))
                alpha = np.array(pil_img)[:, :, 3]
                self.assertGreater(int(alpha.max()), 128, f"Icon '{name}' rendered blank")

    def test_rapidocr_dark_modal_noisy_mfc_and_chd_den(self) -> None:
        cfg = dict(cw.DEFAULT_CONFIG)
        noisy = "Ban da het han mfc su dung\nChd den 08:41 de tiep tuc."
        n = cw.parse_quota_notice(noisy, cfg)
        self.assertIsNotNone(n)
        self.assertEqual((n.hour, n.minute), (8, 41))
        self.assertTrue(cw.is_quota_locked(noisy, cfg)[0])

        backend = cw.OCRBackend(cfg, logging.getLogger("test_mfc"))
        fp = Path(r"C:\Windows\Fonts\segoeui.ttf")
        font_lg = ImageFont.truetype(str(fp), 18) if fp.exists() else ImageFont.load_default()
        font_md = ImageFont.truetype(str(fp), 14) if fp.exists() else ImageFont.load_default()
        img = Image.new("RGB", (1920, 1040), color=(24, 24, 27))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([620, 300, 1300, 480], radius=18, fill=(39, 39, 42))
        d.text((660, 340), "Bạn đã hết hạn mức sử dụng", fill=(244, 244, 245), font=font_lg)
        d.text((660, 390), "Chờ đến 08:41 để tiếp tục.", fill=(244, 244, 245), font=font_md)
        d.rounded_rectangle([420, 915, 1480, 1005], radius=16, fill=(39, 39, 42))
        d.text((445, 940), "Làm việc với ChatGPT", fill=(150, 150, 160), font=font_md)

        snap = backend.analyze_zones_from_image(np.array(img)[:, :, ::-1].copy())
        n2 = cw.parse_quota_notice(snap.banner_text, cfg)
        self.assertIsNotNone(n2, f"Missed noisy dark modal: {snap.banner_text!r}")
        self.assertEqual((n2.hour, n2.minute), (8, 41))

    def test_2026_12_30_stale_nang_cap_goi_does_not_deadlock_step_a_or_c(self) -> None:
        logger = logging.getLogger("test_dec30")
        stale_inline = (
            "Ban da dat gidi han su dung. Hay nang cap goi hoac nap them credit de tiep tuc, "
            "hoac thi lai vao 05:39\nLàm việc với Codex"
        )
        # Generic upsell-only text must NOT be treated as a quota lock anymore
        self.assertFalse(cw.is_quota_locked("Nâng cấp gói", cw.DEFAULT_CONFIG)[0])
        self.assertFalse(cw.is_quota_locked("Thêm credit", cw.DEFAULT_CONFIG)[0])
        self.assertFalse(cw.is_quota_locked("Upgrade to continue", cw.DEFAULT_CONFIG)[0])

        now = datetime.datetime(2026, 12, 30, 5, 41, 19)
        fake_win = cw.WindowInfo(
            hwnd=1111, pid=12828, process_name="ChatGPT.exe",
            exe_path=r"C:\Program Files\WindowsApps\OpenAI.Codex\app\ChatGPT.exe",
            title="ChatGPT", class_name="Chrome_WidgetWin_1",
            rect=(0, 0, 1920, 1040), is_minimized=False,
        )
        q_expired = cw.CodexQuotaSnapshot(
            source_file="rollout.jsonl", event_timestamp=now - datetime.timedelta(hours=4),
            limit_id="codex", plan_type="plus", primary_used_percent=99.0,
            primary_remaining_percent=100.0, primary_window_minutes=300,
            primary_resets_at=now - datetime.timedelta(seconds=94),
            primary_resets_epoch=int((now - datetime.timedelta(seconds=94)).timestamp()),
            primary_expired=True, secondary_used_percent=31.0, secondary_remaining_percent=69.0,
            secondary_window_minutes=10080, secondary_resets_at=now + datetime.timedelta(days=5),
            secondary_resets_epoch=int((now + datetime.timedelta(days=5)).timestamp()),
            secondary_expired=False,
        )
        pre_snap = cw.ZoneSnapshot(
            banner_text=stale_inline, banner_boxes=[],
            input_text="Làm việc với Codex", input_boxes=[],
            chat_text="Ban da dat gidi han su dung.", chat_boxes=[],
            chat_thumb=np.full((96, 160), 10, dtype=np.uint8),
            capture_source="mss", window_rect=(0, 0, 1920, 1040),
        )
        post_snap = cw.ZoneSnapshot(
            banner_text=stale_inline, banner_boxes=[],
            input_text="Làm việc với Codex", input_boxes=[],
            chat_text="Ban da dat gidi han su dung.\nĐã tiếp tục xử lý.\nĐang xử lý…", chat_boxes=[],
            chat_thumb=np.full((96, 160), 40, dtype=np.uint8),
            capture_source="mss", window_rect=(0, 0, 1920, 1040),
        )
        # Also verify evaluate_send_verification allows stale same lock when input cleared & chat changed
        vr = cw.evaluate_send_verification(pre_snap, post_snap, cw.DEFAULT_CONFIG["resume_prompt"], cw.DEFAULT_CONFIG)
        self.assertTrue(vr.verified, f"Expected stale-same-lock verified, got: {vr}")

        with tempfile.TemporaryDirectory() as tmp:
            cfg = dict(
                cw.DEFAULT_CONFIG,
                history_file=str(Path(tmp) / "h.json"),
                send_method="gui_only",
                codex_state_dir=str(tmp),
            )
            eng = cw.WatcherEngine(cfg, logger, config_path=Path(tmp) / "c.json", dry_run=False)
            ocr_mock = mock.MagicMock()
            ocr_mock.find_matching_boxes.return_value = []
            with mock.patch("codex_quota_watcher.find_codex_window", return_value=fake_win), \
                 mock.patch("codex_quota_watcher.activate_window", return_value=True), \
                 mock.patch("codex_quota_watcher.read_codex_local_quota", return_value=q_expired), \
                 mock.patch("codex_quota_watcher.get_codex_latest_activity_epoch", side_effect=[100.0, 9999999999.0]), \
                 mock.patch.object(eng, "_sleep_interruptible", return_value="timeout"), \
                 mock.patch.object(eng, "_capture_zones_safe", side_effect=[pre_snap, post_snap]):
                ok = eng._run_verify_until_success(ocr_mock, "05:39:45", "05:41:15", manual_trigger=False)
            self.assertTrue(ok)
            ocr_mock.send_prompt_safe.assert_called_once()

    def test_sidebar_excluded_from_banner_zone_ocr(self) -> None:
        backend = cw.OCRBackend(dict(cw.DEFAULT_CONFIG), logging.getLogger("test_sidebar"))
        fp = Path(r"C:\Windows\Fonts\segoeui.ttf")
        font = ImageFont.truetype(str(fp), 16) if fp.exists() else ImageFont.load_default()
        img = Image.new("RGB", (1920, 1040), color=(24, 24, 27))
        d = ImageDraw.Draw(img)
        # Put toxic quota words strictly inside the left sidebar (x=20..320)
        d.text((24, 700), "Hết lượt sử dụng Codex", fill=(244, 244, 245), font=font)
        d.text((24, 760), "Đặt lại vào 23:59", fill=(244, 244, 245), font=font)
        # Clean main pane (x >= 420)
        d.rounded_rectangle([460, 915, 1500, 1005], radius=16, fill=(39, 39, 42))
        d.text((485, 942), "Làm việc với Codex", fill=(160, 160, 170), font=font)

        snap = backend.analyze_zones_from_image(np.array(img)[:, :, ::-1].copy())
        self.assertIsNone(cw.parse_quota_notice(snap.banner_text, cw.DEFAULT_CONFIG))
        self.assertFalse(cw.is_quota_locked(snap.banner_text, cw.DEFAULT_CONFIG)[0])

    def test_printwindow_capture_does_not_wake_display(self) -> None:
        logger = logging.getLogger("test_no_wake")
        fake_win = cw.WindowInfo(
            hwnd=2222, pid=12828, process_name="ChatGPT.exe",
            exe_path=r"C:\Program Files\WindowsApps\OpenAI.Codex\app\ChatGPT.exe",
            title="ChatGPT", class_name="Chrome_WidgetWin_1",
            rect=(0, 0, 1280, 800), is_minimized=False,
        )
        fake_img = np.zeros((800, 1280, 3), dtype=np.uint8)
        fake_snap = cw.ZoneSnapshot(
            banner_text="a\nb",
            banner_boxes=[
                cw.OCRBox("a", "a", "a", 0.9, 500, 700, 690),
                cw.OCRBox("b", "b", "b", 0.9, 500, 740, 730),
            ],
            input_text="b", input_boxes=[], chat_text="", chat_boxes=[],
            chat_thumb=np.zeros((96, 160), dtype=np.uint8), capture_source="PrintWindow",
            window_rect=(0, 0, 1280, 800),
        )
        with tempfile.TemporaryDirectory() as tmp:
            cfg = dict(
                cw.DEFAULT_CONFIG,
                history_file=str(Path(tmp) / "h.json"),
                send_method="gui_only",
                codex_state_dir=str(tmp),
            )
            eng = cw.WatcherEngine(cfg, logger, config_path=Path(tmp) / "c.json")
            ocr_mock = mock.MagicMock()
            ocr_mock._capture_window_printwindow.return_value = (fake_img, 0, 0)
            ocr_mock.analyze_zones_from_image.return_value = fake_snap
            with mock.patch("codex_quota_watcher.find_codex_window", return_value=fake_win), \
                 mock.patch.object(eng, "_wake_display_if_needed") as mk_wake:
                snap = eng._capture_zones_safe(ocr_mock, cfg, prefer_mss=False)
            self.assertIsNotNone(snap)
            mk_wake.assert_not_called()

    def test_has_future_ocr_reset_distinguishes_past_vs_future(self) -> None:
        now = datetime.datetime(2026, 12, 30, 5, 41, 0)
        self.assertFalse(cw.has_future_ocr_reset("Bạn đã đạt giới hạn sử dụng, đặt lại vào 05:39", cw.DEFAULT_CONFIG, now=now))
        self.assertTrue(cw.has_future_ocr_reset("Bạn đã đạt giới hạn sử dụng, đặt lại vào 06:30", cw.DEFAULT_CONFIG, now=now))
        self.assertTrue(cw.has_future_ocr_reset("Đặt lại sau 2 giờ 15 phút", cw.DEFAULT_CONFIG, now=now))
        self.assertFalse(cw.has_future_ocr_reset("Làm việc với Codex", cw.DEFAULT_CONFIG, now=now))

    def test_attachment_pill_detected_even_with_placeholder(self) -> None:
        _, _, placeholders, _ = cw.resolve_target_config(cw.DEFAULT_CONFIG)
        long_prompt = "Nội dung rất dài " * 80
        self.assertTrue(cw.is_prompt_still_in_input("Văn bản đã dán.txt\nLàm việc với Codex", long_prompt, placeholders))
        self.assertTrue(cw.is_prompt_still_in_input("pasted text\nWork with Codex", long_prompt, placeholders))
        self.assertTrue(cw.is_prompt_still_in_input("van_ban_da_dan.txt\nLàm việc với ChatGPT", long_prompt, placeholders))
        self.assertFalse(cw.is_prompt_still_in_input("Làm việc với Codex", long_prompt, placeholders))

    def test_paste_and_submit_foreground_lock_guard(self) -> None:
        # Wrong foreground window (even after activate_window retry) -> MUST NOT paste or press Enter
        with mock.patch.object(cw.user32, "GetForegroundWindow", return_value=9999), \
             mock.patch("codex_quota_watcher.activate_window", return_value=True) as mk_act, \
             mock.patch("codex_quota_watcher.pyautogui.hotkey") as mk_hot, \
             mock.patch("codex_quota_watcher.pyautogui.press") as mk_press:
            ok_wrong = cw.paste_and_submit("hello", expected_hwnd=1234)
        self.assertFalse(ok_wrong)
        mk_act.assert_called_once_with(1234)
        mk_hot.assert_not_called()
        mk_press.assert_not_called()

        # Matching foreground window -> pastes and submits cleanly
        with mock.patch.object(cw.user32, "GetForegroundWindow", return_value=1234), \
             mock.patch("codex_quota_watcher.pyperclip.paste", return_value="old"), \
             mock.patch("codex_quota_watcher.pyperclip.copy") as mk_copy, \
             mock.patch("codex_quota_watcher.pyautogui.hotkey") as mk_hot, \
             mock.patch("codex_quota_watcher.pyautogui.press") as mk_press, \
             mock.patch("codex_quota_watcher.time.sleep"):
            ok_right = cw.paste_and_submit("xin chào", expected_hwnd=1234)
        self.assertTrue(ok_right)
        self.assertEqual(mk_hot.call_count, 2)
        mk_press.assert_called_once_with("enter")
        self.assertEqual(mk_copy.call_args_list[-1].args[0], "old")

    def test_power_plan_controller_enter_and_restore(self) -> None:
        ult_guid = "e4cb1d70-f0ee-473a-ad89-a238e12f6776"
        calls: list[list[str]] = []

        def fake_run(cmd, **_kwargs):
            calls.append(cmd)
            res = mock.MagicMock()
            res.returncode = 0
            res.stderr = ""
            if "/list" in cmd:
                res.stdout = f"Power Scheme GUID: {cw.POWER_SAVER_GUID}  (Power saver)\nPower Scheme GUID: {ult_guid}  (Ultimate Performance) *"
            elif "/getactivescheme" in cmd:
                res.stdout = f"Power Scheme GUID: {ult_guid}  (Ultimate Performance)"
            else:
                res.stdout = ""
            return res

        ctrl = cw.PowerPlanController()
        with mock.patch("codex_quota_watcher.subprocess.run", side_effect=fake_run):
            ok_eco, _ = ctrl.enter_eco_mode()
            self.assertTrue(ok_eco)
            self.assertEqual(ctrl.saved_guid, ult_guid)
            ok_res, _ = ctrl.restore_original_plan()
            self.assertTrue(ok_res)
            self.assertIsNone(ctrl.saved_guid)

        set_calls = [c for c in calls if "/setactive" in c]
        self.assertEqual(set_calls, [
            ["powercfg", "/setactive", cw.POWER_SAVER_GUID],
            ["powercfg", "/setactive", ult_guid],
        ])

    def test_s3_wake_capability_parser_and_timer_mock(self) -> None:
        a_ok = "The following sleep states are available on this system:\n    Standby (S3)\nThe following sleep states are not available on this system:\n    Hibernate"
        w_ok = "    Current AC Power Setting Index: 0x00000001\n    Current DC Power Setting Index: 0x00000000"
        s3, rtc, msg = cw.parse_s3_wake_capability(a_ok, w_ok)
        self.assertTrue(s3)
        self.assertTrue(rtc)
        self.assertIn("sẵn sàng", msg)

        a_no = "The following sleep states are available on this system:\n    Standby (S0 Low Power Idle)\nThe following sleep states are not available on this system:\n    Standby (S3)"
        s3_n, rtc_n, _ = cw.parse_s3_wake_capability(a_no, "Current AC Power Setting Index: 0x00000000")
        self.assertFalse(s3_n)
        self.assertFalse(rtc_n)

        fake_powr = mock.MagicMock()
        fake_powr.SetSuspendState.return_value = 1
        with mock.patch.object(cw.kernel32, "CreateWaitableTimerW", return_value=42), \
             mock.patch.object(cw.kernel32, "SetWaitableTimer", return_value=1) as mk_set, \
             mock.patch.object(cw.kernel32, "CancelWaitableTimer") as mk_cancel, \
             mock.patch.object(cw.kernel32, "CloseHandle") as mk_close, \
             mock.patch.object(cw.ctypes.windll, "powrprof", fake_powr, create=True):
            ok_s3, _ = cw.sleep_pc_with_wake_timer(300, logging.getLogger("test_s3"))

        self.assertTrue(ok_s3)
        # fResume must be True (arg index 5)
        self.assertTrue(mk_set.call_args.args[5])
        # DisableWakeEvent must be False (arg index 2)
        self.assertFalse(bool(fake_powr.SetSuspendState.call_args.args[2].value))
        mk_cancel.assert_called_once_with(42)
        mk_close.assert_called_once_with(42)

    def test_timeout_power_action_shutdown_and_sleep_user_active_cancel(self) -> None:
        ev = cw.threading.Event()
        logger = logging.getLogger("test_timeout_pwr")

        fake_proc = mock.MagicMock(returncode=0, stdout="", stderr="")
        with mock.patch("codex_quota_watcher.subprocess.run", return_value=fake_proc) as mk_run:
            ok_sd, _ = cw.execute_timeout_power_action("shutdown", ev, logger)
        self.assertTrue(ok_sd)
        cmd = mk_run.call_args.args[0]
        self.assertEqual(cmd[:4], ["shutdown", "/s", "/t", "60"])

        fake_powr = mock.MagicMock()
        with mock.patch("codex_quota_watcher.time.monotonic", side_effect=[0.0, 31.0]), \
             mock.patch("codex_quota_watcher.get_user_idle_seconds", return_value=3.0), \
             mock.patch.object(cw.ctypes.windll, "powrprof", fake_powr, create=True):
            ok_sl, msg_sl = cw.execute_timeout_power_action("sleep", ev, logger)
        self.assertFalse(ok_sl)
        self.assertIn("hủy", msg_sl.lower())
        fake_powr.SetSuspendState.assert_not_called()

    def test_failure_diagnostic_bundle_and_pruning(self) -> None:
        import os

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            snap = cw.ZoneSnapshot(
                banner_text="Lỗi mẫu", banner_boxes=[], input_text="Làm việc với Codex", input_boxes=[],
                chat_text="Chat mẫu", chat_boxes=[], chat_thumb=np.zeros((96, 160), dtype=np.uint8),
                capture_source="mss", window_rect=(0, 0, 800, 600),
            )
            img = np.zeros((100, 120, 3), dtype=np.uint8)
            for i in range(12):
                p = cw.save_failure_diagnostic_bundle(
                    base, "stepC_fail", i + 1, "test reason", snap, img, "5h 80%", max_keep=5
                )
                self.assertIsNotNone(p)
                os.utime(p, (1000 + i * 10, 1000 + i * 10))
                png = p.with_suffix(".png")
                self.assertTrue(png.exists())
                os.utime(png, (1000 + i * 10, 1000 + i * 10))

            out_dir = base / "debug_failures"
            txts = list(out_dir.glob("*.txt"))
            pngs = list(out_dir.glob("*.png"))
            self.assertEqual(len(txts), 5)
            self.assertEqual(len(pngs), 5)

    def test_list_recent_codex_threads_and_preflight_check(self) -> None:
        import sqlite3

        with tempfile.TemporaryDirectory() as tmp:
            codex_dir = Path(tmp) / ".codex"
            codex_dir.mkdir(parents=True)
            db = codex_dir / "state_5.sqlite"
            con = sqlite3.connect(str(db))
            con.execute(
                "CREATE TABLE threads (id TEXT, name TEXT, title TEXT, first_user_message TEXT, "
                "source TEXT, archived INTEGER, updated_at INTEGER, cwd TEXT, rollout_path TEXT)"
            )
            con.execute(
                "INSERT INTO threads VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("t1", "Dự án TVU Quiz", "", "", "vscode", 0, 1798600000, r"C:\work\tvu", ""),
            )
            con.execute(
                "INSERT INTO threads VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("t2", "", '# Files pasted by the user:\n## "Tiếp tục sửa giao diện chính": x.txt', "", "vscode", 0, 1798590000, r"C:\work\app", ""),
            )
            con.execute(
                "INSERT INTO threads VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("t_sub", "Subagent hidden", "", "", '{"subagent":{}}', 0, 1798610000, r"C:\work\app", ""),
            )
            con.execute(
                "INSERT INTO threads VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("t_arch", "Archived hidden", "", "", "vscode", 1, 1798620000, r"C:\work\app", ""),
            )
            con.commit()
            con.close()

            cfg = dict(cw.DEFAULT_CONFIG, codex_state_dir=str(codex_dir))
            threads = cw.list_recent_codex_threads(cfg, limit=5)
            self.assertEqual([t["id"] for t in threads], ["t1", "t2"])
            self.assertEqual(threads[0]["label"], "Dự án TVU Quiz")
            self.assertEqual(threads[1]["label"], "Tiếp tục sửa giao diện chính")

            with mock.patch("codex_quota_watcher.check_internet_connection", return_value=True):
                checks = cw.run_preflight_check(cfg)
            self.assertEqual(len(checks), 8)
            for item in checks:
                self.assertIn(item["level"], ("ok", "warn", "fail"))
                self.assertTrue(item["name"])
                self.assertTrue(item["detail"])

    def test_gui_new_power_and_reliability_controls_save(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg = dict(cw.DEFAULT_CONFIG)
            cfg["history_file"] = str(Path(tmp) / "history.json")
            cfg["log_file"] = ""
            cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

            app = cgui.CodexWatcherApp(
                config_path=cfg_path,
                start_engine=False,
                start_tray=False,
                smoke_test=True,
            )
            try:
                self.assertTrue(app.force_display_off_var.get())
                self.assertTrue(app.eco_power_var.get())
                self.assertFalse(app.s3_sleep_var.get())
                self.assertEqual(app.timeout_action_seg.get(), "Không")
                self.assertTrue(app.auto_recover_var.get())
                self.assertTrue(app.check_net_var.get())
                self.assertTrue(app.save_diag_var.get())

                app.force_display_off_var.set(False)
                app.s3_sleep_var.set(True)
                app.timeout_action_seg.set("Tắt máy")
                app.auto_recover_var.set(False)
                app.check_net_var.set(False)
                app.save_diag_var.set(False)
                app._save_config_from_widgets()

                saved = json.loads(cfg_path.read_text(encoding="utf-8"))
                self.assertFalse(saved["force_display_off_in_countdown"])
                self.assertTrue(saved["s3_sleep_wake_in_countdown"])
                self.assertEqual(saved["timeout_power_action"], "shutdown")
                self.assertFalse(saved["auto_recover_frozen_codex"])
                self.assertFalse(saved["check_internet_before_send"])
                self.assertFalse(saved["save_failure_diagnostics"])
                ind = app.awake_indicator.cget("text")
                self.assertIn("Tắt màn khi chờ", ind)
                self.assertIn("S3", ind)
                self.assertIn("TIMEOUT: Tắt", ind)
            finally:
                app.quit_app()

    def test_find_codex_processes_ignores_cli_daemons_and_sandbox_service(self) -> None:
        def make_fake(pid: int, name: str, exe: str, cmdline: list[str]):
            p = mock.MagicMock()
            p.info = {"pid": pid, "name": name, "exe": exe, "cmdline": cmdline}
            return p

        fake_list = [
            make_fake(
                5948,
                "codex-windows-sandbox-service.exe",
                r"C:\Program Files\WindowsApps\OpenAI.Codex_26.1218\codex-windows-sandbox-service.exe",
                [],
            ),
            make_fake(
                12828,
                "ChatGPT.exe",
                r"C:\Program Files\WindowsApps\OpenAI.Codex_26.1218\app\ChatGPT.exe",
                [r"C:\Program Files\WindowsApps\OpenAI.Codex_26.1218\app\ChatGPT.exe"],
            ),
            make_fake(
                12999,
                "ChatGPT.exe",
                r"C:\Program Files\WindowsApps\OpenAI.Codex_26.1218\app\ChatGPT.exe",
                [r"ChatGPT.exe", "--type=renderer"],
            ),
            make_fake(
                13876,
                "codex.exe",
                r"C:\Users\Admin\AppData\Local\OpenAI\Codex\bin\abc\codex.exe",
                [r"codex.exe", "app-server", "--analytics-default-enabled"],
            ),
            make_fake(
                16388,
                "codex.exe",
                r"C:\Users\Admin\AppData\Local\OpenAI\Codex\bin\abc\codex.exe",
                [r"codex.exe", "exec-server", "--concurrent-requests", "32"],
            ),
        ]
        with mock.patch("codex_quota_watcher.psutil.process_iter", return_value=fake_list):
            found = cw.find_codex_processes(["ChatGPT.exe", "Codex.exe"])
        self.assertEqual([p["pid"] for p in found], [12828])

    def test_discover_codex_cli_executable_and_override(self) -> None:
        import os

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old_dir = root / "OpenAI" / "Codex" / "bin" / "oldhash"
            new_dir = root / "OpenAI" / "Codex" / "bin" / "newhash"
            old_dir.mkdir(parents=True)
            new_dir.mkdir(parents=True)
            old_exe = old_dir / "codex.exe"
            new_exe = new_dir / "codex.exe"
            old_exe.write_text("old", encoding="utf-8")
            new_exe.write_text("new", encoding="utf-8")
            os.utime(old_exe, (1000, 1000))
            os.utime(new_exe, (2000, 2000))

            with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(root)}), \
                 mock.patch("codex_quota_watcher.psutil.process_iter", return_value=[]), \
                 mock.patch("codex_quota_watcher.shutil.which", return_value=None):
                picked = cw.discover_codex_cli_executable(dict(cw.DEFAULT_CONFIG, codex_cli_path=""))
            self.assertEqual(picked, str(new_exe))

            # Explicit override wins
            picked_ov = cw.discover_codex_cli_executable(dict(cw.DEFAULT_CONFIG, codex_cli_path=str(old_exe)))
            self.assertEqual(picked_ov, str(old_exe))

    def test_is_thread_writer_locked_win32_sharing_violation(self) -> None:
        import ctypes

        with tempfile.TemporaryDirectory() as tmp:
            codex_dir = Path(tmp) / ".codex"
            lock_dir = codex_dir / "thread-writer-locks"
            lock_dir.mkdir(parents=True)
            tid = "11111111-2222-3333-4444-555555555555"
            lock_path = lock_dir / f"{tid}.lock"
            lock_path.write_text("", encoding="utf-8")

            # Unlocked initially
            self.assertFalse(cw.is_thread_writer_locked(codex_dir, tid))

            # Acquire exclusive Win32 handle (dwShareMode=0)
            k32 = ctypes.windll.kernel32
            k32.CreateFileW.restype = ctypes.c_void_p
            h = k32.CreateFileW(str(lock_path), 0x80000000, 0, None, 3, 0, None)
            self.assertNotEqual(h, ctypes.c_void_p(-1).value)
            try:
                self.assertTrue(cw.is_thread_writer_locked(codex_dir, tid))
                self.assertEqual(cw.get_actively_locked_thread_ids(codex_dir), [tid])
            finally:
                k32.CloseHandle(ctypes.c_void_p(h))

            # Released after handle closes
            self.assertFalse(cw.is_thread_writer_locked(codex_dir, tid))

    def test_resolve_target_codex_thread_priority(self) -> None:
        import sqlite3

        with tempfile.TemporaryDirectory() as tmp:
            codex_dir = Path(tmp) / ".codex"
            codex_dir.mkdir(parents=True)
            db = codex_dir / "state_5.sqlite"
            con = sqlite3.connect(str(db))
            con.execute(
                "CREATE TABLE threads (id TEXT, name TEXT, title TEXT, first_user_message TEXT, "
                "source TEXT, archived INTEGER, updated_at INTEGER, cwd TEXT, approval_mode TEXT, sandbox_policy TEXT)"
            )
            con.execute(
                "INSERT INTO threads VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("uuid-1", "Alpha Project", "", "", "vscode", 0, 1798600200, r"C:\a", "never", '{"type":"disabled"}'),
            )
            con.execute(
                "INSERT INTO threads VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("uuid-2", "Beta Quiz App", "", "", "vscode", 0, 1798600100, r"C:\b", "on-request", '{"type":"workspace-write"}'),
            )
            con.commit()
            con.close()

            base = dict(cw.DEFAULT_CONFIG, codex_state_dir=str(codex_dir))
            # 1. Exact UUID wins even if name differs
            th_id = cw.resolve_target_codex_thread(dict(base, target_thread_id="uuid-2", target_chat_name="Alpha"))
            self.assertEqual(th_id["id"], "uuid-2")
            # 2. Target name match
            th_name = cw.resolve_target_codex_thread(dict(base, target_chat_name="Beta Quiz"))
            self.assertEqual(th_name["id"], "uuid-2")
            # 3. Unknown target name returns None (never pick wrong thread!)
            self.assertIsNone(cw.resolve_target_codex_thread(dict(base, target_chat_name="Khong ton tai 999")))
            # 4. Empty target prefers actively locked thread
            with mock.patch("codex_quota_watcher.get_actively_locked_thread_ids", return_value=["uuid-2"]):
                th_lock = cw.resolve_target_codex_thread(base)
            self.assertEqual(th_lock["id"], "uuid-2")
            # 5. Otherwise fallback to newest thread
            with mock.patch("codex_quota_watcher.get_actively_locked_thread_ids", return_value=[]):
                th_new = cw.resolve_target_codex_thread(base)
            self.assertEqual(th_new["id"], "uuid-1")

    def test_preflight_detects_stale_deleted_watcher_pin_and_recovers_to_codex_pin(self) -> None:
        import sqlite3

        with tempfile.TemporaryDirectory() as tmp:
            codex_dir = Path(tmp) / ".codex"
            codex_dir.mkdir(parents=True)
            db = codex_dir / "state_5.sqlite"
            con = sqlite3.connect(str(db))
            con.execute(
                "CREATE TABLE threads (id TEXT, name TEXT, title TEXT, first_user_message TEXT, "
                "source TEXT, archived INTEGER, updated_at INTEGER, cwd TEXT, approval_mode TEXT, sandbox_policy TEXT)"
            )
            con.execute(
                "INSERT INTO threads VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    "uuid-live-1234",
                    "THƯ MỤC DỰ ÁN: TVU_LuyenThi",
                    "",
                    "",
                    "vscode",
                    0,
                    1798824809,
                    r"C:\app",
                    "never",
                    '{"type":"disabled"}',
                ),
            )
            con.commit()
            con.close()

            gs = codex_dir / ".codex-global-state.sqlite"
            con2 = sqlite3.connect(str(gs))
            con2.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT)")
            con2.execute(
                "INSERT INTO settings VALUES (?, ?)",
                ("pinned-thread-ids", json.dumps(["uuid-live-1234"])),
            )
            con2.commit()
            con2.close()

            cfg = dict(
                cw.DEFAULT_CONFIG,
                codex_state_dir=str(codex_dir),
                target_thread_id="uuid-deleted",
                target_chat_name="Đoạn chat cũ đã xóa",
            )
            with mock.patch("codex_quota_watcher.check_internet_connection", return_value=True), \
                 mock.patch("codex_quota_watcher.discover_codex_cli_executable", return_value="codex.exe"):
                checks_stale = cw.run_preflight_check(cfg)

            c4 = next(c for c in checks_stale if c["name"].startswith("4."))
            c8 = next(c for c in checks_stale if c["name"].startswith("8."))
            self.assertEqual(c4["level"], "fail")
            self.assertEqual(c4.get("action"), "clear_stale_pin")
            self.assertIn("THƯ MỤC DỰ ÁN: TVU_LuyenThi", c4["detail"])
            self.assertEqual(c8["level"], "warn")
            self.assertIn("ghim cũ", c8["detail"])

            cfg_clean = dict(cfg, target_thread_id="", target_chat_name="")
            with mock.patch("codex_quota_watcher.check_internet_connection", return_value=True), \
                 mock.patch("codex_quota_watcher.discover_codex_cli_executable", return_value="codex.exe"):
                checks_ok = cw.run_preflight_check(cfg_clean)

            c4_ok = next(c for c in checks_ok if c["name"].startswith("4."))
            c8_ok = next(c for c in checks_ok if c["name"].startswith("8."))
            self.assertEqual(c4_ok["level"], "ok")
            self.assertIn("THƯ MỤC DỰ ÁN: TVU_LuyenThi", c4_ok["detail"])
            self.assertEqual(c8_ok["level"], "ok")
            self.assertIn("uuid-liv", c8_ok["detail"])

    def test_build_codex_cli_command_and_real_subprocess_streaming(self) -> None:
        th_full = {"id": "tid-full", "approval_mode": "never", "sandbox_policy": '{"type":"disabled"}', "cwd": ""}
        th_safe = {"id": "tid-safe", "approval_mode": "on-request", "sandbox_policy": '{"type":"workspace-write"}', "cwd": ""}
        cmd_full = cw.build_codex_cli_resume_command("codex.exe", th_full, cw.DEFAULT_CONFIG)
        self.assertIn("--dangerously-bypass-approvals-and-sandbox", cmd_full)
        self.assertEqual(cmd_full[-2:], ["tid-full", "-"])
        cmd_safe = cw.build_codex_cli_resume_command("codex.exe", th_safe, cw.DEFAULT_CONFIG)
        self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", cmd_safe)
        self.assertEqual(cmd_safe[-2:], ["tid-safe", "-"])

        logger = logging.getLogger("test_cli_sub")
        ev = cw.threading.Event()
        long_utf8 = "Tiếp tục hoàn thành phần việc tiếng Việt đang dang dở. " * 30  # >1500 chars

        def run_fake(script: str) -> cw.CodexCLIRunResult:
            with mock.patch("codex_quota_watcher.build_codex_cli_resume_command", return_value=[sys.executable, "-c", script]):
                return cw.start_codex_cli_resume(sys.executable, th_full, long_utf8, cw.DEFAULT_CONFIG, logger, ev, startup_timeout=8.0)

        # Case 1: turn.started -> confirmed started (reads full UTF-8 stdin without blocking)
        res_ok = run_fake(
            "import sys, json, time; data = sys.stdin.buffer.read().decode('utf-8'); "
            "assert len(data) > 1000; "
            "print(json.dumps({'type': 'turn.started'}), flush=True); "
            "time.sleep(0.4)"
        )
        self.assertEqual(res_ok.status, "started")
        if res_ok.process is not None:
            res_ok.process.wait(timeout=5)

        # Case 2: quota limit JSON error
        res_q = run_fake(
            "import sys, json; sys.stdin.buffer.read(); "
            "print(json.dumps({'type': 'error', 'message': 'Rate limit exceeded, try again at 18:00'}), flush=True); "
            "sys.exit(1)"
        )
        self.assertEqual(res_q.status, "quota_locked")

        # Case 3: writer lock stderr error
        res_wl = run_fake(
            "import sys; sys.stdin.buffer.read(); "
            "print('Error: thread is already open in another app (writer lock)', file=sys.stderr, flush=True); "
            "sys.exit(1)"
        )
        self.assertEqual(res_wl.status, "writer_locked")

    def test_engine_auto_mode_uses_cli_when_unlocked_and_falls_back_to_gui_when_locked(self) -> None:
        logger = logging.getLogger("test_cli_auto")
        fake_thread = {
            "id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            "label": "Main Work",
            "cwd": "",
            "approval_mode": "never",
            "sandbox_policy": '{"type":"disabled"}',
            "is_locked": False,
        }
        with tempfile.TemporaryDirectory() as tmp:
            cfg = dict(
                cw.DEFAULT_CONFIG,
                history_file=str(Path(tmp) / "h.json"),
                send_method="auto",
                close_codex_desktop_for_cli=False,
                check_internet_before_send=False,
            )
            eng = cw.WatcherEngine(cfg, logger, config_path=Path(tmp) / "c.json", dry_run=False)
            ocr_mock = mock.MagicMock()

            # (a) Unlocked -> CLI runs and succeeds WITHOUT ever waking display or touching OCR/GUI
            cli_ok = cw.CodexCLIRunResult("completed", "Done!", process=None, thread_id=fake_thread["id"])
            with mock.patch("codex_quota_watcher.read_codex_local_quota", return_value=None), \
                 mock.patch("codex_quota_watcher.discover_codex_cli_executable", return_value="codex.exe"), \
                 mock.patch("codex_quota_watcher.resolve_target_codex_thread", return_value=fake_thread), \
                 mock.patch("codex_quota_watcher.is_thread_writer_locked", return_value=False), \
                 mock.patch("codex_quota_watcher.start_codex_cli_resume", return_value=cli_ok) as mk_cli, \
                 mock.patch.object(eng, "_wake_display_if_needed") as mk_wake, \
                 mock.patch("codex_quota_watcher.find_codex_window") as mk_win:
                ok = eng._run_verify_until_success(ocr_mock, "16:53:00", "16:54:30")
            self.assertTrue(ok)
            mk_cli.assert_called_once()
            mk_wake.assert_not_called()
            mk_win.assert_not_called()

            # (b) Locked + close_codex_desktop_for_cli=False -> auto falls back to GUI flow
            eng2 = cw.WatcherEngine(cfg, logger, config_path=Path(tmp) / "c.json", dry_run=True)
            fake_win = cw.WindowInfo(
                hwnd=111, pid=222, process_name="ChatGPT.exe", exe_path="ChatGPT.exe",
                title="ChatGPT", class_name="Chrome_WidgetWin_1", rect=(0, 0, 1200, 800), is_minimized=False,
            )
            clean_snap = cw.ZoneSnapshot(
                banner_text="Làm việc với Codex", banner_boxes=[], input_text="Làm việc với Codex",
                input_boxes=[], chat_text="Hi", chat_boxes=[], chat_thumb=np.zeros((96, 160), dtype=np.uint8),
            )
            with mock.patch("codex_quota_watcher.read_codex_local_quota", return_value=None), \
                 mock.patch("codex_quota_watcher.discover_codex_cli_executable", return_value="codex.exe"), \
                 mock.patch("codex_quota_watcher.resolve_target_codex_thread", return_value=fake_thread), \
                 mock.patch("codex_quota_watcher.is_thread_writer_locked", return_value=True), \
                 mock.patch("codex_quota_watcher.find_codex_window", return_value=fake_win), \
                 mock.patch("codex_quota_watcher.activate_window", return_value=True), \
                 mock.patch.object(eng2, "_capture_zones_safe", return_value=clean_snap), \
                 mock.patch.object(eng2, "_wake_display_if_needed"):
                ok2 = eng2._run_verify_until_success(ocr_mock, "16:53:00", "16:54:30")
            self.assertTrue(ok2)
            self.assertEqual(eng2.history.get_all_records()[-1]["status"], "DRY-RUN")

    def test_gui_phase2_cli_controls_and_thread_pin_save(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg = dict(cw.DEFAULT_CONFIG)
            cfg["history_file"] = str(Path(tmp) / "history.json")
            cfg["log_file"] = ""
            cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

            app = cgui.CodexWatcherApp(
                config_path=cfg_path,
                start_engine=False,
                start_tray=False,
                smoke_test=True,
            )
            try:
                self.assertEqual(app.send_method_seg.get(), "Tự động")
                self.assertFalse(app.close_desktop_for_cli_var.get())
                self.assertTrue(app.cli_full_access_var.get())
                self.assertEqual(app.mode_pill.cget("text"), "CLI → GUI")

                app.send_method_seg.set("Chỉ CLI")
                app.close_desktop_for_cli_var.set(True)
                app.cli_full_access_var.set(False)
                with mock.patch(
                    "codex_quota_watcher.resolve_target_codex_thread",
                    return_value={"id": "uuid-1234-5678", "label": "TVU Quiz"},
                ):
                    app._pick_target_chat("TVU Quiz", "uuid-1234-5678")

                saved = json.loads(cfg_path.read_text(encoding="utf-8"))
                self.assertEqual(saved["send_method"], "cli_only")
                self.assertTrue(saved["close_codex_desktop_for_cli"])
                self.assertFalse(saved["cli_inherit_full_access"])
                self.assertEqual(saved["target_chat_name"], "TVU Quiz")
                self.assertEqual(saved["target_thread_id"], "uuid-1234-5678")
                self.assertEqual(app.mode_pill.cget("text"), "Zero-UI CLI")
                self.assertIn("uuid-1234-5678", app.target_thread_lbl.cget("text"))
            finally:
                app.quit_app()

    def test_overnight_presets_apply_and_detect(self) -> None:
        base = dict(cw.DEFAULT_CONFIG)
        for preset_name in ("Ban ngày", "Treo đêm", "Ngủ sâu S3"):
            with self.subTest(preset=preset_name):
                updated = cw.apply_preset_to_config(base, preset_name)
                self.assertEqual(cw.detect_active_preset(updated), preset_name)
                self.assertEqual(updated["resume_prompt"], base["resume_prompt"])

        custom = cw.apply_preset_to_config(base, "Treo đêm")
        custom["eco_power_plan_in_countdown"] = False
        self.assertEqual(cw.detect_active_preset(custom), "Tùy chỉnh")

    def test_gui_preset_one_tap_and_advanced_accordion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg = dict(cw.DEFAULT_CONFIG)
            cfg["history_file"] = str(Path(tmp) / "history.json")
            cfg["log_file"] = ""
            cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

            app = cgui.CodexWatcherApp(
                config_path=cfg_path,
                start_engine=False,
                start_tray=False,
                smoke_test=True,
            )
            try:
                app._apply_preset("Treo đêm")
                s1 = json.loads(cfg_path.read_text(encoding="utf-8"))
                self.assertTrue(s1["allow_display_off_while_waiting"])
                self.assertTrue(s1["force_display_off_in_countdown"])
                self.assertTrue(s1["eco_power_plan_in_countdown"])
                self.assertFalse(s1["s3_sleep_wake_in_countdown"])
                self.assertEqual(s1["timeout_power_action"], "sleep")
                self.assertEqual(app.home_preset_seg.get(), "Treo đêm")
                self.assertEqual(app.settings_preset_seg.get(), "Treo đêm")

                app._apply_preset("Ngủ sâu S3")
                s2 = json.loads(cfg_path.read_text(encoding="utf-8"))
                self.assertEqual(s2["send_method"], "cli_only")
                self.assertTrue(s2["s3_sleep_wake_in_countdown"])
                self.assertTrue(s2["close_codex_desktop_for_cli"])
                self.assertEqual(s2["timeout_power_action"], "shutdown")

                self.assertFalse(app._adv_expanded)
                app._toggle_advanced_settings()
                self.assertTrue(app._adv_expanded)
                app._toggle_advanced_settings()
                self.assertFalse(app._adv_expanded)
            finally:
                app.quit_app()

    def test_single_instance_mutex_detects_duplicate(self) -> None:
        import ctypes
        import uuid

        mname = f"Local\\CQW_Test_{uuid.uuid4().hex}"
        h1 = cgui.acquire_single_instance_mutex(name=mname, focus_existing=False)
        self.assertIsNotNone(h1)
        try:
            h2 = cgui.acquire_single_instance_mutex(name=mname, focus_existing=False)
            self.assertIsNone(h2)
        finally:
            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(h1))

        h3 = cgui.acquire_single_instance_mutex(name=mname, focus_existing=False)
        self.assertIsNotNone(h3)
        ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(h3))

    def test_codex_desktop_pinned_thread_auto_detected_in_preflight_and_resolver(self) -> None:
        import sqlite3

        with tempfile.TemporaryDirectory() as tmp:
            codex_dir = Path(tmp) / ".codex"
            codex_dir.mkdir(parents=True)

            db = codex_dir / "state_5.sqlite"
            con = sqlite3.connect(str(db))
            con.execute(
                "CREATE TABLE threads (id TEXT, name TEXT, title TEXT, first_user_message TEXT, "
                "source TEXT, archived INTEGER, updated_at INTEGER, cwd TEXT, approval_mode TEXT, sandbox_policy TEXT)"
            )
            con.execute(
                "INSERT INTO threads VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("t1", "Chat moi nhat", "", "", "vscode", 0, 1798620000, r"C:\a", "never", '{"type":"disabled"}'),
            )
            con.execute(
                "INSERT INTO threads VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("t2", "Chat da ghim trong Codex", "", "", "vscode", 0, 1798610000, r"C:\b", "never", '{"type":"disabled"}'),
            )
            con.commit()
            con.close()

            gs = codex_dir / ".codex-global-state.sqlite"
            gcon = sqlite3.connect(str(gs))
            gcon.execute("CREATE TABLE settings (scope TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY (scope, key))")
            gcon.execute("INSERT INTO settings VALUES ('global', 'pinned-thread-ids', ?)", (json.dumps(["t2"]),))
            gcon.commit()
            gcon.close()

            self.assertEqual(cw.get_codex_pinned_thread_ids(codex_dir), ["t2"])
            cfg = dict(cw.DEFAULT_CONFIG, codex_state_dir=str(codex_dir), target_chat_name="", target_thread_id="")
            resolved = cw.resolve_target_codex_thread(cfg)
            self.assertIsNotNone(resolved)
            self.assertEqual(resolved["id"], "t2")
            self.assertTrue(resolved["is_pinned"])

            with mock.patch("codex_quota_watcher.check_internet_connection", return_value=True):
                checks = cw.run_preflight_check(cfg)
            c4 = next(c for c in checks if c["name"].startswith("4."))
            self.assertEqual(c4["level"], "ok")
            self.assertIn("Chat da ghim trong Codex", c4["detail"])

    def test_display_off_idle_guard_and_no_repeat_spam(self) -> None:
        self.assertEqual(int(cw.DEFAULT_CONFIG["force_display_off_idle_seconds"]), 180)
        tick = cw.get_last_input_tick()
        self.assertIsInstance(tick, int)
        self.assertGreaterEqual(tick, 0)

    def test_history_ios_cards_render_today_and_past_days(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg = dict(cw.DEFAULT_CONFIG)
            cfg["history_file"] = str(Path(tmp) / "history.json")
            cfg["log_file"] = ""
            cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

            app = cgui.CodexWatcherApp(config_path=cfg_path, start_engine=False, start_tray=False, smoke_test=True)
            try:
                now = datetime.datetime.now()
                yday = now - datetime.timedelta(days=1)
                app.engine.history.add_record("Codex", "03:53", "03:54:30", 1, "THÀNH CÔNG", "past note", now=yday)
                app.engine.history.add_record("Codex", "16:53", "16:54:30", 1, "THÀNH CÔNG", "today note", now=now)
                app._refresh_history_view()
                children = app.history_scroll.winfo_children()
                self.assertGreaterEqual(len(children), 4)
            finally:
                app.quit_app()


if __name__ == "__main__":
    unittest.main()
