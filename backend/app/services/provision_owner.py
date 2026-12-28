"""Provision the initial owner for one explicitly identified business.

Run from ``backend`` with:
    python -m app.services.provision_owner --business-id UUID --email EMAIL --full-name NAME

Password entry is interactive and hidden. PostgreSQL advisory and business-row
locks serialize concurrent runs of this command. SQLite does not provide the
same locking guarantees, and direct database writers must use equivalent locks.
"""

import argparse
import getpass
import hashlib
import sys
import warnings
from uuid import UUID

from pydantic import SecretStr, ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session as DbSession

from app.database.session import SessionLocal
from app.models import Business, User
from app.schemas.auth import LoginRequest
from app.services.auth import hash_password


class ProvisioningError(Exception):
    """Safe, user-facing owner provisioning failure."""


class _SafeArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        del message
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: invalid arguments\n")


def _prompt_hidden_password(prompt: str) -> str:
    if not sys.stdin.isatty():
        raise ProvisioningError("An interactive terminal is required for password entry")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            return getpass.getpass(prompt)
    except (getpass.GetPassWarning, EOFError, OSError):
        raise ProvisioningError("Unable to read a hidden password from the terminal") from None


def _normalize_inputs(
    business_id: UUID | str,
    email: str,
    full_name: str,
    password: str,
    password_confirmation: str,
) -> tuple[UUID, str, str, str]:
    try:
        parsed_business_id = (
            business_id if isinstance(business_id, UUID) else UUID(str(business_id))
        )
    except (ValueError, TypeError, AttributeError):
        raise ProvisioningError("Business ID must be a valid UUID") from None

    name = full_name.strip() if isinstance(full_name, str) else ""
    if not name or len(name) > 255:
        raise ProvisioningError("Owner full name must contain 1 to 255 characters")
    if password != password_confirmation:
        raise ProvisioningError("Password confirmation does not match")

    try:
        validated = LoginRequest(email=email, password=SecretStr(password))
    except (ValidationError, TypeError):
        raise ProvisioningError("Owner email or password does not meet the required format") from None

    return (
        parsed_business_id,
        validated.email.casefold(),
        name,
        validated.password.get_secret_value(),
    )


def _lock_email_on_postgresql(db: DbSession, normalized_email: str) -> None:
    if db.get_bind().dialect.name != "postgresql":
        return
    lock_id = int.from_bytes(
        hashlib.sha256(normalized_email.encode("ascii")).digest()[:8],
        byteorder="big",
        signed=True,
    )
    db.execute(select(func.pg_advisory_xact_lock(lock_id)))


def provision_first_owner(
    db: DbSession,
    *,
    business_id: UUID | str,
    email: str,
    full_name: str,
    password: str,
    password_confirmation: str,
) -> User:
    """Create one active owner for an existing business in a single transaction.

    On PostgreSQL, a normalized-email advisory lock and a business row lock
    serialize concurrent invocations of this command. The service does not
    provide that guarantee for SQLite or for writers that bypass these locks.
    """
    try:
        parsed_business_id, normalized_email, name, plain_password = _normalize_inputs(
            business_id, email, full_name, password, password_confirmation
        )

        _lock_email_on_postgresql(db, normalized_email)

        business_statement = select(Business).where(Business.id == parsed_business_id)
        if db.get_bind().dialect.name == "postgresql":
            business_statement = business_statement.with_for_update()
        business = db.scalar(business_statement)
        if business is None:
            raise ProvisioningError("No business exists with the specified ID")
        if business.deleted_at is not None:
            raise ProvisioningError("The specified business is deleted and cannot receive an owner")

        email_matches = list(
            db.scalars(
                select(User).where(func.lower(User.email) == normalized_email)
            )
        )
        if len(email_matches) > 1:
            raise ProvisioningError(
                "Multiple existing users match this email; resolve the conflict before provisioning"
            )
        if email_matches:
            raise ProvisioningError("A user with this email already exists")

        owners = list(
            db.scalars(
                select(User).where(
                    User.business_id == parsed_business_id,
                    User.role == "owner",
                )
            )
        )
        if len(owners) > 1:
            raise ProvisioningError(
                "The business has multiple owner records; resolve the conflict before provisioning"
            )
        if owners:
            raise ProvisioningError("The business already has an owner")

        try:
            password_hash = hash_password(plain_password)
        except ValueError:
            raise ProvisioningError("Password is empty, invalid, or exceeds the supported length") from None

        owner = User(
            business_id=parsed_business_id,
            email=normalized_email,
            full_name=name,
            role="owner",
            hashed_password=password_hash,
            is_active=True,
        )
        db.add(owner)
        db.flush()
        db.commit()
        return owner
    except ProvisioningError:
        db.rollback()
        raise
    except SQLAlchemyError:
        db.rollback()
        raise ProvisioningError("Database operation failed; no account was provisioned") from None
    except Exception:
        db.rollback()
        raise


def _argument_parser() -> argparse.ArgumentParser:
    parser = _SafeArgumentParser(
        description="Provision an owner for one explicitly identified existing business.",
        allow_abbrev=False,
    )
    parser.add_argument("--business-id", required=True, type=UUID)
    parser.add_argument("--email", required=True)
    parser.add_argument("--full-name", required=True)
    return parser


def main(
    argv: list[str] | None = None,
    *,
    session_factory=SessionLocal,
    password_prompt=_prompt_hidden_password,
    stdout=None,
    stderr=None,
) -> int:
    out = stdout if stdout is not None else sys.stdout
    err = stderr if stderr is not None else sys.stderr
    args = _argument_parser().parse_args(argv)

    try:
        password = password_prompt("Owner password: ")
        confirmation = password_prompt("Confirm owner password: ")
        db = session_factory()
    except ProvisioningError as exc:
        print(str(exc), file=err)
        return 1
    except Exception:
        print("Unable to start owner provisioning", file=err)
        return 1

    try:
        owner = provision_first_owner(
            db,
            business_id=args.business_id,
            email=args.email,
            full_name=args.full_name,
            password=password,
            password_confirmation=confirmation,
        )
        print(
            f"Owner provisioned successfully: user_id={owner.id} business_id={owner.business_id}",
            file=out,
        )
        return 0
    except ProvisioningError as exc:
        print(str(exc), file=err)
        return 1
    except Exception:
        db.rollback()
        print("Owner provisioning failed due to an internal error", file=err)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
