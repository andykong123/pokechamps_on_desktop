"""Unit tests for config persistence, ADB device parsing, and scrcpy CLI building."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.config_manager import ConfigManager
from app.device_manager import parse_adb_devices_output
from app.presets import LaunchOptions, build_scrcpy_args


class TestConfigManager(unittest.TestCase):
    def test_defaults_and_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            mgr = ConfigManager(config_path=cfg_path)

            self.assertEqual(mgr.last_connect_ip_port, "")
            opts = mgr.get_launch_options()
            self.assertEqual(opts.preset, "high_60")
            self.assertTrue(opts.turn_screen_off)
            self.assertTrue(opts.stay_awake)
            self.assertTrue(opts.enable_audio)
            self.assertFalse(opts.always_on_top)
            self.assertEqual(opts.window_title, "Pokemon Champions PC")

            mgr.last_connect_ip_port = "192.168.0.42:5555"
            mgr.save_window_geometry(100, 120, 1280, 720)
            mgr.console_expanded = True

            reloaded = ConfigManager(config_path=cfg_path)
            self.assertEqual(reloaded.last_connect_ip_port, "192.168.0.42:5555")
            reloaded_opts = reloaded.get_launch_options()
            self.assertEqual(reloaded_opts.window_x, 100)
            self.assertEqual(reloaded_opts.window_y, 120)
            self.assertEqual(reloaded_opts.window_width, 1280)
            self.assertEqual(reloaded_opts.window_height, 720)
            self.assertTrue(reloaded.console_expanded)


class TestAdbParsing(unittest.TestCase):
    def test_parse_usb_and_wireless_devices(self) -> None:
        sample = """List of devices attached
R3CT80ABCDE            device product:dm3qksx model:SM_S918N device:dm3q transport_id:1
192.168.0.25:41234     device product:husky model:Pixel_8_Pro device:husky transport_id:2
adb-R3CT80ABCDE-xyz._adb-tls-connect._tcp device model:SM_S918N transport_id:3
ABC12345               unauthorized transport_id:4
"""
        devices = parse_adb_devices_output(sample)
        self.assertEqual(len(devices), 4)

        self.assertEqual(devices[0].connection_type, "유선")
        self.assertEqual(devices[0].model, "SM S918N")
        self.assertTrue(devices[0].is_ready)

        self.assertEqual(devices[1].connection_type, "무선")
        self.assertEqual(devices[1].model, "Pixel 8 Pro")

        self.assertEqual(devices[2].connection_type, "무선")
        self.assertEqual(devices[2].model, "SM S918N")

        self.assertEqual(devices[3].state, "unauthorized")
        self.assertFalse(devices[3].is_ready)


class TestScrcpyCommandBuilder(unittest.TestCase):
    def test_high_120_with_all_flags(self) -> None:
        opts = LaunchOptions(
            preset="high_120",
            turn_screen_off=True,
            stay_awake=True,
            enable_audio=True,
            always_on_top=True,
            window_title="Pokemon Champions PC",
            window_x=50,
            window_y=60,
            window_width=1440,
            window_height=810,
        )
        cmd = build_scrcpy_args("bin\\scrcpy.exe", opts, serial="R3CT80ABCDE")
        self.assertEqual(
            cmd,
            [
                "bin\\scrcpy.exe",
                "-s",
                "R3CT80ABCDE",
                "--max-fps=120",
                "--video-bit-rate=20M",
                "--turn-screen-off",
                "--stay-awake",
                "--always-on-top",
                "--window-title=Pokemon Champions PC",
                "--window-x=50",
                "--window-y=60",
                "--window-width=1440",
                "--window-height=810",
            ],
        )

    def test_wireless_tcpip_no_audio(self) -> None:
        opts = LaunchOptions(
            preset="wireless_60",
            turn_screen_off=False,
            stay_awake=False,
            enable_audio=False,
            always_on_top=False,
        )
        cmd = build_scrcpy_args(
            "bin\\scrcpy.exe",
            opts,
            tcpip_mode=True,
            tcpip_target="192.168.0.25:5555",
        )
        self.assertIn("--tcpip=192.168.0.25:5555", cmd)
        self.assertIn("--max-fps=60", cmd)
        self.assertIn("--video-bit-rate=10M", cmd)
        self.assertIn("--no-audio", cmd)
        self.assertNotIn("--turn-screen-off", cmd)
        self.assertNotIn("--stay-awake", cmd)


if __name__ == "__main__":
    unittest.main()
