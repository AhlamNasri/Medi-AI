"""Extraction JSON des comptes rendus avec validation Pydantic."""
import re
from pydantic import ValidationError
from src.audio.schemas import Report
from src.llm.client import LLMClient
from src.obs.tracing import request_trace

CLINICAL_CONTEXT = re.compile(
    r"\b(?:patient(?:e)?s?|consult\w*|motif|examens?|résultats?|suivi|"
    r"symptômes?|douleurs?|tension|ordonnance|analyse|radiographie|"
    r"échographie|ecg|électrocardiogramme|contrôle|maux de (?:tête|ventre|dos)|"
    r"nausée\w*|fièvre|palpitation\w*|essoufflement|à revoir|revoir dans)\b",
    re.IGNORECASE,
)

def parse_exam_lines(text: str) -> list[dict[str, str | None]]:
    """Convertit une saisie simple, un examen par ligne, en éléments validables."""
    exams = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = re.split(r"\s+(?:—|–|-)\s+|:\s*", line, maxsplit=1)
        name = parts[0].strip()
        result = parts[1].strip() if len(parts) > 1 else ""
        if name:
            exams.append({"nom": name, "resultat": result or None})
    return exams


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
            with request_trace("report-structure"):
                result = llm.chat(
                    [{"role":"user","content":"Extrait un compte rendu. N'invente rien et laisse absents les éléments non dictés. Transcription : " + text + correction}],
                    format=Report.model_json_schema(),
                )
        except Exception as exc:
            raise ValueError("Le modèle local n'a pas répondu. Vérifiez qu'Ollama est démarré, puis réessayez.") from exc
        content = result.get("message",{}).get("content","")
        try:
            start, end = content.find("{"), content.rfind("}")
            if start < 0 or end < start:
                raise ValueError("Aucun objet JSON n'a été renvoyé.")
            return Report.model_validate_json(content[start:end+1])
        except (ValidationError, ValueError) as exc:
            correction = (
                "\nTa réponse précédente ne respecte pas le schéma. Corrige uniquement cette erreur Pydantic : "
                f"{exc}. Renvoie seulement un objet JSON valide, sans ajouter d'information clinique."
            )
    raise ValueError("Extraction invalide après deux essais ; saisie manuelle requise")
