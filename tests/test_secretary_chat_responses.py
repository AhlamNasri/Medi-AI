"""Tests de routage des questions de rendez-vous de la secrétaire."""
from src.agent import loop as agent_loop
from src.agent.presentation import format_document_answer
from src.db import database
from src.db.seed import seed
from src.security.auth import authenticate


class NoCallLLM:
    def chat(self, *args, **kwargs):
        raise AssertionError("ces demandes doivent utiliser une route déterministe")


def _secretary(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "secretary-chat.sqlite3")
    seed()
    user = authenticate("secretaire", "demo123")
    assert user is not None
    return user


def test_secretary_lists_appointments_for_patients_without_rag(tmp_path, monkeypatch):
    user = _secretary(tmp_path, monkeypatch)
    monkeypatch.setitem(
        agent_loop.FUNCTIONS,
        "list_appointments",
        lambda session: {
            "ok": True,
            "items": [{
                "id": 41,
                "patient_id": 2,
                "full_name": "Patiente Démonstration",
                "start_at": "2026-12-28T09:00:00",
                "status": "active",
                "reason": "Suivi",
                "doctor_name": "Dr Démo",
                "specialty": "cardiologie",
            }],
        },
    )
    monkeypatch.setitem(
        agent_loop.FUNCTIONS,
        "search_documents",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("pas de RAG")),
    )

    result = agent_loop.run_agent(
        user, "Donne-moi les rendez-vous de chaque patient", NoCallLLM(), context={}
    )

    assert "Rendez-vous de la clinique" in result["answer"]
    assert "Patiente Démonstration" in result["answer"]
    assert "Dr Démo (cardiologie)" in result["answer"]


def test_secretary_counts_active_appointments_for_specialty(tmp_path, monkeypatch):
    user = _secretary(tmp_path, monkeypatch)
    monkeypatch.setitem(
        agent_loop.FUNCTIONS,
        "list_appointments",
        lambda session: {
            "ok": True,
            "items": [
                {"id": 1, "patient_id": 1, "start_at": "2026-12-28T09:00:00", "status": "active", "specialty": "cardiologie"},
                {"id": 2, "patient_id": 2, "start_at": "2026-12-28T10:00:00", "status": "active", "specialty": "Cardiologie"},
                {"id": 3, "patient_id": 3, "start_at": "2026-12-28T11:00:00", "status": "cancelled", "specialty": "cardiologie"},
                {"id": 4, "patient_id": 4, "start_at": "2026-12-28T12:00:00", "status": "active", "specialty": "médecine générale"},
            ],
        },
    )
    monkeypatch.setitem(
        agent_loop.FUNCTIONS,
        "search_documents",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("pas de RAG")),
    )

    result = agent_loop.run_agent(
        user, "Combien de rendez-vous le cardiologue a ?", NoCallLLM(), context={}
    )

    assert result["answer"] == "Le cardiologue a 2 rendez-vous actifs."


def test_secretary_lists_patients_with_appointments_in_requested_specialty(tmp_path, monkeypatch):
    user = _secretary(tmp_path, monkeypatch)
    monkeypatch.setitem(
        agent_loop.FUNCTIONS,
        "list_appointments",
        lambda session: {
            "ok": True,
            "items": [
                {"id": 1, "patient_id": 1, "full_name": "Amine Démo", "start_at": "2026-12-28T09:00:00", "status": "active", "specialty": "médecine générale", "doctor_name": "Dr Karim"},
                {"id": 2, "patient_id": 2, "full_name": "Sara Démo", "start_at": "2026-12-28T10:00:00", "status": "active", "specialty": "médecine générale", "doctor_name": "Dr Karim"},
                {"id": 3, "patient_id": 1, "full_name": "Amine Démo", "start_at": "2026-12-28T11:00:00", "status": "active", "specialty": "médecine générale", "doctor_name": "Dr Karim"},
                {"id": 4, "patient_id": 3, "full_name": "Lina Démo", "start_at": "2026-12-28T12:00:00", "status": "cancelled", "specialty": "médecine générale", "doctor_name": "Dr Karim"},
                {"id": 5, "patient_id": 4, "full_name": "Youssef Démo", "start_at": "2026-12-28T13:00:00", "status": "active", "specialty": "cardiologie", "doctor_name": "Dr Leila"},
            ],
        },
    )
    monkeypatch.setitem(
        agent_loop.FUNCTIONS,
        "search_documents",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("pas de RAG")),
    )

    result = agent_loop.run_agent(
        user, "Quels patients ont un rendez-vous en médecine générale ?", NoCallLLM(), context={}
    )

    assert "Patients ayant un rendez-vous actif en médecine générale" in result["answer"]
    assert result["answer"].count("Amine Démo") == 1
    assert "Sara Démo" in result["answer"]
    assert "Lina Démo" not in result["answer"]
    assert "Youssef Démo" not in result["answer"]


def test_document_citations_are_presented_once_in_a_readable_footer():
    raw = (
        "[tarifs.md, Consultations] Cardiologie : 350 dirhams.\n"
        "[tarifs_clinique.pdf, Introduction] Cardiologie : 350 dirhams.\n"
        "Sources : [tarifs.md, Consultations], [tarifs_clinique.pdf, Introduction]"
    )

    result = format_document_answer(
        raw,
        ["[tarifs.md, Consultations]", "[tarifs_clinique.pdf, Introduction]"],
    )

    assert result.count("Cardiologie : 350 dirhams.") == 1
    assert "[" not in result and "]" not in result
    assert "Sources : tarifs.md — Consultations; tarifs_clinique.pdf — Introduction" in result
