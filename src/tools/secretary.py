"""Outils réservés au secrétariat médical."""
from datetime import date, datetime, timedelta
import csv
from io import StringIO
import re
import unicodedata

from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from src.db.database import connect
from src.security.audit import record
from src.tools.appointments import book_appointment, execute_change, request_change


class PatientSearchArgs(BaseModel):
    """Valide une recherche par nom ou téléphone."""
    query: str = Field(min_length=2, max_length=120)


class PlanningArgs(BaseModel):
    """Valide les filtres de planning."""
    date_from: str | None = None
    date_to: str | None = None
    doctor_id: int | None = Field(default=None, ge=1)
    specialty: str | None = Field(default=None, min_length=1, max_length=80)
    status: Literal["all", "free", "booked"] = "all"


def get_secretary_dashboard(user: dict, reference: datetime | None = None) -> dict:
    """Retourne les indicateurs et rendez-vous du jour et de la semaine."""
    if user.get("role") != "secretaire":
        record(user, "secretary_dashboard", "dashboard", False)
        return {"ok": False, "error": "Accès réservé au secrétariat"}

    moment = reference or datetime.now()
    today = moment.date()
    day_start = datetime.combine(today, datetime.min.time()).isoformat(timespec="seconds")
    day_end = datetime.combine(today + timedelta(days=1), datetime.min.time()).isoformat(timespec="seconds")
    week_start_date = today
    week_end_date = week_start_date + timedelta(days=7)
    week_start = datetime.combine(week_start_date, datetime.min.time()).isoformat(timespec="seconds")
    week_end = datetime.combine(week_end_date, datetime.min.time()).isoformat(timespec="seconds")

    appointment_query = """
        SELECT a.id AS appointment_id, a.patient_id, p.full_name AS patient_name,
               s.start_at, d.id AS doctor_id, d.full_name AS doctor_name,
               d.specialty, a.status
        FROM appointments a
        JOIN patients p ON p.id = a.patient_id
        JOIN slots s ON s.id = a.slot_id
        JOIN doctors d ON d.id = s.doctor_id
        WHERE a.status = 'active' AND s.start_at >= ? AND s.start_at < ?
        ORDER BY s.start_at
    """
    with connect() as db:
        today_rows = db.execute(appointment_query, (day_start, day_end)).fetchall()
        week_rows = db.execute(appointment_query, (week_start, week_end)).fetchall()
        free_today = db.execute(
            "SELECT COUNT(*) FROM slots WHERE is_booked=0 AND start_at>=? AND start_at<?",
            (day_start, day_end),
        ).fetchone()[0]
        free_week = db.execute(
            "SELECT COUNT(*) FROM slots WHERE is_booked=0 AND start_at>=? AND start_at<?",
            (week_start, week_end),
        ).fetchone()[0]
        doctor_rows = db.execute(
            """
            SELECT d.id AS doctor_id, d.full_name AS doctor_name, d.specialty,
                   COUNT(s.id) AS total_slots,
                   COALESCE(SUM(s.is_booked), 0) AS booked_slots
            FROM doctors d
            LEFT JOIN slots s ON s.doctor_id=d.id AND s.start_at>=? AND s.start_at<?
            GROUP BY d.id, d.full_name, d.specialty
            ORDER BY d.full_name
            """,
            (week_start, week_end),
        ).fetchall()

    occupancy = []
    for doctor in doctor_rows:
        total = int(doctor["total_slots"])
        booked = int(doctor["booked_slots"])
        occupancy.append({
            "doctor_id": int(doctor["doctor_id"]),
            "doctor_name": doctor["doctor_name"],
            "specialty": doctor["specialty"],
            "total_slots": total,
            "booked_slots": booked,
            "occupancy_percent": round(booked * 100 / total, 1) if total else 0.0,
        })

    record(user, "secretary_dashboard", "dashboard", True)
    return {
        "ok": True,
        "date": today.isoformat(),
        "week_start": week_start_date.isoformat(),
        "week_end": (week_end_date - timedelta(days=1)).isoformat(),
        "appointments_today": [dict(row) for row in today_rows],
        "appointments_week": [dict(row) for row in week_rows],
        "free_slots_today": int(free_today),
        "free_slots_week": int(free_week),
        "occupancy_by_doctor": occupancy,
    }


def search_patients(user: dict, query: str) -> dict:
    """Recherche des patients et leurs rendez-vous sans exposer de dossier médical."""
    if user.get("role") != "secretaire":
        record(user, "search_patients", "patient_ids=none", False)
        return {"ok": False, "error": "Recherche réservée au secrétariat"}
    try:
        args = PatientSearchArgs(query=query.strip())
    except (ValidationError, AttributeError):
        record(user, "search_patients", "patient_ids=invalid", False)
        return {"ok": False, "error": "Saisissez au moins deux caractères de nom ou de téléphone."}

    digits = re.sub(r"\D", "", args.query)
    name_pattern = f"%{args.query}%"
    with connect() as db:
        if len(digits) >= 3:
            patient_rows = db.execute(
                "SELECT id,full_name,phone FROM patients "
                "WHERE full_name LIKE ? COLLATE NOCASE OR phone LIKE ? ORDER BY full_name LIMIT 25",
                (name_pattern, f"%{digits}%"),
            ).fetchall()
        else:
            patient_rows = db.execute(
                "SELECT id,full_name,phone FROM patients "
                "WHERE full_name LIKE ? COLLATE NOCASE ORDER BY full_name LIMIT 25",
                (name_pattern,),
            ).fetchall()

        patients = []
        for patient in patient_rows:
            appointments = db.execute(
                """
                SELECT a.id AS appointment_id, a.status, s.start_at,
                       d.full_name AS doctor_name, d.specialty
                FROM appointments a
                JOIN slots s ON s.id=a.slot_id
                JOIN doctors d ON d.id=s.doctor_id
                WHERE a.patient_id=?
                ORDER BY s.start_at DESC
                LIMIT 25
                """,
                (patient["id"],),
            ).fetchall()
            patients.append({
                "patient_id": int(patient["id"]),
                "full_name": patient["full_name"],
                "phone": patient["phone"],
                "appointments": [dict(row) for row in appointments],
            })

    patient_ids = ",".join(sorted(str(item["patient_id"]) for item in patients)) or "none"
    record(user, "search_patients", f"patient_ids={patient_ids}", True)
    return {"ok": True, "items": patients}


def _normalize_filter(value: str) -> str:
    """Normalise un filtre texte sans tenir compte des accents ni de la casse."""
    plain = unicodedata.normalize("NFKD", value.casefold())
    return " ".join("".join(char for char in plain if not unicodedata.combining(char)).split())


def get_secretary_planning(
    user: dict,
    date_from: str | None = None,
    date_to: str | None = None,
    doctor_id: int | None = None,
    specialty: str | None = None,
    status: str = "all",
) -> dict:
    """Retourne les créneaux filtrés sans motif ni donnée de dossier."""
    if user.get("role") != "secretaire":
        record(user, "secretary_planning", "planning", False)
        return {"ok": False, "error": "Planning réservé au secrétariat"}
    try:
        args = PlanningArgs(
            date_from=date_from,
            date_to=date_to,
            doctor_id=doctor_id,
            specialty=specialty,
            status=status,
        )
        start_date = date.fromisoformat(args.date_from) if args.date_from else date.today()
        end_date = date.fromisoformat(args.date_to) if args.date_to else start_date + timedelta(days=6)
    except (ValidationError, TypeError, ValueError):
        record(user, "secretary_planning", "planning", False)
        return {"ok": False, "error": "Filtres de planning invalides."}
    if end_date < start_date:
        record(user, "secretary_planning", "planning", False)
        return {"ok": False, "error": "La date de fin doit suivre la date de début."}

    start_at = datetime.combine(start_date, datetime.min.time()).isoformat(timespec="seconds")
    end_at = datetime.combine(end_date + timedelta(days=1), datetime.min.time()).isoformat(timespec="seconds")
    query = """
        SELECT s.id AS slot_id, s.start_at, s.is_booked,
               d.id AS doctor_id, d.full_name AS doctor_name, d.specialty,
               a.id AS appointment_id, a.patient_id, p.full_name AS patient_name
        FROM slots s
        JOIN doctors d ON d.id=s.doctor_id
        LEFT JOIN appointments a ON a.slot_id=s.id AND a.status='active'
        LEFT JOIN patients p ON p.id=a.patient_id
        WHERE s.start_at>=? AND s.start_at<?
    """
    params: list = [start_at, end_at]
    if args.doctor_id is not None:
        query += " AND d.id=?"
        params.append(args.doctor_id)
    if args.status == "free":
        query += " AND s.is_booked=0"
    elif args.status == "booked":
        query += " AND s.is_booked=1"
    query += " ORDER BY s.start_at,d.full_name"

    with connect() as db:
        rows = [dict(row) for row in db.execute(query, params).fetchall()]
        doctors = [dict(row) for row in db.execute(
            "SELECT id AS doctor_id,full_name AS doctor_name,specialty FROM doctors ORDER BY full_name"
        ).fetchall()]
    if args.specialty:
        wanted = _normalize_filter(args.specialty)
        rows = [row for row in rows if _normalize_filter(row["specialty"]) == wanted]
    for row in rows:
        row["status"] = "booked" if row["is_booked"] else "free"
        row["is_booked"] = bool(row["is_booked"])

    record(user, "secretary_planning", "planning", True)
    return {
        "ok": True,
        "items": rows,
        "doctors": doctors,
        "date_from": start_date.isoformat(),
        "date_to": end_date.isoformat(),
        "doctor_id": args.doctor_id,
        "specialty": args.specialty,
        "status_filter": args.status,
    }


def secretary_book_appointment(user: dict, slot_id: int, patient_id: int, reason: str) -> dict:
    """Réserve un créneau pour un patient après validation du rôle secrétaire."""
    if user.get("role") != "secretaire":
        record(user, "secretary_book_appointment", f"slot_id={slot_id}", False)
        return {"ok": False, "error": "Réservation réservée au secrétariat"}
    result = book_appointment(user, slot_id=slot_id, patient_id=patient_id, reason=reason)
    record(user, "secretary_book_appointment", f"slot_id={slot_id};patient_id={patient_id}", bool(result.get("ok")))
    return result


def secretary_request_change(
    user: dict,
    action: str,
    appointment_id: int,
    new_slot_id: int | None = None,
) -> dict:
    """Crée une demande de déplacement ou d'annulation à confirmer."""
    if user.get("role") != "secretaire":
        record(user, "secretary_request_change", f"appointment_id={appointment_id}", False)
        return {"ok": False, "error": "Modification réservée au secrétariat"}
    result = request_change(user, action, appointment_id, new_slot_id)
    new_target = f";new_slot_id={new_slot_id}" if new_slot_id is not None else ""
    record(
        user,
        "secretary_request_change",
        f"appointment_id={appointment_id}{new_target}",
        bool(result.get("ok")),
    )
    return result


def secretary_execute_change(user: dict, pending: dict) -> dict:
    """Exécute le changement après le clic de confirmation et audite les IDs."""
    appointment_id = pending.get("appointment_id")
    if user.get("role") != "secretaire":
        record(user, "secretary_execute_change", f"appointment_id={appointment_id}", False)
        return {"ok": False, "error": "Modification réservée au secrétariat"}
    result = execute_change(user, pending)
    new_target = f";new_slot_id={pending.get('new_slot_id')}" if pending.get("new_slot_id") is not None else ""
    record(
        user,
        "secretary_execute_change",
        f"appointment_id={appointment_id}{new_target}",
        bool(result.get("ok")),
    )
    return result


def get_secretary_reminders(user: dict, reference: date | None = None) -> dict:
    """Retourne les rendez-vous actifs de demain pour préparer les rappels."""
    if user.get("role") != "secretaire":
        record(user, "secretary_reminders", "appointment_ids=none", False)
        return {"ok": False, "error": "Rappels réservés au secrétariat"}
    tomorrow = (reference or date.today()) + timedelta(days=1)
    day_start = datetime.combine(tomorrow, datetime.min.time()).isoformat(timespec="seconds")
    day_end = datetime.combine(tomorrow + timedelta(days=1), datetime.min.time()).isoformat(timespec="seconds")
    with connect() as db:
        rows = db.execute(
            """
            SELECT a.id AS appointment_id, a.patient_id, p.full_name AS patient_name,
                   p.phone, s.start_at, d.full_name AS doctor_name, d.specialty
            FROM appointments a
            JOIN patients p ON p.id=a.patient_id
            JOIN slots s ON s.id=a.slot_id
            JOIN doctors d ON d.id=s.doctor_id
            WHERE a.status='active' AND s.start_at>=? AND s.start_at<?
            ORDER BY s.start_at, a.id
            """,
            (day_start, day_end),
        ).fetchall()
    reminders = [dict(row) for row in rows]
    appointment_ids = ",".join(str(item["appointment_id"]) for item in reminders) or "none"
    record(user, "secretary_reminders", f"appointment_ids={appointment_ids}", True)
    return {"ok": True, "date": tomorrow.isoformat(), "items": reminders}


def export_secretary_planning(
    user: dict,
    date_from: str | None = None,
    date_to: str | None = None,
    doctor_id: int | None = None,
    specialty: str | None = None,
    status: str = "all",
) -> dict:
    """Construit le CSV du planning filtré sans motif ni donnée médicale."""
    if user.get("role") != "secretaire":
        record(user, "export_secretary_planning", "slot_ids=none", False)
        return {"ok": False, "error": "Export réservé au secrétariat"}
    result = get_secretary_planning(user, date_from, date_to, doctor_id, specialty, status)
    if not result.get("ok"):
        record(user, "export_secretary_planning", "slot_ids=invalid", False)
        return result
    output = StringIO(newline="")
    fields = [
        "slot_id", "start_at", "doctor_id", "doctor_name", "specialty", "status",
        "patient_id", "patient_name", "appointment_id",
    ]
    writer = csv.DictWriter(output, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    for item in result["items"]:
        writer.writerow(item)
    slot_ids = ",".join(str(item["slot_id"]) for item in result["items"]) or "none"
    record(user, "export_secretary_planning", f"slot_ids={slot_ids}", True)
    return {
        "ok": True,
        "csv": output.getvalue(),
        "filename": f"planning_{result['date_from']}_{result['date_to']}.csv",
        "count": len(result["items"]),
    }
