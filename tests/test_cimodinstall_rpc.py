#!/usr/bin/env python
# -*- coding: utf-8 -*-

from unittest.mock import MagicMock, patch

import pytest

from cleepcli.ci import Ci
from cleepcli.cleepapi import wait_for_cleep_rpc


def _health_response(ready):
    resp = MagicMock()
    resp.json.return_value = {"ready": ready, "starting": not ready}
    return resp


def test_wait_for_cleep_rpc_returns_when_apps_ready():
    with patch("cleepcli.cleepapi.resolve_rpc_url", return_value="https://127.0.0.1:443") as resolve:
        with patch("cleepcli.cleepapi.requests.get", return_value=_health_response(True)):
            assert wait_for_cleep_rpc(timeout=5, interval=0) == "https://127.0.0.1:443"
    resolve.assert_called_once()


def test_wait_for_cleep_rpc_retries_while_starting():
    responses = [_health_response(False), _health_response(True)]
    with patch("cleepcli.cleepapi.resolve_rpc_url", return_value="https://127.0.0.1:443"):
        with patch("cleepcli.cleepapi.requests.get", side_effect=responses):
            with patch("cleepcli.cleepapi.time.sleep") as slept:
                assert wait_for_cleep_rpc(timeout=5, interval=0.01) == "https://127.0.0.1:443"
    slept.assert_called()


def test_wait_for_cleep_rpc_accepts_legacy_health_without_ready():
    resp = MagicMock()
    resp.json.return_value = {"started": {}}
    with patch("cleepcli.cleepapi.resolve_rpc_url", return_value="http://127.0.0.1:80"):
        with patch("cleepcli.cleepapi.requests.get", return_value=resp):
            assert wait_for_cleep_rpc(timeout=5, interval=0) == "http://127.0.0.1:80"


def test_wait_for_cleep_rpc_times_out_while_starting():
    with patch("cleepcli.cleepapi.resolve_rpc_url", return_value="https://127.0.0.1:443"):
        with patch("cleepcli.cleepapi.requests.get", return_value=_health_response(False)):
            with patch("cleepcli.cleepapi.time.sleep"):
                with patch("cleepcli.cleepapi.time.time", side_effect=[0, 0, 1, 1, 6]):
                    with pytest.raises(Exception, match="Cleep RPC not ready"):
                        wait_for_cleep_rpc(timeout=5, interval=1)


def test_stop_cleep_waits_until_process_exits():
    ci = Ci()
    proc = MagicMock()
    ci._stop_cleep(proc)
    proc.kill.assert_called_once()
    proc.wait.assert_called_once_with(timeout=10)


def test_bind_rpc_waits_for_ready_cleep():
    ci = Ci()
    with patch("cleepcli.ci.wait_for_cleep_rpc", return_value="https://127.0.0.1:443") as wait:
        ci._bind_rpc()
    wait.assert_called_once()
    assert ci.command_url == "https://127.0.0.1:443/command"
    assert ci.health_url == "https://127.0.0.1:443/health"
