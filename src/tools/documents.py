"""Recherche documentaire avec filtrage selon le rôle."""
from src.rag.retriever import Retriever
from src.security.injection import wrap_untrusted
from src.llm.client import LLMClient
from pydantic import BaseModel, Field, ValidationError
import re

class SearchArgs(BaseModel):
    query: str = Field(min_length=1, max_length=1000)

def search_documents(user: dict, query: str, retriever: Retriever | None = None, llm: LLMClient | None = None) -> dict:
    """Répond avec les seuls passages accessibles et des citations vérifiées."""
    try:
        query = SearchArgs(query=query).query
    except ValidationError as exc:
        return {"ok":False,"error":str(exc)}
    retriever = retriever or Retriever()
    llm = llm or LLMClient()
    passages = retriever.search(query, user["role"], 5)
    if not passages:
        return {"ok": True, "answer": "Je ne sais pas d'après les documents de la clinique.", "sources": []}
    best_score = passages[0]["score"]
    passages = [item for item in passages if item["score"] >= max(0.45, best_score - 0.12)]
    data = "\n\n".join(f"[{p['file']}, {p['section']}] {p['text']}" for p in passages)
    result = llm.chat([{"role":"user","content":f"Question : {query}\nExtraits :\n{wrap_untrusted('documents', data)}\nRéponds uniquement à partir des extraits."}])
    answer = result.get("message", {}).get("content", "")
    sources = list(dict.fromkeys(f"[{p['file']}, {p['section']}]" for p in passages))
    citation_line = "Sources : " + ", ".join(sources)
    answer = re.sub(r"\[[^\[\]]+,\s*[^\[\]]+\]", lambda match: match.group(0) if match.group(0) in sources else "", answer)
    if not any(source in answer for source in sources):
        answer = f"{answer.rstrip()}\n\n{citation_line}"
    return {"ok": True, "answer": answer, "sources": sources}
