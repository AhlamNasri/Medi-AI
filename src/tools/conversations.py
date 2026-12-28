"""Outils de conversation cloisonnés par l’utilisateur authentifié."""
import json
import sqlite3
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from src.db.database import connect


class ConversationIdArgs(BaseModel):
    """Valide un identifiant de conversation demandé."""

    conversation_id: int = Field(gt=0)


class MessageArgs(ConversationIdArgs):
    """Valide un message ajouté à une conversation."""

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=20000)


class ListArgs(BaseModel):
    """Valide les filtres de liste des conversations."""

    section: Literal["active", "archive", "trash"] = "active"
    query: str = Field(default="", max_length=200)


class RenameArgs(ConversationIdArgs):
    """Valide le titre choisi par l’utilisateur."""

    title: str = Field(min_length=1, max_length=120)


def _session_identity(user: dict) -> tuple[int, str] | None:
    """Lit l’identifiant et le rôle fournis par la session authentifiée."""
    try:
        user_id = int(user["id"])
        role = user["role"]
    except (KeyError, TypeError, ValueError):
        return None
    if user_id <= 0 or role not in {"patient", "secretaire", "medecin"}:
        return None
    return user_id, role


def _now() -> str:
    """Retourne l’horodatage local au format ISO."""
    return datetime.now().isoformat(timespec="seconds")


def _not_found() -> dict:
    """Retourne une erreur identique pour une ressource absente ou étrangère."""
    return {"ok": False, "error": "Conversation introuvable"}


def _owned_conversation(db, user_id: int, conversation_id: int):
    """Charge une conversation seulement si elle appartient à la session."""
    return db.execute(
        "SELECT id,user_id,title,created_at,updated_at,archived_at,deleted_at,context_json "
        "FROM conversations WHERE id=? AND user_id=?",
        (conversation_id, user_id),
    ).fetchone()


def _title_from_message(content: str) -> str:
    """Construit un titre court depuis le premier message utilisateur."""
    compact = " ".join(content.split())
    return compact[:117] + "..." if len(compact) > 120 else compact


def create_conversation(user: dict) -> dict:
    """Crée une conversation vide appartenant à la session authentifiée."""
    identity = _session_identity(user)
    if identity is None:
        return {"ok": False, "error": "Session invalide"}
    user_id, _ = identity
    now = _now()
    try:
        with connect() as db:
            cursor = db.execute(
                "INSERT INTO conversations(user_id,title,created_at,updated_at) VALUES(?,?,?,?)",
                (user_id, "Nouvelle conversation", now, now),
            )
        return {"ok": True, "conversation_id": int(cursor.lastrowid), "title": "Nouvelle conversation"}
    except sqlite3.Error:
        return {"ok": False, "error": "Impossible de créer la conversation"}


def list_conversations(user: dict, section: str = "active", query: str = "") -> dict:
    """Liste uniquement les conversations de la session et de la section choisie."""
    identity = _session_identity(user)
    if identity is None:
        return {"ok": False, "error": "Session invalide"}
    try:
        args = ListArgs(section=section, query=query)
    except ValidationError:
        return {"ok": False, "error": "Filtres de conversation invalides"}
    user_id, _ = identity
    conditions = {
        "active": "deleted_at IS NULL AND archived_at IS NULL",
        "archive": "deleted_at IS NULL AND archived_at IS NOT NULL",
        "trash": "deleted_at IS NOT NULL",
    }
    sql = (
        "SELECT id,title,created_at,updated_at,archived_at,deleted_at,"
        "(SELECT COUNT(*) FROM conversation_messages m WHERE m.conversation_id=conversations.id) AS message_count "
        "FROM conversations WHERE user_id=? AND " + conditions[args.section]
    )
    params: list = [user_id]
    if args.query.strip():
        sql += (
            " AND (title LIKE ? OR EXISTS (SELECT 1 FROM conversation_messages m "
            "WHERE m.conversation_id=conversations.id AND m.content LIKE ?))"
        )
        pattern = f"%{args.query.strip()}%"
        params.extend([pattern, pattern])
    sql += " ORDER BY updated_at DESC,id DESC"
    try:
        with connect() as db:
            rows = db.execute(sql, params).fetchall()
        return {"ok": True, "items": [dict(row) for row in rows]}
    except sqlite3.Error:
        return {"ok": False, "error": "Impossible de lister les conversations"}


def open_conversation(user: dict, conversation_id: int) -> dict:
    """Retourne les messages et le contexte d’une conversation détenue."""
    identity = _session_identity(user)
    if identity is None:
        return {"ok": False, "error": "Session invalide"}
    try:
        args = ConversationIdArgs(conversation_id=conversation_id)
    except ValidationError:
        return {"ok": False, "error": "Identifiant de conversation invalide"}
    user_id, _ = identity
    try:
        with connect() as db:
            row = _owned_conversation(db, user_id, args.conversation_id)
            if row is None:
                return _not_found()
            messages = db.execute(
                "SELECT id,role,content,created_at FROM conversation_messages "
                "WHERE conversation_id=? ORDER BY id",
                (args.conversation_id,),
            ).fetchall()
        try:
            context = json.loads(row["context_json"] or "{}")
        except (TypeError, ValueError):
            context = {}
        return {"ok": True, "conversation": dict(row), "messages": [dict(item) for item in messages], "context": context}
    except sqlite3.Error:
        return {"ok": False, "error": "Impossible d’ouvrir la conversation"}


def append_message(user: dict, conversation_id: int, role: str, content: str) -> dict:
    """Ajoute un message après contrôle de propriété; un message utilisateur titre le fil."""
    identity = _session_identity(user)
    if identity is None:
        return {"ok": False, "error": "Session invalide"}
    try:
        args = MessageArgs(conversation_id=conversation_id, role=role, content=content)
    except ValidationError:
        return {"ok": False, "error": "Message ou identifiant invalide"}
    if not args.content.strip():
        return {"ok": False, "error": "Le message ne peut pas être vide"}
    user_id, _ = identity
    now = _now()
    try:
        with connect() as db:
            row = _owned_conversation(db, user_id, args.conversation_id)
            if row is None:
                return _not_found()
            if row["deleted_at"] is not None:
                return {"ok": False, "error": "Restaurez la conversation avant de la continuer"}
            first_user_message = args.role == "user" and db.execute(
                "SELECT 1 FROM conversation_messages WHERE conversation_id=? AND role='user' LIMIT 1",
                (args.conversation_id,),
            ).fetchone() is None
            title = _title_from_message(args.content) if first_user_message else row["title"]
            db.execute(
                "INSERT INTO conversation_messages(conversation_id,role,content,created_at) VALUES(?,?,?,?)",
                (args.conversation_id, args.role, args.content, now),
            )
            db.execute(
                "UPDATE conversations SET title=?,updated_at=?,archived_at=NULL WHERE id=? AND user_id=?",
                (title, now, args.conversation_id, user_id),
            )
        return {"ok": True, "title": title}
    except sqlite3.Error:
        return {"ok": False, "error": "Impossible d’enregistrer le message"}


def save_context(user: dict, conversation_id: int, context: dict) -> dict:
    """Enregistre l’état de dialogue uniquement dans la conversation détenue."""
    identity = _session_identity(user)
    if identity is None:
        return {"ok": False, "error": "Session invalide"}
    try:
        args = ConversationIdArgs(conversation_id=conversation_id)
        serialized = json.dumps(context, ensure_ascii=False)
        if len(serialized) > 50000:
            raise ValueError("context too large")
    except (ValidationError, TypeError, ValueError):
        return {"ok": False, "error": "Contexte de conversation invalide"}
    user_id, _ = identity
    try:
        with connect() as db:
            row = _owned_conversation(db, user_id, args.conversation_id)
            if row is None:
                return _not_found()
            if row["deleted_at"] is not None:
                return {"ok": False, "error": "Conversation dans la corbeille"}
            db.execute(
                "UPDATE conversations SET context_json=?,updated_at=? WHERE id=? AND user_id=?",
                (serialized, _now(), args.conversation_id, user_id),
            )
        return {"ok": True}
    except sqlite3.Error:
        return {"ok": False, "error": "Impossible d’enregistrer le contexte"}


def rename_conversation(user: dict, conversation_id: int, title: str) -> dict:
    """Renomme une conversation non supprimée appartenant à la session."""
    identity = _session_identity(user)
    if identity is None:
        return {"ok": False, "error": "Session invalide"}
    try:
        args = RenameArgs(conversation_id=conversation_id, title=title.strip())
    except (ValidationError, AttributeError):
        return {"ok": False, "error": "Titre ou identifiant invalide"}
    user_id, _ = identity
    try:
        with connect() as db:
            row = _owned_conversation(db, user_id, args.conversation_id)
            if row is None or row["deleted_at"] is not None:
                return _not_found()
            db.execute(
                "UPDATE conversations SET title=?,updated_at=? WHERE id=? AND user_id=?",
                (args.title, _now(), args.conversation_id, user_id),
            )
        return {"ok": True, "title": args.title}
    except sqlite3.Error:
        return {"ok": False, "error": "Impossible de renommer la conversation"}


def _set_state(user: dict, conversation_id: int, field: Literal["archived_at", "deleted_at"], value: str | None) -> dict:
    """Modifie un état seulement sur une conversation non supprimée et détenue."""
    identity = _session_identity(user)
    if identity is None:
        return {"ok": False, "error": "Session invalide"}
    try:
        args = ConversationIdArgs(conversation_id=conversation_id)
    except ValidationError:
        return {"ok": False, "error": "Identifiant de conversation invalide"}
    user_id, _ = identity
    try:
        with connect() as db:
            row = _owned_conversation(db, user_id, args.conversation_id)
            if row is None or row["deleted_at"] is not None:
                return _not_found()
            db.execute(
                f"UPDATE conversations SET {field}=?,updated_at=? WHERE id=? AND user_id=? AND deleted_at IS NULL",
                (value, _now(), args.conversation_id, user_id),
            )
        return {"ok": True}
    except sqlite3.Error:
        return {"ok": False, "error": "Impossible de modifier la conversation"}


def archive_conversation(user: dict, conversation_id: int) -> dict:
    """Archive une conversation détenue."""
    return _set_state(user, conversation_id, "archived_at", _now())


def unarchive_conversation(user: dict, conversation_id: int) -> dict:
    """Désarchive une conversation détenue."""
    return _set_state(user, conversation_id, "archived_at", None)


def trash_conversation(user: dict, conversation_id: int) -> dict:
    """Déplace une conversation détenue dans la corbeille."""
    return _set_state(user, conversation_id, "deleted_at", _now())


def restore_conversation(user: dict, conversation_id: int) -> dict:
    """Restaure une conversation détenue depuis la corbeille."""
    identity = _session_identity(user)
    if identity is None:
        return {"ok": False, "error": "Session invalide"}
    try:
        args = ConversationIdArgs(conversation_id=conversation_id)
    except ValidationError:
        return {"ok": False, "error": "Identifiant de conversation invalide"}
    user_id, _ = identity
    try:
        with connect() as db:
            row = _owned_conversation(db, user_id, args.conversation_id)
            if row is None or row["deleted_at"] is None:
                return _not_found()
            db.execute(
                "UPDATE conversations SET deleted_at=NULL,archived_at=NULL,updated_at=? WHERE id=? AND user_id=? AND deleted_at IS NOT NULL",
                (_now(), args.conversation_id, user_id),
            )
        return {"ok": True}
    except sqlite3.Error:
        return {"ok": False, "error": "Impossible de restaurer la conversation"}


def delete_conversation_permanently(user: dict, conversation_id: int) -> dict:
    """Supprime définitivement une conversation et ses messages/contextes liés."""
    identity = _session_identity(user)
    if identity is None:
        return {"ok": False, "error": "Session invalide"}
    try:
        args = ConversationIdArgs(conversation_id=conversation_id)
    except ValidationError:
        return {"ok": False, "error": "Identifiant de conversation invalide"}
    user_id, _ = identity
    try:
        with connect() as db:
            row = _owned_conversation(db, user_id, args.conversation_id)
            if row is None or row["deleted_at"] is None:
                return _not_found()
            db.execute(
                "DELETE FROM conversations WHERE id=? AND user_id=? AND deleted_at IS NOT NULL",
                (args.conversation_id, user_id),
            )
        return {"ok": True}
    except sqlite3.Error:
        return {"ok": False, "error": "Impossible de supprimer la conversation"}


def empty_trash(user: dict) -> dict:
    """Supprime définitivement les conversations de la corbeille de la session."""
    identity = _session_identity(user)
    if identity is None:
        return {"ok": False, "error": "Session invalide"}
    user_id, _ = identity
    try:
        with connect() as db:
            cursor = db.execute(
                "DELETE FROM conversations WHERE user_id=? AND deleted_at IS NOT NULL",
                (user_id,),
            )
        return {"ok": True, "deleted_count": cursor.rowcount}
    except sqlite3.Error:
        return {"ok": False, "error": "Impossible de vider la corbeille"}
