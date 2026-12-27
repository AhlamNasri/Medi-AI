"""État structuré du dialogue et résolution de références simples."""
import re
import unicodedata

MAX_HISTORY_MESSAGES = 6
MAX_HISTORY_CHARS = 2800


def new_context(user: dict) -> dict:
    """Crée un état de dialogue attaché à l’identité de session."""
    return {
        "user_id": user.get("id"),
        "role": user.get("role"),
        "last_patient_id": None,
        "last_patient_name": None,
        "last_list": {"kind": None, "ids": [], "items": []},
        "last_appointment": None,
        "last_slot": None,
        "specialty": None,
        "date_from": None,
        "date_to": None,
        "document_topic": None,
        "pending_detail": None,
    }


def ensure_context(context: dict | None, user: dict) -> dict:
    """Réinitialise le contexte lorsqu’il ne correspond plus à la session."""
    if not isinstance(context, dict):
        return new_context(user)
    if context.get("user_id") != user.get("id") or context.get("role") != user.get("role"):
        return new_context(user)
    return context


def _list_item(item: dict, kind: str) -> dict:
    """Copie uniquement les champs utiles à une référence de dialogue."""
    if kind == "availability":
        return {
            "id": item.get("id"),
            "slot_id": item.get("id"),
            "start_at": item.get("start_at"),
            "doctor_id": item.get("doctor_id"),
            "doctor_name": item.get("full_name"),
            "specialty": item.get("specialty"),
        }
    if kind == "patients":
        return {
            "id": item.get("patient_id"),
            "patient_id": item.get("patient_id"),
            "patient_name": item.get("full_name"),
            "appointments": [
                {
                    "id": appointment.get("appointment_id"),
                    "appointment_id": appointment.get("appointment_id"),
                    "patient_id": item.get("patient_id"),
                    "patient_name": item.get("full_name"),
                    "start_at": appointment.get("start_at"),
                    "status": appointment.get("status"),
                    "doctor_name": appointment.get("doctor_name"),
                }
                for appointment in item.get("appointments", [])
            ],
        }
    if kind == "appointments":
        return {
            "id": item.get("id"),
            "appointment_id": item.get("id"),
            "slot_id": item.get("slot_id"),
            "patient_id": item.get("patient_id"),
            "patient_name": item.get("full_name"),
            "start_at": item.get("start_at"),
            "status": item.get("status"),
        }
    return {key: item.get(key) for key in ("date",) if item.get(key) is not None}


def update_from_tool(context: dict, user: dict, name: str, args: dict, result: dict) -> None:
    """Met à jour le contexte avec un résultat métier structuré autorisé."""
    if not result.get("ok"):
        if name == "search_patients":
            context["last_patient_id"] = None
            context["last_patient_name"] = None
            context["last_appointment"] = None
            context["last_list"] = {"kind": "patients", "ids": [], "items": []}
        return

    if name == "search_documents":
        query = args.get("query")
        if isinstance(query, str) and query.strip():
            context["document_topic"] = query.strip()
    elif name == "list_availability":
        items = [_list_item(item, "availability") for item in result.get("items", [])]
        context["last_list"] = {
            "kind": "availability",
            "ids": [item["slot_id"] for item in items if item.get("slot_id") is not None],
            "items": items,
        }
        context["specialty"] = args.get("specialty")
        context["date_from"] = args.get("date_from")
        context["date_to"] = args.get("date_to")
        context["last_slot"] = items[0] if len(items) == 1 else None
    elif name == "list_appointments":
        items = [_list_item(item, "appointments") for item in result.get("items", [])]
        context["last_list"] = {
            "kind": "appointments",
            "ids": [item["appointment_id"] for item in items if item.get("appointment_id") is not None],
            "items": items,
        }
        context["last_appointment"] = items[0] if len(items) == 1 else None
        patient_ids = {item.get("patient_id") for item in items if item.get("patient_id") is not None}
        if len(patient_ids) == 1:
            context["last_patient_id"] = patient_ids.pop()
            context["last_patient_name"] = items[0].get("patient_name")
        elif user.get("role") != "patient":
            context["last_patient_id"] = None
            context["last_patient_name"] = None
    elif name == "search_patients":
        items = [_list_item(item, "patients") for item in result.get("items", [])]
        context["last_list"] = {
            "kind": "patients",
            "ids": [item["patient_id"] for item in items if item.get("patient_id") is not None],
            "items": items,
        }
        context["last_patient_id"] = items[0]["patient_id"] if len(items) == 1 else None
        context["last_patient_name"] = items[0].get("patient_name") if len(items) == 1 else None
        context["last_appointment"] = None
    elif name == "summarize_record":
        patient_id = args.get("patient_id")
        context["last_patient_id"] = patient_id
        context["last_patient_name"] = None
        context["last_list"] = {
            "kind": "records",
            "ids": [patient_id] if patient_id is not None else [],
            "items": [_list_item(item, "records") for item in result.get("items", [])],
        }
    elif name == "book_appointment":
        appointment_id = result.get("appointment_id")
        context["last_appointment"] = {
            "appointment_id": appointment_id,
            "slot_id": args.get("slot_id"),
            "patient_id": args.get("patient_id") or context.get("last_patient_id"),
        }
        context["last_slot"] = {"slot_id": args.get("slot_id")}
    elif name in {"cancel_appointment", "reschedule_appointment"}:
        pending = result.get("pending")
        if pending:
            appointment_id = pending.get("appointment_id")
            previous = context.get("last_appointment") or {}
            appointment = next(
                (
                    item for item in (context.get("last_list") or {}).get("items", [])
                    if item.get("appointment_id", item.get("id")) == appointment_id
                ),
                previous if previous.get("appointment_id") == appointment_id else {},
            )
            detail = context.get("pending_detail") or {}
            detail.update({
                "appointment_id": appointment_id,
                "patient_id": appointment.get("patient_id", detail.get("patient_id")),
                "patient_name": appointment.get("patient_name", detail.get("patient_name")),
                "start_at": appointment.get("start_at", detail.get("start_at")),
            })
            if pending.get("new_slot_id") is not None:
                destination = next(
                    (
                        item for item in (context.get("last_list") or {}).get("items", [])
                        if item.get("slot_id", item.get("id")) == pending.get("new_slot_id")
                    ),
                    {},
                )
                detail["new_slot_id"] = pending.get("new_slot_id")
                detail["new_start_at"] = destination.get("start_at") or detail.get("new_start_at")
            context["pending_detail"] = detail
            context["last_appointment"] = appointment or {"appointment_id": appointment_id}


def update_after_confirmation(context: dict, pending: dict, result: dict) -> None:
    """Retire les références périmées après une action confirmée."""
    if not result.get("ok"):
        return
    context["last_appointment"] = {"appointment_id": pending.get("appointment_id")}
    context["last_list"] = {"kind": None, "ids": [], "items": []}
    context["last_slot"] = None
    context["pending_detail"] = None


def _normalized(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    without_accents = "".join(char for char in decomposed if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", " ", without_accents).strip()


def _ordinal_index(text: str) -> int | None:
    normalized = _normalized(text)
    patterns = (
        r"\b(?:premier|premiere|1er|1re|1ere)\b",
        r"\b(?:deuxieme|second|seconde|2e|2eme)\b",
        r"\b(?:troisieme|3e|3eme)\b",
        r"\b(?:quatrieme|4e|4eme)\b",
        r"\b(?:cinquieme|5e|5eme)\b",
    )
    return next((index for index, pattern in enumerate(patterns) if re.search(pattern, normalized)), None)


def _action(text: str) -> str | None:
    normalized = _normalized(text)
    if re.search(r"\b(?:annul\w*|supprim\w*)\b", normalized):
        return "cancel"
    if re.search(r"\b(?:deplac\w*|report\w*)\b", normalized):
        return "reschedule"
    if re.search(r"\b(?:reserv\w*|prend\w*|book\w*)\b", normalized):
        return "book"
    return None


def _has_reference(text: str) -> bool:
    normalized = _normalized(text)
    if _ordinal_index(text) is not None:
        return True
    return bool(
        re.search(r"\b(?:ce|cet|cette) (?:creneau|slot|rendez vous|rdv|patient|patiente)\b", normalized)
        or re.search(r"\b(?:annul\w*|deplac\w*|report\w*|reserv\w*|prend\w*) (?:le|la|lui|elle)\b", normalized)
        or re.search(r"\b(?:sur lui|sur elle|lui|elle|son|sa|ses)\b", normalized)
        or re.fullmatch(r"(?:et )?(?:ca|cela)", normalized)
        or re.search(r"\b(?:annul\w*|deplac\w*|report\w*|reserv\w*|prend\w*) (?:ca|cela)\b", normalized)
    )


def resolve_simple_reference(context: dict, text: str) -> dict | None:
    """Résout rangs et pronoms à partir des identifiants structurés."""
    if not _has_reference(text):
        return None
    last_list = context.get("last_list") or {}
    items = last_list.get("items") or []
    index = _ordinal_index(text)
    if index is not None:
        if index >= len(items):
            return {"status": "ambiguous", "message": "La liste précédente ne contient pas cet élément. Lequel souhaitez-vous choisir ?"}
        return {"status": "resolved", "kind": last_list.get("kind"), "item": items[index], "action": _action(text)}

    normalized = _normalized(text)
    action = _action(text)
    patient_reference = bool(
        re.search(r"\b(?:sur lui|sur elle|ce patient|cette patiente|son dossier|ses informations|ses coordonnees)\b", normalized)
        or (re.search(r"\b(?:info\w*|renseignement\w*|detail\w*|dossier)\b", normalized) and re.search(r"\b(?:lui|elle|son|sa|ses)\b", normalized))
    )
    if patient_reference:
        patient_id = context.get("last_patient_id")
        if patient_id is not None:
            if context.get("last_list", {}).get("kind") == "patients":
                patient = next((item for item in items if item.get("patient_id") == patient_id), None)
                if patient:
                    return {"status": "resolved", "kind": "patients", "item": patient, "action": action}
            return {
                "status": "resolved",
                "kind": "patient_reference",
                "item": {"patient_id": patient_id},
                "action": action,
            }
        return {"status": "ambiguous", "message": "Je n’ai pas de patient unique dans le contexte récent. Précisez son nom ou son identifiant."}
    if last_list.get("kind") == "patients" and context.get("last_patient_id") is not None:
        patient = next((item for item in items if item.get("patient_id") == context["last_patient_id"]), None)
        if patient:
            if action in {"cancel", "reschedule"}:
                appointments = [item for item in patient.get("appointments", []) if item.get("status") == "active"]
                if len(appointments) == 1:
                    return {"status": "resolved", "kind": "appointments", "item": appointments[0], "action": action}
                if len(appointments) > 1:
                    return {"status": "ambiguous", "message": "Ce patient a plusieurs rendez-vous actifs. Précisez lequel vous souhaitez modifier."}
                return {"status": "ambiguous", "message": "Je ne trouve pas de rendez-vous actif pour ce patient. Précisez le rendez-vous souhaité."}
            return {"status": "resolved", "kind": "patients", "item": patient, "action": _action(text)}
    if last_list.get("kind") in {"availability", "appointments"}:
        if len(items) == 1:
            return {"status": "resolved", "kind": last_list.get("kind"), "item": items[0], "action": _action(text)}
        return {"status": "ambiguous", "message": "Plusieurs éléments peuvent correspondre. Précisez lequel vous souhaitez désigner."}
    if context.get("last_appointment") and re.search(r"\b(?:rendez vous|rdv|annul\w*|deplac\w*|report\w*)\b", normalized):
        return {"status": "resolved", "kind": "appointments", "item": context["last_appointment"], "action": _action(text)}
    if context.get("last_patient_id") is not None:
        return {
            "status": "resolved",
            "kind": "patient_reference",
            "item": {"patient_id": context["last_patient_id"]},
            "action": _action(text),
        }
    return {"status": "ambiguous", "message": "Je n’ai pas de résultat récent auquel rattacher cette référence. Précisez le patient, le rendez-vous ou le créneau."}


def set_pending_detail(context: dict, item: dict, kind: str, action: str, new_slot: dict | None = None) -> None:
    """Garde les détails affichables d’une action en attente de clic."""
    context["pending_detail"] = {
        "kind": kind,
        "action": action,
        "appointment_id": item.get("appointment_id") or item.get("id"),
        "patient_id": item.get("patient_id"),
        "patient_name": item.get("patient_name"),
        "start_at": item.get("start_at"),
        "new_slot_id": (new_slot or {}).get("slot_id") or (new_slot or {}).get("id"),
        "new_start_at": (new_slot or {}).get("start_at"),
    }


def confirmation_summary(context: dict, user: dict, pending: dict) -> str:
    """Forme un récapitulatif de confirmation avec les informations disponibles."""
    detail = context.get("pending_detail") or {}
    appointment_id = pending.get("appointment_id")
    appointment = context.get("last_appointment") or {}
    start_at = detail.get("start_at") or appointment.get("start_at")
    patient_name = detail.get("patient_name") or appointment.get("patient_name")
    patient = patient_name if patient_name else "votre rendez-vous" if user.get("role") == "patient" else f"le patient n° {detail.get('patient_id')}" if detail.get("patient_id") else "le rendez-vous"
    when = f" du {_format_when(start_at)}" if start_at else ""
    if pending.get("action") == "cancel":
        return f"annuler le rendez-vous n° {appointment_id} de {patient}{when}"
    new_start = detail.get("new_start_at")
    new_when = f" au {_format_when(new_start)}" if new_start else f" vers le créneau n° {pending.get('new_slot_id')}"
    return f"déplacer le rendez-vous n° {appointment_id} de {patient}{when}{new_when}"


def _format_when(value: str) -> str:
    """Formate une date de créneau en français pour la confirmation."""
    try:
        from datetime import datetime

        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return value
    weekdays = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
    months = (
        "janvier", "février", "mars", "avril", "mai", "juin",
        "juillet", "août", "septembre", "octobre", "novembre", "décembre",
    )
    return f"{weekdays[parsed.weekday()]} {parsed.day} {months[parsed.month - 1]} {parsed.year} à {parsed:%H:%M}"


def resolve_document_followup(context: dict, text: str) -> str | None:
    """Complète une suite documentaire courte avec le dernier sujet recherché."""
    previous = context.get("document_topic")
    if not isinstance(previous, str) or not previous.strip():
        return None
    match = re.match(
        r"^\s*et\s+(?:(?:pour|en|concernant|au sujet de|côté)\s+)?(.+?)\s*[?!.]*\s*$",
        text,
        re.IGNORECASE,
    )
    if not match:
        return None
    followup = match.group(1).strip()
    normalized = _normalized(followup)
    if not normalized or re.match(
        r"^(?:comment|pourquoi|que|quand|où|ou|qui|quel|quelle|quels|quelles|est-ce|peux|peut|puis-je|je|nous)\b",
        normalized,
    ):
        return None
    followup = re.sub(
        r"^(?:le|la|les|un|une|des|du|de la|de l['’])\s*",
        "",
        followup,
        flags=re.IGNORECASE,
    )
    if not followup:
        return None
    return f"{previous.rstrip(' ?!.')} {followup}".strip()


def bounded_history(history: list[dict] | None) -> list[dict]:
    """Garde les tours récents dans un budget prudent avant un appel au LLM."""
    valid = [
        {"role": item["role"], "content": str(item.get("content", ""))}
        for item in (history or [])
        if item.get("role") in {"user", "assistant"}
    ][-MAX_HISTORY_MESSAGES:]
    selected: list[dict] = []
    remaining = MAX_HISTORY_CHARS
    for item in reversed(valid):
        content = item["content"]
        if remaining <= 0:
            break
        if len(content) > remaining:
            content = content[-remaining:]
        selected.append({"role": item["role"], "content": content})
        remaining -= len(content)
    return list(reversed(selected))


def is_free_followup(text: str) -> bool:
    """Repère une suite courte qui a besoin du sujet des tours précédents."""
    normalized = _normalized(text)
    words = normalized.split()
    if len(words) < 2 or len(words) > 8:
        return False
    tail = re.sub(r"^(?:et|alors|sinon|dans ce cas|a ce sujet)\s+", "", normalized)
    tail = re.sub(r"^(?:pour|en|concernant|au sujet de|cote)\s+", "", tail)
    if re.match(r"^(?:comment|pourquoi|que|quand|ou|qui|quel|quelle|quels|quelles|peux|peut|je|nous)\b", tail):
        return False
    return bool(re.match(r"^(?:et|alors|sinon|dans ce cas|à ce sujet|a ce sujet)\b", normalized))


def rewrite_uses_only_conversation_facts(rewritten: str, source: str) -> bool:
    """Refuse une reformulation qui ajoute des termes de contenu absents."""
    ignored = {
        "avec", "alors", "ainsi", "aussi", "avez", "avoir", "cette", "comment", "dans",
        "deux", "elle", "elles", "est", "etait", "faire", "fait", "faut", "mais", "meme",
        "mon", "notre", "nous", "peut", "pour", "quand", "quelle", "quelles", "quel", "quels",
        "question", "sont", "sur", "tres", "vous", "votre", "voudrais", "veux", "avec", "estce",
    }

    def content_roots(value: str) -> set[str]:
        tokens = _normalized(value).split()
        return {token[:5] if len(token) >= 6 else token for token in tokens if len(token) >= 4 and token not in ignored}

    answer_roots = content_roots(rewritten)
    source_roots = content_roots(source)
    return bool(answer_roots) and answer_roots <= source_roots
