#!/usr/bin/env python
# -*- coding: utf-8 -*-

import os
from pathlib import Path
from unittest.mock import patch

from cleepcli.test import Test


def test_modtests_pythonpath_puts_sitecustomize_first():
    t = Test()
    root = "/tmp/fake-app"
    path = t._Test__modtests_pythonpath(root)
    site, module = path.split(":", 1)
    assert module == root
    assert site.endswith("modtests_site")
    assert os.path.isfile(os.path.join(site, "sitecustomize.py"))


def test_coverage_cmd_uses_gevent_concurrency_and_site():
    t = Test()
    root = "/tmp/fake-app"
    cmd = t._Test__get_tests_cmd_with_coverage(root, "/tmp/fake.cov")
    assert "--concurrency=gevent" in cmd
    assert "--concurrency=thread" not in cmd
    assert "modtests_site" in cmd
    assert "PYTHONFAULTHANDLER=1" in cmd
    assert "PYTHONUNBUFFERED=1" in cmd
    assert "pytest -v" in cmd


def test_functional_cmd_is_verbose_and_unbuffered():
    t = Test()
    cmd = t._Test__get_functional_tests_cmd("/tmp/fake-app")
    assert "pytest -v" in cmd
    assert "PYTHONUNBUFFERED=1" in cmd
    assert "CLEEP_FUNCTIONAL_TESTS=1" in cmd
    assert "PYTHONWARNINGS=ignore::DeprecationWarning" in cmd


def test_pattern_cmds_silence_deprecation_warnings():
    t = Test()
    root = "/tmp/fake-app"
    unit = t._Test__get_tests_cmd_with_pattern(root, "test_foo", functional=False)
    functional = t._Test__get_tests_cmd_with_pattern(root, "test_foo", functional=True)
    assert "PYTHONWARNINGS=ignore::DeprecationWarning" in unit
    assert "PYTHONWARNINGS=ignore::DeprecationWarning" in functional
    assert "CLEEP_FUNCTIONAL_TESTS=1" in functional


def test_timeout_user_message_is_non_technical():
    msg = Test.MODTESTS_TIMEOUT_USER_MESSAGE.lower()
    assert "15 minutes" in msg
    assert "traceback" not in msg
    assert "faulthandler" not in msg
    assert "coverage" not in msg
    assert "gevent" not in msg


def test_modtests_timeout_is_fifteen_minutes():
    assert Test.MODTESTS_TIMEOUT == 15 * 60


def test_sitecustomize_patches_gevent_and_faulthandler_stderr():
    site = Path(__file__).resolve().parents[1] / "cleepcli" / "modtests_site" / "sitecustomize.py"
    text = site.read_text(encoding="utf-8")
    assert "monkey.patch_all()" in text
    assert "faulthandler.enable" in text
    assert "file=sys.stderr" in text
    assert "SIGUSR1" in text


def test_module_tests_full_run_passes_modtests_timeout():
    t = Test()
    captured = {}

    class FakeEndless:
        def __init__(self, cmd, on_line, on_end, timeout=None):
            captured["timeout"] = timeout
            self.killed = False

        def start(self):
            t._Test__endless_command_running = False
            t._Test__endless_command_return_code = 0

    with (
        patch("os.path.exists", return_value=True),
        patch.object(t, "_Test__get_module_version", return_value="1.0.0"),
        patch.object(t, "_Test__get_coverage_file", return_value="/tmp/.coverage"),
        patch.object(t, "_Test__get_module_root_path", return_value="/tmp/demo"),
        patch.object(t, "_Test__get_tests_cmd_with_coverage", return_value="true"),
        patch.object(t, "_Test__install_core_test_helpers", return_value=True),
        patch.object(t, "_Test__install_tests_requirements", return_value=True),
        patch("cleepcli.test.EndlessConsole", FakeEndless),
        patch("time.sleep", return_value=None),
    ):
        assert t.module_tests("demo") is True
    assert captured["timeout"] == Test.MODTESTS_TIMEOUT


def test_module_tests_pattern_and_functional_have_no_timeout():
    t = Test()
    for kwargs in ({"pattern": "test_foo"}, {"functional": True}):
        captured = {}

        class FakeEndless:
            def __init__(self, cmd, on_line, on_end, timeout=None):
                captured["timeout"] = timeout
                self.killed = False

            def start(self):
                t._Test__endless_command_running = False
                t._Test__endless_command_return_code = 0 if not kwargs.get("functional") else 5

        with (
            patch("os.path.exists", return_value=True),
            patch.object(t, "_Test__get_module_version", return_value="1.0.0"),
            patch.object(t, "_Test__get_coverage_file", return_value="/tmp/.coverage"),
            patch.object(t, "_Test__get_module_root_path", return_value="/tmp/demo"),
            patch.object(t, "_Test__get_tests_cmd_with_pattern", return_value="true"),
            patch.object(t, "_Test__get_functional_tests_cmd", return_value="true"),
            patch.object(t, "_Test__install_core_test_helpers", return_value=True),
            patch.object(t, "_Test__install_tests_requirements", return_value=True),
            patch("cleepcli.test.EndlessConsole", FakeEndless),
            patch("time.sleep", return_value=None),
        ):
            assert t.module_tests("demo", **kwargs) is True
        assert captured["timeout"] is None, kwargs
