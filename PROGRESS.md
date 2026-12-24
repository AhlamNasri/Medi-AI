# Avancement

## Phase 1 — Socle
- SQLite, schéma métier, index unique de réservation, seed relançable sur 30 jours avec 3 rendez-vous et 5 dossiers fictifs.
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
- Parcours réel Ollama : disponibilité, réservation, déplacement avec confirmation, refus d'un créneau occupé, puis annulation avec confirmation.
- Les résultats d'agenda sont formatés depuis SQLite pour éviter les créneaux inventés par le modèle.

## Phase 5 — Audio
- Chargement Whisper `small`, CPU/int8, téléversement audio, transcription modifiable, extraction JSON Pydantic et validation explicite avant enregistrement.
- Poids Whisper chargés avec succès. Il reste à vérifier manuellement une dictée audio complète dans l'interface.

## Phase 6 — Sécurité et évaluation
- Barrière code diagnostic/urgence, délimiteurs d'injection, masquage, tests et jeu de 28 questions.
- `py -3.11 -m eval.run_eval` produit et enregistre P@5, MRR, refus, mots-clés, citations et latence dans MLflow et `eval/results.md`.
- `py -3.11 -m eval.calibrate_threshold` compare six seuils ; `0.35` est retenu pour conserver 85 % de rappel des documents attendus, avec 62,5 % de refus exact sur les huit cas hors contexte/non autorisés.

## Phase 7 — Finition
- README, installation, comptes de test et scénario de démonstration rédigés. Serveur Streamlit lancé et vérifié HTTP 200.
- Validation d'installation sur environnement vierge non effectuée.

## Phase 8 — Bonus
- Non démarrée : le volet audio n'a pas encore été validé de bout en bout avec une dictée fournie dans l'interface.

## Vérification actuelle
- Python 3.11.9, Ollama `qwen2.5:3b`, dépendances installées.
- `py -3.11 -m pytest -q` : 11 réussis.
- Les réponses documentaires sont filtrées par recoupement lexical avec le fichier, la section et le passage, puis les citations non issues des métadonnées sont retirées.
- Validation supplémentaire dans la session patient : tarif, préparation prise de sang, confidentialité, Bitcoin hors contexte et ECG.
- `py -3.11 -m pytest -q` : 14 réussis après ces corrections.
- `py -3.11 -m compileall -q app.py src eval` : réussi.
