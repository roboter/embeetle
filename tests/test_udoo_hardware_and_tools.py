# Copyright © 2018-2026 Johan Cockx, Matic Kukovec & Kristof Mulier
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import json
import os
import pathlib
import stat
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_BEETLE_CORE = os.path.join(_REPO_ROOT, "beetle_core")
if _BEETLE_CORE not in sys.path:
    sys.path.insert(0, _BEETLE_CORE)
if "DISPLAY" not in os.environ:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import qt  # noqa: E402
import data  # noqa: E402
import os_checker  # noqa: E402
import purefunctions  # noqa: E402
import serverfunctions  # noqa: E402
import components.signaldispatcher as _signaldispatcher_  # noqa: E402
import components.singleton as _singleton_  # noqa: E402
import components.thread_switcher as _sw_  # noqa: E402
import hardware_api.hardware_api as _hardware_api_  # noqa: E402
import hardware_api.toolcat_unicum as _toolcat_unicum_  # noqa: E402
import beetle_console.mini_console as _mini_console_  # noqa: E402
import toolmanager.toolmanager as _toolmanager_  # noqa: E402
import toolmanager.version_extractor as _version_extractor_  # noqa: E402
import toolmanager_downloader.downloader as _downloader_  # noqa: E402


def _ensure_qt_app() -> qt.QApplication:
    """Ensure a QApplication and signal_dispatcher exist for headless tests."""
    app = qt.QApplication.instance()
    if app is None:
        app = qt.QApplication([])
    data.application = app
    if data.signal_dispatcher is None:
        data.signal_dispatcher = _signaldispatcher_.GlobalSignalDispatcher()
    _sw_.register_thread("main", qt.QThread.currentThread())
    return app


def _pump_until(predicate, timeout_s: float = 5.0) -> bool:
    """Process Qt events until predicate() becomes truthy or timeout expires."""
    app = _ensure_qt_app()
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    app.processEvents()
    return bool(predicate())


class _IsolatedEnvMixin:
    """Provide an isolated temporary ~/.embeetle directory per test."""

    def setUp(self) -> None:
        super().setUp()
        _ensure_qt_app()
        self._tmpdir_obj = tempfile.TemporaryDirectory()
        self.tmp_path = pathlib.Path(self._tmpdir_obj.name)
        self.fake_home = self.tmp_path / "home"
        self.fake_settings = self.fake_home / ".embeetle"
        self.fake_tools = self.fake_settings / "beetle_tools"
        self.fake_settings.mkdir(parents=True, exist_ok=True)
        self.fake_tools.mkdir(parents=True, exist_ok=True)

        self._saved_data = {
            "user_directory": data.user_directory,
            "settings_directory": data.settings_directory,
            "beetle_tools_directory": data.beetle_tools_directory,
            "rss_feed_cache": data.rss_feed_cache,
            "rss_local_file": data.rss_local_file,
            "debug_mode": data.debug_mode,
            "main_form": data.main_form,
            "toolman": data.toolman,
            "toolversion_extractor": data.toolversion_extractor,
            "internet_down": data.internet_down,
        }
        data.user_directory = str(self.fake_home).replace("\\", "/")
        data.settings_directory = str(self.fake_settings).replace("\\", "/")
        data.beetle_tools_directory = str(self.fake_tools).replace("\\", "/")
        data.rss_feed_cache = f"{data.settings_directory}/rss_feed.btl"
        data.rss_local_file = f"{data.settings_directory}/rss_cache.xml"
        data.debug_mode = False
        data.main_form = None
        data.toolman = None
        data.toolversion_extractor = None
        data.internet_down = False

        self._home_patcher = mock.patch.object(
            pathlib.Path, "home", return_value=self.fake_home
        )
        self._home_patcher.start()
        self._reset_singletons()
        return

    def tearDown(self) -> None:
        self._reset_singletons()
        self._home_patcher.stop()
        for k, v in self._saved_data.items():
            setattr(data, k, v)
        self._tmpdir_obj.cleanup()
        super().tearDown()
        return

    @staticmethod
    def _reset_singletons() -> None:
        _hardware_api_.DBSingleton._instances.clear()
        _singleton_.Singleton._instances.clear()
        _singleton_.Unicum._instances.clear()
        return


class TestUdooHardwareDb(_IsolatedEnvMixin, unittest.TestCase):
    """Test 1 (M1): Hardware DB, udoo-neo-m4 overrides, toolcat, and cache."""

    def test_udoo_neo_m4_board_chip_probe_manufacturer_contracts(self) -> None:
        hwdb = _hardware_api_.HardwareDB()

        board_dict = hwdb.get_board_dict("udoo-neo-m4")
        self.assertEqual(board_dict["default_probe"], "udooneo-m4uploader")

        chip_dict = hwdb.get_chip_dict("mcimx6x4evm10ab", "udoo-neo-m4")
        self.assertEqual(
            chip_dict["default_compiler_uid"],
            "gnu_arm_toolchain_12.2.1_32b",
        )
        self.assertEqual(
            chip_dict["default_flashtool_uid"],
            "udooneo_m4uploader_1.0.0_32b",
        )
        self.assertEqual(chip_dict["flashtool_patterns"], ["*udooneo*m4*"])

        probe_dict = hwdb.get_probe_dict("udooneo-m4uploader")
        self.assertEqual(probe_dict["manufacturer"], "udoo")
        self.assertIs(probe_dict["can_flash_bootloader"], False)
        self.assertIsNone(probe_dict["flash_rules_generator"])
        self.assertIsInstance(probe_dict["openocd"], dict)
        self.assertIs(probe_dict["needs_serial_port"], True)
        self.assertEqual(hwdb.standardize_manufacturer_name("udoo"), "udoo")
        return

    def test_toolcat_unicum_exename_and_defaults(self) -> None:
        flashtool_cat = _toolcat_unicum_.TOOLCAT_UNIC("FLASHTOOL")
        exe_cases = [
            ("udooneo_m4uploader_1.0.0_32b", "udooneo-m4uploader"),
            ("openocd_0.10.0_dev00973_32b", "openocd"),
            ("avrdude_7.3_64b", "avrdude"),
        ]
        for uid, expected_exe in exe_cases:
            with self.subTest(uid=uid):
                self.assertEqual(
                    flashtool_cat.get_flashtool_exename(uid),
                    expected_exe,
                )

        build_cat = _toolcat_unicum_.TOOLCAT_UNIC("BUILD_AUTOMATION")
        arch_cases = [
            ("linux-armv7l", "gnu_make_4.3.0_32b"),
            ("linux-x86_64", "gnu_make_4.2.1_64b"),
        ]
        for os_arch, expected_uid in arch_cases:
            with self.subTest(os_arch=os_arch):
                with mock.patch.object(
                    os_checker, "get_os_with_arch", return_value=os_arch
                ):
                    self.assertEqual(
                        build_cat.get_default_unique_id(
                            boardname="udoo-neo-m4",
                            chipname="mcimx6x4evm10ab",
                            probename="udooneo-m4uploader",
                        ),
                        expected_uid,
                    )
        return

    def test_hardware_cache_invalidation_on_json5_mtime_change(self) -> None:
        # Initial cold build writes cache file under temp .embeetle
        hwdb1 = _hardware_api_.HardwareDB()
        self.assertEqual(
            hwdb1.get_board_dict("udoo-neo-m4")["default_probe"],
            "udooneo-m4uploader",
        )
        cache_path = self.fake_settings / "hardware_cache" / "hardware_db.json"
        self.assertTrue(cache_path.is_file())

        # Second instantiation with unchanged resources should reuse cache
        _hardware_api_.DBSingleton._instances.clear()
        with mock.patch.object(
            _hardware_api_.HardwareDB,
            "reset",
            wraps=None,
            side_effect=AssertionError("Cache should not rebuild when fresh"),
        ):
            hwdb2 = _hardware_api_.HardwareDB()
            self.assertEqual(
                hwdb2.get_board_dict("udoo-neo-m4")["default_probe"],
                "udooneo-m4uploader",
            )

        # Touch a hardware json5 mtime while version.txt stays unchanged
        board_json = (
            pathlib.Path(data.resources_directory)
            / "hardware"
            / "board"
            / "nxp"
            / "imx6sx"
            / "udoo-neo-m4"
            / "board.json5"
        )
        orig_stat = board_json.stat()
        self.addCleanup(
            os.utime, board_json, (orig_stat.st_atime, orig_stat.st_mtime)
        )
        os.utime(board_json, (orig_stat.st_atime, orig_stat.st_mtime + 2.0))

        _hardware_api_.DBSingleton._instances.clear()
        with mock.patch.object(
            _hardware_api_.HardwareDB,
            "reset",
            autospec=True,
            wraps=_hardware_api_.HardwareDB.reset,
        ) as reset_spy:
            _hardware_api_.HardwareDB()
            self.assertGreaterEqual(reset_spy.call_count, 1)

        # Also ensure legacy cache without resource fingerprint rebuilds cleanly
        cached_data = json.loads(cache_path.read_text(encoding="utf-8"))
        for k in list(cached_data.keys()):
            if k not in (
                "board",
                "chip",
                "manufacturer",
                "probe",
                "project-layout",
                "tool-categories",
                "embeetle_version",
            ):
                del cached_data[k]
        cache_path.write_text(json.dumps(cached_data), encoding="utf-8")

        _hardware_api_.DBSingleton._instances.clear()
        with mock.patch.object(
            _hardware_api_.HardwareDB,
            "reset",
            autospec=True,
            wraps=_hardware_api_.HardwareDB.reset,
        ) as legacy_reset_spy:
            _hardware_api_.HardwareDB()
            self.assertGreaterEqual(legacy_reset_spy.call_count, 1)
        return


class TestUdooVersionExtractorAndToolmanager(
    _IsolatedEnvMixin, unittest.TestCase
):
    """Test 2 (M1): VersionExtractor, auto-chmod, and Toolmanager contracts."""

    def _make_dummy_exe(self, relpath: str) -> str:
        fpath = self.tmp_path / "tools" / relpath
        fpath.parent.mkdir(parents=True, exist_ok=True)
        fpath.write_bytes(b"\x7fELF\x01")
        fpath.chmod(0o755)
        return str(fpath).replace("\\", "/")

    def test_extract_toolversion_exact_uids(self) -> None:
        extractor = _version_extractor_.VersionExtractor()
        cases = [
            (
                "gnu_make/bin/make",
                b"GNU Make 4.3\nBuilt for arm-unknown-linux-gnueabihf\n",
                "gnu_make_4.3.0_32b",
            ),
            (
                "arm_gcc_nodate/bin/arm-none-eabi-gcc",
                b"arm-none-eabi-gcc (Arm GNU Toolchain 12.2.Rel1) 12.2.1\n",
                "gnu_arm_toolchain_12.2.1_32b",
            ),
            (
                "arm_gcc_date/bin/arm-none-eabi-gcc",
                (
                    b"arm-none-eabi-gcc (GNU Arm Embedded Toolchain 12.2.1) "
                    b"12.2.1 20221205\n"
                ),
                "gnu_arm_toolchain_12.2.1_32b",
            ),
            (
                "udooneo_m4uploader/udooneo-m4uploader",
                b"udooneo-m4uploader 1.0.0\n",
                "udooneo_m4uploader_1.0.0_32b",
            ),
        ]
        for relpath, stdout_bytes, expected_uid in cases:
            with self.subTest(relpath=relpath, expected_uid=expected_uid):
                exepath = self._make_dummy_exe(relpath)
                fake_proc = SimpleNamespace(
                    communicate=lambda b=stdout_bytes: (b, b"")
                )
                results = []
                with (
                    mock.patch.object(
                        os_checker, "is_os", side_effect=lambda x: x == "linux"
                    ),
                    mock.patch.object(
                        purefunctions,
                        "subprocess_popen",
                        return_value=fake_proc,
                    ),
                    mock.patch.object(
                        extractor, "is_64bit", return_value=False
                    ),
                ):
                    extractor.extract_toolversion(
                        exepath=exepath,
                        callback=results.append,
                    )
                self.assertEqual(len(results), 1)
                self.assertEqual(results[0]["unique_id"], expected_uid)
        return

    def test_extract_toolversion_noninteractive_auto_chmod(self) -> None:
        extractor = _version_extractor_.VersionExtractor()
        exepath = self._make_dummy_exe("uploader_perm/udooneo-m4uploader")
        os.chmod(exepath, 0o644)

        call_count = {"n": 0}

        def fake_popen(*args, **kwargs):
            call_count["n"] += 1
            if call_count["n"] == 1:
                raise PermissionError(13, "Permission denied")
            return SimpleNamespace(
                communicate=lambda: (b"udooneo-m4uploader 1.0.0\n", b"")
            )

        results = []
        with (
            mock.patch.object(
                os_checker, "is_os", side_effect=lambda x: x == "linux"
            ),
            mock.patch.object(
                purefunctions, "subprocess_popen", side_effect=fake_popen
            ),
            mock.patch.object(extractor, "is_64bit", return_value=False),
            mock.patch(
                "gui.dialogs.popupdialog.PopupDialog.question",
                side_effect=AssertionError(
                    "Must not show PopupDialog.question"
                ),
            ),
            mock.patch(
                "gui.dialogs.popupdialog.PopupDialog.ok",
                side_effect=AssertionError("Must not show PopupDialog.ok"),
            ),
        ):
            extractor.extract_toolversion(
                exepath=exepath,
                callback=results.append,
                interactive=False,
            )

        self.assertEqual(call_count["n"], 2)
        self.assertEqual(len(results), 1)
        self.assertEqual(
            results[0]["unique_id"], "udooneo_m4uploader_1.0.0_32b"
        )
        self.assertTrue(bool(os.stat(exepath).st_mode & stat.S_IXUSR))

        # Failure path when retry still raises PermissionError
        fail_results = []
        with (
            mock.patch.object(
                os_checker, "is_os", side_effect=lambda x: x == "linux"
            ),
            mock.patch.object(
                purefunctions,
                "subprocess_popen",
                side_effect=PermissionError(13, "Still denied"),
            ),
            mock.patch(
                "gui.dialogs.popupdialog.PopupDialog.question",
                side_effect=AssertionError(
                    "Must not show PopupDialog.question"
                ),
            ),
            mock.patch(
                "gui.dialogs.popupdialog.PopupDialog.ok",
                side_effect=AssertionError("Must not show PopupDialog.ok"),
            ),
        ):
            extractor.extract_toolversion(
                exepath=exepath,
                callback=fail_results.append,
                interactive=False,
            )
        self.assertEqual(len(fail_results), 1)
        self.assertIsNone(fail_results[0]["unique_id"])
        return

    def test_toolmanager_uid_normalization_and_lookup(self) -> None:
        _hardware_api_.HardwareDB()
        toolman = _toolmanager_.Toolmanager("project")
        fake_obj = SimpleNamespace(
            get_unique_id=lambda: "udooneo_m4uploader_1.0.0_32b",
            get_category=lambda: "FLASHTOOL",
            get_abspath=lambda: str(
                self.fake_tools
                / "udooneo_m4uploader_1.0.0_32b"
                / "udooneo-m4uploader"
            ).replace("\\", "/"),
            get_toolfolder=lambda: str(
                self.fake_tools / "udooneo_m4uploader_1.0.0_32b"
            ).replace("\\", "/"),
        )
        toolman._tp_nesteddict_ = {
            "FLASHTOOL": {
                "udooneo_m4uploader_1.0.0_32b": fake_obj,
            },
            "BUILD_AUTOMATION": {},
            "COMPILER_TOOLCHAIN": {},
        }

        self.assertTrue(
            toolman.unique_id_exists("udooneo_m4uploader_1.0.0_32b")
        )
        self.assertTrue(
            toolman.unique_id_exists("udooneo-m4uploader_1.0.0_32b")
        )
        self.assertIs(
            toolman.get_toolmanobj("udooneo_m4uploader_1.0.0_32b"),
            fake_obj,
        )
        self.assertIs(
            toolman.get_toolmanobj("udooneo-m4uploader_1.0.0_32b"),
            fake_obj,
        )
        self.assertFalse(
            toolman.unique_id_exists("udooneo_m4uploader_2.0.0_32b")
        )
        self.assertIsNone(
            toolman.get_toolmanobj("udooneo_m4uploader_2.0.0_32b")
        )
        return

    def test_wizard_download_tool_noninteractive_headless(self) -> None:
        _hardware_api_.HardwareDB()
        data.toolversion_extractor = _version_extractor_.VersionExtractor()
        toolman = _toolmanager_.Toolmanager("project")
        data.toolman = toolman
        data.main_form = None

        missing_parent = str(self.tmp_path / "missing_beetle_tools").replace(
            "\\", "/"
        )
        self.assertFalse(os.path.exists(missing_parent))

        fake_toolman_obj = SimpleNamespace(
            get_unique_id=lambda: "gnu_make_4.3.0_32b",
            is_saved=lambda: False,
        )

        def fake_download(
            tool_url,
            tool_folder,
            is_replacement,
            callback,
            callbackArg,
            **kwargs,
        ):
            os.makedirs(tool_folder, exist_ok=True)
            callback(True, callbackArg)
            return

        def fake_add_tool(
            dirpath_or_exepath, wiz, callback, callbackArg, **kwargs
        ):
            callback(fake_toolman_obj, callbackArg)
            return

        outcomes = []
        with (
            mock.patch.object(
                os_checker, "get_os_with_arch", return_value="linux-armv7l"
            ),
            mock.patch.object(
                _downloader_.Downloader(),
                "download_beetle_tool",
                side_effect=fake_download,
            ) as dl_mock,
            mock.patch.object(
                toolman, "add_tool", side_effect=fake_add_tool
            ) as add_mock,
            mock.patch(
                "gui.dialogs.popupdialog.PopupDialog.ok",
                side_effect=AssertionError("Must not show PopupDialog.ok"),
            ),
        ):
            toolman.wizard_download_tool(
                remote_uid="gnu_make_4.3.0_32b",
                parent_folder=missing_parent,
                callback=lambda ok, arg: outcomes.append((ok, arg)),
                callbackArg="done",
                interactive=False,
                auto_clean=True,
            )

        self.assertTrue(os.path.isdir(missing_parent))
        self.assertEqual(outcomes, [(True, "done")])
        self.assertTrue(dl_mock.call_args.kwargs.get("auto_clean"))
        self.assertIs(add_mock.call_args.kwargs.get("interactive"), False)

        # Failure path must suppress PopupDialog.ok and report False
        fail_outcomes = []

        def fake_download_fail(
            tool_url,
            tool_folder,
            is_replacement,
            callback,
            callbackArg,
            **kwargs,
        ):
            callback(False, callbackArg)
            return

        with (
            mock.patch.object(
                os_checker, "get_os_with_arch", return_value="linux-armv7l"
            ),
            mock.patch.object(
                _downloader_.Downloader(),
                "download_beetle_tool",
                side_effect=fake_download_fail,
            ),
            mock.patch(
                "gui.dialogs.popupdialog.PopupDialog.ok",
                side_effect=AssertionError("Must not show PopupDialog.ok"),
            ),
        ):
            toolman.wizard_download_tool(
                remote_uid="gnu_make_4.3.0_32b",
                parent_folder=missing_parent,
                callback=lambda ok, arg: fail_outcomes.append((ok, arg)),
                callbackArg="fail",
                interactive=False,
                auto_clean=True,
            )
        self.assertEqual(fail_outcomes, [(False, "fail")])
        return

    def test_github_tool_url_linux_armv7l(self) -> None:
        data.toolversion_extractor = _version_extractor_.VersionExtractor()
        expected = {
            "gnu_make_4.3.0_32b": (
                "https://github.com/roboter/build_automation/releases/"
                "download/linux-armv7l/gnu_make_4.3.0_32b.7z"
            ),
            "gnu_arm_toolchain_12.2.1_32b": (
                "https://github.com/roboter/compiler_toolchain/releases/"
                "download/linux-armv7l/gnu_arm_toolchain_12.2.1_32b.7z"
            ),
            "udooneo_m4uploader_1.0.0_32b": (
                "https://github.com/roboter/flashtool/releases/"
                "download/linux-armv7l/udooneo_m4uploader_1.0.0_32b.7z"
            ),
        }
        with mock.patch.object(
            os_checker, "get_os_with_arch", return_value="linux-armv7l"
        ):
            for uid, url in expected.items():
                with self.subTest(uid=uid):
                    self.assertEqual(
                        serverfunctions.get_github_tool_url(uid),
                        url,
                    )
        return

    def test_is_64bit_variants(self) -> None:
        extractor = _version_extractor_.VersionExtractor()
        cases = [
            (
                "elf32",
                "bin/tool_elf32",
                b"\x7fELF\x01\x01\x01\x00",
                "x86_64",
                False,
            ),
            (
                "elf64",
                "bin/tool_elf64",
                b"\x7fELF\x02\x01\x01\x00",
                "x86_64",
                True,
            ),
            (
                "script_32b_path",
                "tool_1.0.0_32b/wrapper",
                b"#!/bin/sh\necho 1.0\n",
                "x86_64",
                False,
            ),
            (
                "script_64b_path",
                "tool_1.0.0_64b/wrapper",
                b"#!/bin/sh\necho 1.0\n",
                "x86_64",
                True,
            ),
            (
                "script_armv7l",
                "tool/wrapper",
                b"#!/bin/sh\necho 1.0\n",
                "armv7l",
                False,
            ),
            ("short_elf", "bin/short", b"\x7fELF", "x86_64", False),
            ("empty_file", "bin/empty", b"", "x86_64", False),
        ]
        for label, rel, content, arch, expected in cases:
            with self.subTest(case=label):
                fpath = self.tmp_path / "bitness" / rel
                fpath.parent.mkdir(parents=True, exist_ok=True)
                fpath.write_bytes(content)
                with (
                    mock.patch.object(
                        os_checker, "is_os", side_effect=lambda x: x == "linux"
                    ),
                    mock.patch.object(
                        os_checker, "get_arch", return_value=arch
                    ),
                ):
                    self.assertIs(
                        extractor.is_64bit(str(fpath).replace("\\", "/")),
                        expected,
                    )
        return

    def test_downloader_auto_clean_closes_miniconsole(self) -> None:
        _hardware_api_.HardwareDB()
        dl = _downloader_.Downloader()
        dummy_archive = self.tmp_path / "dummy.7z"
        dummy_archive.write_bytes(b"7z")

        class _FakeMiniConsole(qt.QObject):
            instances = []

            def __init__(self, _title: str, fail_dl: bool = False) -> None:
                super().__init__()
                self.fail_dl = fail_dl
                self.closed = 0
                _FakeMiniConsole.instances.append(self)
                return

            def printout(self, *args, **kwargs) -> None:
                return

            def raise_(self) -> None:
                return

            def close(self) -> None:
                self.closed += 1
                return

            def download_file(
                self, url, show_prog, callback, callbackArg, *args
            ) -> None:
                if self.fail_dl:
                    callback(False, "socket.timeout", "", callbackArg)
                else:
                    callback(True, None, str(dummy_archive), callbackArg)
                return

            def sevenunzip_file_to_dir(
                self,
                spath,
                dpath,
                show_prog,
                protocol,
                callback,
                callbackArg,
                callbackThread,
            ) -> None:
                pathlib.Path(dpath).mkdir(parents=True, exist_ok=True)
                (pathlib.Path(dpath) / "extracted.bin").write_bytes(b"ok")
                callback((True, None))
                return

        for fail_dl in (False, True):
            with self.subTest(fail_dl=fail_dl):
                _FakeMiniConsole.instances.clear()
                tag = "fail" if fail_dl else "ok"
                tool_dir = self.fake_tools / f"tool_{tag}"
                tool_dir.mkdir(parents=True, exist_ok=True)
                stale_file = tool_dir / "stale.txt"
                stale_file.write_text("stale", encoding="utf-8")
                outcomes = []

                with (
                    mock.patch.object(
                        _mini_console_,
                        "MiniConsole",
                        side_effect=lambda title, f=fail_dl: _FakeMiniConsole(
                            title, fail_dl=f
                        ),
                    ),
                    mock.patch.object(
                        purefunctions,
                        "test_write_permissions",
                        return_value=True,
                    ),
                    mock.patch(
                        "gui.dialogs.popupdialog.PopupDialog.question",
                        side_effect=AssertionError(
                            "auto_clean=True must not prompt"
                        ),
                    ),
                ):
                    dl.download_beetle_tool(
                        tool_url="https://example.invalid/tool.7z",
                        tool_folder=str(tool_dir).replace("\\", "/"),
                        is_replacement=False,
                        auto_clean=True,
                        callback=lambda ok, arg: outcomes.append((ok, arg)),
                        callbackArg="res",
                    )
                    finished = _pump_until(
                        lambda: len(outcomes) > 0, timeout_s=8.0
                    )

                self.assertTrue(finished, "Downloader timed out")
                self.assertFalse(stale_file.exists())
                self.assertEqual(len(_FakeMiniConsole.instances), 1)
                self.assertGreaterEqual(
                    _FakeMiniConsole.instances[0].closed, 1
                )
                self.assertEqual(
                    outcomes, [(not fail_dl, "res")]
                )
        return


if __name__ == "__main__":
    unittest.main()
