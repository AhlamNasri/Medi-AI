"""Recherche documentaire avec filtrage selon le rôle."""
from src.rag.retriever import Retriever
from src.security.injection import wrap_untrusted
from src.llm.client import LLMClient
from pydantic import BaseModel, ConfigDict, Field, ValidationError
import re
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
        passages = retriever.search(query, user["role"], 5)
    except Exception:
        log_event("rag_retrieval", False, (perf_counter() - retrieval_started) * 1000)
        return {"ok": False, "error": "La recherche documentaire est temporairement indisponible."}
    log_event("rag_retrieval", True, (perf_counter() - retrieval_started) * 1000, passages=len(passages))
    if not passages:
        return {"ok": True, "answer": "Je ne sais pas d'après les documents de la clinique.", "sources": []}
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
