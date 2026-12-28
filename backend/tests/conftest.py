import os

# Keep the foundation test suite independent of a developer's local services.
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["ENVIRONMENT"] = "test"

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from app.database.base import Base


@pytest.fixture
def db_session():
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with test_engine.connect() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=ON")
    Base.metadata.create_all(bind=test_engine)
    session = Session(bind=test_engine)
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=test_engine)
        test_engine.dispose()


@pytest.fixture
def authenticated_client(db_session):
    from app.api.deps import get_db
    from app.core.config import get_settings
    from app.main import app
    from app.models import Business, User
    from app.services.auth import create_csrf_token, create_session, hash_password

    business = Business(name="Authenticated test business")
    db_session.add(business)
    db_session.flush()
    user = User(
        business_id=business.id,
        email="dashboard-owner@example.test",
        full_name="Dashboard Owner",
        hashed_password=hash_password("test dashboard password"),
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    token = create_session(db_session, user)
    db_session.commit()

    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app, base_url="https://testserver")
    settings = get_settings()
    client.cookies.set(settings.session_cookie_name, token)
    headers = {
        "Origin": "http://localhost:5173",
        "X-CSRF-Token": create_csrf_token(token, settings.csrf_signing_secret),
    }
    try:
        yield client, user, business, headers
    finally:
        client.close()
        app.dependency_overrides.clear()


@pytest.fixture
def client(db_session):
    from app.api.deps import get_db
    from app.main import app

    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    test_client = TestClient(app, base_url="https://testserver")
    try:
        yield test_client
    finally:
        test_client.close()
        app.dependency_overrides.clear()
