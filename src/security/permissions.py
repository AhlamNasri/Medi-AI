"""Règles d'accès des outils métier."""
from typing import Any

def allowed_tools(role: str) -> set[str]:
    """Liste les outils visibles pour un rôle."""
    common = {"list_availability", "list_appointments", "search_documents"}
    if role == "patient":
        return common | {"book_appointment", "reschedule_appointment", "cancel_appointment"}
    if role == "secretaire":
        return common | {"book_appointment", "reschedule_appointment", "cancel_appointment", "search_patients"}
    if role == "medecin":
        return common | {"summarize_record", "search_patients", "save_report"}
    return set()

def is_patient(user: dict[str, Any]) -> bool:
    """Indique si la session correspond à un patient."""
    return user.get("role") == "patient"
