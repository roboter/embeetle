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
import hardware_api.board_unicum as _board_unicum_  # noqa: E402
import hardware_api.chip_unicum as _chip_unicum_  # noqa: E402
import hardware_api.file_generator as _file_generator_  # noqa: E402
import hardware_api.hardware_api as _hardware_api_  # noqa: E402
import hardware_api.probe_unicum as _probe_unicum_  # noqa: E402
import project.segments.board_seg.board as _board_  # noqa: E402
import project.segments.chip_seg.chip as _chip_  # noqa: E402
import project.segments.path_seg.toolpath_seg as _toolpath_seg_  # noqa: E402
import project.segments.probe_seg.probe as _probe_  # noqa: E402
import project.startup.project_load as _project_load_  # noqa: E402
import toolmanager.toolmanager as _toolmanager_  # noqa: E402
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


class TestProjectLoadAutoresolve(unittest.TestCase):
    """Test 3 (M2): Non-interactive auto-resolve & zero-prompt project_load."""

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
            "current_project": data.current_project,
            "source_analysis_only": data.source_analysis_only,
            "internet_down": data.internet_down,
            "theme": data.theme,
            "dashboard": data.dashboard,
            "filetree": data.filetree,
            "serial_port_data": data.serial_port_data,
            "painter": data.painter,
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
        data.current_project = None
        data.source_analysis_only = False
        data.internet_down = False
        data.dashboard = None
        data.filetree = None
        data.theme = themes.get("Air")
        data.serial_port_data = None
        if data.painter is None:
            data.painter = qt.QPainter()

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

    @staticmethod
    def _reset_singletons() -> None:
        _hardware_api_.DBSingleton._instances.clear()
        _singleton_.Singleton._instances.clear()
        _singleton_.Unicum._instances.clear()
        return

    def _create_udoo_project_fixture(self) -> pathlib.Path:
        proj_dir = self.tmp_path / "test_udoo_neo_m4"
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
        elif "udooneo" in name:
            exe = folder / "udooneo-m4uploader"
        else:
            exe = folder / "tool"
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

    def test_clean_project_load_autoresolves_without_prompts(self) -> None:
        proj_dir = self._create_udoo_project_fixture()
        proj_root = str(proj_dir).replace("\\", "/")

        download_calls = []

        def fake_download(
            tool_url,
            tool_folder,
            is_replacement,
            callback,
            callbackArg,
            **kwargs,
        ):
            download_calls.append(
                {
                    "tool_url": tool_url,
                    "tool_folder": tool_folder,
                    "auto_clean": kwargs.get("auto_clean"),
                }
            )
            self._populate_mock_tool_tree(tool_folder)
            callback(True, callbackArg)
            return

        done = []
        ttymcc_ports = {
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

        with (
            mock.patch.object(
                os_checker, "get_os_with_arch", return_value="linux-armv7l"
            ),
            mock.patch.object(
                os_checker, "is_os", side_effect=lambda x: x == "linux"
            ),
            mock.patch.object(
                functions, "list_serial_ports", return_value=ttymcc_ports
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
                side_effect=AssertionError(
                    "IntroWizard.show must not be called"
                ),
            ),
            mock.patch(
                "gui.dialogs.popupdialog.PopupDialog.ok",
                side_effect=AssertionError("PopupDialog.ok must not be called"),
            ),
            mock.patch(
                "gui.dialogs.popupdialog.PopupDialog.question",
                side_effect=AssertionError(
                    "PopupDialog.question must not be called"
                ),
            ),
        ):
            _project_load_.load_01(
                proj_rootpath=proj_root,
                callback=lambda proj, _arg: done.append(proj),
                callbackArg=None,
            )
            finished = _pump_until(lambda: len(done) > 0, timeout_s=15.0)

        self.assertTrue(finished, "project_load.load_01 timed out")
        proj = done[0]
        self.assertIsNotNone(proj)

        downloaded_folders = {
            pathlib.Path(c["tool_folder"]).name for c in download_calls
        }
        self.assertEqual(
            downloaded_folders,
            {
                "gnu_make_4.3.0_32b",
                "gnu_arm_toolchain_12.2.1_32b",
                "udooneo_m4uploader_1.0.0_32b",
            },
        )
        for call_info in download_calls:
            self.assertTrue(call_info["auto_clean"])

        toolpath_seg = proj.get_toolpath_seg()
        for cat in ("BUILD_AUTOMATION", "COMPILER_TOOLCHAIN", "FLASHTOOL"):
            obj = toolpath_seg.get_toolpathObj(cat)
            self.assertFalse(obj.has_error(), f"Error on {cat}")
            self.assertFalse(obj.has_warning(), f"Warning on {cat}")

        self.assertEqual(
            toolpath_seg.get_unique_id("BUILD_AUTOMATION"),
            "gnu_make_4.3.0_32b",
        )
        self.assertEqual(
            toolpath_seg.get_unique_id("COMPILER_TOOLCHAIN"),
            "gnu_arm_toolchain_12.2.1_32b",
        )
        self.assertEqual(
            toolpath_seg.get_unique_id("FLASHTOOL"),
            "udooneo_m4uploader_1.0.0_32b",
        )

        treepath_seg = proj.get_treepath_seg()
        for tname in treepath_seg.get_treepath_unicum_names():
            tobj = treepath_seg.get_treepathObj(tname)
            self.assertFalse(
                tobj.has_error(), f"Treepath error on {tname}"
            )
            self.assertFalse(
                tobj.has_warning(), f"Treepath warning on {tname}"
            )

        dashboard_mk = (proj_dir / "config" / "dashboard.mk").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("/usr/bin/", dashboard_mk)
        self.assertIn("TOOLPREFIX = arm-none-eabi-", dashboard_mk)
        self.assertIn("FLASHTOOL = udooneo-m4uploader", dashboard_mk)

        btl_path = proj_dir / ".beetle" / "dashboard_config.btl"
        btl_cfg = _file_generator_.read_dashboard_config(str(btl_path))
        self.assertEqual(
            btl_cfg["BUILD_AUTOMATION"], "gnu_make_4.3.0_32b"
        )
        self.assertEqual(
            btl_cfg["COMPILER_TOOLCHAIN"], "gnu_arm_toolchain_12.2.1_32b"
        )
        self.assertEqual(
            btl_cfg["FLASHTOOL"], "udooneo_m4uploader_1.0.0_32b"
        )
        self.assertEqual(btl_cfg["COM_port"], "/dev/ttyMCC")

        json5_path = proj_dir / ".beetle" / "dashboard_config.json5"
        if json5_path.is_file():
            json5_cfg = purefunctions.load_json_file_with_comments(
                str(json5_path)
            )
            self.assertEqual(
                json5_cfg["BUILD_AUTOMATION"], "gnu_make_4.3.0_32b"
            )
            self.assertEqual(
                json5_cfg["COMPILER_TOOLCHAIN"],
                "gnu_arm_toolchain_12.2.1_32b",
            )
            self.assertEqual(
                json5_cfg["FLASHTOOL"], "udooneo_m4uploader_1.0.0_32b"
            )
            self.assertEqual(json5_cfg["COM_port"], "/dev/ttyMCC")
            self.assertEqual(
                json5_cfg.get("hash_value"),
                purefunctions.md5_file(str(btl_path)),
            )
        return

    def test_source_analysis_only_skips_autodownload(self) -> None:
        proj_dir = self._create_udoo_project_fixture()
        proj_root = str(proj_dir).replace("\\", "/")
        data.source_analysis_only = True
        done = []

        with (
            mock.patch.object(
                os_checker, "get_os_with_arch", return_value="linux-armv7l"
            ),
            mock.patch.object(
                serverfunctions,
                "get_remote_beetle_toollist",
                side_effect=lambda cb: cb(list(_REMOTE_TOOLLIST)),
            ),
            mock.patch.object(
                _downloader_.Downloader(),
                "download_beetle_tool",
                side_effect=AssertionError("SAO must skip auto-download"),
            ),
        ):
            _project_load_.load_01(
                proj_rootpath=proj_root,
                callback=lambda proj, _arg: done.append(proj),
                callbackArg=None,
            )
            finished = _pump_until(lambda: len(done) > 0, timeout_s=30.0)

        self.assertTrue(finished)
        return

    def test_download_failure_triggers_intro_wizard(self) -> None:
        proj_dir = self._create_udoo_project_fixture()
        proj_root = str(proj_dir).replace("\\", "/")
        done = []
        wizard_shown = []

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

        with (
            mock.patch.object(
                os_checker, "get_os_with_arch", return_value="linux-armv7l"
            ),
            mock.patch.object(
                serverfunctions,
                "get_remote_beetle_toollist",
                side_effect=lambda cb: cb(list(_REMOTE_TOOLLIST)),
            ),
            mock.patch.object(
                _downloader_.Downloader(),
                "download_beetle_tool",
                side_effect=lambda **kw: kw["callback"](
                    False, kw["callbackArg"]
                ),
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
            finished = _pump_until(lambda: len(done) > 0, timeout_s=30.0)

        self.assertTrue(finished)
        self.assertGreaterEqual(len(wizard_shown), 1)
        return

    def test_offline_remote_toollist_none_triggers_intro_wizard(self) -> None:
        proj_dir = self._create_udoo_project_fixture()
        proj_root = str(proj_dir).replace("\\", "/")
        done = []
        wizard_shown = []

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

        with (
            mock.patch.object(
                os_checker, "get_os_with_arch", return_value="linux-armv7l"
            ),
            mock.patch.object(
                serverfunctions,
                "get_remote_beetle_toollist",
                side_effect=lambda cb: cb(None),
            ),
            mock.patch.object(
                _downloader_.Downloader(),
                "download_beetle_tool",
                side_effect=AssertionError("Offline must not invoke download"),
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
            finished = _pump_until(lambda: len(done) > 0, timeout_s=30.0)

        self.assertTrue(finished)
        self.assertGreaterEqual(len(wizard_shown), 1)
        return

    def test_create_default_toolpath_seg_uses_board_and_probe(self) -> None:
        data.toolversion_extractor = _version_extractor_.VersionExtractor()
        data.toolman = _toolmanager_.Toolmanager("project")
        tm_done = []
        data.toolman.init_all(
            callback=lambda *_a: tm_done.append(True),
            callbackArg=None,
        )
        self.assertTrue(_pump_until(lambda: len(tm_done) > 0, timeout_s=10.0))

        chip = _chip_.Chip(
            is_fake=False,
            chip_unicum=_chip_unicum_.CHIP("mcimx6x4evm10ab"),
        )
        board = _board_.Board(
            is_fake=False,
            board_unicum=_board_unicum_.BOARD("udoo-neo-m4"),
        )
        probe = _probe_.Probe(
            is_fake=False,
            probe_unicum=_probe_unicum_.PROBE("udooneo-m4uploader"),
            transport_protocol_unicum=None,
            previous_comport_name=None,
        )

        # Backwards compatibility without board/probe args
        legacy_seg = _toolpath_seg_.ToolpathSeg.create_default_ToolpathSeg(chip)
        self.assertIsNotNone(legacy_seg)

        # Board + probe aware default resolution
        with mock.patch.object(
            os_checker, "get_os_with_arch", return_value="linux-armv7l"
        ):
            udoo_seg = _toolpath_seg_.ToolpathSeg.create_default_ToolpathSeg(
                chip, board=board, probe=probe
            )
        self.assertEqual(
            udoo_seg.get_unique_id("COMPILER_TOOLCHAIN"),
            "gnu_arm_toolchain_12.2.1_32b",
        )
        self.assertEqual(
            udoo_seg.get_unique_id("FLASHTOOL"),
            "udooneo_m4uploader_1.0.0_32b",
        )
        self.assertEqual(
            udoo_seg.get_unique_id("BUILD_AUTOMATION"),
            "gnu_make_4.3.0_32b",
        )
        return


if __name__ == "__main__":
    unittest.main()
