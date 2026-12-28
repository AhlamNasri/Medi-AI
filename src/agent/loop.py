"""Boucle manuelle de tool calling avec contrôles de sécurité."""
import json
import re
import sqlite3
import time
import unicodedata
from datetime import date, datetime, timedelta
from typing import Any

from pydantic import ValidationError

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
from src.obs.tracing import log_event, log_tool, request_trace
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
SOCIAL_ONLY = re.compile(
    r"\s*(?:bonjour|bonsoir|salut|coucou|hey|hi|hello|merci(?: beaucoup)?|au revoir|"
    r"bonne journée|bonne soirée|ça va|comment allez-vous)[.!?\s]*\s*",
    re.I,
)
SOURCE_CITATION = re.compile(r"\[[^\[\],]+,\s*[^\[\]]+\]")
EXPLICIT_APPOINTMENT_ID = re.compile(
    r"\b(?:rendez[- ]vous|rdv)\s+"
    r"(?:(?:numéro|n[°o]|id|#)\s*)?(\d+)(?!\s*(?:er|ère|re)\b)",
    re.I,
)


def _normalize_intent_text(text: str) -> str:
    """Normalise accents et variantes courantes du français et de la darija."""
    normalized = unicodedata.normalize("NFKD", text.casefold())
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    aliases = {
        "bghit": "je veux", "bghina": "je veux", "ve": "veux", "nhar": "jour",
        "ltnin": "lundi", "tlata": "mardi", "larbaa": "mercredi", "lkhmis": "jeudi",
        "jma3a": "vendredi", "sebt": "samedi", "l7ed": "dimanche", "ghdda": "demain",
        "ghda": "demain", "sba7": "matin", "l3chiya": "apres midi",
        "nbdl": "deplacer", "horraire": "horaire", "horraires": "horaires",
    }
    for source, target in aliases.items():
        normalized = re.sub(rf"\b{re.escape(source)}\b", target, normalized)
    return normalized


def _availability_filters_from_text(text: str, today: date | None = None) -> dict:
    """Construit les filtres de disponibilité à partir des mots de l'utilisateur."""
    current_day = today or date.today()
    plain = re.sub(r"[^a-z0-9]+", " ", _normalize_intent_text(text)).strip()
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
        numeric = re.search(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](20\d{2})\b", text)
        if numeric:
            day, month, year = (int(value) for value in numeric.groups())
            try:
                requested_date = date(year, month, day)
            except ValueError:
                requested_date = f"{year:04d}-{month:02d}-{day:02d}"
        elif re.search(r"\bsemaine prochaine\b", plain):
            monday = current_day + timedelta(days=7 - current_day.weekday())
            requested_range = (monday, monday + timedelta(days=6))
        elif re.search(r"\bapres demain\b", plain):
            requested_date = current_day + timedelta(days=2)
        elif re.search(r"\bdemain\b", plain):
            requested_date = current_day + timedelta(days=1)
        elif re.search(r"\baujourd hui\b", plain):
            requested_date = current_day
        else:
            weekdays = {name: index for index, name in enumerate(("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"))}
            match = re.search(r"\b(lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)\b", plain)
            if match:
                delta = (weekdays[match.group(1)] - current_day.weekday()) % 7 or 7
                requested_date = current_day + timedelta(days=delta)
    if requested_date is not None:
        value = requested_date.isoformat() if isinstance(requested_date, date) else requested_date
        filters.update(date_from=value, date_to=value)
    elif requested_range is not None:
        filters.update(date_from=requested_range[0].isoformat(), date_to=requested_range[1].isoformat())
    doctor = re.search(r"\b(?:medecin|docteur)\s+(?:(?:numero|id|n)\s*)?(\d+)\b", plain)
    if doctor:
        filters["doctor_id"] = int(doctor.group(1))
    return filters


def _is_explicit_slot_booking(text: str) -> bool:
    """Repère une réservation avec identifiant de créneau explicite."""
    normalized = _normalize_intent_text(text)
    return bool(
        re.search(r"\b(?:reserv\w*|prend\w*|book\w*)\b", normalized)
        and re.search(r"\b(?:creneau|slot)\s*(?:(?:numero|id|n)\s*)?\d+\b", normalized)
    )


def _is_availability_request(text: str) -> bool:
    """Repère les demandes directes de créneaux, sans router les questions de procédure."""
    plain = re.sub(r"[^a-z0-9]+", " ", _normalize_intent_text(text)).strip()
    if re.match(r"^(?:comment|pourquoi|que faire pour)\b", plain) or _is_explicit_slot_booking(text):
        return False
    if re.search(r"\b(?:disponibilit\w*|creneaux?.{0,60}\b(?:libres?|disponibles?))\b", plain):
        return True
    provider = re.search(r"\b(?:cardiolog\w*|generalist\w*|medecin\w*|docteur\w*|specialist\w*)\b", plain)
    temporal = re.search(r"\b(?:demain|apres demain|aujourd hui|lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche|semaine prochaine|20\d{2} \d{2} \d{2}|\d{1,2} \d{1,2} 20\d{2}|matin|apres midi)\b", plain)
    request = re.search(r"\b(?:je cherche|il me faut|j ai besoin|je veux|je voudrais|je souhaite|j aimerais|trouve moi|trouvez moi)\b", plain)
    slot_question = re.search(r"\b(?:quel|quels|quelle|quelles)\b.*\bcreneaux?\b", plain)
    provider_topic = bool(provider and re.match(r"^(?:cardiolog\w*|generalist\w*|medecine generale|medecin\w*|docteur\w*|specialist\w*)\b", plain))
    return bool(provider and temporal and (request or slot_question or provider_topic))


def _format_date(value: str) -> str:
    """Formate une date ISO en français sans dépendre de la locale système."""
    try:
        parsed = date.fromisoformat(value)
    except (TypeError, ValueError):
        return str(value)
    months = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre")
    return f"{parsed.day} {months[parsed.month - 1]} {parsed.year}"


def _format_datetime(value: str) -> str:
    """Formate un rendez-vous ISO en français."""
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return str(value)
    return f"{_format_date(parsed.date().isoformat())} à {parsed:%H h %M}"

def _finish(answer: str, stream_final: bool) -> dict:
    """Retourne une réponse prête pour l'affichage."""
    return {"ok": True, "answer": answer}


def _format_appointments(user: dict, items: list[dict]) -> str:
    """Présente les rendez-vous selon le rôle connecté."""
    if not items:
        return "Aucun rendez-vous trouvé."
    role = user.get("role")

    _MOIS = {
        1: "janvier", 2: "février", 3: "mars", 4: "avril", 5: "mai", 6: "juin",
        7: "juillet", 8: "août", 9: "septembre", 10: "octobre", 11: "novembre", 12: "décembre",
    }

    def _fmt_patient(item: dict) -> str:
        try:
            parsed = datetime.fromisoformat(item["start_at"].replace("Z", "+00:00"))
            jour = parsed.day
            mois = _MOIS[parsed.month]
            heure = f"{parsed.hour:02d}:{parsed.minute:02d}"
        except (TypeError, ValueError, KeyError):
            jour, mois, heure = "", "", ""
        status = item.get("status", "active")
        status_mot = "confirmé" if status == "active" else "annulé" if status == "cancelled" else status
        annule_phrase = " Ce rendez-vous a été annulé." if status == "cancelled" else ""
        doctor = item.get("doctor_name", "inconnu")
        # Évite le doublon "docteur Dr X" quand le nom contient déjà "Dr "
        if doctor.startswith("Dr "):
            doctor_label = doctor
        else:
            doctor_label = f"docteur {doctor}"
        return (
            f"Rendez-vous numéro {item['id']}, le {jour} {mois} à {heure}, "
            f"avec le {doctor_label} en {item.get('specialty', '—')}. "
            f"Le motif est {item.get('reason', 'non précisé')}.{annule_phrase}"
        )

    if role == "patient":
        lines = [_fmt_patient(item) for item in items]
        return "Voici vos rendez-vous :\n\n" + "\n".join(lines)

    heading = "Votre agenda :" if role == "medecin" else "Rendez-vous de la clinique :"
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


def _is_booking_start(text: str) -> bool:
    """Repère une demande de démarrage de réservation (ex: \"Prendre rendez-vous\")."""
    normalized = re.sub(r"[^a-z0-9]+", " ", _normalize_intent_text(text)).strip()
    return bool(
        re.search(r"\b(?:prendre|reserv|book)\b", normalized)
        and re.search(r"\b(?:rendez[- ]vous|rdv)\b", normalized)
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


def _format_patient_search(items: list[dict], role: str) -> str:
    """Présente les patients sans exposer les champs hors du rôle connecté."""
    if not items:
        return "Aucun patient correspondant trouvé."
    if role == "medecin":
        if len(items) > 1:
            lines = [f"- {item['full_name']} (patient n° {item['id']})" for item in items]
            return "Plusieurs patients correspondent. Lequel souhaitez-vous sélectionner ?\n" + "\n".join(lines)
        patient = items[0]
        return f"Patient trouvé : {patient['full_name']} (patient n° {patient['id']})."
    if len(items) > 1:
        lines = [
            f"- {item['full_name']} — téléphone {item['phone']} (patient n° {item['patient_id']})"
            for item in items
        ]
        return "Plusieurs patients correspondent. Lequel souhaitez-vous sélectionner ?\n" + "\n".join(lines)
    patient = items[0]
    lines = [
        f"Patient : {patient['full_name']} — téléphone {patient['phone']} "
        f"(patient n° {patient['patient_id']})."
    ]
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


def _is_doctor_patient_list_request(text: str) -> bool:
    """Repère une demande claire des patients visibles dans l'agenda médecin."""
    plain = re.sub(r"[^a-z0-9]+", " ", _normalize_intent_text(text)).strip()
    return bool(
        re.match(r"^(?:quels? sont|qui sont|liste|montre|affiche)\b", plain)
        and re.search(r"\bmes patients\b", plain)
    )


def _is_doctor_agenda_request(text: str) -> bool:
    """Repère une demande de consultation de l'agenda du médecin."""
    plain = re.sub(r"[^a-z0-9]+", " ", _normalize_intent_text(text)).strip()
    return bool(
        re.match(r"^(?:montre|affiche|liste|quels? sont)", plain)
        and re.search(r"\b(?:mes rendez vous|mon agenda|mes consultations)\b", plain)
    )


def _explicit_record_patient_id(text: str) -> int | None:
    """Extrait l'identifiant d'un patient demandé explicitement par un médecin."""
    plain = re.sub(r"[^a-z0-9]+", " ", _normalize_intent_text(text)).strip()
    match = re.search(
        r"\b(?:dossier|resume|resumer)\b.*\bpatient\s+(?:numero\s+|n\s*)?(\d+)\b",
        plain,
    )
    return int(match.group(1)) if match else None


def _explicit_patient_search_query(text: str) -> str | None:
    """Extrait le nom ou l'identifiant d'une recherche patient explicite."""
    plain = re.sub(r"[^a-z0-9]+", " ", _normalize_intent_text(text)).strip()
    match = re.match(
        r"^(?:recherche|cherche|trouve|retrouve)\s+(?:le\s+)?patient(?:e)?\s+(?:numero\s+|n\s+)?(.+)$",
        plain,
    )
    return match.group(1).strip() if match else None


def _format_doctor_patient_list(appointments: list[dict]) -> str:
    """Liste les patients ayant un rendez-vous actif dans l'agenda du médecin."""
    patients = {
        int(item["patient_id"]): item["full_name"]
        for item in appointments
        if item.get("status") == "active" and item.get("patient_id") and item.get("full_name")
    }
    if not patients:
        return "Aucun patient n'a de rendez-vous actif dans votre agenda."
    lines = [f"- {name} (patient n° {patient_id})" for patient_id, name in sorted(patients.items(), key=lambda pair: pair[1].casefold())]
    return "Patients ayant un rendez-vous actif dans votre agenda :\n" + "\n".join(lines)


def _format_record_entry(item: dict) -> list[str]:
    """Formate une note ou un compte rendu sans ajouter de faits cliniques."""
    date_label = _format_date(item["date"])
    content = str(item.get("content", ""))
    report_prefix = "Compte rendu — Motif : "
    exams_marker = "; Examens : "
    if item.get("kind") != "compte_rendu" or not content.startswith(report_prefix):
        return [f"- {date_label} : {content}"]

    try:
        motif, exam_payload = content[len(report_prefix):].split(exams_marker, 1)
        exam_payload = exam_payload.lstrip()
        exams, consumed = json.JSONDecoder().raw_decode(exam_payload)
        suffix = exam_payload[consumed:]
        follow_up_marker = "; Suivi : "
        if not suffix.startswith(follow_up_marker):
            return [f"- {date_label} : {content}"]
        follow_up = suffix[len(follow_up_marker):].strip()
        if not isinstance(exams, list):
            return [f"- {date_label} : {content}"]
    except (ValueError, TypeError, json.JSONDecodeError):
        return [f"- {date_label} : {content}"]

    lines = [f"- {date_label} — Compte rendu", f"  - Motif : {motif.strip()}"]
    if exams:
        lines.append("  - Examens :")
        for exam in exams:
            if not isinstance(exam, dict):
                continue
            name = str(exam.get("nom") or "Examen")
            result = exam.get("resultat")
            detail = f" : {result}" if result else ""
            lines.append(f"    - {name}{detail}")
    else:
        lines.append("  - Examens : aucun renseigné")
    lines.append(f"  - Suivi : {follow_up or 'non renseigné'}")
    return lines


def _format_record_summary(patient_id: int, items: list[dict]) -> str:
    """Présente les notes et comptes rendus dans un format lisible."""
    if not items:
        return "Aucune note trouvée dans ce dossier."
    entries = [line for item in items for line in _format_record_entry(item)]
    note_count = sum(item.get("kind", "note") == "note" for item in items)
    report_count = len(items) - note_count
    counts = f"{note_count} note{'s' if note_count != 1 else ''}"
    if report_count:
        counts += f" et {report_count} compte rendu{'s' if report_count != 1 else ''}"
    return (
        f"Synthèse du dossier fictif patient {patient_id} ({counts}) "
        "— détails du plus récent au plus ancien :\n"
        + "\n".join(entries)
    )


def _format_doctor_agenda(items: list[dict]) -> str:
    """Présente les rendez-vous actifs à venir du médecin."""
    now = datetime.now()
    upcoming = []
    for item in items:
        if item.get("status") != "active":
            continue
        try:
            if datetime.fromisoformat(item["start_at"].replace("Z", "+00:00")).replace(tzinfo=None) <= now:
                continue
        except (KeyError, TypeError, ValueError):
            continue
        upcoming.append(item)
    if not upcoming:
        return "Vous n’avez aucun rendez-vous actif à venir."
    lines = ["Vos prochains rendez-vous :"]
    for item in upcoming:
        lines.append(
            f"- {_format_datetime(item['start_at'])} — {item.get('full_name', 'Patient')} "
            f"({item.get('reason') or 'motif non précisé'}), RDV n° {item['id']}"
        )
    return "\n".join(lines)


def _rewrite_free_followup(llm, text: str, history: list[dict]) -> str | None:
    """Réécrit une suite courte sans ajouter de faits absents de l'historique."""
    if not history:
        return None
    conversation = [*history, {"role": "user", "content": text}]
    source = "\n".join(item.get("content", "") for item in conversation)
    data = json.dumps(conversation, ensure_ascii=False)
    prompt = (
        "Réécris le dernier message comme une question autonome, en t'appuyant seulement sur la conversation. "
        "N'ajoute aucun nom, date, spécialité, motif, identifiant ou fait absent. "
        "Ne réponds pas. Retourne uniquement la question réécrite.\n"
        f"{wrap_untrusted('historique_conversation', data)}"
    )
    try:
        result = llm.chat([{"role": "user", "content": prompt}], tools=[])
        candidate = result.get("message", {}).get("content", "").strip().strip('"“”')
    except Exception:
        return None
    if not candidate or len(candidate) > 300 or "?" not in candidate:
        return None
    return candidate if rewrite_uses_only_conversation_facts(candidate, source) else None


def _is_patient_reference_followup(text: str) -> bool:
    """Repère une demande de suivi qui désigne un patient par pronom."""
    normalized = _normalize_intent_text(text)
    normalized = re.sub(r"[^a-z0-9]+", " ", normalized).strip()
    return bool(
        re.search(r"\b(?:lui|elle|ce patient|cette patiente|son|sa|ses)\b", normalized)
        and re.search(r"\b(?:info\w*|renseignement\w*|detail\w*|telephone|numero|coordonnees|rendez vous|rdv|dossier|compte rendu|antecedent\w*|parle\w*)\b", normalized)
    )


def _last_patient_search_context(history: list[dict] | None) -> tuple[str | None, bool]:
    """Extrait seulement le dernier résultat de recherche affiché au secrétariat."""
    if not history or history[-1].get("role") != "assistant":
        return None, False
    content = history[-1].get("content", "")
    if content.startswith("Plusieurs patients correspondent."):
        return None, True
    match = re.match(r"^Patient\s*:\s*(?P<name>.+?)\s+— téléphone .+?\s+\(patient n°\s*\d+\)\.", content, re.I)
    return (match.group("name"), False) if match else (None, False)


def _format_availability(items: list[dict], filters: dict, daypart: str | None = None) -> str:
    """Présente les créneaux et les filtres réellement appliqués."""
    scope = []
    if filters.get("specialty"):
        scope.append(filters["specialty"])
    start, end = filters.get("date_from"), filters.get("date_to")
    if start and end:
        scope.append(f"le {_format_date(start)}" if start == end else f"du {_format_date(start)} au {_format_date(end)}")
    if filters.get("doctor_id") is not None:
        scope.append(f"médecin n° {filters['doctor_id']}")
    if daypart == "morning":
        scope.append("le matin")
    elif daypart == "afternoon":
        scope.append("l'après-midi")
    qualifier = f" pour {' '.join(scope)}" if scope else ""
    if not items:
        return f"Aucun créneau libre trouvé{qualifier}."
    lines = "\n".join(f"- {item['start_at']} — {item['full_name']} ({item['specialty']}, créneau {item['id']})" for item in items)
    return f"Créneaux libres{qualifier} :\n{lines}"


def _last_availability_context(history: list[dict] | None) -> tuple[str, str] | None:
    """Retrouve la dernière liste de disponibilités affichée et sa question."""
    messages = history or []
    for index in range(len(messages) - 1, -1, -1):
        item = messages[index]
        answer = item.get("content", "")
        if item.get("role") != "assistant" or not re.match(r"\s*(?:Créneaux libres|Aucun créneau libre trouvé)", answer, re.I):
            continue
        question = next((previous.get("content", "") for previous in reversed(messages[:index]) if previous.get("role") == "user"), "")
        if question:
            return question, answer
    return None


def _daypart_from_text(text: str) -> str | None:
    """Reconnaît le matin et l'après-midi."""
    plain = re.sub(r"[^a-z0-9]+", " ", _normalize_intent_text(text)).strip()
    if re.search(r"\bmatin\b", plain):
        return "morning"
    if re.search(r"\bapres midi\b", plain):
        return "afternoon"
    return None


def _is_daypart_followup(text: str) -> bool:
    """Vérifie qu'un message court affine la période précédente."""
    plain = re.sub(r"[^a-z0-9]+", " ", _normalize_intent_text(text)).strip()
    return bool(re.fullmatch(r"(?:et )?(?:le |l )?(?:matin|apres midi)", plain))


def _filter_availability_daypart(items: list[dict], daypart: str) -> list[dict]:
    """Filtre les créneaux affichés selon l'heure de la journée."""
    filtered = []
    for item in items:
        try:
            hour = datetime.fromisoformat(item["start_at"].replace("Z", "+00:00")).hour
        except (KeyError, TypeError, ValueError):
            continue
        if (daypart == "morning" and hour < 12) or (daypart == "afternoon" and hour >= 12):
            filtered.append(item)
    return filtered


def _displayed_availability_slots(answer: str) -> list[dict]:
    """Extrait uniquement les créneaux que l'utilisateur a vus."""
    slots = []
    for line in answer.splitlines():
        slot = re.search(r"\bcréneau\s+(\d+)\b", line, re.I)
        moment = re.search(r"\b(20\d{2}-\d{2}-\d{2}T\d{2}:\d{2})", line)
        if slot:
            slots.append({"slot_id": int(slot.group(1)), "start_at": moment.group(1) if moment else None})
    return slots


def _selection_index(text: str) -> int | None:
    """Retourne le rang du créneau demandé dans une liste précédente."""
    plain = _normalize_intent_text(text)
    if not re.search(r"\b(?:prend\w*|reserv\w*|book\w*)\b", plain):
        return None
    ordinals = ((0, r"\b(?:premier|premiere|1er|1re|1ere)\b"), (1, r"\b(?:deuxieme|second|seconde|2e|2eme)\b"), (2, r"\b(?:troisieme|3e|3eme)\b"), (3, r"\b(?:quatrieme|4e|4eme)\b"), (4, r"\b(?:cinquieme|5e|5eme)\b"))
    return next((index for index, pattern in ordinals if re.search(pattern, plain)), None)


def _explicit_booking_reason(text: str, history: list[dict] | None = None) -> str | None:
    """Retourne un motif fourni par l'utilisateur, jamais par le modèle."""
    pattern = re.compile(r"\b(?:pour|motif(?:\s+de)?|raison(?:\s+de)?)\s*:?\s*(?:(?:un|une|le|la|les|des|du|de\s+la)\s+|d['’])?(?P<reason>[^.!?;\n]+)", re.I)
    candidates = [text, *(item.get("content", "") for item in reversed(history or []) if item.get("role") == "user")]
    for candidate in candidates:
        match = pattern.search(candidate)
        if not match:
            continue
        reason = match.group("reason").strip(" ,:;-")
        normalized = re.sub(r"[^a-z0-9]+", " ", _normalize_intent_text(reason)).strip()
        if normalized and not re.fullmatch(r"(?:rendez vous|rdv|cardiologie|cardiologue|generaliste|medecin|demain|aujourd hui|lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)", normalized):
            return reason
    if history and re.search(r"\bmotif\b", next((item.get("content", "") for item in reversed(history) if item.get("role") == "assistant"), ""), re.I) and text.strip():
        return text.strip()
    return None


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

    if name == "book_appointment":
        reason = _explicit_booking_reason(current_text)
        from src.tools.appointments import BookArgs

        candidate = dict(arguments)
        candidate["reason"] = reason or candidate.get("reason") or "motif à préciser"
        try:
            BookArgs.model_validate(candidate)
        except ValidationError as exc:
            return {"ok": False, "error": f"Arguments invalides pour cet outil : {exc}"}
        if reason is None:
            return {"ok": False, "error": "Quel motif souhaitez-vous indiquer pour ce rendez-vous ?"}
        arguments["reason"] = reason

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


def _run_agent(
    user: dict,
    text: str,
    llm: LLMClient | None = None,
    stream_final: bool = False,
    history: list[dict] | None = None,
    context: dict | None = None,
) -> dict:
    """Laisse le modèle choisir les outils et poursuit jusqu'à la réponse finale."""
    structured_context = context is not None
    context = ensure_context(context, user)
    history = bounded_history(history)
    document_followup = resolve_document_followup(context, text)
    if document_followup:
        text = document_followup
    if user.get("role") != "medecin" and RECORD_REQUEST.search(text):
        _audit_denied_record_request(user, text)
    safety = safety_response(text, user.get("role"))
    if safety:
        return {"ok": True, "answer": safety}

    # Détection directe d'annulation par numéro explicite (ex: "annule le rdv n°12" ou "annuler le rendez vous 3")
    # Placée avant resolve_simple_reference pour éviter l'interception "Plusieurs rendez-vous correspondent"
    _cancel_match = re.search(
        r"\b(?:annul\w*|annuler|supprimer|retirer)\b.*\bn[°o]\s*:?\s*(\d+)\b",
        _normalize_intent_text(text),
    )
    if not _cancel_match:
        _cancel_match = re.search(
            r"\b(?:annul\w*|annuler|supprimer|retirer)\b.*\b(\d{1,4})\b",
            _normalize_intent_text(text),
        )
    if _cancel_match:
        _appointment_id = int(_cancel_match.group(1))
        if "cancel_appointment" not in allowed_tools(user.get("role", "")):
            return {"ok": True, "answer": "L'annulation de rendez-vous n'est pas autorisée pour votre rôle."}
        if user.get("role") == "patient":
            from src.tools.appointments import list_appointments
            _appts = list_appointments(user)
            if _appts.get("ok"):
                _my_ids = [int(a["id"]) for a in _appts.get("items", [])]
                if _appointment_id not in _my_ids:
                    return {"ok": True, "answer": "Ce rendez-vous n'existe pas ou ne vous appartient pas."}
        try:
            from src.tools.appointments import request_change
            _payload = request_change(user, "cancel", _appointment_id)
        except Exception as _exc:
            return {"ok": False, "error": f"Erreur lors de l'annulation : {_exc}"}
        if _payload.get("ok") and _payload.get("pending"):
            return {"ok": True, "pending": _payload["pending"]}
        return {"ok": True, "answer": _payload.get("error", "L'annulation a échoué.")}

    # Annulation sans numéro explicite (ex: "Annuler un rendez-vous" seul) :
    # ne pas laisser resolve_simple_reference matcher tous les rendez-vous.
    if re.search(r"\b(?:annul\w*|annuler|supprimer|retirer)\b", _normalize_intent_text(text)):
        if "cancel_appointment" not in allowed_tools(user.get("role", "")):
            return {"ok": True, "answer": "L'annulation de rendez-vous n'est pas autorisée pour votre rôle."}
        return {"ok": True, "answer": "Je n'ai pas identifié de numéro de rendez-vous explicite. Demandez la liste de vos rendez-vous et indiquez le numéro exact que vous souhaitez annuler."}

    if SOCIAL_ONLY.fullmatch(text) and _normalize_intent_text(text).strip(" !?.") in {"bonjour", "salut", "bonsoir"}:
        return {"ok": True, "answer": "Bonjour ! Comment puis-je vous aider ?"}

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

    if user.get("role") == "secretaire" and _is_appointment_list_request(text):
        payload = FUNCTIONS["list_appointments"](user)
        update_from_tool(context, user, "list_appointments", {}, payload)
        if not payload.get("ok"):
            return _finish(payload.get("error", "Impossible de lire les rendez-vous."), stream_final)
        items=payload.get("items", [])
        answer = _format_appointments(user, items)
        return _finish(answer, stream_final)

    if user.get("role") == "patient" and _is_appointment_list_request(text):
        payload = FUNCTIONS["list_appointments"](user)
        update_from_tool(context, user, "list_appointments", {}, payload)
        if not payload.get("ok"):
            return _finish(payload.get("error", "Impossible de lire vos rendez-vous."), stream_final)
        items = payload.get("items", [])
        # Si l'utilisateur donne aussi un numéro de rendez-vous, proposer l'annulation
        numero_match = re.search(r"\b(\d{1,4})\b", _normalize_intent_text(text))
        if numero_match:
            appointment_id = int(numero_match.group(1))
            active_items = [a for a in items if a.get("status") == "active"]
            if any(int(a["id"]) == appointment_id for a in active_items):
                from src.tools.appointments import request_change
                context["last_list"] = None
                payload_cancel = request_change(user, "cancel", appointment_id)
                if payload_cancel.get("ok") and payload_cancel.get("pending"):
                    return {"ok": True, "pending": payload_cancel["pending"]}
                return _finish(payload_cancel.get("error", "L'annulation a échoué."), stream_final)
            elif any(int(a["id"]) == appointment_id for a in items):
                return _finish("Ce rendez-vous est déjà annulé ou terminé.", stream_final)
        answer = _format_appointments(user, items)
        return _finish(answer, stream_final)

    if user.get("role") == "patient" and _is_booking_start(text):
        payload = FUNCTIONS["list_availability"](user)
        update_from_tool(context, user, "list_availability", {}, payload)
        if not payload.get("ok"):
            return _finish(payload.get("error", "Impossible de lire les disponibilités."), stream_final)
        items = payload.get("items", [])
        if not items:
            return _finish("Aucun créneau disponible pour le moment.", stream_final)
        context["last_list"] = {"kind": "availability", "items": items}
        lines = ["Voici les créneaux disponibles :\n"]
        for i, slot in enumerate(items[:10], 1):
            doctor = slot.get("full_name", slot.get("doctor_name", "inconnu"))
            if doctor.startswith("Dr "):
                doctor_label = doctor
            else:
                doctor_label = f"Dr {doctor}"
            lines.append(f"{i}. {_format_datetime(slot['start_at'])} — {doctor_label} ({slot.get('specialty', '—')})")
        lines.append("\nQuel numéro choisissez-vous ? Précisez aussi le motif du rendez-vous.")
        return _finish("\n".join(lines), stream_final)

    if user.get("role") == "patient" and context.get("last_list", {}).get("kind") == "availability":
        m = re.fullmatch(r"\s*(\d{1,2})\s*", text)
        if m:
            idx = int(m.group(1)) - 1
            items = context["last_list"]["items"]
            if idx < 0 or idx >= len(items):
                return _finish("Ce numéro n'existe pas dans la liste proposée. Choisissez un numéro entre 1 et 10.", stream_final)
            selected = items[idx]
            try:
                payload = FUNCTIONS["book_appointment"](user, slot_id=int(selected["id"]), reason="motif à préciser")
            except Exception as exc:
                return _finish(f"Erreur lors de la réservation : {exc}", stream_final)
            context["last_list"] = None
            if payload.get("ok") and payload.get("pending"):
                return {"ok": True, "pending": payload["pending"]}
            return _finish(payload.get("error", "La réservation a échoué."), stream_final)

    if user.get("role") == "patient" and context.get("last_list", {}).get("kind") != "availability":
        # Numéro pur (ex: "15") : tentative d'annulation directe d'un rendez-vous actif
        m = re.fullmatch(r"\s*(\d{1,4})\s*", text)
        if m:
            appointment_id = int(m.group(1))
            from src.tools.appointments import list_appointments, request_change
            appts = list_appointments(user)
            if appts.get("ok"):
                all_items = appts.get("items", [])
                active_items = [a for a in all_items if a.get("status") == "active"]
                if any(int(a["id"]) == appointment_id for a in active_items):
                    context["last_list"] = None
                    payload_cancel = request_change(user, "cancel", appointment_id)
                    if payload_cancel.get("ok") and payload_cancel.get("pending"):
                        return {"ok": True, "pending": payload_cancel["pending"]}
                    return _finish(payload_cancel.get("error", "L'annulation a échoué."), stream_final)
                elif any(int(a["id"]) == appointment_id for a in all_items):
                    return _finish("Ce rendez-vous est déjà annulé ou terminé.", stream_final)
                else:
                    return _finish("Ce rendez-vous n'existe pas ou ne vous appartient pas.", stream_final)

    if user.get("role") == "medecin" and _is_doctor_agenda_request(text):
        payload = FUNCTIONS["list_appointments"](user)
        update_from_tool(context, user, "list_appointments", {}, payload)
        if not payload.get("ok"):
            return {"ok": False, "error": payload.get("error", "Impossible de lire votre agenda.")}
        return {"ok": True, "answer": _format_doctor_agenda(payload.get("items", []))}

    record_patient_id = _explicit_record_patient_id(text)
    if user.get("role") == "medecin" and record_patient_id is not None:
        payload = FUNCTIONS["summarize_record"](user, patient_id=record_patient_id)
        update_from_tool(
            context, user, "summarize_record", {"patient_id": record_patient_id}, payload
        )
        if not payload.get("ok"):
            return {"ok": False, "error": payload.get("error", "Accès au dossier impossible.")}
        return {"ok": True, "answer": _format_record_summary(record_patient_id, payload.get("items", []))}

    if user.get("role") == "medecin" and _is_doctor_patient_list_request(text):
        payload = FUNCTIONS["list_appointments"](user)
        update_from_tool(context, user, "list_appointments", {}, payload)
        if not payload.get("ok"):
            return {"ok": False, "error": payload.get("error", "Impossible de lire votre agenda.")}
        return {"ok": True, "answer": _format_doctor_patient_list(payload.get("items", []))}

    patient_query = _explicit_patient_search_query(text)
    if patient_query is not None and user.get("role") in {"medecin", "secretaire"}:
        payload = FUNCTIONS["search_patients"](user, query=patient_query)
        update_from_tool(context, user, "search_patients", {"query": patient_query}, payload)
        if not payload.get("ok"):
            return {"ok": False, "error": payload.get("error", "La recherche de patient a échoué.")}
        return {"ok": True, "answer": _format_patient_search(payload.get("items", []), user.get("role", ""))}

    if user.get("role") == "secretaire" and _is_patient_reference_followup(text):
        normalized = _normalize_intent_text(text)
        normalized = re.sub(r"[^a-z0-9]+", " ", normalized).strip()
        if re.search(r"\b(?:dossier|medical|maladie|diagnostic|traitement|compte rendu|antecedent)\b", normalized):
            return {"ok": True, "answer": "L’accès aux dossiers médicaux et aux comptes rendus est réservé aux médecins."}
        patient_name = context.get("last_patient_name") if structured_context else None
        ambiguous = False
        if not patient_name:
            patient_name, ambiguous = _last_patient_search_context(history)
        if ambiguous:
            return {"ok": True, "answer": "Les derniers résultats contiennent plusieurs patients. Précisez son nom ou relancez la recherche avec son téléphone."}
        if not patient_name:
            return {"ok": True, "answer": "Je n’ai pas de patient unique dans les derniers résultats. Recherchez son nom ou son téléphone."}
        payload = FUNCTIONS["search_patients"](user, query=patient_name)
        update_from_tool(context, user, "search_patients", {"query": patient_name}, payload)
        if payload.get("ok"):
            return {"ok": True, "answer": _format_patient_search(payload.get("items", []), "secretaire")}
        return {"ok": False, "error": payload.get("error", "Impossible de retrouver ce patient.")}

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

    if structured_context:
        reference = resolve_simple_reference(context, text)
        if reference and reference.get("status") == "ambiguous":
            return {"ok": True, "answer": reference["message"]}
        if reference and reference.get("status") == "resolved":
            item = reference["item"]
            kind = reference.get("kind")
            action = reference.get("action")
            if kind == "patient_reference":
                patient_id = int(item["patient_id"])
                if user.get("role") == "medecin":
                    payload = FUNCTIONS["summarize_record"](user, patient_id=patient_id)
                    update_from_tool(context, user, "summarize_record", {"patient_id": patient_id}, payload)
                    return {"ok": True, "answer": _format_record_summary(patient_id, payload.get("items", []))} if payload.get("ok") else {"ok": False, "error": payload.get("error", "Accès au dossier impossible.")}
                if user.get("role") == "secretaire" and context.get("last_patient_name"):
                    payload = FUNCTIONS["search_patients"](user, query=context["last_patient_name"])
                    update_from_tool(context, user, "search_patients", {"query": context["last_patient_name"]}, payload)
                    return {"ok": True, "answer": _format_patient_search(payload.get("items", []), "secretaire")} if payload.get("ok") else {"ok": False, "error": payload.get("error", "Recherche impossible.")}
                return {"ok": True, "answer": "Je n’ai pas de patient unique dans le contexte récent. Précisez son nom ou son identifiant."}
            if kind == "patients" and user.get("role") == "secretaire":
                payload = FUNCTIONS["search_patients"](user, query=item.get("patient_name", ""))
                update_from_tool(context, user, "search_patients", {"query": item.get("patient_name", "")}, payload)
                return {"ok": True, "answer": _format_patient_search(payload.get("items", []), "secretaire")} if payload.get("ok") else {"ok": False, "error": payload.get("error", "Recherche impossible.")}
            if kind == "appointments" and action in {"cancel", "reschedule"}:
                if action == "reschedule":
                    return {"ok": True, "answer": "Quel créneau libre souhaitez-vous choisir pour ce déplacement ?"}
                from src.tools.appointments import request_change
                appointment_id = int(item.get("appointment_id", item.get("id")))
                payload = request_change(user, "cancel", appointment_id)
                if payload.get("ok"):
                    set_pending_detail(context, item, kind, action)
                update_from_tool(context, user, "cancel_appointment", {"appointment_id": appointment_id}, payload)
                return payload
            if kind == "availability" and action == "book":
                reason = _explicit_booking_reason(text, history)
                slot_id = int(item["slot_id"])
                if reason is None:
                    return {"ok": True, "answer": f"Le créneau désigné est le créneau n° {slot_id} du {item.get('start_at', '')[0:10]} à {item.get('start_at', '')[11:16]}. Quel est le motif du rendez-vous ?"}
                payload = FUNCTIONS["book_appointment"](user, slot_id=slot_id, reason=reason)
                update_from_tool(context, user, "book_appointment", {"slot_id": slot_id, "reason": reason}, payload)
                if payload.get("pending"):
                    return {"ok": True, "pending": payload["pending"]}
                return {"ok": False, "error": payload.get("error", "La réservation a échoué.")}

        if context.get("last_list", {}).get("kind") == "availability" and _is_daypart_followup(text):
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
                return {"ok": False, "error": payload.get("error", "Impossible de lire les disponibilités.")}
            items = _filter_availability_daypart(payload.get("items", []), _daypart_from_text(text) or "morning")
            return {"ok": True, "answer": _format_availability(items, filters, _daypart_from_text(text))}

        if is_free_followup(text) and not document_followup:
            rewritten = _rewrite_free_followup(llm, text, history or [])
            if not rewritten:
                return {"ok": True, "answer": "Je n’ai pas réussi à rattacher cette suite au contexte. Pouvez-vous préciser votre demande ?"}
            text = rewritten

        if (
            not _is_availability_request(text)
            and not RECORD_REQUEST.search(text)
            and not re.search(r"\b(?:mes\s+)?rendez[- ]vous\b", text, re.I)
            and not SOCIAL_ONLY.fullmatch(text)
        ):
            payload = FUNCTIONS["search_documents"](user, query=text)
            update_from_tool(context, user, "search_documents", {"query": text}, payload)
            if payload.get("ok"):
                return {"ok": True, "answer": payload.get("answer", "Je ne sais pas d'après les documents de la clinique.")}
            return {"ok": False, "error": payload.get("error", "La recherche documentaire a échoué.")}

    availability_context = _last_availability_context(history)
    selection = _selection_index(text)
    if availability_context and selection is not None:
        _, previous_answer = availability_context
        slots = _displayed_availability_slots(previous_answer)
        if selection >= len(slots):
            return {"ok": True, "answer": "La liste précédente ne contient pas ce créneau. Lequel souhaitez-vous choisir ?"}
        selected = slots[selection]
        reason = _explicit_booking_reason(text, history)
        details = f"créneau n° {selected['slot_id']}"
        if selected.get("start_at"):
            try:
                moment = datetime.fromisoformat(selected["start_at"])
                details += f", le {moment.day} {('janvier','février','mars','avril','mai','juin','juillet','août','septembre','octobre','novembre','décembre')[moment.month - 1]} {moment.year} à {moment:%H h %M}"
            except ValueError:
                pass
        if reason is None:
            return {"ok": True, "answer": f"Le créneau affiché est le {details}. Quel motif souhaitez-vous indiquer pour ce rendez-vous ?"}
        if "book_appointment" not in allowed_tools(user.get("role", "")):
            return {"ok": True, "answer": "La réservation n'est pas autorisée pour votre rôle."}
        payload = _call_tool(user, "book_appointment", {"slot_id": selected["slot_id"], "reason": reason}, text)
        if payload.get("pending"):
            return {"ok": True, "pending": payload["pending"]}
        return {"ok": False, "error": payload.get("error", "La réservation a échoué.")}

    if _is_daypart_followup(text) and availability_context:
        query = availability_context[0]
        daypart = _daypart_from_text(text)
        filters = _availability_filters_from_text(query)
        payload = FUNCTIONS["list_availability"](user, **filters)
        update_from_tool(context, user, "list_availability", filters, payload)
        if not payload.get("ok"):
            return {"ok": False, "error": payload.get("error", "La recherche de créneaux a échoué.")}
        items = _filter_availability_daypart(payload.get("items", []), daypart or "morning")
        return {"ok": True, "answer": _format_availability(items, filters, daypart)}

    if _is_availability_request(text):
        filters = _availability_filters_from_text(text)
        payload = FUNCTIONS["list_availability"](user, **filters)
        update_from_tool(context, user, "list_availability", filters, payload)
        if not payload.get("ok"):
            return {"ok": False, "error": payload.get("error", "La recherche de créneaux a échoué.")}
        daypart = _daypart_from_text(text)
        items = payload.get("items", [])
        if daypart:
            items = _filter_availability_daypart(items, daypart)
        return {"ok": True, "answer": _format_availability(items, filters, daypart)}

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
    document_search_attempted = False
    tool_called = False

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
            answer = message.get("content", "")
            needs_document_check = (
                not tool_called
                and not SOCIAL_ONLY.fullmatch(text)
                and not SOURCE_CITATION.search(answer)
            )
            if not document_search_attempted and needs_document_check:
                # Certains petits modèles omettent l'outil documentaire. Vérifie
                # toute réponse non sourcée une fois dans le RAG.
                document_search_attempted = True
                started = time.perf_counter()
                payload = _call_tool(user, "search_documents", {"query": text}, text)
                log_tool(
                    "search_documents_fallback",
                    int(user.get("id", 0)),
                    bool(payload.get("ok")),
                    (time.perf_counter() - started) * 1000,
                )
                if payload.get("ok"):
                    return {"ok": True, "answer": payload.get("answer", answer)}
                return {"ok": False, "error": payload.get("error", "La recherche documentaire a échoué.")}
            return {"ok": True, "answer": answer}

        messages.append(message)
        for call in calls:
            tool_called = True
            function = call.get("function") or {}
            name = function.get("name", "")
            arguments = function.get("arguments", {})
            tool_start = time.perf_counter()
            payload = _call_tool(user, name, arguments, text)
            update_from_tool(context, user, name, arguments, payload)
            if name == "search_documents":
                document_search_attempted = True
            elapsed_ms = (time.perf_counter() - tool_start) * 1000
            log_tool(name or "unknown", int(user.get("id", 0)), bool(payload.get("ok")), elapsed_ms)
            if name == "book_appointment" and not payload.get("ok") and "motif" in payload.get("error", "").casefold():
                return {"ok": True, "answer": payload["error"]}
            if name == "search_patients":
                if payload.get("ok"):
                    return {
                        "ok": True,
                        "answer": _format_patient_search(payload.get("items", []), user.get("role", "")),
                    }
                return {"ok": False, "error": payload.get("error", "La recherche de patient a échoué.")}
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


def run_agent(
    user: dict,
    text: str,
    llm: LLMClient | None = None,
    stream_final: bool = False,
    history: list[dict] | None = None,
    context: dict | None = None,
) -> dict:
    """Trace une requête complète sans enregistrer les messages utilisateur."""
    started = time.perf_counter()
    with request_trace("agent-request"):
        try:
            result = _run_agent(user, text, llm, stream_final, history, context)
        except Exception:
            result = {"ok": False, "error": "La demande n'a pas pu être traitée. Réessayez."}
        log_event(
            "agent_request",
            bool(result.get("ok")),
            (time.perf_counter() - started) * 1000,
            input_chars=len(text),
            history_messages=len(history or []),
        )
        return result
