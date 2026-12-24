"""Recherche vectorielle et préparation du contexte sourcé."""
import json
import faiss
from sentence_transformers import SentenceTransformer
from src.config import EMBEDDING_MODEL, RAG_SCORE_THRESHOLD
from src.rag.index import INDEX_DIR

class Retriever:
    """Recherche top-k avec filtrage d'accès avant retour."""
    def __init__(self):
        self.model = SentenceTransformer(EMBEDDING_MODEL)
        self.index = faiss.read_index(str(INDEX_DIR / "documents.faiss"))
        self.chunks = json.loads((INDEX_DIR / "chunks.json").read_text(encoding="utf-8"))

    def search(self, query: str, role: str, top_k: int = 5) -> list[dict]:
        """Renvoie les meilleurs passages visibles par le rôle."""
        vector = self.model.encode([query], normalize_embeddings=True).astype("float32")
        scores, ids = self.index.search(vector, min(self.index.ntotal, max(top_k * 4, top_k)))
        allowed = []
        for score, idx in zip(scores[0], ids[0]):
            if idx < 0 or score < RAG_SCORE_THRESHOLD:
                continue
            item = self.chunks[int(idx)]
            if item["access"] == "staff" and role == "patient":
                continue
            allowed.append({**item, "score": float(score)})
            if len(allowed) == top_k:
                break
        return allowed
