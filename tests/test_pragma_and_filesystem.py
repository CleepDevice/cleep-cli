#!/usr/bin/env python
# -*- coding: utf-8 -*-

import os
import shutil
import tempfile
from unittest.mock import MagicMock, patch

import pytest

from cleepcli import config
from cleepcli.check import Check
from cleepcli.filesystem_check import scan_backend, scan_file
from cleepcli.test import Test, pragma_budget_for_line_count


@pytest.fixture
def check():
    with patch("cleepcli.check.Tools.get_cleep_url", return_value="https://127.0.0.1"):
        return Check()


def test_pragma_budget_for_line_count():
    assert pragma_budget_for_line_count(1) == 1
    assert pragma_budget_for_line_count(149) == 1
    assert pragma_budget_for_line_count(150) == 1
    assert pragma_budget_for_line_count(151) == 1
    assert pragma_budget_for_line_count(300) == 2


def test_check_pragma_budget_rejects_excess(check):
    modules_src = tempfile.mkdtemp()
    modules_dst = tempfile.mkdtemp()
    module_name = "demopragma"
    try:
        backend = os.path.join(modules_src, module_name, "backend")
        os.makedirs(backend)
        os.makedirs(os.path.join(modules_dst, module_name))
        with open(os.path.join(backend, "demo.py"), "w", encoding="utf-8") as handle:
            handle.write("a = 1\n" * 8)
            handle.write("b = 1  # pragma: no cover\n")
            handle.write("c = 1  # pragma: no cover\n")

        with (
            patch.object(config, "MODULES_SRC", modules_src),
            patch.object(config, "MODULES_DST", modules_dst),
        ):
            result = check.check_pragma_budget(module_name)

        assert len(result["errors"]) == 1
        assert "backend/demo.py" in result["errors"][0]
        assert "found 2" in result["errors"][0]
        assert "max allowed is 1" in result["errors"][0]
    finally:
        shutil.rmtree(modules_src, ignore_errors=True)
        shutil.rmtree(modules_dst, ignore_errors=True)


def test_check_pragma_budget_allows_one(check):
    modules_src = tempfile.mkdtemp()
    modules_dst = tempfile.mkdtemp()
    module_name = "okpragma"
    try:
        backend = os.path.join(modules_src, module_name, "backend")
        os.makedirs(backend)
        os.makedirs(os.path.join(modules_dst, module_name))
        with open(os.path.join(backend, "demo.py"), "w", encoding="utf-8") as handle:
            handle.write("a = 1\n" * 10)
            handle.write("b = 1  # pragma: no cover\n")

        with (
            patch.object(config, "MODULES_SRC", modules_src),
            patch.object(config, "MODULES_DST", modules_dst),
        ):
            result = check.check_pragma_budget(module_name)
        assert result["errors"] == []
        assert result["files"][0]["pragma_count"] == 1
    finally:
        shutil.rmtree(modules_src, ignore_errors=True)
        shutil.rmtree(modules_dst, ignore_errors=True)


def test_scan_file_detects_open_write():
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as handle:
        handle.write('def save():\n    open("/tmp/x", "w").write("x")\n')
        path = handle.name
    try:
        hits = scan_file(path)
        assert len(hits) == 1
        assert "open()" in hits[0][2]
    finally:
        os.unlink(path)


def test_scan_file_allows_cleep_filesystem_and_noqa():
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as handle:
        handle.write(
            "def save(self):\n"
            '    self.cleep_filesystem.write_data("a", "b")\n'
            '    open("/tmp/x", "w")  # noqa: unmanaged-fs\n'
        )
        path = handle.name
    try:
        assert scan_file(path) == []
    finally:
        os.unlink(path)


def test_check_unmanaged_filesystem_reports_hits(check):
    modules_src = tempfile.mkdtemp()
    modules_dst = tempfile.mkdtemp()
    module_name = "demofs"
    try:
        backend = os.path.join(modules_src, module_name, "backend")
        os.makedirs(backend)
        os.makedirs(os.path.join(modules_dst, module_name))
        with open(os.path.join(backend, "demo.py"), "w", encoding="utf-8") as handle:
            handle.write('def wipe():\n    import os\n    os.remove("/tmp/x")\n')

        with (
            patch.object(config, "MODULES_SRC", modules_src),
            patch.object(config, "MODULES_DST", modules_dst),
        ):
            result = check.check_unmanaged_filesystem(module_name)
        assert not result["skipped"]
        assert len(result["errors"]) == 1
        assert "os.remove" in result["errors"][0]
        assert "noqa: unmanaged-fs" in result["errors"][0]
    finally:
        shutil.rmtree(modules_src, ignore_errors=True)
        shutil.rmtree(modules_dst, ignore_errors=True)


def test_check_unmanaged_filesystem_skips_core(check):
    result = check.check_unmanaged_filesystem("system")
    assert result["skipped"] is True
    assert result["errors"] == []


def test_core_test_helper_specs_from_requirements_test(tmp_path, monkeypatch):
    core = tmp_path / "cleep"
    core.mkdir()
    (core / "requirements.txt").write_text("requests==2.32.5\n", encoding="utf-8")
    (core / "requirements-test.txt").write_text(
        "-r requirements.txt\n" "boddle==0.2.9\n" "responses==0.26.3\n" "coverage==7.10.7\n" "pytest>=8.3,<9\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(config, "CORE_SRC", str(core))
    specs = Test()._Test__core_test_helper_specs()
    assert specs == ["boddle==0.2.9", "responses==0.26.3"]


def test_core_test_helper_specs_fallback_without_core_tree(monkeypatch):
    monkeypatch.setattr(config, "CORE_SRC", "/no/such/cleep-core")
    specs = Test()._Test__core_test_helper_specs()
    assert specs == list(Test.CORE_TEST_HELPERS_FALLBACK)


def test_ci_can_call_install_core_test_helpers(monkeypatch):
    """cimodinstall calls this from class Ci; a private __name would be mangled."""
    from cleepcli.ci import Ci

    class Probe(Ci):
        def call_helpers(self):
            return Test().install_core_test_helpers()

    fake = MagicMock(return_value={"returncode": 0, "killed": False, "stdout": [], "stderr": []})
    monkeypatch.setattr(
        Test,
        "_Test__core_test_helper_specs",
        lambda self: ["boddle==0.2.9"],
    )
    with patch("cleepcli.test.Console") as console_cls:
        console_cls.return_value.command = fake
        assert Probe().call_helpers() is True


def test_install_core_test_helpers_runs_pip(monkeypatch):
    t = Test()
    fake = MagicMock(return_value={"returncode": 0, "killed": False, "stdout": [], "stderr": []})
    monkeypatch.setattr(t, "_Test__core_test_helper_specs", lambda: ["boddle==0.2.9", "responses==0.26.3"])
    with patch("cleepcli.test.Console") as console_cls:
        console_cls.return_value.command = fake
        assert t.install_core_test_helpers() is True
        cmd = fake.call_args[0][0]
        assert "boddle==0.2.9" in cmd
        assert "responses==0.26.3" in cmd


def test_install_tests_requirements_skips_missing_file():
    t = Test()
    with patch("os.path.isfile", return_value=False):
        assert t._Test__install_tests_requirements("demo") is True


def test_install_tests_requirements_runs_pip():
    t = Test()
    fake = MagicMock(return_value={"returncode": 0, "killed": False, "stdout": [], "stderr": []})
    with (
        patch("os.path.isfile", return_value=True),
        patch("cleepcli.test.Console") as console_cls,
    ):
        console_cls.return_value.command = fake
        assert t._Test__install_tests_requirements("demo") is True
        fake.assert_called_once()
        assert "requirements.txt" in fake.call_args[0][0]


def test_install_tests_requirements_fails_on_pip_error():
    t = Test()
    with (
        patch("os.path.isfile", return_value=True),
        patch("cleepcli.test.Console") as console_cls,
    ):
        console_cls.return_value.command = MagicMock(
            return_value={"returncode": 1, "killed": False, "stdout": [], "stderr": ["boom"]}
        )
        assert t._Test__install_tests_requirements("demo") is False


def test_scan_backend_walks_py_files():
    backend = tempfile.mkdtemp()
    try:
        with open(os.path.join(backend, "a.py"), "w", encoding="utf-8") as handle:
            handle.write("x = 1\n")
        assert scan_backend(backend) == []
    finally:
        shutil.rmtree(backend, ignore_errors=True)
