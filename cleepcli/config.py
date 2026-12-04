#!/usr/bin/env python
# -*- coding: utf-8 -*-

import json
import logging
import os
from importlib.machinery import SourceFileLoader
try:
    import cleep
except:
    class cleep:
        # fallback to supposed cleep installation path
        __path__ = ['/usr/lib/python3/dist-packages/cleep']

def get_core_version_from_sources(repo_dir):
    try:
        cleep_sources = SourceFileLoader("cleep_sources", os.path.join(repo_dir, 'cleep', '__init__.py')).load_module()
        return cleep_sources.__version__
    except:
        return None

# Fixed mandatory sync/install order for modssync (and DEFAULT_MODULES).
# Do not reorder lightly: `update` must stay first — InstallManifest (used to
# run every app's preinst/postinst JSON) lives in that module. After `update`
# is synced, later apps can import it on an empty modules tree (CI / core-dev).
MANDATORY_MODULES_ORDER = (
    "update",
    "system",
    "parameters",
    "cleepbus",
    "audio",
    "network",
)

MODULES_REPO_URL = {
    "update": "https://github.com/CleepDevice/cleepapp-update.git",
    "system": "https://github.com/CleepDevice/cleepapp-system.git",
    "parameters": "https://github.com/CleepDevice/cleepapp-parameters.git",
    "cleepbus": "https://github.com/CleepDevice/cleepapp-cleepbus.git",
    "audio": "https://github.com/CleepDevice/cleepapp-audio.git",
    "network": "https://github.com/CleepDevice/cleepapp-network.git",
}
DEFAULT_MODULES = list(MANDATORY_MODULES_ORDER)

# Per-module git refs for cigetmods / core builds (in the Cleep core repo).
MANDATORY_MODULES_BRANCHES_FILENAME = "mandatory-modules-branches.json"

GITHUB_ORG = 'CleepDevice'
GITHUB_REPO = 'cleep'
GITHUB_REPO_DOCS = 'cleep-api-docs'
GITHUB_REPO_APP_DOCS = "cleep-app-docs"

REPO_URL = 'https://github.com/CleepDevice/cleep.git'
REPO_DIR = os.environ.get('REPO_DIR', '/root/cleep-dev')

CORE_SRC = '%s/cleep' % REPO_DIR
CORE_DST = cleep.__path__[0] if cleep.__path__ else None

HTML_SRC = '%s/html' % REPO_DIR
HTML_DST = '/opt/cleep/html'

MODULES_SRC = '%s/modules' % REPO_DIR
MODULES_DST = '/opt/cleep/modules'
MODULES_HTML_DST = '%s/js/modules' % HTML_DST
MODULES_SCRIPTS_DST = '/opt/cleep/scripts'
# Runtime trees filled at package install (and by modsync in developer mode)
MODULES_ASSET_DST = '/var/opt/cleep/modules/asset'
MODULES_BIN_DST = '/var/opt/cleep/modules/bin'
MODULES_FIRMWARE_DST = '/var/opt/cleep/modules/firmwares'

BIN_SRC = '%s/bin' % REPO_DIR
BIN_DST = '/usr/bin'

MEDIA_SRC = '%s/medias' % REPO_DIR
MEDIA_DST = '/opt/cleep'

DOCS_AUTHOR = 'CleepDevice'
DOCS_PROJECT_NAME = 'Cleep core'

CORE_VERSION = get_core_version_from_sources(REPO_DIR)

CONFIG_DIR = '/etc/cleep'


def load_mandatory_module_branches(repo_dir=None):
    """
    Load per-module branch/ref map from the Cleep core checkout.

    File format (repo root)::

        {
          "audio": "master",
          "cleepbus": "feature/foo",
          ...
        }

    Args:
        repo_dir (str): Cleep core repo root (defaults to REPO_DIR)

    Returns:
        dict: module name -> branch/ref string (only known mandatory modules)
    """
    root = repo_dir if repo_dir is not None else REPO_DIR
    path = os.path.join(root, MANDATORY_MODULES_BRANCHES_FILENAME)
    if not os.path.isfile(path):
        return {}

    logger = logging.getLogger("cleepcli.config")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as error:
        logger.error('Unable to read "%s": %s', path, error)
        return {}

    if not isinstance(data, dict):
        logger.error(
            'Invalid "%s": expected a JSON object of module -> branch', path
        )
        return {}

    branches = {}
    for key, value in data.items():
        if key.startswith("$") or key.startswith("_"):
            continue
        if key not in MODULES_REPO_URL:
            logger.warning(
                'Ignoring unknown mandatory module "%s" in %s', key, path
            )
            continue
        if not isinstance(value, str) or not value.strip():
            logger.warning(
                'Ignoring invalid branch for module "%s" in %s', key, path
            )
            continue
        branches[key] = value.strip()
    return branches


# Raspberry Pi Pico SDK (shared install for cleep-cli pico build)
PICO_SDK_DIR = '/var/opt/cleep/pico-sdk'
PICO_SDK_META = '/var/opt/cleep/pico-sdk.json'
PICO_SDK_REPO = 'https://github.com/raspberrypi/pico-sdk.git'
PICO_TOOLCHAIN_PACKAGES = (
    'cmake',
    'gcc-arm-none-eabi',
    'libnewlib-arm-none-eabi',
    'libstdc++-arm-none-eabi-newlib',
)
