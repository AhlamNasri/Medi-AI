"""Enregistrement audité et idempotent des comptes rendus validés par le médecin."""
import json
import sqlite3
from datetime import datetime
from time import perf_counter
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from src.audio.schemas import Report
from src.db.database import connect
from src.security.audit import record as audit_record
from src.obs.tracing import log_event, request_trace


class SaveReportArgs(BaseModel):
    """Arguments validés du formulaire de compte rendu."""

    model_config = ConfigDict(extra="forbid")
    patient_id: int = Field(gt=0)
    motif: str = Field(min_length=1, max_length=1000)
    examens: list[dict] = Field(default_factory=list)
    suivi: str | None = Field(default=None, max_length=2000)
    request_key: str | None = Field(default=None, min_length=16, max_length=100)


def _audit(user: dict, patient_id: int, allowed: bool) -> None:
    """Trace l'accès sans rendre l'écriture dépendante de MLflow ou de l'audit."""
    try:
        audit_record(user, "save_report", str(patient_id), allowed)
    except sqlite3.Error:
        pass


def _save_report(
    user: dict,
    patient_id: int,
    motif: str,
    examens: list[dict],
    suivi: str | None,
    request_key: str | None = None,
    confirmed: bool = False,
) -> dict:
    """Prépare puis, après validation explicite, enregistre un compte rendu médecin."""
    allowed = user.get("role") == "medecin"
    try:
        if not allowed:
            _audit(user, patient_id, False)
            return {"ok": False, "error": "L'enregistrement d'un compte rendu est réservé au médecin."}
        args = SaveReportArgs(
            patient_id=patient_id,
            motif=motif,
            examens=examens,
            suivi=suivi,
            request_key=request_key,
        )
        report = Report.model_validate(
            {"motif": args.motif, "examens": args.examens, "suivi": args.suivi}
        )
    except ValidationError as exc:
        try:
            target = int(patient_id)
        except (TypeError, ValueError):
            target = 0
        _audit(user, target, False)
        return {"ok": False, "error": f"Compte rendu invalide : {exc}"}

    try:
        with connect() as db:
            doctor = db.execute("SELECT id FROM doctors WHERE user_id=?", (user["id"],)).fetchone()
            patient = db.execute("SELECT id,full_name FROM patients WHERE id=?", (args.patient_id,)).fetchone()
            if doctor is None:
                _audit(user, args.patient_id, False)
                return {"ok": False, "error": "Médecin introuvable."}
            if patient is None:
                _audit(user, args.patient_id, False)
                return {"ok": False, "error": "Patient introuvable. Choisissez un patient existant."}
            stable_key = args.request_key or str(uuid4())
            if not confirmed:
                exam_summary = "; ".join(
                    exam.nom + (f" : {exam.resultat}" if exam.resultat else "")
                    for exam in report.examens
                ) or "aucun examen précisé"
                return {
                    "ok": True,
                    "pending": {
                        "action": "save_report",
                        "patient_id": args.patient_id,
                        "motif": report.motif,
                        "examens": [exam.model_dump() for exam in report.examens],
                        "suivi": report.suivi,
                        "request_key": stable_key,
                        "summary": (
                            f"Enregistrer le compte rendu de {patient['full_name']} — motif : {report.motif}; "
                            f"examens : {exam_summary}; suivi : {report.suivi or 'non renseigné'}"
                        ),
                    },
                }
            existing = db.execute(
                "SELECT id,patient_id,doctor_id FROM reports WHERE request_key=?", (stable_key,)
            ).fetchone()
            if existing:
                if existing["patient_id"] != args.patient_id or existing["doctor_id"] != doctor["id"]:
                    return {"ok": False, "error": "Cette clé de demande appartient à un autre compte rendu."}
                _audit(user, args.patient_id, True)
                return {"ok": True, "report_id": int(existing["id"]), "already_saved": True}
            cursor = db.execute(
                "INSERT INTO reports(patient_id,doctor_id,motif,examens_json,suivi,created_at,request_key) "
                "VALUES(?,?,?,?,?,?,?)",
                (
                    args.patient_id,
                    doctor["id"],
                    report.motif,
                    json.dumps([exam.model_dump() for exam in report.examens], ensure_ascii=False),
                    report.suivi,
                    datetime.now().isoformat(timespec="seconds"),
                    stable_key,
                ),
            )
        _audit(user, args.patient_id, True)
        return {"ok": True, "report_id": int(cursor.lastrowid), "already_saved": False}
    except sqlite3.Error:
        return {"ok": False, "error": "Le compte rendu n'a pas pu être enregistré."}


def save_report(
    user: dict,
    patient_id: int,
    motif: str,
    examens: list[dict],
    suivi: str | None,
    request_key: str | None = None,
    confirmed: bool = False,
) -> dict:
    """Trace la préparation ou l'enregistrement sans enregistrer le texte libre."""
    started = perf_counter()
    with request_trace("report-save"):
        result = _save_report(
            user, patient_id, motif, examens, suivi, request_key, confirmed
        )
        log_event(
            "report_save",
            bool(result.get("ok")),
            (perf_counter() - started) * 1000,
            exam_count=len(examens),
        )
        return result
