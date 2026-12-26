"""Consultation des dossiers réservée au médecin avec audit."""
import sqlite3
from src.db.database import connect
from src.security.audit import record
from pydantic import BaseModel, ConfigDict, ValidationError

class RecordArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    patient_id: int

def summarize_record(user: dict, patient_id: int) -> dict:
    """Retourne les notes du dossier après contrôle de rôle et trace."""
    try:
        patient_id=RecordArgs(patient_id=patient_id).patient_id
    except ValidationError as exc:
        return {"ok":False,"error":str(exc)}
    allowed = user.get("role") == "medecin"
    record(user, "summarize_record", str(patient_id), allowed)
    if not allowed: return {"ok": False, "error": "Accès réservé au médecin"}
    try:
        with connect() as db:
            doctor = db.execute("SELECT id FROM doctors WHERE user_id=?", (user["id"],)).fetchone()
            if doctor is None: return {"ok": False, "error": "Médecin introuvable"}
            rows = db.execute("SELECT date,content FROM medical_records WHERE patient_id=? ORDER BY date DESC", (patient_id,)).fetchall()
    except sqlite3.Error:
        return {"ok": False, "error": "Le dossier n'a pas pu être lu dans la base."}
    return {"ok": True, "items": [dict(row) for row in rows]}
