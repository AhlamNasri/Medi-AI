"""Consultation des dossiers réservée au médecin avec audit."""
import sqlite3
from src.db.database import connect
from src.security.audit import record
from pydantic import BaseModel, ConfigDict, Field, ValidationError

class RecordArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    patient_id: int

class PatientSearchArgs(BaseModel):
    """Arguments d'une recherche staff, sans données médicales."""
    model_config = ConfigDict(extra="forbid")
    query: str = Field(default="", max_length=100)

def search_patients(user: dict, query: str = "") -> dict:
    """Recherche des identifiants et noms de patients pour le staff autorisé."""
    if user.get("role") not in {"secretaire", "medecin"}:
        return {"ok": False, "error": "La recherche de patients est réservée au personnel."}
    try:
        args = PatientSearchArgs(query=query)
        with connect() as db:
            if args.query.strip().isdigit():
                rows = db.execute(
                    "SELECT id,full_name FROM patients WHERE id=?",
                    (int(args.query.strip()),),
                ).fetchall()
            else:
                pattern = f"%{args.query.strip()}%"
                rows = db.execute(
                    "SELECT id,full_name FROM patients WHERE full_name LIKE ? ORDER BY full_name LIMIT 50",
                    (pattern,),
                ).fetchall()
        return {"ok": True, "items": [dict(row) for row in rows]}
    except ValidationError as exc:
        return {"ok": False, "error": f"Recherche invalide : {exc}"}
    except sqlite3.Error:
        return {"ok": False, "error": "Impossible de rechercher les patients dans la base."}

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
            rows = db.execute(
                "SELECT date,content,'note' AS kind FROM medical_records WHERE patient_id=? "
                "UNION ALL SELECT substr(created_at,1,10) AS date,"
                "'Compte rendu — Motif : ' || motif || '; Examens : ' || examens_json || '; Suivi : ' || COALESCE(suivi,'non renseigné'),"
                "'compte_rendu' AS kind FROM reports WHERE patient_id=? ORDER BY date DESC",
                (patient_id, patient_id),
            ).fetchall()
    except sqlite3.Error:
        return {"ok": False, "error": "Le dossier n'a pas pu être lu dans la base."}
    return {"ok": True, "items": [dict(row) for row in rows]}
