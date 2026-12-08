import os

# Cheap hashing keeps the suite fast. Must be set before the app is imported.
os.environ.setdefault("BCRYPT_ROUNDS", "4")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db, make_engine
from app.main import create_app

# CI sets TEST_DATABASE_URL to a real PostgreSQL service. Locally the tests
# fall back to an in-memory SQLite database so they run with no setup.
TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")


@pytest.fixture()
def engine():
    if TEST_DATABASE_URL:
        eng = make_engine(TEST_DATABASE_URL)
    else:
        eng = make_engine("sqlite://", poolclass=StaticPool)
    Base.metadata.drop_all(eng)
    Base.metadata.create_all(eng)
    yield eng
    Base.metadata.drop_all(eng)
    eng.dispose()


@pytest.fixture()
def client(engine):
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    app = create_app(create_tables=False)

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c


def register(client, username: str, password: str = "correct-horse-1") -> dict:
    r = client.post(
        "/auth/register",
        json={"email": f"{username}@example.com", "username": username, "password": password},
    )
    assert r.status_code == 201, r.text
    return r.json()


def login(client, username: str, password: str = "correct-horse-1") -> dict:
    r = client.post("/auth/login", json={"email": f"{username}@example.com", "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture()
def users(client):
    """Three signed-in users: an admin (first to register), a member and a viewer."""
    admin = register(client, "sai")
    member = register(client, "maya")
    viewer = register(client, "jordan")
    admin_h = login(client, "sai")
    r = client.patch(f"/users/{viewer['id']}/role", json={"role": "viewer"}, headers=admin_h)
    assert r.status_code == 200, r.text
    return {
        "admin": {"id": admin["id"], "h": admin_h},
        "member": {"id": member["id"], "h": login(client, "maya")},
        "viewer": {"id": viewer["id"], "h": login(client, "jordan")},
    }
