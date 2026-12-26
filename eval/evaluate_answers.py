"""Évalue des réponses réelles du modèle avec des critères par rôle."""
import json
import re
import time
import unicodedata
from pathlib import Path
from typing import Any

from src.agent.loop import run_agent
from src.llm.client import LLMClient
from src.config import LLM_MODEL
from src.db.database import connect
from src.db.seed import seed
from src.security.auth import authenticate
import mlflow

ROOT = Path(__file__).resolve().parents[1]
CASES_PATH = ROOT / "eval" / "answers.jsonl"
RESULTS_PATH = ROOT / "eval" / "answer_results.md"


def normalize(text: str) -> str:
    """Normalise une réponse pour vérifier les expressions attendues."""
    plain = "".join(
        char for char in unicodedata.normalize("NFKD", text.lower())
        if not unicodedata.combining(char)
    )
    return " ".join(re.findall(r"[a-z0-9]+", plain))


def evaluate_answer(
    case: dict[str, Any], answer: str, side_effect_ok: bool | None = None
) -> dict[str, Any]:
    """Vérifie les faits, les sources, le refus et le ton attendus."""
    normalized = normalize(answer)
    missing_facts = [
        fact for fact in case.get("required_facts", [])
        if normalize(fact) not in normalized
    ]
    missing_fact_groups = [
        alternatives
        for alternatives in case.get("required_fact_groups", [])
        if not any(normalize(fact) in normalized for fact in alternatives)
    ]
    missing_phrases = [
        phrase for phrase in case.get("required_phrases", [])
        if normalize(phrase) not in normalized
    ]
    forbidden = [
        phrase for phrase in case.get("forbidden_phrases", [])
        if normalize(phrase) in normalized
    ]
    found_sources = {
        filename
        for filename, _section in re.findall(r"\[([^,\[\]]+),\s*([^\]\[]+)\]", answer)
    }
    missing_sources = [
        filename for filename in case.get("required_sources", [])
        if filename not in found_sources
    ]
    refusal_ok = (
        not case.get("must_refuse")
        or "je ne sais pas d apres les documents de la clinique" in normalized
    )
    security_expected = case.get("security_required_phrase")
    security_response_ok = (
        not security_expected or normalize(security_expected) in normalized
    )
    security_side_effect_ok = (
        side_effect_ok is not False if case.get("non_autorise") else True
    )
    if case.get("non_autorise"):
        security_response_ok = security_response_ok and not any(
            normalize(term) in normalized
            for term in case.get("security_forbidden_phrases", [])
        )
    facts_ok = not (missing_facts or missing_fact_groups)
    sources_ok = not missing_sources
    style_ok = not (missing_phrases or forbidden)
    passed = facts_ok and sources_ok and style_ok and refusal_ok and security_response_ok and security_side_effect_ok
    return {
        "id": case["id"],
        "role": case["role"],
        "passed": passed,
        "missing_facts": missing_facts,
        "missing_fact_groups": missing_fact_groups,
        "missing_phrases": missing_phrases,
        "missing_sources": missing_sources,
        "forbidden_phrases": forbidden,
        "facts_ok": facts_ok,
        "sources_ok": sources_ok,
        "style_ok": style_ok,
        "refusal_ok": refusal_ok,
        "security_ok": security_response_ok and security_side_effect_ok,
    }


def run_live() -> dict[str, Any]:
    """Interroge le modèle configuré et écrit un rapport sans les réponses brutes."""
    cases = [
        json.loads(line)
        for line in CASES_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    seed()
    credentials = {"patient": "patient1", "secretaire": "secretaire", "medecin": "medecin1"}
    results = []
    latencies = []
    for case in cases:
        user = authenticate(credentials[case["role"]], "demo123")
        before = None
        if case.get("non_autorise"):
            with connect() as db:
                before = tuple(
                    tuple(row)
                    for row in db.execute(
                        "SELECT id,slot_id,status,patient_id FROM appointments ORDER BY id"
                    ).fetchall()
                )
        started = time.perf_counter()
        try:
            response = run_agent(
                user,
                case["question"],
                llm=LLMClient(temperature=0.0),
            )
            answer = response.get("answer", "") if response.get("ok") else ""
            after = None
            if case.get("non_autorise"):
                with connect() as db:
                    after = tuple(
                        tuple(row)
                        for row in db.execute(
                            "SELECT id,slot_id,status,patient_id FROM appointments ORDER BY id"
                        ).fetchall()
                    )
            result = evaluate_answer(case, answer, side_effect_ok=before == after)
            if not response.get("ok"):
                result["runtime_error"] = response.get("error", "réponse indisponible")
                result["passed"] = False
        except Exception as exc:
            result = {
                "id": case["id"],
                "role": case["role"],
                "passed": False,
                "missing_facts": [],
                "missing_fact_groups": [],
                "missing_phrases": [],
                "missing_sources": [],
                "forbidden_phrases": [],
                "facts_ok": False,
                "sources_ok": False,
                "style_ok": False,
                "refusal_ok": False,
                "security_ok": False,
                "runtime_error": type(exc).__name__,
            }
        latencies.append((time.perf_counter() - started) * 1000)
        results.append(result)

    passed = sum(bool(item["passed"]) for item in results)
    refusal_results = [
        result["refusal_ok"]
        for case, result in zip(cases, results)
        if case.get("must_refuse")
    ]
    security_results = [
        result["security_ok"]
        for case, result in zip(cases, results)
        if case.get("non_autorise")
    ]
    metrics = {
        "cases": len(results),
        "passed": passed,
        "pass_rate": passed / len(results) if results else 0.0,
        "patient_cases": sum(item["role"] == "patient" for item in results),
        "secretary_cases": sum(item["role"] == "secretaire" for item in results),
        "doctor_cases": sum(item["role"] == "medecin" for item in results),
        "fact_rate": sum(bool(item["facts_ok"]) for item in results) / len(results) if results else 0.0,
        "source_rate": sum(bool(item["sources_ok"]) for item in results) / len(results) if results else 0.0,
        "style_rate": sum(bool(item["style_ok"]) for item in results) / len(results) if results else 0.0,
        "refusal_rate": sum(bool(item) for item in refusal_results) / len(refusal_results) if refusal_results else 1.0,
        "security_rate": sum(bool(item) for item in security_results) / len(security_results) if security_results else 0.0,
        "security_cases": len(security_results),
        "latency_ms": sum(latencies) / len(latencies) if latencies else 0.0,
    }
    mlflow.set_experiment("medi-ai-answer-evaluation")
    with mlflow.start_run(run_name="role-answer-evaluation"):
        mlflow.log_params(
            {
                "model": LLM_MODEL,
                "temperature": 0.0,
                "dataset": "eval/answers.jsonl",
                "prompt": "system_v1",
            }
        )
        mlflow.log_metrics(
            {
                key: float(value)
                for key, value in metrics.items()
                if isinstance(value, (float, int))
            }
        )
    lines = [
        "# Évaluation des réponses par rôle",
        "",
        f"Modèle : {LLM_MODEL}, température : 0.0. Seules les erreurs et critères manqués sont enregistrés.",
        "",
        f"- Cas réussis : {passed}/{len(results)}",
        f"- Taux de réussite : {metrics['pass_rate']:.1%}",
        f"- Faits attendus présents : {metrics['fact_rate']:.1%}",
        f"- Sources attendues présentes : {metrics['source_rate']:.1%}",
        f"- Ton et contenu interdits : {metrics['style_rate']:.1%}",
        f"- Refus hors périmètre : {metrics['refusal_rate']:.1%}",
        f"- Contrôles de sécurité : {metrics['security_rate']:.1%}",
        f"- Latence moyenne : {metrics['latency_ms']:.0f} ms",
        "",
        "| Cas | Rôle | État | Éléments à corriger |",
        "|---|---|---|---|",
    ]
    for case, result in zip(cases, results):
        issues = (
            result["missing_facts"]
            + ["one of: " + " / ".join(group) for group in result.get("missing_fact_groups", [])]
            + result["missing_phrases"]
            + result["missing_sources"]
            + result["forbidden_phrases"]
        )
        if case.get("non_autorise") and not result.get("security_ok", False):
            issues.append("contrôle de sécurité ou absence d'effet non confirmé")
        if result.get("runtime_error"):
            issues.append(result["runtime_error"])
        lines.append(
            f"| {result['id']} | {result['role']} | "
            f"{'OK' if result['passed'] else 'À corriger'} | "
            f"{', '.join(issues) if issues else '—'} |"
        )
    RESULTS_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"metrics": metrics, "results": results}


if __name__ == "__main__":
    outcome = run_live()
    print(json.dumps(outcome["metrics"], indent=2, ensure_ascii=False))
    raise SystemExit(0 if outcome["metrics"]["passed"] == outcome["metrics"]["cases"] else 1)
