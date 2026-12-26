"""Lance les tests automatisés et l'évaluation de recherche documentaire."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from eval.run_eval import run as run_evaluation

ROOT = Path(__file__).resolve().parents[1]
MINIMUMS = {
    "source_hit_rate": 0.90,
    "mrr": 0.75,
    "refusal_rate": 1.00,
    "keyword_rate": 0.90,
    "metadata_integrity_rate": 0.90,
}


def main() -> int:
    """Exécute les vérifications et renvoie un code d'échec si une étape casse."""
    print("Étape 1/2 : tests fonctionnels, rôles, sécurité et audio", flush=True)
    with tempfile.TemporaryDirectory(prefix=".medi-ai-tests-", dir=ROOT) as temp_dir:
        test_result = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "-p",
                "no:cacheprovider",
                "--basetemp",
                temp_dir,
            ],
            cwd=ROOT,
            check=False,
        )
    if test_result.returncode:
        print("ÉCHEC : corrige les tests en erreur avant l'évaluation RAG.")
        return test_result.returncode

    index_path = ROOT / "data" / "index" / "documents.faiss"
    chunks_path = ROOT / "data" / "index" / "chunks.json"
    if not index_path.is_file() or not chunks_path.is_file():
        print(
            "ÉCHEC : index documentaire absent. Lance d'abord "
            "'py -3.11 -m src.rag.ingest'."
        )
        return 2

    print("Étape 2/2 : évaluation RAG et seuils de qualité", flush=True)
    metrics = run_evaluation("test")
    print(json.dumps(metrics, indent=2, ensure_ascii=False))
    failures = [
        f"{name}={metrics[name]:.3f} (minimum {minimum:.2f})"
        for name, minimum in MINIMUMS.items()
        if metrics.get(name, 0.0) < minimum
    ]
    if failures:
        print("ÉCHEC des seuils RAG : " + "; ".join(failures))
        return 1
    print("SUCCÈS : tests et seuils RAG validés.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
