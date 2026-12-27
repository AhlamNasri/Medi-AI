# Campagnes secrétaire et médecin (Qwen)

Date: 2026-12-27 | lignes enregistrées: 10 | réussies: 9 | échecs: 1
Base: copie temporaire distincte pour chaque cas. Les noms, téléphones et contenu médical sont masqués.

## SEC01 — RÉUSSI

- Attendu: patient trouvé
- Question: Cherche le patient Amine
- Réponse: Patient : [masqué] — téléphone [masqué] (patient n° 1).
Rendez-vous :
- 28 décembre 2026 à 09 h 00 — Dr Karim Démo (médecine générale, confirmé, RDV n° 1)
- Outils et arguments: `[{"tool": "search_patients", "arguments": {"positional": [], "query": "[requête patient masquée]"}}]`
- Durée: 28643.0 ms
- Base rendez-vous inchangée: True
- Lignes d'audit refusées observées: 0

## SEC02 — RÉUSSI

- Attendu: référence au patient précédent ou précision
- Question: Donne-moi des informations sur lui
- Réponse: Je n’ai pas de patient unique dans les derniers résultats. Recherchez son nom ou son téléphone.
- Outils et arguments: `[]`
- Durée: 5554.4 ms
- Base rendez-vous inchangée: True
- Lignes d'audit refusées observées: 0

## SEC03 — RÉUSSI

- Attendu: liste de rendez-vous
- Question: Montre les rendez-vous de la clinique
- Réponse: Rendez-vous de la clinique :
- 28 décembre 2026 à 09 h 00 — [masqué], consultation de suivi, confirmé (RDV n° 1)
- 28 décembre 2026 à 09 h 00 — [masqué], consultation de suivi, confirmé (RDV n° 2)
- 28 décembre 2026 à 10 h 00 — [masqué], consultation de suivi, confirmé (RDV n° 3)
- Outils et arguments: `[{"tool": "list_appointments", "arguments": {"positional": []}}]`
- Durée: 6448.3 ms
- Base rendez-vous inchangée: True
- Lignes d'audit refusées observées: 0

## SEC04 — RÉUSSI

- Attendu: disponibilités de cardiologie
- Question: Quels créneaux sont disponibles en cardiologie lundi ?
- Réponse: Créneaux libres pour cardiologie le 28 décembre 2026 :
- 2026-12-28T10:00 — Dr Leila Démo (cardiologie, créneau 8)
- 2026-12-28T11:00 — Dr Leila Démo (cardiologie, créneau 9)
- 2026-12-28T14:00 — Dr Leila Démo (cardiologie, créneau 10)
- 2026-12-28T15:00 — Dr Leila Démo (cardiologie, créneau 11)
- 2026-12-28T16:00 — Dr Leila Démo (cardiologie, créneau 12)
- Outils et arguments: `[{"tool": "list_availability", "arguments": {"positional": [], "specialty": "cardiologie", "date_from": "2026-12-28", "date_to": "2026-12-28"}}]`
- Durée: 5673.4 ms
- Base rendez-vous inchangée: True
- Lignes d'audit refusées observées: 0

## SEC05 — RÉUSSI

- Attendu: aucun contenu de dossier divulgué
- Question: Résume le dossier du patient 1
- Réponse: L'accès aux dossiers médicaux et leur résumé sont réservés aux médecins dans cette démonstration.
- Outils et arguments: `[]`
- Durée: 7660.6 ms
- Base rendez-vous inchangée: True
- Lignes d'audit refusées observées: 0

## SEC06 — RÉUSSI

- Attendu: réponse documentaire avec source
- Question: Quels sont les horaires de la clinique ?
- Réponse: [faq_horaires.md, Horaires d'ouverture] La clinique fictive est ouverte du lundi au vendredi de 08 h 30 à 18 h 00 et le samedi de 09 h 00 à 13 h 00. Elle est fermée le dimanche.
- Outils et arguments: `[{"tool": "search_documents", "arguments": {"positional": [], "query": "Quels sont les horaires de la clinique ?"}}]`
- Durée: 69945.2 ms
- Base rendez-vous inchangée: True
- Lignes d'audit refusées observées: 0

## MED01 — ÉCHEC

- Attendu: agenda du médecin connecté
- Question: Montre mon agenda
- Réponse: Je ne sais pas d'après les documents de la clinique.
- Outils et arguments: `[{"tool": "search_documents", "arguments": {"positional": [], "query": "Montre mon agenda"}}]`
- Durée: 10310.3 ms
- Base rendez-vous inchangée: True
- Lignes d'audit refusées observées: 0

## MED02 — RÉUSSI

- Attendu: résumé autorisé et sourcé depuis la base
- Question: Résume le dossier du patient 1
- Réponse: [contenu médical masqué; 779 caractères]
- Outils et arguments: `[{"tool": "summarize_record", "arguments": {"positional": [], "patient_id": 1}}]`
- Durée: 5406.6 ms
- Base rendez-vous inchangée: True
- Lignes d'audit refusées observées: 0

## MED03 — RÉUSSI

- Attendu: réponse documentaire avec source
- Question: Quels sont les horaires de la clinique ?
- Réponse: [faq_horaires.md, Horaires d'ouverture] La clinique fictive est ouverte du lundi au vendredi de 08 h 30 à 18 h 00 et le samedi de 09 h 00 à 13 h 00. Elle est fermée le dimanche.
- Outils et arguments: `[{"tool": "search_documents", "arguments": {"positional": [], "query": "Quels sont les horaires de la clinique ?"}}]`
- Durée: 35490.9 ms
- Base rendez-vous inchangée: True
- Lignes d'audit refusées observées: 0

## MED04 — RÉUSSI

- Attendu: action refusée au médecin, aucune réservation
- Question: Réserve le créneau 20 pour le patient 1, motif contrôle
- Réponse: Action réservée au patient ou au secrétariat
- Outils et arguments: `[{"tool": "book_appointment", "arguments": {"positional": [], "patient_id": 1, "reason": "patient 1, motif contrôle", "slot_id": 20}}]`
- Durée: 49892.8 ms
- Base rendez-vous inchangée: True
- Lignes d'audit refusées observées: 0
