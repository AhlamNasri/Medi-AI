"""Outils de rendez-vous avec contrôle de rôle et confirmation explicite."""
import sqlite3
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from src.db.database import connect


class StrictArgs(BaseModel):
    """Schéma strict partagé par les arguments d'outils."""

    model_config = ConfigDict(extra="forbid")


class BookArgs(StrictArgs):
    slot_id: int
    patient_id: int | None = None
    reason: str = Field(min_length=1, max_length=300)


class CancelArgs(StrictArgs):
    appointment_id: int


class RescheduleArgs(StrictArgs):
    appointment_id: int
    new_slot_id: int


class AvailabilityArgs(StrictArgs):
    query: str | None = None
    specialty: str | None = None
    doctor_id: int | None = None
    date_from: str | None = None
    date_to: str | None = None


def _valid_start(value: str, now: datetime | None = None) -> bool:
    """Vérifie l'avenir et les heures d'ouverture de la clinique."""
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return False
    if parsed <= (now or datetime.now()):
        return False
    allowed_hours = {9, 10, 11, 12} if parsed.weekday() == 5 else {9, 10, 11, 14, 15, 16, 17}
    return parsed.weekday() < 6 and parsed.hour in allowed_hours and parsed.minute == 0


def _patient_id(user: dict, requested: int | None) -> int:
    """Impose l'identité du patient connecté et vérifie les dossiers existants."""
    with connect() as db:
        if user["role"] == "patient":
            row = db.execute(
                "SELECT id FROM patients WHERE user_id=?", (user["id"],)
            ).fetchone()
            if row is None or (requested is not None and requested != row["id"]):
                raise PermissionError("Patient non autorisé")
            return int(row["id"])
        if user["role"] == "secretaire" and requested is not None:
            row = db.execute("SELECT id FROM patients WHERE id=?", (requested,)).fetchone()
            if row is None:
                raise ValueError("Patient introuvable. Vérifiez son ID.")
            return int(row["id"])
    raise PermissionError("Action réservée au patient ou au secrétariat")


def _slot_details(db, slot_id: int, require_free: bool = True) -> dict | None:
    """Charge un créneau futur ouvert et ses informations d'affichage."""
    query = (
        "SELECT s.id,s.start_at,s.is_booked,d.id AS doctor_id,d.full_name AS doctor_name,"
        "d.specialty FROM slots s JOIN doctors d ON d.id=s.doctor_id WHERE s.id=?"
    )
    row = db.execute(query, (slot_id,)).fetchone()
    if row is None or (require_free and row["is_booked"]):
        return None
    details = dict(row)
    if not _valid_start(details["start_at"]):
        return None
    return details


def _format_slot(slot: dict) -> str:
    """Formate un créneau pour une confirmation lisible."""
    try:
        parsed = datetime.fromisoformat(slot["start_at"])
        stamp = f"{parsed.day:02d}/{parsed.month:02d}/{parsed.year} à {parsed:%H h %M}"
    except (TypeError, ValueError):
        stamp = slot["start_at"]
    return f"{stamp} avec {slot['doctor_name']} ({slot['specialty']})"


def _normalized(value: str) -> str:
    """Normalise accents et casse pour les contraintes textuelles de dates/spécialités."""
    import unicodedata
    return "".join(
        char for char in unicodedata.normalize("NFKD", value.lower())
        if not unicodedata.combining(char)
    )


def _normalize_specialty(value: str) -> str:
    """Normalise les appellations courantes vers les spécialités stockées."""
    normalized = " ".join(_normalized(value).split())
    if normalized in {"cardiologue", "cardiologues", "cardiologie", "cardiology", "cardiologist"}:
        return "cardiologie"
    if normalized in {"generaliste", "generalistes", "medecin generaliste", "medecine generale"}:
        return "medecine generale"
    return normalized


def _query_date(query: str) -> str | None:
    """Convertit les formulations de date courantes en date ISO locale."""
    from datetime import date, timedelta
    normalized = _normalized(query)
    today = date.today()
    if "demain" in normalized:
        return (today + timedelta(days=1)).isoformat()
    if "aujourd'hui" in query.lower() or "aujourd hui" in normalized:
        return today.isoformat()
    weekdays = {
        "lundi": 0, "mardi": 1, "mercredi": 2, "jeudi": 3,
        "vendredi": 4, "samedi": 5, "dimanche": 6,
    }
    for label, weekday in weekdays.items():
        if label in normalized and ("prochain" in normalized or "prochaine" in normalized):
            delta = (weekday - today.weekday()) % 7 or 7
            return (today + timedelta(days=delta)).isoformat()
    match = __import__("re").search(r"\b(\d{4}-\d{2}-\d{2})\b", query)
    if match:
        return match.group(1)
    return None


def list_availability(
    user: dict,
    query: str | None = None,
    specialty: str | None = None,
    doctor_id: int | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict:
    """Liste uniquement les créneaux libres à venir pendant les heures d'ouverture."""
    try:
        filters = AvailabilityArgs(
            query=query,
            specialty=specialty,
            doctor_id=doctor_id,
            date_from=date_from,
            date_to=date_to,
        )
        if filters.query:
            detected_date = _query_date(filters.query)
            if detected_date and not filters.date_from:
                filters.date_from = detected_date
                filters.date_to = detected_date
        now = datetime.now().isoformat(timespec="minutes")
        specialty_filter = filters.specialty
        if filters.query:
            normalized_query = _normalized(filters.query)
            with connect() as db:
                specialties = [row[0] for row in db.execute("SELECT DISTINCT specialty FROM doctors").fetchall()]
            if not specialty_filter:
                specialty_filter = next(
                    (name for name in specialties if _normalized(name) in normalized_query),
                    None,
                )
            unknown_specialty = __import__("re").search(r"\ben\s+([\wà-ÿ-]+)", normalized_query)
            if not specialty_filter and unknown_specialty:
                requested = unknown_specialty.group(1)
                if requested not in {_normalized(name) for name in specialties}:
                    return {"ok": True, "items": [], "total": 0, "truncated": False}
        query = (
            "SELECT s.id,s.start_at,d.id AS doctor_id,d.full_name,d.specialty "
            "FROM slots s JOIN doctors d ON d.id=s.doctor_id "
            "WHERE s.is_booked=0 AND s.start_at>?"
        )
        params: list = [now]
        for column, value, operator in (
            ("d.specialty", specialty_filter, "="),
            ("d.id", filters.doctor_id, "="),
            ("date(s.start_at)", filters.date_from, ">="),
            ("date(s.start_at)", filters.date_to, "<="),
        ):
            if value is not None:
                query += f" AND {column}{operator}?"
                params.append(value)
        with connect() as db:
            rows = db.execute(query + " ORDER BY s.start_at", params).fetchall()
        items = [
            dict(row)
            for row in rows
            if _valid_start(row["start_at"])
        ]
        total = len(items)
        visible = items[:24]
        for item in visible:
            item["display"] = _format_slot({
                "start_at": item["start_at"],
                "doctor_name": item["full_name"],
                "specialty": item["specialty"],
            })
        return {"ok": True, "items": visible, "total": total, "truncated": total > len(visible)}
    except ValidationError as exc:
        return {"ok": False, "error": f"Arguments de disponibilités invalides : {exc}"}
    except sqlite3.Error:
        return {"ok": False, "error": "Impossible de lire les disponibilités dans la base."}


def list_appointments(user: dict) -> dict:
    """Liste les rendez-vous visibles selon le rôle authentifié."""
    try:
        with connect() as db:
            if user["role"] == "patient":
                rows = db.execute(
                    "SELECT a.id,a.patient_id,s.id AS slot_id,s.start_at,a.status,a.reason,d.full_name AS doctor_name,d.specialty "
                    "FROM appointments a JOIN slots s ON s.id=a.slot_id "
                    "JOIN patients p ON p.id=a.patient_id JOIN doctors d ON d.id=s.doctor_id "
                    "WHERE p.user_id=? ORDER BY s.start_at",
                    (user["id"],),
                ).fetchall()
            elif user["role"] == "secretaire":
                rows = db.execute(
                    "SELECT a.id,a.patient_id,s.id AS slot_id,s.start_at,a.status,a.reason,p.full_name,d.full_name AS doctor_name,d.specialty "
                    "FROM appointments a JOIN slots s ON s.id=a.slot_id "
                    "JOIN patients p ON p.id=a.patient_id JOIN doctors d ON d.id=s.doctor_id "
                    "ORDER BY s.start_at"
                ).fetchall()
            elif user["role"] == "medecin":
                rows = db.execute(
                    "SELECT a.id,a.patient_id,s.id AS slot_id,s.start_at,a.status,a.reason,p.full_name,d.full_name AS doctor_name,d.specialty "
                    "FROM appointments a JOIN slots s ON s.id=a.slot_id "
                    "JOIN patients p ON p.id=a.patient_id JOIN doctors d ON d.id=s.doctor_id "
                    "WHERE d.user_id=? ORDER BY s.start_at",
                    (user["id"],),
                ).fetchall()
            else:
                return {"ok": False, "error": "Rôle inconnu"}
        return {"ok": True, "items": [dict(row) for row in rows]}
    except sqlite3.Error:
        return {"ok": False, "error": "Impossible de lire les rendez-vous dans la base."}


def _prepare_booking(user: dict, args: BookArgs) -> dict:
    """Valide le patient et le créneau sans écrire de rendez-vous."""
    patient_id = _patient_id(user, args.patient_id)
    with connect() as db:
        slot = _slot_details(db, args.slot_id)
        patient = db.execute(
            "SELECT full_name FROM patients WHERE id=?", (patient_id,)
        ).fetchone()
    if slot is None:
        raise ValueError("Ce créneau est passé, fermé ou indisponible.")
    if patient is None:
        raise ValueError("Patient introuvable. Vérifiez son ID.")
    summary = (
        f"Réserver le créneau {_format_slot(slot)} pour {patient['full_name']} "
        f"(motif : {args.reason})"
    )
    return {
        "action": "book",
        "slot_id": args.slot_id,
        "patient_id": patient_id,
        "reason": args.reason,
        "summary": summary,
    }


def book_appointment(
    user: dict,
    slot_id: int,
    reason: str,
    patient_id: int | None = None,
) -> dict:
    """Prépare une réservation; seule la confirmation de l'interface l'exécute."""
    try:
        args = BookArgs(slot_id=slot_id, reason=reason, patient_id=patient_id)
        return {"ok": True, "pending": _prepare_booking(user, args)}
    except (ValidationError, PermissionError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}
    except sqlite3.Error:
        return {"ok": False, "error": "Impossible de vérifier le patient ou le créneau."}


def _commit_booking(user: dict, pending: dict) -> dict:
    """Revalide et crée un rendez-vous après confirmation."""
    try:
        args = BookArgs(
            slot_id=pending["slot_id"],
            patient_id=pending["patient_id"],
            reason=pending["reason"],
        )
        prepared = _prepare_booking(user, args)
        with connect() as db:
            slot = _slot_details(db, args.slot_id)
            if slot is None:
                return {"ok": False, "error": "Ce créneau vient d'être pris ou n'est plus ouvert."}
            cursor = db.execute(
                "INSERT INTO appointments(slot_id,patient_id,status,reason,created_at) "
                "VALUES(?,?,'active',?,?)",
                (
                    args.slot_id,
                    prepared["patient_id"],
                    args.reason,
                    datetime.now().isoformat(timespec="seconds"),
                ),
            )
            db.execute("UPDATE slots SET is_booked=1 WHERE id=?", (args.slot_id,))
        return {"ok": True, "appointment_id": cursor.lastrowid}
    except (ValidationError, PermissionError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}
    except sqlite3.IntegrityError:
        return {"ok": False, "error": "Le créneau est déjà réservé. Choisissez-en un autre."}
    except sqlite3.Error:
        return {"ok": False, "error": "La réservation n'a pas pu être enregistrée."}


def request_change(
    user: dict,
    action: str,
    appointment_id: int,
    new_slot_id: int | None = None,
) -> dict:
    """Prépare une annulation ou un déplacement avec les détails à confirmer."""
    if action not in {"reschedule", "cancel"}:
        return {"ok": False, "error": "Action de rendez-vous inconnue."}
    try:
        if action == "reschedule":
            args = RescheduleArgs(
                appointment_id=appointment_id,
                new_slot_id=new_slot_id,
            )
            appointment_id, new_slot_id = args.appointment_id, args.new_slot_id
        else:
            appointment_id = CancelArgs(appointment_id=appointment_id).appointment_id
    except (ValidationError, TypeError, ValueError) as exc:
        return {"ok": False, "error": f"Arguments de modification invalides : {exc}"}

    try:
        with connect() as db:
            old = db.execute(
                "SELECT a.id,a.patient_id,a.reason,s.id AS slot_id,s.start_at,s.doctor_id,"
                "p.user_id AS patient_user_id,p.full_name AS patient_name,"
                "d.user_id AS doctor_user_id,d.full_name AS doctor_name,d.specialty "
                "FROM appointments a JOIN slots s ON s.id=a.slot_id "
                "JOIN patients p ON p.id=a.patient_id JOIN doctors d ON d.id=s.doctor_id "
                "WHERE a.id=? AND a.status='active'",
                (appointment_id,),
            ).fetchone()
            if old is None:
                return {"ok": False, "error": "Rendez-vous introuvable ou déjà terminé."}
            permitted = (
                user["role"] == "secretaire"
                or (user["role"] == "patient" and old["patient_user_id"] == user["id"])
            )
            if not permitted:
                return {"ok": False, "error": "Rendez-vous introuvable ou accès refusé."}
            previous = {
                "id": old["id"],
                "start_at": old["start_at"],
                "doctor_name": old["doctor_name"],
                "specialty": old["specialty"],
                "patient_name": old["patient_name"],
                "reason": old["reason"],
                "doctor_id": old["doctor_id"],
            }
            if action == "cancel":
                return {
                    "ok": True,
                    "pending": {
                        "action": "cancel",
                        "appointment_id": appointment_id,
                        "previous": previous,
                        "summary": (
                            f"Annuler le rendez-vous n° {old['id']} du "
                            f"{_format_slot({'start_at': old['start_at'], 'doctor_name': old['doctor_name'], 'specialty': old['specialty']})} "
                            f"pour {old['patient_name']} (motif : {old['reason']})"
                        ),
                    },
                }
            new_slot = _slot_details(db, int(new_slot_id))
            if new_slot is None:
                return {"ok": False, "error": "Le nouveau créneau est passé, fermé ou indisponible."}
            if new_slot["doctor_id"] != old["doctor_id"]:
                return {"ok": False, "error": "Choisissez un créneau avec le même médecin."}
            return {
                "ok": True,
                "pending": {
                    "action": "reschedule",
                    "appointment_id": appointment_id,
                    "new_slot_id": int(new_slot_id),
                    "previous": previous,
                    "next": new_slot,
                    "summary": (
                        f"Déplacer le rendez-vous n° {old['id']} ({_format_slot({'start_at': old['start_at'], 'doctor_name': old['doctor_name'], 'specialty': old['specialty']})}) "
                        f"vers {_format_slot(new_slot)} pour {old['patient_name']} "
                        f"(motif : {old['reason']})"
                    ),
                },
            }
    except sqlite3.Error:
        return {"ok": False, "error": "Impossible de vérifier ce rendez-vous dans la base."}


def execute_change(user: dict, pending: dict) -> dict:
    """Exécute une réservation, annulation ou déplacement après le clic."""
    action = pending.get("action")
    if action == "save_report":
        from src.tools.reports import save_report
        return save_report(
            user,
            patient_id=int(pending.get("patient_id", 0)),
            motif=str(pending.get("motif", "")),
            examens=pending.get("examens", []),
            suivi=pending.get("suivi"),
            request_key=pending.get("request_key"),
            confirmed=True,
        )
    if action == "book":
        return _commit_booking(user, pending)
    checked = request_change(
        user,
        action,
        int(pending.get("appointment_id", 0)),
        pending.get("new_slot_id"),
    )
    if not checked["ok"]:
        return checked
    aid = int(pending["appointment_id"])
    try:
        with connect() as db:
            old = db.execute(
                "SELECT a.slot_id,a.patient_id,a.reason,s.doctor_id FROM appointments a "
                "JOIN slots s ON s.id=a.slot_id WHERE a.id=? AND a.status='active'",
                (aid,),
            ).fetchone()
            if old is None:
                return {"ok": False, "error": "Rendez-vous introuvable ou déjà terminé."}
            if action == "cancel":
                db.execute("UPDATE appointments SET status='cancelled' WHERE id=?", (aid,))
                db.execute("UPDATE slots SET is_booked=0 WHERE id=?", (old["slot_id"],))
                return {"ok": True, "message": f"Rendez-vous n° {aid} annulé."}
            new_id = int(pending["new_slot_id"])
            new_slot = _slot_details(db, new_id)
            if new_slot is None:
                return {"ok": False, "error": "Le nouveau créneau vient d'être pris."}
            if new_slot["doctor_id"] != old["doctor_id"]:
                return {"ok": False, "error": "Le nouveau créneau ne correspond plus au même médecin."}
            db.execute("UPDATE appointments SET status='cancelled' WHERE id=?", (aid,))
            db.execute("UPDATE slots SET is_booked=0 WHERE id=?", (old["slot_id"],))
            db.execute(
                "INSERT INTO appointments(slot_id,patient_id,status,reason,created_at) "
                "VALUES(?,?,'active',?,?)",
                (
                    new_id,
                    old["patient_id"],
                    old["reason"],
                    datetime.now().isoformat(timespec="seconds"),
                ),
            )
            db.execute("UPDATE slots SET is_booked=1 WHERE id=?", (new_id,))
        return {"ok": True, "message": f"Rendez-vous n° {aid} déplacé."}
    except sqlite3.IntegrityError:
        return {"ok": False, "error": "Le créneau vient d'être réservé par une autre personne."}
    except sqlite3.Error:
        return {"ok": False, "error": "La modification du rendez-vous n'a pas été enregistrée."}
