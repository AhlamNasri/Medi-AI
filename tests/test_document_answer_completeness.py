"""Vérifie la conservation du sujet demandé dans les réponses documentaires."""
from src.tools.documents import search_documents


class FixedRetriever:
    def __init__(self, passage: dict):
        self.passage = passage

    def search(self, query: str, role: str, top_k: int) -> list[dict]:
        return [self.passage]


class OmittingLLM:
    def chat(self, messages: list[dict]) -> dict:
        return {"message": {"content": "Les patients gèrent leurs rendez-vous depuis leur compte."}}


def test_document_answer_keeps_a_supported_action_omitted_by_the_llm() -> None:
    passage = {
        "text": "Contactez l'accueil dès que possible pour déplacer ou annuler un rendez-vous. Les patients peuvent gérer uniquement leurs propres rendez-vous depuis leur compte.",
        "file": "faq_rendez_vous.md",
        "section": "Modifier ou annuler",
        "score": 0.9,
        "access": "public",
    }

    result = search_documents(
        {"role": "patient"},
        "Comment déplacer mon rendez-vous ?",
        retriever=FixedRetriever(passage),
        llm=OmittingLLM(),
    )

    assert "Contactez l'accueil" in result["answer"]
    assert "déplacer" in result["answer"]
    assert "[faq_rendez_vous.md, Modifier ou annuler]" in result["answer"]
