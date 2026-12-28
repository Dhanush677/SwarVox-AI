import argparse
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.session import SessionLocal
from app.models import Business
from app.services.bootstrap import (
    DEMO_MARKER_KEY,
    DEMO_MARKER_VALUE,
    VERIFIED_DEMO_BUSINESS_ID,
)


def adopt_verified_demo_business(db: Session) -> Business:
    """Add the demo marker to the verified business, with strict preconditions."""
    try:
        businesses = list(
            db.scalars(
                select(Business)
                .where(Business.id == VERIFIED_DEMO_BUSINESS_ID)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        if len(businesses) != 1:
            raise RuntimeError(
                "Expected exactly one verified demo business row; found "
                f"{len(businesses)}"
            )

        business = businesses[0]
        settings = business.settings
        if not isinstance(settings, dict):
            raise RuntimeError("Verified business settings must be a JSON object")

        if (
            DEMO_MARKER_KEY in settings
            and settings[DEMO_MARKER_KEY] != DEMO_MARKER_VALUE
        ):
            raise RuntimeError("Verified business already has a conflicting marker")

        other_marked_count = db.scalar(
            select(func.count())
            .select_from(Business)
            .where(
                Business.id != VERIFIED_DEMO_BUSINESS_ID,
                Business.settings[DEMO_MARKER_KEY].as_string() == DEMO_MARKER_VALUE,
            )
        )
        if other_marked_count:
            raise RuntimeError("Another business already has the demo marker")

        updated_settings = dict(settings)
        updated_settings[DEMO_MARKER_KEY] = DEMO_MARKER_VALUE
        business.settings = updated_settings
        db.commit()
        db.refresh(business)
        return business
    except Exception:
        db.rollback()
        raise


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Explicitly adopt the verified SwarVox demo business."
    )
    parser.add_argument(
        "--confirm-business-id",
        required=True,
        type=UUID,
        help="Must exactly match the verified business ID to enable this write.",
    )
    args = parser.parse_args()
    if args.confirm_business_id != VERIFIED_DEMO_BUSINESS_ID:
        parser.error("business ID does not match the verified adoption target")

    db = SessionLocal()
    try:
        business = adopt_verified_demo_business(db)
        print(
            f"Adopted business {business.id}; "
            f"{DEMO_MARKER_KEY}={business.settings[DEMO_MARKER_KEY]}"
        )
    finally:
        db.close()


if __name__ == "__main__":
    main()
