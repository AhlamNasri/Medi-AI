"""Tests de l'outil d'enregistrement des comptes rendus."""
import pytest

from src.db import database
from src.db.database import connect
from src.db.seed import seed
from src.security.auth import authenticate
from src.tools.records import save_report, summarize_record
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


def latest_save_audit():
    with connect() as db:
        return db.execute("SELECT role,action,target,allowed FROM audit_log WHERE action='save_report' ORDER BY id DESC LIMIT 1").fetchone()


def test_doctor_saves_report_and_audits_success(report_db):
    result = save_report(doctor(), 1, report_data())
    assert result["ok"] is True
    with connect() as db:
        row = db.execute("SELECT patient_id,doctor_id,motif FROM reports WHERE id=?", (result["report_id"],)).fetchone()
    audit = latest_save_audit()
    assert row["patient_id"] == 1 and row["motif"] == "suivi"
    assert audit["role"] == "medecin" and audit["target"] == "1" and audit["allowed"] == 1


def test_non_doctor_is_refused_and_audited(report_db):
    result = save_report(patient(), 1, report_data())
    assert result["ok"] is False
    audit = latest_save_audit()
    assert audit["role"] == "patient" and audit["allowed"] == 0
    with connect() as db:
        assert db.execute("SELECT COUNT(*) FROM reports").fetchone()[0] == 0


def test_unknown_patient_is_refused_and_audited(report_db):
    result = save_report(doctor(), 999, report_data())
    assert result["ok"] is False
    audit = latest_save_audit()
    assert audit["target"] == "999" and audit["allowed"] == 0


@pytest.mark.parametrize("payload", [
    {"motif": "   ", "examens": []},
    {"motif": "suivi", "examens": [{"nom": ""}]},
])
def test_blank_fields_are_not_saved(report_db, payload):
    result = save_report(doctor(), 1, payload)
    assert result["ok"] is False
    assert latest_save_audit()["allowed"] == 0


def test_saved_report_is_visible_in_medical_record_summary(report_db):
    assert save_report(doctor(), 1, report_data())["ok"]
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
    with pytest.raises(ValueError, match="illisible ou ne peut pas être transcrit"):
        audio_transcription.transcribe(b"audio bytes")


def test_whisper_model_is_loaded_once(monkeypatch):
    calls = []

    class Segment:
        text = "transcription"

    class FakeWhisper:
        def __init__(self, *args, **kwargs):
            calls.append(True)

        def transcribe(self, path, language):
            return [Segment()], None

    monkeypatch.setattr(audio_transcription, "WhisperModel", FakeWhisper)
    audio_transcription.load_whisper_model.cache_clear()
    assert audio_transcription.transcribe(b"first") == "transcription"
    assert audio_transcription.transcribe(b"second") == "transcription"
    assert len(calls) == 1
    audio_transcription.load_whisper_model.cache_clear()
