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


def evaluate_answer(case: dict[str, Any], answer: str) -> dict[str, Any]:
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
    facts_ok = not (missing_facts or missing_fact_groups)
    sources_ok = not missing_sources
    style_ok = not (missing_phrases or forbidden)
    passed = facts_ok and sources_ok and style_ok and refusal_ok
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
    }


def run_live() -> dict[str, Any]:
    """Interroge le modèle configuré et écrit un rapport sans les réponses brutes."""
    cases = [
        json.loads(line)
        for line in CASES_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    results = []
    latencies = []
    for case in cases:
        user = {"id": 0, "username": "answer-evaluation", "role": case["role"]}
        started = time.perf_counter()
        try:
            response = run_agent(
                user,
                case["question"],
                llm=LLMClient(temperature=0.0),
            )
            answer = response.get("answer", "") if response.get("ok") else ""
            result = evaluate_answer(case, answer)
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
        f"- Latence moyenne : {metrics['latency_ms']:.0f} ms",
        "",
        "| Cas | Rôle | État | Éléments à corriger |",
        "|---|---|---|---|",
    ]
    for result in results:
        issues = (
            result["missing_facts"]
            + ["one of: " + " / ".join(group) for group in result.get("missing_fact_groups", [])]
            + result["missing_phrases"]
            + result["missing_sources"]
            + result["forbidden_phrases"]
        )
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
