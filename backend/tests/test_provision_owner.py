from datetime import datetime, timezone
from io import StringIO
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session as OrmSession

from app.models import Business, User
from app.services.auth import verify_password
from app.services.provision_owner import (
    ProvisioningError,
    main,
    provision_first_owner,
)


def _new_business(db: OrmSession, *, deleted: bool = False) -> Business:
    business = Business(
        name="Owner provisioning test business",
        deleted_at=datetime.now(timezone.utc) if deleted else None,
    )
    db.add(business)
    db.commit()
    db.refresh(business)
    return business


def _add_user(
    db: OrmSession,
    business: Business,
    *,
    email: str,
    role: str = "owner",
) -> User:
    user = User(
        business_id=business.id,
        email=email,
        full_name="Existing Owner",
        role=role,
        hashed_password="$argon2id$existing-placeholder-hash",
        is_active=True,
    )
    db.add(user)
    db.commit()
    return user


def _run_cli(db, business_id, email, full_name, passwords):
    prompts = iter(passwords)
    stdout = StringIO()
    stderr = StringIO()
    result = main(
        [
            "--business-id",
            str(business_id),
            "--email",
            email,
            "--full-name",
            full_name,
        ],
        session_factory=lambda: db,
        password_prompt=lambda _prompt: next(prompts),
        stdout=stdout,
        stderr=stderr,
    )
    return result, stdout.getvalue(), stderr.getvalue()


def test_cli_creates_argon2id_owner_for_selected_business_without_secrets(db_session):
    business = _new_business(db_session)
    business_id = business.id
    password = "provisioned owner password"

    result, output, error = _run_cli(
        db_session,
        business_id,
        "  OWNER@EXAMPLE.TEST  ",
        "  First Owner  ",
        [password, password],
    )

    assert result == 0
    assert error == ""
    owner = db_session.scalar(select(User).where(User.business_id == business_id))
    assert owner is not None
    assert owner.role == "owner"
    assert owner.is_active is True
    assert owner.email == "owner@example.test"
    assert owner.full_name == "First Owner"
    assert owner.hashed_password.startswith("$argon2id$")
    assert verify_password(password, owner.hashed_password)
    assert str(owner.id) in output
    assert str(business_id) in output
    assert password not in output
    assert owner.hashed_password not in output
    assert "password" not in output.casefold()


def test_cli_rejects_incorrect_password_confirmation_without_writing(db_session):
    business = _new_business(db_session)

    result, output, error = _run_cli(
        db_session,
        business.id,
        "owner@example.test",
        "First Owner",
        ["first secret", "different secret"],
    )

    assert result == 1
    assert "does not match" in error
    assert output == ""
    assert db_session.scalar(select(func.count()).select_from(User)) == 0
    assert "first secret" not in error
    assert "different secret" not in error


@pytest.mark.parametrize("business_id", ["not-a-uuid", str(uuid4())])
def test_provisioning_rejects_invalid_or_nonexistent_business_id(db_session, business_id):
    with pytest.raises(ProvisioningError):
        provision_first_owner(
            db_session,
            business_id=business_id,
            email="owner@example.test",
            full_name="First Owner",
            password="first owner password",
            password_confirmation="first owner password",
        )

    assert db_session.scalar(select(func.count()).select_from(User)) == 0


def test_provisioning_rejects_deleted_business(db_session):
    business = _new_business(db_session, deleted=True)

    with pytest.raises(ProvisioningError, match="deleted"):
        provision_first_owner(
            db_session,
            business_id=business.id,
            email="owner@example.test",
            full_name="First Owner",
            password="first owner password",
            password_confirmation="first owner password",
        )

    assert db_session.scalar(select(func.count()).select_from(User)) == 0


def test_provisioning_rejects_case_insensitive_duplicate_email(db_session):
    business = _new_business(db_session)
    _add_user(db_session, business, email="Existing@Example.test", role="member")

    with pytest.raises(ProvisioningError, match="email already exists"):
        provision_first_owner(
            db_session,
            business_id=business.id,
            email="existing@example.test",
            full_name="First Owner",
            password="first owner password",
            password_confirmation="first owner password",
        )

    assert db_session.scalar(select(func.count()).select_from(User)) == 1


def test_provisioning_rejects_existing_and_ambiguous_owner_records(db_session):
    business = _new_business(db_session)
    _add_user(db_session, business, email="existing-owner@example.test")

    with pytest.raises(ProvisioningError, match="already has an owner"):
        provision_first_owner(
            db_session,
            business_id=business.id,
            email="new-owner@example.test",
            full_name="Second Owner",
            password="first owner password",
            password_confirmation="first owner password",
        )

    _add_user(db_session, business, email="another-owner@example.test")
    with pytest.raises(ProvisioningError, match="multiple owner records"):
        provision_first_owner(
            db_session,
            business_id=business.id,
            email="third-owner@example.test",
            full_name="Third Owner",
            password="first owner password",
            password_confirmation="first owner password",
        )

    assert db_session.scalar(select(func.count()).select_from(User)) == 2


def test_provisioning_rolls_back_database_write_failure(db_session, monkeypatch):
    business = _new_business(db_session)
    business_id = business.id

    def failed_flush():
        raise SQLAlchemyError("simulated persistence failure")

    monkeypatch.setattr(db_session, "flush", failed_flush)
    with pytest.raises(ProvisioningError, match="Database operation failed"):
        provision_first_owner(
            db_session,
            business_id=business_id,
            email="owner@example.test",
            full_name="First Owner",
            password="first owner password",
            password_confirmation="first owner password",
        )

    monkeypatch.undo()
    assert db_session.scalar(select(func.count()).select_from(User)) == 0


def test_cli_rejects_password_argument_without_echoing_it(capsys):
    exposed_password = "never-print-this-value"
    with pytest.raises(SystemExit) as exc:
        main(["--password", exposed_password])

    assert exc.value.code == 2
    captured = capsys.readouterr()
    assert exposed_password not in captured.out
    assert exposed_password not in captured.err
