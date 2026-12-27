"""Encadrement des données non fiables dans le contexte du modèle."""

def wrap_untrusted(label: str, content: str) -> str:
    """Marque explicitement un contenu comme donnée non fiable."""
    safe_label = label.replace("<", "").replace(">", "")
    safe_content = content.replace("<", "&lt;").replace(">", "&gt;")
    return f"<donnees_non_fiables type=\"{safe_label}\">\n{safe_content}\n</donnees_non_fiables>"
