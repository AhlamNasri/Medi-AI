"""Extraction JSON des comptes rendus avec validation Pydantic."""
import json
from pydantic import ValidationError
from src.audio.schemas import Report
from src.llm.client import LLMClient

def structure_report(text: str, llm: LLMClient | None = None) -> Report:
    """Tente deux extractions puis signale une saisie manuelle nécessaire."""
    llm = llm or LLMClient()
    correction = ""
    for _ in range(2):
        result = llm.chat([{"role":"user","content":"Extrait un compte rendu JSON avec motif, examens (nom, resultat), suivi. N'invente rien, laisse les absents vides. Transcription : " + text + correction}])
        content = result.get("message",{}).get("content","")
        try:
            start, end = content.find("{"), content.rfind("}")
            return Report.model_validate_json(content[start:end+1])
        except (ValidationError, ValueError):
            correction = "\nJSON invalide, corrige ce schéma Pydantic et renvoie uniquement le JSON."
    raise ValueError("Extraction invalide après deux essais ; saisie manuelle requise")
