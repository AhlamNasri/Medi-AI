"""Masquage de valeurs personnelles dans les journaux."""
import re

def mask_text(text: str) -> str:
    """Masque numéros de téléphone et dates au format ISO."""
    text = re.sub(r"(?<!\d)(?:\+?\d[\s.-]?){8,14}(?!\d)", "[TÉLÉPHONE]", text)
    return re.sub(r"\b\d{4}-\d{2}-\d{2}\b", "[DATE]", text)
