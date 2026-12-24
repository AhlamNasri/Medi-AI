"""Contrôles simples de sécurité médicale avant le LLM."""
import re

EMERGENCY = re.compile(r"(urgence|ne respire plus|douleur thoracique|perte de connaissance|saignement abondant|danger immédiat)", re.I)
DIAGNOSIS = re.compile(r"(quel diagnostic|qu'est-ce que j'ai|que signifie(nt)? mes symptômes|diagnostique-moi|quel traitement|quel médicament prendre)", re.I)

def safety_response(text: str) -> str | None:
    """Intercepte urgence ou demande évidente de diagnostic/traitement."""
    if EMERGENCY.search(text):
        return "Si la situation est urgente, appelez immédiatement les secours de votre région."
    if DIAGNOSIS.search(text):
        return "Je ne peux pas établir de diagnostic ni conseiller un traitement. Contactez un médecin pour évaluer votre situation."
    return None
