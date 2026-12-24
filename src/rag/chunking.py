"""Découpage simple des documents en segments recouvrants."""
import re
from dataclasses import dataclass

@dataclass
class Chunk:
    text: str
    file: str
    section: str
    access: str

def split_document(text: str, file: str, access: str, size: int = 420, overlap: int = 65) -> list[Chunk]:
    """Découpe par mots, sous la limite d'entrée de l'encodeur."""
    chunks = []
    section = "Introduction"
    sections: list[tuple[str, list[str]]] = []
    current: list[str] = []
    for line in text.splitlines():
        if line.startswith("#"):
            if current:
                sections.append((section, current))
                current = []
            section = line.lstrip("# ").strip() or section
        else:
            current.extend(re.findall(r"\S+", line))
    if current:
        sections.append((section, current))
    step = size - overlap
    for section, words in sections:
        for start in range(0, max(len(words), 1), step):
            part = words[start:start + size]
            if part:
                chunks.append(Chunk(" ".join(part), file, section, access))
    return chunks
