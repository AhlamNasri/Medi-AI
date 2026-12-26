"""Évalue la recherche documentaire avec les questions annotées."""
import json
import argparse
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
    metadata_integrity: list[float] = []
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
            valid_metadata = all(item.get("file") and item.get("section") for item in results)
            metadata_integrity.append(1.0 if valid_metadata else 0.0)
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
        "metadata_integrity_rate": average(metadata_integrity),
        "latency_ms": average(latencies),
        "questions": len(cases),
        "in_scope_questions": len(source_hits),
        "out_of_context_questions": len(refusals),
        "unauthorized_cases": unauthorized_cases,
    }


def run(split: str = "test") -> dict[str, float | int | str]:
    """Calcule, trace et enregistre les métriques RAG."""
    if split not in {"dev", "test"}:
        raise ValueError("split doit être 'dev' ou 'test'")
    dataset_path = ROOT / "eval" / f"questions_{split}.jsonl"
    cases = [
        json.loads(line)
        for line in dataset_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    metrics = evaluate_cases(cases, Retriever())
    metrics["split"] = split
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
        f"Métriques de récupération calculées sur questions_{split}.jsonl. "
        "La précision P@5 divise par 5; avec un seul document attendu, son maximum est donc 0,20. "
        "L'intégrité des métadonnées de récupération ne mesure pas les citations du texte généré; celles-ci sont contrôlées séparément par evaluate_answers.\n\n"
    )
    output += "\n".join(
        f"- {name}: {value:.4f}" if isinstance(value, float) else f"- {name}: {value}"
        for name, value in metrics.items()
    ) + "\n"
    (ROOT / "eval" / "results.md").write_text(output, encoding="utf-8")
    return metrics


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=("dev", "test"), default="test")
    arguments = parser.parse_args()
    print(json.dumps(run(arguments.split), indent=2, ensure_ascii=False))
