"""Tests des rappels et de l’export du secrétariat."""
import csv
from datetime import date, datetime, timedelta
from io import StringIO

from src.db import database
from src.db.database import connect
from src.db.seed import seed
from src.security.auth import authenticate
from src.tools.secretary import export_secretary_planning, get_secretary_reminders


def _setup_db(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "secretary-reminders.sqlite3")
    seed()
    secretary = authenticate("secretaire", "demo123")
    patient = authenticate("patient1", "demo123")
    with connect() as db:
        patient_id = db.execute(
            "SELECT id FROM patients WHERE user_id=?", (patient["id"],)
        ).fetchone()[0]
        doctor_id = db.execute("SELECT id FROM doctors ORDER BY id LIMIT 1").fetchone()[0]
        target_date = date.today() + timedelta(days=2)
        start_at = datetime.combine(target_date, datetime.min.time()).replace(hour=10).isoformat(timespec="seconds")
        cursor = db.execute(
            "INSERT INTO slots(doctor_id,start_at,is_booked) VALUES(?,?,1)",
            (doctor_id, start_at),
        )
        slot_id = cursor.lastrowid
        appointment_id = db.execute(
            "INSERT INTO appointments(slot_id,patient_id,status,reason,created_at) VALUES(?,?, 'active', ?,?)",
            (slot_id, patient_id, "consultation confidentielle", datetime.now().isoformat(timespec="seconds")),
        ).lastrowid
    return secretary, patient, patient_id, doctor_id, target_date, appointment_id, slot_id


def test_reminders_return_tomorrow_appointments_and_audit_ids_only(tmp_path, monkeypatch):
    secretary, _, patient_id, _, target_date, appointment_id, _ = _setup_db(tmp_path, monkeypatch)
    reference = target_date - timedelta(days=1)

    result = get_secretary_reminders(secretary, reference)

    assert result["ok"] is True
    assert result["date"] == target_date.isoformat()
    reminder = next(item for item in result["items"] if item["appointment_id"] == appointment_id)
    assert reminder["patient_id"] == patient_id
    assert reminder["phone"]
    with connect() as db:
        audit = db.execute(
            "SELECT action,target,allowed FROM audit_log ORDER BY id DESC LIMIT 1"
        ).fetchone()
    assert tuple(audit) == ("secretary_reminders", f"appointment_ids={appointment_id}", 1)
    assert reminder["phone"] not in audit["target"]
    assert "patient_name" not in audit["target"]


def test_patient_cannot_read_secretary_reminders(tmp_path, monkeypatch):
    _, patient, _, _, _, _, _ = _setup_db(tmp_path, monkeypatch)

    result = get_secretary_reminders(patient, date.today())

    assert result == {"ok": False, "error": "Rappels réservés au secrétariat"}
    with connect() as db:
        audit = db.execute("SELECT role,target,allowed FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
    assert tuple(audit) == ("patient", "appointment_ids=none", 0)


def test_filtered_csv_contains_planning_fields_without_medical_data_and_audits_ids(tmp_path, monkeypatch):
    secretary, _, patient_id, doctor_id, target_date, appointment_id, slot_id = _setup_db(tmp_path, monkeypatch)

    result = export_secretary_planning(
        secretary,
        date_from=target_date.isoformat(),
        date_to=target_date.isoformat(),
        doctor_id=doctor_id,
        status="booked",
    )

    assert result["ok"] is True
    rows = list(csv.DictReader(StringIO(result["csv"])))
    assert len(rows) == 1
    assert rows[0]["slot_id"] == str(slot_id)
    assert rows[0]["appointment_id"] == str(appointment_id)
    assert rows[0]["patient_id"] == str(patient_id)
    assert "reason" not in rows[0]
    assert "consultation confidentielle" not in result["csv"]
    with connect() as db:
        audit = db.execute(
            "SELECT action,target,allowed FROM audit_log WHERE action='export_secretary_planning' ORDER BY id DESC LIMIT 1"
        ).fetchone()
    assert tuple(audit) == ("export_secretary_planning", f"slot_ids={slot_id}", 1)
    assert "0600" not in audit["target"]


def test_patient_cannot_export_secretary_planning(tmp_path, monkeypatch):
    _, patient, _, _, _, _, _ = _setup_db(tmp_path, monkeypatch)

    result = export_secretary_planning(patient)

    assert result == {"ok": False, "error": "Export réservé au secrétariat"}
    with connect() as db:
        audit = db.execute("SELECT role,target,allowed FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
    assert tuple(audit) == ("patient", "slot_ids=none", 0)
