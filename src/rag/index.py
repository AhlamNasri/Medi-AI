"""Création et chargement d'un index FAISS normalisé."""
import json
from pathlib import Path
import faiss
import numpy as np
from src.config import ROOT
from src.rag.chunking import Chunk
from src.rag.models import load_embedding_model

INDEX_DIR = ROOT / "data" / "index"

def build_index(chunks: list[Chunk], directory: Path = INDEX_DIR) -> None:
    """Encode les segments et enregistre l'index et ses métadonnées."""
    model = load_embedding_model(local_files_only=False)
    oversized = [
        index for index, chunk in enumerate(chunks)
        if len(model.tokenizer(chunk.text, add_special_tokens=True, truncation=False)["input_ids"]) > model.max_seq_length
    ]
    if oversized:
        raise ValueError(f"Chunks au-delà de la limite de {model.max_seq_length} tokens : {len(oversized)}")
    vectors = model.encode([c.text for c in chunks], normalize_embeddings=True).astype("float32")
    index = faiss.IndexFlatIP(vectors.shape[1])
    index.add(vectors)
    directory.mkdir(parents=True, exist_ok=True)
    faiss.write_index(index, str(directory / "documents.faiss"))
    (directory / "chunks.json").write_text(json.dumps([c.__dict__ for c in chunks], ensure_ascii=False), encoding="utf-8")
