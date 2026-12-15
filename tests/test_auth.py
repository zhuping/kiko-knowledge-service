def test_admin_login_uses_configured_account(client):
    client.cookies.clear()

    wrong = client.post(
        "/api/v1/admin/login",
        json={"username": "无问", "password": "wrong"},
    )
    assert wrong.status_code == 401
    assert client.get("/api/v1/admin/me").status_code == 401

    login = client.post(
        "/api/v1/admin/login",
        json={"username": "无问", "password": "test-only-password"},
    )
    assert login.status_code == 200
    assert login.json()["data"]["roles"] == ["admin"]
    assert client.get("/api/v1/admin/me").status_code == 200

    assert client.post("/api/v1/admin/logout").status_code == 200
    assert client.get("/api/v1/admin/me").status_code == 401


def test_admin_login_is_rate_limited(client):
    client.app.state.settings.admin_login_attempt_limit = 2
    client.app.state.settings.admin_login_window_seconds = 60
    client.cookies.clear()

    for _ in range(2):
        response = client.post(
            "/api/v1/admin/login",
            json={"username": "无问", "password": "wrong"},
        )
        assert response.status_code == 401

    limited = client.post(
        "/api/v1/admin/login",
        json={"username": "无问", "password": "wrong"},
    )
    assert limited.status_code == 429
