"""ProjectSummary must carry the project's own fields through, not just the
roll-up counts. Regression test: build_summary once constructed ProjectSummary
field-by-field and silently dropped the contact/default-price fields to their
None defaults instead of the project's actual values."""

from app.models import Project
from app.services import project_service


def test_summary_includes_contact_and_default_price_fields(db_session):
    project = Project(
        name="Tower",
        location="Andheri West, Mumbai",
        address="123 Test Street",
        phone="+91 9876543210",
        map_link="https://maps.google.com/?q=x",
        default_polish_price_paise=5_000,
        default_mortise_price_paise=3_000,
    )
    db_session.add(project)
    db_session.commit()
    db_session.refresh(project)
    # build_summary expects a project loaded with its structure relationships.
    project.floors = []

    summary = project_service.build_summary(project)

    assert summary.location == "Andheri West, Mumbai"
    assert summary.address == "123 Test Street"
    assert summary.phone == "+91 9876543210"
    assert summary.map_link == "https://maps.google.com/?q=x"
    assert summary.default_polish_price_paise == 5_000
    assert summary.default_mortise_price_paise == 3_000
