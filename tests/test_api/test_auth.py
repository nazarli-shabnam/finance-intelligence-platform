"""Auth endpoint tests."""

CREDS = {"email": "User@Example.com", "password": "correct-horse-battery"}


async def _register(client):
    return await client.post("/api/v1/auth/register", json=CREDS)


async def _login(client, password=CREDS["password"]):
    return await client.post(
        "/api/v1/auth/login", data={"username": CREDS["email"], "password": password}
    )


async def test_register_ok_and_email_normalized(client):
    r = await _register(client)
    assert r.status_code == 201
    assert r.json()["email"] == "user@example.com"
    assert "password" not in r.text


async def test_register_duplicate_email_conflict(client):
    await _register(client)
    r = await _register(client)
    assert r.status_code == 409


async def test_register_short_password_rejected(client):
    r = await client.post("/api/v1/auth/register", json={"email": "a@b.com", "password": "short"})
    assert r.status_code == 422


async def test_login_ok(client):
    await _register(client)
    r = await _login(client)
    assert r.status_code == 200
    assert {"access_token", "refresh_token"} <= r.json().keys()


async def test_login_wrong_password(client):
    await _register(client)
    assert (await _login(client, "wrong-password")).status_code == 401


async def test_login_unknown_user(client):
    assert (await _login(client)).status_code == 401


async def test_me_requires_token(client):
    assert (await client.get("/api/v1/auth/me")).status_code == 401


async def test_me_with_access_token(client):
    await _register(client)
    token = (await _login(client)).json()["access_token"]
    r = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    assert r.json()["email"] == "user@example.com"


async def test_refresh_token_not_accepted_as_access(client):
    await _register(client)
    refresh = (await _login(client)).json()["refresh_token"]
    r = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {refresh}"})
    assert r.status_code == 401


async def test_refresh_issues_new_tokens(client):
    await _register(client)
    refresh = (await _login(client)).json()["refresh_token"]
    r = await client.post("/api/v1/auth/refresh", json={"refresh_token": refresh})
    assert r.status_code == 200
    access = r.json()["access_token"]
    assert (
        await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {access}"})
    ).status_code == 200


async def test_access_token_not_accepted_for_refresh(client):
    await _register(client)
    access = (await _login(client)).json()["access_token"]
    r = await client.post("/api/v1/auth/refresh", json={"refresh_token": access})
    assert r.status_code == 401
