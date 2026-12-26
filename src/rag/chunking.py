"""Découpage des documents selon le tokenizer des embeddings."""
from dataclasses import dataclass

from src.rag.models import load_embedding_model


@dataclass
class Chunk:
    text: str
    file: str
    section: str
    access: str


def split_document(text: str, file: str, access: str, size: int = 120, overlap: int = 16) -> list[Chunk]:
    """Découpe par tokens du modèle et garde les métadonnées de section."""
    model = load_embedding_model(local_files_only=False)
    max_tokens = int(model.max_seq_length)
    payload_size = min(size, max_tokens - 2)
    if payload_size <= 0 or overlap < 0 or overlap >= payload_size:
        raise ValueError("Taille et recouvrement des chunks invalides")

    sections: list[tuple[str, list[str]]] = []
    section = "Introduction"
    current: list[str] = []
    for line in text.splitlines():
        if line.startswith("#"):
            if current:
                sections.append((section, current))
                current = []
            section = line.lstrip("# ").strip() or section
        elif line.strip():
            current.append(line.strip())
    if current:
        sections.append((section, current))

    chunks: list[Chunk] = []
    for section, lines in sections:
        section_text = "\n".join(lines)
        token_ids = model.tokenizer.encode(section_text, add_special_tokens=False)
        start = 0
        while start < len(token_ids):
            end = min(start + payload_size, len(token_ids))
            part = model.tokenizer.decode(token_ids[start:end], skip_special_tokens=True).strip()
            while part and len(model.tokenizer.encode(part, add_special_tokens=True)) > max_tokens and end > start:
                end -= 1
                part = model.tokenizer.decode(token_ids[start:end], skip_special_tokens=True).strip()
            if part:
                chunks.append(Chunk(part, file, section, access))
            if end >= len(token_ids):
                break
            start = max(start + 1, end - overlap)
    return chunks
