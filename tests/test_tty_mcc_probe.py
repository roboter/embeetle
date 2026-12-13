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

import os
import pathlib
import stat
import sys
import tempfile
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
import functions  # noqa: E402
import os_checker  # noqa: E402
import serial.tools.list_ports  # noqa: E402
import components.signaldispatcher as _signaldispatcher_  # noqa: E402
import components.singleton as _singleton_  # noqa: E402
import components.thread_switcher as _sw_  # noqa: E402
import hardware_api.hardware_api as _hardware_api_  # noqa: E402
import project.segments.probe_seg.probe as _probe_  # noqa: E402
import project.startup.project_report as _project_report_  # noqa: E402


def _ensure_qt_app() -> qt.QApplication:
    app = qt.QApplication.instance()
    if app is None:
        app = qt.QApplication([])
    data.application = app
    if data.signal_dispatcher is None:
        data.signal_dispatcher = _signaldispatcher_.GlobalSignalDispatcher()
    _sw_.register_thread("main", qt.QThread.currentThread())
    return app


class _FakeComboBox:
    """Minimal AdvancedComboBox stub recording toolbar dropdown state."""

    def __init__(self) -> None:
        self.items = []
        self.selected = None
        return

    def clear(self) -> None:
        self.items.clear()
        self.selected = None
        return

    def add_item(self, item, do_update: bool = False) -> None:
        self.items.append(item)
        return

    def set_items(self, elements) -> None:
        self.items = list(elements)
        return

    def set_selected_name(self, name: str) -> None:
        self.selected = name
        return

    def get_selected_item_name(self):
        return self.selected

    def set_minimum_height(self, _height: int) -> None:
        return

    def adjust_size(self) -> None:
        return

    def __getattr__(self, _name: str):
        return lambda *args, **kwargs: None


class TestTtyMccProbe(unittest.TestCase):
    """Test 4 (M3): /dev/ttyMCC detection & Probe auto-selection."""

    def setUp(self) -> None:
        super().setUp()
        _ensure_qt_app()
        self._tmpdir_obj = tempfile.TemporaryDirectory()
        self.tmp_path = pathlib.Path(self._tmpdir_obj.name)
        self.fake_home = self.tmp_path / "home"
        self.fake_settings = self.fake_home / ".embeetle"
        self.fake_settings.mkdir(parents=True, exist_ok=True)

        self._saved_data = {
            "user_directory": data.user_directory,
            "settings_directory": data.settings_directory,
            "beetle_tools_directory": data.beetle_tools_directory,
            "serial_port_data": data.serial_port_data,
            "serial_port_combobox": data.serial_port_combobox,
            "serial_console": data.serial_console,
            "debug_mode": data.debug_mode,
        }
        data.user_directory = str(self.fake_home).replace("\\", "/")
        data.settings_directory = str(self.fake_settings).replace("\\", "/")
        data.beetle_tools_directory = f"{data.settings_directory}/beetle_tools"
        data.serial_port_data = None
        data.serial_port_combobox = None
        data.serial_console = None
        data.debug_mode = False

        self._home_patcher = mock.patch.object(
            pathlib.Path, "home", return_value=self.fake_home
        )
        self._home_patcher.start()
        _hardware_api_.DBSingleton._instances.clear()
        _singleton_.Singleton._instances.clear()
        _singleton_.Unicum._instances.clear()
        _hardware_api_.HardwareDB()
        return

    def tearDown(self) -> None:
        _hardware_api_.DBSingleton._instances.clear()
        _singleton_.Singleton._instances.clear()
        _singleton_.Unicum._instances.clear()
        self._home_patcher.stop()
        for k, v in self._saved_data.items():
            setattr(data, k, v)
        self._tmpdir_obj.cleanup()
        super().tearDown()
        return

    def test_list_serial_ports_detects_ttymcc_on_linux(self) -> None:
        orig_exists = os.path.exists
        orig_stat = os.stat
        fake_chr_stat = SimpleNamespace(st_mode=stat.S_IFCHR | 0o660)

        def fake_exists(path: str) -> bool:
            if path == "/dev/ttyMCC":
                return True
            return orig_exists(path)

        def fake_stat(path: str, *args, **kwargs):
            if path == "/dev/ttyMCC":
                return fake_chr_stat
            return orig_stat(path, *args, **kwargs)

        with (
            mock.patch.object(
                os_checker, "is_os", side_effect=lambda x: x == "linux"
            ),
            mock.patch.object(
                serial.tools.list_ports, "comports", return_value=[]
            ),
            mock.patch("os.path.exists", side_effect=fake_exists),
            mock.patch("os.stat", side_effect=fake_stat),
        ):
            ports = functions.list_serial_ports()

        self.assertIn("/dev/ttyMCC", ports)
        entry = ports["/dev/ttyMCC"]
        self.assertEqual(entry["name"], "/dev/ttyMCC")
        self.assertEqual(entry["hwid"], "imx_mcc_tty")
        self.assertEqual(entry["manufacturer"], "UDOO")
        self.assertEqual(entry["product"], "UDOO Neo M4")
        self.assertEqual(entry["serial_number"], "n/a")
        self.assertIsNone(entry["vid"])
        self.assertIsNone(entry["pid"])
        self.assertIsNone(entry["interface"])
        return

    def test_list_serial_ports_absent_ttymcc_not_fabricated(self) -> None:
        orig_exists = os.path.exists
        orig_stat = os.stat

        def fake_absent_exists(path: str) -> bool:
            if path == "/dev/ttyMCC":
                return False
            return orig_exists(path)

        with (
            mock.patch.object(
                os_checker, "is_os", side_effect=lambda x: x == "linux"
            ),
            mock.patch.object(
                serial.tools.list_ports, "comports", return_value=[]
            ),
            mock.patch("os.path.exists", side_effect=fake_absent_exists),
        ):
            ports = functions.list_serial_ports()
        self.assertNotIn("/dev/ttyMCC", ports)

        # Non-character device (e.g. regular file) must not be treated as ttyMCC
        fake_reg_stat = SimpleNamespace(st_mode=stat.S_IFREG | 0o644)

        def fake_reg_exists(path: str) -> bool:
            if path == "/dev/ttyMCC":
                return True
            return orig_exists(path)

        def fake_reg_stat_fn(path: str, *args, **kwargs):
            if path == "/dev/ttyMCC":
                return fake_reg_stat
            return orig_stat(path, *args, **kwargs)

        with (
            mock.patch.object(
                os_checker, "is_os", side_effect=lambda x: x == "linux"
            ),
            mock.patch.object(
                serial.tools.list_ports, "comports", return_value=[]
            ),
            mock.patch("os.path.exists", side_effect=fake_reg_exists),
            mock.patch("os.stat", side_effect=fake_reg_stat_fn),
        ):
            ports_reg = functions.list_serial_ports()
        self.assertNotIn("/dev/ttyMCC", ports_reg)
        return

    def test_probe_load_autoselects_ttymcc_without_history_or_asterisk(
        self,
    ) -> None:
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
        stale_cases = [
            ("empty", {}),
            (
                "stale_ttys0",
                {
                    "/dev/ttyS0": {
                        "name": "/dev/ttyS0",
                        "description": "ttyS0",
                        "hwid": "PNP0501",
                        "vid": None,
                        "pid": None,
                        "serial_number": None,
                        "manufacturer": None,
                        "product": None,
                        "interface": None,
                    }
                },
            ),
        ]
        orig_exists = os.path.exists
        orig_stat = os.stat
        fake_chr_stat = SimpleNamespace(st_mode=stat.S_IFCHR | 0o660)

        def fake_exists(path: str) -> bool:
            if path == "/dev/ttyMCC":
                return True
            return orig_exists(path)

        def fake_stat(path: str, *args, **kwargs):
            if path == "/dev/ttyMCC":
                return fake_chr_stat
            return orig_stat(path, *args, **kwargs)

        for label, initial_ports in stale_cases:
            with self.subTest(stale=label):
                data.serial_port_data = dict(initial_ports)
                report = _project_report_.create_default_project_report()
                loaded = []

                with (
                    mock.patch.object(
                        os_checker, "is_os", side_effect=lambda x: x == "linux"
                    ),
                    mock.patch.object(
                        functions,
                        "list_serial_ports",
                        return_value=ttymcc_ports,
                    ),
                    mock.patch("os.path.exists", side_effect=fake_exists),
                    mock.patch("os.stat", side_effect=fake_stat),
                    mock.patch(
                        "components.history.History.push",
                        side_effect=AssertionError(
                            "Must not push history during load"
                        ),
                    ),
                ):
                    _probe_.Probe.load(
                        configcode={
                            "probe_name": "udooneo-m4uploader",
                            "transport_protocol": "custom",
                            "COM_port": "None",
                        },
                        project_report=report,
                        callback=lambda obj, _arg: loaded.append(obj),
                        callbackArg=None,
                    )

                self.assertEqual(len(loaded), 1)
                probe = loaded[0]
                self.assertEqual(probe.get_comport_name(), "/dev/ttyMCC")
                self.assertFalse(probe.get_state("COMPORT", "asterisk"))
                self.assertFalse(probe.get_state("COMPORT", "error"))
                self.assertFalse(probe.get_state("DEVICE", "error"))
        return

    def test_refresh_comport_dropdown_keeps_ttymcc(self) -> None:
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
        data.serial_port_data = {}
        fake_combo = _FakeComboBox()
        data.serial_port_combobox = fake_combo
        report = _project_report_.create_default_project_report()
        loaded = []

        orig_exists = os.path.exists
        orig_stat = os.stat
        fake_chr_stat = SimpleNamespace(st_mode=stat.S_IFCHR | 0o660)

        def fake_exists(path: str) -> bool:
            if path == "/dev/ttyMCC":
                return True
            return orig_exists(path)

        def fake_stat(path: str, *args, **kwargs):
            if path == "/dev/ttyMCC":
                return fake_chr_stat
            return orig_stat(path, *args, **kwargs)

        with (
            mock.patch.object(
                os_checker, "is_os", side_effect=lambda x: x == "linux"
            ),
            mock.patch.object(
                functions, "list_serial_ports", return_value=ttymcc_ports
            ),
            mock.patch("os.path.exists", side_effect=fake_exists),
            mock.patch("os.stat", side_effect=fake_stat),
        ):
            _probe_.Probe.load(
                configcode={
                    "probe_name": "udooneo-m4uploader",
                    "transport_protocol": "custom",
                    "COM_port": "/dev/ttyMCC",
                },
                project_report=report,
                callback=lambda obj, _arg: loaded.append(obj),
                callbackArg=None,
            )
            probe = loaded[0]
            try:
                font_h = data.get_general_font_height()
                need_font_stub = not isinstance(font_h, int)
            except Exception:
                need_font_stub = True
            font_ctx = (
                mock.patch.object(
                    data, "get_general_font_height", return_value=14
                )
                if need_font_stub
                else mock.patch.object(
                    data, "get_general_font_height", return_value=font_h
                )
            )
            with (
                font_ctx,
                mock.patch.object(
                    probe.get_history(),
                    "push",
                    side_effect=AssertionError("Must not push history"),
                ),
            ):
                probe.refresh_comport_dropdown("toolbar")

        self.assertEqual(probe.get_comport_name(), "/dev/ttyMCC")
        self.assertEqual(fake_combo.get_selected_item_name(), "/dev/ttyMCC")
        self.assertFalse(probe.get_state("COMPORT", "asterisk"))
        return


if __name__ == "__main__":
    unittest.main()
