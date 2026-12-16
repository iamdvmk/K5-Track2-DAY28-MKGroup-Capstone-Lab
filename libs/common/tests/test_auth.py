import time
import jwt
import pytest

from day28_common import auth, roles

SECRET = "x" * 32


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", SECRET)


def test_roundtrip():
    c = auth.verify(auth.issue("analyst", "analyst"))
    assert c["sub"] == "analyst" and c["role"] == "analyst"


def test_expired():
    tok = jwt.encode({"iss": "vin-day28", "sub": "a", "role": "viewer", "iat": 1, "exp": 2}, SECRET, "HS256")
    with pytest.raises(auth.AuthError):
        auth.verify(tok)


def test_wrong_issuer():
    now = int(time.time())
    tok = jwt.encode({"iss": "khac", "sub": "a", "role": "viewer", "iat": now, "exp": now + 60}, SECRET, "HS256")
    with pytest.raises(auth.AuthError):
        auth.verify(tok)


def test_alg_none_rejected():
    now = int(time.time())
    tok = jwt.encode({"iss": "vin-day28", "sub": "a", "role": "admin", "iat": now, "exp": now + 60}, None, algorithm="none")
    with pytest.raises(auth.AuthError):
        auth.verify(tok)


def test_unknown_role():
    now = int(time.time())
    tok = jwt.encode({"iss": "vin-day28", "sub": "a", "role": "root", "iat": now, "exp": now + 60}, SECRET, "HS256")
    with pytest.raises(auth.Forbidden):
        auth.verify(tok)


def test_matrix():
    assert not roles.can_use("viewer", "read_erp")
    assert not roles.can_use("viewer", "create_credit_request")
    assert roles.can_use("research", "search_documents")
    assert not roles.can_use("research", "read_crm")
    assert roles.allowed_min_roles("viewer") == ["viewer"]
    assert roles.allowed_min_roles("admin") == ["viewer", "analyst", "admin"]
