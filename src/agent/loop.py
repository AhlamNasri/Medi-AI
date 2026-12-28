"""Boucle manuelle de tool calling, limitée à cinq tours."""
import json
import inspect
import re
import time
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path
from src.agent.registry import FUNCTIONS, tools_for
from src.agent.context import (
    bounded_history,
    ensure_context,
    is_free_followup,
    resolve_document_followup,
    resolve_simple_reference,
    rewrite_uses_only_conversation_facts,
    set_pending_detail,
    update_from_tool,
)
from src.llm.client import LLMClient
from src.security.permissions import allowed_tools
from src.security.injection import wrap_untrusted
from src.security.safety import safety_response
from src.obs.tracing import start_run, log_tool, log_request

FRENCH_MONTHS = (
    "janvier", "février", "mars", "avril", "mai", "juin",
    "juillet", "août", "septembre", "octobre", "novembre", "décembre",
)

def _normalize_intent_text(text: str) -> str:
    """Normalise accents, fautes fréquentes et quelques mots translittérés."""
    normalized = unicodedata.normalize("NFKD", text.casefold())
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    aliases = {
        "bghit": "je veux", "bghina": "je veux", "ve": "veux", "nhar": "jour",
        "ltnin": "lundi", "tlata": "mardi", "larbaa": "mercredi", "lkhmis": "jeudi",
        "jma3a": "vendredi", "sebt": "samedi", "l7ed": "dimanche",
        "ghdda": "demain", "ghda": "demain", "sba7": "matin", "l3chiya": "apres midi",
        "nbdl": "deplacer", "horraire": "horaire", "horraires": "horaires",
    }
    for source, target in aliases.items():
        normalized = re.sub(rf"\b{re.escape(source)}\b", target, normalized)
    return normalized

def _format_date(value: str) -> str:
    """Formate une date ISO en français, sans dépendre de la locale système."""
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return value
    return f"{parsed.day} {FRENCH_MONTHS[parsed.month - 1]} {parsed.year}"

def _format_datetime(value: str) -> str:
    """Formate un rendez-vous ISO en français."""
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return value
    return f"{_format_date(value)} à {parsed:%H h %M}"

def _format_appointments(user: dict, items: list[dict]) -> str:
    """Présente les rendez-vous selon le rôle connecté."""
    if not items:
        return "Aucun rendez-vous trouvé."
    role = user.get("role")
    heading = "Votre agenda :" if role == "medecin" else "Rendez-vous de la clinique :" if role == "secretaire" else "Vos rendez-vous :"
    lines = []
    for item in items:
        status = "confirmé" if item["status"] == "active" else "annulé" if item["status"] == "cancelled" else item["status"]
        details = []
        if role in {"medecin", "secretaire"} and item.get("full_name"):
            details.append(item["full_name"])
        if role == "secretaire" and item.get("doctor_name"):
            specialty = item.get("specialty")
            details.append(item["doctor_name"] + (f" ({specialty})" if specialty else ""))
        if role in {"medecin", "secretaire"} and item.get("reason"):
            details.append(item["reason"])
        details.append(status)
        lines.append(f"- {_format_datetime(item['start_at'])} — {', '.join(details)} (RDV n° {item['id']})")
    return heading + "\n" + "\n".join(lines)

def _format_patient_search(items: list[dict]) -> str:
    """Présente les correspondances sans choisir un patient ambigu."""
    if not items:
        return "Aucun patient correspondant trouvé."
    if len(items) > 1:
        lines = [
            f"- {item['full_name']} — téléphone {item['phone']} (patient n° {item['patient_id']})"
            for item in items
        ]
        return "Plusieurs patients correspondent. Lequel souhaitez-vous sélectionner ?\n" + "\n".join(lines)

    patient = items[0]
    lines = [f"Patient : {patient['full_name']} — téléphone {patient['phone']} (patient n° {patient['patient_id']})."]
    appointments = patient.get("appointments", [])
    if not appointments:
        lines.append("Aucun rendez-vous trouvé pour ce patient.")
    else:
        lines.append("Rendez-vous :")
        for item in appointments:
            status = "confirmé" if item["status"] == "active" else "annulé" if item["status"] == "cancelled" else item["status"]
            lines.append(
                f"- {_format_datetime(item['start_at'])} — {item['doctor_name']} "
                f"({item['specialty']}, {status}, RDV n° {item['appointment_id']})"
            )
    return "\n".join(lines)

def _format_record_summary(patient_id: int, items: list[dict]) -> str:
    """Résume les notes enregistrées sans ajouter de faits cliniques."""
    if not items:
        return "Aucune note trouvée dans ce dossier."
    demo_prefix = r"(?i)^(?:Dossier fictif de démonstration\.\s*|Note fictive de démonstration\s*[—-]\s*)"
    if len(items) == 1:
        item = items[0]
        content = re.sub(demo_prefix, "", item["content"]).strip()
        return (
            f"Synthèse du dossier fictif patient {patient_id} (1 note, {_format_date(item['date'])}) : "
            f"{content} Aucun autre détail clinique n'est indiqué dans cette note."
        )
    notes = []
    for item in items:
        content = re.sub(demo_prefix, "", item["content"]).strip()
        notes.append(f"- {_format_date(item['date'])} : {content}")
    return f"Synthèse du dossier fictif patient {patient_id} ({len(notes)} notes) :\n" + "\n".join(notes)


def _rewrite_free_followup(llm, text: str, history: list[dict]) -> str | None:
    """Réécrit une suite courte sans ajouter de fait absent des tours récents."""
    if not history:
        return None
    conversation = [*history, {"role": "user", "content": text}]
    source = "\n".join(item["content"] for item in conversation)
    data = json.dumps(conversation, ensure_ascii=False)
    prompt = (
        "Réécris le dernier message comme une question autonome, en t'appuyant seulement sur la conversation fournie. "
        "N'ajoute aucun nom, date, spécialité, motif, identifiant, fait ou intention absents de cette conversation. "
        "Ne réponds pas à la question. Retourne uniquement la question réécrite.\n"
        f"{wrap_untrusted('historique_conversation', data)}"
    )
    try:
        result = llm.chat([{"role": "user", "content": prompt}], tools=[])
        candidate = result.get("message", {}).get("content", "").strip().strip('"“”')
    except Exception:
        return None
    if not candidate or len(candidate) > 300 or "?" not in candidate:
        return None
    if not rewrite_uses_only_conversation_facts(candidate, source):
        return None
    return candidate

def _availability_filters_from_text(text: str, today: date | None = None) -> dict:
    """Construit les filtres de disponibilité uniquement depuis la demande."""
    current_day = today or date.today()
    plain = _normalize_intent_text(text)
    plain = re.sub(r"[^a-z0-9]+", " ", plain).strip()
    filters: dict = {}
    if re.search(r"\b(?:cardiolog(?:ue|ues|ie|ies)|cardiology|cardiologist)\b", plain):
        filters["specialty"] = "cardiologie"
    elif re.search(r"\b(?:generaliste|generalistes|medecine generale|medecin generaliste)\b", plain):
        filters["specialty"] = "médecine générale"

    requested_date = None
    requested_range = None
    iso_date = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", text)
    if iso_date:
        try:
            requested_date = date.fromisoformat(iso_date.group(1))
        except ValueError:
            requested_date = iso_date.group(1)
    if requested_date is None:
        numeric_date = re.search(r"\b(\d{1,2})[/.\-](\d{1,2})[/.\-](20\d{2})\b", text)
        if numeric_date:
            day, month, year = (int(value) for value in numeric_date.groups())
            try:
                requested_date = date(year, month, day)
            except ValueError:
                requested_date = f"{year:04d}-{month:02d}-{day:02d}"
        elif re.search(r"\bsemaine prochaine\b", plain):
            days_to_next_monday = 7 - current_day.weekday()
            monday = current_day + timedelta(days=days_to_next_monday)
            requested_range = (monday, monday + timedelta(days=6))
        elif re.search(r"\bapres demain\b", plain):
            requested_date = current_day + timedelta(days=2)
        elif re.search(r"\bdemain\b", plain):
            requested_date = current_day + timedelta(days=1)
        elif re.search(r"\baujourd hui\b", plain):
            requested_date = current_day
        else:
            weekdays = {
                "lundi": 0, "mardi": 1, "mercredi": 2, "jeudi": 3,
                "vendredi": 4, "samedi": 5, "dimanche": 6,
            }
            weekday_match = re.search(r"\b(lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)\b", plain)
            if weekday_match:
                weekday = weekdays[weekday_match.group(1)]
                days_ahead = (weekday - current_day.weekday()) % 7
                if days_ahead == 0:
                    days_ahead = 7
                requested_date = current_day + timedelta(days=days_ahead)
    if requested_date is not None:
        value = requested_date.isoformat() if isinstance(requested_date, date) else requested_date
        filters["date_from"] = value
        filters["date_to"] = value
    elif requested_range is not None:
        filters["date_from"] = requested_range[0].isoformat()
        filters["date_to"] = requested_range[1].isoformat()

    doctor_match = re.search(r"\b(?:medecin|docteur)\s+(?:(?:numero|id|n)\s*)?(\d+)\b", plain)
    if doctor_match:
        filters["doctor_id"] = int(doctor_match.group(1))
    return filters

def _is_availability_request(text: str) -> bool:
    """Repère les demandes de disponibilités formulées en langage courant."""
    normalized = _normalize_intent_text(text)
    normalized = re.sub(r"[^a-z0-9]+", " ", normalized).strip()
    if re.match(r"^(?:comment|pourquoi|que faire pour)\b", normalized) or _is_explicit_slot_booking(text):
        return False
    availability_wording = re.search(
        r"\b(?:disponibilit\w*|creneaux?\b.{0,60}\b(?:libres?|disponibles?)|"
        r"(?:est|sont|serait|seraient)\s+(?:libre|disponible)s?)\b",
        normalized,
    )
    if availability_wording:
        return True
    provider = re.search(r"\b(?:cardiolog\w*|generalist\w*|medecin\w*|docteur\w*|specialist\w*)\b", normalized)
    temporal = re.search(
        r"\b(?:demain|apres demain|aujourd hui|lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche|"
        r"semaine prochaine|20\d{2} \d{2} \d{2}|\d{1,2} \d{1,2} 20\d{2}|matin|apres midi)\b",
        normalized,
    )
    appointment_intent = re.search(
        r"\b(?:je cherche|il me faut|j ai besoin|je veux(?: voir| consulter)?|"
        r"je voudrais(?: voir| consulter)?|je souhaite(?: voir| consulter)?|"
        r"j aimerais(?: voir| consulter)?|trouve moi|trouvez moi)\b",
        normalized,
    )
    if provider and temporal and appointment_intent:
        return True
    if provider and temporal and re.search(r"\b(?:quel|quels|quelle|quelles)\b.*\bcreneaux?\b", normalized):
        return True
    topic_query = re.match(
        r"^(?:cardiolog\w*|generalist\w*|medecine generale|medecin\w*|docteur\w*|specialist\w*)\b",
        normalized,
    )
    return bool(provider and temporal and topic_query)

def _format_availability(items: list[dict], filters: dict, daypart: str | None = None) -> str:
    """Présente les disponibilités et les filtres réellement recherchés."""
    scope = []
    if filters.get("specialty"):
        scope.append(filters["specialty"])
    date_from = filters.get("date_from")
    date_to = filters.get("date_to")
    if date_from and date_to:
        scope.append(f"le {_format_date(date_from)}" if date_from == date_to else f"du {_format_date(date_from)} au {_format_date(date_to)}")
    elif date_from:
        scope.append(f"à partir du {_format_date(date_from)}")
    elif date_to:
        scope.append(f"jusqu'au {_format_date(date_to)}")
    if filters.get("doctor_id") is not None:
        scope.append(f"médecin n° {filters['doctor_id']}")
    if daypart == "morning":
        scope.append("le matin")
    elif daypart == "afternoon":
        scope.append("l'après-midi")
    qualifier = f" pour {' '.join(scope)}" if scope else ""
    if not items:
        return f"Aucun créneau libre trouvé{qualifier}."
    lines = "\n".join(
        f"- {item['start_at']} — {item['full_name']} ({item['specialty']}, créneau {item['id']})"
        for item in items
    )
    return f"Créneaux libres{qualifier} :\n{lines}"

def _last_availability_context(history: list[dict] | None) -> tuple[str, str] | None:
    """Retrouve la demande et la dernière liste de disponibilités affichée."""
    messages = history or []
    for index in range(len(messages) - 1, -1, -1):
        item = messages[index]
        if item.get("role") != "assistant":
            continue
        answer = item.get("content", "")
        if not re.match(r"\s*(?:Créneaux libres|Aucun créneau libre trouvé)", answer, re.IGNORECASE):
            continue
        question = next(
            (previous.get("content", "") for previous in reversed(messages[:index]) if previous.get("role") == "user"),
            "",
        )
        if question:
            return question, answer
    return None

def _daypart_from_text(text: str) -> str | None:
    """Reconnaît les périodes de la journée demandées."""
    normalized = _normalize_intent_text(text)
    normalized = re.sub(r"[^a-z0-9]+", " ", normalized).strip()
    if re.search(r"\bmatin\b", normalized):
        return "morning"
    if re.search(r"\bapres\s*midi\b", normalized):
        return "afternoon"
    return None

def _is_daypart_followup(text: str) -> bool:
    """Vérifie qu'un message court affine la période précédente."""
    normalized = unicodedata.normalize("NFKD", text.casefold())
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    normalized = re.sub(r"[^a-z0-9]+", " ", normalized).strip()
    return bool(re.fullmatch(r"(?:et )?(?:le |l )?(?:matin|apres midi)", normalized))

def _filter_availability_daypart(items: list[dict], daypart: str) -> list[dict]:
    """Filtre les créneaux affichés le matin ou l'après-midi."""
    filtered = []
    for item in items:
        try:
            hour = datetime.fromisoformat(item["start_at"].replace("Z", "+00:00")).hour
        except (KeyError, TypeError, ValueError):
            continue
        if (daypart == "morning" and hour < 12) or (daypart == "afternoon" and hour >= 12):
            filtered.append(item)
    return filtered

def _selection_index(text: str) -> int | None:
    """Retourne l'index d'un créneau désigné par son rang dans la liste."""
    normalized = unicodedata.normalize("NFKD", text.casefold())
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    if not re.search(r"\b(?:prend\w*|reserv\w*|book\w*)\b", normalized):
        return None
    ordinals = (
        (0, r"\b(?:premier|premiere|1er|1re|1ere|premierement)\b"),
        (1, r"\b(?:deuxieme|second|seconde|2e|2eme)\b"),
        (2, r"\b(?:troisieme|3e|3eme)\b"),
        (3, r"\b(?:quatrieme|4e|4eme)\b"),
        (4, r"\b(?:cinquieme|5e|5eme)\b"),
    )
    return next((index for index, pattern in ordinals if re.search(pattern, normalized)), None)

def _displayed_availability_slots(answer: str) -> list[dict]:
    """Extrait les identifiants et horaires des créneaux réellement affichés."""
    slots = []
    for line in answer.splitlines():
        slot_match = re.search(r"\bcréneau\s+(\d+)\b", line, re.IGNORECASE)
        moment_match = re.search(r"\b(20\d{2}-\d{2}-\d{2}T\d{2}:\d{2})", line)
        if slot_match:
            slots.append({
                "slot_id": int(slot_match.group(1)),
                "start_at": moment_match.group(1) if moment_match else None,
            })
    return slots

def _handle_contextual_slot_selection(
    user: dict, text: str, history: list[dict], answer: str, stream_final: bool
) -> dict:
    """Sélectionne un créneau affiché, puis exige le motif avant de réserver."""
    index = _selection_index(text)
    if index is None:
        return {"ok": False, "error": "Sélection de créneau non reconnue."}
    slots = _displayed_availability_slots(answer)
    if index >= len(slots):
        return _finish("La liste précédente ne contient pas ce créneau. Lequel souhaitez-vous choisir ?", stream_final)
    selected = slots[index]
    ordinal = ("premier", "deuxième", "troisième", "quatrième", "cinquième")[index]
    details = f"créneau n° {selected['slot_id']}"
    if selected["start_at"]:
        details += f", le {_format_datetime(selected['start_at'])}"
    reason = _explicit_booking_reason(text, history)
    if reason is None:
        return _finish(
            f"Le {ordinal} créneau affiché est le {details}. {_missing_booking_reason_answer()}",
            stream_final,
        )
    if "book_appointment" not in allowed_tools(user["role"]):
        return _finish("La réservation n'est pas autorisée pour votre rôle.", stream_final)
    started = time.perf_counter()
    payload = FUNCTIONS["book_appointment"](user, slot_id=selected["slot_id"], reason=reason)
    log_tool("book_appointment", int(user["id"]), bool(payload.get("ok")), (time.perf_counter() - started) * 1000)
    if not payload.get("ok"):
        return _finish(payload.get("error", "La réservation a échoué."), stream_final)
    return _finish(f"Rendez-vous réservé (ID {payload['appointment_id']}).", stream_final)

def _finish(answer: str, stream_final: bool) -> dict:
    """Retourne une réponse factuelle, en fragments si demandé."""
    if stream_final:
        words=answer.split(" ")
        return {"ok": True, "stream": iter([word + (" " if i < len(words)-1 else "") for i,word in enumerate(words)])}
    return {"ok": True, "answer": answer}


def _finish_document(result: dict, stream_final: bool) -> dict:
    """Conserve les sources structurées pour l'affichage du chat."""
    answer = result.get("answer", "Je ne sais pas d'après les documents de la clinique.")
    finished = _finish(answer, stream_final)
    finished["response_kind"] = "document"
    finished["sources"] = result.get("sources", [])
    return finished

def _has_unrouted_action_intent(text: str) -> bool:
    """Repère les demandes d'action que les routes déterministes ne traitent pas."""
    normalized = _normalize_intent_text(text)
    normalized = re.sub(r"[^a-z0-9]+", " ", normalized).strip()
    # Une question de procédure reste une question documentaire.
    if re.match(r"^(?:comment|pourquoi|que faire pour)\b", normalized):
        return False
    request = re.search(
        r"\b(?:il me faut|j ai besoin de|je cherche|je voudrais|j aimerais|je souhaite|"
        r"je veux|peux tu me trouver|pourrais tu me trouver)\b",
        normalized,
    )
    care_target = re.search(r"\b(?:rendez vous|rdv|creneau|medecin|cardiologue|specialiste)\b", normalized)
    future_time = re.search(
        r"\b(?:demain|apres demain|lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche|"
        r"semaine prochaine|semaine|mois prochain|\d{1,2}[ /-]\d{1,2})\b",
        normalized,
    )
    explicit_action = re.search(r"\b(?:reserv\w*|annul\w*|deplac\w*|report\w*|prend\w*)\b", normalized)
    return bool((request and care_target and future_time) or (explicit_action and care_target))

def _is_patient_search_request(text: str) -> bool:
    """Repère une demande de recherche de patient par un membre du secrétariat."""
    normalized = _normalize_intent_text(text)
    normalized = re.sub(r"[^a-z0-9]+", " ", normalized).strip()
    if re.match(r"^(?:comment|pourquoi|que faire pour)\b", normalized):
        return False
    search = re.search(r"\b(?:recherch\w*|cherch\w*|trouv\w*|retrouv\w*|affich\w*|montre\w*|list\w*)\b", normalized)
    target = re.search(r"\b(?:patient\w*|telephone|numero|coordonnees)\b", normalized)
    return bool(search and target)


def _is_appointment_count_request(text: str) -> bool:
    """Repère une demande de comptage des rendez-vous d'une spécialité."""
    normalized = re.sub(r"[^a-z0-9]+", " ", _normalize_intent_text(text)).strip()
    asks_count = re.search(r"\b(?:combien|nombre)\b", normalized)
    mentions_appointments = re.search(r"\b(?:rendez\s+vous|rdv)\b", normalized)
    mentions_specialty = re.search(
        r"\b(?:cardiolog\w*|generalist\w*|medecine generale)\b", normalized
    )
    asks_price = re.search(r"\b(?:cout|prix|tarif|combien coute)\b", normalized)
    return bool(asks_count and mentions_appointments and mentions_specialty and not asks_price)


def _requested_appointment_specialty(text: str) -> tuple[str, str] | None:
    """Retourne la spécialité explicitement demandée dans une question de RDV."""
    normalized = re.sub(r"[^a-z0-9]+", " ", _normalize_intent_text(text)).strip()
    if re.search(r"\bcardiolog\w*\b", normalized):
        return "cardiologie", "cardiologie"
    if re.search(r"\b(?:generalist\w*|medecine generale)\b", normalized):
        return "medecine generale", "médecine générale"
    return None


def _is_patient_appointments_by_specialty_request(text: str) -> bool:
    """Repère une question « qui sont les patients » liée à une spécialité."""
    normalized = re.sub(r"[^a-z0-9]+", " ", _normalize_intent_text(text)).strip()
    asks_who = re.search(r"\b(?:qui|quel|quels|quelle|quelles)\b", normalized)
    mentions_patients = re.search(r"\bpatients?\b", normalized)
    mentions_appointments = re.search(r"\b(?:rendez\s+vous|rdv)\b", normalized)
    return bool(
        asks_who
        and mentions_patients
        and mentions_appointments
        and _requested_appointment_specialty(text)
    )


def _is_appointment_list_request(text: str) -> bool:
    """Repère les demandes de liste sans confondre une question de procédure."""
    normalized = re.sub(r"[^a-z0-9]+", " ", _normalize_intent_text(text)).strip()
    if re.match(r"^(?:comment|pourquoi|que faire pour)\b", normalized):
        return False
    asks_to_list = re.search(
        r"\b(?:donne|donner|liste|affiche|montre|voir|vois|consulte|consulter)\b",
        normalized,
    )
    mentions_appointments = re.search(r"\b(?:rendez\s+vous|rdv)\b", normalized)
    return bool(asks_to_list and mentions_appointments)

def _is_patient_reference_followup(text: str) -> bool:
    """Repère une demande d’information liée à un pronom de patient."""
    normalized = _normalize_intent_text(text)
    normalized = re.sub(r"[^a-z0-9]+", " ", normalized).strip()
    reference = re.search(r"\b(?:lui|elle|ce patient|cette patiente|son|sa|ses)\b", normalized)
    request = re.search(
        r"\b(?:info\w*|renseignement\w*|detail\w*|telephone|numero|coordonnees|"
        r"rendez vous|rdv|dossier|compte rendu|antecedent\w*|parle\w*)\b",
        normalized,
    )
    return bool(reference and request)

def _last_patient_search_context(history: list[dict] | None) -> tuple[str | None, bool]:
    """Lit uniquement le dernier résultat de recherche patient affiché."""
    if not history or history[-1].get("role") != "assistant":
        return None, False
    content = history[-1].get("content", "")
    if content.startswith("Plusieurs patients correspondent."):
        return None, True
    match = re.match(
        r"^Patient\s*:\s*(?P<name>.+?)\s+—\s+téléphone\s+.+?\s+\(patient n°\s*\d+\)\.",
        content,
        re.IGNORECASE,
    )
    return (match.group("name"), False) if match else (None, False)

def _is_explicit_slot_booking(text: str) -> bool:
    """Repère une demande de réservation qui nomme un créneau."""
    normalized = _normalize_intent_text(text)
    if re.match(r"\s*(?:comment|pourquoi|que faire pour)\b", normalized):
        return False
    booking_verb = re.search(r"\b(?:reserv\w*|prend\w*|book\w*)\b", normalized)
    slot_number = re.search(r"\b(?:creneau|slot)\s*(?:(?:numero|id|n)\s*)?(\d+)\b", normalized)
    return bool(booking_verb and slot_number)

def _explicit_booking_reason(text: str, history: list[dict] | None = None) -> str | None:
    """Retourne un motif fourni par l'utilisateur, jamais par le modèle."""
    reason_pattern = re.compile(
        r"\b(?:pour|motif(?:\s+de)?|raison(?:\s+de)?)\s*:?\s*"
        r"(?:(?:un|une|le|la|les|des|du|de\s+la)\s+|d['’])?"
        r"(?P<reason>[^.!?;\n]+)",
        re.IGNORECASE,
    )
    candidates = [text]
    user_messages = [item.get("content", "") for item in (history or []) if item.get("role") == "user"]
    candidates.extend(reversed(user_messages))
    for candidate in candidates:
        match = reason_pattern.search(candidate)
        if not match:
            continue
        reason = match.group("reason").strip(" ,:;-")
        normalized = unicodedata.normalize("NFKD", reason.casefold())
        normalized = "".join(char for char in normalized if not unicodedata.combining(char))
        normalized = re.sub(r"[^a-z0-9]+", " ", normalized).strip()
        if not normalized or re.fullmatch(
            r"(?:rendez vous|rdv|cardiologie|cardiologue|generaliste|medecin|"
            r"demain|aujourd hui|lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche|"
            r"20\d{2} \d{2} \d{2})",
            normalized,
        ):
            continue
        return reason
    if history:
        last_assistant = next(
            (item.get("content", "") for item in reversed(history) if item.get("role") == "assistant"),
            "",
        )
        if re.search(r"\bmotif\b", last_assistant, re.IGNORECASE) and text.strip():
            return text.strip()
    return None

def _missing_booking_reason_answer() -> str:
    """Demande le motif requis avant toute réservation."""
    return "Quel motif souhaitez-vous indiquer pour ce rendez-vous ?"

def _ecg_document_sections(names: tuple[str, ...]) -> dict[str, str] | None:
    """Lit les sections ECG demandées dans le document source."""
    path = Path(__file__).resolve().parents[2] / "data" / "documents" / "preparation_ecg.md"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in lines:
        heading = re.match(r"^##\s+(.+?)\s*$", line)
        if heading:
            current = heading.group(1)
            if current in names:
                sections[current] = []
            continue
        if current in names and current in sections:
            sections[current].append(line)
    result = {name: "\n".join(sections.get(name, [])).strip() for name in names}
    if any(not value for value in result.values()):
        return None
    return result

def _run_agent_impl(
    user: dict,
    text: str,
    llm: LLMClient | None = None,
    stream_final: bool = False,
    history: list[dict] | None = None,
    context: dict | None = None,
) -> dict:
    """Exécute une conversation courte et retourne éventuelles confirmations."""
    structured_context = context is not None
    context = ensure_context(context, user)
    history = bounded_history(history)
    safety = safety_response(text, user.get("role"))
    if safety:
        return {"ok": True, "answer": safety}
    record_request = re.search(r"\b(?:résume|résumer|résumé)\b.*\bdossier(?:\s+médical)?\b.*\bpatient\s*(?:(?:numéro|n°|id)\s*)?(\d+)\b", text, re.I)
    if record_request:
        payload = FUNCTIONS["summarize_record"](user, patient_id=int(record_request.group(1)))
        update_from_tool(context, user, "summarize_record", {"patient_id": int(record_request.group(1))}, payload)
        if not payload.get("ok"):
            return _finish(payload.get("error", "Accès au dossier impossible."), stream_final)
        items = payload.get("items", [])
        answer = _format_record_summary(int(record_request.group(1)), items)
        return _finish(answer, stream_final)
    appointment = re.search(r"(?:rendez[- ]vous|rdv)\s*(?:numéro|n[°o]|id|#)?\s*(\d+)", text, re.I)
    if appointment and re.search(r"\b(annule|annuler|supprime|cancel)\b", text, re.I):
        from src.tools.appointments import request_change
        payload = request_change(user, "cancel", int(appointment.group(1)))
        update_from_tool(context, user, "cancel_appointment", {"appointment_id": int(appointment.group(1))}, payload)
        return payload
    if appointment and re.search(r"\b(déplace|déplacer|reporte|reporter)\b", text, re.I):
        slot = re.search(r"(?:créneau|slot)\s*(?:numéro|n[°o]|id|#)?\s*(\d+)", text, re.I)
        if slot:
            from src.tools.appointments import request_change
            payload = request_change(user, "reschedule", int(appointment.group(1)), int(slot.group(1)))
            update_from_tool(context, user, "reschedule_appointment", {"appointment_id": int(appointment.group(1)), "new_slot_id": int(slot.group(1))}, payload)
            return payload
    reference = resolve_simple_reference(context, text) if structured_context else None
    if reference:
        if reference["status"] == "ambiguous":
            return _finish(reference["message"], stream_final)
        item = reference["item"]
        kind = reference["kind"]
        action = reference.get("action")
        canonical = f"patient {item.get('patient_id', context.get('last_patient_id', 'inconnu'))}"
        if kind == "availability":
            canonical += f", créneau {item.get('slot_id')}"
        elif kind == "appointments":
            canonical += f", rendez-vous {item.get('appointment_id', item.get('id'))}"
        resolved_safety = safety_response(f"{text}\n{canonical}", user.get("role"))
        if resolved_safety:
            return _finish(resolved_safety, stream_final)
        if kind == "patients":
            patient_name = item.get("patient_name")
            if user.get("role") != "secretaire" or not patient_name:
                return _finish("Je ne peux pas consulter les informations de ce patient avec votre rôle.", stream_final)
            payload = FUNCTIONS["search_patients"](user, query=patient_name)
            update_from_tool(context, user, "search_patients", {"query": patient_name}, payload)
            return _finish(_format_patient_search(payload.get("items", [])) if payload.get("ok") else payload.get("error", "Recherche impossible."), stream_final)
        if kind == "patient_reference":
            patient_id = int(item["patient_id"])
            if user.get("role") == "medecin":
                payload = FUNCTIONS["summarize_record"](user, patient_id=patient_id)
                update_from_tool(context, user, "summarize_record", {"patient_id": patient_id}, payload)
                if not payload.get("ok"):
                    return _finish(payload.get("error", "Accès au dossier impossible."), stream_final)
                return _finish(_format_record_summary(patient_id, payload.get("items", [])), stream_final)
            if user.get("role") == "secretaire" and context.get("last_patient_name"):
                payload = FUNCTIONS["search_patients"](user, query=context["last_patient_name"])
                update_from_tool(context, user, "search_patients", {"query": context["last_patient_name"]}, payload)
                return _finish(_format_patient_search(payload.get("items", [])) if payload.get("ok") else payload.get("error", "Recherche impossible."), stream_final)
            return _finish("Je peux reprendre vos propres rendez-vous ; précisez la demande souhaitée.", stream_final)
        if kind == "appointments" and action in {"cancel", "reschedule"}:
            from src.tools.appointments import request_change
            appointment_id = item.get("appointment_id", item.get("id"))
            if action == "reschedule":
                return _finish("Quel créneau libre souhaitez-vous choisir pour ce déplacement ?", stream_final)
            payload = request_change(user, "cancel", int(appointment_id))
            if payload.get("ok"):
                set_pending_detail(context, item, kind, action)
            update_from_tool(context, user, "cancel_appointment", {"appointment_id": appointment_id}, payload)
            return payload
        if kind == "availability" and action == "book":
            reason = _explicit_booking_reason(text, history)
            if reason is None:
                start_at = item.get("start_at") or ""
                detail = f"le créneau n° {item.get('slot_id')}"
                if start_at:
                    detail += f" du {start_at[:10]} à {start_at[11:16]}"
                return _finish(f"Le créneau désigné est {detail}. Quel est le motif du rendez-vous ?", stream_final)
            patient_id = context.get("last_patient_id") if user.get("role") == "secretaire" else None
            if user.get("role") == "secretaire" and patient_id is None:
                return _finish("Quel patient souhaitez-vous associer à ce créneau ?", stream_final)
            payload = FUNCTIONS["book_appointment"](
                user,
                slot_id=int(item["slot_id"]),
                reason=reason,
                **({"patient_id": patient_id} if patient_id is not None else {}),
            )
            update_from_tool(context, user, "book_appointment", {"slot_id": item["slot_id"], "patient_id": patient_id}, payload)
            if not payload.get("ok"):
                return _finish(payload.get("error", "La réservation a échoué."), stream_final)
            return _finish(f"Rendez-vous réservé (ID {payload['appointment_id']}).", stream_final)
        if kind == "availability" and action == "reschedule":
            appointment = context.get("last_appointment")
            if not appointment or not appointment.get("appointment_id"):
                return _finish("Quel rendez-vous souhaitez-vous déplacer ?", stream_final)
            from src.tools.appointments import request_change
            payload = request_change(user, "reschedule", int(appointment["appointment_id"]), int(item["slot_id"]))
            if payload.get("ok"):
                set_pending_detail(context, appointment, "appointments", action, item)
            update_from_tool(
                context,
                user,
                "reschedule_appointment",
                {"appointment_id": appointment["appointment_id"], "new_slot_id": item["slot_id"]},
                payload,
            )
            return payload
        start_at = item.get("start_at") or ""
        if kind == "availability":
            detail = f"créneau n° {item.get('slot_id')}"
            if start_at:
                detail += f" — {start_at[:10]} à {start_at[11:16]}"
            return _finish(f"Le créneau désigné est {detail}.", stream_final)
        if kind == "appointments":
            detail = f"rendez-vous n° {item.get('appointment_id', item.get('id'))}"
            if start_at:
                detail += f" — {start_at[:10]} à {start_at[11:16]}"
            if item.get("patient_name"):
                detail += f" avec {item['patient_name']}"
            return _finish(f"Le rendez-vous désigné est {detail}.", stream_final)
    if structured_context and context.get("last_list", {}).get("kind") == "availability":
        daypart = _daypart_from_text(text)
        if daypart and _is_daypart_followup(text):
            filters = {
                key: value for key, value in {
                    "specialty": context.get("specialty"),
                    "date_from": context.get("date_from"),
                    "date_to": context.get("date_to"),
                }.items() if value is not None
            }
            payload = FUNCTIONS["list_availability"](user, **filters)
            update_from_tool(context, user, "list_availability", filters, payload)
            if not payload.get("ok"):
                return _finish(payload.get("error", "Impossible de lire les disponibilités."), stream_final)
            items = _filter_availability_daypart(payload.get("items", []), daypart)
            return _finish(_format_availability(items, filters, daypart=daypart), stream_final)
    if structured_context and is_free_followup(text) and resolve_document_followup(context, text) is None:
        if not history:
            return _finish("Je n’ai pas assez de contexte récent pour comprendre la suite. Pouvez-vous préciser ?", stream_final)
        llm = llm or LLMClient()
        resolved_text = _rewrite_free_followup(llm, text, history)
        if not resolved_text:
            return _finish("Je n’ai pas réussi à rattacher cette suite au contexte. Pouvez-vous préciser votre demande ?", stream_final)
        resolved_safety = safety_response(resolved_text, user.get("role"))
        if resolved_safety:
            return _finish(resolved_safety, stream_final)
        text = resolved_text
    if _is_availability_request(text):
        filters = _availability_filters_from_text(text)
        payload = FUNCTIONS["list_availability"](user, **filters)
        update_from_tool(context, user, "list_availability", filters, payload)
        if not payload.get("ok"):
            return _finish(payload.get("error", "Impossible de lire les disponibilités."), stream_final)
        daypart = _daypart_from_text(text)
        items = payload.get("items", [])
        if daypart:
            items = _filter_availability_daypart(items, daypart)
        return _finish(_format_availability(items, filters, daypart=daypart), stream_final)
    availability_context = None
    if structured_context and context.get("last_list", {}).get("kind") == "availability":
        availability_context = (context.get("specialty"), context.get("date_from"), context.get("date_to"))
    elif not structured_context:
        previous = _last_availability_context(history)
        if previous:
            filters = _availability_filters_from_text(previous[0])
            availability_context = (filters.get("specialty"), filters.get("date_from"), filters.get("date_to"))
    if availability_context:
        if not structured_context:
            selection_index = _selection_index(text)
            if selection_index is not None:
                previous = _last_availability_context(history)
                if previous:
                    return _handle_contextual_slot_selection(user, text, history or [], previous[1], stream_final)
        daypart = _daypart_from_text(text)
        if daypart and _is_daypart_followup(text):
            filters = {
                key: value for key, value in {
                    "specialty": availability_context[0],
                    "date_from": availability_context[1],
                    "date_to": availability_context[2],
                }.items() if value is not None
            }
            payload = FUNCTIONS["list_availability"](user, **filters)
            update_from_tool(context, user, "list_availability", filters, payload)
            if not payload.get("ok"):
                return _finish(payload.get("error", "Impossible de lire les disponibilités."), stream_final)
            items = _filter_availability_daypart(payload.get("items", []), daypart)
            return _finish(_format_availability(items, filters, daypart=daypart), stream_final)
    if user.get("role") == "secretaire" and not structured_context and _is_patient_reference_followup(text):
        normalized = _normalize_intent_text(text)
        if re.search(r"\b(?:dossier|medical|maladie|diagnostic|traitement|compte rendu|antecedent\w*)\b", normalized):
            return _finish("L’accès aux dossiers médicaux et aux comptes rendus est réservé aux médecins.", stream_final)
        patient_name, ambiguous = _last_patient_search_context(history)
        if ambiguous:
            return _finish("Les derniers résultats contiennent plusieurs patients. Précisez son nom ou relancez la recherche avec son téléphone.", stream_final)
        if not patient_name:
            return _finish("Je n’ai pas de patient unique dans les derniers résultats. Recherchez son nom ou son téléphone.", stream_final)
        payload = FUNCTIONS["search_patients"](user, query=patient_name)
        if not payload.get("ok"):
            return _finish(payload.get("error", "Impossible de retrouver ce patient."), stream_final)
        return _finish(_format_patient_search(payload.get("items", [])), stream_final)
    if user.get("role") == "secretaire" and _is_patient_appointments_by_specialty_request(text):
        payload = FUNCTIONS["list_appointments"](user)
        update_from_tool(context, user, "list_appointments", {}, payload)
        if not payload.get("ok"):
            return _finish(payload.get("error", "Impossible de lire les rendez-vous."), stream_final)
        specialty = _requested_appointment_specialty(text)
        assert specialty is not None
        specialty_key, specialty_label = specialty
        patients = []
        seen_patient_ids = set()
        for item in payload.get("items", []):
            if (
                item.get("status") != "active"
                or _normalize_intent_text(item.get("specialty", "")) != specialty_key
                or item.get("patient_id") in seen_patient_ids
            ):
                continue
            seen_patient_ids.add(item.get("patient_id"))
            details = item.get("full_name", "Patient")
            if item.get("start_at"):
                details += f" — {_format_datetime(item['start_at'])}"
            if item.get("doctor_name"):
                details += f" — {item['doctor_name']}"
            patients.append(details)
        if not patients:
            answer = f"Aucun patient n’a de rendez-vous actif en {specialty_label}."
        else:
            answer = f"Patients ayant un rendez-vous actif en {specialty_label} :\n" + "\n".join(
                f"- {patient}" for patient in patients
            )
        return _finish(answer, stream_final)

    if user.get("role") == "secretaire" and _is_appointment_count_request(text):
        payload = FUNCTIONS["list_appointments"](user)
        update_from_tool(context, user, "list_appointments", {}, payload)
        if not payload.get("ok"):
            return _finish(payload.get("error", "Impossible de lire les rendez-vous."), stream_final)
        normalized = _normalize_intent_text(text)
        if "cardiolog" in normalized:
            specialty = "cardiologie"
            subject = "Le cardiologue"
        else:
            specialty = "medecine generale"
            subject = "Le médecin généraliste"
        items = [
            item for item in payload.get("items", [])
            if item.get("status") == "active"
            and _normalize_intent_text(item.get("specialty", "")) == specialty
        ]
        if not items:
            answer = f"{subject} n’a aucun rendez-vous actif."
        else:
            answer = f"{subject} a {len(items)} rendez-vous actifs."
        return _finish(answer, stream_final)

    if _is_appointment_list_request(text):
        payload = FUNCTIONS["list_appointments"](user)
        update_from_tool(context, user, "list_appointments", {}, payload)
        if not payload.get("ok"):
            return _finish(payload.get("error", "Impossible de lire les rendez-vous."), stream_final)
        items=payload.get("items", [])
        answer = _format_appointments(user, items)
        return _finish(answer, stream_final)
    acronym_request = re.search(
        r"\b(?:que\s+(?:veut\s+dire|signifie)|(?:ça|ca)\s+veut\s+dire\s+quoi|what\s+does)\s+(?:un\s+)?(?:ecg|électrocardiogramme)\b|\b(?:ecg|électrocardiogramme)\s+(?:meaning|signifie)\b",
        text,
        re.I,
    )
    if acronym_request:
        sections = _ecg_document_sections(("Définition",))
        if sections is None:
            return _finish("Je ne sais pas d'après les documents de la clinique.", stream_final)
        answer = f"{sections['Définition']} [preparation_ecg.md, Définition]"
        return _finish(answer, stream_final)
    if re.search(r"\b(?:ecg|électrocardiogramme)\b", text, re.I) and re.search(r"\b(?:prépar|avant|jour|examen)\w*\b", text, re.I):
        sections = _ecg_document_sections(("Le jour du rendez-vous", "Accueil"))
        if sections is None:
            return _finish("Je ne sais pas d'après les documents de la clinique.", stream_final)
        answer = (
            f"{sections['Le jour du rendez-vous']} [preparation_ecg.md, Le jour du rendez-vous] "
            f"{sections['Accueil']} [preparation_ecg.md, Accueil]"
        )
        return _finish(answer, stream_final)
    help_request = re.search(
        r"\b(?:quels?|quelles?)\b.{0,40}\b(?:questions?|qustions?)\b|"
        r"\b(?:que|quoi)\b.{0,35}\b(?:peux|peut|puis-je|pouvons-nous)\b.{0,25}\b(?:demander|poser|faire)\b|"
        r"\b(?:aide-moi|aidez-moi|que sais-tu faire)\b",
        text,
        re.I,
    )
    if help_request:
        role = user.get("role")
        if role == "medecin":
            answer = (
                "Dans l’espace médecin, vous pouvez demander :\n"
                "- « Montre mes rendez-vous » pour consulter votre agenda.\n"
                "- « Quels créneaux sont disponibles ? » pour consulter les disponibilités.\n"
                "- « Résume le dossier médical du patient 1 » pour consulter un dossier autorisé.\n"
                "- Poser une question sur les documents de la clinique.\n"
                "Pour dicter un compte rendu, utilisez la page « Compte rendu dicté »."
            )
        elif role == "secretaire":
            answer = (
                "Dans l’espace secrétaire, vous pouvez consulter les documents de la clinique et les disponibilités, "
                "voir les rendez-vous, et gérer un rendez-vous pour un patient."
            )
        else:
            answer = (
                "Vous pouvez poser des questions sur les documents de la clinique, consulter les disponibilités "
                "et voir ou gérer vos propres rendez-vous."
            )
        return _finish(answer, stream_final)
    how_to_question = re.match(r"\s*(?:comment|pourquoi|que faire pour)\b", text, re.I)
    action_request = not how_to_question and bool(re.search(r"\b(réserve|réserver|prendre un rendez-vous|annule mon rendez-vous|annuler mon rendez-vous|déplace mon rendez-vous|déplacer mon rendez-vous|disponibilités|liste mes rendez-vous|voir mes rendez-vous|affiche mes rendez-vous|résume le dossier|résumer le dossier)\b|\bquels?.{0,20}créneaux?.{0,15}(?:disponibles|libres)\b|\bcréneaux?.{0,15}(?:disponibles|libres)\b|\b(?:je veux|je voudrais|je souhaite).{0,35}\b(?:rendez-vous|rdv|créneau)\b", text, re.I))
    action_request = action_request or _has_unrouted_action_intent(text)
    if user.get("role") == "secretaire":
        action_request = action_request or _is_patient_search_request(text)
    greeting = re.fullmatch(r"\s*(?:bonjour|salut|bonsoir|merci|au revoir)[!.\s]*", text, re.I)
    if greeting:
        normalized = text.strip().lower().rstrip("!.")
        answer = {
            "bonjour": "Bonjour, je peux vous aider avec les documents de la clinique ou vos rendez-vous.",
            "salut": "Bonjour, je peux vous aider avec les documents de la clinique ou vos rendez-vous.",
            "bonsoir": "Bonsoir, je peux vous aider avec les documents de la clinique ou vos rendez-vous.",
            "merci": "Avec plaisir.",
            "au revoir": "Au revoir.",
        }[normalized]
        return _finish(answer, stream_final)
    if not action_request and not greeting:
        document_query = resolve_document_followup(context, text) if structured_context else None
        document_query = document_query or text
        resolved_safety = safety_response(document_query, user.get("role"))
        if resolved_safety:
            return _finish(resolved_safety, stream_final)
        document_result = FUNCTIONS["search_documents"](user, query=document_query)
        update_from_tool(
            context,
            user,
            "search_documents",
            {"query": document_query},
            document_result,
        )
        if document_result.get("ok"):
            return _finish_document(document_result, stream_final)
    llm = llm or LLMClient()
    messages = [{"role":item["role"],"content":item["content"]} for item in (history or []) if item.get("role") in {"user","assistant"}]
    messages.append({"role":"user","content":text})
    for _ in range(5):
        try:
            result = llm.chat(messages, tools_for(user))
        except Exception as exc:
            return {"ok":False,"error":f"Service LLM indisponible : {type(exc).__name__}"}
        try:
            message = result["message"]
            calls = message.get("tool_calls") or []
            if _is_explicit_slot_booking(text) and _explicit_booking_reason(text, history) is None:
                return _finish(_missing_booking_reason_answer(), stream_final)
            if not calls:
                if stream_final and hasattr(llm, "stream"):
                    return {"ok": True, "stream": llm.stream(messages)}
                return {"ok": True,"answer":message.get("content","")}
            messages.append(message)
            for call in calls:
                fn = call["function"]; name=fn["name"]; args=fn.get("arguments",{})
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except json.JSONDecodeError:
                        return _finish("Arguments d'outil invalides : JSON illisible.", stream_final)
                if not isinstance(args, dict):
                    return _finish("Arguments d'outil invalides : un objet est attendu.", stream_final)
                if name == "book_appointment":
                    user_reason = _explicit_booking_reason(text, history)
                    if user_reason is None:
                        return _finish(_missing_booking_reason_answer(), stream_final)
                    args["reason"] = user_reason
                if name == "list_availability":
                    args = _availability_filters_from_text(text)
                tool_start=time.perf_counter()
                if name not in allowed_tools(user["role"]):
                    payload={"ok":False,"error":"Outil non autorisé"}
                else:
                    try:
                        if name in {"cancel_appointment","reschedule_appointment"}:
                            tool_args = {"action": "cancel" if name.startswith("cancel") else "reschedule", **args}
                            inspect.signature(FUNCTIONS[name]).bind(user, **tool_args)
                            payload=FUNCTIONS[name](user, **tool_args)
                        else:
                            inspect.signature(FUNCTIONS[name]).bind(user, **args)
                            payload=FUNCTIONS[name](user, **args)
                    except (TypeError, ValueError, json.JSONDecodeError):
                        payload={"ok":False,"error":"Arguments d'outil invalides"}
                    except Exception:
                        payload={"ok":False,"error":"L'outil n'a pas pu traiter la demande"}
                update_from_tool(context, user, name, args, payload)
                elapsed=(time.perf_counter()-tool_start)*1000
                log_tool(name, int(user["id"]), bool(payload.get("ok")), elapsed)
                messages.append({"role":"tool","tool_name":name,"content":wrap_untrusted("resultat_outil",json.dumps(payload,ensure_ascii=False))})
                if not payload.get("ok"):
                    return _finish(payload.get("error", "L'outil a échoué."), stream_final)
                if payload.get("pending"):
                    return {"ok":True,"pending":payload["pending"]}
                if name == "list_availability":
                    items=payload.get("items", [])
                    return _finish(_format_availability(items, args), stream_final)
                if name == "list_appointments":
                    items=payload.get("items", [])
                    answer = _format_appointments(user, items)
                    return _finish(answer, stream_final)
                if name == "summarize_record":
                    items = payload.get("items", [])
                    answer = _format_record_summary(int(args.get("patient_id", 0)), items)
                    return _finish(answer, stream_final)
                if name == "book_appointment":
                    return _finish(f"Rendez-vous réservé (ID {payload['appointment_id']}).", stream_final)
                if name == "search_documents":
                    return _finish_document(payload, stream_final)
                if name == "search_patients":
                    return _finish(_format_patient_search(payload.get("items", [])), stream_final)
            # confirmations returned directly; only the UI can execute them.
            pending = [json.loads(m["content"].split("\n",1)[1].rsplit("\n<",1)[0]) for m in messages if m.get("role")=="tool" and '"pending"' in m.get("content","")]
            if pending: return {"ok":True,"pending":pending[-1]["pending"]}
        except (KeyError, TypeError, AttributeError) as exc:
            return {"ok":False,"error":f"Réponse LLM invalide : {type(exc).__name__}"}
    return {"ok":False,"error":"Limite de cinq appels d'outils atteinte"}


def run_agent(
    user: dict,
    text: str,
    llm: LLMClient | None = None,
    stream_final: bool = False,
    history: list[dict] | None = None,
    context: dict | None = None,
) -> dict:
    """Trace chaque requête puis exécute la boucle de l'agent."""
    started = time.perf_counter()
    with start_run("agent-request"):
        result = None
        try:
            result = _run_agent_impl(
                user,
                text,
                llm=llm,
                stream_final=stream_final,
                history=history,
                context=context,
            )
            return result
        finally:
            answer = result.get("answer", "") if result else ""
            response_type = "stream" if result and result.get("stream") else "pending" if result and result.get("pending") else "answer" if answer else "error"
            log_request(
                str(user.get("role", "unknown")),
                len(text),
                len(answer),
                bool(result and result.get("ok")),
                (time.perf_counter() - started) * 1000,
                response_type,
            )
