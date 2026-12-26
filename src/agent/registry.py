"""Registre filtré des outils accessibles au rôle."""
from src.security.permissions import allowed_tools
from src.tools import appointments, documents, records, secretary

FUNCTIONS = {"list_availability": appointments.list_availability, "list_appointments": appointments.list_appointments,
    "book_appointment": appointments.book_appointment, "reschedule_appointment": appointments.request_change,
    "cancel_appointment": appointments.request_change, "summarize_record": records.summarize_record,
    "search_documents": documents.search_documents,
    "search_patients": secretary.search_patients}

def tools_for(user: dict) -> list[dict]:
    """Produit les schémas Ollama autorisés pour la session."""
    specs = {
      "list_availability":{"description":"Consulter les créneaux libres", "parameters":{"type":"object","properties":{"specialty":{"type":"string"},"doctor_id":{"type":"integer"},"date_from":{"type":"string"},"date_to":{"type":"string"}}}},
      "list_appointments":{"description":"Lister les rendez-vous visibles par la session", "parameters":{"type":"object","properties":{}}},
      "book_appointment":{"description":"Réserver un créneau", "parameters":{"type":"object","required":["slot_id","reason"],"properties":{"slot_id":{"type":"integer"},"patient_id":{"type":"integer"},"reason":{"type":"string"}}}},
      "reschedule_appointment":{"description":"Demander le déplacement d'un rendez-vous; confirmation requise", "parameters":{"type":"object","required":["appointment_id","new_slot_id"],"properties":{"appointment_id":{"type":"integer"},"new_slot_id":{"type":"integer"}}}},
      "cancel_appointment":{"description":"Demander l'annulation d'un rendez-vous; confirmation requise", "parameters":{"type":"object","required":["appointment_id"],"properties":{"appointment_id":{"type":"integer"}}}},
      "summarize_record":{"description":"Consulter les notes d'un dossier patient", "parameters":{"type":"object","required":["patient_id"],"properties":{"patient_id":{"type":"integer"}}}},
      "search_documents":{"description":"Chercher dans les documents de clinique", "parameters":{"type":"object","required":["query"],"properties":{"query":{"type":"string"}}}}}
    specs["search_patients"] = {"description":"Rechercher un patient par nom ou téléphone et consulter ses rendez-vous; cet outil est réservé au secrétariat", "parameters":{"type":"object","required":["query"],"properties":{"query":{"type":"string"}}}}
    return [{"type":"function","function":{"name":n,**specs[n]}} for n in allowed_tools(user["role"])]
