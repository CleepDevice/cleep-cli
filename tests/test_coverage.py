#!/usr/bin/env python
# -*- coding: utf-8 -*-

import os
import shutil
import tempfile
from unittest.mock import patch

from cleepcli import config
from cleepcli.test import Test, coverage_report_to_dict, is_file_coverage_valid

SAMPLE_COVERAGE = """Name                                    Stmts   Miss  Cover
-----------------------------------------------------------
/tmp/demo/backend/demo.py                  42      2    95%
/tmp/demo/backend/__init__.py               0      0   100%
-----------------------------------------------------------
TOTAL                                      42      2    95%
"""

# Relative paths as produced by `coverage report` with --source=backend
SAMPLE_COVERAGE_RELATIVE = """Name                 Stmts   Miss  Cover
----------------------------------------
backend/__init__.py      0      0   100%
backend/demo.py         42      2    95%
----------------------------------------
TOTAL                   42      2    95%
"""

# Regression: old ((?:/.*?)+\\.py) matched a "/developer.py" suffix inside a full path.
SAMPLE_COVERAGE_DEVELOPER_PATH = """Name                                                    Stmts   Miss  Cover
---------------------------------------------------------------------------
/opt/modules/developer/backend/developer.py                100      5    95%
/opt/modules/audio/backend/audio.py                         50      0   100%
---------------------------------------------------------------------------
TOTAL                                                      150      5    96%
"""


def test_coverage_report_to_dict_parses_files_and_score():
    result = coverage_report_to_dict(SAMPLE_COVERAGE)
    assert result["score"] == 9.5
    assert len(result["files"]) == 2
    by_file = {entry["file"]: entry for entry in result["files"]}
    assert by_file["/tmp/demo/backend/demo.py"]["statements"] == 42
    assert by_file["/tmp/demo/backend/demo.py"]["coverage"] == 95
    # Must keep the full path, not a "/demo.py" suffix match.
    assert "/demo.py" not in by_file


def test_coverage_report_to_dict_keeps_full_developer_path():
    result = coverage_report_to_dict(SAMPLE_COVERAGE_DEVELOPER_PATH)
    by_file = {entry["file"]: entry for entry in result["files"]}
    assert "/opt/modules/developer/backend/developer.py" in by_file
    assert "/opt/modules/audio/backend/audio.py" in by_file
    assert "/developer.py" not in by_file
    assert by_file["/opt/modules/developer/backend/developer.py"]["statements"] == 100


def test_coverage_report_to_dict_parses_relative_paths():
    result = coverage_report_to_dict(SAMPLE_COVERAGE_RELATIVE)
    assert result["score"] == 9.5
    by_file = {entry["file"]: entry for entry in result["files"]}
    assert by_file["backend/demo.py"]["statements"] == 42
    assert by_file["backend/__init__.py"]["coverage"] == 100


def test_is_file_coverage_valid_skips_init():
    assert is_file_coverage_valid({"file": "/tmp/demo/backend/__init__.py", "statements": 0, "coverage": 100})


def test_is_file_coverage_valid_rejects_fully_uncovered():
    assert not is_file_coverage_valid({"file": "/tmp/demo/backend/empty.py", "statements": 0, "coverage": 100})


def test_is_file_coverage_valid_rejects_too_many_pragmas():
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as handle:
        # 10 lines => max_pragma = 1; two pragmas must fail
        handle.write("a = 1\n" * 8)
        handle.write("b = 1  # pragma: no cover\n")
        handle.write("c = 1  # pragma: no cover\n")
        path = handle.name
    try:
        assert not is_file_coverage_valid({"file": path, "statements": 10, "coverage": 80})
    finally:
        os.unlink(path)


def test_is_file_coverage_valid_allows_one_pragma():
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as handle:
        handle.write("a = 1\n" * 10)
        handle.write("b = 1  # pragma: no cover\n")
        path = handle.name
    try:
        assert is_file_coverage_valid({"file": path, "statements": 11, "coverage": 90})
    finally:
        os.unlink(path)


def test_module_tests_coverage_json_resolves_relative_paths():
    """as_json must turn backend/foo.py into <module_root>/backend/foo.py for pragma checks."""
    module_root = tempfile.mkdtemp()
    try:
        backend = os.path.join(module_root, "backend")
        os.makedirs(backend)
        src = os.path.join(backend, "demo.py")
        with open(src, "w", encoding="utf-8") as handle:
            handle.write("x = 1\n")

        t = Test()
        report = {
            "stdout": SAMPLE_COVERAGE_RELATIVE.splitlines(),
            "stderr": [],
            "error": False,
            "killed": False,
            "returncode": 0,
        }
        with (
            patch.object(config, "MODULES_SRC", os.path.dirname(module_root)),
            patch.object(t, "_Test__get_module_version", return_value="1.0.0"),
            patch.object(t, "_Test__get_coverage_file", return_value="/tmp/.coverage"),
            patch.object(t, "_Test__get_module_root_path", return_value=module_root),
            patch.object(t, "_Test__coverage_simple_command", return_value=report),
            patch("os.path.exists", return_value=True),
        ):
            data = t.module_tests_coverage(os.path.basename(module_root), as_json=True)

        by_file = {entry["file"]: entry for entry in data["files"]}
        assert src in by_file
        assert "backend/demo.py" not in by_file
        assert by_file[src]["coverage"] == 95
    finally:
        shutil.rmtree(module_root, ignore_errors=True)
