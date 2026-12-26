"""Compare les seuils RAG sur le jeu annoté."""
import json
from pathlib import Path

import src.rag.retriever as retriever_module
from src.rag.retriever import Retriever

ROOT = Path(__file__).resolve().parents[1]


def run() -> list[dict]:
    """Affiche Recall@5, MRR et refus hors contexte par seuil."""
    cases = [
        json.loads(line)
        for line in (ROOT / "eval/questions.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    retriever = Retriever()
    rows = []
    for threshold in (0.30, 0.35, 0.40, 0.45, 0.50, 0.55):
        retriever_module.RAG_SCORE_THRESHOLD = threshold
        reciprocal_ranks: list[float] = []
        recalls: list[float] = []
        out_refusals: list[float] = []
        for case in cases:
            if case.get("tool_probe"):
                continue
            result = retriever.search(case["question"], case["role"], 5)
            expected = set(case["documents_attendus"])
            names = [item["file"] for item in result]
            if expected:
                recalls.append(len(expected.intersection(names)) / len(expected))
                rank = next((index + 1 for index, name in enumerate(names) if name in expected), None)
                reciprocal_ranks.append(1 / rank if rank else 0.0)
            else:
                out_refusals.append(float(not result))
        row = {
            "threshold": threshold,
            "mrr": sum(reciprocal_ranks) / len(reciprocal_ranks),
            "recall_at_5": sum(recalls) / len(recalls),
            "out_of_context_refusal": sum(out_refusals) / len(out_refusals),
        }
        rows.append(row)
        print(" ".join(f"{name}={value:.3f}" for name, value in row.items()))
    return rows


if __name__ == "__main__":
    run()
