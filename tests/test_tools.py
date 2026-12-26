"""Tests des accès aux outils et du cloisonnement RAG."""
from pathlib import Path
import re
from src.db import database
from src.db.seed import seed
from src.db.database import connect
from src.security.auth import authenticate
from src.tools.appointments import book_appointment, request_change, execute_change
from src.tools.records import summarize_record
from src.agent.registry import tools_for
from src.agent.loop import run_agent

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
    assert book_appointment(patient,slot,"motif")["ok"]
    assert book_appointment(patient,slot,"double")["ok"] is False
    assert book_appointment(secretary,slot2,"motif",patient_id=pid)["ok"]

def test_changes_require_confirmation_and_check_owner(tmp_path, monkeypatch):
    setup_db(tmp_path, monkeypatch)
    patient=authenticate("patient1","demo123"); other=authenticate("patient2","demo123"); secretary=authenticate("secretaire","demo123")
    with connect() as db:
        pid=db.execute("SELECT id FROM patients WHERE user_id=?",(patient["id"],)).fetchone()[0]
        slots=db.execute("SELECT id FROM slots WHERE is_booked=0 LIMIT 2").fetchall()
    booked=book_appointment(patient,slots[0][0],"motif"); aid=booked["appointment_id"]
    assert not request_change(other,"cancel",aid)["ok"]
    pending=request_change(patient,"reschedule",aid,slots[1][0])
    assert pending["ok"] and "pending" in pending
    assert execute_change(patient,pending["pending"])["ok"]
    with connect() as db:
        moved_id=db.execute("SELECT id FROM appointments WHERE patient_id=? AND status='active'",(pid,)).fetchone()[0]
    assert request_change(secretary,"cancel",moved_id)["ok"]
    class NoCallLLM:
        def chat(self, *args, **kwargs): raise AssertionError("le routage déterministe doit créer la confirmation")
    routed=run_agent(patient,f"Annule mon rendez-vous numéro {moved_id}.",NoCallLLM())
    assert routed["ok"] and routed["pending"]["action"] == "cancel"

def test_doctor_only_record_and_role_tool_filter(tmp_path, monkeypatch):
    setup_db(tmp_path, monkeypatch)
    patient=authenticate("patient1","demo123"); doctor=authenticate("medecin1","demo123")
    assert not summarize_record(patient,1)["ok"]
    assert summarize_record(doctor,1)["ok"]
    assert "summarize_record" not in {x["function"]["name"] for x in tools_for(patient)}
    assert "summarize_record" in {x["function"]["name"] for x in tools_for(doctor)}

def test_agent_displays_record_notes_without_invented_citations(tmp_path, monkeypatch):
    setup_db(tmp_path, monkeypatch)
    doctor=authenticate("medecin1","demo123")
    class RecordToolLLM:
        def chat(self, messages, tools=None):
            return {"message":{"content":"", "tool_calls":[{"function":{"name":"summarize_record","arguments":{"patient_id":1}}}]}}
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
    class NoCallLLM:
        def chat(self, *args, **kwargs): raise AssertionError("la demande de dossier doit être routée directement")
    allowed=run_agent(doctor,"Résume le dossier médical du patient 1.",NoCallLLM())
    denied=run_agent(patient,"Résume le dossier médical du patient 1.",NoCallLLM())
    assert allowed["ok"] and "Synthèse du dossier fictif patient 1" in allowed["answer"]
    assert "(3 notes)" in allowed["answer"]
    assert re.search(r"- \d{1,2} [a-zéû]+ 20\d{2} :", allowed["answer"])
    assert "palpitations" in allowed["answer"]
    assert "ECG de repos décrit comme normal" in allowed["answer"]
    assert "avis cardiologique est demandé" in allowed["answer"]
    assert "Note fictive de démonstration" not in allowed["answer"]
    assert "Dossier fictif de démonstration" not in allowed["answer"]
    assert "Sources :" not in allowed["answer"]
    assert denied["ok"] and "médecin" in denied["answer"]
    assert "Consultation de suivi enregistrée." not in denied["answer"]

def test_agent_streams_final_response():
    class FakeLLM:
        def chat(self, messages, tools=None):
            return {"message":{"content":"réponse de test","tool_calls":[]}}
        def stream(self, messages):
            yield "réponse "
            yield "diffusée"
    result=run_agent({"id":1,"role":"patient"},"Réserve le créneau numéro 99 pour consultation.",FakeLLM(),stream_final=True)
    assert "stream" in result and "".join(result["stream"]) == "réponse diffusée"

def test_greetings_are_deterministic_and_streamable():
    class NoCallLLM:
        def chat(self, *args, **kwargs): raise AssertionError("un salut ne doit pas appeler le LLM")
    result=run_agent({"id":1,"role":"patient"},"bonjour",NoCallLLM(),stream_final=True)
    answer="".join(result["stream"])
    assert answer.startswith("Bonjour,") and "Olé" not in answer

def test_agent_tool_call_returns_database_availability(tmp_path, monkeypatch):
    setup_db(tmp_path, monkeypatch)
    patient=authenticate("patient1","demo123")
    class FakeToolLLM:
        def chat(self, messages, tools=None):
            return {"message":{"content":"","tool_calls":[{"function":{"name":"list_availability","arguments":{}}}]}}
    result=run_agent(patient,"Quels créneaux sont libres ?",FakeToolLLM())
    assert result["ok"] and "Créneaux libres" in result["answer"]
    listed=run_agent(patient,"Affiche mes rendez-vous",FakeToolLLM())
    assert listed["ok"] and "rendez-vous" in listed["answer"]

def test_doctor_agenda_is_formatted_in_french(tmp_path, monkeypatch):
    setup_db(tmp_path, monkeypatch)
    doctor=authenticate("medecin1","demo123")
    result=run_agent(doctor,"Montre mes rendez-vous")
    assert result["ok"]
    assert result["answer"].startswith("Votre agenda :")
    assert "2026-" not in result["answer"]
    assert "confirmé" in result["answer"]
    assert "patient" not in result["answer"].lower()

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

def test_ecg_preparation_uses_only_document_supported_facts():
    class NoCallLLM:
        def chat(self, *args, **kwargs):
            raise AssertionError("la réponse ECG documentée ne doit pas être complétée par le LLM")
    result=run_agent({"id":1,"role":"patient"},"Comment se préparer à un ECG ?",NoCallLLM())
    assert result["ok"]
    assert "vêtements faciles à retirer du haut du corps" in result["answer"]
    assert "crème sur le torse" in result["answer"]
    assert "indolore" in result["answer"]
    assert "sous-vêtements" not in result["answer"]
    assert "[preparation_ecg.md, Le jour du rendez-vous]" in result["answer"]

def test_document_question_uses_rag_route(monkeypatch):
    import src.agent.loop as agent_loop
    monkeypatch.setitem(agent_loop.FUNCTIONS,"search_documents",lambda user,query:{"ok":True,"answer":"350 dirhams [tarifs.md, Consultations]"})
    result=run_agent({"id":1,"role":"patient"},"Quel est le tarif de la cardiologie ?")
    assert result["answer"] == "350 dirhams [tarifs.md, Consultations]"
    monkeypatch.setitem(agent_loop.FUNCTIONS,"search_documents",lambda user,query:{"ok":True,"answer":"Je ne sais pas d'après les documents de la clinique."})
    result=run_agent({"id":1,"role":"patient"},"Quel est le cout du bitcoin ?")
    assert result["answer"] == "Je ne sais pas d'après les documents de la clinique."
    result=run_agent({"id":1,"role":"patient"},"Parle-moi du bitcoin")
    assert result["answer"] == "Je ne sais pas d'après les documents de la clinique."
