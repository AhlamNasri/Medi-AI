"""Sessions web persistantes, stockées sous forme de jetons hachés."""
from datetime import datetime, timedelta
import hashlib
import secrets

from src.db.database import connect


def create_session(user_id: int) -> str:
    """Crée une session à durée limitée et retourne son jeton opaque."""
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    now = datetime.now()
    with connect() as db:
        db.execute(
            "INSERT INTO web_sessions(token_hash,user_id,expires_at,created_at) VALUES(?,?,?,?)",
            (token_hash, user_id, (now + timedelta(hours=12)).isoformat(), now.isoformat()),
        )
    return token


def get_session(token: str) -> dict | None:
    """Retourne l'utilisateur si le jeton est encore valide."""
    if not token:
        return None
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    with connect() as db:
        row = db.execute(
            "SELECT users.* FROM web_sessions JOIN users ON users.id=web_sessions.user_id "
            "WHERE token_hash=? AND expires_at>?",
            (token_hash, datetime.now().isoformat()),
        ).fetchone()
    return dict(row) if row else None


def revoke_session(token: str) -> None:
    """Supprime une session au clic sur déconnexion."""
    if token:
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        with connect() as db:
            db.execute("DELETE FROM web_sessions WHERE token_hash=?", (token_hash,))
