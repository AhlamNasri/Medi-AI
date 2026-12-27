"""Tests de propriété, de migration et de suppression des conversations."""
from src.db import database
from src.db.database import connect, initialize
from src.security.auth import create_user
from src.tools import conversations


def _users(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "conversations.sqlite3")
    initialize()
    with connect() as db:
        first_id = create_user(db, "patient-a", "secret", "patient")
        second_id = create_user(db, "patient-b", "secret", "patient")
        secretary_id = create_user(db, "staff-a", "secret", "secretaire")
        doctor_id = create_user(db, "doctor-a", "secret", "medecin")
    return (
        {"id": first_id, "role": "patient"},
        {"id": second_id, "role": "patient"},
        {"id": secretary_id, "role": "secretaire"},
        {"id": doctor_id, "role": "medecin"},
    )


def test_existing_database_migration_is_idempotent_and_foreign_keys_are_enabled(tmp_path, monkeypatch):
    first, _, _, _ = _users(tmp_path, monkeypatch)
    with connect() as db:
        before_users = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1

    initialize()
    with connect() as db:
        assert db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == before_users
        assert db.execute("SELECT id FROM users WHERE id=?", (first["id"],)).fetchone() is not None
        assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        names = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"conversations", "conversation_messages"} <= names


def test_conversation_tools_hide_other_users_and_ignore_untrusted_owner_argument(tmp_path, monkeypatch):
    first, second, _, _ = _users(tmp_path, monkeypatch)
    created = conversations.create_conversation({**first, "user_id": second["id"]})
    conversation_id = created["conversation_id"]
    assert created["ok"]
    assert conversations.append_message(first, conversation_id, "user", "Question privée") == {
        "ok": True,
        "title": "Question privée",
    }

    own = conversations.open_conversation(first, conversation_id)
    other_list = conversations.list_conversations(second)
    other_open = conversations.open_conversation(second, conversation_id)
    other_rename = conversations.rename_conversation(second, conversation_id, "Titre forcé")
    other_trash = conversations.trash_conversation(second, conversation_id)

    assert own["ok"] and own["messages"][0]["content"] == "Question privée"
    assert other_list["items"] == []
    assert other_open == {"ok": False, "error": "Conversation introuvable"}
    assert other_rename == other_open
    assert other_trash == other_open
    assert conversations.open_conversation(first, conversation_id)["conversation"]["title"] == "Question privée"


def test_archive_trash_restore_and_search_are_owner_scoped(tmp_path, monkeypatch):
    first, second, _, _ = _users(tmp_path, monkeypatch)
    conversation_id = conversations.create_conversation(first)["conversation_id"]
    conversations.append_message(first, conversation_id, "user", "Question sur les horaires")

    assert conversations.archive_conversation(first, conversation_id)["ok"]
    assert conversations.list_conversations(first, section="archive")["items"][0]["id"] == conversation_id
    assert conversations.list_conversations(first, section="active")["items"] == []
    assert conversations.list_conversations(first, section="archive", query="horaires")["items"]
    assert conversations.list_conversations(second, section="archive")["items"] == []
    assert conversations.trash_conversation(first, conversation_id)["ok"]
    assert conversations.list_conversations(first, section="trash")["items"][0]["id"] == conversation_id
    assert conversations.restore_conversation(first, conversation_id)["ok"]
    assert conversations.list_conversations(first, section="archive")["items"][0]["id"] == conversation_id
    assert conversations.unarchive_conversation(first, conversation_id)["ok"]
    assert conversations.list_conversations(first, section="active")["items"][0]["id"] == conversation_id


def test_permanent_delete_removes_messages_context_and_only_owned_conversation(tmp_path, monkeypatch):
    first, second, _, _ = _users(tmp_path, monkeypatch)
    first_id = conversations.create_conversation(first)["conversation_id"]
    second_id = conversations.create_conversation(second)["conversation_id"]
    conversations.append_message(first, first_id, "user", "Contenu à supprimer")
    conversations.save_context(first, first_id, {"last_slot": {"slot_id": 17}})
    conversations.append_message(second, second_id, "user", "À conserver")
    assert conversations.trash_conversation(first, first_id)["ok"]

    assert conversations.delete_conversation_permanently(second, first_id) == {
        "ok": False,
        "error": "Conversation introuvable",
    }
    assert conversations.delete_conversation_permanently(first, first_id)["ok"]
    assert conversations.open_conversation(first, first_id)["ok"] is False
    assert conversations.open_conversation(second, second_id)["messages"][0]["content"] == "À conserver"
    with connect() as db:
        assert db.execute("SELECT COUNT(*) FROM conversation_messages WHERE conversation_id=?", (first_id,)).fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM conversations WHERE id=?", (first_id,)).fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM conversation_messages WHERE conversation_id=?", (second_id,)).fetchone()[0] == 1
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_empty_trash_removes_only_the_sessions_trashed_conversations(tmp_path, monkeypatch):
    first, second, _, _ = _users(tmp_path, monkeypatch)
    first_id = conversations.create_conversation(first)["conversation_id"]
    other_id = conversations.create_conversation(second)["conversation_id"]
    conversations.append_message(first, first_id, "user", "Mon message")
    conversations.append_message(second, other_id, "user", "Son message")
    conversations.trash_conversation(first, first_id)
    conversations.trash_conversation(second, other_id)

    result = conversations.empty_trash(first)

    assert result == {"ok": True, "deleted_count": 1}
    assert conversations.open_conversation(first, first_id)["ok"] is False
    assert conversations.open_conversation(second, other_id)["messages"][0]["content"] == "Son message"


def test_all_roles_are_isolated_by_session_owner(tmp_path, monkeypatch):
    patient, _, secretary, doctor = _users(tmp_path, monkeypatch)
    identities = [patient, secretary, doctor]
    conversation_ids = [conversations.create_conversation(user)["conversation_id"] for user in identities]

    for index, user in enumerate(identities):
        own = conversations.list_conversations(user)
        assert [item["id"] for item in own["items"]] == [conversation_ids[index]]
        for other_id in conversation_ids:
            if other_id != conversation_ids[index]:
                assert conversations.open_conversation(user, other_id) == {
                    "ok": False,
                    "error": "Conversation introuvable",
                }
