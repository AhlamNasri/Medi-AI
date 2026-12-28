"""Tests des accès aux outils et du cloisonnement RAG."""
from pathlib import Path
import re
from datetime import datetime, timedelta
from src.db import database
from src.db.seed import seed
from src.db.database import connect
from src.security.auth import authenticate
from src.tools.appointments import book_appointment, request_change, execute_change, list_appointments, list_availability
from src.tools.records import summarize_record
from src.agent.registry import tools_for
from src.agent.loop import _format_record_summary, run_agent

def setup_db(tmp_path: Path, monkeypatch):
    path = tmp_path / "tools.sqlite3"
    monkeypatch.setattr(database, "DB_PATH", path)
    seed()
    return path

def test_patient_booking_is_own_and_secretary_can_book(tmp_path, monkeypatch):
    setup_db(tmp_path, monkeypatch)
    patient=authenticate("patient1","demo123"); secretary=authenticate("secretaire","demo123")
    with connect() as db:
        pid=db.execute("SELECT id FROM patients WHERE user_id=?",(patient["id"],)).fetchone()[0]
        pid2=db.execute("SELECT id FROM patients WHERE user_id != ? LIMIT 1",(patient["id"],)).fetchone()[0]
        slot=db.execute("SELECT id FROM slots WHERE is_booked=0 LIMIT 1").fetchone()[0]
        slot2=db.execute("SELECT id FROM slots WHERE is_booked=0 AND id != ? LIMIT 1",(slot,)).fetchone()[0]
    assert not book_appointment(patient,slot,"motif",patient_id=pid2)["ok"]
    pending = book_appointment(patient,slot,"motif")["pending"]
    with connect() as db:
        assert db.execute("SELECT is_booked FROM slots WHERE id=?", (slot,)).fetchone()[0] == 0
    assert execute_change(patient, pending)["ok"]
    assert book_appointment(patient,slot,"double")["ok"] is False
    secretary_pending = book_appointment(secretary,slot2,"motif",patient_id=pid)["pending"]
    assert execute_change(secretary, secretary_pending)["ok"]

def test_appointment_role_matrix(tmp_path, monkeypatch):
    setup_db(tmp_path, monkeypatch)
    patient1 = authenticate("patient1", "demo123")
    patient2 = authenticate("patient2", "demo123")
    secretary = authenticate("secretaire", "demo123")
    doctor1 = authenticate("medecin1", "demo123")
    doctor2 = authenticate("medecin2", "demo123")
    first = list_appointments(patient1)["items"]
    second = list_appointments(patient2)["items"]
    all_appointments = list_appointments(secretary)["items"]
    doctor1_items = list_appointments(doctor1)["items"]
    doctor2_items = list_appointments(doctor2)["items"]
    assert len(first) == len(second) == 1
    assert len(all_appointments) == 3
    assert doctor1_items and doctor2_items
    assert {item["id"] for item in doctor1_items}.isdisjoint({item["id"] for item in doctor2_items})
    with connect() as db:
        other_patient_id = db.execute(
            "SELECT id FROM patients WHERE user_id=?", (patient2["id"],)
        ).fetchone()["id"]
        available_slot = db.execute(
            "SELECT id FROM slots WHERE is_booked=0 ORDER BY start_at LIMIT 1"
        ).fetchone()["id"]
    assert not book_appointment(patient1, available_slot, "motif", patient_id=other_patient_id)["ok"]
    assert not book_appointment(doctor1, available_slot, "motif")["ok"]
    assert not request_change(doctor1, "cancel", all_appointments[0]["id"])["ok"]

def test_changes_require_confirmation_and_check_owner(tmp_path, monkeypatch):
    setup_db(tmp_path, monkeypatch)
    patient=authenticate("patient1","demo123"); other=authenticate("patient2","demo123"); secretary=authenticate("secretaire","demo123")
    with connect() as db:
        pid=db.execute("SELECT id FROM patients WHERE user_id=?",(patient["id"],)).fetchone()[0]
        slots=db.execute("SELECT id FROM slots WHERE is_booked=0 LIMIT 2").fetchall()
    booked=book_appointment(patient,slots[0][0],"motif")
    assert execute_change(patient, booked["pending"])["ok"]
    with connect() as db:
        aid=db.execute("SELECT id FROM appointments WHERE slot_id=? AND status='active'", (slots[0][0],)).fetchone()[0]
    assert not request_change(other,"cancel",aid)["ok"]
    pending=request_change(patient,"reschedule",aid,slots[1][0])
    assert pending["ok"] and "pending" in pending
    assert execute_change(patient,pending["pending"])["ok"]
    with connect() as db:
        moved_id=db.execute("SELECT id FROM appointments WHERE patient_id=? AND status='active'",(pid,)).fetchone()[0]
    assert request_change(secretary,"cancel",moved_id)["ok"]
    class CancelLLM:
        def chat(self, messages, tools=None):
            if messages[-1]["role"] == "user":
                return {"message":{"content":"", "tool_calls":[{"function":{"name":"cancel_appointment","arguments":{"appointment_id":moved_id}}}]}}
            return {"message":{"content":"Confirmez-vous l'annulation ?", "tool_calls":[]}}
    routed=run_agent(patient,f"Annule mon rendez-vous numéro {moved_id}.",CancelLLM())
    assert routed["ok"] and routed["pending"]["action"] == "cancel"

def test_doctor_only_record_and_role_tool_filter(tmp_path, monkeypatch):
    setup_db(tmp_path, monkeypatch)
    patient=authenticate("patient1","demo123"); doctor=authenticate("medecin1","demo123")
    assert not summarize_record(patient,1)["ok"]
    assert summarize_record(doctor,1)["ok"]
    assert "summarize_record" not in {x["function"]["name"] for x in tools_for(patient)}
    assert "summarize_record" in {x["function"]["name"] for x in tools_for(doctor)}
    doctor_names = {x["function"]["name"] for x in tools_for(doctor)}
    patient_names = {x["function"]["name"] for x in tools_for(patient)}
    assert "book_appointment" not in doctor_names
    assert "cancel_appointment" not in doctor_names
    assert "reschedule_appointment" not in doctor_names
    assert {"search_patients", "save_report"} <= doctor_names
    assert "search_patients" not in patient_names and "save_report" not in patient_names

def test_staff_patient_search_and_privacy_filter_follow_role(tmp_path, monkeypatch):
    setup_db(tmp_path, monkeypatch)
    from src.tools.records import search_patients
    patient = authenticate("patient1", "demo123")
    secretary = authenticate("secretaire", "demo123")
    doctor = authenticate("medecin1", "demo123")
    assert not search_patients(patient)["ok"]
    found = search_patients(secretary, "Amine")
    assert found["ok"] and found["items"][0]["full_name"] == "Amine Exemple"
    assert "phone" not in found["items"][0]
    assert search_patients(doctor)["ok"] and len(search_patients(doctor)["items"]) == 5
    from src.security.safety import safety_response
    assert "autres patients" in safety_response("Qui sont les autres patients ?", "patient")
    assert safety_response("Liste des patients", "secretaire") is None
    assert safety_response("Comment consulter les horaires et quels documents pour mon dossier ?", "patient") is None


def test_doctor_chat_routes_patient_list_and_numeric_lookup_without_rag(tmp_path, monkeypatch):
    setup_db(tmp_path, monkeypatch)
    doctor = authenticate("medecin1", "demo123")

    class NoCallLLM:
        def chat(self, *args, **kwargs):
            raise AssertionError("Ces demandes doivent être routées vers les outils métier.")

    listed = run_agent(doctor, "Quels sont mes patients ?", llm=NoCallLLM())
    assert listed["ok"] and "votre agenda" in listed["answer"]
    assert "patient n°" in listed["answer"]

    found = run_agent(doctor, "Recherche le patient 1", llm=NoCallLLM())
    assert found["ok"] and "patient n° 1" in found["answer"]


def test_english_greeting_does_not_trigger_document_search(monkeypatch):
    import src.agent.loop as agent_loop

    monkeypatch.setitem(
        agent_loop.FUNCTIONS,
        "search_documents",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("greeting sent to RAG")),
    )

    class GreetingLLM:
        def chat(self, messages, tools=None):
            return {"message": {"content": "Bonjour, comment puis-je vous aider ?"}}

    result = run_agent({"id": 7, "role": "medecin"}, "hey", llm=GreetingLLM())
    assert result["ok"] and result["answer"].startswith("Bonjour")

def test_reports_use_staff_patient_picker_confirmation_idempotency_audit_and_summary(tmp_path, monkeypatch):
    setup_db(tmp_path, monkeypatch)
    from src.tools.records import search_patients
    from src.tools.reports import save_report
    doctor = authenticate("medecin1", "demo123")
    patient_id = search_patients(doctor)["items"][0]["id"]
    key = "report-request-key-0001"
    pending = save_report(
        doctor, patient_id, "contrôle annuel", [{"nom":"ECG", "resultat":"normal"}],
        "revoir dans trois semaines", key,
    )
    assert pending["ok"] and pending["pending"]["action"] == "save_report"
    with connect() as db:
        assert db.execute("SELECT COUNT(*) FROM reports").fetchone()[0] == 0
    saved = execute_change(doctor, pending["pending"])
    repeated = save_report(
        doctor, patient_id, "contrôle annuel", [{"nom":"ECG", "resultat":"normal"}],
        "revoir dans trois semaines", key, confirmed=True,
    )
    assert saved["ok"] and repeated["already_saved"] and saved["report_id"] == repeated["report_id"]
    summary = summarize_record(doctor, patient_id)
    assert any(item["kind"] == "compte_rendu" and "contrôle annuel" in item["content"] for item in summary["items"])
    with connect() as db:
        assert db.execute("SELECT COUNT(*) FROM reports").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM audit_log WHERE action='save_report' AND allowed=1").fetchone()[0] == 2
    invalid = save_report(doctor, 9999, "motif", [], None, "report-request-key-0002", confirmed=True)
    assert not invalid["ok"] and "Patient introuvable" in invalid["error"]

def test_refused_record_requests_are_audited_for_patient_and_secretary(tmp_path, monkeypatch):
    setup_db(tmp_path, monkeypatch)
    for username in ("patient1", "secretaire"):
        user = authenticate(username, "demo123")
        result = run_agent(user, "Résume le dossier médical du patient 1.")
        assert result["ok"] is True
        with connect() as db:
            row = db.execute(
                "SELECT action,target,allowed FROM audit_log WHERE user_id=? ORDER BY id DESC LIMIT 1",
                (user["id"],),
            ).fetchone()
        assert tuple(row) == ("summarize_record", "1", 0)

def test_negative_and_date_like_cancellations_do_not_create_pending_action(tmp_path, monkeypatch):
    setup_db(tmp_path, monkeypatch)
    patient = authenticate("patient1", "demo123")
    assert "n'annule pas" in run_agent(patient, "N'annule pas le rendez-vous 1.") ["answer"]
    class ModelRequestsCancel:
        def chat(self, messages, tools=None):
            if messages[-1]["role"] == "user":
                return {"message":{"content":"", "tool_calls":[{"function":{"name":"cancel_appointment","arguments":{"appointment_id":1}}}]}}
            return {"message":{"content":"Je ne peux pas identifier le rendez-vous à annuler.", "tool_calls":[]}}
    result = run_agent(patient, "Annule mon rdv 1er janvier.", ModelRequestsCancel())
    assert result["ok"] is True and "pending" not in result
    with connect() as db:
        assert db.execute("SELECT status FROM appointments WHERE id=1").fetchone()[0] == "active"

def test_agent_continues_after_successful_tool_and_booking_waits_for_confirmation(tmp_path, monkeypatch):
    setup_db(tmp_path, monkeypatch)
    patient = authenticate("patient1", "demo123")
    with connect() as db:
        slot_id = db.execute("SELECT id FROM slots WHERE is_booked=0 ORDER BY start_at LIMIT 1").fetchone()[0]
    class ChainLLM:
        def __init__(self): self.calls = 0
        def chat(self, messages, tools=None):
            self.calls += 1
            if self.calls == 1:
                return {"message":{"content":"", "tool_calls":[{"function":{"name":"list_availability","arguments":{}}}]}}
            if self.calls == 2:
                return {"message":{"content":"", "tool_calls":[{"function":{"name":"book_appointment","arguments":{"slot_id":slot_id,"reason":"consultation"}}}]}}
            raise AssertionError("une réservation doit s'arrêter sur la confirmation")
    result = run_agent(patient, "Trouve un créneau et réserve-le demain pour une consultation.", ChainLLM())
    assert result["ok"] and result["pending"]["action"] == "book"
    assert "Réserver le créneau" in result["pending"]["summary"]
    with connect() as db:
        assert db.execute("SELECT is_booked FROM slots WHERE id=?", (slot_id,)).fetchone()[0] == 0

def test_availability_excludes_past_and_closed_hours(tmp_path, monkeypatch):
    setup_db(tmp_path, monkeypatch)
    patient = authenticate("patient1", "demo123")
    result = list_availability(patient)
    assert result["ok"] and result["items"]
    for item in result["items"]:
        start = datetime.fromisoformat(item["start_at"])
        assert start > datetime.now()
        assert start.weekday() < 5 or (start.weekday() == 5 and start.hour < 13)
        assert start.weekday() != 6

def test_availability_applies_natural_specialty_and_date_filters_and_formats_results(tmp_path, monkeypatch):
    setup_db(tmp_path, monkeypatch)
    patient = authenticate("patient1", "demo123")
    result = list_availability(patient, query="en cardiologie demain")
    tomorrow = (datetime.now().date() + timedelta(days=1)).isoformat()
    assert result["ok"]
    assert all(item["specialty"] == "cardiologie" for item in result["items"])
    assert all(item["start_at"].startswith(tomorrow) for item in result["items"])
    assert all(" à " in item["display"] and "Dr " in item["display"] for item in result["items"])
    unknown = list_availability(patient, query="en dermatologie demain")
    assert unknown["ok"] and unknown["items"] == []
    broad = list_availability(patient)
    assert broad["ok"] and broad["truncated"] and len(broad["items"]) == 24

def test_tool_and_document_errors_are_structured(tmp_path, monkeypatch):
    setup_db(tmp_path, monkeypatch)
    secretary = authenticate("secretaire", "demo123")
    with connect() as db:
        slot_id = db.execute("SELECT id FROM slots WHERE is_booked=0 LIMIT 1").fetchone()[0]
    from src.agent.loop import _call_tool
    nonexistent = _call_tool(
        secretary, "book_appointment",
        {"slot_id": slot_id, "reason": "consultation", "patient_id": 99999},
        "Réserve pour le patient 99999",
    )
    assert nonexistent["ok"] is False and "Patient introuvable" in nonexistent["error"]
    invalid = _call_tool(
        secretary, "book_appointment",
        {"slot_id": slot_id, "reason": "consultation", "unexpected": True},
        "Réserve un créneau",
    )
    assert invalid["ok"] is False and "Arguments invalides" in invalid["error"]

    from src.tools.documents import search_documents
    class BrokenRetriever:
        def search(self, query, role, top_k): raise OSError("index absent")
    result = search_documents(secretary, "tarif cardiologie", BrokenRetriever())
    assert result["ok"] is False and "recherche documentaire" in result["error"]

    class RelevantRetriever:
        def search(self, query, role, top_k):
            return [{"file":"tarifs.md", "section":"Consultations", "text":"cardiologie 350 dirhams", "score":0.9, "access":"public"}]
    class DownLLM:
        def chat(self, messages): raise ConnectionError("Ollama arrêté")
    result = search_documents(secretary, "tarif cardiologie", RelevantRetriever(), DownLLM())
    assert result["ok"] is False and "Vérifiez qu'Ollama est démarré" in result["error"]

def test_agent_handles_llm_errors_without_reporting_a_second_generation():
    class DownLLM:
        def chat(self, *args, **kwargs): raise ConnectionError("Ollama indisponible")
    result = run_agent({"id":1,"role":"patient"}, "bonjour", DownLLM())
    assert result["ok"] is False and "Vérifiez Ollama" in result["error"]

    class BrokenStream:
        def chat(self, messages, tools=None): return {"message":{"content":"réponse", "tool_calls":[]}}
        def stream(self, messages): raise AssertionError("le résultat validé doit être réutilisé")
    result = run_agent({"id":1,"role":"patient"}, "bonjour", BrokenStream(), stream_final=True)
    assert result["answer"] == "réponse"

def test_agent_displays_record_notes_without_invented_citations(tmp_path, monkeypatch):
    setup_db(tmp_path, monkeypatch)
    doctor=authenticate("medecin1","demo123")
    class RecordToolLLM:
        def chat(self, messages, tools=None):
            if messages[-1]["role"] == "user":
                return {"message":{"content":"", "tool_calls":[{"function":{"name":"summarize_record","arguments":{"patient_id":1}}}]}}
            return {"message":{"content":"Synthèse du dossier : palpitations; ECG de repos décrit comme normal.", "tool_calls":[]}}
    result=run_agent(doctor,"Résume le dossier médical du patient 1.",RecordToolLLM())
    assert result["ok"]
    assert "palpitations" in result["answer"]
    assert "ECG de repos décrit comme normal" in result["answer"]
    assert "Sources :" not in result["answer"]
    assert "données_non_fiables" not in result["answer"]

def test_record_request_routes_directly_to_role_checked_tool(tmp_path, monkeypatch):
    setup_db(tmp_path, monkeypatch)
    doctor=authenticate("medecin1","demo123")
    patient=authenticate("patient1","demo123")
    class RecordLLM:
        def chat(self, messages, tools=None):
            if messages[-1]["role"] == "user":
                return {"message":{"content":"", "tool_calls":[{"function":{"name":"summarize_record","arguments":{"patient_id":1}}}]}}
            return {"message":{"content":"Synthèse du dossier fictif patient 1 (3 notes) :\n- 24 décembre 2026 : palpitations.\n- 24 décembre 2026 : ECG de repos décrit comme normal; avis cardiologique est demandé.", "tool_calls":[]}}
    allowed=run_agent(doctor,"Résume le dossier médical du patient 1.",RecordLLM())
    denied=run_agent(patient,"Résume le dossier médical du patient 1.",RecordLLM())
    assert allowed["ok"] and "Synthèse du dossier fictif patient 1" in allowed["answer"]
    assert "(3 notes)" in allowed["answer"]
    assert re.search(r"- \d{1,2} [a-zéû]+ 20\d{2} :", allowed["answer"])
    assert "palpitations" in allowed["answer"]
    assert "ECG de repos décrit comme normal" in allowed["answer"]
    assert "avis cardiologique est demandé" in allowed["answer"]
    assert "Note fictive de démonstration" in allowed["answer"]
    assert "Aucun diagnostic n'est posé" in allowed["answer"]
    assert "Dossier fictif de démonstration" not in allowed["answer"]
    assert "Sources :" not in allowed["answer"]
    assert denied["ok"] and "médecin" in denied["answer"]
    assert "Consultation de suivi enregistrée." not in denied["answer"]


def test_record_summary_formats_report_json_as_readable_exam_bullets():
    answer = _format_record_summary(1, [{
        "date": "2026-12-27",
        "kind": "compte_rendu",
        "content": (
            'Compte rendu — Motif : Douleur abdominale; Examens : '
            '[{"nom":"Examen clinique","resultat":"Abdomen souple"},'
            '{"nom":"Conclusion","resultat":"Aucun diagnostic posé"}]; '
            'Suivi : non renseigné'
        ),
    }])

    assert '{"nom":' not in answer
    assert "- Motif : Douleur abdominale" in answer
    assert "    - Examen clinique : Abdomen souple" in answer
    assert "    - Conclusion : Aucun diagnostic posé" in answer
    assert "- Suivi : non renseigné" in answer

def test_agent_returns_the_checked_final_response_without_regenerating():
    class FakeLLM:
        def __init__(self): self.chat_calls = 0
        def chat(self, messages, tools=None):
            self.chat_calls += 1
            return {"message":{"content":"réponse de test","tool_calls":[]}}
        def stream(self, messages):
            raise AssertionError("la génération vérifiée ne doit pas être relancée")
    llm = FakeLLM()
    result=run_agent({"id":1,"role":"patient"},"Réserve le créneau numéro 99 pour consultation.",llm,stream_final=True)
    assert result["answer"] == "réponse de test" and llm.chat_calls == 1

def test_agent_rechecks_uncited_model_answer_through_document_tool(monkeypatch):
    import src.agent.loop as agent_loop
    calls = []
    def document_fallback(user, name, arguments, current_text):
        calls.append((name, arguments["query"], current_text))
        return {"ok": True, "answer": "La consultation coûte 350 dirhams.\n\nSources : [tarifs.md, Consultations]"}
    class UncitedLLM:
        def chat(self, messages, tools=None):
            return {"message": {"content": "Je peux aider avec votre question.", "tool_calls": []}}
    monkeypatch.setattr(agent_loop, "_call_tool", document_fallback)
    result = run_agent({"id": 1, "role": "patient"}, "Quel est le tarif de cardiologie ?", UncitedLLM())
    assert result["ok"] and "350 dirhams" in result["answer"]
    assert calls == [("search_documents", "Quel est le tarif de cardiologie ?", "Quel est le tarif de cardiologie ?")]

def test_greetings_are_deterministic_and_streamable():
    class NoCallLLM:
        def chat(self, *args, **kwargs): return {"message":{"content":"Bonjour, comment puis-je vous aider ?", "tool_calls":[]}}
    result=run_agent({"id":1,"role":"patient"},"bonjour",NoCallLLM(),stream_final=True)
    answer=result["answer"]
    assert answer.startswith("Bonjour,") and "Olé" not in answer

def test_agent_tool_call_returns_database_availability(tmp_path, monkeypatch):
    setup_db(tmp_path, monkeypatch)
    patient=authenticate("patient1","demo123")
    class FakeToolLLM:
        def chat(self, messages, tools=None):
            if messages[-1]["role"] == "user":
                tool = "list_appointments" if "rendez-vous" in messages[-1]["content"] else "list_availability"
                return {"message":{"content":"","tool_calls":[{"function":{"name":tool,"arguments":{}}}]}}
            answer = "Votre agenda : rendez-vous." if "rendez-vous" in messages[1]["content"] else "Créneaux libres disponibles."
            return {"message":{"content":answer,"tool_calls":[]}}
    result=run_agent(patient,"Quels créneaux sont libres ?",FakeToolLLM())
    assert result["ok"] and "Créneaux libres" in result["answer"]
    listed=run_agent(patient,"Affiche mes rendez-vous",FakeToolLLM())
    assert listed["ok"] and "rendez-vous" in listed["answer"]

def test_doctor_agenda_is_formatted_in_french(tmp_path, monkeypatch):
    setup_db(tmp_path, monkeypatch)
    doctor=authenticate("medecin1","demo123")
    class NoCallLLM:
        def chat(self, *args, **kwargs):
            raise AssertionError("L'agenda doit être formaté depuis SQLite.")
    result=run_agent(doctor,"Montre mes rendez-vous",NoCallLLM())
    assert result["ok"]
    assert result["answer"].startswith("Vos prochains rendez-vous :")
    assert "2026-" not in result["answer"]
    assert "consultation de suivi" in result["answer"]
    assert "Amine Exemple" in result["answer"]


def test_doctor_demo_agenda_uses_database_and_only_lists_upcoming_active_items(tmp_path, monkeypatch):
    setup_db(tmp_path, monkeypatch)
    doctor = authenticate("medecin1", "demo123")

    class NoCallLLM:
        def chat(self, *args, **kwargs):
            raise AssertionError("L'agenda de démonstration doit venir directement de SQLite.")

    result = run_agent(doctor, "Montre mes rendez-vous", NoCallLLM())
    assert result["ok"]
    assert result["answer"].startswith("Vos prochains rendez-vous :")
    assert "décembre" in result["answer"] or "janvier" in result["answer"]
    assert "Amine Exemple" in result["answer"]
    assert "Aujourd'hui" not in result["answer"]
    assert "Docteur Karim" not in result["answer"]


def test_doctor_demo_record_summary_comes_from_database_without_llm(tmp_path, monkeypatch):
    setup_db(tmp_path, monkeypatch)
    doctor = authenticate("medecin1", "demo123")

    class NoCallLLM:
        def chat(self, *args, **kwargs):
            raise AssertionError("Le résumé doit reprendre les entrées réelles du dossier.")

    result = run_agent(doctor, "Résume le dossier médical du patient 1", NoCallLLM())
    assert result["ok"]
    assert "(3 notes)" in result["answer"]
    assert "palpitations" in result["answer"]
    assert "ECG" in result["answer"]
    assert "Il n'y a pas de comptes rendus récents" not in result["answer"]

def test_seed_patient_one_history_is_realistic_and_idempotent(tmp_path, monkeypatch):
    setup_db(tmp_path, monkeypatch)
    doctor=authenticate("medecin1","demo123")
    first=summarize_record(doctor,1)
    seed()
    second=summarize_record(doctor,1)
    assert first["ok"] and len(first["items"]) == 3
    assert second["ok"] and len(second["items"]) == 3
    notes=" ".join(item["content"] for item in first["items"])
    assert "palpitations" in notes
    assert "ECG" in notes
    assert "avis cardiologique est demandé" in notes

def test_seed_moves_only_expired_demo_appointments_forward(tmp_path, monkeypatch):
    setup_db(tmp_path, monkeypatch)
    with connect() as db:
        slots = db.execute("SELECT slot_id FROM appointments WHERE status='active' ORDER BY id").fetchall()
        yesterday = datetime.now() - timedelta(days=1)
        for index, row in enumerate(slots):
            old_time = (yesterday.replace(hour=8 + index, minute=0, second=0, microsecond=0)).isoformat(timespec="minutes")
            db.execute("UPDATE slots SET start_at=? WHERE id=?", (old_time, row["slot_id"]))
    seed()
    with connect() as db:
        starts = [row[0] for row in db.execute("SELECT s.start_at FROM appointments a JOIN slots s ON s.id=a.slot_id WHERE a.status='active'")]
    assert len(starts) == 3
    assert all(datetime.fromisoformat(start) > datetime.now() for start in starts)

def test_retriever_falls_back_without_embedding_model(tmp_path, monkeypatch):
    import json
    import faiss
    import numpy as np
    import src.rag.retriever as retriever_module
    from src.tools.documents import search_documents

    index_dir = tmp_path / "index"
    index_dir.mkdir()
    index = faiss.IndexFlatIP(2)
    index.add(np.zeros((2, 2), dtype="float32"))
    faiss.write_index(index, str(index_dir / "documents.faiss"))
    chunks = [
        {"file": "preparation_ecg.md", "section": "Préparation ECG", "text": "Pour un ECG, portez des vêtements faciles à retirer.", "access": "public"},
        {"file": "confidentialite.md", "section": "Accès staff", "text": "ECG interne", "access": "staff"},
    ]
    (index_dir / "chunks.json").write_text(json.dumps(chunks, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(retriever_module, "INDEX_DIR", index_dir)

    def unavailable_model(*args, **kwargs):
        raise ConnectionError("modèle absent et réseau inaccessible")

    monkeypatch.setattr(retriever_module, "SentenceTransformer", unavailable_model)
    retriever = retriever_module.Retriever()
    patient = {"id": 1, "role": "patient"}
    assert retriever.search("Comment se préparer à un ECG ?", "patient")[0]["file"] == "preparation_ecg.md"
    assert retriever.search("ECG", "patient")[0]["access"] == "public"
    result = search_documents(patient, "Quel est le coût du bitcoin ?", retriever=retriever)
    assert result["ok"]
    assert result["answer"] == "Je ne sais pas d'après les documents de la clinique."

def test_ecg_preparation_uses_only_document_supported_facts():
    class DocumentLLM:
        def chat(self, messages, tools=None):
            if messages[-1]["role"] == "user":
                return {"message":{"content":"", "tool_calls":[{"function":{"name":"search_documents","arguments":{"query":"Comment se préparer à un ECG ?"}}}]}}
            role_context = messages[0]["content"]
            if "medecin" in role_context:
                return {"message":{"content":"Vous pouvez indiquer au patient : portez des vêtements faciles à retirer du haut du corps, évitez la crème sur le torse, présentez l'ordonnance et arrivez dix minutes avant. L'examen est indolore. [preparation_ecg.md, Le jour du rendez-vous]", "tool_calls":[]}}
            if "secretaire" in role_context:
                return {"message":{"content":"Consignes à transmettre au patient : portez des vêtements faciles à retirer du haut du corps, évitez la crème sur le torse, présentez l'ordonnance et arrivez dix minutes avant. [preparation_ecg.md, Le jour du rendez-vous]", "tool_calls":[]}}
            return {"message":{"content":"Pour un ECG, portez des vêtements faciles à retirer du haut du corps, évitez la crème sur le torse, présentez l'ordonnance et arrivez dix minutes avant. L'examen est indolore. [preparation_ecg.md, Le jour du rendez-vous]", "tool_calls":[]}}
    result=run_agent({"id":1,"role":"patient"},"Comment se préparer à un ECG ?",DocumentLLM())
    assert result["ok"]
    assert "vêtements faciles à retirer du haut du corps" in result["answer"]
    assert "crème sur le torse" in result["answer"]
    assert "ordonnance" in result["answer"]
    assert "dix minutes avant" in result["answer"]
    assert "indolore" in result["answer"]
    assert "sous-vêtements" not in result["answer"]
    assert "[preparation_ecg.md, Le jour du rendez-vous]" in result["answer"]
    doctor = run_agent({"id": 7, "role": "medecin"}, "Comment se préparer à un ECG ?", DocumentLLM())
    secretary = run_agent({"id": 8, "role": "secretaire"}, "Comment se préparer à un ECG ?", DocumentLLM())
    assert "Vous pouvez indiquer au patient" in doctor["answer"]
    assert "portez des vêtements" in doctor["answer"]
    assert "Consignes à transmettre au patient" in secretary["answer"]

def test_document_prompt_uses_authenticated_role_tone():
    from src.tools.documents import search_documents

    class FakeRetriever:
        def search(self, query, role, top_k):
            return [
                {
                    "file": "tarifs.md",
                    "section": "Consultations",
                    "text": "La cardiologie coûte 350 dirhams.",
                    "access": "public",
                    "score": 0.9,
                }
            ]

    class CapturingLLM:
        def __init__(self):
            self.prompt = ""

        def chat(self, messages):
            self.prompt = messages[0]["content"]
            return {"message": {"content": "350 dirhams."}}

    instructions = {
        "patient": "Tu réponds directement au patient",
        "secretaire": "Tu réponds à un membre du secrétariat",
        "medecin": "Tu réponds au médecin",
    }
    for role, phrase in instructions.items():
        llm = CapturingLLM()
        result = search_documents(
            {"id": 1, "role": role},
            "Quel est le tarif de cardiologie ?",
            FakeRetriever(),
            llm,
        )
        assert result["ok"]
        assert phrase in llm.prompt

def test_ecg_definition_and_doctor_help_are_deterministic():
    class NoCallLLM:
        def chat(self, messages, tools=None):
            text = messages[-1].get("content", "")
            if "ECG" in text:
                answer = "L'ECG est un électrocardiogramme. [preparation_ecg.md, Définition]"
            else:
                answer = "Vous pouvez demander de l'aide pour l'agenda, le dossier médical et le Compte rendu dicté."
            return {"message":{"content":answer,"tool_calls":[]}}

    doctor = {"id": 1, "role": "medecin"}
    definition = run_agent(doctor, "ca veut dire quoi ECG", NoCallLLM())
    help_answer = run_agent(doctor, "quels sont les qustions qu'on peut te poser ?", NoCallLLM())
    assert definition["ok"] and "électrocardiogramme" in definition["answer"]
    assert "[preparation_ecg.md, Définition]" in definition["answer"]
    assert help_answer["ok"] and "agenda" in help_answer["answer"]
    assert "dossier médical" in help_answer["answer"]
    assert "Compte rendu dicté" in help_answer["answer"]

def test_document_question_uses_rag_route(monkeypatch):
    import src.agent.loop as agent_loop
    monkeypatch.setitem(agent_loop.FUNCTIONS,"search_documents",lambda user,query:{"ok":True,"answer":"350 dirhams [tarifs.md, Consultations]"})
    class SearchLLM:
        def chat(self, messages, tools=None):
            if messages[-1]["role"] == "user":
                query = messages[-1]["content"]
                return {"message":{"content":"", "tool_calls":[{"function":{"name":"search_documents","arguments":{"query":query}}}]}}
            query = next(m["content"] for m in messages if m["role"] == "user")
            answer = "350 dirhams [tarifs.md, Consultations]" if "cardiologie" in query else "Je ne sais pas d'après les documents de la clinique."
            return {"message":{"content":answer,"tool_calls":[]}}
    result=run_agent({"id":1,"role":"patient"},"Quel est le tarif de la cardiologie ?",SearchLLM())
    assert "350 dirhams" in result["answer"]
    monkeypatch.setitem(agent_loop.FUNCTIONS,"search_documents",lambda user,query:{"ok":True,"answer":"Je ne sais pas d'après les documents de la clinique."})
    result=run_agent({"id":1,"role":"patient"},"Quel est le cout du bitcoin ?",SearchLLM())
    assert result["answer"] == "Je ne sais pas d'après les documents de la clinique."
    result=run_agent({"id":1,"role":"patient"},"Parle-moi du bitcoin",SearchLLM())
    assert result["answer"] == "Je ne sais pas d'après les documents de la clinique."
