"""Consultation des dossiers réservée au médecin avec audit."""
import json
from datetime import datetime

from pydantic import BaseModel, ValidationError

from src.audio.schemas import Report
from src.db.database import connect
from src.security.audit import record


class RecordArgs(BaseModel):
    patient_id: int


def summarize_record(user: dict, patient_id: int) -> dict:
    """Retourne les notes et comptes rendus après contrôle de rôle et trace."""
    try:
        patient_id = RecordArgs(patient_id=patient_id).patient_id
    except ValidationError:
        record(user, "summarize_record", "invalide", False)
        return {"ok": False, "error": "Identifiant patient invalide"}
    if user.get("role") != "medecin":
        record(user, "summarize_record", str(patient_id), False)
        return {"ok": False, "error": "Accès réservé au médecin"}
    with connect() as db:
        doctor = db.execute("SELECT id FROM doctors WHERE user_id=?", (user["id"],)).fetchone()
        patient = db.execute("SELECT id FROM patients WHERE id=?", (patient_id,)).fetchone()
        if doctor is None or patient is None:
            doctor_missing = doctor is None
        else:
            doctor_missing = False
            rows = db.execute(
                "SELECT date,content FROM medical_records WHERE patient_id=? ORDER BY date DESC", (patient_id,)
            ).fetchall()
            reports = db.execute(
                "SELECT created_at,motif,examens_json,suivi FROM reports WHERE patient_id=? ORDER BY created_at DESC",
                (patient_id,),
            ).fetchall()
    if doctor is None or patient is None:
        record(user, "summarize_record", str(patient_id), False)
        return {"ok": False, "error": "Médecin introuvable" if doctor_missing else "Patient introuvable"}
    record(user, "summarize_record", str(patient_id), True)
    items = [dict(row) for row in rows]
    for report in reports:
        try:
            exams = json.loads(report["examens_json"])
        except (TypeError, ValueError):
            exams = []
        details = [f"Motif : {report['motif']}"]
        exam_details = [
            f"{exam.get('nom', '')}" + (f" ({exam['resultat']})" if exam.get("resultat") else "")
            for exam in exams if isinstance(exam, dict)
        ]
        if exam_details:
            details.append("Examens : " + "; ".join(exam_details))
        if report["suivi"]:
            details.append(f"Suivi : {report['suivi']}")
        items.append({"date": report["created_at"], "content": "Compte rendu — " + ". ".join(details) + "."})
    items.sort(key=lambda item: item["date"], reverse=True)
    return {"ok": True, "items": items}


def save_report(user: dict, patient_id: int, report: Report | dict) -> dict:
    """Enregistre un compte rendu validé et audite chaque tentative."""
    target = str(patient_id) if isinstance(patient_id, int) else "invalide"
    try:
        args = RecordArgs(patient_id=patient_id)
        validated = report if isinstance(report, Report) else Report.model_validate(report)
    except (ValidationError, TypeError, ValueError):
        record(user, "save_report", target, False)
        return {"ok": False, "error": "Compte rendu ou identifiant patient invalide"}
    if user.get("role") != "medecin":
        record(user, "save_report", str(args.patient_id), False)
        return {"ok": False, "error": "Enregistrement réservé au médecin"}
    with connect() as db:
        doctor = db.execute("SELECT id FROM doctors WHERE user_id=?", (user.get("id"),)).fetchone()
        patient = db.execute("SELECT id FROM patients WHERE id=?", (args.patient_id,)).fetchone()
        if doctor is not None and patient is not None:
            cursor = db.execute(
                "INSERT INTO reports(patient_id,doctor_id,motif,examens_json,suivi,created_at) VALUES(?,?,?,?,?,?)",
                (
                    args.patient_id,
                    doctor["id"],
                    validated.motif,
                    json.dumps([exam.model_dump() for exam in validated.examens], ensure_ascii=False),
                    validated.suivi,
                    datetime.now().isoformat(timespec="seconds"),
                ),
            )
    if doctor is None or patient is None:
        record(user, "save_report", str(args.patient_id), False)
        return {"ok": False, "error": "Médecin introuvable" if doctor is None else "Patient introuvable"}
    record(user, "save_report", str(args.patient_id), True)
    return {"ok": True, "report_id": cursor.lastrowid}
