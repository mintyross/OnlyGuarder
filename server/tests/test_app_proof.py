import base64
import hashlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import keys, main
from app.main import create_app

# The tests of the Viewer app check the same example, so both sides agree on the signed text
EXAMPLE = json.loads((Path(__file__).parent / "app_proof_example.json").read_text())
CHALLENGE = "A" * 43
needs_cryptography = pytest.mark.needs_package("cryptography")


def from_base64url(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def check_signature(answer, challenge):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

    key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), from_base64url(answer["key"]))
    signature = from_base64url(answer["signature"])
    assert len(signature) == 64
    der = encode_dss_signature(int.from_bytes(signature[:32], "big"), int.from_bytes(signature[32:], "big"))
    key.verify(der, keys.app_proof_text(challenge, answer["viewer_sha256"]).encode(), ec.ECDSA(hashes.SHA256()))


@pytest.fixture
def client(tmp_path):
    app = create_app(data_dir=tmp_path, admin_password="correct-horse-battery", admins_need_second_factor=False)
    with TestClient(app) as client:
        yield client


@needs_cryptography
def test_the_shared_example_is_valid():
    check_signature(EXAMPLE, EXAMPLE["challenge"])


@needs_cryptography
def test_the_server_proves_itself_without_a_login(client):
    answer = client.get("/app/proof", params={"challenge": CHALLENGE})
    assert answer.status_code == 200
    assert set(answer.json()) == {"key", "viewer_sha256", "signature"}
    check_signature(answer.json(), CHALLENGE)


@needs_cryptography
def test_the_signed_hash_is_the_one_of_the_page_that_is_sent(client):
    answer = client.get("/app/proof", params={"challenge": CHALLENGE}).json()
    assert answer["viewer_sha256"] == hashlib.sha256(client.get("/").content).hexdigest()


@needs_cryptography
def test_an_answer_does_not_fit_another_challenge(client):
    from cryptography.exceptions import InvalidSignature

    answer = client.get("/app/proof", params={"challenge": CHALLENGE}).json()
    with pytest.raises(InvalidSignature):
        check_signature(answer, "B" * 43)


@needs_cryptography
def test_the_key_stays_the_same(client):
    first, second = (client.get("/app/proof", params={"challenge": letter * 43}).json() for letter in "AB")
    assert first["key"] == second["key"]


@pytest.mark.parametrize("challenge", ["", "A" * 42, "A" * 44, "A" * 42 + "\n", "A" * 42 + "=", "A" * 42 + "ä"])
def test_a_challenge_of_the_wrong_form_is_refused(client, challenge):
    assert client.get("/app/proof", params={"challenge": challenge}).status_code == 422


def test_an_unusable_key_gives_an_error_without_details(client, monkeypatch):
    def fail(db):
        raise ValueError("secret detail")

    monkeypatch.setattr(main.keys, "server_key", fail)
    answer = client.get("/app/proof", params={"challenge": CHALLENGE})
    assert answer.status_code == 503
    assert "secret detail" not in answer.text


def test_the_app_has_its_own_name_in_the_device_list():
    assert main.describe_browser("OnlyGuarderViewer/0.1.0 (Android 13)") == "OnlyGuarder Viewer on Android"
