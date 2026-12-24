"""Authentification locale avec hachage scrypt."""
import hashlib
import hmac
import secrets
from src.db.database import connect

def hash_password(password: str, salt: str) -> str:
    """Calcule un hachage scrypt."""
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()

def authenticate(username: str, password: str):
    """Retourne l'utilisateur authentifié ou None."""
    with connect() as db:
        user = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    if user is None or not hmac.compare_digest(user["password_hash"], hash_password(password, user["salt"])):
        return None
    return dict(user)

def create_user(db, username: str, password: str, role: str) -> int:
    """Crée un compte avec un sel aléatoire."""
    salt = secrets.token_hex(16)
    cursor = db.execute("INSERT INTO users(username,password_hash,salt,role) VALUES(?,?,?,?)", (username, hash_password(password, salt), salt, role))
    return int(cursor.lastrowid)
