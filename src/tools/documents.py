"""Recherche documentaire avec filtrage selon le rôle."""
from src.rag.retriever import Retriever
from src.security.injection import wrap_untrusted
from src.llm.client import LLMClient
from pydantic import BaseModel, Field, ValidationError
import re
import unicodedata

class SearchArgs(BaseModel):
    query: str = Field(min_length=1, max_length=1000)

STOP_WORDS = {"quel", "quelle", "quels", "quelles", "comment", "pourquoi", "est", "sont", "les", "des", "une", "un", "dans", "pour", "avec", "sur", "par", "que", "qui", "aux", "au", "du", "de", "la", "le", "et", "se", "en", "je", "vous", "il", "elle", "preparer", "preparation", "document", "documents", "clinique", "information", "informations", "examen", "examens"}
QUERY_ALIASES = {
    "koi": "quoi", "kwa": "quoi", "horraire": "horaire", "horraires": "horaires",
    "ch7al": "combien", "chhal": "combien", "taman": "prix", "tmann": "prix",
    "bghit": "veux", "nhar": "jour", "ltnin": "lundi", "ghdda": "demain",
}

def _tokens(text: str) -> set[str]:
    """Normalise les mots pour un recoupement lexical simple."""
    plain = "".join(char for char in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(char))
    return {word for word in re.findall(r"[a-z0-9]+", plain) if len(word) >= 3 and word not in STOP_WORDS}

def _overlap(query: str, text: str) -> int:
    """Compte les racines lexicales partagées avec un passage."""
    query_terms = _tokens(query)
    passage_terms = _tokens(text)
    roots = {term[:5] if len(term) >= 6 else term for term in passage_terms}
    return sum((term[:5] if len(term) >= 6 else term) in roots for term in query_terms)

def _normalize_query(query: str) -> str:
    """Corrige quelques variantes lexicales et ajoute des termes de recherche utiles."""
    normalized = query
    for source, target in QUERY_ALIASES.items():
        normalized = re.sub(rf"\b{re.escape(source)}\b", target, normalized, flags=re.IGNORECASE)
    terms = {word.casefold() for word in re.findall(r"[\wÀ-ÿ]+", normalized)}
    additions: list[str] = []
    if terms.intersection({"payer", "paie", "paiement", "règlement", "reglement", "carte", "espèces", "especes", "cash"}):
        additions.extend(["paiement", "règlement", "carte", "espèces", "accueil"])
    if terms.intersection({"première", "premiere", "premier", "visite", "apporter", "apportez"}):
        additions.extend(["première visite", "documents à apporter", "pièce d'identité", "carte d'assurance"])
    if terms.intersection({"combien", "prix", "tarif", "coût", "cout", "taman", "ch7al"}):
        additions.extend(["tarif", "coût", "consultation"])
    if terms.intersection({"assurance", "couverture", "acceptée", "acceptee", "remboursée", "remboursee"}):
        additions.extend(["assurance", "carte", "couverture", "prise en charge"])
    if additions:
        normalized = f"{normalized} {' '.join(dict.fromkeys(additions))}"
    return normalized[:1000]

def _answer_is_grounded(answer: str, passages: list[dict]) -> bool:
    """Refuse une phrase dont les mots factuels ne sont pas étayés par les extraits."""
    cleaned = re.sub(r"\[[^\[\]]+,\s*[^\[\]]+\]", " ", answer)
    evidence = " ".join(f"{item['file']} {item['section']} {item['text']}" for item in passages)
    evidence_terms = _tokens(evidence)
    evidence_roots = {term[:5] if len(term) >= 6 else term for term in evidence_terms}
    sentences = [part.strip() for part in re.split(r"(?<=[.!?])\s+|\n+", cleaned) if part.strip()]
    for sentence in sentences:
        answer_terms = _tokens(sentence)
        if not answer_terms:
            continue
        supported = sum(
            (term[:5] if len(term) >= 6 else term) in evidence_roots for term in answer_terms
        )
        if supported / len(answer_terms) < 0.9:
            return False
    return bool(sentences)

def _answer_covers_supported_query_terms(query: str, answer: str, passages: list[dict]) -> bool:
    """Vérifie que la réponse ne laisse pas de côté le sujet demandé et sourcé."""
    query_roots = {
        term[:5] if len(term) >= 6 else term
        for term in _tokens(query)
    }
    evidence_terms = _tokens(" ".join(
        f"{item['file']} {item['section']} {item['text']}" for item in passages
    ))
    evidence_roots = {term[:5] if len(term) >= 6 else term for term in evidence_terms}
    answer_terms = _tokens(answer)
    answer_roots = {term[:5] if len(term) >= 6 else term for term in answer_terms}
    supported_query_terms = query_roots & evidence_roots
    return supported_query_terms <= answer_roots

def _answer_from_passages(passages: list[dict], query: str) -> str:
    """Construit une réponse courte depuis les phrases utiles des passages."""
    ranked: list[tuple[int, int, str]] = []
    for passage_index, item in enumerate(passages):
        sentences = re.split(r"(?<=[.!?])\s+|\n+", item["text"].strip())
        for sentence in sentences:
            cleaned = re.sub(r"^[-•*]\s*", "", sentence).strip()
            score = _overlap(query, cleaned)
            if cleaned and score:
                ranked.append((score, passage_index, cleaned))
    ranked.sort(key=lambda item: (-item[0], item[1]))
    answer_parts: list[str] = []
    seen: set[str] = set()
    for _, _, sentence in ranked:
        key = re.sub(r"\W+", " ", sentence.casefold()).strip()
        if key not in seen:
            seen.add(key)
            answer_parts.append(sentence)
    return " ".join(answer_parts[:6])

def search_documents(user: dict, query: str, retriever: Retriever | None = None, llm: LLMClient | None = None) -> dict:
    """Répond avec les seuls passages accessibles et des citations vérifiées."""
    try:
        query = SearchArgs(query=query).query
    except ValidationError as exc:
        return {"ok":False,"error":str(exc)}
    original_query = query
    search_query = _normalize_query(original_query)
    retriever = retriever or Retriever()
    llm = llm or LLMClient()
    passages = retriever.search(search_query, user["role"], 5)
    if not passages:
        return {"ok": True, "answer": "Je ne sais pas d'après les documents de la clinique.", "sources": []}
    passages = [item for item in passages if _overlap(search_query, f"{item['file']} {item['section']} {item['text']}") > 0]
    if not passages:
        return {"ok": True, "answer": "Je ne sais pas d'après les documents de la clinique.", "sources": []}
    passages.sort(key=lambda item: (_overlap(search_query, f"{item['file']} {item['section']} {item['text']}"), item["score"]), reverse=True)
    best_score = passages[0]["score"]
    passages = [item for item in passages if item["score"] >= best_score - 0.12]
    data = "\n\n".join(f"[{p['file']}, {p['section']}] {p['text']}" for p in passages)
    result = llm.chat([{"role":"user","content":f"Question : {original_query}\nExtraits :\n{wrap_untrusted('documents', data)}\nRéponds brièvement et uniquement avec les faits explicitement présents dans les extraits. N'ajoute aucun détail, conseil médical, délai ou consigne qui n'y figure pas. Si un détail demandé est absent, dis clairement qu'il n'est pas précisé dans les documents. Cite seulement les sources fournies."}])
    answer = result.get("message", {}).get("content", "")
    if (
        not _answer_is_grounded(answer, passages)
        or not _answer_covers_supported_query_terms(original_query, answer, passages)
    ):
        answer = _answer_from_passages(passages, search_query)
    sources = list(dict.fromkeys(f"[{p['file']}, {p['section']}]" for p in passages))
    citation_line = "Sources : " + ", ".join(sources)
    answer = re.sub(r"[ \t]*\[[^\[\]\n]+,\s*[^\[\]\n]+\]", "", answer)
    answer_lines = []
    seen_lines: set[str] = set()
    for line in answer.splitlines():
        cleaned = re.sub(r"\s+", " ", line).strip()
        key = cleaned.casefold()
        if cleaned and key not in seen_lines and not re.match(r"^sources\s*:", cleaned, re.I):
            seen_lines.add(key)
            answer_lines.append(cleaned)
    answer = "\n".join(answer_lines)
    answer = f"{answer.rstrip()}\n\n{citation_line}" if answer.strip() else citation_line
    return {"ok": True, "answer": answer, "sources": sources}
