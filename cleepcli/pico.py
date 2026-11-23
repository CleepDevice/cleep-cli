# -*- coding: utf-8 -*-
"""
Raspberry Pi Pico SDK management and UF2 firmware builds for Cleep apps.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
from datetime import datetime, timezone
from typing import Any

import cleepcli.config as config


class PicoError(Exception):
    """Pico SDK / build failure."""


class Pico:
    """
    Install / update the Pico SDK and compile app UF2 firmwares.
    """

    # Machine-readable step markers for developer UI progress (stdout).
    STEP_MARKER_PREFIX = "CLEEP_PICO_STEP:"
    # Installed tree ~700 MiB; leave headroom for clone tmp + apt when needed.
    DISK_FREE_TOOLCHAIN_OK_BYTES = 1024 * 1024 * 1024  # 1 GiB
    DISK_FREE_TOOLCHAIN_MISSING_BYTES = 2 * 1024 * 1024 * 1024  # 2 GiB
    INSTALL_STEPS = (
        ("toolchain", "Install apt toolchain (cmake, arm-none-eabi)"),
        ("clone", "Clone pico-sdk"),
        ("submodules", "Initialize pico-sdk submodules"),
        ("finalize", "Write SDK metadata"),
    )
    UPDATE_STEPS = (
        ("toolchain", "Check apt toolchain"),
        ("fetch", "Fetch requested pico-sdk ref"),
        ("checkout", "Checkout requested pico-sdk ref"),
        ("submodules", "Update pico-sdk submodules"),
    )

    def __init__(self):
        self.logger = logging.getLogger(self.__class__.__name__)

    # ------------------------------------------------------------------ SDK

    def _emit(self, message: str) -> None:
        """Print a line to stdout (streamed by developer EndlessConsole)."""
        # print only: cleep-cli logging also uses stdout and would duplicate lines.
        print(message, flush=True)
        self.logger.debug("%s", message)

    def _emit_step(self, index: int, total: int, step_id: str, label: str) -> None:
        """Emit a progress marker + human-readable step header."""
        self._emit(
            "%s%s/%s:%s:%s"
            % (self.STEP_MARKER_PREFIX, index, total, step_id, label)
        )
        self._emit("=== [%s/%s] %s ===" % (index, total, label))

    def _run_streamed(
        self,
        args: list[str] | str,
        error_prefix: str | None = None,
        shell: bool = False,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
    ) -> None:
        """
        Run a command and stream combined stdout/stderr line by line.

        Args:
            args: argv list, or shell command string when shell=True
            error_prefix: message prefix on non-zero exit
            shell: pass command through the shell
            cwd: optional working directory
            env: optional environment (defaults to a copy of os.environ)
        """
        run_env = dict(env) if env is not None else os.environ.copy()
        run_env.setdefault("GIT_TERMINAL_PROMPT", "0")
        # Make apt less chatty about progress bars that redraw the same line.
        run_env.setdefault("DEBIAN_FRONTEND", "noninteractive")
        if isinstance(args, list):
            self.logger.debug("$ %s", " ".join(args))
        proc = subprocess.Popen(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            shell=shell,
            cwd=cwd,
            env=run_env,
        )
        assert proc.stdout is not None
        for line in proc.stdout:
            print(line, end="", flush=True)
        returncode = proc.wait()
        if returncode != 0:
            prefix = error_prefix or "Command failed"
            detail = args if isinstance(args, str) else " ".join(args)
            raise PicoError("%s (exit %s): %s" % (prefix, returncode, detail))

    @staticmethod
    def _arm_lib_ok(libname: str) -> bool:
        """
        True when arm-none-eabi-gcc can resolve a real archive (e.g. libc.a).

        Without libnewlib-arm-none-eabi, the compiler is on PATH but link fails
        with ``cannot find -lc`` / ``-lg``.
        """
        gcc = shutil.which("arm-none-eabi-gcc")
        if not gcc:
            return False
        try:
            out = subprocess.check_output(
                [gcc, "-print-file-name=%s" % libname],
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
        except (OSError, subprocess.CalledProcessError):
            return False
        # Missing libs are echoed back as the bare name (not a filesystem path).
        return bool(out) and out != libname and os.path.isfile(out)

    def _toolchain_ok(self) -> bool:
        return bool(
            shutil.which("cmake")
            and shutil.which("arm-none-eabi-gcc")
            and self._arm_lib_ok("libc.a")
            and self._arm_lib_ok("libg.a")
        )

    def _toolchain_fingerprint(self) -> str:
        """Stable id for the apt toolchain (path + dumpversion)."""
        gcc = shutil.which("arm-none-eabi-gcc") or ""
        cmake = shutil.which("cmake") or ""
        gcc_ver = ""
        if gcc:
            try:
                gcc_ver = subprocess.check_output(
                    [gcc, "-dumpversion"],
                    text=True,
                    stderr=subprocess.DEVNULL,
                ).strip()
            except (OSError, subprocess.CalledProcessError):
                gcc_ver = ""
        return "%s|%s|%s" % (gcc, gcc_ver, cmake)

    def _cmake_env_path(self, build_root: str) -> str:
        return os.path.join(build_root, "cmake-env.json")

    def _build_cmake_env(self, *, board: str, sdk: dict[str, Any]) -> dict[str, Any]:
        return {
            "pico_board": board,
            "sdk_path": config.PICO_SDK_DIR,
            "sdk_revision": sdk.get("revision") or "",
            "sdk_version": sdk.get("version") or "",
            "toolchain": self._toolchain_fingerprint(),
        }

    def _load_cmake_env(self, build_root: str) -> dict[str, Any] | None:
        path = self._cmake_env_path(build_root)
        if not os.path.isfile(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return None
        return data if isinstance(data, dict) else None

    def _write_cmake_env(self, build_root: str, env: dict[str, Any]) -> None:
        os.makedirs(build_root, exist_ok=True)
        path = self._cmake_env_path(build_root)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(env, handle, indent=4, ensure_ascii=False, sort_keys=True)
            handle.write("\n")

    def _cmake_env_matches(
        self, saved: dict[str, Any] | None, wanted: dict[str, Any]
    ) -> bool:
        if not saved:
            return False
        for key in ("pico_board", "sdk_path", "sdk_revision", "toolchain"):
            if saved.get(key) != wanted.get(key):
                return False
        return True

    @staticmethod
    def _disk_free_bytes(path: str) -> int:
        """Return free bytes on the filesystem that holds ``path`` (or its parent)."""
        probe = path
        while probe and not os.path.exists(probe):
            parent = os.path.dirname(probe)
            if parent == probe:
                break
            probe = parent
        if not probe or not os.path.exists(probe):
            probe = "/"
        try:
            usage = os.statvfs(probe)
        except OSError:
            return 0
        return int(usage.f_bavail * usage.f_frsize)

    def _disk_required_bytes(self) -> int:
        if self._toolchain_ok():
            return self.DISK_FREE_TOOLCHAIN_OK_BYTES
        return self.DISK_FREE_TOOLCHAIN_MISSING_BYTES

    def _disk_status(self) -> dict[str, Any]:
        free = self._disk_free_bytes(config.PICO_SDK_DIR)
        required = self._disk_required_bytes()
        return {
            "disk_free_bytes": free,
            "disk_required_bytes": required,
            "disk_ok": free >= required,
        }

    @staticmethod
    def _format_bytes(num: int) -> str:
        value = float(max(num, 0))
        for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
            if value < 1024.0 or unit == "TiB":
                if unit == "B":
                    return "%d %s" % (int(value), unit)
                return "%.1f %s" % (value, unit)
            value /= 1024.0
        return "%d B" % num

    def _ensure_disk_space(self) -> None:
        status = self._disk_status()
        if status["disk_ok"]:
            self._emit(
                "Disk space OK: %s free (need %s)."
                % (
                    self._format_bytes(status["disk_free_bytes"]),
                    self._format_bytes(status["disk_required_bytes"]),
                )
            )
            return
        raise PicoError(
            "Not enough free disk space to install the Pico SDK: "
            "%s free, %s required under %s"
            % (
                self._format_bytes(status["disk_free_bytes"]),
                self._format_bytes(status["disk_required_bytes"]),
                os.path.dirname(config.PICO_SDK_DIR) or config.PICO_SDK_DIR,
            )
        )

    def _git_revision(self, sdk_dir: str) -> str:
        try:
            result = subprocess.run(
                ["git", "-C", sdk_dir, "rev-parse", "--short", "HEAD"],
                check=True,
                capture_output=True,
                text=True,
            )
            return (result.stdout or "").strip()
        except (OSError, subprocess.CalledProcessError):
            return ""

    def _git_describe(self, sdk_dir: str) -> str:
        try:
            result = subprocess.run(
                ["git", "-C", sdk_dir, "describe", "--tags", "--always"],
                check=True,
                capture_output=True,
                text=True,
            )
            return (result.stdout or "").strip()
        except (OSError, subprocess.CalledProcessError):
            return self._git_revision(sdk_dir)

    def _write_meta(self, **extra: Any) -> dict[str, Any]:
        sdk_dir = config.PICO_SDK_DIR
        installed = os.path.isdir(os.path.join(sdk_dir, ".git"))
        meta = {
            "installed": installed,
            "path": sdk_dir,
            "revision": self._git_revision(sdk_dir) if installed else "",
            "version": self._git_describe(sdk_dir) if installed else "",
            "updated_at": datetime.now(timezone.utc)
            .replace(microsecond=0)
            .isoformat(),
            "toolchain_ok": self._toolchain_ok(),
        }
        meta.update(extra)
        os.makedirs(os.path.dirname(config.PICO_SDK_META), exist_ok=True)
        with open(config.PICO_SDK_META, "w", encoding="utf-8") as handle:
            json.dump(meta, handle, indent=4, ensure_ascii=False, sort_keys=True)
            handle.write("\n")
        return meta

    def _load_meta(self) -> dict[str, Any]:
        if not os.path.isfile(config.PICO_SDK_META):
            installed = os.path.isdir(os.path.join(config.PICO_SDK_DIR, ".git"))
            data = {
                "installed": installed,
                "path": config.PICO_SDK_DIR,
                "revision": self._git_revision(config.PICO_SDK_DIR) if installed else "",
                "version": self._git_describe(config.PICO_SDK_DIR) if installed else "",
                "updated_at": None,
                "toolchain_ok": self._toolchain_ok(),
            }
        else:
            try:
                with open(config.PICO_SDK_META, "r", encoding="utf-8") as handle:
                    data = json.load(handle)
            except (OSError, json.JSONDecodeError):
                data = {}
            if not isinstance(data, dict):
                data = {}
            data.setdefault("path", config.PICO_SDK_DIR)
            data["toolchain_ok"] = self._toolchain_ok()
            data["installed"] = bool(
                data.get("installed")
                or os.path.isdir(os.path.join(config.PICO_SDK_DIR, ".git"))
            )
        data.update(self._disk_status())
        return data

    def _ensure_toolchain(self, *, emit_steps: bool = False, step_index: int = 1, step_total: int = 4) -> None:
        """
        Ensure cmake + arm-none-eabi-gcc are on PATH (apt install if needed).

        Args:
            emit_steps: print step markers / headers for UI progress
            step_index: 1-based step index when emit_steps
            step_total: total steps when emit_steps
        """
        label = self.INSTALL_STEPS[0][1]
        if emit_steps:
            self._emit_step(step_index, step_total, "toolchain", label)
        if self._toolchain_ok():
            self._emit(
                "Toolchain already present "
                "(cmake, arm-none-eabi-gcc, newlib) — skipping apt."
            )
            return
        if shutil.which("arm-none-eabi-gcc") and not self._arm_lib_ok("libc.a"):
            self._emit(
                "Toolchain incomplete: arm-none-eabi-gcc is installed but newlib "
                "is missing (linker cannot find -lc/-lg). Installing apt packages…"
            )
        packages = " ".join(config.PICO_TOOLCHAIN_PACKAGES)
        self._emit("Installing Pico toolchain packages via apt: %s" % packages)
        self._emit("(This step alone can take several minutes on a Raspberry Pi.)")
        # No -qq: stream apt download/install lines to the developer console.
        cmd = (
            "export DEBIAN_FRONTEND=noninteractive; "
            "apt-get update && apt-get install -y %s" % packages
        )
        self._run_streamed(cmd, "Failed to install toolchain packages", shell=True)
        if not self._toolchain_ok():
            raise PicoError(
                "Toolchain still incomplete after apt install "
                "(need cmake, arm-none-eabi-gcc, and newlib libc/libg)"
            )
        self._emit("Toolchain install complete.")

    def sdk_info(self) -> dict[str, Any]:
        """Return SDK installation metadata."""
        return self._load_meta()

    @staticmethod
    def _require_version(version: str) -> str:
        """Caller-chosen git tag/branch/ref (CLI does not pick a default)."""
        ref = (version or "").strip()
        if not ref:
            raise PicoError(
                "Pico SDK version/ref is required "
                '(e.g. cleep-cli pico sdk install --version 2.1.1)'
            )
        return ref

    def _fetch_ref(self, sdk_dir: str, version: str) -> None:
        """
        Shallow-fetch ``version`` (tag or branch) into FETCH_HEAD.

        Trusts the caller-provided ref; probes ``git fetch … tag`` quietly,
        then falls back to a plain ref fetch for branches.
        """
        self._emit("Fetching %s (quiet)…" % version)
        tag_cmd = [
            "git",
            "-C",
            sdk_dir,
            "fetch",
            "--depth",
            "1",
            "origin",
            "tag",
            version,
        ]
        tag_probe = subprocess.run(
            tag_cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        if tag_probe.returncode == 0:
            return
        self._emit("Not a tag — fetching as branch/ref %s…" % version)
        self._run_streamed(
            [
                "git",
                "-C",
                sdk_dir,
                "fetch",
                "--depth",
                "1",
                "origin",
                version,
            ],
            "SDK fetch failed",
        )

    def _checkout_fetch_head(self, sdk_dir: str) -> None:
        self._run_streamed(
            ["git", "-C", sdk_dir, "checkout", "--force", "--detach", "FETCH_HEAD"],
            "SDK checkout failed",
        )

    def sdk_install(self, version: str) -> dict[str, Any]:
        """Install toolchain packages + clone pico-sdk at ``version``."""
        version = self._require_version(version)
        total = len(self.INSTALL_STEPS)
        self._emit(
            "Pico SDK install started (ref %s — often 10+ minutes on first run — "
            "apt toolchain + git clone + submodules)." % version
        )
        self._ensure_disk_space()
        self._ensure_toolchain(emit_steps=True, step_index=1, step_total=total)

        sdk_dir = config.PICO_SDK_DIR
        if os.path.isdir(os.path.join(sdk_dir, ".git")):
            self._emit(
                "Pico SDK already installed at %s — switching to update (%s)."
                % (sdk_dir, version)
            )
            return self.sdk_update(version)

        os.makedirs(os.path.dirname(sdk_dir), exist_ok=True)
        if os.path.exists(sdk_dir):
            shutil.rmtree(sdk_dir)

        self._emit_step(2, total, "clone", self.INSTALL_STEPS[1][1])
        # No --progress: percent spam floods the developer RPC bus.
        # --branch accepts tags and branch names.
        self._emit(
            "Cloning %s @ %s into %s (quiet — can take several minutes)…"
            % (config.PICO_SDK_REPO, version, sdk_dir)
        )
        self._run_streamed(
            [
                "git",
                "clone",
                "--depth",
                "1",
                "--branch",
                version,
                config.PICO_SDK_REPO,
                sdk_dir,
            ],
            "git clone failed",
        )

        self._emit_step(3, total, "submodules", self.INSTALL_STEPS[2][1])
        # No --progress: submodule file spam freezes the developer UI console.
        self._emit("Initializing submodules (quiet — can take several minutes)…")
        self._run_streamed(
            [
                "git",
                "-C",
                sdk_dir,
                "submodule",
                "update",
                "--init",
            ],
            "git submodule update failed",
        )

        self._emit_step(4, total, "finalize", self.INSTALL_STEPS[3][1])
        meta = self._write_meta(requested_version=version)
        self._emit(
            "Pico SDK installed (%s / %s) [requested %s]"
            % (meta.get("version"), meta.get("revision"), version)
        )
        self._emit(
            "%s%s/%s:done:Install complete"
            % (self.STEP_MARKER_PREFIX, total, total)
        )
        return meta

    def sdk_update(self, version: str) -> dict[str, Any]:
        """Checkout pico-sdk ``version`` and refresh submodules."""
        version = self._require_version(version)
        total = len(self.UPDATE_STEPS)
        self._emit("Pico SDK update started (ref %s)." % version)
        self._ensure_toolchain(emit_steps=True, step_index=1, step_total=total)

        sdk_dir = config.PICO_SDK_DIR
        if not os.path.isdir(os.path.join(sdk_dir, ".git")):
            return self.sdk_install(version)

        self._emit_step(2, total, "fetch", self.UPDATE_STEPS[1][1])
        self._fetch_ref(sdk_dir, version)
        self._emit_step(3, total, "checkout", self.UPDATE_STEPS[2][1])
        self._checkout_fetch_head(sdk_dir)

        self._emit_step(4, total, "submodules", self.UPDATE_STEPS[3][1])
        self._emit("Updating submodules (quiet — can take several minutes)…")
        self._run_streamed(
            [
                "git",
                "-C",
                sdk_dir,
                "submodule",
                "update",
                "--init",
                "--recursive",
            ],
            "SDK submodule update failed",
        )

        meta = self._write_meta(requested_version=version)
        self._emit(
            "Pico SDK updated (%s / %s) [requested %s]"
            % (meta.get("version"), meta.get("revision"), version)
        )
        self._emit(
            "%s%s/%s:done:Update complete"
            % (self.STEP_MARKER_PREFIX, total, total)
        )
        return meta

    def sdk_uninstall(self) -> dict[str, Any]:
        """Remove SDK tree and meta (keeps apt toolchain packages)."""
        sdk_dir = config.PICO_SDK_DIR
        if os.path.isdir(sdk_dir):
            shutil.rmtree(sdk_dir)
            self._emit("Removed %s" % sdk_dir)
        if os.path.isfile(config.PICO_SDK_META):
            os.remove(config.PICO_SDK_META)
        return {
            "installed": False,
            "path": sdk_dir,
            "revision": "",
            "version": "",
            "updated_at": None,
            "toolchain_ok": self._toolchain_ok(),
        }

    # --------------------------------------------------------------- build

    def _module_firmwares_dir(self, module_name: str) -> str:
        module_src = os.path.join(config.MODULES_SRC, module_name)
        if not os.path.isdir(module_src):
            raise PicoError('Module "%s" does not exist in %s' % (module_name, config.MODULES_SRC))
        return os.path.join(module_src, "firmwares")

    def status(self, module_name: str) -> dict[str, Any]:
        """UF2 readiness for all firmwares of a module."""
        from cleep.libs.internals.firmware_manifest import firmwares_uf2_readiness

        firmwares_dir = self._module_firmwares_dir(module_name)
        if not os.path.isdir(firmwares_dir):
            return {
                "module": module_name,
                "uf2_ready": True,
                "uf2_blocking": [],
                "items": [],
                "count": 0,
                "sdk": self.sdk_info(),
            }
        ready = firmwares_uf2_readiness(firmwares_dir)
        ready["module"] = module_name
        ready["sdk"] = self.sdk_info()
        return ready

    def _find_built_uf2(self, cmake_build_dir: str) -> str | None:
        candidates = []
        for root, _dirs, files in os.walk(cmake_build_dir):
            for filename in files:
                if filename.lower().endswith(".uf2"):
                    candidates.append(os.path.join(root, filename))
        if not candidates:
            return None
        candidates.sort(key=lambda path: os.path.getmtime(path), reverse=True)
        return candidates[0]

    def build_firmware(self, module_name: str, slug: str | None = None) -> dict[str, Any]:
        """
        Compile UF2 firmwares for a module (all uf2 kinds, or one slug).
        """
        from cleep.libs.internals.firmware_manifest import (
            KIND_UF2,
            FirmwareManifestError,
            build_dir_path,
            payload_uf2_path,
            pico_board_for_targets,
            scan_firmware_sources,
            write_build_stamp,
        )

        sdk = self.sdk_info()
        if not sdk.get("installed"):
            raise PicoError("Pico SDK is not installed — run: cleep-cli pico sdk install")
        if not sdk.get("toolchain_ok"):
            raise PicoError(
                "Pico toolchain missing — run: cleep-cli pico sdk install"
            )

        firmwares_dir = self._module_firmwares_dir(module_name)
        if not os.path.isdir(firmwares_dir):
            raise PicoError('No firmwares/ directory for module "%s"' % module_name)

        try:
            sources = scan_firmware_sources(firmwares_dir)
        except FirmwareManifestError as error:
            raise PicoError(str(error)) from error

        if slug:
            sources = [item for item in sources if item["slug"] == slug]
            if not sources:
                raise PicoError(
                    'Firmware slug "%s" not found under firmwares/' % slug
                )

        uf2_sources = [item for item in sources if item["data"]["kind"] == KIND_UF2]
        if not uf2_sources:
            raise PicoError("No uf2 firmwares to build")

        env = os.environ.copy()
        env["PICO_SDK_PATH"] = config.PICO_SDK_DIR
        sdk_import = os.path.join(
            config.PICO_SDK_DIR, "external", "pico_sdk_import.cmake"
        )
        if not os.path.isfile(sdk_import):
            raise PicoError("Missing pico_sdk_import.cmake at %s" % sdk_import)

        built = []
        for source in uf2_sources:
            source_dir = source["source_dir"]
            data = source["data"]
            board = pico_board_for_targets(data["targets"])
            if len(data["targets"]) > 1:
                self.logger.warning(
                    'Firmware "%s" has multiple targets %s — using PICO_BOARD=%s '
                    "(prefer one folder per board)",
                    source["slug"],
                    data["targets"],
                    board,
                )

            build_root = build_dir_path(source_dir)
            cmake_dir = os.path.join(build_root, "cmake")
            wanted_env = self._build_cmake_env(board=board, sdk=sdk)
            saved_env = self._load_cmake_env(build_root)
            need_clean = not self._cmake_env_matches(saved_env, wanted_env)
            if need_clean and os.path.isdir(cmake_dir):
                self.logger.info(
                    'Firmware "%s": cmake env changed — wiping build cache',
                    source["slug"],
                )
                shutil.rmtree(cmake_dir)
            os.makedirs(cmake_dir, exist_ok=True)

            self.logger.info(
                'Building firmware "%s" (board=%s, version=%s%s)',
                source["slug"],
                board,
                data["version"],
                ", incremental" if not need_clean else ", clean",
            )
            configure = [
                "cmake",
                "-S",
                source_dir,
                "-B",
                cmake_dir,
                "-DPICO_SDK_PATH=%s" % config.PICO_SDK_DIR,
                "-DPICO_BOARD=%s" % board,
            ]
            self._run_streamed(configure, cwd=source_dir, env=env)
            self._run_streamed(
                ["cmake", "--build", cmake_dir, "--parallel"],
                cwd=source_dir,
                env=env,
            )
            self._write_cmake_env(build_root, wanted_env)

            uf2_path = self._find_built_uf2(cmake_dir)
            if not uf2_path:
                raise PicoError(
                    'No .uf2 produced for "%s" — ensure CMakeLists.txt calls '
                    "pico_add_extra_outputs(...)" % source["slug"]
                )

            dest = payload_uf2_path(source_dir)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(uf2_path, dest)
            stamp = write_build_stamp(
                source_dir,
                version=data["version"],
                sdk_revision=sdk.get("revision") or "",
            )
            self.logger.info('UF2 ready: %s', dest)
            built.append(
                {
                    "slug": source["slug"],
                    "board": board,
                    "version": data["version"],
                    "payload": dest,
                    "stamp": stamp,
                }
            )

        return {
            "module": module_name,
            "built": built,
            "count": len(built),
            "sdk": self.sdk_info(),
        }
