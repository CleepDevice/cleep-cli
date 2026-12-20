# Cleep-cli

# [1.50.28]

- `cimodinstall`: wait until Cleep RPC reports apps ready, instead of sleeping 15s and probing once. A slow agent boot no longer fails the install while Cleep is still starting.

# [1.50.27]

- `cimodinstall`: call the public `Test.install_core_test_helpers()`. A `__` method written inside `Ci` was mangled to `_Ci__install_core_test_helpers` and failed every app install after the app itself was already installed.

# [1.50.26]

- `corepublish`: match an existing GitHub Release by git tag, not by title. A GA publish (`vX.Y.Z`) creates the official release even when an RC prerelease titled `X.Y.Z` already exists. `--force` / `--skip-existing` apply only to that tag. RC publish requires `vX.Y.Z-rc.N`; GA publish requires `vX.Y.Z`. Existing RC releases and tags are left in place.

# [1.50.25]

- `modtests` / `cimodinstall`: install Cleep test helper libs (`boddle`, `responses`, from core `requirements-test.txt`) by default — apps no longer need `tests/requirements.txt` just for those

# [1.50.24]

- `modbuild`: purge previous `cleepapp_<module>_*.zip` under the temp dir before building (opt out with `--no-purge-packages`)

# [1.50.23]

- `watchsvc status`: write `active` / `inactive` / … on **stdout** (was `logging.info` → stderr; Cleep Console marked it as error and developer logged a false “not active”)

# [1.50.22]

- `modbuild`: emit `CLEEP_BUILD_STEP` markers (like Pico) so developer can show real step progress during silent pylint/docs

# [1.50.21]

- `modtests --functional` / pattern runs: set `PYTHONWARNINGS=ignore::DeprecationWarning` like coverage runs (hides passlib pbkdf2 noise on empty functional suites)

# [1.50.20]

- `modtestscov --threshold` without `--json`: parse TOTAL from the human coverage table (was treating the report string as a dict → TypeError → exit 1 after green unit tests)

# [1.50.19]

- `modtests`: pytest `-v` + `PYTHONUNBUFFERED=1` so developer console / CI logs show per-test progress instead of a silent `\r` progress line

# [1.50.18]

- `modcheckpragma`: static `# pragma: no cover` budget (1 per 150 lines) for Analyze / local pre-publish — no pytest required
- `modcheckfilesystem`: static unmanaged filesystem write scan (`self.cleep_filesystem` / `# noqa: unmanaged-fs`)
- `modtestscov --threshold`: exit **2** when coverage score is below the gate (exit **1** stays for real errors / pragma abuse) so developer can warn without treating it as a hard crash
- `modtests`: install `tests/requirements.txt` when present (same as CI `cimodinstall`) before running tests
- Clearer pragma / coverage-threshold stderr messages (file, counts, % threshold)

# [1.50.17]

- Dev: black + isort pre-commit hooks (same style as cleepapp-system: line-length 130); Cursor rule to always run unit tests before finishing CLI changes
- `pico` status/build: defer `cleep` firmware_manifest import until after empty-dir / SDK checks so unit tests (and hosts without cleep) fail with PicoError instead of ModuleNotFoundError
- Tests: scaffold assertion updated for `test_execute_command` template name
- Tests: regression guards — coverage path `/developer.py` false-match + relative→absolute resolve; modtests 15 min timeout only on full runs; sitecustomize gevent/faulthandler; CLI stderr logging + threshold; EndlessConsole SIGUSR1 dump; corepublish `--skip-existing` / `--force`

# [1.50.16]

- `modcheckbackend` / `frontend` / `scripts` / `tests` / `changelog` / `doc` / `breakingchanges` / `coretestscov` `--json`: write the JSON object on **stdout** (logs already on stderr since 1.50.13) so developer Analyze and other stdout parsers stop seeing an empty payload
- `modbuild`: same stdout JSON contract — developer was treating a successful build as failure because the result JSON only appeared on stderr
- Tests: `test_cli_json_stdout` — CliRunner with split stdout/stderr, parse like developer (`__cli_check` / `build_application`), plus source guard against `logging.info(json.dumps)` in `as_json` / modbuild paths

# [1.50.15]

- `modtests` / `EndlessConsole`: 15 min timeout on full coverage runs — clear product error for users; admin all-thread dump on stderr (SIGUSR1/faulthandler) before kill so Woodpecker can investigate hangs
- `modtests`: force gevent `monkey.patch_all()` via `modtests_site/sitecustomize.py` (production-like) and use `--concurrency=gevent` instead of `thread`

# [1.50.14]

- `watch`: do not recursively watch `cleep/tests/` (and other rejected dirs) under CORE_SRC — deleting test fixtures KeyError’d watchdog’s inotify thread and permanently stopped core sync while module watches kept working
- `modbuild`: include per-command documentation errors in the failure message (no more opaque “Documentation is invalid. Please fix it before publishing”)

# [1.50.13]

- Logging goes to **stderr**; `moddoc` writes a single JSON object on stdout so CI `app-doc.json` stays valid for `cimoddocpublish`
- `cimoddocpublish --docfile`: tolerate a leading log prefix and fail with a clear message if the file is empty/invalid

# [1.50.12]

- `modtestscov`: parse coverage report paths line-anchored (no more `/developer.py` suffix match inside a full path); resolve relative paths against the module root before pragma checks

# [1.50.11]

- `modtestscov` / `modcheckcode --json`: emit a single JSON object on stdout; threshold messages go to stderr so CI `tee` into `cov.json` / `code.json` stays valid for `jq`

# [1.50.10]

- Docs / breaking-changes: generate app docs via live Cleep RPC (`ensure_cleep_rpc` starts `--noro` if needed) instead of `cleep --cidoc` under a Console kill-timeout — fixes empty `-9` failures on heavy apps (e.g. `developer`) after `cimodinstall` stops Cleep
- Doc / Cleep boot budgets raised to **8 minutes** (`DOC_HTTP_TIMEOUT` / `CLEEP_BOOT_TIMEOUT` = 480s) for Pi CI
- `is_cleep_running`: also detect python-shebang `cleep` processes; `get_cleep_url` maps `0.0.0.0` → `127.0.0.1` and imports `ast`
- Clearer error when breaking-changes fails because documentation could not be generated

# [1.50.9]

- `coretests`: raise `coverage erase` / simple coverage command timeout from 5s to 30s (avoids false SIGKILL on loaded Pi CI)

# [1.50.8]

- `modsync` / watch: also sync `asset/`, `bin/`, `firmwares/` to `/var/opt/cleep/modules/{asset,bin,firmwares}/<module>` (parity with package install)
- Watch: `asset`/`firmwares` changes do not restart Cleep (like `scripts`); `bin` changes trigger backend restart

# [1.50.7]

- `modcheckback` / `modbuild`: validate `MODULE_BOARD_INCLUDE` / `MODULE_BOARD_EXCLUDE` (mutually exclusive) and emit `board_requires` in `module.json`
- Module scaffold documents optional board include/exclude constants
- `modssync --run-scripts`: run `preinst` in uninstall mode (same as InstallManifest.phase_mode)

# [1.50.6]

- `corebuild`: bake `requirements.txt` / `packages.list` in Python (not a nested shell heredoc) and fail if the built `.deb` preinst still has `__CLEEP_REQUIREMENTS__`
- `corebuild`: restore `debian/preinst` + `debian/control` from git before bake so rebuilds stay idempotent
- `corebuild`: fail fast if `packages.list` is empty or `Depends` still has `#` / placeholder / empty fields after substitution

# [1.50.5]

- `corebuild`: ignore blank/`#` lines in `packages.list` when filling debian `Depends` (comments were breaking `dpkg-gencontrol`)

# [1.50.4]

## Changed

- `corebuild`: bake `requirements.txt` into `debian/preinst` as a heredoc and `pip install -r` (drops argv embedding; comments/`--options` work; preinst still runs before unpack)

# [1.50.3]

## Fixed

- `corebuild`: skip blank/comment/`--option` lines when embedding `requirements.txt` into `debian/preinst` (pip argv, not `-r` — pip 26 rejects `# …` as a requirement)

# [1.50.2]

## Fixed

- `modssync --run-scripts`: one path for every mandatory app (ordered list only); drop the `update` special-case branch
- `modssync --run-scripts`: log InstallManifest stdout/stderr on failure (e.g. pip rc != 0)

# [1.50.1]

## Fixed

- `modssync --run-scripts`: mandatory sync order is explicit (`MANDATORY_MODULES_ORDER`, `update` first) so `InstallManifest` is available before other apps' preinst/postinst on an empty modules tree

# [1.50.0]

## Added

- `cigetmods` / `get_core_mods`: read per-module refs from Cleep repo `mandatory-modules-branches.json` (CLI `--branch` still overrides all modules)

# [1.49.8] - 2026-11-20

## Changed

- `pico build`: keep cmake cache for incremental rebuilds; wipe only when `.build/cmake-env.json` mismatches (board / SDK revision / path / toolchain)

# [1.49.7] - 2026-11-20

## Added

- `pico sdk install`: refuse to start when free disk space is too low; `pico sdk info` reports `disk_free_bytes` / `disk_required_bytes` / `disk_ok`

## Changed

- `pico sdk install|update` require `--version` (git tag/branch/ref); CLI no longer tracks `master` — caller pins the ref
- `pico sdk install|update`: drop `--progress` on clone/fetch/submodules (percent spam flooded developer RPC queues)

## Fixed

- `pico sdk install`: duplicate `_run_streamed` (build helper) overwrote the install helper → `TypeError: missing argument: env`
- Pico toolchain check requires newlib (`libc.a` / `libg.a`), not only `arm-none-eabi-gcc` on PATH — avoids `cannot find -lc/-lg` when apt install was skipped

# [1.49.5] - 2026-11-19

## Added

- `pico sdk install|update`: stream apt/git output; emit `CLEEP_PICO_STEP` markers for UI progress
- `pico sdk * --json`: compact one-line JSON (fixes developer Console line filter)
- `modcreate --description` / `--long-description` / `--url` for market metadata in the skeleton
- `modcreate --firmware` takes a kind: `uf2` (CMake/`main.c`) or `micropython` (`files/main.py`)
- `modcreate --dep` (repeatable): set `MODULE_DEPS` in the generated backend skeleton

# [1.49.4] - 2026-11-16

## Added

- `watchsvc start --skip-catchup`: resume inotify without catch-up sync/restart (one-shot flag for create-app pause)

# [1.49.3] - 2026-11-16

## Fixed

- `watchsvc install` restarts a running watcher when the on-disk `cleep-cli` binary is newer than the service start (pip upgrade), without requiring `--restart-if-active` on every ensure

# [1.49.2] - 2026-11-16

## Changed

- Enrich `modcreate` skeletons: clearer English comments, config-* frontend samples, base-class stubs (resources / external bus / remote access), fix sample tests

## Added

- `modcreate --base-class` / `--category` / `--tag` / `--firmware` for wizard-driven app skeletons

# [1.49.1] - 2026-11-13

## Fixed

- `modtests --coverage`: silence third-party DeprecationWarning noise (passlib, etc.) so pytest results stay readable

## Changed

- New apps' `pytest.ini` filters passlib DeprecationWarnings by default

# [1.49.0] - 2026-11-13

## Added

- `pico sdk install|update|uninstall|info` — shared Pico SDK under `/var/opt/cleep/pico-sdk` (+ apt toolchain)
- `pico build --module` / `pico status --module` — compile UF2 into `firmwares/<slug>/.build/` with freshness stamp

## Changed

- Pico firmwares: validate `firmwares/<slug>/` author sources; packaging zips prebuilt `.build/payload.uf2` (no cmake during `modbuild`); kinds `uf2` / `micropython`
- Watcher ignores `firmwares/**/.build` and `.dist`
- `watchsvc install --restart-if-active` for package-upgrade paths that must bounce a running watcher

## Fixed

- Watch catch-up / `syncall` restart the Cleep **backend** after syncing modules (was frontend-only, so new Python RPC commands stayed invisible until a manual `systemctl restart cleep`)
- `watchsvc install` restarts the unit when it is active and the unit file changed (or with `--restart-if-active`) so an upgraded cleep-cli is loaded

# [1.48.1] - 2026-11-11

## Added

- `ensure_frontend_nocache` RPC helper (bump asset bust / disable static cache)
- After catch-up and after every successful sync batch, mint a fresh frontend asset bust
- `syncall` disables static cache and reloads the UI so the device page cannot keep stale JS

## Changed

- Shared deps (`requests`, `passlib`, `coverage`, `psutil`) use permissive ranges; exact pins stay owned by Cleep / cleepapp-system
- `semver` relaxed to `>=3.0.0,<4.0.0`
- `requests` floor raised to `>=2.32.5` (aligned with Cleep Python 3.9 security bump)


# [1.48.0] - 2026-11-11

## Added

- `syncall` synchronizes core and every module under `/root/cleep-dev` to execution folders
- `watch` runs a catch-up `syncall` before starting inotify (so writes during downtime are not missed)
- Ship `cleep-watch.service` inside the package and manage it with `watchsvc` (`install` / `uninstall` / `enable` / `disable` / `start` / `stop` / `restart` / `status`)

## Changed

- Prefer `cleep-cli watchsvc restart` / `cleep-cli syncall` as the reliable resync path for development

## Fixed

- Ignore module-root docs (`CHANGELOG.md`, `README.md`, …) in the watcher so they do not create noise

# [1.47.0] - 2026-11-08

## Added

- Implement firwmare feature for raspberry pi pico

# [1.46.0] - 2026-10-24

## Added

- `coretests --functional` runs pytest marker `functional` with `CLEEP_FUNCTIONAL_TESTS=1` (real OS binaries); default `coretests` excludes them (`-m "not functional"`)
- `modtests --functional` same for apps; default `modtests` excludes `@pytest.mark.functional`; empty suite is OK

## Fixed

- `coretests` / `modtests` keep short pytest failure tracebacks (`--tb=short -ra`) and no longer drop separator lines from the log

# [1.45.1] - 2026-10-24

## Fixed

- `EndlessConsole` always reaps its process group (Ctrl-C used to orphan coverage/pytest and freeze low-RAM boards)
- `coretests` interrupts cleanly (Ctrl-C kills the pytest process group)
- PyPI publish workflow: use Python 3.12 (`ubuntu-latest` is 26.04, which no longer ships 3.9)

# [1.45.0] - 2026-10-23

## Changed

- Replace unittest by pytest for `modtests` and `coretests`
- Migrate cleep-cli own tests to pytest
- Add unit tests for coverage rules, desc.json/check helpers, doc breaking-change compare, config version, and scaffold templates
- Scaffold new apps with pytest tests (`cleep_session` fixture), `tests/conftest.py`, and `pytest.ini`
- Move `is_file_coverage_valid` into `cleepcli.test` (shared by CLI entrypoints)

## Changed

- `modssync --run-scripts` runs declarative `preinst.json` / `postinst.json`
- Package first-class `bin/` and `asset/` trees into app zips (installer already deploys them)

# [1.44.3] - 2026-10-19

## Added

- Watch notifies the developer UI as soon as files change (`notify_sync_started`), then `done` / `failed` after the quiet period

# [1.44.2] - 2026-10-19

## Fixed

- Watch queues module file deletes so rsync `--delete` can drop stale runtime files
- Watch schedules each module root (non-recursive) so a late `backend` / `frontend` / `scripts` dir is still watched
- Scripts-only edits sync without restarting Cleep
- `coresync` keeps `CORE_DST/modules` as a symlink to `/opt/cleep/modules` (needed after `reset`)
- `modssync --run-scripts` runs preinst before app files and postinst after, like package install

# [1.44.1] - 2026-10-19

## Fixed

- Watch uses a few recursive inotify watches instead of one instance per directory, which hit `max_user_instances`
- Module watches cover only `backend` / `frontend` / `scripts`, so `.git` is not registered

# [1.44.0] - 2026-10-18

## Added

- After Cleep RPC hardening, CLI must uses local socket to access Cleep api

## Fixed

- Improve watcher: quiet period before sync, skip rejected trees, no restart after a failed sync, no UI refresh when the backend already restarts
- Watch also handles created files and atomic saves (`rename`)
- `Console.command` honors its timeout, sets `killed`, and treats return code as the success signal
- `systemctl restart cleep` is allowed up to 60 seconds and no longer fails only because of stderr
- `modssync --run-scripts` only runs install scripts when the flag is set
- `coreget` stops when core sync fails
- Raspberry Pi OS detection no longer compares bytes to a string, and recognizes current Pi OS ids
- Documentation check endpoint error message formats the URL correctly

# [1.43.10] - 2026-09-25

## Added

- `corepublish --force`: replace `.deb`/`.sha256` on an existing GitHub Release without deleting the git tag (CI replay safe)
- `corepublish --skip-existing`: no-op with success if the release already exists

## Fixed

- Final (non-prerelease) release already exists no longer always fails with create 422; require `--force` or `--skip-existing`

# [1.43.9] - 2026-08-28

## Fixed

- Fix issue in app test run

# [1.43.8] - 2026-08-25

## Fixed

- Fix issue in core deb building

# [1.43.7] - 2026-08-24

## Fixed

- Remove GITHUB_ACCESS_TOKEN usage to homogenize usage
- Build with `python -m build` (drop deprecated `setup.py bdist_wheel --universal`)
- Include `requirements.txt` in sdist (`MANIFEST.in`) for isolated builds

# [1.43.6] - 2026-08-21

## Fixed

- Fix git hub action token

# [1.43.5] - 2026-08-21

## Fixed

- Detect Cleep RPC over HTTPS first (Cleep 0.1+ default), then fallback to HTTP

# [1.43.4] - 2025-04-25

## Fixed

- Increase timeout of CI RPC commands to reduce failure when network is slow
- Fix issue during app doc generation

# [1.43.3] - 2025-02-10

## Fixed

- Fix modcheckdoc response output (json and text)

# [1.43.2] - 2025-02-07

## Fixed

- Return error when modcheckdoc failed

# [1.43.1] - 2025-02-03

## Fixed

- Pattern to detect correct usage of img in app html (cl-app-img or cl-img-src)

# [1.43.0] - 2024-11-12

## Added

- Add command to check Cleep version before building deb package

# [1.42.0] - 2024-11-12

## Added

- Update debian/control files according to packages.list before build Cleep deb package

## Fixed

- Return {} instead of None if documentation cmd return nothing

# [1.41.0] - 2024-10-22

## Added

- Add new option to pass already generated app documentation to cimoddocpublish

# [1.40.1] - 2024-10-15

## Fixed

- Add more log to debug app doc generation failure

# [1.40.0] - 2024-10-15

## Added

- Add way to run specific app tests based on pattern

# [1.39.2] - 2024-10-02

## Fixed

- Fix semver check for version string starting with v

# [1.39.1] - 2024-10-02

## Fixed

- Change way to get Cleep url to retrieve app documentation

## Added

- New ghowner arg in cimoddocpublish cmd to set repo owner

# [1.39.0] - 2024-09-23

## Added

- Add pattern parameter to coretests to run only matches

# [1.38.2] - 2024-04-04

## Fixed

- Run mandatory apps install scripts during cigetmods

# [1.38.1] - 2024-03-29

## Fixed

- Some info log breaks json output

# [1.38.0] - 2024-03-26

## Added

- Add tag option to corepublish

# [1.37.4] - 2024-03-20

## Fixed

- Change cleep api docs repo

# [1.37.3] - 2024-03-18

## Fixed

- Bump Sphinx dependency

# [1.37.2] - 2024-03-18

## Added

- Add way to generate coverage report to xml (only format supported by codacy)

## Fixed

- Typo: rename xxx_test to xxx_tests

# [1.37.1] - 2024-03-18

## Fixed

- Fixed issue with coretests cmd

# [1.37.0] - 2024-03-18

## Added

- Add prerelease flag to corepublish command

#" Fixed

- Issue when requesting core coverage with coretestscov cmd

# [1.36.0] - 2024-03-17

## Added

- Add way to pull specific branch for cigetmods command

# [1.35.1] - 2024-03-14

## Fixed

- Fix issue with get_module_name (occured after Click upgrade)
- Fix watch command filtering to not reload Cleep after useless changes (test, doc...)
- Fix some dependencies update (Click, watchdog)

# [1.35.0] - 2024-03-08

## Updated

- Add run-scripts to modssync

# [1.34.2] - 2024-03-07

## Fixed

- Create missing /etc/cleep dir
- Change modules destination dir (now /opt/cleep/modules)

# [1.34.1] - 2024-03-07

## Fixed

- Create missing Cleep install directories

# [1.34.0] - 2024-03-07

## Added

- Add new modssync command to sync all mandatory modules at once

## Fixed

- Create modules directory in cleep installation folder to allow CI to start from scratch

# [1.33.4] - 2024-03-07

## Fixed

- Change way to detect Cleep installation path

# [1.33.3] - 2024-02-23

## Updated

- Add way to pass github access token via command line for cimoddocpublish cmd

# [1.33.2] - 2024-01-17

## Fixed

- Fix issue parsing to json console stdout when checking app documentation

# [1.33.1] - 2024-01-16

## Fixed

- Restrict process name search in Tools.is_cleep_running function

# [1.33.0] - 2024-01-15

## Updated

- Find cleep rpc url from cleep logs

# [1.32.5] - 2023-12-29

## Fixed

- Handle console returncode instead of error flag

# [1.32.4] - 2023-12-29

## Fixed

- Sync cli dependencies with cleep ones

# [1.32.3] - 2023-12-29

## Fixed

- Add missing semver dependency

# [1.32.2] - 2023-11-09

## Fixed

- Fix core sync with modules dir symlink (always removed before)

# [1.32.1] - 2023-11-08

## Fixed

- Fix error logged when app doc file doesn't exists (it breaks cmd output)

# [1.32.0] - 2023-06-05

## Added

- Add modcheckbreakingchanges cmd to get app breaking changes

# [1.31.0] - 2023-04-25

## Added

- Add moddoc command to generate module documentation
- Add modcheckdoc command to check module documentation

## Changed

- Rename moddocs to modapidoc
- Rename moddocspath to modapidocpath

# [1.30.1] - 2023-04-25

## Fixed

- Remove useless git_password file

# [1.30.0] - 2023-03-29

## Added

- Handle auth on Cleep

# [1.29.4] - 2023-03-04

## Fixed

- Fix docs publishing when there is no changes

# [1.29.3] - 2023-03-03

## Changed

- Publish docs to cleep-docs repo

# [1.29.2] - 2023-03-03

## Changed

- Generate core docs from template

# [1.29.1] - 2023-02-20

## Added

- Add cigetmods sync option

# [1.29.0] - 2023-02-20

## Added

- Add cigetmods command

# [1.28.4] - 2023-02-04

## Fixed

- Fix core package publish

# [1.28.3] - 2023-01-30

## Fixed

- Fix core docs publication

# [1.28.2] - 2023-01-26

## Fixed

- Core docs generation

# [1.28.1] - 2023-01-25

## Fixed

- Add -o options to unzip command during coredocs publication
- Fix coredocs script error (command rf not found)

# [1.28.0] - 2023-01-25

## Changed

- Change paths to fit to CleepDevice github organization

# [1.27.0] - 2023-01-16

## Changed

- Improve core tests command adding new option to display tests output

## Added

- Introduce CI

# [1.26.13] - 2023-01-15

## Fixed

- Fix issue in package module (typo)

# [1.26.12] - 2023-01-15

## Fixed

- Fix issue in bin

# [1.26.11] - 2023-01-14

## Changed

- Configure logging as soon as possible

# [1.26.9] - 2023-01-14

## Changed

- Add way to configure REPO_DIR from env var

# [1.26.8] - 2023-01-14

## Fixed

- Handle last Cleep module imports

# [1.26.7] - 2023-01-14

## Fixed

- Remove code that depends of Cleep module

# [1.26.6] - 2023-01-14

## Fixed

- Typo core_tests
- Add missing passlib dependency

# [1.26.4] - 2022-02-01

## Fixed

- Fix issue with custom app name

# [1.26.3] - 2022-01-31

## Fixed

- Fix issue in command cimodinstall

# [1.26.2] - 2022-01-31

## Added

- Copy sources files during CI module install
- Improve package installation (more checkings, use health route)
- Update "update" application before app installation if necessary

# [1.26.1] - 2022-01-30

## Fixed

- Better compatibility handling during install from CI

# [1.26.0] - 2022-01-24

## Changed

- Replace urllib3 by requests to remove incompatibility warnings with Cleep

# [1.25.0] - 2022-01-24

## Added

- Change developement directory from /root/cleep to /root/cleep-dev to avoid ambiguity with installed package

# [1.24.1] - 2022-01-18

## Fixed

- Remove warning when multiple tests files

# [1.24.0] - 2022-01-18

## Added

- Handle multiple unittest files instead of single one
- Use app CATEGORIES from core common
