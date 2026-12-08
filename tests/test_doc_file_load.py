#!/usr/bin/env python
# -*- coding: utf-8 -*-

import json
import os
import sys
import tempfile
import unittest
from unittest import mock


# docs.py pulls optional/heavy deps at import — stub for unit tests.
sys.modules.setdefault("github", mock.MagicMock())
sys.modules.setdefault("github.GithubException", mock.MagicMock())
sys.modules.setdefault("semver", mock.MagicMock())

from cleepcli.docs import Docs  # noqa: E402


class TestLoadDocFile(unittest.TestCase):
    def setUp(self):
        self.docs = Docs()

    def _write(self, text):
        handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        handle.write(text)
        handle.close()
        self.addCleanup(os.unlink, handle.name)
        return handle.name

    def test_pure_json(self):
        path = self._write(json.dumps({"cmd": {"args": []}}))
        self.assertEqual(self.docs._Docs__load_doc_file(path)["cmd"]["args"], [])

    def test_leading_log_noise(self):
        path = self._write(
            "Generating developer documentation\n"
            "Using Cleep RPC https://127.0.0.1:443\n"
            + json.dumps({"build_application": {}})
            + "\n"
        )
        data = self.docs._Docs__load_doc_file(path)
        self.assertIn("build_application", data)

    def test_empty_file_raises(self):
        path = self._write("")
        with self.assertRaises(Exception) as ctx:
            self.docs._Docs__load_doc_file(path)
        self.assertIn("empty", str(ctx.exception).lower())


if __name__ == "__main__":
    unittest.main()
