# Avancement

## Phase 1 — Socle
- SQLite, schéma métier, index unique de réservation, seed relançable sur 30 jours.
- Authentification scrypt et interface Streamlit de connexion.
- Vérification : `py -3.13 -m pytest -q` — 1 test réussi.
- Commit : `6c2bb68`.

## Phase 2 — RAG
- 15+ documents fictifs, dont un PDF, chunking par section, embeddings multilingues normalisés et FAISS IP.
- Filtrage staff avant retour au modèle ; sources ajoutées depuis les métadonnées ; refus hors contexte.
- Vérifié avec vrai modèle d'embeddings : tarif cardiologie retrouvé dans `tarifs_clinique.pdf`/`tarifs.md` ; requête bitcoin/couscous hors contexte vide.

## Phase 3 — Outils
- Les sept outils, permissions côté code, propriété patient, Pydantic, audit des consultations, réservation transactionnelle et confirmations de déplacement/annulation.
- Tests actuels couvrent comptes, double réservation, propriété, confirmation, permissions médecin, filtrage staff et masque.

## Phase 4 — Agent
- Boucle Ollama manuelle limitée à cinq tours ; registre filtré par rôle ; interface conversationnelle avec diffusion finale et confirmations.
- Le modèle Ollama 3B a émis un appel `list_availability` lors d'un test direct. Une synthèse conversationnelle précédente était inexacte ; prompt et volume de résultat ont été ajustés. Vérifier encore le parcours de réservation complet dans l'interface.

## Phase 5 — Audio
- Chargement Whisper `small`, CPU/int8, téléversement audio, transcription modifiable, extraction JSON Pydantic et validation explicite avant enregistrement.
- Poids Whisper chargés avec succès. Il reste à vérifier manuellement une dictée audio complète dans l'interface.

## Phase 6 — Sécurité et évaluation
- Barrière code diagnostic/urgence, délimiteurs d'injection, masquage, tests et jeu de 28 questions.
- `py -3.11 -m eval.run_eval` produit et enregistre P@5, MRR, refus, mots-clés, citations et latence dans MLflow et `eval/results.md`.

## Phase 7 — Finition
- README, installation, comptes de test et scénario de démonstration rédigés. Serveur Streamlit lancé et vérifié HTTP 200.
- Validation d'installation sur environnement vide non effectuée.

## Phase 8 — Bonus
- Non démarrée : le parcours agent et le volet audio n'ont pas encore été validés de bout en bout.

## Vérification actuelle
- Python 3.11.9, Ollama `qwen2.5:3b`, dépendances installées.
- `py -3.11 -m pytest -q` : 10 réussis.
- `py -3.11 -m compileall -q app.py src eval` : réussi.
