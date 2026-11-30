#!/usr/bin/env python
# -*- coding: utf-8 -*-

import json

from cleepcli.config import (
    MANDATORY_MODULES_BRANCHES_FILENAME,
    get_core_version_from_sources,
    load_mandatory_module_branches,
)


def test_get_core_version_from_sources(tmp_path):
    pkg = tmp_path / "cleep"
    pkg.mkdir()
    (pkg / "__init__.py").write_text('__version__ = "0.2.0"\n')
    assert get_core_version_from_sources(str(tmp_path)) == "0.2.0"


def test_get_core_version_from_sources_missing_returns_none(tmp_path):
    assert get_core_version_from_sources(str(tmp_path)) is None


def test_load_mandatory_module_branches_missing_file(tmp_path):
    assert load_mandatory_module_branches(str(tmp_path)) == {}


def test_load_mandatory_module_branches_valid(tmp_path):
    path = tmp_path / MANDATORY_MODULES_BRANCHES_FILENAME
    path.write_text(
        json.dumps(
            {
                "update": "feat/os-update",
                "audio": "master",
                "unknown": "nope",
                "_comment": "ignored",
            }
        ),
        encoding="utf-8",
    )
    assert load_mandatory_module_branches(str(tmp_path)) == {
        "update": "feat/os-update",
        "audio": "master",
    }


def test_load_mandatory_module_branches_invalid_json(tmp_path):
    path = tmp_path / MANDATORY_MODULES_BRANCHES_FILENAME
    path.write_text("{not-json", encoding="utf-8")
    assert load_mandatory_module_branches(str(tmp_path)) == {}
