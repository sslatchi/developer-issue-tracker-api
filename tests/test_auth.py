import jwt

from app.config import settings
from tests.conftest import login, register


def test_first_user_is_admin_and_later_users_are_members(client):
    assert register(client, "first")["role"] == "admin"
    assert register(client, "second")["role"] == "member"


def test_register_rejects_duplicate_email_or_username(client):
    register(client, "sai")
    r = client.post(
        "/auth/register",
        json={"email": "SAI@example.com", "username": "other", "password": "long-enough-1"},
    )
    assert r.status_code == 409


def test_register_validates_input(client):
    r = client.post("/auth/register", json={"email": "not-an-email", "username": "x", "password": "short"})
    assert r.status_code == 422


def test_login_returns_a_valid_jwt(client):
    user = register(client, "sai")
    r = client.post("/auth/login", json={"email": "sai@example.com", "password": "correct-horse-1"})
    assert r.status_code == 200
    body = r.json()
    assert body["token_type"] == "bearer"
    claims = jwt.decode(body["access_token"], settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    assert claims["sub"] == str(user["id"])
    assert claims["role"] == "admin"


def test_login_with_wrong_password_is_401(client):
    register(client, "sai")
    r = client.post("/auth/login", json={"email": "sai@example.com", "password": "wrong-password"})
    assert r.status_code == 401


def test_oauth2_form_login_for_swagger(client):
    register(client, "sai")
    r = client.post("/auth/token", data={"username": "sai@example.com", "password": "correct-horse-1"})
    assert r.status_code == 200
    assert r.json()["access_token"]


def test_me_requires_a_token(client):
    assert client.get("/auth/me").status_code == 401
    assert client.get("/auth/me", headers={"Authorization": "Bearer not.a.jwt"}).status_code == 401


def test_me_returns_current_user(client):
    register(client, "sai")
    r = client.get("/auth/me", headers=login(client, "sai"))
    assert r.status_code == 200
    assert r.json()["username"] == "sai"


def test_expired_token_is_rejected(client):
    user = register(client, "sai")
    expired = jwt.encode({"sub": str(user["id"]), "exp": 1}, settings.jwt_secret, algorithm=settings.jwt_algorithm)
    r = client.get("/auth/me", headers={"Authorization": f"Bearer {expired}"})
    assert r.status_code == 401


def test_role_change_applies_without_new_token(client, users):
    member_h = users["member"]["h"]
    assert client.post("/issues", json={"title": "Works"}, headers=member_h).status_code == 201
    client.patch(f"/users/{users['member']['id']}/role", json={"role": "viewer"}, headers=users["admin"]["h"])
    assert client.post("/issues", json={"title": "Blocked"}, headers=member_h).status_code == 403


def test_last_admin_cannot_be_demoted(client, users):
    r = client.patch(f"/users/{users['admin']['id']}/role", json={"role": "member"}, headers=users["admin"]["h"])
    assert r.status_code == 409


def test_only_admin_can_change_roles(client, users):
    r = client.patch(f"/users/{users['viewer']['id']}/role", json={"role": "admin"}, headers=users["member"]["h"])
    assert r.status_code == 403
