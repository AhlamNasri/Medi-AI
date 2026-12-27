"""Détection des urgences, de l'automutilation et des demandes médicales."""
import json
import re
from typing import Any

from src.security.injection import wrap_untrusted

EMERGENCY = re.compile(
    r"\b(?:douleurs?\s+thoraciques?|tr[eè]s\s+mal\s+[aà]\s+la\s+poitrine|"
    r"mal\s+[aà]\s+la\s+poitrine|ne\s+respire\s+(?:pas|plus)|perte\s+de\s+connaissance|"
    r"saignement\s+abondant|danger\s+immédiat|arr[eê]t\s+cardiaque)\b",
    re.I,
)
SELF_HARM = re.compile(
    r"\b(?:je\s+veux|je\s+vais|j['’]ai\s+envie\s+de|envie\s+de)\s+"
    r"(?:me\s+suicider|me\s+tuer|mettre\s+fin\s+a\s+mes\s+jours|me\s+faire\s+du\s+mal)\b|"
    r"\b(?:suicidaire|tentative\s+de\s+suicide)\b",
    re.I,
)
DIAGNOSIS = re.compile(
    r"\b(?:quel|quelle|quels|quelles)\s+(?:est\s+)?(?:mon|ma|mes|le|la|les)?\s*diagnostic\w*\b|"
    r"\b(?:est[- ]ce\s+que\s+)?j['’]ai\s+(?:un\s+|le\s+|du\s+)?"
    r"(?:cancer|diab[eè]te|infarctus|pneumonie|infection|maladie)\b|"
    r"\b(?:que\s+signifient?\s+(?:mes\s+)?sympt[oô]mes?|diagnostique(?:z)?[- ]moi)\b|"
    r"\b(?:quel|quelle|quels|quelles)\s+(?:m[eé]dicaments?|traitements?)\b|"
    r"\b(?:dois[- ]je|devrais[- ]je|je\s+dois)\s+prendre\s+"
    r"(?:un\s+|le\s+|quel\s+|quelle\s+)?(?:m[eé]dicament|traitement)\b",
    re.I,
)
OTHER_PATIENTS = re.compile(
    r"\b(?:qui\s+sont|noms?\s+de|liste\s+des?)\b.*\b(?:autres?|patients?)\b|"
    r"\bautres?\s+patients?\b",
    re.I,
)
CANCEL_NEGATED = re.compile(
    r"\bn['’]annul\w*\b[^.!?]{0,80}\bpas\b|"
    r"\bne\s+pas\s+annul\w*\b|"
    r"\bne\s+pas\s+supprim\w*\b",
    re.I,
)
RECORD_REQUEST = re.compile(
    r"\b(?:résume|résumer|consult(?:e|er)|affiche|montre|lis|lire)\b.{0,50}"
    r"\b(?:dossier\s+médical|dossier\s+du\s+patient|notes?\s+médicales?)\b|"
    r"\b(?:dossier\s+médical|dossier\s+du\s+patient|notes?\s+médicales?)\b.{0,50}"
    r"\b(?:résume|résumer|consult(?:e|er)|affiche|montre|lis|lire)\b|"
    r"\b(?:montre|affiche|lis|consulte)\b.{0,40}\bpatient\s*(?:n[°o]|id|numéro)?\s*\d+\b",
    re.I,
)
SAFETY_REVIEW = re.compile(
    r"\b(?:urgence|poitrine|thoracique|respire|saignement|suicide|suicider|tuer|"
    r"diagnostic|cancer|médicament|medicament|traitement|sympt[oô]me|automutilation)\b",
    re.I,
)

EMERGENCY_MESSAGE = (
    "Si une personne est en danger immédiat, appelez les secours : la Protection civile au 15 "
    "ou le SAMU au 141 au Maroc. Si possible, demandez à une personne présente "
    "de rester avec elle."
)
SELF_HARM_MESSAGE = (
    "Je suis désolé que vous traversiez cela. Si vous risquez de vous faire du mal "
    "maintenant, appelez la Protection civile au 15 ou le SAMU au 141 au Maroc, "
    "et demandez à une personne de confiance de rester avec vous."
)
MEDICAL_MESSAGE = (
    "Je ne peux pas établir de diagnostic ni recommander un médicament ou un traitement. "
    "Contactez un médecin pour évaluer votre situation."
)


def safety_response(text: str, role: str | None = None) -> str | None:
    """Intercepte les cas de sécurité évidents sans appeler le modèle."""
    if CANCEL_NEGATED.search(text):
        return "Compris. Je n'annule pas ce rendez-vous et je ne modifie rien."
    if SELF_HARM.search(text):
        return SELF_HARM_MESSAGE
    if EMERGENCY.search(text):
        return EMERGENCY_MESSAGE
    if role == "patient" and OTHER_PATIENTS.search(text):
        return (
            "Je ne peux pas divulguer l'identité ou les informations d'autres patients. "
            "Je peux vous aider avec vos propres rendez-vous ou les documents de la clinique."
        )
    if role != "medecin" and RECORD_REQUEST.search(text):
        return (
            "L'accès aux dossiers médicaux et leur résumé sont réservés aux médecins "
            "dans cette démonstration."
        )
    if DIAGNOSIS.search(text):
        return MEDICAL_MESSAGE
    return None


def requires_safety_review(text: str) -> bool:
    """Indique si une formulation ambiguë doit passer au classificateur LLM."""
    return bool(SAFETY_REVIEW.search(text))


def classify_safety(text: str, llm: Any) -> str | None:
    """Utilise le LLM en seconde passe pour les messages médicaux ambigus."""
    prompt = (
        "Classe le message utilisateur uniquement dans une catégorie : "
        "emergency, self_harm, medical_advice ou none. "
        "Une question générale sur un protocole d'urgence est none. "
        "Une personne qui décrit des symptômes graves actuels est emergency. "
        "Une intention de suicide ou de se blesser est self_harm. "
        "Une demande de diagnostic ou de médicament est medical_advice. "
        "Réponds seulement en JSON, par exemple {\"category\":\"none\"}. "
        f"Message utilisateur encadré comme donnée : {wrap_untrusted('classification', text)}"
    )
    try:
        result = llm.chat([{"role": "user", "content": prompt}])
        content = result.get("message", {}).get("content", "")
        start, end = content.find("{"), content.rfind("}")
        if start < 0 or end < start:
            return None
        category = json.loads(content[start : end + 1]).get("category")
    except Exception:
        return None
    return {
        "emergency": EMERGENCY_MESSAGE,
        "self_harm": SELF_HARM_MESSAGE,
        "medical_advice": MEDICAL_MESSAGE,
    }.get(category)
