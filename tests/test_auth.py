"""Tests du socle d'authentification."""
from pathlib import Path
from src.db.database import initialize, connect
from src.db.seed import seed
from src.security.auth import authenticate
from src.db import database
from src.security import sessions

def test_three_roles_authenticate(tmp_path: Path, monkeypatch):
    """Les comptes de démonstration des trois rôles se connectent."""
    path = tmp_path / "test.sqlite3"
    monkeypatch.setattr(database, "DB_PATH", path)
    # seed uses imported connect; override database path shared by function global.
    seed()
    assert authenticate("patient1", "demo123")["role"] == "patient"
    assert authenticate("secretaire", "demo123")["role"] == "secretaire"
    assert authenticate("medecin1", "demo123")["role"] == "medecin"
    assert authenticate("patient1", "incorrect") is None
    with connect() as db:
        assert db.execute("SELECT COUNT(*) FROM appointments").fetchone()[0] == 3
        assert db.execute("SELECT COUNT(*) FROM medical_records").fetchone()[0] == 7

def test_login_session_survives_reload_and_logout_revokes_it(tmp_path: Path, monkeypatch):
    path = tmp_path / "sessions.sqlite3"
    monkeypatch.setattr(database, "DB_PATH", path)
    seed()
    user = authenticate("medecin1", "demo123")
    token = sessions.create_session(user["id"])
    assert sessions.get_session(token)["role"] == "medecin"
    sessions.revoke_session(token)
    assert sessions.get_session(token) is None
