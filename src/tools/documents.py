"""Recherche documentaire avec filtrage selon le rôle."""
from src.rag.retriever import Retriever
from src.security.injection import wrap_untrusted
from src.llm.client import LLMClient
from pydantic import BaseModel, ConfigDict, Field, ValidationError
import re
import unicodedata

class SearchArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=1000)

STOP_WORDS = {"quel", "quelle", "quels", "quelles", "comment", "pourquoi", "est", "sont", "les", "des", "une", "un", "dans", "pour", "avec", "sur", "par", "que", "qui", "aux", "au", "du", "de", "la", "le", "et", "se", "en", "je", "vous", "il", "elle", "preparer", "preparation", "document", "documents", "clinique", "information", "informations", "examen", "examens"}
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
    try:
        passages = retriever.search(query, user["role"], 5)
    except Exception:
        return {"ok": False, "error": "La recherche documentaire est temporairement indisponible."}
    if not passages:
        return {"ok": True, "answer": "Je ne sais pas d'après les documents de la clinique.", "sources": []}
    passages = [item for item in passages if _overlap(query, f"{item['file']} {item['section']} {item['text']}") > 0]
    if not passages:
        return {"ok": True, "answer": "Je ne sais pas d'après les documents de la clinique.", "sources": []}
    passages.sort(key=lambda item: (_overlap(query, f"{item['file']} {item['section']} {item['text']}"), item["score"]), reverse=True)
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
    sources = list(dict.fromkeys(f"[{p['file']}, {p['section']}]" for p in passages))
    answer = re.sub(
        r"^\s*Je ne sais pas d'après les documents de la clinique\.?\s*(?:Cependant,?\s*)?",
        "",
        answer,
        flags=re.I,
    )
    if not answer.strip():
        answer = passages[0]["text"].strip()
    citation_line = "Sources : " + ", ".join(sources)
    answer = re.sub(r"\[[^\[\]]+,\s*[^\[\]]+\]", lambda match: match.group(0) if match.group(0) in sources else "", answer)
    if not any(source in answer for source in sources):
        answer = f"{answer.rstrip()}\n\n{citation_line}"
    return {"ok": True, "answer": answer, "sources": sources}
