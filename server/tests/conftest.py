"""
Password checks are slow on purpose, and the tests log in hundreds of times. Here they are quick, so
that the Update button, which runs all tests, does not take minutes longer. The installed server never
loads this file. test_password_strength.py guards the real strength.
"""
import importlib.util
import os

import pytest

from app import main

main.PBKDF2_ITERATIONS = 1_000
# This one was already made with the real strength when the module was loaded
main.UNUSED_PASSWORD_HASH = main.hash_password("unused")


def pytest_runtest_setup(item):
    """
    The updater runs the tests before it installs new packages, so a test marked with needs_package is
    skipped while its package is missing. CI sets ONLYGUARDER_REQUIRE_PACKAGES, and there it fails.
    """
    for marker in item.iter_markers("needs_package"):
        for name in marker.args:
            if importlib.util.find_spec(name) is None:
                reason = f"the package {name} is not installed"
                if os.environ.get("ONLYGUARDER_REQUIRE_PACKAGES") == "1":
                    pytest.fail(reason, pytrace=False)
                pytest.skip(reason)
