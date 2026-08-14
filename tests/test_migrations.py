import sqlite3

import pytest
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine

from alembic import command
from app.db.base import Base

ROOT = __import__("pathlib").Path(__file__).resolve().parents[1]


def _config(db_path) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    return cfg


@pytest.fixture
def migrated_db(tmp_path, monkeypatch):
    db_path = tmp_path / "migrated.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    command.upgrade(_config(db_path), "head")
    return db_path


def test_migrations_build_a_schema_matching_the_models(migrated_db):
    """Catches model/migration drift: adding a column without a migration fails here."""
    engine = create_engine(f"sqlite:///{migrated_db}")
    try:
        with engine.connect() as conn:
            diffs = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    finally:
        engine.dispose()
    assert diffs == [], f"models and migrations disagree: {diffs}"


def test_full_downgrade_and_reupgrade(migrated_db):
    cfg = _config(migrated_db)
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")


class TestDoorTypeRepair:
    """Migration 0004 relabels door types without moving any data."""

    def _seed_prototype_rows(self, db_path):
        conn = sqlite3.connect(db_path)
        conn.execute("INSERT INTO projects (id, name) VALUES (1, 'T')")
        conn.execute("INSERT INTO floors (id, project_id, floor_number) VALUES (1, 1, '1')")
        conn.execute("INSERT INTO flats (id, floor_id, flat_number) VALUES (1, 1, '101')")
        rows = [
            ("MD", 2100.0, "Measurement", "Pending"),
            ("CB", 2101.0, "Measurement", "Pending"),
            ("MB1", 2102.0, "Measurement", "Pending"),
            ("MB2", 2103.0, "Installation", "Installed"),
            ("MB3", 2104.0, "Measurement", "Delivered"),
            ("CT", 2105.0, "Measurement", "Pending"),
            ("MT1", 2106.0, "Measurement", "Pending"),
            ("MT2", 2107.0, "Measurement", "Pending"),
            ("MT3", 2108.0, "Installation", "Checked & Done"),
        ]
        for code, height, phase, status in rows:
            conn.execute(
                "INSERT INTO doors (flat_id, door_type, height, phase, status) VALUES (?,?,?,?,?)",
                (1, code, height, phase, status),
            )
        conn.commit()
        conn.close()

    def _state(self, db_path):
        conn = sqlite3.connect(db_path)
        rows = dict(conn.execute("SELECT height, door_type FROM doors").fetchall())
        statuses = dict(conn.execute("SELECT height, status FROM doors").fetchall())
        conn.close()
        return rows, statuses

    def test_relabels_without_losing_or_moving_rows(self, tmp_path, monkeypatch):
        db_path = tmp_path / "repair.db"
        monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
        cfg = _config(db_path)

        command.upgrade(cfg, "0002")
        self._seed_prototype_rows(db_path)
        command.upgrade(cfg, "0004")

        labels, statuses = self._state(db_path)

        # Height is the identity of each row; the label attached to it changes.
        assert labels == {
            2100.0: "MD",
            2101.0: "CT",
            2102.0: "GT",
            2103.0: "CB",
            2104.0: "MT",
            2105.0: "MB",
            2106.0: "CT1",
            2107.0: "MB1",
            2108.0: "GB",
        }
        # Installation progress is untouched.
        assert statuses[2103.0] == "Installed"
        assert statuses[2108.0] == "Checked & Done"
        # The bogus measurement-phase delivery is cleared.
        assert statuses[2104.0] == "Pending"

    def test_downgrade_restores_the_original_labels(self, tmp_path, monkeypatch):
        db_path = tmp_path / "roundtrip.db"
        monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
        cfg = _config(db_path)

        command.upgrade(cfg, "0002")
        self._seed_prototype_rows(db_path)
        before, _ = self._state(db_path)

        command.upgrade(cfg, "0004")
        command.downgrade(cfg, "0002")

        after, _ = self._state(db_path)
        assert after == before

    def test_is_a_no_op_on_an_already_correct_database(self, tmp_path, monkeypatch):
        db_path = tmp_path / "clean.db"
        monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
        cfg = _config(db_path)

        command.upgrade(cfg, "0002")
        conn = sqlite3.connect(db_path)
        conn.execute("INSERT INTO projects (id, name) VALUES (1, 'T')")
        conn.execute("INSERT INTO floors (id, project_id, floor_number) VALUES (1, 1, '1')")
        conn.execute("INSERT INTO flats (id, floor_id, flat_number) VALUES (1, 1, '101')")
        # Correct codes that also exist in the prototype's vocabulary.
        for code in ("CT", "CB", "MB1", "MT1"):
            conn.execute(
                "INSERT INTO doors (flat_id, door_type, status) VALUES (?,?,'Delivered')", (1, code)
            )
        conn.commit()
        conn.close()

        command.upgrade(cfg, "0004")

        conn = sqlite3.connect(db_path)
        labels = sorted(r[0] for r in conn.execute("SELECT door_type FROM doors"))
        statuses = {r[0] for r in conn.execute("SELECT status FROM doors")}
        conn.close()

        assert labels == ["CB", "CT", "MB1", "MT1"], "a correct database must not be remapped"
        assert statuses == {"Delivered"}, "real deliveries must be preserved"
