import os
import tempfile
from pathlib import Path

import pytest

os.environ["ENV"] = "test"
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-not-used-in-production-0123456789")

# Point the application settings at a throwaway file before anything imports
# them. Settings are cached at first import, so without this a stray call that
# falls back to the configured default would operate on the real erp.db.
_SAFE_DB = Path(tempfile.mkdtemp(prefix="erp-tests-")) / "unused.db"
os.environ["DATABASE_URL"] = f"sqlite:///{_SAFE_DB}"

from app.domain.excel.reader import ZipGuardConfig  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"
PASSWORD = "correct-horse-battery-staple"


@pytest.fixture(scope="session")
def guard_config() -> ZipGuardConfig:
    return ZipGuardConfig(
        max_entries=100,
        max_uncompressed_bytes=50 * 1024 * 1024,
        max_compression_ratio=100,
        max_rows=5000,
        max_cols=100,
    )


@pytest.fixture(scope="session")
def planner_building_bytes() -> bytes:
    """Real planner export: stride-2 doors, 'No of doors'/'Floor no.' lead columns,
    'N.A' for types absent on a flat (7-door vs 5-door flats)."""
    return (FIXTURES / "planner-building-plan.xlsx").read_bytes()


@pytest.fixture(scope="session")
def planner_building_qty_bytes() -> bytes:
    """Real planner export: stride-3 doors with a Qty column and novel type codes
    (MB2/MB3/MT2/MT3) that are not in the catalog."""
    return (FIXTURES / "planner-building-plan-qty.xlsx").read_bytes()


@pytest.fixture(scope="session")
def planner_frame_bytes() -> bytes:
    """Real planner export: frames with Wall Width/Height/Width, flat in column 1,
    'N.A' where a frame type is absent for a flat."""
    return (FIXTURES / "planner-frame-report.xlsx").read_bytes()


@pytest.fixture(scope="session")
def planner_dispatch_bytes() -> bytes:
    """Real planner dispatch report: a merged title row ('Dispatch Report (Door
    wise) | WO-...'), a blank row, header 'Sr No / Flat No / Door / Height /
    Width / Qty / Dispatch Date', text dates as DD-MM-YYYY, a repeated flat
    number across consecutive door types, and a 'Total' footer row."""
    return (FIXTURES / "planner-dispatch-doors.xlsx").read_bytes()


# --- application fixtures ----------------------------------------------------


@pytest.fixture
def engine(tmp_path):
    from sqlalchemy import create_engine

    from app.db.base import Base

    eng = create_engine(f"sqlite:///{tmp_path}/test.db", connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    try:
        yield eng
    finally:
        eng.dispose()


@pytest.fixture
def db_session(engine):
    from sqlalchemy.orm import sessionmaker

    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client(engine, db_session):
    from fastapi.testclient import TestClient

    from app.db.session import get_db
    from app.main import app

    app.dependency_overrides[get_db] = lambda: db_session
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def _make_user(db_session, username: str, role: str):
    from app.core.security import hash_password
    from app.models import User

    user = User(
        username=username,
        email=f"{username}@example.test",
        role=role,
        hashed_password=hash_password(PASSWORD),
        is_active=True,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


@pytest.fixture
def staff_user(db_session):
    from app.domain.enums import Role

    return _make_user(db_session, "staff", Role.SITE_STAFF)


@pytest.fixture
def supervisor_user(db_session):
    from app.domain.enums import Role

    return _make_user(db_session, "supervisor", Role.SUPERVISOR)


@pytest.fixture
def admin_user(db_session):
    from app.domain.enums import Role

    return _make_user(db_session, "admin", Role.ADMIN)


def _sign_in(client, username: str):
    from app.api.auth_deps import CSRF_COOKIE, CSRF_HEADER

    r = client.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200, r.text
    # Mirror what the browser client does: echo the CSRF cookie back as a header.
    client.headers[CSRF_HEADER] = client.cookies.get(CSRF_COOKIE)
    return client


@pytest.fixture
def staff_client(client, staff_user):
    return _sign_in(client, "staff")


@pytest.fixture
def supervisor_client(client, supervisor_user):
    return _sign_in(client, "supervisor")


@pytest.fixture
def admin_client(client, admin_user):
    return _sign_in(client, "admin")


@pytest.fixture(autouse=True, scope="session")
def _guard_real_database():
    """Fail loudly if a test ever points the app at the production database."""
    from app.core.config import settings

    real = (Path(__file__).resolve().parents[1] / "data" / "erp.db").as_posix()
    assert real not in settings.DATABASE_URL, (
        f"tests are configured against the real database ({settings.DATABASE_URL})"
    )
    yield
