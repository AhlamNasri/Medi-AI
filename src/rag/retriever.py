"""Recherche vectorielle et préparation du contexte sourcé."""
import json
import re
import unicodedata
import faiss
from rank_bm25 import BM25Okapi
from sentence_transformers import SentenceTransformer
from src.config import RAG_SCORE_THRESHOLD
from src.rag.index import INDEX_DIR
from src.rag.models import load_embedding_model

class Retriever:
    """Recherche top-k avec filtrage d'accès avant retour."""
    def __init__(self):
        self.index = faiss.read_index(str(INDEX_DIR / "documents.faiss"))
        self.chunks = json.loads((INDEX_DIR / "chunks.json").read_text(encoding="utf-8"))
        corpus = [
            sorted(self._terms(f"{item['file']} {item['section']} {item['text']}"))
            for item in self.chunks
        ]
        self.bm25 = BM25Okapi(corpus) if corpus else None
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
        """Fusionne similarité vectorielle et BM25, puis filtre l'accès au rôle."""
        query_terms = sorted(self._terms(query))
        lexical_scores = self.bm25.get_scores(query_terms) if self.bm25 and query_terms else [0.0] * len(self.chunks)
        lexical_max = max(lexical_scores, default=0.0)
        normalized_lexical = [score / lexical_max if lexical_max > 0 else 0.0 for score in lexical_scores]
        if self.model is None:
            semantic_scores = [0.0] * len(self.chunks)
        else:
            vector = self.model.encode([query], normalize_embeddings=True).astype("float32")
            scores, ids = self.index.search(vector, self.index.ntotal)
            semantic_scores = [0.0] * len(self.chunks)
            for score, idx in zip(scores[0], ids[0]):
                if idx >= 0:
                    semantic_scores[int(idx)] = max(0.0, float(score))
        ranked = []
        for idx, item in enumerate(self.chunks):
            if item["access"] == "staff" and role == "patient":
                continue
            semantic = semantic_scores[idx]
            lexical = normalized_lexical[idx]
            passage_terms = self._terms(f"{item['file']} {item['section']} {item['text']}")
            query_roots = {term[:5] if len(term) >= 6 else term for term in query_terms}
            passage_roots = {term[:5] if len(term) >= 6 else term for term in passage_terms}
            matched_terms = len(query_roots & passage_roots)
            # BM25 peut donner un score négatif quand un terme est présent dans
            # chaque document du petit corpus. Sans embeddings, utilise alors
            # le recouvrement de termes normalisé comme score lexical stable.
            fallback_score = matched_terms / max(1, len(query_roots))
            score = fallback_score if self.model is None else 0.75 * semantic + 0.25 * lexical
            semantic_match = semantic >= RAG_SCORE_THRESHOLD
            minimum_matches = min(2, len(query_roots))
            hybrid_match = matched_terms >= minimum_matches and score >= RAG_SCORE_THRESHOLD
            if semantic_match or hybrid_match or (self.model is None and matched_terms >= 2 and score >= RAG_SCORE_THRESHOLD):
                ranked.append({
                    **item,
                    "score": float(score),
                    "semantic_score": semantic,
                    "bm25_score": lexical,
                })
        ranked.sort(key=lambda item: item["score"], reverse=True)
        unique_sections = []
        seen_sections = set()
        for item in ranked:
            section_key = (item["file"], item["section"])
            if section_key in seen_sections:
                continue
            seen_sections.add(section_key)
            unique_sections.append(item)
            if len(unique_sections) >= top_k:
                break
        return unique_sections
