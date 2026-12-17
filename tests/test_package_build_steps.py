#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Guards for CLEEP_BUILD_STEP markers and package purge in Package.build_module."""

from __future__ import annotations

import sys
from unittest import mock

sys.modules.setdefault("github", mock.MagicMock())
sys.modules.setdefault("github.GithubException", mock.MagicMock())
sys.modules.setdefault("semver", mock.MagicMock())

from cleepcli.package import Package  # noqa: E402


def test_emit_step_format(capsys):
    pkg = Package()
    pkg._emit_step(3, 12, "pylint", "Check code quality")
    out = capsys.readouterr().out
    assert "CLEEP_BUILD_STEP:3/12:pylint:Check code quality\n" in out
    assert "=== [3/12] Check code quality ===\n" in out


def test_purge_module_packages_removes_only_matching_module(tmp_path):
    pkg = Package()
    keep_other = tmp_path / "cleepapp_other_v1.0.0.zip"
    keep_other.write_bytes(b"x")
    old_a = tmp_path / "cleepapp_demo_v1.0.0.zip"
    old_b = tmp_path / "cleepapp_demo_v1.0.1.zip"
    old_a.write_bytes(b"a")
    old_b.write_bytes(b"b")

    removed = pkg.purge_module_packages("demo", directory=str(tmp_path))

    assert sorted(removed) == [str(old_a), str(old_b)]
    assert not old_a.exists()
    assert not old_b.exists()
    assert keep_other.exists()


def test_build_module_purges_by_default(capsys):
    pkg = Package()
    check = mock.MagicMock()
    check.check_backend.return_value = {
        "errors": [],
        "metadata": {"version": "1.0.0", "name": "demo"},
        "files": {
            "module": {"fullpath": "/tmp/demo.py", "path": "demo/demo.py"},
            "events": [],
            "formatters": [],
            "drivers": [],
            "misc": [],
        },
    }
    for name in (
        "check_frontend",
        "check_scripts",
        "check_bin",
        "check_asset",
        "check_firmwares",
        "check_tests",
    ):
        getattr(check, name).return_value = {"errors": [], "files": [], "icon": "home"}
    check.check_frontend.return_value = {"errors": [], "files": [], "icon": "home"}
    check.check_changelog.return_value = {
        "version": "1.0.0",
        "unreleased": False,
        "changelog": "## [1.0.0]\n",
    }
    check.check_code_quality.return_value = {"errors": [], "score": 9.0}
    check.check_module_documentation.return_value = {"error": False, "data": {}}
    docs = mock.MagicMock()
    docs.check_module_breaking_changes.return_value = {"errors": []}

    with (
        mock.patch.object(pkg, "purge_module_packages") as purge,
        mock.patch("cleepcli.package.Check", return_value=check),
        mock.patch("cleepcli.package.Docs", return_value=docs),
        mock.patch("cleepcli.package.NamedTemporaryFile") as ntf,
        mock.patch("cleepcli.package.ZipFile"),
        mock.patch("cleepcli.package.os.rename"),
        mock.patch("cleepcli.package.os.path.exists", return_value=True),
        mock.patch("cleepcli.package.os.remove"),
        mock.patch.object(Package, "_Package__compute_sha256", return_value="abc"),
    ):
        module_json = mock.MagicMock()
        module_json.name = "/tmp/module.json"
        archive_file = mock.MagicMock()
        archive_file.name = "/tmp/archive.zip"
        ntf.side_effect = [module_json, archive_file]
        pkg.build_module("demo", ci=False)

    purge.assert_called_once_with("demo")


def test_build_module_skips_purge_when_disabled(capsys):
    pkg = Package()
    check = mock.MagicMock()
    check.check_backend.return_value = {
        "errors": [],
        "metadata": {"version": "1.0.0", "name": "demo"},
        "files": {
            "module": {"fullpath": "/tmp/demo.py", "path": "demo/demo.py"},
            "events": [],
            "formatters": [],
            "drivers": [],
            "misc": [],
        },
    }
    for name in (
        "check_frontend",
        "check_scripts",
        "check_bin",
        "check_asset",
        "check_firmwares",
        "check_tests",
    ):
        getattr(check, name).return_value = {"errors": [], "files": [], "icon": "home"}
    check.check_frontend.return_value = {"errors": [], "files": [], "icon": "home"}
    check.check_changelog.return_value = {
        "version": "1.0.0",
        "unreleased": False,
        "changelog": "## [1.0.0]\n",
    }
    check.check_code_quality.return_value = {"errors": [], "score": 9.0}
    check.check_module_documentation.return_value = {"error": False, "data": {}}
    docs = mock.MagicMock()
    docs.check_module_breaking_changes.return_value = {"errors": []}

    with (
        mock.patch.object(pkg, "purge_module_packages") as purge,
        mock.patch("cleepcli.package.Check", return_value=check),
        mock.patch("cleepcli.package.Docs", return_value=docs),
        mock.patch("cleepcli.package.NamedTemporaryFile") as ntf,
        mock.patch("cleepcli.package.ZipFile"),
        mock.patch("cleepcli.package.os.rename"),
        mock.patch("cleepcli.package.os.path.exists", return_value=True),
        mock.patch("cleepcli.package.os.remove"),
        mock.patch.object(Package, "_Package__compute_sha256", return_value="abc"),
    ):
        module_json = mock.MagicMock()
        module_json.name = "/tmp/module.json"
        archive_file = mock.MagicMock()
        archive_file.name = "/tmp/archive.zip"
        ntf.side_effect = [module_json, archive_file]
        pkg.build_module("demo", ci=False, purge_packages=False)

    purge.assert_not_called()


def test_build_module_emits_steps_and_done(capsys):
    pkg = Package()
    check = mock.MagicMock()
    check.check_backend.return_value = {
        "errors": [],
        "metadata": {"version": "1.0.0", "name": "demo"},
        "files": {
            "module": {"fullpath": "/tmp/demo.py", "path": "demo/demo.py"},
            "events": [],
            "formatters": [],
            "drivers": [],
            "misc": [],
        },
    }
    for name in (
        "check_frontend",
        "check_scripts",
        "check_bin",
        "check_asset",
        "check_firmwares",
        "check_tests",
    ):
        getattr(check, name).return_value = {"errors": [], "files": [], "icon": "home"}
    check.check_frontend.return_value = {"errors": [], "files": [], "icon": "home"}
    check.check_changelog.return_value = {
        "version": "1.0.0",
        "unreleased": False,
        "changelog": "## [1.0.0]\n",
    }
    check.check_code_quality.return_value = {"errors": [], "score": 9.0}
    check.check_module_documentation.return_value = {"error": False, "data": {}}

    docs = mock.MagicMock()
    docs.check_module_breaking_changes.return_value = {"errors": []}

    with (
        mock.patch.object(pkg, "purge_module_packages"),
        mock.patch("cleepcli.package.Check", return_value=check),
        mock.patch("cleepcli.package.Docs", return_value=docs),
        mock.patch("cleepcli.package.NamedTemporaryFile") as ntf,
        mock.patch("cleepcli.package.ZipFile"),
        mock.patch("cleepcli.package.os.rename"),
        mock.patch("cleepcli.package.os.path.exists", return_value=True),
        mock.patch("cleepcli.package.os.remove"),
        mock.patch.object(Package, "_Package__compute_sha256", return_value="abc"),
    ):
        module_json = mock.MagicMock()
        module_json.name = "/tmp/module.json"
        archive_file = mock.MagicMock()
        archive_file.name = "/tmp/archive.zip"
        ntf.side_effect = [module_json, archive_file]

        result = pkg.build_module("demo", ci=False)

    out = capsys.readouterr().out
    assert "CLEEP_BUILD_STEP:1/12:backend:Check backend" in out
    assert "CLEEP_BUILD_STEP:9/12:pylint:Check code quality" in out
    assert "CLEEP_BUILD_STEP:12/12:package:Build package" in out
    assert "CLEEP_BUILD_STEP:12/12:done:Build complete" in out
    assert "run_tests" not in out
    assert result["sha256"] == "abc"
    assert result["quality"] == 9.0
