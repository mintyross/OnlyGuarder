import pytest
from fastapi.testclient import TestClient

from app import main
from app.main import create_app

ADMIN = "correct-horse-battery"
VIEWER_PW = "viewer-password-1"


@pytest.fixture
def app(tmp_path):
    return create_app(data_dir=tmp_path, admin_password=ADMIN, admins_need_second_factor=False)


def login(app, username, password):
    client = TestClient(app)
    assert client.post("/login", json={"username": username, "password": password}).status_code == 200
    return client


def test_only_admins_see_the_server_health(app):
    admin = login(app, "admin", ADMIN)
    admin.post("/admin/users", json={"username": "viewer", "password": VIEWER_PW, "is_admin": False})
    assert TestClient(app).get("/admin/system").status_code == 401
    assert login(app, "viewer", VIEWER_PW).get("/admin/system").status_code in (401, 403)
    body = admin.get("/admin/system").json()
    assert 0 < body["disk_free_bytes"] <= body["disk_total_bytes"]
    assert body["footage_bytes"] == 0
    assert body["app_uptime_s"] >= 0
    assert body["history"] == []
    # Systems without /proc report the disk only
    if body["cpu_percent"] is not None:
        assert 0 <= body["cpu_percent"] <= 100
        assert 0 < body["memory_used_bytes"] <= body["memory_total_bytes"]
        assert body["uptime_s"] > 0


def test_cpu_times_count_waiting_for_the_disk_as_idle():
    text = "cpu  100 5 45 800 50 0 0 0 0 0\ncpu0 1 1 1 1 1 1 1 1 0 0\n"
    assert main.parse_cpu_times(text) == (150, 1000)


def test_memory_the_system_can_free_is_not_counted_as_used():
    text = "MemTotal:        8000 kB\nMemFree:          500 kB\nMemAvailable:    6000 kB\n"
    assert main.parse_memory(text) == (2000 * 1024, 8000 * 1024)


def test_health_history_is_collected(tmp_path, monkeypatch):
    if not main.Path("/proc/stat").exists():
        pytest.skip("this system has no /proc")
    monkeypatch.setattr(main, "HEALTH_SAMPLE_S", 0.05)
    monkeypatch.setattr(main, "HEALTH_HISTORY_S", 1)
    admin = login(create_app(data_dir=tmp_path, admin_password=ADMIN, admins_need_second_factor=False), "admin", ADMIN)
    main.time.sleep(0.3)
    at, cpu, memory = admin.get("/admin/system").json()["history"][-1]
    assert abs(at - main.time.time()) < 5
    assert 0 <= cpu <= 100 and 0 < memory <= 100


def test_temperature_comes_from_the_processor_sensor(tmp_path):
    assert main.read_cpu_temperature(tmp_path) is None
    for number, (kind, value) in enumerate((("acpitz", "27800"), ("x86_pkg_temp", "51000"))):
        zone = tmp_path / "class" / "thermal" / f"thermal_zone{number}"
        zone.mkdir(parents=True)
        (zone / "type").write_text(kind + "\n")
        (zone / "temp").write_text(value + "\n")
    assert main.read_cpu_temperature(tmp_path) == 51.0
