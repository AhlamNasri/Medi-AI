"""Création et chargement d'un index FAISS normalisé."""
import json
from pathlib import Path
import faiss
import numpy as np
from sentence_transformers import SentenceTransformer
from src.config import EMBEDDING_MODEL, ROOT
from src.rag.chunking import Chunk

INDEX_DIR = ROOT / "data" / "index"

def build_index(chunks: list[Chunk], directory: Path = INDEX_DIR) -> None:
    """Encode les segments et enregistre l'index et ses métadonnées."""
    model = SentenceTransformer(EMBEDDING_MODEL)
    vectors = model.encode([c.text for c in chunks], normalize_embeddings=True).astype("float32")
    index = faiss.IndexFlatIP(vectors.shape[1])
    index.add(vectors)
    directory.mkdir(parents=True, exist_ok=True)
    faiss.write_index(index, str(directory / "documents.faiss"))
    (directory / "chunks.json").write_text(json.dumps([c.__dict__ for c in chunks], ensure_ascii=False), encoding="utf-8")
