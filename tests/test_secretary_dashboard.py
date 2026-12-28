"""Tests des autorisations et indicateurs du tableau de bord secrétaire."""
from datetime import datetime

from src.db import database
from src.db.seed import seed
from src.db.database import connect
from src.security.auth import authenticate
from src.tools.secretary import get_secretary_dashboard


def _setup_db(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "secretary.sqlite3")
    seed()


def test_dashboard_is_secretary_only_and_denial_is_audited(tmp_path, monkeypatch):
    _setup_db(tmp_path, monkeypatch)
    patient = authenticate("patient1", "demo123")

    result = get_secretary_dashboard(patient, datetime(2026, 12, 28, 10, 0))

    assert result == {"ok": False, "error": "Accès réservé au secrétariat"}
    with connect() as db:
        audit = db.execute(
            "SELECT user_id, role, action, target, allowed FROM audit_log ORDER BY id DESC LIMIT 1"
        ).fetchone()
    assert tuple(audit) == (patient["id"], "patient", "secretary_dashboard", "dashboard", 0)


def test_dashboard_returns_daily_weekly_and_doctor_occupancy_data(tmp_path, monkeypatch):
    _setup_db(tmp_path, monkeypatch)
    secretary = authenticate("secretaire", "demo123")

    result = get_secretary_dashboard(secretary, datetime(2026, 12, 28, 10, 0))

    assert result["ok"] is True
    assert result["date"] == "2026-12-28"
    assert result["week_start"] == "2026-12-28"
    assert result["week_end"] == "2027-01-03"
    assert isinstance(result["appointments_today"], list)
    assert isinstance(result["appointments_week"], list)
    assert result["free_slots_today"] >= 0
    assert result["free_slots_week"] >= result["free_slots_today"]
    assert {"doctor_id", "doctor_name", "specialty", "total_slots", "booked_slots", "occupancy_percent"} <= set(result["occupancy_by_doctor"][0])

    with connect() as db:
        audit = db.execute("SELECT target, allowed FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
    assert tuple(audit) == ("dashboard", 1)
