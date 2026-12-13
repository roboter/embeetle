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

if os.path.isdir(data.sys_esa) and data.sys_esa not in sys.path:
    sys.path.insert(0, data.sys_esa)
_LOCAL_SYS_ESA = os.path.join(_REPO_ROOT, "sys", "esa")
if os.path.isdir(_LOCAL_SYS_ESA) and _LOCAL_SYS_ESA not in sys.path:
    sys.path.insert(0, _LOCAL_SYS_ESA)

import functions  # noqa: E402
import os_checker  # noqa: E402
import purefunctions  # noqa: E402
import serverfunctions  # noqa: E402
import themes  # noqa: E402
import components.signaldispatcher as _signaldispatcher_  # noqa: E402
import components.singleton as _singleton_  # noqa: E402
import components.thread_switcher as _sw_  # noqa: E402
import hardware_api.file_generator as _file_generator_  # noqa: E402
import hardware_api.hardware_api as _hardware_api_  # noqa: E402
import gui.dialogs.projectcreationdialogs as _proj_creation_dialogs_  # noqa: E402
import project.startup.project_load as _project_load_  # noqa: E402
import project_generator.generator.project_generator as _pg_  # noqa: E402
import toolmanager.version_extractor as _version_extractor_  # noqa: E402
import toolmanager_downloader.downloader as _downloader_  # noqa: E402
import wizards.intro_wizard.intro_wizard as _intro_wizard_  # noqa: E402


def _ensure_qt_app() -> qt.QApplication:
    app = qt.QApplication.instance()
    if app is None:
        app = qt.QApplication([])
    data.application = app
    if data.painter is None:
        data.painter = qt.QPainter()
    if data.signal_dispatcher is None:
        data.signal_dispatcher = _signaldispatcher_.GlobalSignalDispatcher()
    _sw_.register_thread("main", qt.QThread.currentThread())
    return app


def _pump_until(predicate, timeout_s: float = 10.0) -> bool:
    app = _ensure_qt_app()
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    app.processEvents()
    return bool(predicate())


_REMOTE_TOOLLIST = [
    {
        "name": "gnu_make",
        "kind": "BUILD_AUTOMATION",
        "version": "4.3.0",
        "bitness": "32b",
        "unique_id": "gnu_make_4.3.0_32b",
    },
    {
        "name": "gnu_arm_toolchain",
        "kind": "COMPILER_TOOLCHAIN",
        "version": "12.2.1",
        "bitness": "32b",
        "unique_id": "gnu_arm_toolchain_12.2.1_32b",
    },
    {
        "name": "udooneo_m4uploader",
        "kind": "FLASHTOOL",
        "version": "1.0.0",
        "bitness": "32b",
        "unique_id": "udooneo_m4uploader_1.0.0_32b",
    },
]

_TTYMCC_PORTS = {
    "/dev/ttyMCC": {
        "name": "/dev/ttyMCC",
        "description": "UDOO Neo M4 MCC (/dev/ttyMCC)",
        "hwid": "imx_mcc_tty",
        "vid": None,
        "pid": None,
        "serial_number": "n/a",
        "manufacturer": "UDOO",
        "product": "UDOO Neo M4",
        "interface": None,
    }
}


class TestUdooRegressions(unittest.TestCase):
    """Regression probes uncovered during Gate 2 review."""

    def setUp(self) -> None:
        super().setUp()
        _ensure_qt_app()
        self._tmpdir_obj = tempfile.TemporaryDirectory()
        self.tmp_path = pathlib.Path(os.path.realpath(self._tmpdir_obj.name))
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
            "current_project": data.current_project,
            "source_analysis_only": data.source_analysis_only,
            "internet_down": data.internet_down,
            "theme": data.theme,
            "dashboard": data.dashboard,
            "filetree": data.filetree,
            "serial_port_data": data.serial_port_data,
            "default_project_create_directory": (
                data.default_project_create_directory
            ),
            "painter": data.painter,
        }
        self._reset_env()
        self._home_patcher = mock.patch.object(
            pathlib.Path, "home", return_value=self.fake_home
        )
        self._home_patcher.start()
        self._reset_singletons()
        _hardware_api_.HardwareDB()
        return

    def tearDown(self) -> None:
        app = qt.QApplication.instance()
        intro_wiz = (
            getattr(data.current_project, "intro_wiz", None)
            if data.current_project is not None
            else None
        )
        if intro_wiz is not None:
            if not intro_wiz.dead:
                try:
                    intro_wiz.self_destruct(callback=None, callbackArg=None)
                except Exception:
                    pass
            if app is not None:
                deadline = time.monotonic() + 5.0
                while time.monotonic() < deadline:
                    app.processEvents()
                    if (
                        data.current_project is None
                        or data.current_project.intro_wiz is None
                        or qt.sip.isdeleted(intro_wiz)
                    ):
                        break
                    time.sleep(0.01)
        _project_load_.load_callback = None
        _project_load_.load_callbackArg = None
        _project_load_.raw_proj_data = None
        _project_load_.seg_proj_data = None
        _project_load_.project_report = None
        if app is not None:
            app.processEvents()
        self._reset_singletons()
        self._home_patcher.stop()
        for k, v in self._saved_data.items():
            setattr(data, k, v)
        self._tmpdir_obj.cleanup()
        super().tearDown()
        return

    def _reset_env(self) -> None:
        data.user_directory = str(self.fake_home).replace("\\", "/")
        data.settings_directory = str(self.fake_settings).replace("\\", "/")
        data.beetle_tools_directory = str(self.fake_tools).replace("\\", "/")
        data.rss_feed_cache = f"{data.settings_directory}/rss_feed.btl"
        data.rss_local_file = f"{data.settings_directory}/rss_cache.xml"
        data.debug_mode = False
        data.main_form = None
        data.toolman = None
        data.toolversion_extractor = None
        data.current_project = None
        data.source_analysis_only = False
        data.internet_down = False
        data.dashboard = None
        data.filetree = None
        data.theme = themes.get("Air")
        data.serial_port_data = None
        data.default_project_create_directory = str(self.fake_home).replace(
            "\\", "/"
        )
        if data.painter is None:
            data.painter = qt.QPainter()
        return

    @staticmethod
    def _reset_singletons() -> None:
        _hardware_api_.DBSingleton._instances.clear()
        _singleton_.Singleton._instances.clear()
        _singleton_.Unicum._instances.clear()
        return

    def _create_fixture(
        self, name: str, json5_only: bool = False
    ) -> pathlib.Path:
        proj_dir = self.tmp_path / name
        (proj_dir / ".beetle").mkdir(parents=True, exist_ok=True)
        (proj_dir / "config").mkdir(parents=True, exist_ok=True)
        (proj_dir / "source").mkdir(parents=True, exist_ok=True)
        (proj_dir / "build").mkdir(parents=True, exist_ok=True)

        iface_v = str(functions.get_latest_makefile_interface_version())
        cfg = {
            "project_type": "makefile",
            "project_version": iface_v,
            "board_name": "udoo-neo-m4",
            "chip_name": "mcimx6x4evm10ab",
            "probe_name": "udooneo-m4uploader",
            "transport_protocol": "custom",
            "COM_port": "/dev/ttyMCC",
            "COMPILER_TOOLCHAIN": "gnu_arm_toolchain_12.2.1_32b",
            "BUILD_AUTOMATION": "gnu_make_4.3.0_32b",
            "FLASHTOOL": "udooneo_m4uploader_1.0.0_32b",
            "BUILD_DIR": "<project>/build",
            "BIN_FILE": "<project>/build/application.bin",
            "ELF_FILE": "<project>/build/application.elf",
            "LINKERSCRIPT": "<project>/config/linkerscript.ld",
            "MAKEFILE": "<project>/config/makefile",
            "BOOTLOADER_FILE": "None",
            "BOOTSWITCH_FILE": "None",
            "PARTITIONS_CSV_FILE": "None",
            "GDB_FLASHFILE": "None",
            "OPENOCD_CHIPFILE": "None",
            "OPENOCD_PROBEFILE": "None",
            "PACKPATH": "None",
        }
        if json5_only:
            (proj_dir / ".beetle" / "dashboard_config.json5").write_text(
                "// udoo-neo-m4.7z dashboard config\n"
                + json.dumps(cfg, indent=4)
                + "\n",
                encoding="utf-8",
            )
        else:
            (proj_dir / ".beetle" / "dashboard_config.btl").write_text(
                json.dumps(cfg, indent=4) + "\n", encoding="utf-8"
            )
        (proj_dir / ".beetle" / "buttons.btl").write_text(
            "{}\n", encoding="utf-8"
        )
        (proj_dir / "build" / ".build").write_text("", encoding="utf-8")
        (proj_dir / "config" / "linkerscript.ld").write_text(
            "/* dummy linkerscript */\n", encoding="utf-8"
        )
        (proj_dir / "config" / "makefile").write_text(
            (
                f"EMBEETLE_MAKEFILE_INTERFACE_VERSION = {iface_v}\n"
                "include $(dir $(firstword $(MAKEFILE_LIST)))dashboard.mk\n"
                "include $(dir $(firstword $(MAKEFILE_LIST)))filetree.mk\n"
            ),
            encoding="utf-8",
        )
        (proj_dir / "config" / "dashboard.mk").write_text(
            (
                f"EMBEETLE_MAKEFILE_INTERFACE_VERSION = {iface_v}\n"
                "TOOLPREFIX = /usr/bin/arm-none-eabi-\n"
                "FLASHTOOL = /usr/bin/udooneo-m4uploader\n"
                "SOURCE_DIR = ../\n"
                "ELF_FILE = application.elf\n"
                "LINKERSCRIPT = ../config/linkerscript.ld\n"
            ),
            encoding="utf-8",
        )
        (proj_dir / "config" / "filetree.mk").write_text(
            (
                f"EMBEETLE_MAKEFILE_INTERFACE_VERSION = {iface_v}\n"
                "C_OFILES = project/source/main.c.o\n"
                "OFILES = $(C_OFILES)\n"
            ),
            encoding="utf-8",
        )
        (proj_dir / "source" / "main.c").write_text(
            "int main(void) { return 0; }\n", encoding="utf-8"
        )
        return proj_dir

    @staticmethod
    def _populate_mock_tool_tree(tool_folder: str) -> None:
        folder = pathlib.Path(tool_folder)
        name = folder.name
        if "gnu_make" in name:
            exe = folder / "bin" / "make"
        elif "gnu_arm_toolchain" in name:
            exe = folder / "bin" / "arm-none-eabi-gcc"
        else:
            exe = folder / "udooneo-m4uploader"
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_bytes(b"\x7fELF\x01")
        exe.chmod(0o755)
        return

    @staticmethod
    def _fake_subprocess_popen(cmd, *args, **kwargs):
        exe = cmd[0].lower()
        if "make" in exe:
            out = b"GNU Make 4.3\nBuilt for arm-unknown-linux-gnueabihf\n"
        elif "arm-none-eabi-gcc" in exe:
            out = b"arm-none-eabi-gcc (Arm GNU Toolchain 12.2.Rel1) 12.2.1\n"
        elif "udooneo" in exe:
            out = b"udooneo-m4uploader 1.0.0\n"
        else:
            out = b""
        return SimpleNamespace(communicate=lambda: (out, b""))

    def test_repeated_project_load_and_persisted_dashboard_files(self) -> None:
        proj_dir = self._create_fixture("proj_one")
        proj_root = str(proj_dir).replace("\\", "/")

        def fake_download(
            tool_url,
            tool_folder,
            is_replacement,
            callback,
            callbackArg,
            **kwargs,
        ):
            self._populate_mock_tool_tree(tool_folder)
            callback(True, callbackArg)
            return

        with (
            mock.patch.object(
                os_checker, "get_os_with_arch", return_value="linux-armv7l"
            ),
            mock.patch.object(
                os_checker, "is_os", side_effect=lambda x: x == "linux"
            ),
            mock.patch.object(
                functions, "list_serial_ports", return_value=_TTYMCC_PORTS
            ),
            mock.patch.object(
                serverfunctions,
                "get_remote_beetle_toollist",
                side_effect=lambda cb: cb(list(_REMOTE_TOOLLIST)),
            ),
            mock.patch.object(
                _downloader_.Downloader(),
                "download_beetle_tool",
                side_effect=fake_download,
            ),
            mock.patch.object(
                purefunctions,
                "subprocess_popen",
                side_effect=self._fake_subprocess_popen,
            ),
            mock.patch.object(
                _version_extractor_.VersionExtractor,
                "is_64bit",
                return_value=False,
            ),
            mock.patch.object(
                _intro_wizard_.IntroWizard,
                "show",
                side_effect=AssertionError("IntroWizard.show must not run"),
            ),
        ):
            done1 = []
            _project_load_.load_01(
                proj_rootpath=proj_root,
                callback=lambda proj, _arg: done1.append(proj),
                callbackArg=None,
            )
            self.assertTrue(_pump_until(lambda: len(done1) > 0, timeout_s=10.0))

            proj1 = done1[0]
            tp1 = proj1.get_toolpath_seg()
            for cat in ("BUILD_AUTOMATION", "COMPILER_TOOLCHAIN", "FLASHTOOL"):
                obj = tp1.get_toolpathObj(cat)
                self.assertFalse(obj.has_error(), f"Error on {cat}")
                self.assertFalse(obj.has_warning(), f"Warning on {cat}")

            dashboard_mk = (proj_dir / "config" / "dashboard.mk").read_text(
                encoding="utf-8"
            )
            self.assertNotIn("/usr/bin/", dashboard_mk)
            self.assertIn("TOOLPREFIX = arm-none-eabi-", dashboard_mk)
            self.assertIn("FLASHTOOL = udooneo-m4uploader", dashboard_mk)

            cfg = _file_generator_.read_dashboard_config(
                str(proj_dir / ".beetle" / "dashboard_config.btl")
            )
            self.assertEqual(cfg["BUILD_AUTOMATION"], "gnu_make_4.3.0_32b")
            self.assertEqual(
                cfg["COMPILER_TOOLCHAIN"], "gnu_arm_toolchain_12.2.1_32b"
            )
            self.assertEqual(
                cfg["FLASHTOOL"], "udooneo_m4uploader_1.0.0_32b"
            )
            self.assertEqual(cfg["COM_port"], "/dev/ttyMCC")

            # Second load_01() in the same process must reset module globals
            # (reproduces load_07() setting seg_proj_data = None).
            self._reset_env()
            done2 = []
            _project_load_.load_01(
                proj_rootpath=proj_root,
                callback=lambda proj, _arg: done2.append(proj),
                callbackArg=None,
            )
            self.assertTrue(_pump_until(lambda: len(done2) > 0, timeout_s=10.0))
        return

    def test_midway_partial_download_failure_flags_only_failed_tool(
        self,
    ) -> None:
        proj_dir = self._create_fixture("proj_partial_fail")
        proj_root = str(proj_dir).replace("\\", "/")
        wizard_shown = []

        def fake_download(
            tool_url,
            tool_folder,
            is_replacement,
            callback,
            callbackArg,
            **kwargs,
        ):
            if "gnu_arm_toolchain" in tool_folder:
                callback(False, callbackArg)
                return
            self._populate_mock_tool_tree(tool_folder)
            callback(True, callbackArg)
            return

        def fake_wizard_show(wiz_self, *args, **kwargs) -> None:
            wizard_shown.append(True)
            qt.QTimer.singleShot(
                0,
                lambda: (
                    wiz_self.self_destruct(
                        callback=_project_load_.load_07,
                        callbackArg=None,
                    )
                    if not wiz_self.dead
                    else None
                ),
            )
            return

        done = []
        with (
            mock.patch.object(
                os_checker, "get_os_with_arch", return_value="linux-armv7l"
            ),
            mock.patch.object(
                os_checker, "is_os", side_effect=lambda x: x == "linux"
            ),
            mock.patch.object(
                functions, "list_serial_ports", return_value=_TTYMCC_PORTS
            ),
            mock.patch.object(
                serverfunctions,
                "get_remote_beetle_toollist",
                side_effect=lambda cb: cb(list(_REMOTE_TOOLLIST)),
            ),
            mock.patch.object(
                _downloader_.Downloader(),
                "download_beetle_tool",
                side_effect=fake_download,
            ),
            mock.patch.object(
                purefunctions,
                "subprocess_popen",
                side_effect=self._fake_subprocess_popen,
            ),
            mock.patch.object(
                _version_extractor_.VersionExtractor,
                "is_64bit",
                return_value=False,
            ),
            mock.patch.object(
                _intro_wizard_.IntroWizard,
                "show",
                new=fake_wizard_show,
            ),
            mock.patch("gui.dialogs.popupdialog.PopupDialog.ok"),
        ):
            _project_load_.load_01(
                proj_rootpath=proj_root,
                callback=lambda proj, _arg: done.append(proj),
                callbackArg=None,
            )
            self.assertTrue(_pump_until(lambda: len(done) > 0, timeout_s=30.0))

        self.assertGreaterEqual(len(wizard_shown), 1)
        proj = done[0]
        tp = proj.get_toolpath_seg()
        self.assertFalse(tp.get_toolpathObj("BUILD_AUTOMATION").has_error())
        self.assertFalse(tp.get_toolpathObj("FLASHTOOL").has_error())
        self.assertTrue(tp.get_toolpathObj("COMPILER_TOOLCHAIN").has_error())
        return

    def test_read_dashboard_config_migrates_json5_only_project(self) -> None:
        expected = {
            "chip_name": "mcimx6x4evm10ab",
            "board_name": "udoo-neo-m4",
            "probe_name": "udooneo-m4uploader",
            "transport_protocol": "custom",
            "COM_port": "/dev/ttyMCC",
            "COMPILER_TOOLCHAIN": "gnu_arm_toolchain_12.2.1_32b",
            "BUILD_AUTOMATION": "gnu_make_4.3.0_32b",
            "FLASHTOOL": "udooneo_m4uploader_1.0.0_32b",
        }
        for tp in (True, False):
            with self.subTest(transition_period=tp):
                proj_dir = self.tmp_path / f"json5_only_{tp}"
                beetle_dir = proj_dir / ".beetle"
                beetle_dir.mkdir(parents=True, exist_ok=True)
                btl_path = beetle_dir / "dashboard_config.btl"
                json5_path = beetle_dir / "dashboard_config.json5"
                cfg = {
                    "project_type": "makefile",
                    "project_version": "latest",
                    **expected,
                }
                json5_path.write_text(
                    "// udoo-neo-m4 sample config\n"
                    + json.dumps(cfg, indent=2)
                    + "\n",
                    encoding="utf-8",
                )
                with mock.patch.object(
                    _file_generator_, "transition_period", tp
                ):
                    loaded = _file_generator_.read_dashboard_config(
                        str(btl_path)
                    )
                    for key, val in expected.items():
                        self.assertEqual(loaded.get(key), val)
                    self.assertTrue(btl_path.is_file())
                    self.assertNotIn(
                        "hash_value", btl_path.read_text(encoding="utf-8")
                    )
                    if tp:
                        self.assertTrue(json5_path.is_file())
                        parsed_json5 = purefunctions.load_json_file_with_comments(
                            str(json5_path)
                        )
                        self.assertEqual(
                            parsed_json5.get("hash_value"),
                            purefunctions.md5_file(str(btl_path)),
                        )
                    else:
                        self.assertFalse(json5_path.is_file())
                    reloaded = _file_generator_.read_dashboard_config(
                        str(btl_path)
                    )
                    for key, val in expected.items():
                        self.assertEqual(reloaded.get(key), val)

        for bad_label, bad_content in (
            ("syntax_error", "// corrupt\n{not valid json"),
            ("non_dict", "// list\n[1, 2, 3]\n"),
        ):
            with self.subTest(corrupt=bad_label):
                bad_dir = self.tmp_path / f"corrupt_{bad_label}" / ".beetle"
                bad_dir.mkdir(parents=True, exist_ok=True)
                bad_btl = bad_dir / "dashboard_config.btl"
                bad_json5 = bad_dir / "dashboard_config.json5"
                bad_json5.write_text(bad_content, encoding="utf-8")
                fallback = _file_generator_.read_dashboard_config(str(bad_btl))
                self.assertEqual(fallback.get("project_type"), "makefile")
                self.assertEqual(fallback.get("project_version"), "latest")
                for key in expected:
                    self.assertIsNone(fallback.get(key))
        return

    def test_write_dashboard_config_does_not_mutate_or_leak_hash_value(
        self,
    ) -> None:
        base_cfg = {
            "project_type": "makefile",
            "project_version": "latest",
            "chip_name": "mcimx6x4evm10ab",
            "board_name": "udoo-neo-m4",
            "probe_name": "udooneo-m4uploader",
            "transport_protocol": "custom",
            "COM_port": "/dev/ttyMCC",
            "COMPILER_TOOLCHAIN": "gnu_arm_toolchain_12.2.1_32b",
            "BUILD_AUTOMATION": "gnu_make_4.3.0_32b",
            "FLASHTOOL": "udooneo_m4uploader_1.0.0_32b",
        }
        for tp in (True, False):
            for with_stale_hash in (True, False):
                with self.subTest(
                    transition_period=tp, with_stale_hash=with_stale_hash
                ):
                    proj_dir = (
                        self.tmp_path
                        / f"write_cfg_{tp}_{with_stale_hash}"
                        / ".beetle"
                    )
                    proj_dir.mkdir(parents=True, exist_ok=True)
                    btl_path = proj_dir / "dashboard_config.btl"
                    json5_path = proj_dir / "dashboard_config.json5"
                    caller_cfg = dict(base_cfg)
                    if with_stale_hash:
                        caller_cfg["hash_value"] = "stale-hash-from-caller"
                    snapshot = dict(caller_cfg)

                    with mock.patch.object(
                        _file_generator_, "transition_period", tp
                    ):
                        _file_generator_.write_dashboard_config(
                            str(btl_path), caller_cfg
                        )

                    self.assertEqual(caller_cfg, snapshot)
                    self.assertNotIn(
                        "hash_value", btl_path.read_text(encoding="utf-8")
                    )
                    if tp:
                        self.assertTrue(json5_path.is_file())
                        parsed_json5 = purefunctions.load_json_file_with_comments(
                            str(json5_path)
                        )
                        self.assertEqual(
                            parsed_json5.get("hash_value"),
                            purefunctions.md5_file(str(btl_path)),
                        )
                    else:
                        self.assertFalse(json5_path.is_file())
        return

    def test_project_load_from_json5_only_udoo_neo_m4_archive_layout(
        self,
    ) -> None:
        proj_dir = self._create_fixture(
            "proj_json5_only_archive", json5_only=True
        )
        proj_root = str(proj_dir).replace("\\", "/")
        self.assertFalse((proj_dir / ".beetle" / "dashboard_config.btl").exists())
        self.assertTrue(
            (proj_dir / ".beetle" / "dashboard_config.json5").is_file()
        )

        def fake_download(
            tool_url,
            tool_folder,
            is_replacement,
            callback,
            callbackArg,
            **kwargs,
        ):
            self._populate_mock_tool_tree(tool_folder)
            callback(True, callbackArg)
            return

        done = []
        with (
            mock.patch.object(
                os_checker, "get_os_with_arch", return_value="linux-armv7l"
            ),
            mock.patch.object(
                os_checker, "is_os", side_effect=lambda x: x == "linux"
            ),
            mock.patch.object(
                functions, "list_serial_ports", return_value=_TTYMCC_PORTS
            ),
            mock.patch.object(
                serverfunctions,
                "get_remote_beetle_toollist",
                side_effect=lambda cb: cb(list(_REMOTE_TOOLLIST)),
            ),
            mock.patch.object(
                _downloader_.Downloader(),
                "download_beetle_tool",
                side_effect=fake_download,
            ),
            mock.patch.object(
                purefunctions,
                "subprocess_popen",
                side_effect=self._fake_subprocess_popen,
            ),
            mock.patch.object(
                _version_extractor_.VersionExtractor,
                "is_64bit",
                return_value=False,
            ),
            mock.patch.object(
                _intro_wizard_.IntroWizard,
                "show",
                side_effect=AssertionError("IntroWizard.show must not run"),
            ),
            mock.patch(
                "gui.dialogs.popupdialog.PopupDialog.ok",
                side_effect=AssertionError("PopupDialog.ok must not run"),
            ),
            mock.patch(
                "gui.dialogs.popupdialog.PopupDialog.question",
                side_effect=AssertionError("PopupDialog.question must not run"),
            ),
            mock.patch(
                "gui.dialogs.popupdialog.PopupDialog.warning",
                side_effect=AssertionError("PopupDialog.warning must not run"),
            ),
        ):
            _project_load_.load_01(
                proj_rootpath=proj_root,
                callback=lambda proj, _arg: done.append(proj),
                callbackArg=None,
            )
            self.assertTrue(_pump_until(lambda: len(done) > 0, timeout_s=15.0))

        proj = done[0]
        self.assertIsNotNone(proj)

        expected = {
            "board_name": "udoo-neo-m4",
            "chip_name": "mcimx6x4evm10ab",
            "probe_name": "udooneo-m4uploader",
            "transport_protocol": "custom",
            "COM_port": "/dev/ttyMCC",
            "COMPILER_TOOLCHAIN": "gnu_arm_toolchain_12.2.1_32b",
            "BUILD_AUTOMATION": "gnu_make_4.3.0_32b",
            "FLASHTOOL": "udooneo_m4uploader_1.0.0_32b",
        }
        btl_path = proj_dir / ".beetle" / "dashboard_config.btl"
        self.assertTrue(btl_path.is_file())
        btl_cfg = _file_generator_.read_dashboard_config(str(btl_path))
        for key, val in expected.items():
            self.assertEqual(btl_cfg.get(key), val, msg=f"btl[{key}]")

        json5_path = proj_dir / ".beetle" / "dashboard_config.json5"
        if json5_path.is_file():
            json5_cfg = purefunctions.load_json_file_with_comments(
                str(json5_path)
            )
            for key, val in expected.items():
                self.assertEqual(json5_cfg.get(key), val, msg=f"json5[{key}]")
        return

    def test_one_window_project_wizard_lists_udoo_neo_m4_without_probe_prompt(
        self,
    ) -> None:
        main_form = qt.QWidget()
        main_form.settings = SimpleNamespace(save=mock.Mock())
        main_form.projects = SimpleNamespace(open_project=mock.Mock())
        self.addCleanup(main_form.deleteLater)

        fake_projlist = {
            "nxp": {
                "udoo-neo-m4": {
                    "board": "udoo-neo-m4",
                    "boardfamily": "imx6sx",
                    "chip": "mcimx6x4evm10ab",
                    "info": "UDOO Neo M4 Cortex-M4 sample project",
                    "path": "nxp/imx6sx/udoo-neo-m4.7z",
                }
            }
        }

        def fake_download_sample_project(
            serverpath,
            project_rootpath,
            callback,
            callbackArg,
        ):
            callback(True, callbackArg)
            return

        with (
            mock.patch.object(
                serverfunctions,
                "get_remote_beetle_projlist",
                side_effect=lambda cb: cb(fake_projlist),
            ),
            mock.patch.object(
                _pg_.ProjectDiskGenerator(),
                "download_sample_project",
                side_effect=fake_download_sample_project,
            ) as dl_mock,
            mock.patch.object(
                _intro_wizard_.IntroWizard,
                "show",
                side_effect=AssertionError("IntroWizard.show must not run"),
            ),
            mock.patch(
                "gui.dialogs.popupdialog.PopupDialog.ok",
                side_effect=AssertionError("PopupDialog.ok must not run"),
            ),
            mock.patch(
                "gui.dialogs.popupdialog.PopupDialog.question",
                side_effect=AssertionError("PopupDialog.question must not run"),
            ),
            mock.patch(
                "gui.dialogs.popupdialog.PopupDialog.warning",
                side_effect=AssertionError("PopupDialog.warning must not run"),
            ),
        ):
            wizard = _proj_creation_dialogs_.OneWindowProjectWizard(
                main_form, empty_project=False
            )
            self.addCleanup(wizard.close)
            self.addCleanup(wizard.deleteLater)

            self.assertTrue(
                _pump_until(
                    lambda: wizard.findChild(_proj_creation_dialogs_.Options)
                    is not None,
                    timeout_s=5.0,
                )
            )
            options = wizard.findChild(_proj_creation_dialogs_.Options)
            self.assertIsNotNone(options)

            table = options.project_table
            matching_rows = [
                row
                for row in range(table.rowCount())
                if table.item(row, 0) is not None
                and table.item(row, 0).text() == "udoo-neo-m4"
            ]
            self.assertEqual(len(matching_rows), 1)
            row_idx = matching_rows[0]
            self.assertEqual(table.item(row_idx, 1).text(), "nxp")
            self.assertEqual(table.item(row_idx, 2).text(), "imx6sx")
            self.assertEqual(table.item(row_idx, 3).text(), "mcimx6x4evm10ab")

            # Filter by vendor / boardfamily / chip and verify udoo-neo-m4 remains visible
            options.stored_gboxes["vendor_select"].combobox.set_selected_name(
                "nxp"
            )
            options.option_change()
            options.stored_gboxes["board_select"].combobox.set_selected_name(
                "imx6sx"
            )
            options.option_change()
            options.stored_gboxes["chip_select"].combobox.set_selected_name(
                "mcimx6x4evm10ab"
            )
            options.option_change()
            self.assertFalse(table.isRowHidden(row_idx))

            # Select row and create project without prompting for a probe
            target_parent = self.tmp_path / "created_projects"
            target_parent.mkdir(parents=True, exist_ok=True)
            options.project_directory_textbox.setText(
                str(target_parent).replace("\\", "/")
            )
            options.project_name_textbox.setText("my_udoo_neo_m4")
            table.selectRow(row_idx)
            _ensure_qt_app().processEvents()

            self.assertTrue(wizard.next_button.isEnabled())
            self.assertEqual(
                wizard.selected_options["server_path"],
                "nxp/imx6sx/udoo-neo-m4.7z",
            )
            expected_proj_path = functions.unixify_path_join(
                str(target_parent).replace("\\", "/"),
                "my_udoo_neo_m4",
            )
            self.assertEqual(
                wizard.selected_options["project_path"], expected_proj_path
            )

            wizard.show_next_page()
            _ensure_qt_app().processEvents()

            dl_mock.assert_called_once()
            main_form.projects.open_project.assert_called_once_with(
                expected_proj_path
            )
        return

    def test_read_dashboard_config_case3_corrupt_json5_falls_back_to_btl(
        self,
    ) -> None:
        expected = {
            "project_type": "makefile",
            "project_version": "latest",
            "chip_name": "mcimx6x4evm10ab",
            "board_name": "udoo-neo-m4",
            "probe_name": "udooneo-m4uploader",
            "transport_protocol": "custom",
            "COM_port": "/dev/ttyMCC",
            "COMPILER_TOOLCHAIN": "gnu_arm_toolchain_12.2.1_32b",
            "BUILD_AUTOMATION": "gnu_make_4.3.0_32b",
            "FLASHTOOL": "udooneo_m4uploader_1.0.0_32b",
        }
        for label, bad_json5 in (
            ("empty", ""),
            ("syntax_error", "// corrupt\n{bad"),
            ("non_dict", "[1, 2]\n"),
        ):
            with self.subTest(bad_json5=label):
                beetle_dir = (
                    self.tmp_path / f"case3_corrupt_{label}" / ".beetle"
                )
                beetle_dir.mkdir(parents=True, exist_ok=True)
                btl_path = beetle_dir / "dashboard_config.btl"
                json5_path = beetle_dir / "dashboard_config.json5"

                with mock.patch.object(
                    _file_generator_, "transition_period", True
                ):
                    _file_generator_.write_dashboard_config(
                        str(btl_path), dict(expected)
                    )
                    json5_path.write_text(bad_json5, encoding="utf-8")

                    loaded = _file_generator_.read_dashboard_config(
                        str(btl_path)
                    )
                    for key, val in expected.items():
                        self.assertEqual(loaded.get(key), val)

                    regenerated = purefunctions.load_json_file_with_comments(
                        str(json5_path)
                    )
                    self.assertIsInstance(regenerated, dict)
                    for key, val in expected.items():
                        self.assertEqual(regenerated.get(key), val)
                    self.assertEqual(
                        regenerated.get("hash_value"),
                        purefunctions.md5_file(str(btl_path)),
                    )
        return

    def test_read_dashboard_config_non_dict_json_falls_back_to_default(
        self,
    ) -> None:
        # CASE 2: .btl file contains valid JSON list "[1, 2]" (non-dict)
        for tp in (True, False):
            with self.subTest(case="case2", transition_period=tp):
                beetle_dir = self.tmp_path / f"case2_nondict_{tp}" / ".beetle"
                beetle_dir.mkdir(parents=True, exist_ok=True)
                btl_path = beetle_dir / "dashboard_config.btl"
                json5_path = beetle_dir / "dashboard_config.json5"
                btl_path.write_text("[1, 2]\n", encoding="utf-8")
                json5_path.write_text('{"chip_name": "stale"}\n', encoding="utf-8")

                with mock.patch.object(
                    _file_generator_, "transition_period", tp
                ):
                    loaded = _file_generator_.read_dashboard_config(
                        str(btl_path)
                    )
                self.assertIsInstance(loaded, dict)
                self.assertEqual(loaded.get("project_type"), "makefile")
                self.assertEqual(loaded.get("project_version"), "latest")
                self.assertIsNone(loaded.get("chip_name"))
                self.assertIsNone(loaded.get("probe_name"))
                self.assertFalse(json5_path.is_file() and not tp)

        # CASE 3 with transition_period=False: valid Python .btl + non-dict .json5 "[1, 2]"
        beetle_dir = self.tmp_path / "case3_nondict_tp_false" / ".beetle"
        beetle_dir.mkdir(parents=True, exist_ok=True)
        btl_path = beetle_dir / "dashboard_config.btl"
        json5_path = beetle_dir / "dashboard_config.json5"
        with mock.patch.object(_file_generator_, "transition_period", True):
            _file_generator_.write_dashboard_config(
                str(btl_path),
                {
                    "project_type": "makefile",
                    "project_version": "latest",
                    "chip_name": "mcimx6x4evm10ab",
                },
            )
        json5_path.write_text("[1, 2]\n", encoding="utf-8")

        with mock.patch.object(_file_generator_, "transition_period", False):
            loaded = _file_generator_.read_dashboard_config(str(btl_path))
        self.assertIsInstance(loaded, dict)
        self.assertEqual(loaded.get("project_type"), "makefile")
        self.assertEqual(loaded.get("project_version"), "latest")
        self.assertIsNone(loaded.get("chip_name"))
        self.assertIsNone(loaded.get("probe_name"))
        self.assertFalse(json5_path.exists())
        return


if __name__ == "__main__":
    unittest.main()
