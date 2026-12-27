"""Chargement partagé du modèle d'embeddings."""
from functools import lru_cache

from huggingface_hub import snapshot_download
from sentence_transformers import SentenceTransformer

from src.config import EMBEDDING_MODEL


@lru_cache(maxsize=4)
def load_embedding_model(local_files_only: bool = True, model_class=SentenceTransformer) -> SentenceTransformer:
    """Charge une seule instance du modèle d'embeddings demandé."""
    try:
        snapshot = snapshot_download(EMBEDDING_MODEL, local_files_only=True)
    except Exception:
        if local_files_only:
            raise
        snapshot = snapshot_download(EMBEDDING_MODEL, local_files_only=False)
    return model_class(str(snapshot), local_files_only=True)
