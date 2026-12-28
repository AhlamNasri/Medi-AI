"""Tests de réécriture prudente des suites libres et du budget d'historique."""
import pytest

import src.agent.loop as agent_loop
from src.agent.context import bounded_history, new_context


class RewriteLLM:
    """Faux modèle limité au résultat préparé par le test."""

    def __init__(self, content=None, error=None):
        self.content = content
        self.error = error
        self.calls = []

    def chat(self, messages, tools=None):
        self.calls.append((messages, tools))
        if self.error:
            raise self.error
        return {"message": {"content": self.content}}


def _history():
    return [
        {"role": "user", "content": "Je cherche des informations sur le paiement par carte."},
        {"role": "assistant", "content": "Le paiement par carte est accepté à l'accueil."},
    ]


@pytest.mark.parametrize("role", ["patient", "secretaire", "medecin"])
def test_free_followup_is_rewritten_then_sent_to_document_route(monkeypatch, role):
    user = {"id": 1, "role": role}
    context = new_context(user)
    llm = RewriteLLM("Le paiement par carte est-il accepté à l'accueil ?")
    queries = []
    monkeypatch.setitem(
        agent_loop.FUNCTIONS,
        "search_documents",
        lambda user, query: (queries.append(query) or {"ok": True, "answer": "Oui [faq_documents.md, Paiement]"}),
    )

    result = agent_loop.run_agent(
        user,
        "Et dans ce cas ?",
        llm=llm,
        history=_history(),
        context=context,
    )

    assert result["ok"]
    assert queries == ["Le paiement par carte est-il accepté à l'accueil ?"]
    assert len(llm.calls) == 1
    assert llm.calls[0][1] == []
    assert context["document_topic"] == queries[0]


def test_rewrite_adding_a_new_specialty_requests_clarification(monkeypatch):
    user = {"id": 1, "role": "patient"}
    context = new_context(user)
    llm = RewriteLLM("Quel est le tarif de cardiologie ?")
    monkeypatch.setitem(
        agent_loop.FUNCTIONS,
        "search_documents",
        lambda user, query: (_ for _ in ()).throw(AssertionError("requête ajoutée non validée")),
    )

    result = agent_loop.run_agent(
        user,
        "Et dans ce cas ?",
        llm=llm,
        history=_history(),
        context=context,
    )

    assert result["ok"]
    assert "préciser" in result["answer"].casefold()
    assert context["document_topic"] is None


def test_rewrite_failure_keeps_original_and_requests_clarification():
    user = {"id": 1, "role": "patient"}
    llm = RewriteLLM(error=RuntimeError("Ollama indisponible"))

    result = agent_loop.run_agent(
        user,
        "Et dans ce cas ?",
        llm=llm,
        history=_history(),
        context=new_context(user),
    )

    assert result["ok"]
    assert "préciser" in result["answer"].casefold()


def test_complete_question_does_not_call_rewrite(monkeypatch):
    user = {"id": 1, "role": "patient"}
    llm = RewriteLLM("Cette réponse ne doit pas être utilisée.")
    queries = []
    monkeypatch.setitem(
        agent_loop.FUNCTIONS,
        "search_documents",
        lambda user, query: (queries.append(query) or {"ok": True, "answer": "Réponse sourcée"}),
    )

    result = agent_loop.run_agent(
        user,
        "Et comment se déroule une consultation ?",
        llm=llm,
        history=_history(),
        context=new_context(user),
    )

    assert result["ok"]
    assert queries == ["Et comment se déroule une consultation ?"]
    assert llm.calls == []


def test_history_is_limited_to_recent_messages_and_character_budget():
    history = [
        {"role": "user", "content": f"tour {index} " + ("x" * 900)}
        for index in range(12)
    ]

    limited = bounded_history(history)

    assert len(limited) <= 6
    assert sum(len(item["content"]) for item in limited) <= 2800
    assert "tour 11" in limited[-1]["content"]
