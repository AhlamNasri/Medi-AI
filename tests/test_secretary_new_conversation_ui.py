"""Vérifie que créer un fil secrétaire mène directement au chat."""
from pathlib import Path

from streamlit.testing.v1 import AppTest

from src.db import database
from src.db.seed import seed
from src.security.auth import authenticate


APP_PATH = Path(__file__).resolve().parents[1] / "app.py"


def test_secretary_new_conversation_has_one_create_button_and_visible_chat(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "secretary-ui.sqlite3")
    seed()
    user = authenticate("secretaire", "demo123")
    assert user is not None

    app = AppTest.from_file(str(APP_PATH))
    app.session_state["user"] = user
    app.run(timeout=180)

    assert not app.exception
    assert "secretary_page" in app.session_state
    assert app.session_state["secretary_page"] == "workspace"
    assert app.button(key="workspace_logout")
    assert app.button(key="enter_secretary_assistant")
    assert not any(button.key == "new_conversation" for button in app.button)

    app.button(key="enter_secretary_assistant").click().run(timeout=180)
    assert not app.exception
    assert app.session_state["secretary_page"] == "assistant"
    assert len([button for button in app.button if button.key == "new_conversation"]) == 1
    assert len([button for button in app.button if button.label == "Nouvelle conversation"]) == 1
    assert len(app.chat_input) == 1
    assert not any(field.label == "Rechercher une conversation" for field in app.text_input)

    previous_id = app.session_state["current_conversation_id"]
    app.button(key="new_conversation").click().run(timeout=180)

    assert not app.exception
    assert app.session_state["current_conversation_id"] != previous_id
    assert app.session_state["messages"] == []
    assert len([button for button in app.button if button.label == "Nouvelle conversation"]) == 1
    assert len(app.chat_input) == 1
