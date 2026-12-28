"""Vérifie les formulations usuelles de recherche de disponibilités."""
from datetime import date

import src.agent.loop as agent_loop


class WrongAvailabilityLLM:
    """Faux modèle qui propose des filtres contraires à la demande."""

    def __init__(self) -> None:
        self.calls = 0

    def chat(self, messages, tools=None):
        self.calls += 1
        return {
            "message": {
                "content": "",
                "tool_calls": [{
                    "function": {
                        "name": "list_availability",
                        "arguments": {
                            "specialty": "cardiologie",
                            "doctor_id": 2,
                            "date_from": "2020-01-01",
                            "date_to": "2020-01-01",
                        },
                    }
                }],
            }
        }


def _fix_today(monkeypatch) -> None:
    parse = agent_loop._availability_filters_from_text
    monkeypatch.setattr(agent_loop, "_availability_filters_from_text", lambda text: parse(text, today=date(2026, 12, 26)))


def test_general_practitioner_request_routes_directly_and_ignores_wrong_llm_filters(monkeypatch) -> None:
    _fix_today(monkeypatch)
    model = WrongAvailabilityLLM()
    received = []

    def list_availability(user, **filters):
        received.append(filters)
        return {"ok": True, "items": []}

    monkeypatch.setitem(agent_loop.FUNCTIONS, "list_availability", list_availability)
    result = agent_loop.run_agent(
        {"id": 1, "role": "patient"}, "Je voudrais voir un généraliste lundi", llm=model
    )

    assert model.calls == 0
    assert received == [{"specialty": "médecine générale", "date_from": "2026-12-28", "date_to": "2026-12-28"}]
    assert "médecine générale" in result["answer"]
    assert "28 décembre 2026" in result["answer"]


def test_numeric_date_is_parsed_and_searched_by_code(monkeypatch) -> None:
    _fix_today(monkeypatch)
    model = WrongAvailabilityLLM()
    received = []
    monkeypatch.setitem(
        agent_loop.FUNCTIONS,
        "list_availability",
        lambda user, **filters: (received.append(filters) or {"ok": True, "items": []}),
    )
    result = agent_loop.run_agent(
        {"id": 1, "role": "patient"},
        "Quels sont les créneaux pour le cardiologue le 28/12/2026 ?",
        llm=model,
    )
    assert model.calls == 0
    assert received == [{"specialty": "cardiologie", "date_from": "2026-12-28", "date_to": "2026-12-28"}]
    assert "28 décembre 2026" in result["answer"]


def test_next_week_covers_the_next_monday_through_sunday(monkeypatch) -> None:
    _fix_today(monkeypatch)
    assert agent_loop._availability_filters_from_text(
        "Quels créneaux sont disponibles la semaine prochaine ?"
    ) == {"date_from": "2026-12-28", "date_to": "2027-01-03"}


def test_direct_daypart_filters_results_in_code(monkeypatch) -> None:
    _fix_today(monkeypatch)
    model = WrongAvailabilityLLM()
    items = [
        {"id": 8, "start_at": "2026-12-28T10:00:00", "full_name": "Dr Leila Démo", "specialty": "cardiologie"},
        {"id": 10, "start_at": "2026-12-28T14:00:00", "full_name": "Dr Leila Démo", "specialty": "cardiologie"},
    ]
    calls = []

    def list_availability(user, **filters):
        calls.append(filters)
        return {"ok": True, "items": items}

    monkeypatch.setitem(agent_loop.FUNCTIONS, "list_availability", list_availability)
    result = agent_loop.run_agent(
        {"id": 1, "role": "patient"},
        "Quels créneaux sont disponibles en cardiologie lundi après-midi ?",
        llm=model,
    )

    assert model.calls == 0
    assert calls == [{"specialty": "cardiologie", "date_from": "2026-12-28", "date_to": "2026-12-28"}]
    assert "créneau 10" in result["answer"]
    assert "créneau 8" not in result["answer"]
    assert "l'après-midi" in result["answer"]


def test_transliterated_darija_availability_is_resolved_by_code(monkeypatch) -> None:
    _fix_today(monkeypatch)
    model = WrongAvailabilityLLM()
    received = []
    monkeypatch.setitem(
        agent_loop.FUNCTIONS,
        "list_availability",
        lambda user, **filters: (received.append(filters) or {"ok": True, "items": []}),
    )
    result = agent_loop.run_agent(
        {"id": 1, "role": "patient"},
        "bghit rendez-vous cardiologue nhar ltnin",
        llm=model,
    )
    assert model.calls == 0
    assert received == [{"specialty": "cardiologie", "date_from": "2026-12-28", "date_to": "2026-12-28"}]
    assert "cardiologie" in result["answer"]
    assert "28 décembre 2026" in result["answer"]


def test_typo_in_provider_request_still_routes_to_availability(monkeypatch) -> None:
    _fix_today(monkeypatch)
    model = WrongAvailabilityLLM()
    received = []
    monkeypatch.setitem(
        agent_loop.FUNCTIONS,
        "list_availability",
        lambda user, **filters: (received.append(filters) or {"ok": True, "items": []}),
    )
    agent_loop.run_agent(
        {"id": 1, "role": "patient"}, "je ve un cardiologue lundi svp", llm=model
    )
    assert model.calls == 0
    assert received == [{"specialty": "cardiologie", "date_from": "2026-12-28", "date_to": "2026-12-28"}]
