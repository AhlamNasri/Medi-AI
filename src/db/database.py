"""Initialise et ouvre la base de données."""
from pathlib import Path
import sqlite3

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = ROOT / "data" / "medi_ai.sqlite3"

def connect(path: Path = DB_PATH) -> sqlite3.Connection:
    """Ouvre une connexion SQLite avec les clés étrangères actives."""
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection

def initialize(path: Path = DB_PATH) -> None:
    """Crée les tables requises."""
    with connect(path) as connection:
        connection.executescript((ROOT / "src/db/schema.sql").read_text(encoding="utf-8"))
