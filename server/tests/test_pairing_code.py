import json
import os

from tools import pairing_code


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def read(self):
        return json.dumps(self.payload).encode("utf-8")


def test_request_code_sends_owner_token_and_guard_id():
    sent = {}

    def opener(request, timeout):
        sent["url"] = request.full_url
        sent["method"] = request.get_method()
        sent["headers"] = {name.lower(): value for name, value in request.header_items()}
        sent["body"] = json.loads(request.data)
        sent["timeout"] = timeout
        return FakeResponse({"code": "123456", "expires_in_seconds": 600})

    result = pairing_code.request_code("http://server:8000/", "owner-secret", "guard-1", opener=opener)

    assert result == {"code": "123456", "expires_in_seconds": 600}
    assert sent["url"] == "http://server:8000/pairing/codes"
    assert sent["method"] == "POST"
    assert sent["headers"]["x-owner-token"] == "owner-secret"
    assert sent["body"] == {"guard_id": "guard-1"}
    assert sent["timeout"] == 10


def test_main_needs_the_owner_token(monkeypatch, capsys):
    monkeypatch.delenv(pairing_code.OWNER_TOKEN_VARIABLE, raising=False)
    assert pairing_code.main(["guard-1"]) == 2
    assert pairing_code.OWNER_TOKEN_VARIABLE in capsys.readouterr().err


def test_main_prints_the_code(monkeypatch, capsys):
    monkeypatch.setenv(pairing_code.OWNER_TOKEN_VARIABLE, "owner-secret")

    def fake_request(server_url, owner_token, guard_id):
        assert owner_token == "owner-secret"
        assert guard_id == "guard-1"
        return {"code": "654321", "expires_in_seconds": 600}

    monkeypatch.setattr(pairing_code, "request_code", fake_request)
    assert pairing_code.main(["guard-1"]) == 0
    output = capsys.readouterr().out
    assert "654321" in output
    assert "10 minutes" in output


def test_main_reports_a_wrong_token(monkeypatch, capsys):
    import urllib.error

    monkeypatch.setenv(pairing_code.OWNER_TOKEN_VARIABLE, "wrong")

    def refused(server_url, owner_token, guard_id):
        raise urllib.error.HTTPError(server_url, 401, "Unauthorized", None, None)

    monkeypatch.setattr(pairing_code, "request_code", refused)
    assert pairing_code.main(["guard-1"]) == 1
    assert "Check ONLYGUARDER_OWNER_TOKEN" in capsys.readouterr().err
