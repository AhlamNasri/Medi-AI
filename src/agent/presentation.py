"""Mise en forme des réponses affichées dans le chat."""
import re


def format_document_answer(answer: str, sources: list[str] | None = None) -> str:
    """Affiche les sources en pied de réponse, sans crochets dans le texte."""
    source_values = list(sources or [])
    source_values.extend(re.findall(r"\[[^\[\]\n]+,\s*[^\[\]\n]+\]", answer))
    labels = []
    for value in source_values:
        cleaned = value.strip().strip("[]")
        file_name, separator, section = cleaned.partition(",")
        label = f"{file_name.strip()} — {section.strip()}" if separator else cleaned
        if label and label not in labels:
            labels.append(label)

    body = re.sub(r"(?im)^[ \t]*Sources\s*:.*$", "", answer)
    body = re.sub(r"[ \t]*\[[^\[\]\n]+,\s*[^\[\]\n]+\]", "", body)
    lines = []
    seen = set()
    for line in body.splitlines():
        cleaned = re.sub(r"\s+", " ", line).strip()
        key = cleaned.casefold()
        if cleaned and key not in seen:
            seen.add(key)
            lines.append(cleaned)
    formatted = "\n".join(lines)
    if labels:
        formatted = f"{formatted.rstrip()}\n\nSources : " + "; ".join(labels)
    return formatted.strip()
