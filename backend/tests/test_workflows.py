from app.models import Agent, Business


def _add_agent(db, business, name="Tenant agent"):
    agent = Agent(
        business_id=business.id,
        name=name,
        system_instructions="Test agent instructions",
    )
    db.add(agent)
    db.commit()
    return agent


def test_create_workflow_returns_created_workflow(authenticated_client, db_session):
    client, _user, business, headers = authenticated_client
    agent = _add_agent(db_session, business)
    response = client.post(
        "/api/v1/workflows",
        headers=headers,
        json={
            "name": "New lead follow-up",
            "trigger": "lead.created",
            "action": "outbound_call",
            "agent_id": str(agent.id),
            "timing": "immediate",
            "config": {"objective": "Confirm the enquiry."},
            "enabled": True,
        },
    )
    assert response.status_code == 201
    created = response.json()
    assert created["name"] == "New lead follow-up"
    assert created["agent_id"] == str(agent.id)
    assert client.get("/api/v1/workflows").json() == [created]


def test_create_workflow_rejects_unsupported_values_and_missing_fields(
    authenticated_client,
):
    client, _user, _business, headers = authenticated_client
    valid_payload = {
        "name": "Unsupported workflow",
        "trigger": "customer.created",
        "action": "outbound_call",
        "timing": "immediate",
    }
    assert client.post("/api/v1/workflows", headers=headers, json=valid_payload).status_code == 422
    assert client.post("/api/v1/workflows", headers=headers, json={"name": "Missing fields"}).status_code == 422
    with_business_id = {
        "name": "Attempted tenant override",
        "trigger": "lead.created",
        "action": "outbound_call",
        "business_id": "00000000-0000-0000-0000-000000000001",
    }
    assert client.post(
        "/api/v1/workflows", headers=headers, json=with_business_id
    ).status_code == 422


def test_create_workflow_rejects_agent_from_another_business(
    authenticated_client, db_session
):
    client, _user, _business, headers = authenticated_client
    other_business = Business(name="Other tenant")
    db_session.add(other_business)
    db_session.flush()
    other_agent = _add_agent(db_session, other_business, "Other tenant agent")

    response = client.post(
        "/api/v1/workflows",
        headers=headers,
        json={
            "name": "Cross tenant workflow",
            "trigger": "lead.created",
            "action": "outbound_call",
            "agent_id": str(other_agent.id),
        },
    )
    assert response.status_code == 404
    assert response.json() == {"detail": "Agent not found"}
    assert client.get("/api/v1/workflows").json() == []


def test_workflow_mutations_require_authentication(client):
    response = client.post(
        "/api/v1/workflows",
        json={"name": "No access", "trigger": "lead.created", "action": "outbound_call"},
    )
    assert response.status_code == 401
