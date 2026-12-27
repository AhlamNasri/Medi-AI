"""Tests des filtres et autorisations du planning secrétaire."""
from src.db import database
from src.db.database import connect
from src.db.seed import seed
from src.security.auth import authenticate
from src.tools.secretary import get_secretary_planning


def _setup_db(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "planning.sqlite3")
    seed()


def test_planning_filters_date_doctor_specialty_and_status(tmp_path, monkeypatch):
    _setup_db(tmp_path, monkeypatch)
    secretary = authenticate("secretaire", "demo123")
    with connect() as db:
        slot = db.execute(
            "SELECT s.start_at,d.id,d.specialty FROM slots s JOIN doctors d ON d.id=s.doctor_id "
            "WHERE s.is_booked=1 ORDER BY s.start_at LIMIT 1"
        ).fetchone()
    day = slot["start_at"][:10]

    booked = get_secretary_planning(
        secretary,
        date_from=day,
        date_to=day,
        doctor_id=slot["id"],
        specialty=slot["specialty"].upper(),
        status="booked",
    )
    free = get_secretary_planning(
        secretary,
        date_from=day,
        date_to=day,
        doctor_id=slot["id"],
        specialty=slot["specialty"],
        status="free",
    )

    assert booked["ok"] is True
    assert booked["items"]
    assert all(item["status"] == "booked" for item in booked["items"])
    assert all(item["doctor_id"] == slot["id"] for item in booked["items"])
    assert all(item["specialty"] == slot["specialty"] for item in booked["items"])
    assert all(item["appointment_id"] is not None for item in booked["items"])
    assert free["ok"] is True
    assert all(item["status"] == "free" for item in free["items"])
    assert all(item["appointment_id"] is None for item in free["items"])

    with connect() as db:
        audit = db.execute("SELECT action,target,allowed FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
    assert tuple(audit) == ("secretary_planning", "planning", 1)


def test_planning_rejects_patient_and_invalid_date_filters(tmp_path, monkeypatch):
    _setup_db(tmp_path, monkeypatch)
    patient = authenticate("patient1", "demo123")
    secretary = authenticate("secretaire", "demo123")

    denied = get_secretary_planning(patient)
    invalid = get_secretary_planning(secretary, date_from="not-a-date", date_to="2026-12-28")

    assert denied == {"ok": False, "error": "Planning réservé au secrétariat"}
    assert invalid == {"ok": False, "error": "Filtres de planning invalides."}
    with connect() as db:
        audit_rows = db.execute(
            "SELECT action,target,allowed FROM audit_log ORDER BY id DESC LIMIT 2"
        ).fetchall()
    assert [tuple(row) for row in audit_rows] == [
        ("secretary_planning", "planning", 0),
        ("secretary_planning", "planning", 0),
    ]
