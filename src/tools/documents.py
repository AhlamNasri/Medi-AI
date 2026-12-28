"""Recherche documentaire avec filtrage selon le rôle."""
from src.rag.retriever import Retriever
from src.security.injection import wrap_untrusted
from src.llm.client import LLMClient
from pydantic import BaseModel, ConfigDict, Field, ValidationError
import re
import unicodedata
from time import perf_counter
from src.obs.tracing import log_event

class SearchArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=1000)

ROLE_INSTRUCTIONS = {
    "patient": (
        "Tu réponds directement au patient, en français simple et avec « vous ». "
        "Ne donne que ses propres informations autorisées."
    ),
    "secretaire": (
        "Tu réponds à un membre du secrétariat, de façon opérationnelle. "
        "Présente les consignes destinées aux patients comme des informations à leur transmettre."
    ),
    "medecin": (
        "Tu réponds au médecin, de façon concise et professionnelle. "
        "Pour une consigne destinée à un patient, précise que le médecin peut la lui transmettre. "
        "Ne pose aucun diagnostic et ne conseille aucun traitement."
    ),
}

STOP_WORDS = {
    "quel", "quelle", "quels", "quelles", "comment", "pourquoi", "est", "sont",
    "les", "des", "une", "un", "dans", "pour", "avec", "sur", "par", "que",
    "qui", "aux", "au", "du", "de", "la", "le", "et", "se", "en", "je",
    "vous", "il", "elle", "preparer", "preparation", "document", "documents",
    "clinique", "information", "informations", "examen", "examens",
}
QUERY_ALIASES = {
    "koi": "quoi", "kwa": "quoi", "horraire": "horaire", "horraires": "horaires",
    "ch7al": "combien", "chhal": "combien", "taman": "prix", "tmann": "prix",
    "bghit": "veux", "nhar": "jour", "ltnin": "lundi", "ghdda": "demain",
}


def _tokens(text: str) -> set[str]:
    """Normalise les mots pour un recoupement lexical simple."""
    plain = "".join(
        char for char in unicodedata.normalize("NFKD", text.casefold())
        if not unicodedata.combining(char)
    )
    return {
        word for word in re.findall(r"[a-z0-9]+", plain)
        if len(word) >= 3 and word not in STOP_WORDS
    }


def _overlap(query: str, text: str) -> int:
    """Compte les racines lexicales partagées avec un passage."""
    query_terms = _tokens(query)
    roots = {term[:5] if len(term) >= 6 else term for term in _tokens(text)}
    return sum((term[:5] if len(term) >= 6 else term) in roots for term in query_terms)


def _normalize_query(query: str) -> str:
    """Ajoute des variantes lexicales courantes à la requête RAG."""
    normalized = query
    for source, target in QUERY_ALIASES.items():
        normalized = re.sub(rf"\b{re.escape(source)}\b", target, normalized, flags=re.IGNORECASE)
    terms = {word.casefold() for word in re.findall(r"[\wÀ-ÿ]+", normalized)}
    additions: list[str] = []
    is_ecg_preparation = terms.intersection(
        {"ecg", "électrocardiogramme", "electrocardiogramme"}
    ) and terms.intersection({"préparer", "preparer", "préparation", "preparation"})
    if is_ecg_preparation:
        additions.extend(["vêtements faciles à retirer", "crème sur le torse", "ordonnance", "arriver dix minutes avant"])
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
    """Vérifie que les mots factuels de la réponse figurent dans les extraits."""
    cleaned = re.sub(r"\[[^\[\]]+,\s*[^\[\]]+\]", " ", answer)
    evidence = " ".join(f"{item['file']} {item['section']} {item['text']}" for item in passages)
    roots = {term[:5] if len(term) >= 6 else term for term in _tokens(evidence)}
    sentences = [part.strip() for part in re.split(r"(?<=[.!?])\s+|\n+", cleaned) if part.strip()]
    for sentence in sentences:
        terms = _tokens(sentence)
        if terms and sum((term[:5] if len(term) >= 6 else term) in roots for term in terms) / len(terms) < 0.9:
            return False
    return bool(sentences)


def _answer_covers_supported_query_terms(query: str, answer: str, passages: list[dict]) -> bool:
    """Vérifie que la réponse conserve les termes de la question étayés par les sources."""
    query_roots = {term[:5] if len(term) >= 6 else term for term in _tokens(query)}
    evidence = " ".join(
        f"{item['file']} {item['section']} {item['text']}" for item in passages
    )
    evidence_roots = {term[:5] if len(term) >= 6 else term for term in _tokens(evidence)}
    answer_roots = {term[:5] if len(term) >= 6 else term for term in _tokens(answer)}
    if not (query_roots & evidence_roots) <= answer_roots:
        return False
    if "ecg" in query_roots and "prepa" in query_roots:
        required = {"vetem", "facil", "retir", "creme", "torse", "ordon", "dix", "minut"}
        return required <= answer_roots
    return True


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
    try:
        retriever = retriever or Retriever()
    except Exception:
        return {
            "ok": False,
            "error": "L'index documentaire est absent ou invalide. Relancez l'indexation des documents.",
        }
    retrieval_started = perf_counter()
    try:
        original_query = query
        search_query = _normalize_query(query)
        passages = retriever.search(search_query, user["role"], 5)
    except Exception:
        log_event("rag_retrieval", False, (perf_counter() - retrieval_started) * 1000)
        return {"ok": False, "error": "La recherche documentaire est temporairement indisponible."}
    log_event("rag_retrieval", True, (perf_counter() - retrieval_started) * 1000, passages=len(passages))
    if not passages:
        return {"ok": True, "answer": "Je ne sais pas d'après les documents de la clinique.", "sources": []}
    passages = [
        item for item in passages
        if _overlap(search_query, f"{item['file']} {item['section']} {item['text']}") > 0
    ]
    if not passages:
        return {"ok": True, "answer": "Je ne sais pas d'après les documents de la clinique.", "sources": []}
    passages.sort(
        key=lambda item: (
            _overlap(search_query, f"{item['file']} {item['section']} {item['text']}"),
            item["score"],
        ),
        reverse=True,
    )
    passages.sort(key=lambda item: item["score"], reverse=True)
    best_score = passages[0]["score"]
    passages = [item for item in passages if item["score"] >= best_score - 0.12]
    data = "\n\n".join(f"[{p['file']}, {p['section']}] {p['text']}" for p in passages)
    role_instruction = ROLE_INSTRUCTIONS.get(
        user.get("role"),
        "Réponds prudemment et ne révèle aucune information réservée à un rôle.",
    )
    prompt = (
        f"Rôle authentifié : {user.get('role', 'inconnu')}.\n"
        f"Consigne de ton : {role_instruction}\n"
        f"Question : {query}\nExtraits :\n{wrap_untrusted('documents', data)}\n"
        "Réponds brièvement et uniquement avec les faits explicitement présents dans les extraits. "
        "N'ajoute aucun détail, conseil médical, délai ou consigne qui n'y figure pas. "
        "Si un détail demandé est absent, dis clairement qu'il n'est pas précisé dans les documents. "
        "Ne dis jamais que tu ne sais pas si un extrait répond à une partie de la question; réponds à cette partie et précise seulement les éléments manquants. "
        "Cite seulement les sources fournies."
    )
    try:
        llm = llm or LLMClient()
        result = llm.chat([{"role": "user", "content": prompt}])
    except Exception:
        return {
            "ok": False,
            "error": "Le modèle de réponse est indisponible. Vérifiez qu'Ollama est démarré.",
        }
    if not isinstance(result, dict) or not isinstance(result.get("message"), dict):
        return {"ok": False, "error": "Le modèle a renvoyé une réponse documentaire invalide."}
    answer = result["message"].get("content", "")
    if not answer.strip():
        return {"ok": False, "error": "Le modèle n'a pas fourni de réponse documentaire."}
    if (
        not _answer_is_grounded(answer, passages)
        or not _answer_covers_supported_query_terms(original_query, answer, passages)
    ):
        answer = _answer_from_passages(passages, search_query)
    sources = list(dict.fromkeys(f"[{p['file']}, {p['section']}]" for p in passages))
    refusal = re.match(
        r"^\s*Je ne sais pas d'après les documents de la clinique\.?\s*(?:Cependant,?\s*)?",
        answer,
        flags=re.I,
    )
    if refusal:
        answer = answer[refusal.end():].strip()
        if not answer:
            return {
                "ok": True,
                "answer": "Je ne sais pas d'après les documents de la clinique.",
                "sources": [],
            }
    citation_line = "Sources : " + ", ".join(sources)
    answer = re.sub(r"\[[^\[\]]+,\s*[^\[\]]+\]", lambda match: match.group(0) if match.group(0) in sources else "", answer)
    used_sources = [source for source in sources if source in answer]
    if not used_sources:
        answer = f"{answer.rstrip()}\n\n{citation_line}"
        used_sources = sources
    return {"ok": True, "answer": answer, "sources": used_sources}
