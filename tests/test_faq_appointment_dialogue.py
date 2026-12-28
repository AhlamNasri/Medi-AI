"""Vérifie les parcours guidés depuis les questions fréquentes."""

from src.agent import appointment_dialogue as dialogue


def test_guided_booking_waits_for_slot_selection(monkeypatch):
    calls = []
    slot = {"id": 12, "start_at": "2030-01-02T09:00:00", "full_name": "Dr Exemple", "specialty": "cardiologie"}
    monkeypatch.setitem(dialogue.FUNCTIONS, "list_availability", lambda user, **kw: {"ok": True, "items": [slot]})

    def book(user, **kw):
        calls.append(kw)
        return {"ok": True, "appointment_id": 7}

    monkeypatch.setitem(dialogue.FUNCTIONS, "book_appointment", book)
    state = {}
    user = {"role": "patient"}
    assert "spécialité" in dialogue.handle_appointment_dialogue(user, "Prendre rendez-vous", state)["answer"]
    assert "motif" in dialogue.handle_appointment_dialogue(user, "Cardiologie", state)["answer"]
    assert "date" in dialogue.handle_appointment_dialogue(user, "Consultation de suivi", state)["answer"]
    assert "Créneaux" in dialogue.handle_appointment_dialogue(user, "demain", state)["answer"]
    assert not calls
    assert "réservé" in dialogue.handle_appointment_dialogue(user, "1", state)["answer"]
    assert calls == [{"slot_id": 12, "reason": "Consultation de suivi"}]
    assert state == {}


def test_guided_cancellation_returns_pending_action(monkeypatch):
    monkeypatch.setitem(dialogue.FUNCTIONS, "list_appointments", lambda user: {
        "ok": True, "items": [{"id": 9, "start_at": "2030-01-02T09:00:00", "status": "active"}],
    })
    monkeypatch.setitem(dialogue.FUNCTIONS, "cancel_appointment", lambda user, action, aid: {
        "ok": True, "pending": {"action": action, "appointment_id": aid},
    })
    state = {}
    user = {"role": "patient"}
    assert "numéro" in dialogue.handle_appointment_dialogue(user, "Annuler un rendez-vous", state)["answer"]
    assert "answer" in dialogue.handle_appointment_dialogue(user, "99", state)
    assert dialogue.handle_appointment_dialogue(user, "9", state)["pending"]["appointment_id"] == 9
    assert state == {}
