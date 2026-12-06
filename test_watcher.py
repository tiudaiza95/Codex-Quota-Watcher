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
        self.assertTrue(Path(found).exists(), f"Detected Codex exe does not exist: {found}")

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
            cfg = dict(cw.DEFAULT_CONFIG, history_file=str(Path(tmp) / "h.json"))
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


if __name__ == "__main__":
    unittest.main()
