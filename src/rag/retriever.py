"""Recherche vectorielle et préparation du contexte sourcé."""
import json
import re
import unicodedata
import faiss
from sentence_transformers import SentenceTransformer
from src.config import RAG_SCORE_THRESHOLD
from src.rag.index import INDEX_DIR
from src.rag.models import load_embedding_model

class Retriever:
    """Recherche top-k avec filtrage d'accès avant retour."""
    def __init__(self):
        self.index = faiss.read_index(str(INDEX_DIR / "documents.faiss"))
        self.chunks = json.loads((INDEX_DIR / "chunks.json").read_text(encoding="utf-8"))
        try:
            self.model = load_embedding_model(local_files_only=True, model_class=SentenceTransformer)
        except Exception:
            # Le mode lexical permet de rester utilisable si le modèle n'est pas téléchargé.
            self.model = None

    @staticmethod
    def _terms(text: str) -> set[str]:
        """Normalise les mots pour la recherche locale de secours."""
        plain = "".join(
            char for char in unicodedata.normalize("NFKD", text.lower())
            if not unicodedata.combining(char)
        )
        ignored = {"comment", "quel", "quelle", "quels", "quelles", "pourquoi", "est", "sont", "les", "des", "une", "un", "dans", "pour", "avec", "sur", "par", "que", "qui", "aux", "au", "du", "de", "la", "le", "et", "se", "en", "what", "is", "the", "of", "a", "an"}
        return {word for word in re.findall(r"[a-z0-9]+", plain) if len(word) >= 3 and word not in ignored}

    def _lexical_search(self, query: str, role: str, top_k: int) -> list[dict]:
        """Classe les passages localement quand le modèle d'embedding manque."""
        query_terms = self._terms(query)
        if not query_terms:
            return []
        matches = []
        for item in self.chunks:
            if item["access"] == "staff" and role == "patient":
                continue
            passage_terms = self._terms(f"{item['file']} {item['section']} {item['text']}")
            roots = {term[:5] if len(term) >= 6 else term for term in passage_terms}
            overlap = sum((term[:5] if len(term) >= 6 else term) in roots for term in query_terms)
            score = overlap / len(query_terms)
            if score >= RAG_SCORE_THRESHOLD:
                matches.append({**item, "score": float(score)})
        matches.sort(key=lambda item: item["score"], reverse=True)
        return matches[:top_k]

    def search(self, query: str, role: str, top_k: int = 5) -> list[dict]:
        """Renvoie les meilleurs passages visibles par le rôle."""
        if self.model is None:
            return self._lexical_search(query, role, top_k)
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
