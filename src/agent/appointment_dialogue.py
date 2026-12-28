"""Dialogue guidé pour les rendez-vous depuis les questions fréquentes."""

import re
import unicodedata
from datetime import date, timedelta

from src.agent.registry import FUNCTIONS


def _plain(text: str) -> str:
    """Normalise les accents pour reconnaître les réponses courtes."""
    return "".join(
        char for char in unicodedata.normalize("NFKD", text.casefold())
        if not unicodedata.combining(char)
    )


def _specialty(text: str) -> str | None:
    """Reconnaît les spécialités proposées par la clinique."""
    if re.search(r"cardiolog", text):
        return "cardiologie"
    if re.search(r"generalist|medecine generale", text):
        return "médecine générale"
    return None


def _day(text: str) -> str | None:
    """Convertit une date explicite ou relative en date ISO."""
    today = date.today()
    if "apres-demain" in text or "apres demain" in text:
        return (today + timedelta(days=2)).isoformat()
    if "demain" in text:
        return (today + timedelta(days=1)).isoformat()
    if "aujourd'hui" in text or "aujourd’hui" in text:
        return today.isoformat()
    match = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", text)
    if match:
        try:
            return date.fromisoformat(match[1]).isoformat()
        except ValueError:
            return None
    match = re.search(r"\b(\d{1,2})/(\d{1,2})/(20\d{2})\b", text)
    if match:
        try:
            return date(int(match[3]), int(match[2]), int(match[1])).isoformat()
        except ValueError:
            return None
    weekdays = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
    for index, weekday in enumerate(weekdays):
        if re.search(rf"\b{weekday}\b", text):
            return (today + timedelta(days=(index - today.weekday()) % 7 or 7)).isoformat()
    return None


def _reason(text: str) -> str | None:
    """Extrait un motif explicitement indiqué après « pour » ou « motif »."""
    match = re.search(r"\b(?:motif\s*[:=]|pour\s+(?:une?\s+|mon\s+|ma\s+)?)\s*(.+)", text, re.I)
    if not match:
        return None
    value = re.split(r"\s+(?:demain|aujourd'hui|le \d|lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)\b", match[1], maxsplit=1, flags=re.I)[0].strip(" .?!")
    if re.match(r"^(?:demain|apres-demain|aujourd|lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche|\d)\b", _plain(value)):
        return None
    return value[:300] or None


def _booking_options(user: dict, state: dict) -> dict:
    """Charge les créneaux et demande un choix explicite."""
    result = FUNCTIONS["list_availability"](
        user, specialty=state["specialty"], date_from=state["date"], date_to=state["date"]
    )
    if not result.get("ok"):
        state.clear()
        return result
    items = result.get("items", [])[:5]
    if not items:
        state.clear()
        return {"ok": True, "answer": "Aucun créneau disponible pour cette date."}
    state.update(step="slot", items=items)
    lines = [
        f"{i}. {item['start_at']} — {item['full_name']} ({item['specialty']})"
        for i, item in enumerate(items, 1)
    ]
    return {"ok": True, "answer": "Créneaux disponibles\n" + "\n".join(lines) + "\nQuel numéro choisissez-vous ?"}


def handle_appointment_dialogue(user: dict, text: str, state: dict) -> dict | None:
    """Traite les étapes de réservation et d’annulation du patient."""
    if user.get("role") != "patient":
        return None
    plain = _plain(text)
    if re.search(r"^\s*(?:comment|pourquoi)\b", plain):
        return None
    cancel = bool(re.search(r"\bannul\w*\b.*\b(?:rendez[- ]vous|rdv)\b", plain))
    book = bool(re.search(r"\b(?:reserv\w*|prend\w*|prendre)\b.*\b(?:rendez[- ]vous|rdv|creneau)\b", plain))
    if cancel:
        state.clear()
        match = re.search(r"\b(?:rendez[- ]vous|rdv)\s*(?:n[°o]|numero|id|#)?\s*(\d+)\b", plain)
        if match:
            return FUNCTIONS["cancel_appointment"](user, "cancel", int(match[1]))
        result = FUNCTIONS["list_appointments"](user)
        if not result.get("ok"):
            return result
        items = [item for item in result.get("items", []) if item.get("status") == "active"]
        if not items:
            return {"ok": True, "answer": "Vous n’avez aucun rendez-vous actif."}
        state.update(step="cancel", ids=[item["id"] for item in items])
        lines = [f"- n°{item['id']} — {item['start_at']}" for item in items]
        return {"ok": True, "answer": "Vos rendez-vous actifs\n" + "\n".join(lines) + "\nQuel numéro souhaitez-vous annuler ?"}
    if book:
        if re.search(r"\b(?:creneau|slot)\s*(?:n[°o]|numero|id|#)?\s*\d+\b", plain):
            state.clear()
            return None
        state.clear()
        state.update(specialty=_specialty(plain), date=_day(plain), reason=_reason(text))
    elif not state:
        return None
    step = state.get("step")
    if step == "cancel":
        match = re.fullmatch(r"\s*(?:n[°o]|numero|id|#)?\s*(\d+)\s*[.!]?\s*", plain)
        if not match:
            return {"ok": True, "answer": "Indiquez le numéro du rendez-vous à annuler."}
        appointment_id = int(match[1])
        if appointment_id not in state["ids"]:
            return {"ok": True, "answer": "Ce numéro ne figure pas dans la liste proposée."}
        state.clear()
        return FUNCTIONS["cancel_appointment"](user, "cancel", appointment_id)
    if step == "slot":
        match = re.fullmatch(r"\s*(\d+)\s*[.!]?\s*", plain)
        if not match or not 1 <= int(match[1]) <= len(state["items"]):
            return {"ok": True, "answer": "Choisissez un numéro dans la liste des créneaux."}
        item = state["items"][int(match[1]) - 1]
        result = FUNCTIONS["book_appointment"](user, slot_id=item["id"], reason=state["reason"])
        state.clear()
        if result.get("ok") and result.get("appointment_id"):
            return {"ok": True, "answer": f"Rendez-vous réservé (ID {result['appointment_id']})."}
        return result
    if not book:
        if step == "specialty":
            state["specialty"] = _specialty(plain)
        elif step == "reason":
            state["reason"] = text.strip()[:300] or None
        elif step == "date":
            state["date"] = _day(plain)
    for field, question in (
        ("specialty", "Pour quelle spécialité souhaitez-vous prendre rendez-vous ? Cardiologie ou médecine générale ?"),
        ("reason", "Quel est le motif de votre rendez-vous ?"),
        ("date", "Pour quelle date souhaitez-vous ce rendez-vous ?"),
    ):
        if not state.get(field):
            state["step"] = field
            return {"ok": True, "answer": question}
    return _booking_options(user, state)
