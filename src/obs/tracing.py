"""Traçage MLflow sans texte libre ni contenu médical."""
from contextlib import contextmanager
from time import perf_counter
from typing import Iterator

import mlflow

from src.config import LLM_MODEL, LLM_TEMPERATURE
from src.security.masking import mask_text


def _safe_log(action) -> None:
    """Ignore les erreurs MLflow pour ne jamais modifier le résultat métier."""
    try:
        action()
    except Exception:
        pass


@contextmanager
def request_trace(name: str) -> Iterator[None]:
    """Ouvre une trace par requête et ferme-la même si le LLM échoue."""
    run_open = False
    try:
        mlflow.set_experiment("medi-ai")
        mlflow.start_run(run_name=mask_text(name))
        run_open = True
        mlflow.log_params({"model": LLM_MODEL, "temperature": LLM_TEMPERATURE, "prompt": "system_v1"})
    except Exception:
        pass
    try:
        yield
    finally:
        if run_open:
            _safe_log(mlflow.end_run)


def log_event(name: str, ok: bool, elapsed_ms: float, **metrics: float) -> None:
    """Trace un appel sans enregistrer question, arguments ou réponse."""
    safe_name = mask_text(name)[:80]
    _safe_log(lambda: mlflow.set_tag("last_event", safe_name))
    _safe_log(lambda: mlflow.log_metric(f"{safe_name}_ok", float(ok)))
    _safe_log(lambda: mlflow.log_metric(f"{safe_name}_latency_ms", elapsed_ms))
    for key, value in metrics.items():
        safe_key = "".join(char for char in key if char.isalnum() or char in "_-")[:40]
        _safe_log(lambda: mlflow.log_metric(f"{safe_name}_{safe_key}", float(value)))


def log_tool(name: str, user_id: int, ok: bool, elapsed_ms: float) -> None:
    """Trace un appel métier par type, identifiant et durée seulement."""
    log_event("tool_" + name, ok, elapsed_ms)
    _safe_log(lambda: mlflow.set_tag("user_id", str(user_id)))


def log_request(
    role: str,
    input_chars: int,
    output_chars: int,
    ok: bool,
    elapsed_ms: float,
    response_type: str,
) -> None:
    """Trace une requête sans enregistrer son texte ni les données patient."""
    _safe_log(lambda: mlflow.set_tag("role", role))
    _safe_log(lambda: mlflow.set_tag("response_type", response_type))
    log_event(
        "request", ok, elapsed_ms,
        input_chars=input_chars,
        output_chars=output_chars,
    )
