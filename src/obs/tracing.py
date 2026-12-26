"""Petites fonctions MLflow pour les exécutions Medi AI."""
import mlflow
from src.config import LLM_MODEL, LLM_TEMPERATURE

def start_run(name: str):
    """Démarre une trace avec les paramètres sans données sensibles."""
    mlflow.set_experiment("medi-ai")
    run = mlflow.start_run(run_name=name)
    mlflow.log_params({"model":LLM_MODEL,"temperature":LLM_TEMPERATURE,"prompt":"system_v1"})
    return run

def log_tool(name: str, user_id: int, ok: bool, elapsed_ms: float) -> None:
    """Trace un outil sans contenu d'arguments."""
    mlflow.log_metric("tool_ok", float(ok))
    mlflow.set_tag("last_tool", name)
    mlflow.set_tag("user_id", str(user_id))
    mlflow.log_metric("tool_latency_ms", elapsed_ms)

def log_request(role: str, input_chars: int, output_chars: int, ok: bool, elapsed_ms: float, response_type: str) -> None:
    """Trace une requête sans enregistrer son texte ni les données patient."""
    mlflow.set_tag("role", role)
    mlflow.set_tag("response_type", response_type)
    mlflow.log_metric("request_chars", input_chars)
    mlflow.log_metric("response_chars", output_chars)
    mlflow.log_metric("request_ok", float(ok))
    mlflow.log_metric("request_latency_ms", elapsed_ms)
