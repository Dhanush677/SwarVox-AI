def test_get_business_profile_returns_authenticated_business(authenticated_client):
    client, _user, business, _headers = authenticated_client
    response = client.get("/api/v1/business/profile")
    assert response.status_code == 200
    assert response.json()["id"] == str(business.id)
    assert response.json()["name"] == business.name


def test_patch_business_name_requires_csrf_and_preserves_other_fields(authenticated_client):
    client, _user, business, headers = authenticated_client
    original = client.get("/api/v1/business/profile").json()

    missing_csrf = client.patch(
        "/api/v1/business/profile", json={"name": "Should Not Apply"},
        headers={"Origin": headers["Origin"]},
    )
    response = client.patch(
        "/api/v1/business/profile",
        json={"name": "Northstar Service Group"},
        headers=headers,
    )
    updated = client.get("/api/v1/business/profile").json()

    assert missing_csrf.status_code == 403
    assert response.status_code == 200
    assert updated["name"] == "Northstar Service Group"
    assert updated["id"] == original["id"] == str(business.id)
    assert updated["timezone"] == original["timezone"]
    assert updated["phone_number"] == original["phone_number"]
    assert updated["settings"] == original["settings"]


def test_profile_requires_authentication(client):
    assert client.get("/api/v1/business/profile").status_code == 401
    assert client.patch(
        "/api/v1/business/profile", json={"name": "No access"}
    ).status_code == 401
