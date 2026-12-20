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


def _release(title, tag_name, prerelease=False, draft=False):
    release = mock.MagicMock()
    release.title = title
    release.tag_name = tag_name
    release.prerelease = prerelease
    release.draft = draft
    return release


def _console_ok(console_cls):
    console_cls.return_value.command.return_value = {
        "error": False,
        "stdout": ["changelog"],
        "stderr": [],
        "killed": False,
        "returncode": 0,
    }


def test_publish_cleep_skip_existing_returns_true_without_upload():
    parent, repo_dir, version = _prepare_artifacts()
    tag = "v%s" % version
    release = _release(version, tag)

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
        _console_ok(console_cls)
        ok = pkg.publish_cleep(version, prerelease=False, tag=tag, skip_existing=True)

    assert ok is True
    replace.assert_not_called()
    repo.create_git_release.assert_not_called()


def test_publish_cleep_force_replaces_assets():
    parent, repo_dir, version = _prepare_artifacts()
    tag = "v%s" % version
    release = _release(version, tag)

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
        _console_ok(console_cls)
        ok = pkg.publish_cleep(version, prerelease=False, tag=tag, force=True, skip_existing=True)

    assert ok is True
    replace.assert_called_once()
    repo.create_git_release.assert_not_called()


def test_publish_cleep_existing_stable_without_flags_fails():
    parent, repo_dir, version = _prepare_artifacts()
    tag = "v%s" % version
    release = _release(version, tag)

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
        _console_ok(console_cls)
        ok = pkg.publish_cleep(version, prerelease=False, tag=tag)

    assert ok is False
    repo.create_git_release.assert_not_called()


def test_publish_cleep_ga_creates_release_when_only_rc_exists():
    parent, repo_dir, version = _prepare_artifacts()
    ga_tag = "v%s" % version
    rc_release = _release(version, "v%s-rc.1" % version, prerelease=True)

    repo = mock.MagicMock()
    repo.get_releases.return_value = [rc_release]
    created = mock.MagicMock()
    repo.create_git_release.return_value = created
    github = mock.MagicMock()
    github.get_repo.return_value = repo

    pkg = Package()
    with (
        mock.patch.dict(os.environ, {"GITHUB_TOKEN": "tok"}),
        mock.patch.object(config, "REPO_DIR", repo_dir),
        mock.patch("cleepcli.package.Github", return_value=github),
        mock.patch.object(pkg, "_Package__replace_release_assets") as replace,
        mock.patch.object(pkg, "_Package__upload_release_assets", return_value=True) as upload,
        mock.patch("cleepcli.package.Console") as console_cls,
    ):
        _console_ok(console_cls)
        ok = pkg.publish_cleep(version, prerelease=False, tag=ga_tag, force=True)

    assert ok is True
    replace.assert_not_called()
    repo.create_git_release.assert_called_once()
    kwargs = repo.create_git_release.call_args.kwargs
    assert kwargs["tag"] == ga_tag
    assert kwargs["name"] == version
    assert kwargs["prerelease"] is False
    upload.assert_called_once()
    rc_release.delete_release.assert_not_called()


def test_publish_cleep_rc_force_replaces_only_rc_tag():
    parent, repo_dir, version = _prepare_artifacts()
    rc_tag = "v%s-rc.1" % version
    rc_release = _release(version, rc_tag, prerelease=True)
    ga_release = _release(version, "v%s" % version, prerelease=False)

    repo = mock.MagicMock()
    repo.get_releases.return_value = [ga_release, rc_release]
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
        _console_ok(console_cls)
        ok = pkg.publish_cleep(version, prerelease=True, tag=rc_tag, force=True)

    assert ok is True
    replace.assert_called_once()
    assert replace.call_args.args[0] is rc_release
    repo.create_git_release.assert_not_called()


def test_publish_cleep_rejects_ga_publish_on_rc_tag():
    parent, repo_dir, version = _prepare_artifacts()
    pkg = Package()
    with (
        mock.patch.dict(os.environ, {"GITHUB_TOKEN": "tok"}),
        mock.patch.object(config, "REPO_DIR", repo_dir),
        mock.patch("cleepcli.package.Github") as github_cls,
    ):
        ok = pkg.publish_cleep(version, prerelease=False, tag="v%s-rc.1" % version, force=True)

    assert ok is False
    github_cls.assert_not_called()


def test_publish_cleep_rejects_rc_publish_on_ga_tag():
    parent, repo_dir, version = _prepare_artifacts()
    pkg = Package()
    with (
        mock.patch.dict(os.environ, {"GITHUB_TOKEN": "tok"}),
        mock.patch.object(config, "REPO_DIR", repo_dir),
        mock.patch("cleepcli.package.Github") as github_cls,
    ):
        ok = pkg.publish_cleep(version, prerelease=True, tag="v%s" % version, force=True)

    assert ok is False
    github_cls.assert_not_called()
