"""Tests de l'outil d'enregistrement des comptes rendus."""
import pytest

from src.db import database
from src.db.database import connect
from src.db.seed import seed
from src.security.auth import authenticate
from src.tools.records import summarize_record
from src.tools.reports import save_report
import src.audio.transcribe as audio_transcription


@pytest.fixture
def report_db(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "reports.sqlite3")
    seed()


def doctor():
    return authenticate("medecin1", "demo123")


def patient():
    return authenticate("patient1", "demo123")


def report_data():
    return {"motif": "suivi", "examens": [{"nom": "ECG", "resultat": "à relire"}], "suivi": "contrôle ultérieur"}


def save_confirmed_report(user, patient_id, payload):
    pending = save_report(user, patient_id, payload["motif"], payload["examens"], payload["suivi"])
    if not pending.get("pending"):
        return pending
    confirmation = pending["pending"]
    return save_report(
        user,
        patient_id,
        payload["motif"],
        payload["examens"],
        payload["suivi"],
        request_key=confirmation["request_key"],
        confirmed=True,
    )


def latest_save_audit():
    with connect() as db:
        return db.execute("SELECT role,action,target,allowed FROM audit_log WHERE action='save_report' ORDER BY id DESC LIMIT 1").fetchone()


def test_doctor_saves_report_and_audits_success(report_db):
    result = save_confirmed_report(doctor(), 1, report_data())
    assert result["ok"] is True
    with connect() as db:
        row = db.execute("SELECT patient_id,doctor_id,motif FROM reports WHERE id=?", (result["report_id"],)).fetchone()
    audit = latest_save_audit()
    assert row["patient_id"] == 1 and row["motif"] == "suivi"
    assert audit["role"] == "medecin" and audit["target"] == "1" and audit["allowed"] == 1


def test_non_doctor_is_refused_and_audited(report_db):
    result = save_confirmed_report(patient(), 1, report_data())
    assert result["ok"] is False
    audit = latest_save_audit()
    assert audit["role"] == "patient" and audit["allowed"] == 0
    with connect() as db:
        assert db.execute("SELECT COUNT(*) FROM reports").fetchone()[0] == 0


def test_unknown_patient_is_refused_and_audited(report_db):
    result = save_confirmed_report(doctor(), 999, report_data())
    assert result["ok"] is False
    audit = latest_save_audit()
    assert audit["target"] == "999" and audit["allowed"] == 0


@pytest.mark.parametrize("payload", [
    {"motif": "   ", "examens": []},
    {"motif": "suivi", "examens": [{"nom": ""}]},
])
def test_blank_fields_are_not_saved(report_db, payload):
    result = save_confirmed_report(doctor(), 1, payload)
    assert result["ok"] is False
    assert latest_save_audit()["allowed"] == 0


def test_saved_report_is_visible_in_medical_record_summary(report_db):
    assert save_confirmed_report(doctor(), 1, report_data())["ok"]
    summary = summarize_record(doctor(), 1)
    assert summary["ok"] is True
    assert any("Motif : suivi" in item["content"] and "ECG" in item["content"] for item in summary["items"])


def test_empty_audio_returns_readable_error():
    with pytest.raises(ValueError, match="audio est vide"):
        audio_transcription.transcribe(b"")


def test_unreadable_audio_returns_readable_error(monkeypatch):
    class BrokenWhisper:
        def __init__(self, *args, **kwargs):
            raise RuntimeError("decoder internals")

    monkeypatch.setattr(audio_transcription, "WhisperModel", BrokenWhisper)
    with pytest.raises(ValueError, match="n'a pas pu être décodé"):
        audio_transcription.transcribe(b"audio bytes")


def test_whisper_model_is_loaded_once(monkeypatch):
    calls = []

    class Segment:
        text = "transcription"

    class FakeWhisper:
        def __init__(self, *args, **kwargs):
            calls.append(True)

        def transcribe(self, path, **kwargs):
            return [Segment()], None

    monkeypatch.setattr(audio_transcription, "WhisperModel", FakeWhisper)
    monkeypatch.setattr(
        audio_transcription,
        "decode_audio",
        lambda *args, **kwargs: audio_transcription.np.ones(1600, dtype=audio_transcription.np.float32),
    )
    audio_transcription._get_model.cache_clear()
    assert audio_transcription.transcribe(b"first", model_name="test-cache") == "transcription"
    assert audio_transcription.transcribe(b"second", model_name="test-cache") == "transcription"
    assert len(calls) == 1
    audio_transcription._get_model.cache_clear()
