"""Évalue le rappel documentaire et écrit les métriques calculées."""
import json
import time
from pathlib import Path
import mlflow
from src.rag.retriever import Retriever

ROOT = Path(__file__).resolve().parents[1]

def run() -> dict:
    """Calcule P@5, MRR, refus, mots-clés, citation et latence."""
    cases = [json.loads(line) for line in (ROOT/"eval/questions.jsonl").read_text(encoding="utf-8").splitlines()]
    retriever = Retriever()
    p5=[]; mrr=[]; refus=[]; keywords=[]; citation=[]; latencies=[]
    for case in cases:
        start=time.perf_counter()
        results=retriever.search(case["question"],case["role"],5)
        latencies.append((time.perf_counter()-start)*1000)
        expected=set(case["documents_attendus"])
        names=[item["file"] for item in results]
        p5.append(len(expected.intersection(names))/5)
        rank=next((i+1 for i,name in enumerate(names) if name in expected),None)
        if expected:
            mrr.append(1/rank if rank else 0)
        else:
            refus.append(1.0 if not results else 0.0)
        joined=" ".join(item["text"].lower() for item in results)
        if case["mots_cles"]:
            keywords.append(sum(word.lower() in joined for word in case["mots_cles"])/len(case["mots_cles"]))
        citation.append(1.0 if (not expected and not results) or (expected and results and all(item.get("file") and item.get("section") for item in results)) else 0.0)
    metrics={"p_at_5":sum(p5)/len(p5),"mrr":sum(mrr)/max(1,len(mrr)),"refusal_rate":sum(refus)/max(1,len(refus)),"keyword_rate":sum(keywords)/max(1,len(keywords)),"citation_rate":sum(citation)/len(citation),"latency_ms":sum(latencies)/len(latencies),"questions":len(cases),"out_of_context_questions":len(refus)}
    mlflow.set_experiment("medi-ai-evaluation")
    with mlflow.start_run(run_name="retrieval-evaluation"):
        mlflow.log_params({"model":"paraphrase-multilingual-MiniLM-L12-v2","top_k":5,"threshold":0.35})
        mlflow.log_metrics(metrics)
    output="# Résultats d'évaluation\n\nMétriques calculées par `python -m eval.run_eval` sur `questions.jsonl`.\n\n"
    output += "\n".join(f"- {name}: {value:.4f}" if isinstance(value,float) else f"- {name}: {value}" for name,value in metrics.items()) + "\n"
    (ROOT/"eval/results.md").write_text(output,encoding="utf-8")
    return metrics

if __name__ == "__main__": print(json.dumps(run(),indent=2))
