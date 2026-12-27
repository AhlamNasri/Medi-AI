"""Tests de l’état structuré et des références simples des trois rôles."""
import src.agent.loop as agent_loop
from src.agent.context import confirmation_summary, ensure_context, new_context, update_from_tool


class NoCallLLM:
    """Échoue si une référence déterministe part au modèle."""

    def chat(self, messages, tools=None):
        raise AssertionError("la référence doit utiliser l’état structuré")


def test_structured_availability_state_resolves_daypart_for_all_roles(monkeypatch):
    calls = []

    def list_availability(user, **filters):
        calls.append((user["role"], filters))
        return {
            "ok": True,
            "items": [{"id": 12, "start_at": "2027-01-04T10:00:00", "full_name": "Dr A", "specialty": "cardiologie"}],
        }

    monkeypatch.setitem(agent_loop.FUNCTIONS, "list_availability", list_availability)
    for role in ("patient", "secretaire", "medecin"):
        user = {"id": 1, "role": role}
        context = new_context(user)
        update_from_tool(
            context,
            user,
            "list_availability",
            {"specialty": "cardiologie", "date_from": "2027-01-04", "date_to": "2027-01-04"},
            {"ok": True, "items": [{"id": 12, "start_at": "2027-01-04T10:00:00", "full_name": "Dr A", "specialty": "cardiologie"}]},
        )

        result = agent_loop.run_agent(user, "Et le matin ?", llm=NoCallLLM(), context=context)

        assert result["ok"] is True
        assert calls[-1] == (role, {"specialty": "cardiologie", "date_from": "2027-01-04", "date_to": "2027-01-04"})


def test_ordinal_booking_reference_uses_structured_slot_and_still_asks_reason(monkeypatch):
    user = {"id": 1, "role": "patient"}
    context = new_context(user)
    update_from_tool(
        context,
        user,
        "list_availability",
        {"specialty": "cardiologie", "date_from": "2027-01-04", "date_to": "2027-01-04"},
        {"ok": True, "items": [
            {"id": 12, "start_at": "2027-01-04T10:00:00", "full_name": "Dr A", "specialty": "cardiologie"},
            {"id": 13, "start_at": "2027-01-04T11:00:00", "full_name": "Dr A", "specialty": "cardiologie"},
        ]},
    )
    monkeypatch.setitem(agent_loop.FUNCTIONS, "book_appointment", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("le motif manque")))

    result = agent_loop.run_agent(user, "Prends le deuxième", llm=NoCallLLM(), context=context)

    assert "créneau n° 13" in result["answer"]
    assert "04 à 11:00" in result["answer"]
    assert "motif" in result["answer"].casefold()


def test_ordinal_appointment_cancellation_returns_confirmation_with_patient_and_date(monkeypatch):
    user = {"id": 1, "role": "secretaire"}
    context = new_context(user)
    update_from_tool(
        context,
        user,
        "list_appointments",
        {},
        {"ok": True, "items": [
            {"id": 31, "patient_id": 9, "full_name": "Noé Exemple", "start_at": "2027-01-04T10:00:00", "status": "active"},
            {"id": 32, "patient_id": 10, "full_name": "Léa Exemple", "start_at": "2027-01-04T11:00:00", "status": "active"},
        ]},
    )
    calls = []

    def request_change(user, action, appointment_id, new_slot_id=None):
        calls.append((user["role"], action, appointment_id))
        return {"ok": True, "pending": {"action": action, "appointment_id": appointment_id}}

    monkeypatch.setattr("src.tools.appointments.request_change", request_change)
    result = agent_loop.run_agent(user, "Annule le deuxième rendez-vous", llm=NoCallLLM(), context=context)

    assert calls == [("secretaire", "cancel", 32)]
    assert result["pending"]["appointment_id"] == 32
    assert context["pending_detail"]["patient_name"] == "Léa Exemple"
    assert context["pending_detail"]["start_at"] == "2027-01-04T11:00:00"
    summary = confirmation_summary(context, user, result["pending"])
    assert "Léa Exemple" in summary
    assert "lundi 4 janvier 2027 à 11:00" in summary


def test_secretary_followup_uses_structured_search_result_not_display_text(monkeypatch):
    user = {"id": 2, "role": "secretaire"}
    context = new_context(user)
    update_from_tool(
        context,
        user,
        "search_patients",
        {"query": "recherche"},
        {"ok": True, "items": [{"patient_id": 41, "full_name": "Éléonore Exemple", "phone": "0612345678", "appointments": []}]},
    )
    calls = []

    def search_patients(user, query):
        calls.append((user["role"], query))
        return {"ok": True, "items": [{"patient_id": 41, "full_name": "Éléonore Exemple", "phone": "0612345678", "appointments": []}]}

    monkeypatch.setitem(agent_loop.FUNCTIONS, "search_patients", search_patients)
    result = agent_loop.run_agent(
        user,
        "Donne-moi des informations sur elle",
        llm=NoCallLLM(),
        history=[{"role": "assistant", "content": "Ce texte ne contient aucun patient."}],
        context=context,
    )

    assert calls == [("secretaire", "Éléonore Exemple")]
    assert "Éléonore Exemple" in result["answer"]


def test_empty_search_clears_previous_patient_and_reference_requests_clarification(monkeypatch):
    user = {"id": 2, "role": "secretaire"}
    context = new_context(user)
    update_from_tool(context, user, "search_patients", {}, {"ok": True, "items": [{"patient_id": 41, "full_name": "Éléonore Exemple"}]})
    update_from_tool(context, user, "search_patients", {}, {"ok": True, "items": []})
    monkeypatch.setitem(agent_loop.FUNCTIONS, "search_documents", lambda user, query: (_ for _ in ()).throw(AssertionError("ne pas partir au RAG")))

    result = agent_loop.run_agent(user, "Et sur elle ?", llm=NoCallLLM(), context=context)

    assert context["last_patient_id"] is None
    assert "patient unique" in result["answer"].casefold()


def test_context_is_cleared_when_authenticated_account_changes():
    first = new_context({"id": 1, "role": "patient"})
    first["last_patient_id"] = 55

    changed = ensure_context(first, {"id": 2, "role": "patient"})

    assert changed["user_id"] == 2
    assert changed["last_patient_id"] is None


def test_new_patient_search_replaces_previous_patient():
    user = {"id": 2, "role": "secretaire"}
    context = new_context(user)
    update_from_tool(context, user, "search_patients", {}, {"ok": True, "items": [{"patient_id": 41, "full_name": "Premier Exemple"}]})

    update_from_tool(context, user, "search_patients", {}, {"ok": True, "items": [{"patient_id": 72, "full_name": "Deuxième Exemple"}]})

    assert context["last_patient_id"] == 72
    assert context["last_patient_name"] == "Deuxième Exemple"
    assert context["last_appointment"] is None


def test_reference_without_context_asks_for_clarification():
    user = {"id": 1, "role": "patient"}

    result = agent_loop.run_agent(user, "Et sur lui ?", llm=NoCallLLM(), context=new_context(user))

    assert "précisez" in result["answer"].casefold()


def test_ambiguous_slot_pronoun_does_not_book(monkeypatch):
    user = {"id": 1, "role": "patient"}
    context = new_context(user)
    update_from_tool(
        context,
        user,
        "list_availability",
        {},
        {"ok": True, "items": [
            {"id": 12, "start_at": "2027-01-04T10:00:00"},
            {"id": 13, "start_at": "2027-01-04T11:00:00"},
        ]},
    )
    monkeypatch.setitem(agent_loop.FUNCTIONS, "book_appointment", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("pas de créneau deviné")))

    result = agent_loop.run_agent(user, "Réserve ce créneau pour une consultation", llm=NoCallLLM(), context=context)

    assert "plusieurs éléments" in result["answer"].casefold()


def test_doctor_patient_reference_reuses_structured_record_identity(monkeypatch):
    user = {"id": 3, "role": "medecin"}
    context = new_context(user)
    update_from_tool(context, user, "summarize_record", {"patient_id": 67}, {"ok": True, "items": [{"date": "2027-01-01", "content": "Note."}]})
    calls = []

    def summarize_record(user, patient_id):
        calls.append((user["role"], patient_id))
        return {"ok": True, "items": [{"date": "2027-01-01", "content": "Note."}]}

    monkeypatch.setitem(agent_loop.FUNCTIONS, "summarize_record", summarize_record)
    result = agent_loop.run_agent(user, "Donne-moi plus d’informations sur lui", llm=NoCallLLM(), context=context)

    assert calls == [("medecin", 67)]
    assert "patient 67" in result["answer"]
