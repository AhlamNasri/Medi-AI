"""Initialise et ouvre la base de données."""
from pathlib import Path
import sqlite3

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = ROOT / "data" / "medi_ai.sqlite3"

def connect(path: Path | None = None) -> sqlite3.Connection:
    """Ouvre une connexion SQLite avec les clés étrangères actives."""
    if path is None:
        path = DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection

def initialize(path: Path | None = None) -> None:
    """Crée les tables requises."""
    if path is None:
        path = DB_PATH
    with connect(path) as connection:
        connection.executescript((ROOT / "src/db/schema.sql").read_text(encoding="utf-8"))
        report_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(reports)").fetchall()
        }
        if "request_key" not in report_columns:
            connection.execute("ALTER TABLE reports ADD COLUMN request_key TEXT")
        connection.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS one_report_per_request "
            "ON reports(request_key) WHERE request_key IS NOT NULL"
        )
