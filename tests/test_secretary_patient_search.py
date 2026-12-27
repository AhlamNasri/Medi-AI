"""Tests de la recherche patient réservée au secrétariat."""
from src.agent.loop import run_agent
from src.agent.registry import FUNCTIONS, tools_for
from src.db import database
from src.db.database import connect
from src.db.seed import seed
from src.security.auth import authenticate
from src.tools.secretary import search_patients


def _setup_db(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "patient-search.sqlite3")
    seed()


def test_secretary_searches_name_or_phone_and_gets_appointments(tmp_path, monkeypatch):
    _setup_db(tmp_path, monkeypatch)
    secretary = authenticate("secretaire", "demo123")

    by_name = search_patients(secretary, "sara exemple")
    by_phone = search_patients(secretary, "0600 000 000")

    assert by_name["ok"] is True
    assert len(by_name["items"]) == 1
    assert by_name["items"][0]["full_name"] == "Sara Exemple"
    assert "phone" in by_name["items"][0]
    assert by_name["items"][0]["appointments"]
    assert "reason" not in by_name["items"][0]["appointments"][0]
    assert by_phone["ok"] is True
    assert len(by_phone["items"]) == 5

    with connect() as db:
        audit = db.execute("SELECT target FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()[0]
    assert audit == "patient_ids=1,2,3,4,5"
    assert "Sara" not in audit and "0600" not in audit


def test_search_patients_denies_patient_and_audits_only_ids(tmp_path, monkeypatch):
    _setup_db(tmp_path, monkeypatch)
    patient = authenticate("patient1", "demo123")

    result = search_patients(patient, "Amine")

    assert result == {"ok": False, "error": "Recherche réservée au secrétariat"}
    with connect() as db:
        audit = db.execute(
            "SELECT role,action,target,allowed FROM audit_log ORDER BY id DESC LIMIT 1"
        ).fetchone()
    assert tuple(audit) == ("patient", "search_patients", "patient_ids=none", 0)


def test_patient_search_tool_uses_role_specific_results(tmp_path, monkeypatch):
    _setup_db(tmp_path, monkeypatch)
    secretary = authenticate("secretaire", "demo123")
    patient = authenticate("patient1", "demo123")
    doctor = authenticate("medecin1", "demo123")

    tool_names = lambda user: {item["function"]["name"] for item in tools_for(user)}

    assert "search_patients" in tool_names(secretary)
    assert "search_patients" not in tool_names(patient)
    assert "search_patients" in tool_names(doctor)
    secretary_result = FUNCTIONS["search_patients"](secretary, "Amine")
    doctor_result = FUNCTIONS["search_patients"](doctor, "Amine")
    assert "phone" in secretary_result["items"][0]
    assert "appointments" in secretary_result["items"][0]
    assert set(doctor_result["items"][0]) == {"id", "full_name"}


def test_assistant_asks_which_patient_when_search_is_ambiguous(tmp_path, monkeypatch):
    _setup_db(tmp_path, monkeypatch)
    secretary = authenticate("secretaire", "demo123")

    class SearchToolLLM:
        def chat(self, messages, tools=None):
            assert any(item["function"]["name"] == "search_patients" for item in tools)
            return {"message": {"tool_calls": [{"function": {
                "name": "search_patients", "arguments": {"query": "Exemple"}
            }}]}}

    result = run_agent(secretary, "Recherche le patient Exemple", SearchToolLLM())

    assert result["ok"] is True
    assert "Plusieurs patients correspondent" in result["answer"]
    assert "Lequel souhaitez-vous sélectionner" in result["answer"]
    assert "patient n°" in result["answer"]
