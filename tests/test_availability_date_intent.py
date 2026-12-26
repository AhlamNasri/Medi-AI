"""Tests des filtres de disponibilités déduits par le code."""
from datetime import date

import src.agent.loop as agent_loop
from src.tools.appointments import _normalize_specialty


def test_weekday_and_specialty_are_resolved_from_fixed_today():
    filters = agent_loop._availability_filters_from_text(
        "Il me faut un cardiologue lundi", today=date(2026, 12, 26)
    )
    assert filters == {
        "specialty": "cardiologie",
        "date_from": "2026-12-28",
        "date_to": "2026-12-28",
    }


def test_tomorrow_and_general_practitioner_map_to_database_specialty():
    filters = agent_loop._availability_filters_from_text(
        "Je voudrais un généraliste demain", today=date(2026, 12, 26)
    )
    assert filters["specialty"] == "médecine générale"
    assert filters["date_from"] == filters["date_to"] == "2026-12-27"
    assert _normalize_specialty("Généraliste") == _normalize_specialty("médecine générale")
    assert _normalize_specialty("cardiology") == _normalize_specialty("cardiologie")


def test_bad_model_filters_are_replaced_by_user_intent(monkeypatch):
    fixed_today = date(2026, 12, 26)
    original_parse = agent_loop._availability_filters_from_text
    monkeypatch.setattr(
        agent_loop,
        "_availability_filters_from_text",
        lambda text: original_parse(text, today=fixed_today),
    )
    received = []

    def fake_availability(user, **filters):
        received.append(filters)
        return {"ok": True, "items": []}

    monkeypatch.setitem(agent_loop.FUNCTIONS, "list_availability", fake_availability)

    class WrongArgumentsLLM:
        def chat(self, messages, tools=None):
            return {
                "message": {
                    "content": "",
                    "tool_calls": [{
                        "function": {
                            "name": "list_availability",
                            "arguments": {
                                "specialty": "cardiology",
                                "date_from": "2026-12-26",
                                "date_to": "2026-12-26",
                                "doctor_id": 2,
                            },
                        }
                    }],
                }
            }

    result = agent_loop.run_agent(
        {"id": 1, "role": "patient"}, "Il me faut un cardiologue lundi", llm=WrongArgumentsLLM()
    )
    assert received == [{"specialty": "cardiologie", "date_from": "2026-12-28", "date_to": "2026-12-28"}]
    assert "cardiologie" in result["answer"] and "28 décembre 2026" in result["answer"]
