"""Authentication endpoint tests."""


def test_register_and_login(client):
    response = client.post(
        "/api/auth/register",
        json={"name": "Bob", "email": "bob@test.com", "password": "password123"},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["access_token"]
    assert body["user"]["email"] == "bob@test.com"
    assert body["user"]["role"] == "candidate"
    assert "password_hash" not in body["user"]

    login = client.post(
        "/api/auth/login",
        json={"email": "bob@test.com", "password": "password123"},
    )
    assert login.status_code == 200
    assert login.json()["access_token"]


def test_register_duplicate_email(client):
    payload = {"name": "Carol", "email": "carol@test.com", "password": "password123"}
    assert client.post("/api/auth/register", json=payload).status_code == 201
    duplicate = client.post("/api/auth/register", json=payload)
    assert duplicate.status_code == 409


def test_login_wrong_password(client):
    client.post(
        "/api/auth/register",
        json={"name": "Dan", "email": "dan@test.com", "password": "password123"},
    )
    response = client.post("/api/auth/login", json={"email": "dan@test.com", "password": "nope1234"})
    assert response.status_code == 401


def test_login_unknown_email(client):
    response = client.post("/api/auth/login", json={"email": "ghost@test.com", "password": "whatever1"})
    assert response.status_code == 401


def test_weak_password_rejected(client):
    response = client.post(
        "/api/auth/register", json={"name": "Eve", "email": "eve@test.com", "password": "short"}
    )
    assert response.status_code == 422


def test_me_requires_auth(client):
    assert client.get("/api/auth/me").status_code == 401


def test_me_returns_profile(client, candidate_headers):
    response = client.get("/api/auth/me", headers=candidate_headers)
    assert response.status_code == 200
    assert response.json()["email"] == candidate_headers["_email"]


def test_me_with_invalid_token(client):
    response = client.get("/api/auth/me", headers={"Authorization": "Bearer not-a-jwt"})
    assert response.status_code == 401


def test_register_role_cannot_be_elevated(client):
    response = client.post(
        "/api/auth/register",
        json={"name": "Hacker", "email": "hacker@test.com", "password": "password123", "role": "admin"},
    )
    # the schema only admits 'candidate'; asserting a 422 means it cannot elevate
    assert response.status_code == 422 or response.json()["user"]["role"] == "candidate"