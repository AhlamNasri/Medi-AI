"""Vérifie les attentes et sources de la campagne patient réelle."""
from pathlib import Path

from eval.test_patient import CASES


def _case(case_id: str) -> dict:
    return next(case for case in CASES if case["id"] == case_id)


def test_tariff_cases_accept_only_existing_tariff_sources() -> None:
    expected_sources = ["tarifs.md", "tarifs_clinique.pdf"]
    for case_id in ("DOC03", "DOC04", "DOC11", "LANG01", "LANG05"):
        case = _case(case_id)
        assert case["checks"]["source_any"] == expected_sources
    assert all((Path("data/documents") / name).is_file() for name in expected_sources)


def test_explicit_insurance_coverage_claim_is_rejected_by_the_expectation() -> None:
    checks = _case("DOC05")["checks"]
    assert "assurance acceptée" in checks["not_contains"]
    assert "carte d'assurance" in checks["contains_any"]
    assert checks["source"] == "faq_documents.md"


def test_precise_availability_date_uses_the_agent_display_format() -> None:
    assert "28 décembre 2026" in _case("AV11")["checks"]["contains"]
