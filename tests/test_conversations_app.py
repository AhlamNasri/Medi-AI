"""Tests AppTest du menu, de la persistance et de l’ouverture des conversations."""
from pathlib import Path

from streamlit.testing.v1 import AppTest

from src.db import database
from src.db.seed import seed
from src.security.auth import authenticate
from src.tools.conversations import (
    append_message,
    create_conversation,
    open_conversation,
    save_context,
)


APP_PATH = Path(__file__).resolve().parents[1] / "app.py"


def _authenticated_app(tmp_path, monkeypatch):
    """Prépare une base isolée et ouvre l’application avec patient1 en session."""
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "app-conversations.sqlite3")
    seed()
    user = authenticate("patient1", "demo123")
    assert user is not None
    app = AppTest.from_file(str(APP_PATH))
    app.session_state["user"] = user
    app.run(timeout=60)
    assert not app.exception
    return app, user


def test_apptest_new_rename_search_and_messages_survive_app_restart(tmp_path, monkeypatch):
    app, user = _authenticated_app(tmp_path, monkeypatch)
    first_id = app.session_state["current_conversation_id"]

    app.chat_input[0].set_value("bonjour")
    app.run(timeout=60)
    assert not app.exception
    first = open_conversation(user, first_id)
    assert [message["role"] for message in first["messages"]] == ["user", "assistant"]
    assert first["messages"][0]["content"] == "bonjour"

    app.text_input(key=f"rename_title_{first_id}").set_value("Question paiement")
    app.button(key=f"FormSubmitter:rename_conversation_{first_id}-Renommer").click()
    app.run(timeout=60)
    assert not app.exception
    assert open_conversation(user, first_id)["conversation"]["title"] == "Question paiement"
    app.text_input(key=f"conversation_search_{user['id']}").set_value("paiement")
    app.run(timeout=60)
    assert any(button.key == f"open_conversation_{first_id}" for button in app.button)

    app.button(key="new_conversation").click().run(timeout=60)
    second_id = app.session_state["current_conversation_id"]
    assert second_id != first_id
    assert app.session_state["messages"] == []
    app.chat_input[0].set_value("bonjour")
    app.run(timeout=60)
    app.session_state.dialogue_context["last_slot"] = {"slot_id": 22}
    assert save_context(user, second_id, app.session_state.dialogue_context)["ok"]

    restarted = AppTest.from_file(str(APP_PATH))
    restarted.session_state["user"] = user
    restarted.session_state["pending_action"] = {"action": "cancel", "appointment_id": 88}
    restarted.run(timeout=60)

    assert not restarted.exception
    assert restarted.session_state["current_conversation_id"] == second_id
    assert restarted.session_state["messages"][0]["content"] == "bonjour"
    assert restarted.session_state["dialogue_context"]["last_slot"] == {"slot_id": 22}
    assert restarted.session_state["pending_action"] is None


def test_apptest_reopening_switches_context_and_clears_confirmation(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "app-context.sqlite3")
    seed()
    user = authenticate("patient1", "demo123")
    assert user is not None
    first_id = create_conversation(user)["conversation_id"]
    append_message(user, first_id, "user", "Première conversation")
    first_context = {"user_id": user["id"], "role": user["role"], "last_patient_id": 71}
    assert save_context(user, first_id, first_context)["ok"]
    second_id = create_conversation(user)["conversation_id"]
    append_message(user, second_id, "user", "Deuxième conversation")
    second_context = {
        "user_id": user["id"],
        "role": user["role"],
        "last_patient_id": 93,
        "pending_detail": {"appointment_id": 99},
    }
    assert save_context(user, second_id, second_context)["ok"]

    app = AppTest.from_file(str(APP_PATH))
    app.session_state["user"] = user
    app.session_state["pending_action"] = {"action": "cancel", "appointment_id": 99}
    app.run(timeout=60)
    assert not app.exception
    assert app.session_state["current_conversation_id"] == second_id
    assert app.session_state["dialogue_context"]["last_patient_id"] == 93
    assert app.session_state["dialogue_context"]["pending_detail"] is None
    assert open_conversation(user, second_id)["context"]["pending_detail"] is None
    assert app.session_state["pending_action"] is None

    app.session_state["pending_action"] = {"action": "reschedule", "appointment_id": 99}
    app.button(key=f"open_conversation_{first_id}").click().run(timeout=60)

    assert not app.exception
    assert app.session_state["current_conversation_id"] == first_id
    assert app.session_state["messages"][0]["content"] == "Première conversation"
    assert app.session_state["dialogue_context"]["last_patient_id"] == 71
    assert app.session_state["pending_action"] is None
