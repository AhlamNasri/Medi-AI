"""Outils de rendez-vous avec contrôles de rôle et de propriété."""
from datetime import date, datetime, time
import unicodedata
import sqlite3
from pydantic import BaseModel, Field, ValidationError
from src.db.database import connect
from src.security.audit import record

class BookArgs(BaseModel):
    slot_id: int
    patient_id: int | None = None
    reason: str = Field(min_length=1, max_length=300)

class RescheduleArgs(BaseModel):
    appointment_id: int
    new_slot_id: int

class AvailabilityArgs(BaseModel):
    specialty: str | None = None
    doctor_id: int | None = None
    date_from: str | None = None
    date_to: str | None = None

def _patient_id(user: dict, requested: int | None) -> int:
    if user["role"] == "patient":
        with connect() as db:
            row = db.execute("SELECT id FROM patients WHERE user_id=?", (user["id"],)).fetchone()
        if row is None or (requested is not None and requested != row["id"]):
            raise PermissionError("Patient non autorisé")
        return int(row["id"])
    if user["role"] == "secretaire" and requested is not None:
        with connect() as db:
            row = db.execute("SELECT id FROM patients WHERE id=?", (requested,)).fetchone()
        if row is None:
            raise ValueError("Patient introuvable")
        return int(row["id"])
    raise PermissionError("Action réservée au patient ou au secrétariat")

def _normalize_specialty(value: str) -> str:
    """Compare une spécialité sans tenir compte des accents ni de la casse."""
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    plain = " ".join(plain.split())
    if plain in {"cardiologue", "cardiologues", "cardiologie", "cardiology", "cardiologist"}:
        return "cardiologie"
    if plain in {"generaliste", "generalistes", "medecin generaliste", "medecine generale"}:
        return "medecine generale"
    return plain

def _valid_slot_time(value: str) -> bool:
    """Vérifie les horaires d'ouverture sans supprimer le créneau."""
    try:
        slot = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return False
    if slot.weekday() == 6:
        return False
    clock = slot.time()
    if slot.weekday() == 5:
        return time(9, 0) <= clock < time(13, 0)
    return time(8, 30) <= clock < time(18, 0)

def _valid_date_filters(date_from: str | None, date_to: str | None) -> bool:
    """Valide les filtres de date ISO et leur ordre."""
    try:
        start = date.fromisoformat(date_from) if date_from is not None else None
        end = date.fromisoformat(date_to) if date_to is not None else None
    except (TypeError, ValueError):
        return False
    return start is None or end is None or start <= end

def list_availability(user: dict, specialty: str | None = None, doctor_id: int | None = None, date_from: str | None = None, date_to: str | None = None) -> dict:
    """Liste les créneaux libres selon les filtres fournis."""
    try:
        filters = AvailabilityArgs(specialty=specialty, doctor_id=doctor_id, date_from=date_from, date_to=date_to)
    except ValidationError as exc:
        return {"ok":False,"error":str(exc)}
    if not _valid_date_filters(filters.date_from, filters.date_to):
        return {"ok": False, "error": "Dates invalides; utilisez le format AAAA-MM-JJ et vérifiez leur ordre."}
    query = "SELECT s.id,s.start_at,d.id AS doctor_id,d.full_name,d.specialty FROM slots s JOIN doctors d ON d.id=s.doctor_id WHERE s.is_booked=0"
    params: list = []
    for col, value, op in (("d.id", filters.doctor_id, "="), ("date(s.start_at)", filters.date_from, ">="), ("date(s.start_at)", filters.date_to, "<=")):
        if value is not None:
            query += f" AND {col}{op}?"; params.append(value)
    with connect() as db:
        rows = db.execute(query + " AND s.start_at>? ORDER BY s.start_at", [*params, datetime.now().isoformat(timespec="seconds")]).fetchall()
    items = [dict(row) for row in rows if _valid_slot_time(row["start_at"])]
    if filters.specialty is not None:
        wanted = _normalize_specialty(filters.specialty)
        items = [item for item in items if _normalize_specialty(item["specialty"]) == wanted]
    return {"ok": True, "items": items[:8]}

def list_appointments(user: dict) -> dict:
    """Liste les rendez-vous autorisés au rôle connecté."""
    with connect() as db:
        if user["role"] == "patient":
            rows = db.execute("SELECT a.id,a.patient_id,s.id AS slot_id,s.start_at,a.status,a.reason,d.full_name AS doctor_name,d.specialty FROM appointments a JOIN slots s ON s.id=a.slot_id JOIN patients p ON p.id=a.patient_id JOIN doctors d ON d.id=s.doctor_id WHERE p.user_id=? ORDER BY s.start_at", (user["id"],)).fetchall()
        elif user["role"] == "secretaire":
            rows = db.execute("SELECT a.id,a.patient_id,s.id AS slot_id,s.start_at,a.status,a.reason,p.full_name,d.full_name AS doctor_name,d.specialty FROM appointments a JOIN slots s ON s.id=a.slot_id JOIN patients p ON p.id=a.patient_id JOIN doctors d ON d.id=s.doctor_id ORDER BY s.start_at").fetchall()
        elif user["role"] == "medecin":
            rows = db.execute("SELECT a.id,a.patient_id,s.id AS slot_id,s.start_at,a.status,a.reason,p.full_name,d.full_name AS doctor_name,d.specialty FROM appointments a JOIN slots s ON s.id=a.slot_id JOIN patients p ON p.id=a.patient_id JOIN doctors d ON d.id=s.doctor_id WHERE d.user_id=? ORDER BY s.start_at", (user["id"],)).fetchall()
        else:
            return {"ok": False, "error": "Rôle inconnu"}
    return {"ok": True, "items": [dict(x) for x in rows]}

def book_appointment(user: dict, slot_id: int, reason: str, patient_id: int | None = None) -> dict:
    """Réserve un créneau dans une transaction."""
    try:
        args = BookArgs(slot_id=slot_id, reason=reason, patient_id=patient_id)
        pid = _patient_id(user, args.patient_id)
        with connect() as db:
            slot = db.execute("SELECT id,start_at FROM slots WHERE id=? AND is_booked=0", (args.slot_id,)).fetchone()
            if not slot: return {"ok": False, "error": "Créneau indisponible"}
            if slot["start_at"] <= datetime.now().isoformat(timespec="seconds") or not _valid_slot_time(slot["start_at"]):
                return {"ok": False, "error": "Ce créneau est passé ou hors des horaires d'ouverture"}
            updated = db.execute("UPDATE slots SET is_booked=1 WHERE id=? AND is_booked=0", (args.slot_id,))
            if updated.rowcount != 1:
                return {"ok": False, "error": "Créneau indisponible"}
            cur = db.execute("INSERT INTO appointments(slot_id,patient_id,status,reason,created_at) VALUES(?,?,'active',?,?)", (args.slot_id,pid,args.reason,datetime.now().isoformat(timespec="seconds")))
        return {"ok": True, "appointment_id": cur.lastrowid}
    except (ValidationError, PermissionError) as exc:
        return {"ok": False, "error": str(exc)}
    except (ValueError, sqlite3.IntegrityError) as exc:
        return {"ok": False, "error": str(exc)}

def request_change(user: dict, action: str, appointment_id: int, new_slot_id: int | None = None) -> dict:
    """Vérifie l'accès et crée une action à confirmer par l'interface."""
    if action not in {"reschedule", "cancel"}: return {"ok": False, "error": "Action inconnue"}
    try:
        if action == "reschedule":
            validated = RescheduleArgs(appointment_id=appointment_id, new_slot_id=new_slot_id)
            appointment_id, new_slot_id = validated.appointment_id, validated.new_slot_id
        else:
            appointment_id = int(appointment_id)
    except (ValidationError, TypeError, ValueError) as exc:
        return {"ok":False,"error":str(exc)}
    with connect() as db:
        row = db.execute("SELECT a.id,a.patient_id,s.doctor_id,p.user_id AS patient_user_id,d.user_id AS doctor_user_id FROM appointments a JOIN slots s ON s.id=a.slot_id JOIN patients p ON p.id=a.patient_id JOIN doctors d ON d.id=s.doctor_id WHERE a.id=? AND a.status='active'", (appointment_id,)).fetchone()
        target = None
        if action == "reschedule":
            target = db.execute("SELECT id,start_at,is_booked FROM slots WHERE id=?", (new_slot_id,)).fetchone()
    permitted = row and (user["role"] == "secretaire" or (user["role"] == "patient" and row["patient_user_id"] == user["id"]) or (user["role"] == "medecin" and action == "view" and row["doctor_user_id"] == user["id"]))
    if not permitted: return {"ok": False, "error": "Rendez-vous introuvable ou accès refusé"}
    if user["role"] == "medecin": return {"ok": False, "error": "Le médecin ne peut pas modifier les rendez-vous"}
    if action == "reschedule":
        if target is None:
            return {"ok": False, "error": "Nouveau créneau introuvable"}
        if target["is_booked"]:
            return {"ok": False, "error": "Nouveau créneau indisponible"}
        if target["start_at"] <= datetime.now().isoformat(timespec="seconds") or not _valid_slot_time(target["start_at"]):
            return {"ok": False, "error": "Nouveau créneau passé ou hors des horaires d'ouverture"}
    return {"ok": True, "pending": {"action": action, "appointment_id": appointment_id, "new_slot_id": new_slot_id}}

def execute_change(user: dict, pending: dict) -> dict:
    """Exécute après clic de confirmation et revérifie les droits."""
    checked = request_change(user, pending["action"], int(pending["appointment_id"]), pending.get("new_slot_id"))
    if not checked["ok"]: return checked
    aid = int(pending["appointment_id"])
    with connect() as db:
        old = db.execute("SELECT slot_id FROM appointments WHERE id=? AND status='active'", (aid,)).fetchone()
        if not old: return {"ok": False, "error": "Rendez-vous introuvable"}
        if pending["action"] == "cancel":
            db.execute("UPDATE appointments SET status='cancelled' WHERE id=?", (aid,))
            db.execute("UPDATE slots SET is_booked=0 WHERE id=?", (old["slot_id"],))
        else:
            new_id = int(pending["new_slot_id"])
            updated = db.execute("UPDATE slots SET is_booked=1 WHERE id=? AND is_booked=0", (new_id,))
            if updated.rowcount != 1: return {"ok": False, "error": "Nouveau créneau indisponible"}
            db.execute("UPDATE appointments SET status='cancelled' WHERE id=?", (aid,))
            db.execute("UPDATE slots SET is_booked=0 WHERE id=?", (old["slot_id"],))
            db.execute("INSERT INTO appointments(slot_id,patient_id,status,reason,created_at) SELECT ?,patient_id,'active',reason,? FROM appointments WHERE id=?", (new_id,datetime.now().isoformat(timespec="seconds"),aid))
    return {"ok": True, "message": "Action confirmée"}
