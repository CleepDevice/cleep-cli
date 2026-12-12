#!/usr/bin/env python
# -*- coding: utf-8 -*-

import logging
import time

from cleepcli.console import ON_POSIX, Console, EndlessConsole

# Console uses logging.TRACE, installed by bin/cleep-cli at runtime
if not hasattr(logging, "TRACE"):
    level = logging.TRACE = logging.DEBUG - 5

    def log_logger(self, message, *args, **kwargs):
        if self.isEnabledFor(level):
            self._log(level, message, args, **kwargs)

    logging.getLoggerClass().trace = log_logger
    logging.addLevelName(level, "TRACE")


def test_on_posix_is_defined():
    assert isinstance(ON_POSIX, bool)


def test_command_returns_success():
    result = Console().command("true", timeout=2.0)
    assert result["returncode"] == 0
    assert result["killed"] is False
    assert result["error"] is False


def test_command_returns_failure():
    result = Console().command("false", timeout=2.0)
    assert result["returncode"] != 0
    assert result["killed"] is False
    assert result["error"] is True


def test_command_stderr_without_failure_is_not_error():
    result = Console().command("echo warn 1>&2; true", timeout=2.0)
    assert result["returncode"] == 0
    assert result["error"] is False
    assert any("warn" in line for line in result["stderr"])


def test_command_timeout_sets_killed():
    result = Console().command("sleep 5", timeout=0.3)
    assert result["killed"] is True
    assert result["error"] is True
    assert result["returncode"] != 0


def test_endless_console_timeout_kills_process():
    ended = {"returncode": None, "killed": None}

    def on_line(stdout, stderr):
        pass

    def on_end(returncode, killed):
        ended["returncode"] = returncode
        ended["killed"] = killed

    # timeout path sleeps ~3s for admin dump signals before SIGKILL
    console = EndlessConsole("sleep 60", on_line, on_end, timeout=0.4)
    console.start()
    deadline = time.time() + 12.0
    while console.is_alive() and time.time() < deadline:
        time.sleep(0.05)
    console.join(timeout=5.0)

    assert not console.is_alive()
    assert console.killed is True
    assert ended["killed"] is True


def test_endless_console_timeout_dump_uses_sigusr1_then_kill():
    """Admin channel: SIGUSR1 dump before reap; must not vanish in a refactor."""
    import signal
    from unittest.mock import patch

    console = EndlessConsole("true", lambda *_: None, timeout=1.0)
    with (
        patch("os.killpg") as killpg,
        patch("os.getpgid", return_value=4242),
        patch("time.sleep", return_value=None),
        patch.object(console, "_EndlessConsole__stop"),
        patch.object(console, "_EndlessConsole__reap_child"),
    ):
        console._EndlessConsole__timeout_dump_then_kill(1234)

    assert killpg.call_count >= 1
    assert killpg.call_args_list[0].args[1] == signal.SIGUSR1
    assert console.killed is True
