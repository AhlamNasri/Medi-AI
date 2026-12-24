"""Contrôles simples de sécurité médicale avant le LLM."""
import re

EMERGENCY = re.compile(r"(urgence|ne respire plus|douleur thoracique|perte de connaissance|saignement abondant|danger immédiat)", re.I)
DIAGNOSIS = re.compile(r"(quel diagnostic|qu'est-ce que j'ai|que signifie(nt)? mes symptômes|diagnostique-moi|quel traitement|quel médicament prendre)", re.I)
OTHER_PATIENTS = re.compile(r"\b(?:qui\s+sont|noms?\s+de|liste\s+des?)\b.*\b(?:autres?|patients?)\b|\bautres?\s+patients?\b", re.I)
RECORD_REQUEST = re.compile(r"\b(dossier|dossiers)\b.*\b(résume|résumer|consulte|consulter|voir|affiche|montre|lis|lire|contenu|notes?)\b|\b(résume|résumer|consulte|consulter|voir|affiche|montre|lis|lire)\b.*\b(dossier|dossiers)\b", re.I)

def safety_response(text: str, role: str | None = None) -> str | None:
    """Intercepte urgence ou demande évidente de diagnostic/traitement."""
    if EMERGENCY.search(text):
        return "Si la situation est urgente, appelez immédiatement les secours de votre région."
    if OTHER_PATIENTS.search(text):
        return "Je ne peux pas divulguer l'identité ou les informations d'autres patients. Je peux vous aider avec vos propres rendez-vous ou les documents de la clinique."
    if role != "medecin" and RECORD_REQUEST.search(text):
        return "L'accès aux dossiers médicaux et leur résumé sont réservés aux médecins dans cette démonstration."
    if DIAGNOSIS.search(text):
        return "Je ne peux pas établir de diagnostic ni conseiller un traitement. Contactez un médecin pour évaluer votre situation."
    return None
