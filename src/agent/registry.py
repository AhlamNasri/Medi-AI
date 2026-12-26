"""Registre filtré des outils accessibles au rôle."""
from src.security.permissions import allowed_tools
from src.tools import appointments, documents, records

FUNCTIONS = {"list_availability": appointments.list_availability, "list_appointments": appointments.list_appointments,
    "book_appointment": appointments.book_appointment, "reschedule_appointment": appointments.request_change,
    "cancel_appointment": appointments.request_change, "summarize_record": records.summarize_record,
    "search_documents": documents.search_documents}

def tools_for(user: dict) -> list[dict]:
    """Produit les schémas Ollama autorisés pour la session."""
    specs = {
      "list_availability":{"description":"Consulter les créneaux futurs pendant les horaires d'ouverture. Utilise date_from et date_to pour une date précise.", "parameters":{"type":"object","additionalProperties":False,"properties":{"specialty":{"type":"string"},"doctor_id":{"type":"integer"},"date_from":{"type":"string"},"date_to":{"type":"string"}}}},
      "list_appointments":{"description":"Lister les rendez-vous visibles par la session authentifiée.", "parameters":{"type":"object","additionalProperties":False,"properties":{}}},
      "book_appointment":{"description":"Préparer une réservation de créneau; l'interface demandera une confirmation avant toute écriture.", "parameters":{"type":"object","additionalProperties":False,"required":["slot_id","reason"],"properties":{"slot_id":{"type":"integer"},"patient_id":{"type":"integer"},"reason":{"type":"string"}}}},
      "reschedule_appointment":{"description":"Préparer le déplacement d'un rendez-vous explicitement identifié; confirmation requise. Ne pas appeler pour une question générale sur la procédure.", "parameters":{"type":"object","additionalProperties":False,"required":["appointment_id","new_slot_id"],"properties":{"appointment_id":{"type":"integer"},"new_slot_id":{"type":"integer"}}}},
      "cancel_appointment":{"description":"Préparer l'annulation d'un rendez-vous explicitement identifié après une demande affirmative; confirmation requise. Ne pas appeler pour une question générale ou négative.", "parameters":{"type":"object","additionalProperties":False,"required":["appointment_id"],"properties":{"appointment_id":{"type":"integer"}}}},
      "summarize_record":{"description":"Consulter les notes d'un dossier patient; médecin uniquement.", "parameters":{"type":"object","additionalProperties":False,"required":["patient_id"],"properties":{"patient_id":{"type":"integer"}}}},
      "search_documents":{"description":"Outil obligatoire pour toute question factuelle ou demande de procédure, y compris les FAQ, les questions sur déplacer/annuler un rendez-vous et les questions hors clinique. Cherche les documents; si rien ne répond, renvoie le refus hors contexte. Ne réponds pas de mémoire et n'appelle pas un outil d'action pour une question de procédure.", "parameters":{"type":"object","additionalProperties":False,"required":["query"],"properties":{"query":{"type":"string"}}}}}
    return [{"type":"function","function":{"name":n,**specs[n]}} for n in allowed_tools(user["role"])]
