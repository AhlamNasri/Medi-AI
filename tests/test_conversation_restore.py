"""Vérifie qu'une conversation restaurée revient dans la liste active."""
from src.db import database
from src.db.seed import seed
from src.security.auth import authenticate
from src.tools.conversations import (
    append_message,
    archive_conversation,
    create_conversation,
    list_conversations,
    open_conversation,
    restore_conversation,
    trash_conversation,
)


def test_restore_from_trash_clears_archive_and_keeps_messages(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "restore-conversation.sqlite3")
    seed()
    user = authenticate("patient1", "demo123")
    assert user is not None
    conversation_id = create_conversation(user)["conversation_id"]
    append_message(user, conversation_id, "user", "Question conservée")
    append_message(user, conversation_id, "assistant", "Réponse conservée")
    assert archive_conversation(user, conversation_id)["ok"]
    assert trash_conversation(user, conversation_id)["ok"]

    assert restore_conversation(user, conversation_id)["ok"]

    opened = open_conversation(user, conversation_id)
    assert opened["ok"]
    assert opened["conversation"]["deleted_at"] is None
    assert opened["conversation"]["archived_at"] is not None
    assert [message["content"] for message in opened["messages"]] == [
        "Question conservée",
        "Réponse conservée",
    ]
    assert not list_conversations(user, section="active")["items"]
    assert [item["id"] for item in list_conversations(user, section="archive")["items"]] == [conversation_id]
    assert not list_conversations(user, section="trash")["items"]
