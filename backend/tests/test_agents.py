from app.models import Agent


def test_list_agents_returns_only_authenticated_business_agents(authenticated_client, db_session):
    client, _user, business, _headers = authenticated_client
    db_session.add(
        Agent(
            business_id=business.id,
            name="Owner tenant agent",
            system_instructions="Private instructions",
        )
    )
    db_session.commit()

    response = client.get("/api/v1/agents")

    assert response.status_code == 200
    assert [item["name"] for item in response.json()] == ["Owner tenant agent"]
    assert "system_instructions" not in response.text


def test_agents_require_authentication(client):
    assert client.get("/api/v1/agents").status_code == 401
