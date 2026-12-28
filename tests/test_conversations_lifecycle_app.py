"""Tests AppTest des archives, de la corbeille et des confirmations."""
from pathlib import Path

from streamlit.testing.v1 import AppTest

from src.db import database
from src.db.database import connect
from src.db.seed import seed
from src.security.auth import authenticate
from src.tools.conversations import append_message, create_conversation, list_conversations, open_conversation, save_context, trash_conversation


APP_PATH = Path(__file__).resolve().parents[1] / "app.py"


def _app_for_user(tmp_path, monkeypatch):
    """Prépare une base de démonstration et une session patient isolées."""
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "conversation-lifecycle.sqlite3")
    seed()
    user = authenticate("patient1", "demo123")
    assert user is not None
    app = AppTest.from_file(str(APP_PATH))
    app.session_state["user"] = user
    app.run(timeout=60)
    assert not app.exception
    return app, user


def _counts_of_unrelated_data():
    with connect() as db:
        return {
            table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("appointments", "medical_records", "reports", "audit_log")
        }


def test_apptest_archive_open_trash_restore_and_confirmed_permanent_delete(tmp_path, monkeypatch):
    app, user = _app_for_user(tmp_path, monkeypatch)
    unrelated_before = _counts_of_unrelated_data()
    conversation_id = app.session_state["current_conversation_id"]
    append_message(user, conversation_id, "user", "Question à archiver")
    append_message(user, conversation_id, "assistant", "Réponse conservée jusqu’à suppression.")
    save_context(user, conversation_id, {"user_id": user["id"], "role": user["role"], "last_slot": {"slot_id": 18}})
    app.run(timeout=60)

    app.button(key=f"archive_conversation_{conversation_id}").click().run(timeout=60)
    assert open_conversation(user, conversation_id)["conversation"]["archived_at"] is not None
    assert any(button.key == f"open_archived_conversation_{conversation_id}" for button in app.button)

    app.button(key=f"open_archived_conversation_{conversation_id}").click().run(timeout=60)
    assert app.session_state["current_conversation_id"] == conversation_id
    assert app.session_state["messages"][0]["content"] == "Question à archiver"
    assert app.session_state["dialogue_context"]["last_slot"] == {"slot_id": 18}
    assert open_conversation(user, conversation_id)["conversation"]["archived_at"] is None

    app.button(key=f"trash_conversation_{conversation_id}").click().run(timeout=60)
    assert open_conversation(user, conversation_id)["conversation"]["deleted_at"] is not None
    app.button(key=f"restore_conversation_{conversation_id}").click().run(timeout=60)
    assert open_conversation(user, conversation_id)["conversation"]["deleted_at"] is None

    app.button(key=f"trash_conversation_{conversation_id}").click().run(timeout=60)
    app.button(key=f"request_delete_conversation_{conversation_id}").click().run(timeout=60)
    assert open_conversation(user, conversation_id)["ok"]
    with connect() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM conversation_messages WHERE conversation_id=?", (conversation_id,)
        ).fetchone()[0] == 2
    app.button(key="confirm_conversation_delete").click().run(timeout=60)

    assert open_conversation(user, conversation_id)["ok"] is False
    with connect() as db:
        assert db.execute("SELECT COUNT(*) FROM conversations WHERE id=?", (conversation_id,)).fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM conversation_messages WHERE conversation_id=?", (conversation_id,)).fetchone()[0] == 0
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    assert _counts_of_unrelated_data() == unrelated_before
    assert not app.exception


def test_apptest_empty_trash_requires_confirmation_and_erases_messages(tmp_path, monkeypatch):
    app, user = _app_for_user(tmp_path, monkeypatch)
    conversation_id = create_conversation(user)["conversation_id"]
    append_message(user, conversation_id, "user", "Message à effacer par vidage")
    save_context(user, conversation_id, {"user_id": user["id"], "role": user["role"], "last_patient_id": 42})
    trash_conversation(user, conversation_id)
    app.run(timeout=60)

    app.button(key="request_empty_trash").click().run(timeout=60)
    assert open_conversation(user, conversation_id)["ok"]
    with connect() as db:
        assert db.execute("SELECT COUNT(*) FROM conversation_messages WHERE conversation_id=?", (conversation_id,)).fetchone()[0] == 1

    app.button(key="confirm_conversation_delete").click().run(timeout=60)

    assert open_conversation(user, conversation_id)["ok"] is False
    with connect() as db:
        assert db.execute("SELECT COUNT(*) FROM conversations WHERE id=?", (conversation_id,)).fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM conversation_messages WHERE conversation_id=?", (conversation_id,)).fetchone()[0] == 0
    assert not app.exception


def test_apptest_conversation_sections_load_for_all_roles(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "conversation-roles.sqlite3")
    seed()

    for username, expected_role in (
        ("patient1", "patient"),
        ("secretaire", "secretaire"),
        ("medecin1", "medecin"),
    ):
        user = authenticate(username, "demo123")
        assert user is not None and user["role"] == expected_role
        app = AppTest.from_file(str(APP_PATH))
        app.session_state["user"] = user
        app.run(timeout=60)
        assert not app.exception
        owned = list_conversations(user)
        assert owned["ok"] and len(owned["items"]) == 1
        assert app.session_state["current_conversation_id"] == owned["items"][0]["id"]
