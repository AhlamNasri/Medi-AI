"""Vérifie que les suivis reprennent la dernière liste affichée."""
from datetime import date

import src.agent.loop as agent_loop


class NoCallLLM:
    """Échoue si un suivi clair est envoyé au modèle au lieu du contexte."""

    def chat(self, messages, tools=None):
        raise AssertionError("le suivi doit être résolu avec les derniers résultats affichés")


def _history() -> list[dict]:
    return [
        {"role": "user", "content": "Quels créneaux sont disponibles en cardiologie lundi ?"},
        {
            "role": "assistant",
            "content": (
                "Créneaux libres pour cardiologie le 28 décembre 2026 :\n"
                "- 2026-12-28T10:00 — Dr Leila Démo (cardiologie, créneau 8)\n"
                "- 2026-12-28T11:00 — Dr Leila Démo (cardiologie, créneau 9)\n"
                "- 2026-12-28T14:00 — Dr Leila Démo (cardiologie, créneau 10)"
            ),
        },
    ]


def test_daypart_followup_reuses_prior_specialty_and_date(monkeypatch) -> None:
    fixed_today = date(2026, 12, 26)
    parse = agent_loop._availability_filters_from_text
    monkeypatch.setattr(agent_loop, "_availability_filters_from_text", lambda text: parse(text, today=fixed_today))
    received = []
    items = [
        {"id": 8, "start_at": "2026-12-28T10:00:00", "full_name": "Dr Leila Démo", "specialty": "cardiologie"},
        {"id": 9, "start_at": "2026-12-28T11:00:00", "full_name": "Dr Leila Démo", "specialty": "cardiologie"},
        {"id": 10, "start_at": "2026-12-28T14:00:00", "full_name": "Dr Leila Démo", "specialty": "cardiologie"},
    ]

    def list_availability(user, **filters):
        received.append(filters)
        return {"ok": True, "items": items}

    monkeypatch.setitem(agent_loop.FUNCTIONS, "list_availability", list_availability)
    result = agent_loop.run_agent(
        {"id": 1, "role": "patient"}, "Et le matin ?", llm=NoCallLLM(), history=_history()
    )

    assert received == [{"specialty": "cardiologie", "date_from": "2026-12-28", "date_to": "2026-12-28"}]
    assert "créneau 8" in result["answer"] and "créneau 9" in result["answer"]
    assert "créneau 10" not in result["answer"]
    assert "le matin" in result["answer"]


def test_ordinal_selection_uses_displayed_slot_and_requests_reason(monkeypatch) -> None:
    def should_not_book(*args, **kwargs):
        raise AssertionError("aucune réservation n'est faite sans motif")

    monkeypatch.setitem(agent_loop.FUNCTIONS, "book_appointment", should_not_book)
    result = agent_loop.run_agent(
        {"id": 1, "role": "patient"}, "Prends le deuxième", llm=NoCallLLM(), history=_history()
    )

    assert "créneau n° 9" in result["answer"]
    assert "28 décembre 2026 à 11 h 00" in result["answer"]
    assert "motif" in result["answer"].casefold()


def test_ordinal_outside_displayed_results_asks_without_action(monkeypatch) -> None:
    history = _history()
    history[-1]["content"] = "Créneaux libres pour cardiologie lundi :\n- 2026-12-28T10:00 — créneau 8"
    monkeypatch.setitem(
        agent_loop.FUNCTIONS,
        "book_appointment",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("aucune réservation")),
    )
    result = agent_loop.run_agent(
        {"id": 1, "role": "patient"}, "Prends le deuxième", llm=NoCallLLM(), history=history
    )
    assert "ne contient pas ce créneau" in result["answer"]
