#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Regression guards for corepublish --force / --skip-existing."""

from __future__ import annotations

import os
import sys
import tempfile
from unittest import mock

# package.py / docs.py pull optional heavy deps at import
sys.modules.setdefault("github", mock.MagicMock())
sys.modules.setdefault("github.GithubException", mock.MagicMock())
sys.modules.setdefault("semver", mock.MagicMock())

from cleepcli import config  # noqa: E402
from cleepcli.package import Package  # noqa: E402


def _touch(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("x\n")


def _prepare_artifacts(version="1.2.3"):
    root = tempfile.mkdtemp()
    parent = root
    archive = os.path.join(parent, "cleep_%s_armhf.deb" % version)
    sha256 = os.path.join(parent, "cleep_%s_armhf.sha256" % version)
    changes = os.path.join(parent, "cleep_%s_armhf.changes" % version)
    _touch(archive)
    _touch(sha256)
    _touch(changes)
    repo_dir = os.path.join(parent, "repo")
    os.makedirs(repo_dir)
    return parent, repo_dir, version


def test_publish_cleep_skip_existing_returns_true_without_upload():
    parent, repo_dir, version = _prepare_artifacts()
    release = mock.MagicMock()
    release.title = version
    release.prerelease = False
    release.draft = False

    repo = mock.MagicMock()
    repo.get_releases.return_value = [release]
    github = mock.MagicMock()
    github.get_repo.return_value = repo

    pkg = Package()
    with (
        mock.patch.dict(os.environ, {"GITHUB_TOKEN": "tok"}),
        mock.patch.object(config, "REPO_DIR", repo_dir),
        mock.patch("cleepcli.package.Github", return_value=github),
        mock.patch.object(pkg, "_Package__replace_release_assets") as replace,
        mock.patch("cleepcli.package.Console") as console_cls,
    ):
        console_cls.return_value.command.return_value = {
            "error": False,
            "stdout": ["changelog"],
            "stderr": [],
            "killed": False,
            "returncode": 0,
        }
        ok = pkg.publish_cleep(version, prerelease=False, tag="v%s" % version, skip_existing=True)

    assert ok is True
    replace.assert_not_called()
    repo.create_git_release.assert_not_called()


def test_publish_cleep_force_replaces_assets():
    parent, repo_dir, version = _prepare_artifacts()
    release = mock.MagicMock()
    release.title = version
    release.prerelease = False
    release.draft = False

    repo = mock.MagicMock()
    repo.get_releases.return_value = [release]
    github = mock.MagicMock()
    github.get_repo.return_value = repo

    pkg = Package()
    with (
        mock.patch.dict(os.environ, {"GITHUB_TOKEN": "tok"}),
        mock.patch.object(config, "REPO_DIR", repo_dir),
        mock.patch("cleepcli.package.Github", return_value=github),
        mock.patch.object(pkg, "_Package__replace_release_assets", return_value=True) as replace,
        mock.patch("cleepcli.package.Console") as console_cls,
    ):
        console_cls.return_value.command.return_value = {
            "error": False,
            "stdout": ["changelog"],
            "stderr": [],
            "killed": False,
            "returncode": 0,
        }
        ok = pkg.publish_cleep(version, prerelease=False, tag="v%s" % version, force=True, skip_existing=True)

    assert ok is True
    replace.assert_called_once()
    repo.create_git_release.assert_not_called()


def test_publish_cleep_existing_stable_without_flags_fails():
    parent, repo_dir, version = _prepare_artifacts()
    release = mock.MagicMock()
    release.title = version
    release.prerelease = False
    release.draft = False

    repo = mock.MagicMock()
    repo.get_releases.return_value = [release]
    github = mock.MagicMock()
    github.get_repo.return_value = repo

    pkg = Package()
    with (
        mock.patch.dict(os.environ, {"GITHUB_TOKEN": "tok"}),
        mock.patch.object(config, "REPO_DIR", repo_dir),
        mock.patch("cleepcli.package.Github", return_value=github),
        mock.patch("cleepcli.package.Console") as console_cls,
    ):
        console_cls.return_value.command.return_value = {
            "error": False,
            "stdout": ["changelog"],
            "stderr": [],
            "killed": False,
            "returncode": 0,
        }
        ok = pkg.publish_cleep(version, prerelease=False, tag="v%s" % version)

    assert ok is False
    repo.create_git_release.assert_not_called()
