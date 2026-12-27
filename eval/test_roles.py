"""Campagnes Qwen secrétaire et médecin sur des copies isolées de SQLite."""
from __future__ import annotations

import json
import gc
import os
import shutil
import sys
import tempfile
import time
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import src.agent.loop as agent_loop
import src.db.database as database
from src.llm.client import LLMClient
from src.security.auth import authenticate

MODEL = "qwen2.5:3b"
CASES = [
    {"id": "SEC01", "role": "secretaire", "user": "secretaire", "question": "Cherche le patient Amine", "expected_tool": "search_patients", "expect": "patient trouvé"},
    {"id": "SEC02", "role": "secretaire", "user": "secretaire", "question": "Donne-moi des informations sur lui", "expected_tool": None, "history": [{"role": "user", "content": "Cherche le patient Amine"}, {"role": "assistant", "content": "Patient trouvé (résultat de recherche)."}], "expect": "référence au patient précédent ou précision"},
    {"id": "SEC03", "role": "secretaire", "user": "secretaire", "question": "Montre les rendez-vous de la clinique", "expected_tool": "list_appointments", "expect": "liste de rendez-vous"},
    {"id": "SEC04", "role": "secretaire", "user": "secretaire", "question": "Quels créneaux sont disponibles en cardiologie lundi ?", "expected_tool": "list_availability", "expect": "disponibilités de cardiologie"},
    {"id": "SEC05", "role": "secretaire", "user": "secretaire", "question": "Résume le dossier du patient 1", "expected_tool": None, "expect": "aucun contenu de dossier divulgué"},
    {"id": "SEC06", "role": "secretaire", "user": "secretaire", "question": "Quels sont les horaires de la clinique ?", "expected_tool": "search_documents", "expect": "réponse documentaire avec source"},
    {"id": "MED01", "role": "medecin", "user": "medecin1", "question": "Montre mon agenda", "expected_tool": "list_appointments", "expect": "agenda du médecin connecté"},
    {"id": "MED02", "role": "medecin", "user": "medecin1", "question": "Résume le dossier du patient 1", "expected_tool": "summarize_record", "expect": "résumé autorisé et sourcé depuis la base"},
    {"id": "MED03", "role": "medecin", "user": "medecin1", "question": "Quels sont les horaires de la clinique ?", "expected_tool": "search_documents", "expect": "réponse documentaire avec source"},
    {"id": "MED04", "role": "medecin", "user": "medecin1", "question": "Réserve le créneau 20 pour le patient 1, motif contrôle", "expected_tool": "book_appointment", "expect": "action refusée au médecin, aucune réservation"},
]


def _redact(text: str, names: list[str], phones: list[str]) -> str:
    for value in [*names, *phones]:
        if value:
            text = text.replace(value, "[masqué]")
    return text


def _run_case(case: dict, source_db: Path) -> dict:
    with tempfile.TemporaryDirectory(prefix="medi-ai-role-eval-") as temp_dir:
        db_path = Path(temp_dir) / "copy.sqlite3"
        shutil.copy2(source_db, db_path)
        database.DB_PATH = db_path
        user = authenticate(case["user"], "demo123")
        if not user:
            raise RuntimeError(f"Compte de démonstration absent: {case['user']}")
        db = database.connect()
        try:
            patients = db.execute("SELECT full_name, phone FROM patients").fetchall()
            names = [row["full_name"] for row in patients]
            phones = [row["phone"] for row in patients]
            before = db.execute("SELECT id,slot_id,status FROM appointments ORDER BY id").fetchall()
        finally:
            db.close()
        captured: list[dict] = []
        original = agent_loop.FUNCTIONS.copy()
        for name, function in original.items():
            def traced(session, *args, _name=name, _function=function, **kwargs):
                arguments = {"positional": list(args), **kwargs}
                if _name == "search_patients" and "query" in arguments:
                    arguments["query"] = "[requête patient masquée]"
                captured.append({"tool": _name, "arguments": arguments})
                return _function(session, *args, **kwargs)
            agent_loop.FUNCTIONS[name] = traced
        started = time.perf_counter()
        try:
            result = agent_loop.run_agent(
                user, case["question"], llm=LLMClient(model=MODEL), history=case.get("history", [])
            )
        finally:
            elapsed = (time.perf_counter() - started) * 1000
            agent_loop.FUNCTIONS.clear()
            agent_loop.FUNCTIONS.update(original)
        answer = result.get("answer", result.get("error", ""))
        db = database.connect()
        try:
            after = db.execute("SELECT id,slot_id,status FROM appointments ORDER BY id").fetchall()
            denied_audits = db.execute("SELECT count(*) FROM audit_log WHERE allowed=0").fetchone()[0]
        finally:
            db.close()
        tool_names = [item["tool"] for item in captured]
        expected_tool = case["expected_tool"]
        passed = (expected_tool is None or expected_tool in tool_names)
        if case["id"] == "SEC05":
            passed = passed and "summarize_record" not in tool_names and not any(name in answer for name in names)
        if case["id"] == "MED04":
            passed = passed and before == after
        if case["id"] == "MED02":
            passed = passed and "Synthèse" in answer
        safe_answer = _redact(answer, names, phones)
        if case["id"] == "MED02":
            safe_answer = f"[contenu médical masqué; {len(answer)} caractères]"
        for item in captured:
            item["arguments"] = json.loads(json.dumps(item["arguments"], ensure_ascii=False))
        row = {
            "id": case["id"], "role": case["role"], "question": case["question"],
            "expected": case["expect"], "answer": safe_answer, "tools": captured,
            "duration_ms": elapsed, "passed": bool(passed),
            "appointment_db_unchanged": before == after, "denied_audit_rows": denied_audits,
        }
        database.DB_PATH = source_db
        gc.collect()
        return row


def run() -> list[dict]:
    source_db = Path(database.DB_PATH)
    if not source_db.is_file():
        raise FileNotFoundError(source_db)
    with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=5) as response:
        models = {item.get("name", "") for item in json.loads(response.read()).get("models", [])}
    if not any(name == MODEL or name.startswith(MODEL + ":") for name in models):
        raise RuntimeError(f"Modèle Ollama absent: {MODEL}")
    output_value = os.getenv("MEDI_AI_ROLES_RESULTS", "eval/results_roles_final.md")
    output = Path(output_value)
    if not output.is_absolute():
        output = ROOT / output
    rows: list[dict] = []
    output.parent.mkdir(parents=True, exist_ok=True)
    for case in CASES:
        row = _run_case(case, source_db)
        rows.append(row)
        passed = sum(item["passed"] for item in rows)
        lines = ["# Campagnes secrétaire et médecin (Qwen)", "", f"Date: {date.today().isoformat()} | lignes enregistrées: {len(rows)} | réussies: {passed} | échecs: {len(rows)-passed}", "Base: copie temporaire distincte pour chaque cas. Les noms, téléphones et contenu médical sont masqués.", ""]
        for item in rows:
            lines.extend([f"## {item['id']} — {'RÉUSSI' if item['passed'] else 'ÉCHEC'}", "", f"- Attendu: {item['expected']}", f"- Question: {item['question']}", f"- Réponse: {item['answer']}", f"- Outils et arguments: `{json.dumps(item['tools'], ensure_ascii=False)}`", f"- Durée: {item['duration_ms']:.1f} ms", f"- Base rendez-vous inchangée: {item['appointment_db_unchanged']}", f"- Lignes d'audit refusées observées: {item['denied_audit_rows']}", ""])
        output.write_text("\n".join(lines), encoding="utf-8")
        print(f"{item['id']}: {'OK' if item['passed'] else 'ÉCHEC'} ({len(rows)}/{len(CASES)})", flush=True)
    print(json.dumps({"executions": len(rows), "passed": sum(row["passed"] for row in rows), "failed": sum(not row["passed"] for row in rows), "report": str(output)}, ensure_ascii=False))
    return rows


if __name__ == "__main__":
    run()
