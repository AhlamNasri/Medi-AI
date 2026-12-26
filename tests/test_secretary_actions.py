"""Tests des actions secrétaire et de leur audit."""
from src.db import database
from src.db.database import connect
from src.db.seed import seed
from src.security.auth import authenticate
from src.tools.secretary import (
    secretary_book_appointment,
    secretary_execute_change,
    secretary_request_change,
)


def _setup_db(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "secretary-actions.sqlite3")
    seed()


def test_secretary_booking_checks_role_and_audits_identifiers_only(tmp_path, monkeypatch):
    _setup_db(tmp_path, monkeypatch)
    secretary = authenticate("secretaire", "demo123")
    patient = authenticate("patient1", "demo123")
    with connect() as db:
        patient_id = db.execute("SELECT id FROM patients WHERE user_id=?", (patient["id"],)).fetchone()[0]
        slot_id = db.execute("SELECT id FROM slots WHERE is_booked=0 ORDER BY start_at LIMIT 1").fetchone()[0]

    denied = secretary_book_appointment(patient, slot_id, patient_id, "consultation")
    booked = secretary_book_appointment(secretary, slot_id, patient_id, "consultation")

    assert denied["ok"] is False
    assert booked["ok"] is True
    with connect() as db:
        audit_rows = db.execute(
            "SELECT action,target,allowed FROM audit_log ORDER BY id"
        ).fetchall()
    assert tuple(audit_rows[0]) == ("secretary_book_appointment", f"slot_id={slot_id}", 0)
    assert tuple(audit_rows[1]) == (
        "secretary_book_appointment",
        f"slot_id={slot_id};patient_id={patient_id}",
        1,
    )
    assert "Amine" not in audit_rows[1]["target"]
    assert "0600" not in audit_rows[1]["target"]


def test_secretary_cancel_and_move_require_pending_confirmation(tmp_path, monkeypatch):
    _setup_db(tmp_path, monkeypatch)
    secretary = authenticate("secretaire", "demo123")
    patient = authenticate("patient1", "demo123")
    with connect() as db:
        appointment = db.execute(
            "SELECT a.id,a.slot_id FROM appointments a WHERE a.status='active' ORDER BY a.id LIMIT 1"
        ).fetchone()

    unauthorized = secretary_request_change(patient, "cancel", appointment["id"])
    pending_cancel = secretary_request_change(secretary, "cancel", appointment["id"])
    assert unauthorized["ok"] is False
    assert pending_cancel["ok"] is True
    assert pending_cancel["pending"]["action"] == "cancel"
    with connect() as db:
        still_active = db.execute(
            "SELECT status FROM appointments WHERE id=?", (appointment["id"],)
        ).fetchone()[0]
    assert still_active == "active"

    cancelled = secretary_execute_change(secretary, pending_cancel["pending"])
    assert cancelled["ok"] is True
    with connect() as db:
        cancelled_status = db.execute(
            "SELECT status FROM appointments WHERE id=?", (appointment["id"],)
        ).fetchone()[0]
    assert cancelled_status == "cancelled"

    with connect() as db:
        second = db.execute(
            "SELECT a.id,s.doctor_id FROM appointments a JOIN slots s ON s.id=a.slot_id "
            "WHERE a.status='active' ORDER BY a.id LIMIT 1"
        ).fetchone()
        doctor_id = second["doctor_id"]
        second_id = second["id"]
        target = db.execute(
            "SELECT id FROM slots WHERE doctor_id=? AND is_booked=0 ORDER BY start_at LIMIT 1",
            (doctor_id,),
        ).fetchone()[0]
    pending_move = secretary_request_change(secretary, "reschedule", second_id, target)
    assert pending_move["ok"] is True
    with connect() as db:
        before = db.execute("SELECT slot_id FROM appointments WHERE id=?", (second_id,)).fetchone()[0]
    assert before != target
    moved = secretary_execute_change(secretary, pending_move["pending"])
    assert moved["ok"] is True
    with connect() as db:
        after = db.execute(
            "SELECT slot_id FROM appointments WHERE patient_id=(SELECT patient_id FROM appointments WHERE id=?) "
            "AND status='active' ORDER BY id DESC LIMIT 1",
            (second_id,),
        ).fetchone()[0]
        audits = db.execute(
            "SELECT target,allowed FROM audit_log WHERE action='secretary_execute_change' ORDER BY id"
        ).fetchall()
    assert after == target
    assert all("Amine" not in row["target"] and "0600" not in row["target"] for row in audits)


def test_patient_cannot_execute_a_secretary_pending_change(tmp_path, monkeypatch):
    _setup_db(tmp_path, monkeypatch)
    patient = authenticate("patient1", "demo123")

    result = secretary_execute_change(patient, {"action": "cancel", "appointment_id": 1})

    assert result == {"ok": False, "error": "Modification réservée au secrétariat"}
    with connect() as db:
        audit = db.execute("SELECT role,target,allowed FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
    assert tuple(audit) == ("patient", "appointment_id=1", 0)
