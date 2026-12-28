"""Masquage de valeurs personnelles dans les journaux."""
import re

def mask_text(text: str) -> str:
    """Masque téléphones, dates ISO et noms propres dans les valeurs libres."""
    text = re.sub(r"(?<!\d)(?:\+?\d[\s.-]?){8,14}(?!\d)", "[TÉLÉPHONE]", text)
    text = re.sub(r"\b\d{4}-\d{2}-\d{2}\b", "[DATE]", text)
    return re.sub(
        r"(?<!\w)(?:Dr\.?\s+)?[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ'-]+\s+[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ'-]+(?!\w)",
        "[NOM]",
        text,
    )
