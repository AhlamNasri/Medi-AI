"""Tests AppTest du passage secrétaire vers l’assistant et de la restauration."""
from pathlib import Path

from streamlit.testing.v1 import AppTest

from src.db import database
from src.db.seed import seed
from src.security.auth import authenticate
from src.tools.conversations import (
    append_message,
    archive_conversation,
    create_conversation,
    trash_conversation,
)


APP_PATH = Path(__file__).resolve().parents[1] / "app.py"


def test_secretary_restore_button_reopens_archived_trashed_conversation(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "secretary-restore-ui.sqlite3")
    seed()
    user = authenticate("secretaire", "demo123")
    assert user is not None
    conversation_id = create_conversation(user)["conversation_id"]
    append_message(user, conversation_id, "user", "Question à restaurer")
    append_message(user, conversation_id, "assistant", "Réponse conservée")
    archive_conversation(user, conversation_id)
    trash_conversation(user, conversation_id)

    app = AppTest.from_file(str(APP_PATH))
    app.session_state["user"] = user
    app.run(timeout=180)
    assert not app.exception
    app.button(key="enter_secretary_assistant").click().run(timeout=180)
    app.button(key=f"restore_conversation_{conversation_id}").click().run(timeout=180)

    assert not app.exception
    assert app.session_state["secretary_page"] == "assistant"
    assert app.session_state["current_conversation_id"] == conversation_id
    assert [item["content"] for item in app.session_state["messages"]] == [
        "Question à restaurer",
        "Réponse conservée",
    ]
