"""Journal d'audit sans données médicales ni informations personnelles."""
from datetime import datetime, timezone
from src.db.database import connect

def record(user: dict, action: str, target: str, allowed: bool) -> None:
    """Écrit un événement d'audit réduit aux identifiants."""
    with connect() as db:
        db.execute("INSERT INTO audit_log(at,user_id,role,action,target,allowed) VALUES(?,?,?,?,?,?)", (datetime.now(timezone.utc).isoformat(), user.get("id"), user.get("role", "unknown"), action, str(target)[:80], int(allowed)))
