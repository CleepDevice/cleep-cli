# -*- coding: utf-8 -*-
"""Loaded automatically when this directory is first on PYTHONPATH (app modtests).

Forces a production-like gevent monkey-patch before pytest/coverage import app
code, and enables faulthandler dumps (SIGUSR1 / fatal signals) for CI admins.
"""

try:
    from gevent import monkey

    monkey.patch_all()
except Exception:
    pass

try:
    import faulthandler
    import signal
    import sys

    faulthandler.enable(file=sys.stderr, all_threads=True)
    faulthandler.register(signal.SIGUSR1, file=sys.stderr, all_threads=True, chain=False)
except Exception:
    pass
