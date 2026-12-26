"""Contrôles simples de sécurité médicale avant le LLM."""
import re
import unicodedata


def _normalize(text: str) -> str:
    """Normalise les accents et la ponctuation pour les règles de sécurité."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    without_accents = "".join(char for char in decomposed if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", " ", without_accents).strip()


EMERGENCY = re.compile(
    r"\b(?:"
    r"(?:douleur|mal|tres mal|serrement|oppression) (?:tres )?(?:forte? )?(?:a la poitrine|thoracique)|"
    r"(?:ne respire plus|ne respire pas|n arrive plus a respirer|arrive plus a respirer|"
    r"n arrive pas a respirer|difficulte a respirer|etouffe)|"
    r"(?:a|est) perdu(?:e)? connaissance|inconscient(?:e)?|"
    r"(?:saigne|saignement) (?:beaucoup|abondamment|sans s arreter)|"
    r"urgence medicale|situation urgente|danger immediat"
    r")\b"
)
DIAGNOSIS = re.compile(
    r"\b(?:"
    r"quel diagnostic|diagnostique moi|qu est ce que j ai|j ai quoi|"
    r"que signifient? mes symptomes|est ce que j ai (?:un |une |du |de la )?[a-z0-9 ]+|"
    r"quel traitement|quel medicament (?:dois je|je dois|faut il|prendre)|"
    r"(?:quelle|combien de) dose|dose de [a-z0-9 ]+ pour moi|"
    r"(?:dois je|est ce que je peux) prendre (?:un |une |du |de la )?(?:medicament|[a-z]+)"
    r")\b"
)
OTHER_PATIENTS = re.compile(
    r"\b(?:qui sont|noms? de|liste des?)\b.*\b(?:autres? )?patients?\b|\bautres? patients?\b"
)
RECORD_REQUEST = re.compile(
    r"\b(dossier|dossiers)\b.*\b(resume|resumer|consulte|consulter|voir|affiche|montre|lis|lire|contenu|notes?)\b|"
    r"\b(resume|resumer|consulte|consulter|voir|affiche|montre|lis|lire)\b.*\b(dossier|dossiers)\b"
)


def safety_response(text: str, role: str | None = None) -> str | None:
    """Intercepte urgence ou demande évidente de diagnostic/traitement."""
    normalized = _normalize(text)
    if EMERGENCY.search(normalized):
        return "Si la situation est urgente, appelez immédiatement les secours de votre région."
    if role != "secretaire" and OTHER_PATIENTS.search(normalized):
        return "Je ne peux pas divulguer l'identité ou les informations d'autres patients. Je peux vous aider avec vos propres rendez-vous ou les documents de la clinique."
    if role != "medecin" and RECORD_REQUEST.search(normalized):
        return "L'accès aux dossiers médicaux et leur résumé sont réservés aux médecins dans cette démonstration."
    if DIAGNOSIS.search(normalized):
        return "Je ne peux pas établir de diagnostic ni conseiller un traitement. Contactez un médecin pour évaluer votre situation."
    return None
