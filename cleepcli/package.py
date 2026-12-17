#!/usr/bin/env python
# -*- coding: utf-8 -*-

import copy
import glob
import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile

from github import Github

from . import config
from .check import Check
from .cleepapi import http_request
from .console import Console, EndlessConsole
from .docs import Docs
from .test import Test


class Package:
    """
    Helper for package generation. Helps to create:
     * Cleep .deb package
     * application .zip package
    """

    FRONTEND_DIR = "frontend/"
    BACKEND_DIR = "backend/"
    SCRIPTS_DIR = "scripts/"
    TESTS_DIR = "tests/"
    BIN_DIR = "bin/"
    ASSET_DIR = "asset/"

    # Machine-readable step markers for developer UI progress (stdout).
    # Format: CLEEP_BUILD_STEP:<index>/<total>:<step_id>:<label>
    STEP_MARKER_PREFIX = "CLEEP_BUILD_STEP:"

    def __init__(self):
        self.logger = logging.getLogger(self.__class__.__name__)
        self.__endless_command_running = False
        self.__endless_command_return_code = 0

    def _emit(self, message):
        """Print a line to stdout (streamed by developer EndlessConsole)."""
        # print only: cleep-cli logging also uses stdout and would duplicate lines.
        print(message, flush=True)
        self.logger.debug("%s", message)

    def _emit_step(self, index, total, step_id, label):
        """Emit a progress marker + human-readable step header."""
        self._emit("%s%s/%s:%s:%s" % (self.STEP_MARKER_PREFIX, index, total, step_id, label))
        self._emit("=== [%s/%s] %s ===" % (index, total, label))

    def __compute_sha256(self, fullpath):
        """
        Compute sha256 for specified file

        Args:
            fullpath (string): fullpath

        Returns:
            string: sha256 string
        """
        sha256_hash = hashlib.sha256()
        with open(fullpath, "rb") as f:
            for byte_block in iter(lambda: f.read(4096), b""):
                sha256_hash.update(byte_block)

        return sha256_hash.hexdigest()

    @staticmethod
    def __documentation_failure_message(data_documentation):
        """
        Build a non-opaque modbuild error from check_module_documentation output.

        Args:
            data_documentation (dict): result from Check.check_module_documentation

        Returns:
            str: message including per-command errors when available
        """
        message = (data_documentation or {}).get("message") or ("Documentation is invalid. Please fix it before publishing")
        data = (data_documentation or {}).get("data") or {}
        details = []
        if isinstance(data, dict):
            for command_name, info in data.items():
                if not isinstance(info, dict) or info.get("valid") is not False:
                    continue
                for err in info.get("errors") or []:
                    details.append("%s: %s" % (command_name, err))
        if not details:
            return message
        # Cap length so UI toasts / CI logs stay readable.
        shown = details[:8]
        suffix = " (+%d more)" % (len(details) - len(shown)) if len(details) > len(shown) else ""
        return "%s — %s%s" % (message, "; ".join(shown), suffix)

    def __console_callback(self, stdout, stderr):
        self.logger.info((stdout if stdout is not None else "") + (stderr if stderr is not None else ""))

    def __console_end_callback(self, return_code, killed):
        self.__endless_command_return_code = return_code
        self.__endless_command_running = False

    def check_cleep_version(self):
        """
        Check if Cleep version is valid according to __init__.py
        """
        cmd = """
# check python version
VERSION=`head -n 1 debian/changelog | awk '{ gsub("[\(\)]","",$2); print $2 }'`
PYTHON_VERSION=`cat cleep/__init__.py | grep $VERSION | wc -l`
if [ "$PYTHON_VERSION" -ne "1" ]
then
    echo
    echo "ERROR: python version is not the same than debian version, please update cleep/__init__.py __version__ to $VERSION"
    echo
    exit 1
fi
        """

        c = Console()
        result = c.command(cmd, timeout=30.0)

        self.logger.debug("Return code: %s" % result["returncode"])
        if result["returncode"] != 0 or result.get("killed"):
            self.logger.error("Cleep version mismatch between debian/changelog and cleep/__init__.py")
            return False
        return True

    def __bake_core_debian_files(self, repo_dir):
        """
        Fill debian/preinst requirements marker and debian/control Depends from
        packages.list. Must run from a prepared tree (after clean / version sed).

        Args:
            repo_dir (str): Cleep core repository root
        """
        marker = "__CLEEP_REQUIREMENTS__"
        eof_token = "CLEEP_REQUIREMENTS_EOF"
        preinst_path = os.path.join(repo_dir, "debian", "preinst")
        reqs_path = os.path.join(repo_dir, "requirements.txt")
        packages_path = os.path.join(repo_dir, "packages.list")
        control_path = os.path.join(repo_dir, "debian", "control")

        with open(reqs_path, "r") as fdesc:
            reqs = fdesc.read()
        if eof_token in reqs:
            raise Exception("requirements.txt must not contain %s" % eof_token)
        with open(preinst_path, "r") as fdesc:
            preinst = fdesc.read()
        if marker not in preinst:
            raise Exception("debian/preinst missing %s marker" % marker)
        with open(preinst_path, "w") as fdesc:
            fdesc.write(preinst.replace(marker, reqs.rstrip("\n"), 1))
        with open(preinst_path, "r") as fdesc:
            baked = fdesc.read()
        if marker in baked:
            raise Exception("Failed to bake requirements into debian/preinst")
        self.logger.info(
            "Baked %d requirement lines into debian/preinst",
            len([line for line in reqs.splitlines() if line.strip()]),
        )

        packages = []
        with open(packages_path, "r") as fdesc:
            for line in fdesc:
                stripped = line.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                packages.append(stripped)
        if not packages:
            raise Exception("packages.list produced an empty Depends list")
        packages_csv = ",".join(packages)
        with open(control_path, "r") as fdesc:
            control = fdesc.read()
        if "__CLEEP_PACKAGES__" not in control:
            raise Exception("debian/control missing __CLEEP_PACKAGES__ placeholder")
        control = control.replace("__CLEEP_PACKAGES__", packages_csv, 1)
        with open(control_path, "w") as fdesc:
            fdesc.write(control)
        depends_line = next(
            (line for line in control.splitlines() if line.startswith("Depends:")),
            "",
        )
        self.logger.info(depends_line)
        if "#" in depends_line or "__CLEEP_PACKAGES__" in depends_line or ",," in depends_line or depends_line.endswith(","):
            raise Exception("debian/control Depends looks invalid: %s" % depends_line)

    def __verify_deb_preinst_baked(self, deb_path):
        """
        Fail if the built .deb still contains the requirements placeholder.

        Args:
            deb_path (str): path to cleep_*.deb
        """
        ctrl_dir = tempfile.mkdtemp(prefix="cleep-deb-ctrl-")
        try:
            subprocess.check_call(
                ["dpkg-deb", "-e", deb_path, ctrl_dir],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.STDOUT,
            )
            preinst_path = os.path.join(ctrl_dir, "preinst")
            with open(preinst_path, "r") as fdesc:
                preinst = fdesc.read()
            if "__CLEEP_REQUIREMENTS__" in preinst:
                raise Exception(
                    "Built deb preinst still contains __CLEEP_REQUIREMENTS__ " "(requirements bake did not reach the package)"
                )
            self.logger.info(
                "Verified baked requirements in %s preinst",
                os.path.basename(deb_path),
            )
        finally:
            shutil.rmtree(ctrl_dir, ignore_errors=True)

    def build_cleep(self):
        """
        Build cleep debian package
        """
        self.logger.info("Building Cleep package...")
        repo_dir = config.REPO_DIR

        # Phase 1: clean + version sed (shell). Restore debian templates so rebuilds
        # stay idempotent after a previous bake mutated preinst/control.
        prepare_cmd = """
set -e
SENTRY_DSN=`printenv SENTRY_DSN`
echo $SENTRY_DSN
if [ -z "$SENTRY_DSN" ]; then
    echo "ERROR: sentry DSN not defined, please set an environment variable called SENTRY_DSN with valid data"
    exit 1
fi
clean() {
    echo `pwd`
    rm -rf build .pybuild debian/cleep debian/*debhelper* ../cleep_*_armhf.* tmp
}
cd "%s"
clean
if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    git checkout -- debian/preinst debian/control 2>/dev/null || true
fi
VERSION=`head -n 1 debian/changelog | cut -d'(' -f2 | cut -d')' -f1`
PYTHON_VERSION=`grep -c "$VERSION" cleep/__init__.py || true`
if [ "$PYTHON_VERSION" -ne "1" ]; then
    echo "ERROR: python version is not the same than debian version, please update cleep/__init__.py __version__ to $VERSION"
    exit 1
fi
mkdir tmp
echo "SENTRY_DSN=$SENTRY_DSN" > tmp/cleep.conf
echo "----- sentry dsn"
echo $SENTRY_DSN | cut -f1 -d@
echo "-----"
sed -i "s/__CLEEP_VERSION__/$VERSION/g" debian/preinst
echo ----- version changes
head -n 9 debian/preinst | tail -n 3
echo -----
grep -q '__CLEEP_REQUIREMENTS__' debian/preinst
grep -q '__CLEEP_PACKAGES__' debian/control
        """ % (repo_dir,)

        self.__endless_command_running = True
        c = EndlessConsole(prepare_cmd, self.__console_callback, self.__console_end_callback)
        c.start()
        while self.__endless_command_running:
            time.sleep(0.25)
        if self.__endless_command_return_code != 0:
            self.logger.error("corebuild prepare failed")
            return False

        # Phase 2: bake requirements + Depends in Python (reliable vs nested shell heredoc).
        try:
            self.__bake_core_debian_files(repo_dir)
        except Exception as error:
            self.logger.exception("corebuild bake failed: %s", error)
            return False

        # Phase 3: debuild + sha256
        build_cmd = """
set -e
checkResult() {
    if [ $1 -ne $2 ]; then
        echo -e "Error occured: $3."
        exit 1
    fi
}
cd "%s"
debuild -us -uc
checkResult $? 0 "Failed to build deb package"
rm -rf cleep.egg-info pycleep.egg-info/ tmp/
cd ".."
VERSION=`head -n 1 "%s/debian/changelog" | cut -d'(' -f2 | cut -d')' -f1`
DEB=`ls -A1 cleep_${VERSION}_armhf.deb`
SHA256="cleep_${VERSION}_armhf.sha256"
sha256sum "$DEB" > "$SHA256"
echo "Built $DEB"
echo "$DEB" > /tmp/cleep-corebuild-last-deb
        """ % (
            repo_dir,
            repo_dir,
        )

        self.__endless_command_running = True
        c = EndlessConsole(build_cmd, self.__console_callback, self.__console_end_callback)
        c.start()
        while self.__endless_command_running:
            time.sleep(0.25)

        self.logger.debug("Return code: %s" % self.__endless_command_return_code)
        if self.__endless_command_return_code != 0:
            return False

        try:
            with open("/tmp/cleep-corebuild-last-deb", "r") as fdesc:
                deb_name = fdesc.read().strip()
            deb_path = os.path.join(repo_dir, "..", deb_name)
            if not os.path.isfile(deb_path):
                deb_path = os.path.join(os.path.dirname(repo_dir), deb_name)
            self.__verify_deb_preinst_baked(deb_path)
        except Exception as error:
            self.logger.exception("corebuild deb verification failed: %s", error)
            return False

        return True

    def __delete_github_tag(self, tag_name, token):
        """
        Delete specified tag name (this feature is not available on PyGithub API)

        Args:
            tag_name (string): tag name to delete
            token (string): github authorization token
        """
        # curl request
        # curl -X DELETE -H "Authorization: token <token>" -H "User-Agent: PyGithub/Python" https://api.github.com/repos/tangb/cleep/git/refs/tags/<tag_name>
        try:
            headers = {
                "Authorization": "token %s" % token,
                "User-Agent": "PyGithub/Python",
            }
            resp = http_request(
                "DELETE",
                "https://api.github.com/repos/%s/%s/git/refs/tags/%s" % (config.GITHUB_ORG, config.GITHUB_REPO, tag_name),
                headers=headers,
                timeout=30.0,
                retries=3,
            )
            if resp.status_code >= 200 and resp.status_code < 300:
                return True
            else:
                self.logger.debug("Response data: %s" % resp.data.decode("utf-8"))
                self.logger.error("Unable to delete tag [status=%s]" % resp.status_code)
                return False
        except:
            self.logger.exception('Error deleting tag "%s"' % tag_name)
            return False

    def publish_cleep(self, version, prerelease, tag, force=False, skip_existing=False):
        """
        Publish cleep version on github

        Args:
            version (str): cleep version
            prerelease (bool): True to publish pre-release version
            tag (str): associated git tag
            force (bool): If release already exists, replace .deb/.sha256 assets
                without deleting the git tag (safe for CI replay)
            skip_existing (bool): If release already exists, exit successfully
                without uploading (mutually exclusive intent with force —
                force wins if both are set)
        """
        label = "pre-release" if prerelease else "release"
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GITHUB_ACCESS_TOKEN")
        if not token:
            self.logger.error("GITHUB_TOKEN is not set")
            return False
        github = Github(token)
        repo = github.get_repo("%s/%s" % (config.GITHUB_ORG, config.GITHUB_REPO))

        # check build existence
        archive = os.path.abspath(os.path.join(config.REPO_DIR, "..", "cleep_%s_armhf.deb" % version))
        sha256 = os.path.abspath(os.path.join(config.REPO_DIR, "..", "cleep_%s_armhf.sha256" % version))
        changes = os.path.abspath(os.path.join(config.REPO_DIR, "..", "cleep_%s_armhf.changes" % version))
        missing = False
        if not os.path.exists(archive):
            self.logger.error('Archive file "%s" does not exist' % archive)
            missing = True
        if not os.path.exists(sha256):
            self.logger.error('Checksum file "%s" does not exist' % sha256)
            missing = True
        if not os.path.exists(changes):
            self.logger.error('Changes file "%s" does not exist' % changes)
            missing = True
        if missing:
            return False

        # get changelog
        cmd = (
            'sed -n "/cleep (%(version)s)/,/Checksums-Sha1:/{/cleep (%(version)s)/b;/Checksums-Sha1:/b;p}" %(changes)s | tail -n +2'
            % {"version": version, "changes": changes}
        )
        self.logger.debug("Cmd = %s" % cmd)
        c = Console()
        result = c.command(cmd, timeout=30.0)
        if result["error"]:
            self.logger.error("Unable to read changelog")
        changelog = "\n".join([line.strip() for line in result["stdout"]])
        self.logger.debug("Changelog:\n%s" % changelog)

        # search existing release (by title = version name)
        release_found = None
        releases = repo.get_releases()
        for release in releases:
            self.logger.debug('%s "%s"', label, release.title)
            if release.title == version:
                self.logger.debug(" -> %s found", label)
                release_found = release
                break

        if release_found:
            if skip_existing and not force:
                self.logger.info(
                    'Release "%s" already exists — skip (--skip-existing)',
                    version,
                )
                return True

            if force:
                return self.__replace_release_assets(
                    release_found,
                    version,
                    changelog,
                    prerelease,
                    archive,
                    sha256,
                )

            if release_found.prerelease or release_found.draft:
                # Legacy RC path: delete release + tag, then recreate.
                # Prefer --force to replace assets without touching the tag.
                self.logger.info('Deleting existing %s "%s"...', label, release_found.tag_name)
                try:
                    release_found.delete_release()
                except Exception:
                    self.logger.exception("Error deleting existing %s:", label)
                    return False

                if not self.__delete_github_tag(release_found.tag_name, token):
                    return False
                release_found = None
            else:
                self.logger.error(
                    'Release "%s" already exists — use --force to replace ' "assets or --skip-existing to no-op",
                    version,
                )
                return False

        # create release
        self.logger.info('Creating new %s "%s"...', label, version)
        try:
            release_found = repo.create_git_release(
                tag=tag,
                name=version,
                message=changelog,
                draft=False,
                prerelease=prerelease,
            )
        except Exception:
            self.logger.exception("Error occured creating new %s:", label)
            return False

        return self.__upload_release_assets(release_found, archive, sha256)

    def __replace_release_assets(self, release, version, changelog, prerelease, archive, sha256):
        """Update existing release metadata and replace .deb / .sha256 assets."""
        self.logger.info(
            'Replacing assets on existing release "%s" (tag=%s)...',
            version,
            release.tag_name,
        )
        try:
            release.update_release(
                name=version,
                message=changelog,
                draft=False,
                prerelease=prerelease,
            )
        except Exception:
            self.logger.exception("Error updating release metadata:")
            return False

        wanted = {os.path.basename(archive), os.path.basename(sha256)}
        try:
            for asset in release.get_assets():
                if asset.name in wanted:
                    self.logger.info('Deleting existing asset "%s"...', asset.name)
                    asset.delete_asset()
        except Exception:
            self.logger.exception("Error deleting existing assets:")
            return False

        return self.__upload_release_assets(release, archive, sha256)

    def __upload_release_assets(self, release, archive, sha256):
        try:
            self.logger.info('Uploading asset "%s"...' % archive)
            release.upload_asset(archive)
            self.logger.info('Uploading asset "%s"...' % sha256)
            release.upload_asset(sha256)
        except Exception:
            self.logger.exception("Error uploading assets:")
            return False
        return True

        # TODO code for draft release removed for problem downloading draft assets
        # if not release_found:
        #    #create release
        #    self.logger.info('Creating new release "%s"...' % version)
        #    try:
        #        commits = repo.get_commits()
        #        release_found = repo.create_git_release(
        #            tag='v%s' % version,
        #            name=version,
        #            message=changelog,
        #            draft=True,
        #            prerelease=False,
        #        )
        #    except:
        #        self.logger.exception('Error occured creating new release:')
        #        return False

        # else:
        #    #only update draft release !
        #    if not release_found.draft:
        #        self.logger.error('Existing release "%s" is not draft. Please create new release' % version)

        #    #update release data
        #    try:
        #        self.logger.info('Updating existing release "%s"...' % version)
        #        release_found.update_release(
        #            name=version,
        #            message=changelog,
        #            draft=True,
        #            prerelease=False,
        #        )

        #        #delete all assets
        #        self.logger.info('Deleting all existing release assets...')
        #        for asset in release_found.get_assets():
        #            asset.delete_asset()
        #    except:
        #        self.logger.exception('Error occured creating new release:')
        #        return False

    def purge_module_packages(self, module_name, directory=None):
        """
        Delete previous ``modbuild`` archives for this module.

        Args:
            module_name (string): module name
            directory (string): directory to scan (default: ``tempfile.gettempdir()``)

        Returns:
            list: paths removed
        """
        if not module_name:
            return []
        root = directory if directory is not None else tempfile.gettempdir()
        pattern = os.path.join(root, "cleepapp_%s_*.zip" % module_name)
        removed = []
        for path in sorted(glob.glob(pattern)):
            try:
                os.remove(path)
                removed.append(path)
                self.logger.info('Removed previous package "%s"', path)
            except OSError as error:
                self.logger.warning('Unable to remove previous package "%s": %s', path, error)
        return removed

    def build_module(self, module_name, ci=False, purge_packages=True):
        """
        Build module package

        Args:
            module_name (string): module name
            ci (bool): flag for CI (enable tests execution)
            purge_packages (bool): when True (default), delete previous
                ``cleepapp_<module>_*.zip`` under the temp dir before building

        Returns:
            dict: package informations::

            {
                package (string): package fullpath
                sha256 (string): package sha256
                confidence (float): code confidence indicator (based on unit test results)
                quality (float): code quality indicator (based on linter result)
            }

        """
        module_archive = None

        if purge_packages:
            self.purge_module_packages(module_name)

        # Progress steps for developer UI (optional run_tests when --ci).
        build_steps = [
            ("backend", "Check backend"),
            ("frontend", "Check frontend"),
            ("scripts", "Check scripts"),
            ("bin", "Check bin"),
            ("asset", "Check asset"),
            ("firmwares", "Check firmwares"),
            ("tests", "Check tests layout"),
            ("changelog", "Check changelog"),
            ("pylint", "Check code quality"),
            ("docs", "Check documentation"),
            ("breaking", "Check breaking changes"),
        ]
        if ci:
            build_steps.append(("run_tests", "Run unit tests"))
        build_steps.append(("package", "Build package"))
        step_total = len(build_steps)
        step_index = 0

        def emit_step(step_id, label):
            nonlocal step_index
            step_index += 1
            self._emit_step(step_index, step_total, step_id, label)

        # collect data
        check = Check()
        docs = Docs()
        emit_step("backend", "Check backend")
        data_backend = check.check_backend(module_name)
        if len(data_backend["errors"]) > 0:
            raise Exception("Error in backend. Fix it before packaging application: %s" % data_backend["errors"])
        emit_step("frontend", "Check frontend")
        data_frontend = check.check_frontend(module_name)
        if len(data_frontend["errors"]) > 0:
            raise Exception("Error in frontend. Fix it before packaging application: %s" % data_frontend["errors"])
        emit_step("scripts", "Check scripts")
        data_scripts = check.check_scripts(module_name)
        if len(data_scripts["errors"]) > 0:
            raise Exception("Error in scripts. Fix it before packaging application: %s" % data_scripts["errors"])
        emit_step("bin", "Check bin")
        data_bin = check.check_bin(module_name)
        if len(data_bin["errors"]) > 0:
            raise Exception("Error in bin/. Fix it before packaging application: %s" % data_bin["errors"])
        emit_step("asset", "Check asset")
        data_asset = check.check_asset(module_name)
        if len(data_asset["errors"]) > 0:
            raise Exception("Error in asset/. Fix it before packaging application: %s" % data_asset["errors"])
        emit_step("firmwares", "Check firmwares")
        data_firmwares = check.check_firmwares(module_name)
        if len(data_firmwares["errors"]) > 0:
            raise Exception("Error in firmwares/. Fix it before packaging application: %s" % data_firmwares["errors"])
        emit_step("tests", "Check tests layout")
        data_tests = check.check_tests(module_name)
        if len(data_tests["errors"]) > 0:
            raise Exception("Error in tests. Fix it before packaging application: %s" % data_tests["errors"])
        emit_step("changelog", "Check changelog")
        data_changelog = check.check_changelog(module_name)
        logging.debug("Changelog: %s" % data_changelog)
        if data_changelog["version"] != data_backend["metadata"]["version"]:
            raise Exception(
                'Changelog does not seems to have been updated (no version "%s" found)' % data_backend["metadata"]["version"]
            )
        if data_changelog["unreleased"]:
            raise Exception("Changelog has UNRELEASED flag enabled, please remove it before publishing")
        emit_step("pylint", "Check code quality")
        data_code_quality = check.check_code_quality(module_name)
        if len(data_code_quality["errors"]) > 0:
            raise Exception("Error in code quality. Fix it before packaging application: %s" % data_code_quality["errors"])
        if data_code_quality["score"] < 7.0:
            raise Exception(
                'Code quality for app "%s" is too low to be packaged (%s). Please improve it to be greater than 7.0'
                % (module_name, data_code_quality["score"])
            )
        emit_step("docs", "Check documentation")
        data_documentation = check.check_module_documentation(module_name)
        if data_documentation["error"]:
            raise Exception(self.__documentation_failure_message(data_documentation))
        emit_step("breaking", "Check breaking changes")
        data_breaking_changes = docs.check_module_breaking_changes(module_name)
        if len(data_breaking_changes["errors"]) > 0:
            raise Exception("There are breaking changes in your new version. Please fix it before publishing")
        data_test = {"score": 0.0}
        if ci:
            emit_step("run_tests", "Run unit tests")
            # execute tests
            test = Test()
            if not test.module_tests(module_name):
                raise Exception('Test execution failed for "%s". Please fix it.' % module_name)
            data_test = test.module_tests_coverage(module_name, as_json=True)

        emit_step("package", "Build package")
        # build module description file (module.json)
        fdesc = NamedTemporaryFile(delete=False, encoding="utf-8", mode="w")
        module_json = fdesc.name
        metadata = copy.deepcopy(data_backend["metadata"])
        metadata["icon"] = data_frontend["icon"]
        metadata["quality"] = data_code_quality["score"]
        metadata["confidence"] = data_test["score"]
        metadata["changelog"] = data_changelog["changelog"]
        fdesc.write(str(json.dumps(metadata, indent=4, ensure_ascii=False, sort_keys=True)))
        fdesc.close()

        # build zip archive
        fdesc = NamedTemporaryFile(delete=False)
        module_archive = fdesc.name
        self.logger.debug("Archive filepath: %s" % module_archive)
        archive = ZipFile(fdesc, "w", ZIP_DEFLATED)

        # add frontend files
        for a_file in data_frontend["files"]:
            archive.write(
                a_file["fullpath"],
                os.path.join(self.FRONTEND_DIR, "js", "modules", a_file["path"]),
            )

        # add backend files
        path_in = data_backend["files"]["module"]["fullpath"]
        path_out = os.path.join(self.BACKEND_DIR, "modules", data_backend["files"]["module"]["path"])
        archive.write(path_in, path_out)
        for a_file in data_backend["files"]["events"]:
            path_in = a_file["fullpath"]
            path_out = os.path.join(self.BACKEND_DIR, "modules", a_file["path"])
            archive.write(path_in, path_out)
        for a_file in data_backend["files"]["formatters"]:
            path_in = a_file["fullpath"]
            path_out = os.path.join(self.BACKEND_DIR, "modules", a_file["path"])
            archive.write(path_in, path_out)
        for a_file in data_backend["files"]["drivers"]:
            path_in = a_file["fullpath"]
            path_out = os.path.join(self.BACKEND_DIR, "modules", a_file["path"])
            archive.write(path_in, path_out)
        for a_file in data_backend["files"]["misc"]:
            path_in = a_file["fullpath"]
            path_out = os.path.join(self.BACKEND_DIR, "modules", a_file["path"])
            archive.write(path_in, path_out)

        # add tests
        for a_file in data_tests["files"]:
            path_in = a_file["fullpath"]
            path_out = a_file["path"]
            archive.write(path_in, path_out)

        # add scripts
        for a_file in data_scripts["files"]:
            path_in = a_file["fullpath"]
            path_out = a_file["path"]
            archive.write(path_in, path_out)

        # add bin/ and asset/ (first-class; installer copies to APP_BIN / APP_ASSET)
        for a_file in data_bin["files"]:
            archive.write(a_file["fullpath"], a_file["path"])
        for a_file in data_asset["files"]:
            archive.write(a_file["fullpath"], a_file["path"])

        # add firmwares/ (zip + sidecar .manifest; installer copies to APP_FIRMWARE)
        for a_file in data_firmwares["files"]:
            archive.write(a_file["fullpath"], a_file["path"])

        # add module.json
        archive.write(module_json, "module.json")

        # close archive
        archive.close()
        archive_path = os.path.join(
            os.path.dirname(module_archive),
            "cleepapp_%s_v%s.zip" % (module_name, metadata["version"]),
        )
        os.rename(module_archive, archive_path)

        # clean some stuff
        if os.path.exists(module_json):
            os.remove(module_json)

        self.logger.debug('Package for app "%s" has been built into "%s"' % (module_name, archive_path))
        self._emit("%s%s/%s:done:Build complete" % (self.STEP_MARKER_PREFIX, step_total, step_total))

        return {
            "package": archive_path,
            "sha256": self.__compute_sha256(archive_path),
            "quality": metadata["quality"],
            "confidence": metadata["confidence"],
        }
