"""Tests de la reprise du sujet documentaire depuis l’état structuré."""
import pytest

import src.agent.loop as agent_loop
from src.agent.context import new_context, update_from_tool


class NoCallLLM:
    """Échoue si une question documentaire part vers le modèle."""

    def chat(self, messages, tools=None):
        raise AssertionError("la question documentaire doit rester sur la route RAG")


@pytest.mark.parametrize("role", ["patient", "secretaire", "medecin"])
def test_document_followup_keeps_previous_topic_for_all_roles(monkeypatch, role):
    user = {"id": 5, "role": role}
    context = new_context(user)
    queries = []

    def search_documents(user, query):
        queries.append(query)
        return {"ok": True, "answer": "Réponse documentée [tarifs.pdf, Consultations]"}

    monkeypatch.setitem(agent_loop.FUNCTIONS, "search_documents", search_documents)
    first = agent_loop.run_agent(
        user,
        "Quel est le tarif de consultation ?",
        llm=NoCallLLM(),
        context=context,
    )
    followup = agent_loop.run_agent(
        user,
        "Et pour la cardiologie ?",
        llm=NoCallLLM(),
        context=context,
    )

    assert first["ok"] and followup["ok"]
    assert queries == [
        "Quel est le tarif de consultation ?",
        "Quel est le tarif de consultation cardiologie",
    ]
    assert context["document_topic"] == queries[-1]


def test_complete_document_question_is_not_rewritten(monkeypatch):
    user = {"id": 5, "role": "patient"}
    context = new_context(user)
    update_from_tool(
        context,
        user,
        "search_documents",
        {"query": "Quel est le tarif de consultation ?"},
        {"ok": True, "answer": "Réponse documentée"},
    )
    queries = []
    monkeypatch.setitem(
        agent_loop.FUNCTIONS,
        "search_documents",
        lambda user, query: (queries.append(query) or {"ok": True, "answer": "Réponse"}),
    )

    result = agent_loop.run_agent(
        user,
        "Et comment se déroule une consultation ?",
        llm=NoCallLLM(),
        context=context,
    )

    assert result["ok"]
    assert queries == ["Et comment se déroule une consultation ?"]


def test_failed_document_search_does_not_replace_last_topic():
    user = {"id": 5, "role": "patient"}
    context = new_context(user)
    context["document_topic"] = "Quel est le tarif de consultation ?"

    update_from_tool(
        context,
        user,
        "search_documents",
        {"query": "question inconnue"},
        {"ok": False, "error": "index indisponible"},
    )

    assert context["document_topic"] == "Quel est le tarif de consultation ?"
