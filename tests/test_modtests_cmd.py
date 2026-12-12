#!/usr/bin/env python
# -*- coding: utf-8 -*-

import os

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


def test_timeout_user_message_is_non_technical():
    msg = Test.MODTESTS_TIMEOUT_USER_MESSAGE.lower()
    assert "15 minutes" in msg
    assert "traceback" not in msg
    assert "faulthandler" not in msg
    assert "coverage" not in msg
    assert "gevent" not in msg
