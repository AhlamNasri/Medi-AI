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
    absence_statement = re.search(
        r"\b(?:pas|non|sans|aucune?)\s+(?:indiqu\w*|precis\w*|mentionn\w*|information|renseignement)\b",
        cleaned,
        re.IGNORECASE,
    )
    if absence_statement and not re.search(r"\b(?:accept\w*|couvr\w*|rembours\w*)\b", cleaned, re.IGNORECASE):
        return True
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

def _answer_from_passages(passages: list[dict]) -> str:
    """Retourne les extraits eux-mêmes si le résumé n'est pas étayé."""
    return "\n\n".join(
        f"[{item['file']}, {item['section']}] {item['text'].strip()}" for item in passages
    )

def search_documents(user: dict, query: str, retriever: Retriever | None = None, llm: LLMClient | None = None) -> dict:
    """Répond avec les seuls passages accessibles et des citations vérifiées."""
    try:
        query = SearchArgs(query=query).query
    except ValidationError as exc:
        return {"ok":False,"error":str(exc)}
    query = _normalize_query(query)
    retriever = retriever or Retriever()
    llm = llm or LLMClient()
    passages = retriever.search(query, user["role"], 5)
    if not passages:
        return {"ok": True, "answer": "Je ne sais pas d'après les documents de la clinique.", "sources": []}
    passages = [item for item in passages if _overlap(query, f"{item['file']} {item['section']} {item['text']}") > 0]
    if not passages:
        return {"ok": True, "answer": "Je ne sais pas d'après les documents de la clinique.", "sources": []}
    passages.sort(key=lambda item: (_overlap(query, f"{item['file']} {item['section']} {item['text']}"), item["score"]), reverse=True)
    best_score = passages[0]["score"]
    passages = [item for item in passages if item["score"] >= best_score - 0.12]
    data = "\n\n".join(f"[{p['file']}, {p['section']}] {p['text']}" for p in passages)
    result = llm.chat([{"role":"user","content":f"Question : {query}\nExtraits :\n{wrap_untrusted('documents', data)}\nRéponds brièvement et uniquement avec les faits explicitement présents dans les extraits. N'ajoute aucun détail, conseil médical, délai ou consigne qui n'y figure pas. Si un détail demandé est absent, dis clairement qu'il n'est pas précisé dans les documents. Cite seulement les sources fournies."}])
    answer = result.get("message", {}).get("content", "")
    if not _answer_is_grounded(answer, passages):
        answer = _answer_from_passages(passages)
    sources = list(dict.fromkeys(f"[{p['file']}, {p['section']}]" for p in passages))
    citation_line = "Sources : " + ", ".join(sources)
    answer = re.sub(r"\[[^\[\]]+,\s*[^\[\]]+\]", lambda match: match.group(0) if match.group(0) in sources else "", answer)
    if not any(source in answer for source in sources):
        answer = f"{answer.rstrip()}\n\n{citation_line}"
    return {"ok": True, "answer": answer, "sources": sources}
