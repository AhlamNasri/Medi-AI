"""Tests de résolution du contexte patient dans l’assistant secrétaire."""
import src.agent.loop as agent_loop


class NoCallLLM:
    """Échoue si le suivi patient quitte la route de contexte."""

    def chat(self, messages, tools=None):
        raise AssertionError("le résultat patient précédent doit être utilisé directement")


def _unique_patient_history():
    return [
        {"role": "user", "content": "Recherche le patient Amine"},
        {
            "role": "assistant",
            "content": (
                "Patient : Amine Exemple — téléphone 0600000000 (patient n° 1).\n"
                "Rendez-vous :\n"
                "- 28 décembre 2026 à 09 h 00 — Dr Karim Démo (médecine générale, confirmé, RDV n° 1)"
            ),
        },
    ]


def test_secretary_patient_followup_reuses_unique_search_result(monkeypatch):
    calls = []

    def search_patients(user, query):
        calls.append((user["role"], query))
        return {
            "ok": True,
            "items": [{
                "patient_id": 1,
                "full_name": "Amine Exemple",
                "phone": "0600000000",
                "appointments": [{
                    "appointment_id": 1,
                    "status": "active",
                    "start_at": "2026-12-28T09:00:00",
                    "doctor_name": "Dr Karim Démo",
                    "specialty": "médecine générale",
                }],
            }],
        }

    monkeypatch.setitem(agent_loop.FUNCTIONS, "search_patients", search_patients)
    result = agent_loop.run_agent(
        {"id": 2, "role": "secretaire"},
        "Donne-moi des informations sur lui",
        llm=NoCallLLM(),
        history=_unique_patient_history(),
    )

    assert calls == [("secretaire", "Amine Exemple")]
    assert "Amine Exemple" in result["answer"]
    assert "0600000000" in result["answer"]
    assert "Dr Karim Démo" in result["answer"]


def test_secretary_patient_followup_asks_when_previous_search_was_ambiguous():
    history = [
        {"role": "user", "content": "Recherche les patients Exemple"},
        {
            "role": "assistant",
            "content": (
                "Plusieurs patients correspondent. Lequel souhaitez-vous sélectionner ?\n"
                "- Amine Exemple — téléphone 0600000000 (patient n° 1)\n"
                "- Sara Exemple — téléphone 0600000000 (patient n° 2)"
            ),
        },
    ]

    result = agent_loop.run_agent(
        {"id": 2, "role": "secretaire"},
        "Donne-moi des informations sur lui",
        llm=NoCallLLM(),
        history=history,
    )

    assert "plusieurs patients" in result["answer"].casefold()
    assert "Précisez son nom" in result["answer"]


def test_secretary_cannot_use_patient_followup_to_request_medical_record(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("l’outil de dossier ne doit pas être appelé pour le secrétariat")

    monkeypatch.setitem(agent_loop.FUNCTIONS, "summarize_record", forbidden)
    result = agent_loop.run_agent(
        {"id": 2, "role": "secretaire"},
        "Donne-moi son dossier médical",
        llm=NoCallLLM(),
        history=_unique_patient_history(),
    )

    assert "réservé aux médecins" in result["answer"]
