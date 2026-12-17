#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
JSON stdout contract as consumed by the developer app.

Developer runs ``Console().command(...)`` then:
- checks: ``json.loads("".join(lines starting with { or [))``
- build: ``json.loads(stdout[0])``

Machine payloads must be on stdout; human logs on stderr (basicConfig since 1.50.13).
"""

from __future__ import annotations

import json
import logging
import sys
from contextlib import ExitStack
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import ModuleType
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

_CLI_PATH = Path(__file__).resolve().parents[1] / "bin" / "cleep-cli"


def _load_cli_module():
    if not hasattr(logging, "TRACE"):
        level = logging.TRACE = logging.DEBUG - 5

        def log_logger(self, message, *args, **kwargs):
            if self.isEnabledFor(level):
                self._log(level, message, args, **kwargs)

        logging.getLoggerClass().trace = log_logger
        logging.addLevelName(level, "TRACE")

    name = "cleep_cli_bin_under_test"
    if name in sys.modules:
        return sys.modules[name]
    # bin/cleep-cli has no .py suffix — SourceFileLoader is required.
    mod = ModuleType(name)
    sys.modules[name] = mod
    SourceFileLoader(name, str(_CLI_PATH)).exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def cli_mod():
    return _load_cli_module()


@pytest.fixture
def runner():
    try:
        return CliRunner(mix_stderr=False)
    except TypeError:
        return CliRunner()


def _stdout_lines(result):
    out = getattr(result, "stdout", None)
    if out is None:
        out = result.output
    return [line for line in out.splitlines() if line.strip()]


def _stderr_lines(result):
    err = getattr(result, "stderr", None)
    if err is None:
        return []
    return [line for line in err.splitlines() if line.strip()]


def developer_parse_check_stdout(stdout_lines):
    """Mirror developer.Developer.__cli_check JSON extraction."""
    valid = [line for line in stdout_lines if line.startswith(("{", "["))]
    parsed = json.loads("".join(valid))
    assert isinstance(parsed, dict)
    return parsed


def developer_parse_build_stdout(stdout_lines):
    """Mirror developer.Developer.build_application JSON extraction."""
    assert stdout_lines, "developer expects stdout[0] for modbuild JSON"
    return json.loads(stdout_lines[0])


def _assert_no_json_object_on_stderr(stderr_lines):
    for line in stderr_lines:
        if not line.startswith("{"):
            continue
        try:
            json.loads(line)
        except json.JSONDecodeError:
            continue
        pytest.fail("JSON object found on stderr (must be stdout only): %r" % line[:200])


def _module_name_patch(cli_mod):
    return patch.object(
        cli_mod,
        "get_module_name",
        side_effect=lambda ctx, param, value: value or "demo",
    )


def _invoke(cli_mod, runner, argv, *patchers):
    with ExitStack() as stack:
        for p in patchers:
            stack.enter_context(p)
        return runner.invoke(cli_mod.cli, list(argv), catch_exceptions=False)


@pytest.mark.parametrize(
    "argv,patch_factory",
    [
        (
            ["modcheckbackend", "--module", "demo", "--json"],
            lambda m: patch.object(
                m,
                "Check",
                return_value=MagicMock(
                    check_backend=MagicMock(
                        return_value={
                            "errors": [],
                            "warnings": [],
                            "metadata": {},
                            "files": {},
                        }
                    )
                ),
            ),
        ),
        (
            ["modcheckfrontend", "--module", "demo", "--json"],
            lambda m: patch.object(
                m,
                "Check",
                return_value=MagicMock(
                    check_frontend=MagicMock(
                        return_value={
                            "errors": [],
                            "warnings": [],
                            "files": {},
                            "icon": "home",
                        }
                    )
                ),
            ),
        ),
        (
            ["modcheckscripts", "--module", "demo", "--json"],
            lambda m: patch.object(
                m,
                "Check",
                return_value=MagicMock(check_scripts=MagicMock(return_value={"errors": [], "warnings": [], "files": {}})),
            ),
        ),
        (
            ["modchecktests", "--module", "demo", "--json"],
            lambda m: patch.object(
                m,
                "Check",
                return_value=MagicMock(check_tests=MagicMock(return_value={"errors": [], "warnings": [], "files": {}})),
            ),
        ),
        (
            ["modcheckchangelog", "--module", "demo", "--json"],
            lambda m: patch.object(
                m,
                "Check",
                return_value=MagicMock(check_changelog=MagicMock(return_value={"changelog": "# x"})),
            ),
        ),
        (
            ["modcheckdoc", "--module", "demo", "--json"],
            lambda m: patch.object(
                m,
                "Check",
                return_value=MagicMock(
                    check_module_documentation=MagicMock(return_value={"error": False, "message": "", "data": {}})
                ),
            ),
        ),
        (
            ["modcheckbreakingchanges", "--module", "demo", "--json"],
            lambda m: patch.object(
                m,
                "Docs",
                return_value=MagicMock(
                    check_module_breaking_changes=MagicMock(
                        return_value={
                            "errors": [],
                            "warnings": [],
                            "breaking_changes": False,
                        }
                    )
                ),
            ),
        ),
        (
            ["modcheckcode", "--module", "demo", "--json"],
            lambda m: patch.object(
                m,
                "Check",
                return_value=MagicMock(check_code_quality=MagicMock(return_value={"errors": [], "warnings": [], "score": 9.1})),
            ),
        ),
        (
            ["modcheckpragma", "--module", "demo", "--json"],
            lambda m: patch.object(
                m,
                "Check",
                return_value=MagicMock(check_pragma_budget=MagicMock(return_value={"errors": [], "warnings": [], "files": []})),
            ),
        ),
        (
            ["modcheckfilesystem", "--module", "demo", "--json"],
            lambda m: patch.object(
                m,
                "Check",
                return_value=MagicMock(
                    check_unmanaged_filesystem=MagicMock(
                        return_value={"errors": [], "warnings": [], "skipped": False, "backend": "/tmp/backend"}
                    )
                ),
            ),
        ),
        (
            ["modtestscov", "--module", "demo", "--json"],
            lambda m: patch.object(
                m,
                "Test",
                return_value=MagicMock(module_tests_coverage=MagicMock(return_value={"score": 8.5, "files": []})),
            ),
        ),
        (
            ["coretestscov", "--json"],
            lambda m: patch.object(
                m,
                "Test",
                return_value=MagicMock(core_tests_coverage=MagicMock(return_value={"score": 7.0, "files": []})),
            ),
        ),
    ],
)
def test_json_commands_stdout_parseable_like_developer(cli_mod, runner, argv, patch_factory):
    result = _invoke(cli_mod, runner, argv, patch_factory(cli_mod), _module_name_patch(cli_mod))
    assert result.exit_code == 0, result.output

    stdout_lines = _stdout_lines(result)
    stderr_lines = _stderr_lines(result)
    parsed = developer_parse_check_stdout(stdout_lines)
    assert isinstance(parsed, dict)
    if getattr(runner, "mix_stderr", True) is False or hasattr(result, "stderr"):
        _assert_no_json_object_on_stderr(stderr_lines)


def test_watchsvc_status_on_stdout_not_stderr(cli_mod, runner):
    """developer __ensure_watch_service reads stdout; Cleep Console flags any stderr as error."""
    result = _invoke(
        cli_mod,
        runner,
        ["watchsvc", "status"],
        patch.object(
            cli_mod,
            "WatchService",
            return_value=MagicMock(status=MagicMock(return_value="active")),
        ),
    )
    assert result.exit_code == 0, result.output
    stdout_lines = _stdout_lines(result)
    assert "active" in stdout_lines
    if getattr(runner, "mix_stderr", True) is False or hasattr(result, "stderr"):
        assert "active" not in _stderr_lines(result)


def test_modbuild_stdout_parseable_like_developer(cli_mod, runner):

    build_payload = {
        "package": "/tmp/cleepapp_demo_v1.0.0.zip",
        "sha256": "abc",
        "quality": 9.5,
        "confidence": 0.0,
    }
    result = _invoke(
        cli_mod,
        runner,
        ["modbuild", "--module", "demo"],
        _module_name_patch(cli_mod),
        patch.object(
            cli_mod,
            "File",
            return_value=MagicMock(module_sync=MagicMock(return_value=True)),
        ),
        patch.object(
            cli_mod,
            "Package",
            return_value=MagicMock(build_module=MagicMock(return_value=build_payload)),
        ),
    )
    assert result.exit_code == 0, result.output

    stdout_lines = _stdout_lines(result)
    stderr_lines = _stderr_lines(result)
    parsed = developer_parse_build_stdout(stdout_lines)
    assert parsed["package"] == build_payload["package"]
    assert parsed["sha256"] == build_payload["sha256"]
    if getattr(runner, "mix_stderr", True) is False or hasattr(result, "stderr"):
        _assert_no_json_object_on_stderr(stderr_lines)


def test_source_guard_as_json_and_modbuild_use_stdout():
    """Fail if ``if as_json:`` / modbuild success still dump JSON via logging.info."""
    text = _CLI_PATH.read_text(encoding="utf-8")
    forbidden = []
    for chunk in text.split("if as_json:")[1:]:
        branch = chunk.split("else:")[0].split("except ")[0]
        for line in branch.splitlines():
            stripped = line.strip()
            if "logging.info" in stripped and "json.dumps" in stripped:
                forbidden.append(stripped)
    # modbuild: success path must write stdout, not logging.info(json.dumps(res))
    build_idx = text.find("res = p.build_module")
    assert build_idx != -1
    build_tail = text[build_idx : build_idx + 400]
    assert "sys.stdout.write(json.dumps(res)" in build_tail
    assert "logging.info(json.dumps(res))" not in build_tail
    assert not forbidden, "as_json branch still logs JSON:\n" + "\n".join(forbidden)


def test_source_guard_logging_goes_to_stderr():
    """Human logs must not share stdout with machine JSON (basicConfig stream)."""
    text = _CLI_PATH.read_text(encoding="utf-8")
    assert "stream=sys.stderr" in text
    assert text.count("stream=sys.stderr") >= 2


def test_modtestscov_threshold_failure_keeps_json_on_stdout(cli_mod, runner):
    """Threshold message on stderr; JSON still on stdout; exit 2 (coverage gate)."""
    result = _invoke(
        cli_mod,
        runner,
        ["modtestscov", "--module", "demo", "--json", "--threshold", "9"],
        _module_name_patch(cli_mod),
        patch.object(
            cli_mod,
            "Test",
            return_value=MagicMock(module_tests_coverage=MagicMock(return_value={"score": 8.0, "files": []})),
        ),
    )
    assert result.exit_code == 2
    parsed = developer_parse_check_stdout(_stdout_lines(result))
    assert parsed["score"] == 8.0
    stderr = "\n".join(_stderr_lines(result))
    assert "threshold" in stderr.lower() or "70" in stderr or "below" in stderr.lower()


def test_modtestscov_threshold_parses_human_report_text(cli_mod, runner):
    """Non-JSON ``modtestscov --threshold`` must parse TOTAL from the table (not res['score'] on a str)."""
    report = "\n".join(
        [
            "Name    Stmts   Miss  Cover",
            "-----------------------------",
            "backend/foo.py     10      0   100%",
            "TOTAL              10      0   100%",
        ]
    )
    result = _invoke(
        cli_mod,
        runner,
        ["modtestscov", "--module", "demo", "--threshold", "7"],
        _module_name_patch(cli_mod),
        patch.object(
            cli_mod,
            "Test",
            return_value=MagicMock(module_tests_coverage=MagicMock(return_value=report)),
        ),
    )
    assert result.exit_code == 0


def test_modtestscov_threshold_human_report_below_gate(cli_mod, runner):
    """Human report TOTAL below gate → exit 2 (same as JSON path)."""
    report = "\n".join(
        [
            "Name    Stmts   Miss  Cover",
            "-----------------------------",
            "backend/foo.py     10      5    50%",
            "TOTAL              10      5    50%",
        ]
    )
    result = _invoke(
        cli_mod,
        runner,
        ["modtestscov", "--module", "demo", "--threshold", "7"],
        _module_name_patch(cli_mod),
        patch.object(
            cli_mod,
            "Test",
            return_value=MagicMock(module_tests_coverage=MagicMock(return_value=report)),
        ),
    )
    assert result.exit_code == 2
