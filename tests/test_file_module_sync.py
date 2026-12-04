#!/usr/bin/env python
# -*- coding: utf-8 -*-

import os
from unittest.mock import Mock, patch

from cleepcli import config
from cleepcli.file import File


def test_module_sync_includes_asset_bin_firmwares(tmp_path):
    module = "audio"
    root = tmp_path / "modules" / module
    for name in ("backend", "frontend", "scripts", "asset", "bin", "firmwares"):
        (root / name).mkdir(parents=True)
    (root / "asset" / "connected.wav").write_text("x")
    (root / "bin" / "tool").write_text("#!/bin/sh\n")
    (root / "firmwares" / "fw.zip").write_text("z")

    console = Mock()
    console.command.return_value = {
        "returncode": 0,
        "killed": False,
        "stdout": [],
        "stderr": [],
    }

    with patch.object(config, "MODULES_SRC", str(tmp_path / "modules")), patch.object(
        config, "MODULES_DST", str(tmp_path / "dst" / "modules")
    ), patch.object(
        config, "MODULES_HTML_DST", str(tmp_path / "dst" / "html")
    ), patch.object(
        config, "MODULES_SCRIPTS_DST", str(tmp_path / "dst" / "scripts")
    ), patch.object(
        config, "MODULES_ASSET_DST", str(tmp_path / "dst" / "asset")
    ), patch.object(
        config, "MODULES_BIN_DST", str(tmp_path / "dst" / "bin")
    ), patch.object(
        config, "MODULES_FIRMWARE_DST", str(tmp_path / "dst" / "firmwares")
    ), patch("cleepcli.file.Console", return_value=console):
        assert File().module_sync(module) is True

    cmd = console.command.call_args[0][0]
    assert "asset/" in cmd
    assert os.path.join(str(tmp_path / "dst" / "asset"), module) in cmd
    assert "bin/" in cmd
    assert os.path.join(str(tmp_path / "dst" / "bin"), module) in cmd
    assert "firmwares/" in cmd
    assert os.path.join(str(tmp_path / "dst" / "firmwares"), module) in cmd
