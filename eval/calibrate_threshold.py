"""Compare les seuils RAG uniquement sur le jeu de développement."""
import json
from pathlib import Path

import src.rag.retriever as retriever_module
from src.rag.retriever import Retriever

ROOT = Path(__file__).resolve().parents[1]
cases = [
    json.loads(line)
    for line in (ROOT / "eval" / "questions_dev.jsonl").read_text(encoding="utf-8").splitlines()
    if line.strip()
]
retriever = Retriever()
for threshold in (0.30, 0.35, 0.40, 0.45, 0.50, 0.55):
    retriever_module.RAG_SCORE_THRESHOLD = threshold
    mrr = hits = 0.0
    relevant = out_total = out_refused = 0
    for case in cases:
        result = retriever.search(case["question"], case["role"], 5)
        expected = set(case["documents_attendus"])
        names = [item["file"] for item in result]
        if expected:
            relevant += 1
            rank = next((index + 1 for index, name in enumerate(names) if name in expected), None)
            hits += bool(rank)
            mrr += 1 / rank if rank else 0
        else:
            out_total += 1
            out_refused += not bool(result)
    print(
        f"threshold={threshold:.2f} mrr={mrr/relevant:.3f} "
        f"recall={hits/relevant:.3f} out_context_refusal={out_refused/out_total:.3f}"
    )
