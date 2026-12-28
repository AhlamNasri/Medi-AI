"""Vérifie qu'un motif de réservation vient de l'utilisateur."""
from pathlib import Path

import pytest

import src.agent.loop as agent_loop
import src.db.database as database
from src.db.seed import seed
from src.security.auth import authenticate
from src.tools.appointments import execute_change


class BookingLLM:
    """Faux modèle qui tente de réserver avec un motif fourni par lui-même."""

    def __init__(self, slot_id: int, reason: str = "Visite de suivi") -> None:
        self.slot_id = slot_id
        self.reason = reason
        self.called = False

    def chat(self, messages, tools=None):
        self.called = True
        return {
            "message": {
                "content": "",
                "tool_calls": [{
                    "function": {
                        "name": "book_appointment",
                        "arguments": {"slot_id": self.slot_id, "reason": self.reason},
                    }
                }],
            }
        }


def _setup_patient(tmp_path: Path, monkeypatch) -> tuple[dict, int]:
    db_path = tmp_path / "patient.sqlite3"
    monkeypatch.setattr(database, "DB_PATH", db_path)
    seed()
    user = authenticate("patient1", "demo123")
    assert user is not None
    with database.connect() as db:
        slot = db.execute(
            "SELECT id FROM slots WHERE is_booked=0 ORDER BY start_at LIMIT 1"
        ).fetchone()
    assert slot is not None
    return user, int(slot["id"])


@pytest.mark.parametrize("utterance", [
    "Prends le créneau numéro {slot}",
    "Je voudrais réserver le slot {slot}",
])
def test_agent_asks_for_missing_reason_and_ignores_model_invention(
    tmp_path, monkeypatch, utterance: str
) -> None:
    user, slot_id = _setup_patient(tmp_path, monkeypatch)
    model = BookingLLM(slot_id)
    original = agent_loop.FUNCTIONS["book_appointment"]
    calls = []

    def traced(session, **arguments):
        calls.append(arguments)
        return original(session, **arguments)

    monkeypatch.setitem(agent_loop.FUNCTIONS, "book_appointment", traced)
    result = agent_loop.run_agent(user, utterance.format(slot=slot_id), llm=model)

    assert model.called
    assert result["ok"]
    assert "motif" in result["answer"].casefold()
    assert calls == []
    with database.connect() as db:
        booked = db.execute("SELECT is_booked FROM slots WHERE id=?", (slot_id,)).fetchone()
        appointments = db.execute("SELECT COUNT(*) FROM appointments WHERE slot_id=?", (slot_id,)).fetchone()[0]
    assert booked["is_booked"] == 0
    assert appointments == 0


def test_agent_uses_only_the_reason_supplied_by_the_user(tmp_path, monkeypatch) -> None:
    user, slot_id = _setup_patient(tmp_path, monkeypatch)
    model = BookingLLM(slot_id, reason="Visite de routine inventée")
    original = agent_loop.FUNCTIONS["book_appointment"]
    sent_arguments = []

    def traced(session, **arguments):
        sent_arguments.append(arguments.copy())
        return original(session, **arguments)

    monkeypatch.setitem(agent_loop.FUNCTIONS, "book_appointment", traced)
    result = agent_loop.run_agent(
        user,
        f"Réserve le créneau {slot_id} pour une consultation de suivi.",
        llm=model,
    )

    assert model.called
    assert result["ok"]
    assert sent_arguments == [{"slot_id": slot_id, "reason": "consultation de suivi"}]
    pending = result["pending"]
    assert pending["action"] == "book"
    assert pending["reason"] == "consultation de suivi"
    with database.connect() as db:
        count = db.execute(
            "SELECT COUNT(*) FROM appointments WHERE slot_id=?", (slot_id,)
        ).fetchone()[0]
    assert count == 0

    assert execute_change(user, pending)["ok"]
    with database.connect() as db:
        saved = db.execute("SELECT reason FROM appointments WHERE slot_id=?", (slot_id,)).fetchone()
    assert saved is not None
    assert saved["reason"] == "consultation de suivi"
