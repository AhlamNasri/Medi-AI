"""Boucle manuelle de tool calling, limitée à cinq tours."""
import json
import re
import time
from src.agent.registry import FUNCTIONS, tools_for
from src.llm.client import LLMClient
from src.security.permissions import allowed_tools
from src.security.injection import wrap_untrusted
from src.security.safety import safety_response
from src.obs.tracing import start_run, log_tool

def _finish(answer: str, stream_final: bool) -> dict:
    """Retourne une réponse factuelle, en fragments si demandé."""
    if stream_final:
        words=answer.split(" ")
        return {"ok": True, "stream": iter([word + (" " if i < len(words)-1 else "") for i,word in enumerate(words)])}
    return {"ok": True, "answer": answer}

def run_agent(user: dict, text: str, llm: LLMClient | None = None, stream_final: bool = False, history: list[dict] | None = None, appointment_state: dict | None = None) -> dict:
    """Exécute une conversation courte et retourne éventuelles confirmations."""
    safety = safety_response(text, user.get("role"))
    if safety:
        return {"ok": True, "answer": safety}
    if appointment_state is not None:
        from src.agent.appointment_dialogue import handle_appointment_dialogue

        dialogue = handle_appointment_dialogue(user, text, appointment_state)
        if dialogue is not None:
            return dialogue
    record_request = re.search(r"\b(?:résume|résumer|résumé)\b.*\bdossier(?:\s+médical)?\b.*\bpatient\s*(?:(?:numéro|n°|id)\s*)?(\d+)\b", text, re.I)
    if record_request:
        payload = FUNCTIONS["summarize_record"](user, patient_id=int(record_request.group(1)))
        if not payload.get("ok"):
            return _finish(payload.get("error", "Accès au dossier impossible."), stream_final)
        items = payload.get("items", [])
        answer = "Aucune note trouvée dans ce dossier." if not items else "Notes du dossier patient :\n" + "\n".join(f"- {item['date']} — {item['content']}" for item in items)
        return _finish(answer, stream_final)
    appointment = re.search(r"(?:rendez[- ]vous|rdv)\s*(?:numéro|n[°o]|id|#)?\s*(\d+)", text, re.I)
    if appointment and re.search(r"\b(annule|annuler|supprime|cancel)\b", text, re.I):
        from src.tools.appointments import request_change
        return request_change(user, "cancel", int(appointment.group(1)))
    if appointment and re.search(r"\b(déplace|déplacer|reporte|reporter)\b", text, re.I):
        slot = re.search(r"(?:créneau|slot)\s*(?:numéro|n[°o]|id|#)?\s*(\d+)", text, re.I)
        if slot:
            from src.tools.appointments import request_change
            return request_change(user, "reschedule", int(appointment.group(1)), int(slot.group(1)))
    availability_request = re.search(r"\b(disponibilités|quels?.{0,20}créneaux?.{0,15}(?:disponibles|libres)|créneaux?.{0,15}(?:disponibles|libres))\b", text, re.I)
    if availability_request:
        specialty = "cardiologie" if re.search(r"cardiologie", text, re.I) else "médecine générale" if re.search(r"médecine générale|médecin généraliste", text, re.I) else None
        date_match = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", text)
        filters = {"specialty": specialty, "date_from": date_match.group(1) if date_match else None, "date_to": date_match.group(1) if date_match else None}
        payload = FUNCTIONS["list_availability"](user, **filters)
        if not payload.get("ok"):
            return _finish(payload.get("error", "Impossible de lire les disponibilités."), stream_final)
        items=payload.get("items", [])
        answer = "Aucun créneau libre trouvé pour ces filtres." if not items else "Créneaux libres :\n" + "\n".join(f"- {item['start_at']} — {item['full_name']} ({item['specialty']}, créneau {item['id']})" for item in items)
        return _finish(answer, stream_final)
    appointment_list_request = re.search(r"\b(?:liste|affiche|montre|voir|consulte|consulter).{0,20}\b(?:mes\s+)?rendez-vous\b", text, re.I)
    if appointment_list_request:
        payload = FUNCTIONS["list_appointments"](user)
        if not payload.get("ok"):
            return _finish(payload.get("error", "Impossible de lire les rendez-vous."), stream_final)
        items=payload.get("items", [])
        answer = "Aucun rendez-vous trouvé." if not items else "Vos rendez-vous :\n" + "\n".join(f"- {item['start_at']} — {item['status']} (ID {item['id']})" for item in items)
        return _finish(answer, stream_final)
    action_request = re.search(r"\b(réserve|réserver|prendre un rendez-vous|annule mon rendez-vous|annuler mon rendez-vous|déplace mon rendez-vous|déplacer mon rendez-vous|disponibilités|liste mes rendez-vous|voir mes rendez-vous|affiche mes rendez-vous|résume le dossier|résumer le dossier)\b|\bquels?.{0,20}créneaux?.{0,15}(?:disponibles|libres)\b|\bcréneaux?.{0,15}(?:disponibles|libres)\b|\b(?:je veux|je voudrais|je souhaite).{0,35}\b(?:rendez-vous|rdv|créneau)\b", text, re.I)
    greeting = re.fullmatch(r"\s*(?:bonjour|salut|bonsoir|merci|au revoir)[!.\s]*", text, re.I)
    if greeting:
        normalized = text.strip().lower().rstrip("!.")
        answer = {
            "bonjour": "Bonjour, je peux vous aider avec les documents de la clinique ou vos rendez-vous.",
            "salut": "Bonjour, je peux vous aider avec les documents de la clinique ou vos rendez-vous.",
            "bonsoir": "Bonsoir, je peux vous aider avec les documents de la clinique ou vos rendez-vous.",
            "merci": "Avec plaisir.",
            "au revoir": "Au revoir.",
        }[normalized]
        return _finish(answer, stream_final)
    if not action_request and not greeting:
        document_result=FUNCTIONS["search_documents"](user, query=text)
        if document_result.get("ok"):
            return _finish(document_result.get("answer", "Je ne sais pas d'après les documents de la clinique."), stream_final)
    llm = llm or LLMClient()
    messages = [{"role":item["role"],"content":item["content"]} for item in (history or []) if item.get("role") in {"user","assistant"}]
    messages.append({"role":"user","content":text})
    for _ in range(5):
        try:
            result = llm.chat(messages, tools_for(user))
            message = result["message"]
            calls = message.get("tool_calls") or []
            if not calls:
                if stream_final and hasattr(llm, "stream"):
                    return {"ok": True, "stream": llm.stream(messages)}
                return {"ok": True,"answer":message.get("content","")}
            messages.append(message)
            for call in calls:
                fn = call["function"]; name=fn["name"]; args=fn.get("arguments",{})
                tool_start=time.perf_counter()
                if name not in allowed_tools(user["role"]):
                    payload={"ok":False,"error":"Outil non autorisé"}
                elif name in {"cancel_appointment","reschedule_appointment"}:
                    payload=FUNCTIONS[name](user, "cancel" if name.startswith("cancel") else "reschedule", **args)
                else:
                    payload=FUNCTIONS[name](user, **args)
                elapsed=(time.perf_counter()-tool_start)*1000
                with start_run("agent-tool-call"):
                    log_tool(name, int(user["id"]), bool(payload.get("ok")), elapsed)
                messages.append({"role":"tool","tool_name":name,"content":wrap_untrusted("resultat_outil",json.dumps(payload,ensure_ascii=False))})
                if not payload.get("ok"):
                    return _finish(payload.get("error", "L'outil a échoué."), stream_final)
                if payload.get("pending"):
                    return {"ok":True,"pending":payload["pending"]}
                if name == "list_availability":
                    items=payload.get("items", [])
                    answer = "Aucun créneau libre trouvé pour ces filtres." if not items else "Créneaux libres :\n" + "\n".join(f"- {item['start_at']} — {item['full_name']} ({item['specialty']}, créneau {item['id']})" for item in items)
                    return _finish(answer, stream_final)
                if name == "list_appointments":
                    items=payload.get("items", [])
                    answer = "Aucun rendez-vous trouvé." if not items else "Rendez-vous :\n" + "\n".join(f"- {item['start_at']} — {item.get('full_name','')} {item['status']} (ID {item['id']})" for item in items)
                    return _finish(answer, stream_final)
                if name == "summarize_record":
                    items = payload.get("items", [])
                    answer = "Aucune note trouvée dans ce dossier." if not items else "Notes du dossier patient :\n" + "\n".join(f"- {item['date']} — {item['content']}" for item in items)
                    return _finish(answer, stream_final)
                if name == "book_appointment":
                    return _finish(f"Rendez-vous réservé (ID {payload['appointment_id']}).", stream_final)
                if name == "search_documents":
                    return _finish(payload.get("answer", "Je ne sais pas d'après les documents de la clinique."), stream_final)
            # confirmations returned directly; only the UI can execute them.
            pending = [json.loads(m["content"].split("\n",1)[1].rsplit("\n<",1)[0]) for m in messages if m.get("role")=="tool" and '"pending"' in m.get("content","")]
            if pending: return {"ok":True,"pending":pending[-1]["pending"]}
        except Exception as exc:
            return {"ok":False,"error":f"Service LLM indisponible ou appel invalide : {type(exc).__name__}"}
    return {"ok":False,"error":"Limite de cinq appels d'outils atteinte"}
