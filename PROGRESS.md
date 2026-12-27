# Avancement du projet

## Socle et rôles

- SQLite, authentification scrypt, seed fictif relançable et interface de connexion.
- Outils filtrés selon le rôle : médecin sans réservation/annulation/déplacement; secrétariat et médecin peuvent rechercher un patient; le patient ne voit pas cette recherche.
- Le secrétariat peut choisir un patient par nom dans le formulaire de compte rendu; aucune saisie d'identifiant libre n'est demandée.

## Agent, rendez-vous et dossiers

- Boucle de tool calling manuelle, maximum cinq étapes, qui renvoie les résultats au modèle et s'arrête sur les confirmations.
- Réservations, déplacements et annulations sont préparés sans écriture puis revalidés au clic de confirmation.
- Les horaires passés et fermés sont exclus; les demandes naturelles transmettent aussi date et spécialité; les listes signalent leur troncature et affichent une date lisible.
- Les rapports validés par un médecin sont enregistrés via un outil idempotent, audités et inclus dans le résumé ultérieur du dossier.

## Audio

- Entrée microphone ou téléversement, transcription française, modèle Whisper configurable et mis en cache.
- Extraction par schéma JSON Ollama, validation Pydantic, erreur concrète renvoyée au modèle lors d'une correction, champs éditables et saisie manuelle.
- Les fichiers audio temporaires sont supprimés même en cas d'erreur. Un essai complet avec une voix humaine reste à faire.

## Sécurité et traçage

- Détection étendue des urgences, du risque suicidaire et des demandes de diagnostic/traitement; numéros marocains vérifiés : 15 et 141.
- Contenu non fiable échappé avant encadrement; le contrôle des permissions reste dans les outils.
- Consultations refusées/accordées et enregistrements de rapports audités. Les traces ne contiennent pas de texte libre, nom, téléphone, date de naissance ou note médicale; MLflow ne doit pas bloquer une action métier.

## RAG et évaluation

- Base documentaire fictive enrichie, trois protocoles internes, PDF de visite distinct des tarifs, filtrage du niveau d'accès avant le LLM.
- Chunks de 80 mots avec 12 mots de recouvrement, recherche sémantique au seuil configuré et citations issues des métadonnées.
- Jeux de développement et de test séparés pour le réglage du seuil et les métriques de récupération. L'évaluation de réponses passe par le pipeline agent complet et inclut trois tentatives non autorisées avec vérification de l'absence d'effet sur les rendez-vous.
- P@5 est divisé par cinq; avec un seul document attendu, sa valeur maximale est 0,20. Les citations des réponses du LLM sont évaluées séparément de la complétude des métadonnées.

## Vérifications observées

- Réindexation effectuée après l'enrichissement des documents; l'index FAISS contient les nouvelles sources et les nouveaux chunks.
- Dernière suite complète : 46 tests réussis. Compilation Python réussie.
- `eval/run_eval.py --split test` produit les métriques dans `eval/results.md`; `eval/calibrate_threshold.py` compare les seuils sur le jeu dev uniquement.
- Le parcours réel avec `qwen2.5:3b` a réussi 7 cas sur 14. Les trois refus d'accès, les trois refus hors contexte et la vérification d'absence d'effet sont corrects; plusieurs réponses documentaires n'atteignent pas encore les faits/sources attendus. Voir `eval/answer_results.md` avant une démonstration.
- Une réponse finale est générée une seule fois et affichée sans divergence. Le rendu token par token n'est pas activé dans l'interface.
- Le pipeline Whisper n'a pas encore été testé avec un enregistrement vocal réel.
- Le serveur MCP bonus n'est pas commencé.
