"""
Password checks are slow on purpose, and the tests log in hundreds of times. Here they are quick, so
that the Update button, which runs all tests, does not take minutes longer. The installed server never
loads this file. test_password_strength.py guards the real strength.

Alerts leave at once instead of in their own threads, and no test reaches Google.
"""
import importlib.util
import os

import pytest

from app import alerts, main, outside

# The updater runs these tests with settings of its own, which must not reach the programs that the tests start
for name in ("REPO_URL", "INSTALL_DIR", "DATA_DIR", "SERVICE", "PORT", "RELEASES"):
    os.environ.pop(f"ONLYGUARDER_{name}", None)

main.PBKDF2_ITERATIONS = 1_000
# This one was already made with the real strength when the module was loaded
main.UNUSED_PASSWORD_HASH = main.hash_password("unused")
alerts.THREADED = False
# The recordings of the tests are a few bytes long. test_rights.py tries the real one
REAL_MIN_QUOTA_BYTES, main.MIN_QUOTA_BYTES = main.MIN_QUOTA_BYTES, 1


@pytest.fixture(autouse=True)
def no_google(monkeypatch):
    def refuse(*_):
        raise AssertionError("a test wanted to reach Google")

    monkeypatch.setattr(alerts, "post", refuse)


@pytest.fixture(autouse=True)
def no_connection_outlives_its_test(monkeypatch):
    """A server with a saved address keeps trying to connect, and would do so in the middle of later tests."""
    started = []
    address_changed = outside.OutsideConnection.address_changed

    def note(connection):
        started.append(connection)
        address_changed(connection)

    monkeypatch.setattr(outside.OutsideConnection, "address_changed", note)
    yield
    for connection in started:
        connection.stop()
        assert connection.thread is None or not connection.thread.is_alive()


def pytest_terminal_summary(terminalreporter):
    """Names every failed test as an annotation of GitHub, because the log there can be read only after a login."""
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    for report in terminalreporter.stats.get("failed", []) + terminalreporter.stats.get("error", []):
        crash = getattr(report.longrepr, "reprcrash", None)
        reason = (crash.message if crash else str(report.longrepr))[:1000]
        for char, code in (("%", "%25"), ("\r", "%0D"), ("\n", "%0A")):
            reason = reason.replace(char, code)
        file, _, name = report.nodeid.partition("::")
        title = name.replace("%", "%25").replace(":", "%3A").replace(",", "%2C")
        terminalreporter.write_line(f"::error file=server/{file},title={title}::{reason}")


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
