"""Unit tests for config persistence, ADB/app parsing, and scrcpy CLI building."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.config_manager import ConfigManager
from app.device_manager import parse_adb_devices_output, parse_scrcpy_list_apps_output
from app.presets import (
    DISPLAY_MODE_MIRROR,
    DISPLAY_MODE_VIRTUAL,
    LaunchOptions,
    build_scrcpy_args,
)


class TestConfigManager(unittest.TestCase):
    def test_defaults_and_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            mgr = ConfigManager(config_path=cfg_path)

            self.assertEqual(mgr.last_connect_ip_port, "")
            opts = mgr.get_launch_options()
            self.assertEqual(opts.preset, "wireless_60")
            self.assertEqual(opts.display_mode, DISPLAY_MODE_VIRTUAL)
            self.assertEqual(opts.virtual_display_size, "fhd_landscape")
            self.assertEqual(opts.target_app_package, "jp.pokemon.pokemonchampions")
            self.assertTrue(opts.close_app_on_exit)
            self.assertTrue(opts.turn_screen_off)
            self.assertTrue(opts.stay_awake)
            self.assertTrue(opts.enable_audio)
            self.assertFalse(opts.always_on_top)
            self.assertEqual(opts.window_title, "Pokemon Champions PC")

            mgr.last_connect_ip_port = "192.168.0.42:5555"
            opts.target_app_package = "jp.pokemon.pokemonchampions"
            opts.virtual_display_size = "hd_plus_landscape"
            mgr.update_launch_options(opts)
            mgr.save_window_geometry(100, 120, 1280, 720)
            mgr.console_expanded = True

            reloaded = ConfigManager(config_path=cfg_path)
            self.assertEqual(reloaded.last_connect_ip_port, "192.168.0.42:5555")
            reloaded_opts = reloaded.get_launch_options()
            self.assertEqual(
                reloaded_opts.target_app_package, "jp.pokemon.pokemonchampions"
            )
            self.assertEqual(reloaded_opts.virtual_display_size, "hd_plus_landscape")
            self.assertEqual(reloaded_opts.window_x, 100)
            self.assertEqual(reloaded_opts.window_y, 120)
            self.assertEqual(reloaded_opts.window_width, 1280)
            self.assertEqual(reloaded_opts.window_height, 720)
            self.assertTrue(reloaded.console_expanded)


class TestAdbAndAppParsing(unittest.TestCase):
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

    def test_parse_scrcpy_list_apps_prioritizes_pokemon(self) -> None:
        sample = """scrcpy 5.0.1 <https://github.com/Genymobile/scrcpy>
List of apps:
 * Settings                       com.android.settings
 - YouTube                        com.google.android.youtube
 - Pokémon Champions              jp.pokemon.pokemonchampions
 - KakaoTalk                      com.kakao.talk
"""
        apps = parse_scrcpy_list_apps_output(sample)
        self.assertEqual(len(apps), 4)
        self.assertEqual(apps[0].package, "jp.pokemon.pokemonchampions")
        self.assertFalse(apps[0].is_system)
        self.assertEqual(apps[-1].package, "com.android.settings")
        self.assertTrue(apps[-1].is_system)


class TestScrcpyCommandBuilder(unittest.TestCase):
    def test_virtual_display_mode_with_start_app(self) -> None:
        opts = LaunchOptions(
            preset="high_60",
            display_mode=DISPLAY_MODE_VIRTUAL,
            virtual_display_size="fhd_landscape",
            target_app_package="jp.pokemon.pokemonchampions",
            close_app_on_exit=False,
            turn_screen_off=True,  # Turns off panel without locking Android
            stay_awake=True,
            enable_audio=True,
            always_on_top=False,
        )
        cmd = build_scrcpy_args("bin\\scrcpy.exe", opts, serial="R3CT80ABCDE")
        self.assertIn("--new-display=1920x1080/420", cmd)
        self.assertIn("--no-vd-destroy-content", cmd)
        self.assertIn("--start-app=jp.pokemon.pokemonchampions", cmd)
        self.assertIn("--mouse-bind=----:bhsn", cmd)
        self.assertIn("--keyboard=uhid", cmd)
        self.assertIn("--turn-screen-off", cmd)
        self.assertIn("--stay-awake", cmd)
        self.assertIn("--screen-off-timeout=21600", cmd)

    def test_high_120_with_all_flags(self) -> None:
        opts = LaunchOptions(
            preset="high_120",
            display_mode=DISPLAY_MODE_VIRTUAL,
            virtual_display_size="device_default",
            target_app_package="jp.pokemon.pokemonchampions",
            close_app_on_exit=True,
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
                "--new-display",
                "--start-app=jp.pokemon.pokemonchampions",
                "--max-fps=120",
                "--video-bit-rate=20M",
                "--mouse-bind=----:bhsn",
                "--no-mouse-hover",
                "--keyboard=uhid",
                "--turn-screen-off",
                "--stay-awake",
                "--screen-off-timeout=21600",
                "--always-on-top",
                "--window-title=Pokemon Champions PC",
                "--window-borderless",
                "--window-x=50",
                "--window-y=60",
                "--window-width=1440",
                "--window-height=810",
            ],
        )

    def test_wireless_tcpip_no_audio_device_default_vd(self) -> None:
        opts = LaunchOptions(
            preset="wireless_60",
            display_mode=DISPLAY_MODE_VIRTUAL,
            virtual_display_size="device_default",
            close_app_on_exit=True,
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
        self.assertIn("--new-display", cmd)
        self.assertNotIn("--no-vd-destroy-content", cmd)
        self.assertIn("--max-fps=60", cmd)
        self.assertIn("--video-bit-rate=10M", cmd)
        self.assertIn("--no-audio", cmd)
        self.assertNotIn("--turn-screen-off", cmd)
        self.assertNotIn("--stay-awake", cmd)

    def test_usb_to_tcpip_passes_serial_with_bare_tcpip(self) -> None:
        opts = LaunchOptions()
        cmd = build_scrcpy_args(
            "bin\\scrcpy.exe",
            opts,
            serial="R5KL308FPGH",
            tcpip_mode=True,
            tcpip_target=None,
        )
        self.assertIn("-s", cmd)
        self.assertIn("R5KL308FPGH", cmd)
        self.assertIn("--tcpip", cmd)


class TestWin32Helper(unittest.TestCase):
    def test_input_struct_size_matches_win32_abi(self) -> None:
        import ctypes
        from app.win32_helper import INPUT

        expected = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
        self.assertEqual(ctypes.sizeof(INPUT), expected)


class TestOcrHelpers(unittest.TestCase):
    def test_clean_ocr_pokemon_name_and_roi_bbox(self) -> None:
        from app.ocr_scanner import clean_ocr_pokemon_name, roi_to_screen_bbox

        self.assertEqual(clean_ocr_pokemon_name("갑 주 무 사 ♂ 100%"), "갑주무사")
        self.assertEqual(clean_ocr_pokemon_name("브리두라스!"), "브리두라스")
        self.assertEqual(
            roi_to_screen_bbox((100, 50, 1000, 500), [0.1, 0.2, 0.5, 0.4]),
            (200, 150, 600, 250),
        )

    def test_icon_database_loads_champions_templates(self) -> None:
        from app.icon_matcher import PokemonIconMatcher

        matcher = PokemonIconMatcher()
        self.assertTrue(matcher.ensure_loaded())
        names = {entry[1] for entry in matcher._entries}
        megas = [n for n in names if n.startswith("메가")]
        self.assertGreaterEqual(len(names), 250)
        self.assertGreaterEqual(len(megas), 40)
        self.assertIn("번치코", names)
        self.assertIn("메가번치코", names)
        self.assertIn("메가갑주무사", names)
        self.assertIn("브리두라스", names)

    def test_move_dictionary_and_fuzzy_matching(self) -> None:
        from app.move_scanner import load_korean_moves, match_korean_move_name

        moves = load_korean_moves()
        self.assertGreaterEqual(len(moves), 900)
        self.assertEqual(match_korean_move_name("와일드볼트"), "와일드볼트")
        self.assertEqual(match_korean_move_name("와일드믈트"), "와일드볼트")
        self.assertEqual(match_korean_move_name("및의장막"), "빛의장막")
        self.assertEqual(match_korean_move_name("대폭발"), "대폭발")

    def test_normalize_calc_label_strips_form_parens(self) -> None:
        from app.calc_overlay import _normalize_calc_label

        self.assertEqual(_normalize_calc_label("킬가르도 (실드폼)"), "킬가르도")
        self.assertEqual(_normalize_calc_label("메가 갸라도스"), "메가갸라도스")
        self.assertEqual(_normalize_calc_label("10만볼트"), "10만볼트")

    def test_updater_version_comparison(self) -> None:
        from app.updater import is_newer_version, parse_version_tuple

        self.assertEqual(parse_version_tuple("v1.2.3"), (1, 2, 3))
        self.assertTrue(is_newer_version("1.2.0", "1.1.0"))
        self.assertTrue(is_newer_version("1.1.1", "1.1.0"))
        self.assertFalse(is_newer_version("1.1.0", "1.1.0"))
        self.assertFalse(is_newer_version("1.0.9", "1.1.0"))

    def test_hwdec_crash_detection_and_fallback_cmd(self) -> None:
        from app.device_manager import (
            build_hwdec_fallback_cmd,
            is_windows_native_crash_exit_code,
        )

        self.assertTrue(is_windows_native_crash_exit_code(3221225620))   # 0xC0000094
        self.assertTrue(is_windows_native_crash_exit_code(-1073741676))  # signed 0xC0000094
        self.assertTrue(is_windows_native_crash_exit_code(3221225477))   # 0xC0000005
        self.assertFalse(is_windows_native_crash_exit_code(0))
        self.assertFalse(is_windows_native_crash_exit_code(1))
        self.assertFalse(is_windows_native_crash_exit_code(2))

        usb_cmd = ["scrcpy.exe", "-s", "R5KL20FWW8J", "--new-display=1920x1080/420"]
        self.assertEqual(
            build_hwdec_fallback_cmd(usb_cmd),
            ["scrcpy.exe", "-s", "R5KL20FWW8J", "--new-display=1920x1080/420", "--hwdec=disabled"],
        )

        tcpip_cmd = ["scrcpy.exe", "-s", "R5KL20FWW8J", "--tcpip", "--new-display=1920x1080/420"]
        self.assertEqual(
            build_hwdec_fallback_cmd(tcpip_cmd, connected_tcpip="192.168.45.44:5555"),
            ["scrcpy.exe", "-s", "192.168.45.44:5555", "--new-display=1920x1080/420", "--hwdec=disabled"],
        )

        args_default = build_scrcpy_args("scrcpy.exe", LaunchOptions(hardware_decoding=True))
        self.assertNotIn("--hwdec=disabled", args_default)
        args_sw = build_scrcpy_args("scrcpy.exe", LaunchOptions(hardware_decoding=False))
        self.assertIn("--hwdec=disabled", args_sw)

    def test_clean_relaunch_env_strips_pyinstaller_vars(self) -> None:
        from app.updater import _build_clean_relaunch_env

        fake_env = {
            "SystemRoot": r"C:\Windows",
            "_PYI_APPLICATION_HOME_DIR": r"C:\Temp\_MEI000079882",
            "_PYI_ARCHIVE_FILE": r"C:\App\PokeChampsLauncher.exe",
            "_MEIPASS2": r"C:\Temp\_MEI000079882",
            "TCL_LIBRARY": r"C:\Temp\_MEI000079882\_tcl_data",
            "PATH": r"C:\Temp\_MEI000079882;C:\Windows\System32",
        }
        cleaned = _build_clean_relaunch_env(fake_env)
        self.assertEqual(cleaned["SystemRoot"], r"C:\Windows")
        self.assertNotIn("_PYI_APPLICATION_HOME_DIR", cleaned)
        self.assertNotIn("_PYI_ARCHIVE_FILE", cleaned)
        self.assertNotIn("_MEIPASS2", cleaned)
        self.assertNotIn("TCL_LIBRARY", cleaned)
        self.assertEqual(cleaned["PATH"], r"C:\Windows\System32")

    def test_saved_sample_lookup_and_pref_decode(self) -> None:
        import json
        from app.calc_overlay import (
            _attacker_matches_sample,
            _decode_flutter_pref_json,
            find_saved_sample_for_pokemon,
        )

        payload = {"version": 2, "samples": [{"id": "1", "name": "메가염무왕", "state": {"pokemonNameKo": "메가염무왕", "ev": {"hp": 4}}}]}
        double_encoded = json.dumps(json.dumps(payload, ensure_ascii=False), ensure_ascii=False)
        decoded = _decode_flutter_pref_json(double_encoded)
        self.assertIsNotNone(decoded)
        self.assertEqual(len(decoded["samples"]), 1)

        samples = [
            {"id": "old", "name": "메가염무왕", "state": {"pokemonNameKo": "메가염무왕", "selectedItem": None}},
            {"id": "new", "name": "메가염무왕", "state": {"pokemonNameKo": "메가염무왕", "selectedItem": "Life Orb", "ev": {"attack": 252}}},
        ]
        found = find_saved_sample_for_pokemon(samples, "메가 염무왕")
        self.assertIsNotNone(found)
        self.assertEqual(found["id"], "new")
        self.assertTrue(_attacker_matches_sample({"pokemonNameKo": "메가염무왕", "selectedItem": "Life Orb", "ev": {"attack": 252}}, found))
        self.assertFalse(_attacker_matches_sample({"pokemonNameKo": "메가염무왕", "selectedItem": None, "ev": {"attack": 0}}, found))


if __name__ == "__main__":
    unittest.main()
