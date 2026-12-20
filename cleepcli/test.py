#!/usr/bin/env python
# -*- coding: utf-8 -*-

import datetime
import importlib
import logging
import os
import re
import shutil
import sys
import time

from . import config
from .console import AdvancedConsole, Console, EndlessConsole

PRAGMA_NO_COVER_PATTERN = r"#\s*pragma\s*:\s*no\s+cover"
# Lines of source per allowed ``# pragma: no cover`` (static + coverage checks).
PRAGMA_LINES_PER_ALLOWANCE = 150
# CLI exit codes for ``modtestscov --threshold``
EXIT_OK = 0
EXIT_ERROR = 1
EXIT_COVERAGE_BELOW_THRESHOLD = 2
# Release gate (0–10 scale): 7.0 == 70% line coverage
COVERAGE_RELEASE_THRESHOLD = 7


def coverage_report_to_dict(stdout):
    """
    Convert coverage report text to a dict with per-file stats and score.

    Args:
        stdout (string): coverage results

    Returns:
        dict: {'files': [...], 'score': float}
    """
    out = {
        "files": [],
        "score": 0.0,
    }

    # Line-anchored paths: the old ((?:/.*?)+\\.py) matched a suffix like
    # "/developer.py" inside "/root/.../backend/developer.py".
    c = AdvancedConsole()
    results = c.find_in_string(
        stdout,
        r"^(\S+\.py)\s+(\d+)\s+\d+\s+(\d+)%|^(TOTAL)\s+\d+\s+\d+\s+(\d+)%$",
    )
    for result in results:
        groups = list(filter(None, result[1]))
        if groups[0].startswith("TOTAL"):
            out["score"] = int(groups[1]) / 10
        else:
            out["files"].append(
                {
                    "file": groups[0],
                    "statements": int(groups[1]),
                    "coverage": int(groups[2]),
                }
            )

    return out


def is_file_coverage_valid(coverage_info):
    """
    Check if a covered file respects Cleep test practices.

    Args:
        coverage_info (dict): one entry from coverage_report_to_dict()['files']

    Returns:
        bool: False if the file is fully uncovered or abuses ``pragma: no cover``
    """
    path = coverage_info["file"]
    if path.find("__init__.py") != -1:
        return True

    if coverage_info["statements"] == 0 and coverage_info["coverage"] == 100:
        logging.error('File "%s" fully uncovered by tests' % path)
        return False

    if not os.path.isfile(path):
        logging.error('Coverage source file not found: "%s"' % path)
        return False

    with open(path) as fdesc:
        lines = fdesc.readlines()
    lines_count = len(lines)
    max_pragma = max(int(lines_count / PRAGMA_LINES_PER_ALLOWANCE), 1)
    count_pragma = len(re.findall(PRAGMA_NO_COVER_PATTERN, "\n".join(lines)))
    if count_pragma > max_pragma:
        logging.error(
            'Too many "# pragma: no cover" in "%s": found %s, max allowed is %s '
            "(1 per %s source lines). Remove extras or cover those lines with tests."
            % (path, count_pragma, max_pragma, PRAGMA_LINES_PER_ALLOWANCE)
        )
        return False

    return True


def count_pragma_no_cover(source: str) -> int:
    """Return how many ``# pragma: no cover`` markers appear in source text."""
    return len(re.findall(PRAGMA_NO_COVER_PATTERN, source))


def pragma_budget_for_line_count(lines_count: int) -> int:
    """Max allowed pragmas for a file of ``lines_count`` lines."""
    return max(int(lines_count / PRAGMA_LINES_PER_ALLOWANCE), 1)


class Test:
    """
    Handle test processes
    """

    COVERAGE_PATH = "/opt/cleep/.coverage"
    # Guard against hung ``coverage run`` after pytest printed its summary.
    MODTESTS_TIMEOUT = 15 * 60
    # Product / developer UI — no stacks, no coverage jargon (admin dump is WP stderr).
    MODTESTS_TIMEOUT_USER_MESSAGE = (
        "Tests stopped after 15 minutes. Module tests should not take this long " "on a small app; the run was aborted."
    )

    def __init__(self):
        self.logger = logging.getLogger(self.__class__.__name__)
        self.__endless_command_running = False
        self.__endless_command_return_code = 0
        self.__stderr = []
        self.__module_version = None
        if not os.path.exists(self.COVERAGE_PATH):
            try:
                os.makedirs(self.COVERAGE_PATH)
            except OSError:
                pass

    def __coverage_to_dict(self, stdout):
        """
        Convert coverage results to dict

        Args:
            stdout (string): coverage results
        """
        return coverage_report_to_dict(stdout)

    def __reset_stds(self):
        self.__stderr.clear()

    def __quiet_console_callback(self, stdout, stderr):
        if stderr:
            self.__stderr.append(stderr)

    def __console_callback(self, stdout, stderr):
        # Forward pytest/unittest output as-is so failure tracebacks stay readable in CI
        if stdout:
            self.logger.info("  |  " + stdout)
        if stderr:
            self.logger.info("  | " + stderr)
            self.__stderr.append(stderr)

    def __console_end_callback(self, return_code, killed):
        self.__endless_command_running = False
        self.__endless_command_return_code = return_code

    def __get_module_version(self, module_name):
        if self.__module_version:
            return self.__module_version

        try:
            module_ = importlib.import_module("cleep.modules.%s" % (module_name))
            app_filename = getattr(module_, "APP_FILENAME", module_name)
            del module_
            module_ = importlib.import_module("cleep.modules.%s.%s" % (module_name, app_filename))
            class_name = next((item for item in dir(module_) if item.lower() == app_filename.lower()), None)
            module_class_ = getattr(module_, class_name or "", None)
            self.__module_version = module_class_.MODULE_VERSION
            return self.__module_version
        except:
            self.logger.exception("Unable to get module version. Is module valid?")
            return None

    def __get_coverage_errors_and_failures(self, test_filepath):
        """
        Parse coverage output to find errors and failures count

        Args:
            test_filepath (string): test_filepath

        Returns:
            tuple: errors and failures count::

                (errors, failures)

        """
        exception = ""
        errors = 0
        failures = 0
        notest = False

        # coverage output is stored in stderr
        pattern = r"^FAILED \(((?:failures=(?P<failures>\d+))?|(?:, )?|(?:errors=(?P<errors>\d+))?)*\)$"
        matches = re.finditer(pattern, "\n".join(self.__stderr), re.MULTILINE)
        for matchNum, match in enumerate(matches, start=1):
            indexes = match.groupdict()
            errors = indexes["errors"] if indexes["errors"] else 0
            failures = indexes["failures"] if indexes["failures"] else 0

        if not os.path.exists(test_filepath):
            notest = "no test, "
            exception = ""
        else:
            notest = ""
            exception = "run error, " if errors == 0 and failures == 0 else ""

        return (errors, failures, exception, notest)

    def __get_coverage_file(self, module_name, module_version):
        """
        Return coverage file

        Args:
            module_name (string): module name
            module_version (string): module version

        Returns:
            string: coverage file
        """
        cov_file = os.path.join(self.COVERAGE_PATH, "%s.%s.cov" % (module_name, module_version))
        self.logger.debug("Coverage file = %s" % cov_file)
        return cov_file

    def __get_module_tests_path(self, module_name):
        """
        Return module tests path

        Args:
            module_name (string): module name

        Returns:
            string: module tests path
        """
        return "%s/%s/tests" % (config.MODULES_SRC, module_name)

    def __get_module_root_path(self, module_name):
        """
        Return module application root path (parent of backend/ and tests/).

        Args:
            module_name (string): module name

        Returns:
            string: module root path
        """
        return os.path.join(config.MODULES_SRC, module_name)

    def __coverage_simple_command(
        self, path, coverage_command, coverage_options="", coverage_file=None, timeout=30.0, quiet=True
    ):
        coverage_file = "COVERAGE_FILE=%s " % coverage_file if coverage_file else ""

        cmd = """
cd "%(path)s"
%(coverage_file)scoverage %(command)s %(options)s
        """ % {
            "coverage_file": coverage_file,
            "path": path,
            "command": coverage_command,
            "options": coverage_options,
        }
        self.logger.debug("Coverage cmd: %s", cmd)
        c = Console()
        res = c.command(cmd, timeout=timeout)
        if res["returncode"] != 0 or res["killed"]:
            if len(res["stdout"]) == 0 or not res["stdout"][0].startswith("No data to"):
                self.logger.error(
                    "Error during command execution [%s] (killed: %s): %s - %s",
                    res["returncode"],
                    res["killed"],
                    res["stdout"],
                    res["stderr"],
                )
            return False

        if not quiet and res.get("stderr"):
            self.logger.warning("Warning on stderr: %s", res.get("stderr"))

        return res

    def module_tests(self, module_name, display_coverage=False, copy_to=None, pattern=None, functional=False):
        """
        Execute module unit tests and display process output on stdout

        Args:
            module_name (string): module name
            display_coverage (bool): display coverage report (default False)
            copy_to (str): copy coverage file to specified path
            pattern (str): run testcase that match pattern (no coverage)
            functional (bool): run functional tests (real OS / device) instead of unit tests

        Returns:
            bool: True if process succeed, False otherwise
        """
        # checking module path
        path = os.path.join(config.MODULES_SRC, module_name, "tests")
        if not os.path.exists(path):
            self.logger.error('Specified module "%s" does not exist' % (module_name))
            return False

        # create module coverage path
        module_version = self.__get_module_version(module_name)
        if module_version is None:
            return False

        if not self.__install_core_test_helpers():
            return False
        if not self.__install_tests_requirements(module_name):
            return False

        if functional:
            self.logger.info("Running module functional tests...")
        else:
            self.logger.info("Running unit tests...")
        coverage_file_path = self.__get_coverage_file(module_name, module_version)
        module_root_path = self.__get_module_root_path(module_name)
        if pattern:
            cmd = self.__get_tests_cmd_with_pattern(module_root_path, pattern, functional=functional)
        elif functional:
            cmd = self.__get_functional_tests_cmd(module_root_path)
        else:
            cmd = self.__get_tests_cmd_with_coverage(module_root_path, coverage_file_path)
        self.logger.debug("Test cmd: %s" % cmd)
        self.__endless_command_running = True
        self.__reset_stds()
        # Functional / pattern runs are usually short; full coverage runs need a
        # hard ceiling so CI cannot sit forever after pytest's summary.
        endless_timeout = None if (pattern or functional) else self.MODTESTS_TIMEOUT
        c = EndlessConsole(
            cmd,
            self.__console_callback,
            self.__console_end_callback,
            timeout=endless_timeout,
        )
        c.start()

        while self.__endless_command_running:
            time.sleep(0.25)

        if c.killed and endless_timeout is not None:
            # Clear product message only — technical dump already went to stderr via EndlessConsole.
            self.logger.error(self.MODTESTS_TIMEOUT_USER_MESSAGE)
            return False

        # display coverage report
        if display_coverage and not functional:
            self.logger.debug("Display coverage")
            self.logger.info(self.module_tests_coverage(module_name))

        # copy coverage file to standart location (in module tests directory) for coverage report tools
        if copy_to and not functional:
            if not os.path.isfile(coverage_file_path):
                self.logger.error("Coverage file missing: %s" % coverage_file_path)
                return False
            shutil.copyfile(coverage_file_path, os.path.join(copy_to, ".coverage"))

        self.logger.debug("Return code: %s" % self.__endless_command_return_code)
        # pytest exit code 5 = no tests collected (app has no @pytest.mark.functional)
        if functional and self.__endless_command_return_code == 5:
            self.logger.info('No functional tests for module "%s" — OK' % module_name)
            return True
        if self.__endless_command_return_code != 0:
            return False

        return True

    # Fallback when the Cleep core tree is not cloned on the device/CI image.
    # Keep in sync with cleep/requirements-test.txt helper libs (not runtime deps).
    CORE_TEST_HELPERS_FALLBACK = ("boddle==0.2.9", "responses==0.26.3")

    def __core_test_helper_specs(self):
        """
        Test helper packages from Cleep ``requirements-test.txt``.

        Skips ``-r requirements.txt`` and runtime pins so app tests get the same
        convenience libs as core tests (``boddle``, ``responses``, …) without
        reinstalling Cleep runtime dependencies.
        """
        req_test = os.path.join(config.CORE_SRC, "requirements-test.txt")
        req_runtime = os.path.join(config.CORE_SRC, "requirements.txt")
        if not os.path.isfile(req_test):
            return list(self.CORE_TEST_HELPERS_FALLBACK)

        runtime_names = set()
        if os.path.isfile(req_runtime):
            with open(req_runtime, "r", encoding="utf-8") as handle:
                for raw in handle:
                    line = raw.strip()
                    if not line or line.startswith("#") or line.startswith("-"):
                        continue
                    runtime_names.add(re.split(r"[<>=!~\[]", line, maxsplit=1)[0].strip().lower())

        specs = []
        with open(req_test, "r", encoding="utf-8") as handle:
            for raw in handle:
                line = raw.strip()
                if not line or line.startswith("#") or line.startswith("-"):
                    continue
                name = re.split(r"[<>=!~\[]", line, maxsplit=1)[0].strip().lower()
                if name in runtime_names:
                    continue
                # pytest/coverage are test runners, already required by modtests.
                if name in ("pytest", "coverage"):
                    continue
                specs.append(line)
        return specs or list(self.CORE_TEST_HELPERS_FALLBACK)

    def __install_core_test_helpers(self):
        """
        Install Cleep test helper libs (``boddle``, ``responses``, …).

        These are not app dependencies: every app test suite may import them.

        Returns:
            bool: False if pip install failed
        """
        specs = self.__core_test_helper_specs()
        if not specs:
            return True
        quoted = " ".join('"%s"' % spec for spec in specs)
        self.logger.info("Installing Cleep test helpers: %s", ", ".join(specs))
        console = Console()
        resp = console.command(
            "python3 -m pip install --trusted-host pypi.org %s" % quoted,
            900,
        )
        if resp["returncode"] != 0 or resp.get("killed"):
            self.logger.error(
                "Failed to install Cleep test helpers (returncode=%s killed=%s): %s",
                resp.get("returncode"),
                resp.get("killed"),
                resp.get("stderr") or resp.get("stdout"),
            )
            return False
        return True

    def __install_tests_requirements(self, module_name):
        """
        Install optional app-specific ``tests/requirements.txt`` when present.

        Core helper libs (``boddle``, ``responses``) are installed separately.

        Fast no-op when dependencies are already satisfied.

        Returns:
            bool: False if pip install failed
        """
        requirements_path = os.path.join(config.MODULES_SRC, module_name, "tests", "requirements.txt")
        if not os.path.isfile(requirements_path):
            return True

        self.logger.info('Installing tests requirements from "%s"...', requirements_path)
        console = Console()
        resp = console.command(
            'python3 -m pip install --trusted-host pypi.org -r "%s"' % requirements_path,
            900,
        )
        if resp["returncode"] != 0 or resp.get("killed"):
            self.logger.error(
                "Failed to install tests/requirements.txt (returncode=%s killed=%s): %s",
                resp.get("returncode"),
                resp.get("killed"),
                resp.get("stderr") or resp.get("stdout"),
            )
            return False
        return True

    def __modtests_pythonpath(self, module_root_path):
        """
        PYTHONPATH for app tests: gevent sitecustomize first, then module root.

        ``modtests_site/sitecustomize.py`` monkey-patches gevent (production-like)
        and registers faulthandler for admin dumps on EndlessConsole timeout.
        """
        site_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "modtests_site")
        return "%s:%s" % (site_dir, module_root_path)

    def __get_tests_cmd_with_coverage(self, module_root_path, coverage_file_path):
        """
        Return cmdline to run full tests on module with coverage (pytest hybrid).

        App root is on PYTHONPATH so tests import ``backend.*`` without sys.path hacks.
        PYTHONWARNINGS silences noisy third-party DeprecationWarnings (not coverage
        no-ctracer — that is filtered when forwarding output to the developer UI).
        concurrency=gevent matches Cleep production (see modtests_site sitecustomize).
        """
        return """
cd "%s"
PYTHONUNBUFFERED=1 PYTHONWARNINGS=ignore::DeprecationWarning PYTHONFAULTHANDLER=1 PYTHONPATH=%s COVERAGE_FILE=%s coverage run --omit="*/lib/python*/*","*/tests/*","test_*" --source=backend --concurrency=gevent -m pytest -v --tb=short -ra -m "not functional" tests
        """ % (module_root_path, self.__modtests_pythonpath(module_root_path), coverage_file_path)

    def __get_functional_tests_cmd(self, module_root_path):
        """
        Return cmdline to run module functional tests only (no coverage).

        Same PYTHONWARNINGS as coverage runs: silence third-party noise (passlib
        pbkdf2 DeprecationWarning) so empty functional suites stay readable.
        """
        return """
cd "%s"
PYTHONUNBUFFERED=1 PYTHONWARNINGS=ignore::DeprecationWarning CLEEP_FUNCTIONAL_TESTS=1 PYTHONFAULTHANDLER=1 PYTHONPATH=%s python3 -m pytest -v --tb=short -ra -m functional tests
        """ % (module_root_path, self.__modtests_pythonpath(module_root_path))

    def __get_tests_cmd_with_pattern(self, module_root_path, pattern, functional=False):
        """
        Return cmdline to run tests matching specified pattern (no coverage).
        """
        pythonpath = self.__modtests_pythonpath(module_root_path)
        if functional:
            return """
cd "%s"
PYTHONUNBUFFERED=1 PYTHONWARNINGS=ignore::DeprecationWarning CLEEP_FUNCTIONAL_TESTS=1 PYTHONFAULTHANDLER=1 PYTHONPATH=%s python3 -m pytest -v --tb=short -ra -m functional tests -k "%s"
            """ % (module_root_path, pythonpath, pattern)
        return """
cd "%s"
PYTHONUNBUFFERED=1 PYTHONWARNINGS=ignore::DeprecationWarning PYTHONFAULTHANDLER=1 PYTHONPATH=%s python3 -m pytest -v --tb=short -ra -m "not functional" tests -k "%s"
        """ % (module_root_path, pythonpath, pattern)

    def module_tests_coverage(self, module_name, missing=False, as_json=False, quiet=True):
        """
        Display module coverage

        Args:
            module_name (string): module name
            missing (bool): display missing statements (default False)
            as_json (bool): return results as json
            quiet (bool): display or not coverage.py warnings

        Returns:
            string or dict according to as_json option
        """
        # checking module path
        path = os.path.join(config.MODULES_SRC, module_name, "tests")
        if not os.path.exists(path):
            raise Exception('Specified module "%s" does not exist' % (module_name))

        module_version = self.__get_module_version(module_name)
        if module_version is None:
            raise Exception("Module version not found")

        coverage_file = self.__get_coverage_file(module_name, module_version)
        if not os.path.exists(coverage_file):
            raise Exception("No coverage file found. Did tests run ?")

        report = self.__coverage_simple_command(
            self.__get_module_root_path(module_name),
            "report",
            "-m -i" if missing else "-i",
            coverage_file,
            quiet=quiet,
        )
        if not report:
            raise Exception("Error executing coverage report")

        stdout = "\n".join(report["stdout"])
        if not as_json:
            return stdout
        data = self.__coverage_to_dict(stdout)
        root = self.__get_module_root_path(module_name)
        for entry in data["files"]:
            path = entry["file"]
            if not os.path.isabs(path):
                path = os.path.join(root, path)
            entry["file"] = os.path.normpath(path)
        return data

    def __get_core_tests_path(self):
        """
        Return core tests path

        Returns:
            string: core tests path
        """
        return "%s/tests" % (config.CORE_SRC)

    def __get_core_repo_path(self):
        """
        Return core repository root (parent of the ``cleep`` package).

        Used as PYTHONPATH so tests can ``import cleep...`` without sys.path hacks.
        """
        return config.REPO_DIR

    def core_tests(
        self, display_coverage=False, display_test_output=False, xml=False, quiet=True, pattern=None, functional=False
    ):
        """
        Execute core unit tests and display process output on stdout

        Args:
            display_coverage (bool): display coverage report (default False)
            display_test_output (bool): display unit test output (default True)
            xml (bool): use xml coverage command instead of report command
            quiet (bool): display or not coverage.py warnings
            pattern (str): custom pattern to filter tests (pytest -k)
            functional (bool): run functional tests (real OS binaries) instead of unit tests

        Returns:
            bool: True if process succeed.
        """
        start = int(time.time())
        repo_dir = self.__get_core_repo_path()

        # clear previous results (run from repo root where .coverage is written).
        # 30s: Pi CI can be slow right after mandatory modssync / heavy pip I/O.
        if self.__coverage_simple_command(repo_dir, "erase", timeout=30.0) == False:
            self.logger.error("Unable to clear previous tests results")
            return False

        if functional:
            self.logger.info("Running core functional tests (pytest, real OS binaries)...")
            marker_opt = "-m functional"
            env_prefix = "CLEEP_FUNCTIONAL_TESTS=1 "
        else:
            self.logger.info("Running core unit tests (pytest)...")
            marker_opt = '-m "not functional"'
            env_prefix = ""
        pattern_opt = '-k "%s"' % pattern if pattern else ""
        # Always keep short failure tracebacks (+ failed/error summary) so CI logs are actionable
        verbosity = "-v --tb=short -ra" if display_test_output else "-q --tb=short -ra"
        cmd = """
cd "%(repo_dir)s"
%(env_prefix)sPYTHONPATH=. coverage run --omit="*/lib/python*/*","*/tests/*","*test_*.py" --source=cleep --concurrency=gevent -m pytest %(verbosity)s %(marker_opt)s cleep/tests %(pattern_opt)s
        """ % {
            "repo_dir": repo_dir,
            "env_prefix": env_prefix,
            "verbosity": verbosity,
            "marker_opt": marker_opt,
            "pattern_opt": pattern_opt,
        }
        self.logger.debug("Test cmd: %s" % cmd)
        self.__endless_command_running = True
        self.__reset_stds()
        console_callback = self.__console_callback if display_test_output else self.__quiet_console_callback
        c = EndlessConsole(cmd, console_callback, self.__console_end_callback)
        c.start()

        try:
            while self.__endless_command_running:
                time.sleep(0.25)
        except KeyboardInterrupt:
            self.logger.warning("Interrupted — stopping tests...")
            c.kill()
            while self.__endless_command_running:
                time.sleep(0.1)
            raise

        success = self.__endless_command_return_code == 0

        # coverage
        if display_coverage:
            coverage = self.core_tests_coverage(xml=xml, quiet=quiet)
            logging.info(coverage)

        duration = str(datetime.timedelta(seconds=(int(time.time()) - start)))
        self.logger.info("-" * 50)
        self.logger.info("Tests report:")
        self.logger.info("  Duration: %s" % duration)
        self.logger.info("  Result: %s" % ("OK" if success else "FAILED"))
        self.logger.info("-" * 50)

        return success

    def core_tests_coverage(self, as_json=False, xml=False, quiet=True):
        """
        Get core test coverage last results

        Args:
            as_json (bool): return output as json
            xml (bool): use xml coverage command instead of report command
            quiet (bool): display or not coverage.py warnings

        Returns:
            string or dict according to as_json option
        """
        repo_dir = self.__get_core_repo_path()

        # report results (single pytest+coverage run; no combine needed)
        command = "xml" if xml else "report"
        res = self.__coverage_simple_command(repo_dir, command, "--ignore-errors", timeout=120.0, quiet=quiet)
        if res == False:
            raise Exception("Error generating coverage results")

        stdout = "\n".join(res.get("stdout", []))
        if not as_json:
            return stdout
        return self.__coverage_to_dict(stdout)
