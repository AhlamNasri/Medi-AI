"""Extraction JSON des comptes rendus avec validation Pydantic."""
import re
from pydantic import ValidationError
from src.audio.schemas import Report
from src.llm.client import LLMClient

CLINICAL_CONTEXT = re.compile(
    r"\b(?:patient(?:e)?s?|consult\w*|motif|examens?|résultats?|suivi|"
    r"symptômes?|douleurs?|tension|ordonnance|analyse|radiographie|"
    r"échographie|ecg|électrocardiogramme|contrôle|maux de (?:tête|ventre|dos)|"
    r"nausée\w*|fièvre|palpitation\w*|essoufflement|à revoir|revoir dans)\b",
    re.IGNORECASE,
)

def structure_report(text: str, llm: LLMClient | None = None) -> Report:
    """Structure une transcription clinique et signale les entrées hors sujet."""
    if not text.strip():
        raise ValueError("La transcription est vide. Ajoutez ou corrigez le texte avant de structurer.")
    if not CLINICAL_CONTEXT.search(text):
        raise ValueError("Cette transcription ne semble pas être un compte rendu clinique. Corrigez-la avant de structurer.")
    llm = llm or LLMClient()
    correction = ""
    for _ in range(2):
        try:
            result = llm.chat([{"role":"user","content":"Extrait un compte rendu JSON avec motif, examens (nom, resultat), suivi. N'invente rien, laisse les absents vides. Transcription : " + text + correction}])
        except Exception as exc:
            raise ValueError("Le modèle local n'a pas répondu. Vérifiez qu'Ollama est démarré, puis réessayez.") from exc
        content = result.get("message",{}).get("content","")
        try:
            start, end = content.find("{"), content.rfind("}")
            return Report.model_validate_json(content[start:end+1])
        except (ValidationError, ValueError):
            correction = "\nJSON invalide, corrige ce schéma Pydantic et renvoie uniquement le JSON."
    raise ValueError("Extraction invalide après deux essais ; saisie manuelle requise")
