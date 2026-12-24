"""Ingestion des documents Markdown et PDF de la clinique."""
from pathlib import Path
from pypdf import PdfReader
from src.config import ROOT
from src.rag.chunking import Chunk, split_document
from src.rag.index import build_index

DOCS = ROOT / "data" / "documents"

def ingest() -> None:
    """Construit l'index à partir des documents disponibles."""
    chunks: list[Chunk] = []
    for path in sorted(DOCS.iterdir()):
        access = "staff" if path.name.startswith("interne_") else "public"
        if path.suffix.lower() == ".pdf":
            text = "\n".join(page.extract_text() or "" for page in PdfReader(path).pages)
        elif path.suffix.lower() in {".md", ".txt"}:
            text = path.read_text(encoding="utf-8")
        else:
            continue
        chunks.extend(split_document(text, path.name, access))
    if not chunks:
        raise ValueError("Aucun document ingérable dans data/documents")
    build_index(chunks)

if __name__ == "__main__":
    ingest()
