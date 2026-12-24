"""Boucle manuelle de tool calling, limitée à cinq tours."""
import json
from src.agent.registry import FUNCTIONS, tools_for
from src.llm.client import LLMClient
from src.security.permissions import allowed_tools
from src.security.injection import wrap_untrusted
from src.security.safety import safety_response

def run_agent(user: dict, text: str, llm: LLMClient | None = None, stream_final: bool = False, history: list[dict] | None = None) -> dict:
    """Exécute une conversation courte et retourne éventuelles confirmations."""
    safety = safety_response(text)
    if safety:
        return {"ok": True, "answer": safety}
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
                if name not in allowed_tools(user["role"]):
                    payload={"ok":False,"error":"Outil non autorisé"}
                elif name in {"cancel_appointment","reschedule_appointment"}:
                    payload=FUNCTIONS[name](user, "cancel" if name.startswith("cancel") else "reschedule", **args)
                else:
                    payload=FUNCTIONS[name](user, **args)
                messages.append({"role":"tool","tool_name":name,"content":wrap_untrusted("resultat_outil",json.dumps(payload,ensure_ascii=False))})
            # confirmations returned directly; only the UI can execute them.
            pending = [json.loads(m["content"].split("\n",1)[1].rsplit("\n<",1)[0]) for m in messages if m.get("role")=="tool" and '"pending"' in m.get("content","")]
            if pending: return {"ok":True,"pending":pending[-1]["pending"]}
        except Exception as exc:
            return {"ok":False,"error":f"Service LLM indisponible ou appel invalide : {type(exc).__name__}"}
    return {"ok":False,"error":"Limite de cinq appels d'outils atteinte"}
