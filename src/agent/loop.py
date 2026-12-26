"""Boucle manuelle de tool calling avec contrôles de sécurité."""
import json
import re
import sqlite3
import time
from collections.abc import Iterator
from typing import Any

from src.agent.registry import FUNCTIONS, tools_for
from src.llm.client import LLMClient
from src.obs.tracing import log_tool, start_run
from src.security.audit import record as audit_record
from src.security.injection import wrap_untrusted
from src.security.permissions import allowed_tools
from src.security.safety import (
    RECORD_REQUEST,
    classify_safety,
    requires_safety_review,
    safety_response,
)

MAX_AGENT_STEPS = 5
EXPLICIT_APPOINTMENT_ID = re.compile(
    r"\b(?:rendez[- ]vous|rdv)\s+"
    r"(?:(?:numéro|n[°o]|id|#)\s*)?(\d+)(?!\s*(?:er|ère|re)\b)",
    re.I,
)


def _safe_stream(llm: Any, messages: list[dict]) -> Iterator[str]:
    """Convertit un échec de diffusion en message lisible."""
    try:
        yield from llm.stream(messages)
    except Exception:
        yield "\n\nLa génération de la réponse a été interrompue. Vérifiez Ollama et réessayez."


def _audit_denied_record_request(user: dict, text: str) -> None:
    """Trace un accès au dossier refusé avant l'appel d'outil."""
    match = re.search(r"\bpatient\s*(?:n[°o]|id|numéro)?\s*(\d+)\b", text, re.I)
    target = match.group(1) if match else "non précisé"
    try:
        audit_record(user, "summarize_record", target, False)
    except sqlite3.Error:
        pass


def _call_tool(
    user: dict,
    name: str,
    arguments: Any,
    current_text: str,
) -> dict:
    """Valide puis exécute un outil sans exposer de trace Python."""
    if name not in FUNCTIONS:
        return {"ok": False, "error": "Le modèle a demandé un outil inconnu."}
    if name not in allowed_tools(user.get("role", "")):
        if name == "summarize_record":
            try:
                audit_record(user, "summarize_record", str(arguments), False)
            except sqlite3.Error:
                pass
        return {"ok": False, "error": "Cet outil n'est pas autorisé pour votre rôle."}
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except json.JSONDecodeError:
            return {"ok": False, "error": "Les arguments de l'outil ne sont pas un JSON valide."}
    if not isinstance(arguments, dict):
        return {"ok": False, "error": "Les arguments de l'outil doivent être un objet."}

    if name in {"cancel_appointment", "reschedule_appointment"}:
        explicit_id = EXPLICIT_APPOINTMENT_ID.search(current_text)
        if explicit_id is None:
            return {
                "ok": False,
                "error": (
                    "Je n'ai pas identifié de numéro de rendez-vous explicite. "
                    "Demandez la liste de vos rendez-vous et indiquez le numéro exact."
                ),
            }
        try:
            requested_id = int(arguments.get("appointment_id", 0))
        except (TypeError, ValueError):
            requested_id = 0
        if requested_id != int(explicit_id.group(1)):
            return {
                "ok": False,
                "error": "Le numéro de rendez-vous fourni ne correspond pas à votre message.",
            }

    try:
        if name == "cancel_appointment":
            return FUNCTIONS[name](user, "cancel", **arguments)
        if name == "reschedule_appointment":
            return FUNCTIONS[name](user, "reschedule", **arguments)
        return FUNCTIONS[name](user, **arguments)
    except (TypeError, ValueError) as exc:
        return {"ok": False, "error": f"Arguments invalides pour cet outil : {exc}"}
    except sqlite3.IntegrityError:
        return {"ok": False, "error": "Cette action entre en conflit avec un rendez-vous existant."}
    except sqlite3.Error:
        return {"ok": False, "error": "La base de données n'a pas pu traiter cette demande."}
    except Exception:
        return {"ok": False, "error": "L'outil est temporairement indisponible. Réessayez."}


def run_agent(
    user: dict,
    text: str,
    llm: LLMClient | None = None,
    stream_final: bool = False,
    history: list[dict] | None = None,
) -> dict:
    """Laisse le modèle choisir les outils et poursuit jusqu'à la réponse finale."""
    if user.get("role") != "medecin" and RECORD_REQUEST.search(text):
        _audit_denied_record_request(user, text)
    safety = safety_response(text, user.get("role"))
    if safety:
        return {"ok": True, "answer": safety}

    try:
        llm = llm or LLMClient()
    except Exception:
        return {
            "ok": False,
            "error": "Le modèle conversationnel est indisponible. Vérifiez qu'Ollama est démarré.",
        }
    if requires_safety_review(text):
        safety = classify_safety(text, llm)
        if safety:
            return {"ok": True, "answer": safety}

    messages = [
        {
            "role": "system",
            "content": (
                f"Rôle authentifié pour cette session : {user.get('role', 'inconnu')}. "
                "Utilise uniquement les outils fournis et conserve le contexte des messages précédents."
            ),
        }
    ]
    messages.extend(
        {"role": item["role"], "content": item["content"]}
        for item in (history or [])
        if item.get("role") in {"user", "assistant"}
    )
    messages.append({"role": "user", "content": text})
    available_tools = tools_for(user)

    for _ in range(MAX_AGENT_STEPS):
        try:
            result = llm.chat(messages, available_tools)
        except Exception:
            return {
                "ok": False,
                "error": "Le modèle conversationnel ne répond pas. Vérifiez Ollama et réessayez.",
            }
        message = result.get("message")
        if not isinstance(message, dict):
            return {"ok": False, "error": "Le modèle a renvoyé une réponse invalide."}
        calls = message.get("tool_calls") or []
        if not calls:
            if stream_final and hasattr(llm, "stream"):
                return {"ok": True, "stream": _safe_stream(llm, messages)}
            return {"ok": True, "answer": message.get("content", "")}

        messages.append(message)
        for call in calls:
            function = call.get("function") or {}
            name = function.get("name", "")
            arguments = function.get("arguments", {})
            tool_start = time.perf_counter()
            payload = _call_tool(user, name, arguments, text)
            elapsed_ms = (time.perf_counter() - tool_start) * 1000
            try:
                with start_run("agent-tool-call"):
                    log_tool(name or "unknown", int(user.get("id", 0)), bool(payload.get("ok")), elapsed_ms)
            except Exception:
                pass
            if payload.get("pending"):
                return {"ok": True, "pending": payload["pending"]}
            messages.append(
                {
                    "role": "tool",
                    "tool_name": name or "unknown",
                    "content": wrap_untrusted(
                        "resultat_outil",
                        json.dumps(payload, ensure_ascii=False),
                    ),
                }
            )

    return {
        "ok": False,
        "error": (
            f"La demande n'a pas pu être terminée en {MAX_AGENT_STEPS} étapes. "
            "Précisez le rendez-vous ou le créneau souhaité."
        ),
    }
