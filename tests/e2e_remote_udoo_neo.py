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

"""Automated remote-session E2E verification on UDOO Neo Extended over SSH."""

from __future__ import annotations

import argparse
import base64
import errno
import getpass
import os
import pty
import select
import shlex
import shutil
import subprocess
import sys
import textwrap
import time
from typing import List, Optional, Tuple

try:
    import fcntl
    import termios
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore[assignment]
    termios = None  # type: ignore[assignment]


DEFAULT_HOST = "fe80::ff:fe11:2233%en5"
DEFAULT_USER = "udooer"
DEFAULT_REPO_DIR = "~/embeetle"
DEFAULT_PROJECT_DIR = "~/beetle_projects/test_udoo_neo_m4"

SSH_STRICT_OPTS = [
    "-o",
    "ConnectTimeout=5",
    "-o",
    "ServerAliveInterval=5",
    "-o",
    "ServerAliveCountMax=2",
    "-o",
    "StrictHostKeyChecking=no",
    "-o",
    "UserKnownHostsFile=/dev/null",
    "-o",
    "LogLevel=ERROR",
]


def _run_ssh_command(
    host: str,
    user: str,
    password: str,
    remote_cmd: str,
    timeout_s: int = 300,
) -> Tuple[int, str]:
    """Run a command over SSH with strict timeouts and optional sshpass/pty."""
    target = f"{user}@{host}"
    base_cmd: List[str] = ["ssh", *SSH_STRICT_OPTS, target, remote_cmd]
    sshpass_bin = shutil.which("sshpass")
    if sshpass_bin is not None:
        proc = subprocess.run(
            [sshpass_bin, "-p", password, *base_cmd],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=timeout_s,
            check=False,
        )
        return proc.returncode, proc.stdout

    # Fallback: feed SSH password via pseudo-terminal when sshpass is absent
    master_fd, slave_fd = pty.openpty()

    def _set_ctty() -> None:
        os.setsid()
        if (fcntl is not None) and (termios is not None):
            fcntl.ioctl(slave_fd, termios.TIOCSCTTY, 0)

    try:
        proc = subprocess.Popen(
            base_cmd,
            stdin=slave_fd,
            stdout=slave_fd,
            stderr=slave_fd,
            close_fds=True,
            preexec_fn=_set_ctty,
        )
    finally:
        os.close(slave_fd)
    chunks: List[bytes] = []
    sent_pw = False
    deadline = time.monotonic() + timeout_s
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                proc.kill()
                proc.wait(timeout=5)
                raise TimeoutError(
                    f"SSH command timed out after {timeout_s}s: {remote_cmd}"
                )
            rlist, _, _ = select.select(
                [master_fd], [], [], min(0.5, remaining)
            )
            if master_fd in rlist:
                try:
                    chunk = os.read(master_fd, 4096)
                except OSError as exc:
                    if exc.errno == errno.EIO:
                        chunk = b""
                    else:
                        raise
                if not chunk:
                    break
                chunks.append(chunk)
                lower = b"".join(chunks[-4:]).lower()
                if (not sent_pw) and (b"password:" in lower):
                    os.write(master_fd, (password + "\n").encode("utf-8"))
                    sent_pw = True
            elif proc.poll() is not None:
                # Drain any buffered output
                try:
                    while True:
                        r2, _, _ = select.select([master_fd], [], [], 0.05)
                        if master_fd not in r2:
                            break
                        tail = os.read(master_fd, 4096)
                        if not tail:
                            break
                        chunks.append(tail)
                except OSError as exc:
                    if exc.errno != errno.EIO:
                        raise
                break
        rc = proc.wait(timeout=10)
    finally:
        os.close(master_fd)
    output = b"".join(chunks).decode("utf-8", errors="replace")
    return rc, output


def _build_remote_driver(
    repo_dir: str,
    project_dir: str,
    skip_flash: bool,
) -> str:
    """Return a self-contained bash + python script executed on UDOO Neo."""
    py_script = textwrap.dedent(
        f"""
        import os
        import shutil
        import sys
        import time
        from types import SimpleNamespace

        repo_dir = os.path.expanduser({repo_dir!r})
        project_dir = os.path.expanduser({project_dir!r})
        beetle_core = os.path.join(repo_dir, "beetle_core")
        sys_esa = os.path.join(repo_dir, "sys", "esa")
        if sys_esa not in sys.path:
            sys.path.insert(0, sys_esa)
        if beetle_core not in sys.path:
            sys.path.insert(0, beetle_core)

        if "DISPLAY" not in os.environ:
            os.environ["QT_QPA_PLATFORM"] = "offscreen"
        os.environ.setdefault("QT_XCB_GL_INTEGRATION", "none")

        import qt
        import data
        import functions
        import purefunctions
        import serverfunctions
        import themes
        import components.signaldispatcher as _signaldispatcher_
        import components.singleton as _singleton_
        import components.thread_switcher as _sw_
        import gui.dialogs.popupdialog as _popup_
        import gui.dialogs.projectcreationdialogs as _proj_creation_dialogs_
        import hardware_api.file_generator as _file_generator_
        import hardware_api.hardware_api as _hardware_api_
        import project.project as _project_
        import project.startup.project_load as _project_load_
        import toolmanager_downloader.downloader as _downloader_
        import wizards.intro_wizard.intro_wizard as _intro_wizard_

        app = qt.QApplication.instance() or qt.QApplication([])
        data.application = app
        data.debug_mode = True
        data.signal_dispatcher = _signaldispatcher_.GlobalSignalDispatcher()
        data.embeetle_base_url = serverfunctions.determine_base_url()
        data.theme = themes.get("Air")
        _sw_.register_thread("main", qt.QThread.currentThread())

        def pump_until(pred, timeout_s=300.0):
            deadline = time.monotonic() + timeout_s
            while time.monotonic() < deadline:
                app.processEvents()
                if pred():
                    return True
                time.sleep(0.02)
            app.processEvents()
            return bool(pred())

        # Hook modal prompts so any unexpected prompt fails loudly
        prompts = []

        def trap_intro(self):
            prompts.append(("IntroWizard.show", None))
            raise AssertionError("Unexpected IntroWizard.show")

        def trap_ok(*args, **kwargs):
            prompts.append(("PopupDialog.ok", kwargs.get("title_text") or args))
            raise AssertionError(
                f"Unexpected PopupDialog.ok: {{args}} {{kwargs}}"
            )

        def trap_question(*args, **kwargs):
            prompts.append(
                ("PopupDialog.question", kwargs.get("title_text") or args)
            )
            raise AssertionError(
                f"Unexpected PopupDialog.question: {{args}} {{kwargs}}"
            )

        def trap_warn(*args, **kwargs):
            prompts.append(
                ("PopupDialog.warning", kwargs.get("title_text") or args)
            )
            raise AssertionError(
                f"Unexpected PopupDialog.warning: {{args}} {{kwargs}}"
            )

        def trap_error(*args, **kwargs):
            prompts.append(
                ("PopupDialog.error", kwargs.get("title_text") or args)
            )
            raise AssertionError(
                f"Unexpected PopupDialog.error: {{args}} {{kwargs}}"
            )

        def trap_missing_tool(*args, **kwargs):
            prompts.append(
                ("PopupDialog.missing_tool", kwargs.get("title_text") or args)
            )
            raise AssertionError(
                f"Unexpected PopupDialog.missing_tool: {{args}} {{kwargs}}"
            )

        _intro_wizard_.IntroWizard.show = trap_intro
        _popup_.PopupDialog.ok = staticmethod(trap_ok)
        _popup_.PopupDialog.question = staticmethod(trap_question)
        _popup_.PopupDialog.warning = staticmethod(trap_warn)
        _popup_.PopupDialog.error = staticmethod(trap_error)
        _popup_.PopupDialog.missing_tool = staticmethod(trap_missing_tool)

        print("[E2E] Step 1: Fetch project_list.json from roboter/projects...")
        projlist_box = []
        serverfunctions.get_remote_beetle_projlist(projlist_box.append)
        assert pump_until(
            lambda: len(projlist_box) > 0, timeout_s=60.0
        ), "Failed to fetch project_list.json"
        projlist = projlist_box[0]
        assert isinstance(projlist, dict), (
            f"project_list.json returned unexpected value: {{projlist!r}}"
        )
        assert (
            "nxp" in projlist and "udoo-neo-m4" in projlist["nxp"]
        ), f"udoo-neo-m4 missing in project_list: {{list(projlist.keys())}}"
        serverpath = projlist["nxp"]["udoo-neo-m4"]["path"]
        print(f"[E2E] Found udoo-neo-m4 serverpath={{serverpath}}")

        print(
            f"[E2E] Step 2: Exercise OneWindowProjectWizard -> select udoo-neo-m4 "
            f"-> download & open {{project_dir}}..."
        )
        main_form_shim = qt.QWidget()
        main_form_shim.settings = SimpleNamespace(save=lambda: None)
        opened_projects = []
        load_box = []

        def _shim_open_project(opened_path: str) -> None:
            opened_projects.append(opened_path)
            _project_load_.load_01(
                proj_rootpath=opened_path,
                callback=lambda proj, _arg: load_box.append(proj),
                callbackArg=None,
            )

        main_form_shim.projects = SimpleNamespace(
            open_project=_shim_open_project
        )

        data.current_project = None
        data.toolman = None
        data.toolversion_extractor = None
        os.makedirs(os.path.dirname(project_dir), exist_ok=True)
        if os.path.exists(project_dir):
            shutil.rmtree(project_dir)

        wizard = _proj_creation_dialogs_.OneWindowProjectWizard(
            main_form_shim, empty_project=False
        )
        try:
            assert pump_until(
                lambda: wizard.findChild(_proj_creation_dialogs_.Options)
                is not None,
                timeout_s=60.0,
            ), "OneWindowProjectWizard did not load Options page"
            options = wizard.findChild(_proj_creation_dialogs_.Options)
            assert options is not None
            table = options.project_table
            matching_rows = [
                row
                for row in range(table.rowCount())
                if table.item(row, 0) is not None
                and table.item(row, 0).text() == "udoo-neo-m4"
            ]
            assert len(matching_rows) == 1, (
                f"Expected 1 udoo-neo-m4 row in project_table, got {{matching_rows}}"
            )
            row_idx = matching_rows[0]
            assert table.item(row_idx, 1).text() == "nxp"
            assert table.item(row_idx, 2).text() == "imx6sx"
            assert table.item(row_idx, 3).text() == "mcimx6x4evm10ab"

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
            assert not table.isRowHidden(row_idx), (
                "udoo-neo-m4 row unexpectedly hidden after "
                "nxp/imx6sx/mcimx6x4evm10ab filter"
            )

            options.project_directory_textbox.setText(
                os.path.dirname(project_dir)
            )
            options.project_name_textbox.setText(
                os.path.basename(project_dir)
            )
            table.selectRow(row_idx)
            app.processEvents()

            assert wizard.next_button.isEnabled(), (
                "OneWindowProjectWizard Create button stayed disabled"
            )
            assert wizard.selected_options["server_path"] == serverpath, (
                wizard.selected_options
            )
            expected_proj_path = functions.unixify_path_join(
                os.path.dirname(project_dir),
                os.path.basename(project_dir),
            )
            assert (
                wizard.selected_options["project_path"] == expected_proj_path
            ), wizard.selected_options

            print(
                "[E2E] Step 3: Triggering show_next_page() -> "
                "download_sample_project -> project_load.load_01() "
                "(expecting auto-download & 0 prompts)..."
            )
            wizard.show_next_page()
            assert pump_until(
                lambda: len(opened_projects) > 0, timeout_s=120.0
            ), "OneWindowProjectWizard download_sample_project timed out"
            assert opened_projects == [expected_proj_path], opened_projects
            assert pump_until(
                lambda: len(load_box) > 0, timeout_s=600.0
            ), "Clean project_load timed out"
            assert not prompts, (
                f"Unexpected modal prompts during wizard/clean load: {{prompts}}"
            )
        finally:
            wizard.close()
            wizard.deleteLater()
            main_form_shim.deleteLater()
            app.processEvents()

        print(
            "[E2E] Step 4: Verify downloaded tools, "
            ".beetle/dashboard_config.btl/.json5 & dashboard.mk..."
        )
        tools_dir = os.path.expanduser("~/.embeetle/beetle_tools")
        for uid in (
            "gnu_make_4.3.0_32b",
            "gnu_arm_toolchain_12.2.1_32b",
            "udooneo_m4uploader_1.0.0_32b",
        ):
            p = os.path.join(tools_dir, uid)
            assert os.path.isdir(p), f"Missing auto-downloaded tool dir: {{p}}"

        expected_cfg = {{
            "board_name": "udoo-neo-m4",
            "chip_name": "mcimx6x4evm10ab",
            "probe_name": "udooneo-m4uploader",
            "transport_protocol": "custom",
            "COM_port": "/dev/ttyMCC",
            "COMPILER_TOOLCHAIN": "gnu_arm_toolchain_12.2.1_32b",
            "BUILD_AUTOMATION": "gnu_make_4.3.0_32b",
            "FLASHTOOL": "udooneo_m4uploader_1.0.0_32b",
        }}

        btl_path = os.path.join(
            project_dir, ".beetle", "dashboard_config.btl"
        )
        assert os.path.isfile(btl_path), f"Missing {{btl_path}}"
        with open(btl_path, "r", encoding="utf-8") as f:
            btl_raw = f.read()
        assert "hash_value" not in btl_raw, (
            f"Unexpected hash_value leaked into {{btl_path}}"
        )
        cfg = _file_generator_.read_dashboard_config(btl_path)
        for key, val in expected_cfg.items():
            assert cfg.get(key) == val, (
                f"btl[{{key}}]={{cfg.get(key)!r}}, expected {{val!r}}; cfg={{cfg}}"
            )

        json5_path = os.path.join(
            project_dir, ".beetle", "dashboard_config.json5"
        )
        assert os.path.isfile(json5_path), f"Missing {{json5_path}}"
        json5_cfg = purefunctions.load_json_file_with_comments(json5_path)
        assert isinstance(json5_cfg, dict), (
            f"Failed to parse {{json5_path}}: {{json5_cfg!r}}"
        )
        for key, val in expected_cfg.items():
            assert json5_cfg.get(key) == val, (
                f"json5[{{key}}]={{json5_cfg.get(key)!r}}, expected {{val!r}}"
            )
        assert json5_cfg.get("hash_value") == purefunctions.md5_file(btl_path), (
            f"hash_value mismatch in {{json5_path}}: "
            f"{{json5_cfg.get('hash_value')!r}} vs "
            f"{{purefunctions.md5_file(btl_path)!r}}"
        )

        dmk_path = os.path.join(project_dir, "config", "dashboard.mk")
        with open(dmk_path, "r", encoding="utf-8") as f:
            dmk = f.read()
        assert "/usr/bin/" not in dmk, (
            f"Stale /usr/bin/ path found in dashboard.mk:\\n{{dmk[:600]}}"
        )
        assert "TOOLPREFIX = arm-none-eabi-" in dmk, (
            f"Missing TOOLPREFIX in dashboard.mk:\\n{{dmk[:600]}}"
        )
        assert "FLASHTOOL = udooneo-m4uploader" in dmk, (
            f"Missing FLASHTOOL in dashboard.mk:\\n{{dmk[:600]}}"
        )

        print(
            "[E2E] Step 5: Verify re-open idempotency "
            "(0 downloads, 0 prompts)..."
        )
        data.current_project = None
        data.toolman = None
        data.toolversion_extractor = None
        _singleton_.Singleton._instances.clear()
        orig_dl_tool = _downloader_.Downloader.download_beetle_tool
        dl_reopen_calls = []

        def spy_dl(self, *args, **kwargs):
            dl_reopen_calls.append((args, kwargs))
            return orig_dl_tool(self, *args, **kwargs)

        _downloader_.Downloader.download_beetle_tool = spy_dl
        reopen_box = []
        t0 = time.monotonic()
        _project_load_.load_01(
            proj_rootpath=project_dir,
            callback=lambda proj, _arg: reopen_box.append(proj),
            callbackArg=None,
        )
        assert pump_until(
            lambda: len(reopen_box) > 0, timeout_s=60.0
        ), "Re-open timed out"
        dt = time.monotonic() - t0
        assert not dl_reopen_calls, (
            f"Re-open triggered unexpected downloads: {{dl_reopen_calls}}"
        )
        assert not prompts, (
            f"Re-open triggered unexpected prompts: {{prompts}}"
        )
        print(
            f"[E2E] Re-open idempotent in {{dt:.2f}}s "
            f"with 0 downloads and 0 prompts."
        )
        """
    )

    encoded_py = base64.b64encode(py_script.encode("utf-8")).decode("ascii")

    post_gui_verify_py = textwrap.dedent(
        f"""
        import os
        import sys

        repo_dir = os.path.expanduser({repo_dir!r})
        project_dir = os.path.expanduser({project_dir!r})
        sys.path.insert(0, os.path.join(repo_dir, "beetle_core"))

        import purefunctions
        import hardware_api.file_generator as _file_generator_

        expected_cfg = {{
            "board_name": "udoo-neo-m4",
            "chip_name": "mcimx6x4evm10ab",
            "probe_name": "udooneo-m4uploader",
            "transport_protocol": "custom",
            "COM_port": "/dev/ttyMCC",
            "COMPILER_TOOLCHAIN": "gnu_arm_toolchain_12.2.1_32b",
            "BUILD_AUTOMATION": "gnu_make_4.3.0_32b",
            "FLASHTOOL": "udooneo_m4uploader_1.0.0_32b",
        }}
        btl_path = os.path.join(project_dir, ".beetle", "dashboard_config.btl")
        json5_path = os.path.join(project_dir, ".beetle", "dashboard_config.json5")
        dmk_path = os.path.join(project_dir, "config", "dashboard.mk")

        btl_cfg = _file_generator_.read_dashboard_config(btl_path)
        json5_cfg = purefunctions.load_json_file_with_comments(json5_path)
        for key, val in expected_cfg.items():
            assert btl_cfg.get(key) == val, (key, btl_cfg.get(key), val)
            assert json5_cfg.get(key) == val, (key, json5_cfg.get(key), val)
        with open(btl_path, "r", encoding="utf-8") as f:
            assert "hash_value" not in f.read()
        assert json5_cfg.get("hash_value") == purefunctions.md5_file(btl_path)

        with open(dmk_path, "r", encoding="utf-8") as f:
            dmk = f.read()
        assert "/usr/bin/" not in dmk, dmk[:600]
        assert "TOOLPREFIX = arm-none-eabi-" in dmk, dmk[:600]
        assert "FLASHTOOL = udooneo-m4uploader" in dmk, dmk[:600]
        print("[E2E] Post-GUI persisted config & dashboard.mk verified OK.")
        """
    )
    encoded_post_py = base64.b64encode(
        post_gui_verify_py.encode("utf-8")
    ).decode("ascii")

    flash_step = (
        'echo "[E2E] Skipping make flash (--skip-flash set)."'
        if skip_flash
        else textwrap.dedent(
            """
            echo "[E2E] Step 6b: Running make flash to Cortex-M4..."
            "$MAKE_BIN" -C "$PROJ_DIR/build" -f ../config/makefile flash \\
                "TOOLPREFIX=$TOOLPREFIX_BIN" \\
                "FLASHTOOL=$FLASHTOOL_BIN" \\
                FLASH_PORT=/dev/ttyMCC
            """
        ).strip()
    )

    remote_bash = textwrap.dedent(
        f"""
        set -euo pipefail
        REPO_DIR={shlex.quote(repo_dir)}
        REPO_DIR="${{REPO_DIR/#\\~/$HOME}}"
        PROJ_DIR={shlex.quote(project_dir)}
        PROJ_DIR="${{PROJ_DIR/#\\~/$HOME}}"
        BACKUP_DIR="$HOME/.embeetle.e2e_backup.$$"
        BACKUP_TMP="${{BACKUP_DIR}}.tmp"
        BACKUP_CREATED=0

        PY_BIN="/opt/python3.12/bin/python3.12"
        if [ ! -x "$PY_BIN" ]; then
            PY_BIN="python3"
        fi
        export QT_XCB_GL_INTEGRATION=none
        export LD_LIBRARY_PATH="/opt/python3.12/lib:$REPO_DIR/sys/lib${{LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}}"
        export PYTHONPATH="$REPO_DIR/sys/esa${{PYTHONPATH:+:$PYTHONPATH}}"

        cleanup() {{
            rm -f "${{DRIVER_PY:-}}" "${{POST_VERIFY_PY:-}}" /tmp/e2e_embeetle_gui.log
            rm -rf "$BACKUP_TMP"
            if [ "$BACKUP_CREATED" -eq 1 ] && [ -d "$BACKUP_DIR" ]; then
                rm -rf "$HOME/.embeetle"
                mv "$BACKUP_DIR" "$HOME/.embeetle"
            fi
        }}
        trap cleanup EXIT

        echo "[E2E] Using Python runtime: $PY_BIN"
        echo "[E2E] Checking /dev/ttyMCC on UDOO Neo..."
        ls -l /dev/ttyMCC
        test -c /dev/ttyMCC

        echo "[E2E] Checking ~/embeetle git state..."
        git -C "$REPO_DIR" rev-parse --abbrev-ref HEAD
        git -C "$REPO_DIR" rev-parse --short HEAD

        echo "[E2E] Backing up ~/.embeetle and cleaning test state..."
        if [ -d "$HOME/.embeetle" ]; then
            rm -rf "$BACKUP_TMP" "$BACKUP_DIR"
            cp -a "$HOME/.embeetle" "$BACKUP_TMP"
            test -d "$BACKUP_TMP"
            mv "$BACKUP_TMP" "$BACKUP_DIR"
            test -d "$BACKUP_DIR"
            BACKUP_CREATED=1
        fi
        rm -rf "$HOME/.embeetle/beetle_tools" \\
            "$HOME/.embeetle/hardware_cache" "$PROJ_DIR"
        mkdir -p "$(dirname "$PROJ_DIR")"

        DRIVER_PY="$(mktemp /tmp/e2e_udoo_driver_XXXXXX.py)"
        printf '%s' {shlex.quote(encoded_py)} | base64 -d > "$DRIVER_PY"
        POST_VERIFY_PY="$(mktemp /tmp/e2e_udoo_post_XXXXXX.py)"
        printf '%s' {shlex.quote(encoded_post_py)} | base64 -d > "$POST_VERIFY_PY"

        run_qt() {{
            if command -v xvfb-run >/dev/null 2>&1; then
                xvfb-run -a "$@"
            elif [ -n "${{DISPLAY:-}}" ] && command -v xset >/dev/null 2>&1 \\
                && xset q >/dev/null 2>&1; then
                "$@"
            else
                env -u DISPLAY QT_QPA_PLATFORM=offscreen "$@"
            fi
        }}

        run_qt "$PY_BIN" "$DRIVER_PY"

        MAKE_BIN="$HOME/.embeetle/beetle_tools/gnu_make_4.3.0_32b/bin/make"
        if [ ! -x "$MAKE_BIN" ]; then
            MAKE_BIN="$HOME/.embeetle/beetle_tools/gnu_make_4.3.0_32b/make"
        fi
        test -x "$MAKE_BIN"

        GCC_DIR="$HOME/.embeetle/beetle_tools/gnu_arm_toolchain_12.2.1_32b"
        TOOLPREFIX_BIN="$GCC_DIR/bin/arm-none-eabi-"
        test -x "${{TOOLPREFIX_BIN}}gcc"

        FT_DIR="$HOME/.embeetle/beetle_tools/udooneo_m4uploader_1.0.0_32b"
        FLASHTOOL_BIN="$FT_DIR/bin/udooneo-m4uploader"
        if [ ! -x "$FLASHTOOL_BIN" ]; then
            FLASHTOOL_BIN="$FT_DIR/udooneo-m4uploader"
        fi
        test -x "$FLASHTOOL_BIN"

        echo "[E2E] Step 6a: Running make build..."
        "$MAKE_BIN" -C "$PROJ_DIR/build" -f ../config/makefile build \\
            "TOOLPREFIX=$TOOLPREFIX_BIN" \\
            "FLASHTOOL=$FLASHTOOL_BIN"
        test -s "$PROJ_DIR/build/application.elf"
        test -s "$PROJ_DIR/build/application.bin"

        __FLASH_STEP__

        echo "[E2E] Step 7: Launching embeetle.py --project smoke check..."
        set +e
        run_qt timeout 25s "$PY_BIN" "$REPO_DIR/beetle_core/embeetle.py" \\
            --debug --project "$PROJ_DIR" \\
            >/tmp/e2e_embeetle_gui.log 2>&1
        GUI_RC=$?
        set -e
        if [ "$GUI_RC" -ne 0 ] && [ "$GUI_RC" -ne 124 ]; then
            echo "[E2E] embeetle.py exited with unexpected code: $GUI_RC"
            cat /tmp/e2e_embeetle_gui.log || true
            exit 1
        fi
        if grep -qiE "Traceback" /tmp/e2e_embeetle_gui.log; then
            echo "[E2E] Traceback found in embeetle.py output:"
            cat /tmp/e2e_embeetle_gui.log
            exit 1
        fi
        "$PY_BIN" "$POST_VERIFY_PY"
        echo "[E2E] ALL REMOTE CHECKS PASSED."
        """
    ).strip().replace("__FLASH_STEP__", flash_step)
    return remote_bash


def run_e2e(
    host: str,
    user: str,
    password: str,
    repo_dir: str,
    project_dir: str,
    skip_flash: bool,
) -> int:
    """Execute the remote E2E verification over SSH."""
    remote_bash = _build_remote_driver(
        repo_dir=repo_dir,
        project_dir=project_dir,
        skip_flash=skip_flash,
    )
    cmd = f"bash -lc {shlex.quote(remote_bash)}"
    rc, output = _run_ssh_command(
        host=host,
        user=user,
        password=password,
        remote_cmd=cmd,
        timeout_s=900,
    )
    print(output)
    return rc


def _resolve_password(
    cli_password: Optional[str], user: str, host: str
) -> str:
    """Resolve SSH password from --password, UDOO_SSH_PASSWORD, or TTY prompt."""
    if cli_password:
        return cli_password
    env_pw = os.environ.get("UDOO_SSH_PASSWORD", "")
    if env_pw:
        return env_pw
    if sys.stdin.isatty():
        return getpass.getpass(f"SSH password for {user}@{host}: ")
    raise SystemExit(
        "ERROR: SSH password not provided. Set UDOO_SSH_PASSWORD or pass --password."
    )


def main(argv: Optional[List[str]] = None) -> int:
    """Parse CLI args and run the remote UDOO Neo E2E verification."""
    parser = argparse.ArgumentParser(
        description="Run remote E2E verification on UDOO Neo Extended over SSH."
    )
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--user", default=DEFAULT_USER)
    parser.add_argument(
        "--password",
        default=None,
        help="SSH password (defaults to UDOO_SSH_PASSWORD env var or TTY prompt).",
    )
    parser.add_argument("--repo-dir", default=DEFAULT_REPO_DIR)
    parser.add_argument("--project-dir", default=DEFAULT_PROJECT_DIR)
    parser.add_argument("--skip-flash", action="store_true")
    args = parser.parse_args(argv)
    try:
        password = _resolve_password(args.password, args.user, args.host)
    except SystemExit as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return run_e2e(
        host=args.host,
        user=args.user,
        password=password,
        repo_dir=args.repo_dir,
        project_dir=args.project_dir,
        skip_flash=args.skip_flash,
    )


if __name__ == "__main__":
    sys.exit(main())
