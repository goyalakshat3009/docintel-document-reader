import time

import jwt

from app.config import settings


def test_register_login_and_me(client):
    r = client.post("/register", json={"email": "Alice@Example.com", "password": "password123"})
    assert r.status_code == 201 and r.json()["email"] == "alice@example.com"  # emails are lower-cased

    token = client.post("/login", data={"username": "alice@example.com", "password": "password123"}).json()["access_token"]
    me = client.get("/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200 and me.json()["email"] == "alice@example.com"


def test_same_email_cannot_register_twice(client):
    body = {"email": "twice@example.com", "password": "password123"}
    assert client.post("/register", json=body).status_code == 201
    assert client.post("/register", json=body).status_code == 409


def test_bad_registration_input_is_rejected(client):
    assert client.post("/register", json={"email": "not-an-email", "password": "password123"}).status_code == 422
    assert client.post("/register", json={"email": "short@example.com", "password": "short"}).status_code == 422
    assert client.post("/register", json={"email": "long@example.com", "password": "x" * 100}).status_code == 422


def test_wrong_password_and_unknown_user_get_the_same_error(client):
    client.post("/register", json={"email": "bob@example.com", "password": "password123"})
    wrong = client.post("/login", data={"username": "bob@example.com", "password": "nope-nope-nope"})
    unknown = client.post("/login", data={"username": "nobody@example.com", "password": "password123"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()  # does not reveal which emails exist


def test_protected_routes_need_a_valid_token(client):
    assert client.get("/me").status_code == 401
    assert client.get("/documents").status_code == 401
    assert client.post("/ask", json={"question": "hi"}).status_code == 401
    assert client.get("/me", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_expired_and_wrongly_signed_tokens_are_rejected(client, user):
    user_id, _ = user
    expired = jwt.encode({"sub": user_id, "exp": int(time.time()) - 10}, settings.jwt_secret, algorithm="HS256")
    forged = jwt.encode({"sub": user_id, "exp": int(time.time()) + 600}, "x" * 40, algorithm="HS256")
    for token in (expired, forged):
        assert client.get("/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
