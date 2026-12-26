"""Vérifie la recherche tolérante et le refus des faits non sourcés."""
from src.tools.documents import _normalize_query, search_documents


class FixedRetriever:
    def __init__(self, passage):
        self.passage = passage
        self.queries = []

    def search(self, query, role, top_k):
        self.queries.append(query)
        return [self.passage]


class FixedLLM:
    def __init__(self, answer):
        self.answer = answer
        self.messages = []

    def chat(self, messages):
        self.messages.append(messages)
        return {"message": {"content": self.answer}}


def test_typo_and_darija_vocabulary_are_normalized_without_phrase_rules() -> None:
    typo_query = _normalize_query("C'est koi les horraires samedi ?")
    darija_query = _normalize_query("ch7al taman cardiologue")
    assert "quoi" in typo_query and "horaires" in typo_query
    assert "combien" in darija_query and "prix" in darija_query and "cardiologue" in darija_query


def test_misspelled_hours_question_reaches_the_matching_document() -> None:
    passage = {
        "text": "La clinique est ouverte le samedi de 09 h 00 à 13 h 00.",
        "file": "faq_horaires.md", "section": "Horaires d'ouverture", "score": 0.9, "access": "public",
    }
    retriever = FixedRetriever(passage)
    result = search_documents(
        {"role": "patient"},
        "C'est koi les horraires samedi ?",
        retriever=retriever,
        llm=FixedLLM("La clinique est ouverte le samedi de 09 h 00 à 13 h 00."),
    )
    assert "horaires" in retriever.queries[0]
    assert "09 h 00 à 13 h 00" in result["answer"]
    assert "[faq_horaires.md, Horaires d'ouverture]" in result["answer"]


def test_darija_price_question_reaches_the_tariff_source() -> None:
    passage = {
        "text": "Cardiologie : 350 dirhams.",
        "file": "tarifs_clinique.pdf", "section": "Introduction", "score": 0.9, "access": "public",
    }
    retriever = FixedRetriever(passage)
    result = search_documents(
        {"role": "patient"},
        "ch7al taman cardiologue",
        retriever=retriever,
        llm=FixedLLM("Cardiologie : 350 dirhams."),
    )
    assert "combien" in retriever.queries[0] and "prix" in retriever.queries[0]
    assert "350 dirhams" in result["answer"]
    assert "[tarifs_clinique.pdf, Introduction]" in result["answer"]


def test_payment_query_searches_payment_terms_and_keeps_source_text() -> None:
    passage = {
        "text": "Le paiement se fait à l'accueil par carte ou espèces.",
        "file": "tarifs.md", "section": "Paiement", "score": 0.9, "access": "public",
    }
    retriever = FixedRetriever(passage)
    result = search_documents(
        {"role": "patient"},
        "Comment payer la consultation ?",
        retriever=retriever,
        llm=FixedLLM("Le paiement se fait à l'accueil par carte ou espèces."),
    )
    assert "paiement" in retriever.queries[0]
    assert "carte" in retriever.queries[0]
    assert "par carte ou espèces" in result["answer"]
    assert "[tarifs.md, Paiement]" in result["answer"]


def test_unsupported_insurance_claim_is_replaced_with_the_document_excerpt() -> None:
    passage = {
        "text": "Apportez votre carte d'assurance si vous en avez une.",
        "file": "faq_documents.md", "section": "Première visite", "score": 0.9, "access": "public",
    }
    for unsupported in (
        "L'assurance est acceptée et remboursée à 80 %.",
        "Assurance carte couverture prise en charge n'est pas mentionnée.",
    ):
        model = FixedLLM(unsupported)
        result = search_documents(
            {"role": "patient"},
            "L'assurance est-elle acceptée ?",
            retriever=FixedRetriever(passage),
            llm=model,
        )
        prompt_question = model.messages[0][0]["content"].split("Extraits :", 1)[0]
        assert "Question : L'assurance est-elle acceptée ?" in prompt_question
        assert "prise en charge" not in prompt_question
        assert "acceptée" not in result["answer"]
        assert "remboursée" not in result["answer"]
        assert "prise en charge" not in result["answer"]
        assert "carte d'assurance" in result["answer"]
        assert "[faq_documents.md, Première visite]" in result["answer"]
