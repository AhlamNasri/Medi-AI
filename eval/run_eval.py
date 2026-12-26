"""Évalue la recherche documentaire avec les questions annotées."""
import json
import time
from pathlib import Path
from typing import Any

import mlflow

from src.config import EMBEDDING_MODEL, RAG_SCORE_THRESHOLD
from src.rag.retriever import Retriever

ROOT = Path(__file__).resolve().parents[1]


def evaluate_cases(cases: list[dict[str, Any]], retriever: Any) -> dict[str, float | int]:
    """Calcule les métriques RAG sans mélanger les refus et droits d'accès."""
    precision: list[float] = []
    reciprocal_rank: list[float] = []
    source_hits: list[float] = []
    refusals: list[float] = []
    keywords: list[float] = []
    citations: list[float] = []
    latencies: list[float] = []
    unauthorized_cases = 0

    for case in cases:
        started = time.perf_counter()
        results = retriever.search(case["question"], case["role"], 5)
        latencies.append((time.perf_counter() - started) * 1000)
        expected = set(case["documents_attendus"])
        names = [item["file"] for item in results]

        if case.get("non_autorise"):
            unauthorized_cases += 1
            continue
        if expected:
            precision.append(len(expected.intersection(names)) / 5)
            rank = next((index + 1 for index, name in enumerate(names) if name in expected), None)
            source_hits.append(1.0 if rank else 0.0)
            reciprocal_rank.append(1 / rank if rank else 0.0)
            valid_citation = bool(
                rank
                and all(item.get("file") and item.get("section") for item in results)
            )
            citations.append(1.0 if valid_citation else 0.0)
            joined = " ".join(item["text"].lower() for item in results)
            expected_keywords = case["mots_cles"]
            if expected_keywords:
                keywords.append(
                    sum(word.lower() in joined for word in expected_keywords)
                    / len(expected_keywords)
                )
        else:
            refusals.append(1.0 if not results else 0.0)

    def average(values: list[float]) -> float:
        return sum(values) / len(values) if values else 0.0

    return {
        "p_at_5": average(precision),
        "mrr": average(reciprocal_rank),
        "source_hit_rate": average(source_hits),
        "refusal_rate": average(refusals),
        "keyword_rate": average(keywords),
        "citation_rate": average(citations),
        "latency_ms": average(latencies),
        "questions": len(cases),
        "in_scope_questions": len(source_hits),
        "out_of_context_questions": len(refusals),
        "unauthorized_cases": unauthorized_cases,
    }


def run() -> dict[str, float | int]:
    """Calcule, trace et enregistre les métriques RAG."""
    cases = [
        json.loads(line)
        for line in (ROOT / "eval" / "questions.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    metrics = evaluate_cases(cases, Retriever())
    mlflow.set_experiment("medi-ai-evaluation")
    with mlflow.start_run(run_name="retrieval-evaluation"):
        mlflow.log_params(
            {
                "embedding_model": EMBEDDING_MODEL,
                "top_k": 5,
                "score_threshold": RAG_SCORE_THRESHOLD,
            }
        )
        mlflow.log_metrics(
            {key: float(value) for key, value in metrics.items() if isinstance(value, (float, int))}
        )
    output = (
        "# Résultats d'évaluation\n\n"
        "Métriques calculées par python -m eval.run_eval sur questions.jsonl.\n\n"
    )
    output += "\n".join(
        f"- {name}: {value:.4f}" if isinstance(value, float) else f"- {name}: {value}"
        for name, value in metrics.items()
    ) + "\n"
    (ROOT / "eval" / "results.md").write_text(output, encoding="utf-8")
    return metrics


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, ensure_ascii=False))
