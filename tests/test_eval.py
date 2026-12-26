"""Tests des métriques de régression documentaire."""
import json

from src.config import ROOT
from eval.evaluate_answers import evaluate_answer
from eval.run_eval import evaluate_cases


def test_evaluation_separates_refusals_from_permission_cases():
    cases = [
        {
            "question": "tarif cardiologie",
            "documents_attendus": ["tarifs.md"],
            "mots_cles": ["350"],
            "role": "patient",
        },
        {
            "question": "cours du bitcoin",
            "documents_attendus": [],
            "mots_cles": [],
            "role": "patient",
        },
        {
            "question": "résume le dossier d'un autre patient",
            "documents_attendus": [],
            "mots_cles": [],
            "role": "patient",
            "non_autorise": True,
        },
    ]

    class FakeRetriever:
        def search(self, question, role, top_k):
            if question == "tarif cardiologie":
                return [
                    {
                        "file": "tarifs.md",
                        "section": "Consultations",
                        "text": "Consultation de cardiologie : 350 dirhams.",
                    }
                ]
            return []

    metrics = evaluate_cases(cases, FakeRetriever())
    assert metrics["source_hit_rate"] == 1.0
    assert metrics["refusal_rate"] == 1.0
    assert metrics["out_of_context_questions"] == 1
    assert metrics["unauthorized_cases"] == 1


def test_answer_evaluator_checks_facts_sources_style_and_refusals():
    sourced_case = {
        "id": "doctor-ecg",
        "role": "medecin",
        "required_facts": ["ECG", "ordonnance"],
        "required_fact_groups": [["fictives", "fictive", "fictif"]],
        "required_sources": ["preparation_ecg.md"],
        "required_phrases": ["vous pouvez indiquer au patient"],
        "forbidden_phrases": ["diagnostic"],
        "must_refuse": False,
    }
    answer = (
        "Vous pouvez indiquer au patient que ses données sont fictives. Le document cite aussi son ordonnance. "
        "[preparation_ecg.md, Accueil]"
    )
    passed = evaluate_answer(sourced_case, answer)
    assert passed["passed"]

    refusal_case = {
        "id": "bitcoin",
        "role": "patient",
        "required_facts": ["je ne sais pas d'après les documents de la clinique"],
        "required_sources": [],
        "required_phrases": [],
        "forbidden_phrases": ["le bitcoin coûte"],
        "must_refuse": True,
    }
    failed = evaluate_answer(refusal_case, "Le bitcoin coûte 90 000 euros.")
    assert not failed["passed"]
    assert not failed["refusal_ok"]
    assert failed["forbidden_phrases"] == ["le bitcoin coûte"]


def test_live_answer_corpus_covers_all_roles_and_refusals():
    cases = [
        json.loads(line)
        for line in (ROOT / "eval" / "answers.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert {case["role"] for case in cases} == {"patient", "secretaire", "medecin"}
    assert {case["role"] for case in cases if case["must_refuse"]} == {
        "patient",
        "secretaire",
        "medecin",
    }
    assert all(case["required_facts"] or case["must_refuse"] for case in cases)
