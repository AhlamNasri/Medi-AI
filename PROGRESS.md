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
- Installation vérifiée dans un venv temporaire Python 3.11.9 : toutes les dépendances installées, `pip check` propre, 17 tests passés et application lancée avec HTTP 200.

## Phase 8 — Bonus
- Non démarrée : le volet audio n'a pas encore été validé de bout en bout avec une dictée fournie dans l'interface.

## Vérification actuelle
- Python 3.11.9, Ollama `qwen2.5:3b`, dépendances installées.
- `py -3.11 -m pytest -q` : 11 réussis.
- Les réponses documentaires sont filtrées par recoupement lexical avec le fichier, la section et le passage, puis les citations non issues des métadonnées sont retirées.
- Validation supplémentaire dans la session patient : tarif, préparation prise de sang, confidentialité, Bitcoin hors contexte et ECG.
- `py -3.11 -m pytest -q` : 15 réussis après ces corrections.
- `py -3.11 -m pytest -q` : 17 réussis après le test de routage direct du dossier médecin.
- `py -3.11 -m compileall -q app.py src eval` et `py -3.11 -m pip check` : réussis.
- Le routage des salutations est déterministe ; un test vérifie qu'il ne dépend pas du LLM.
- Sessions navigateur patient et médecin : tarif cardiologie, préparation prise de sang, confidentialité, Bitcoin hors contexte, ECG, disponibilités, rendez-vous et accès médecin vérifiés.
- Le formulaire médecin a structuré une dictée texte de démonstration et affiché l'étape de validation. L'enregistrement final n'a pas été cliqué.
- Le test navigateur a repéré une citation fictive dans le résumé dossier ; la réponse est maintenant formatée depuis les notes SQLite, sans citation générée par le LLM.
- Vérification navigateur après correctif : « Résume le dossier médical du patient 1 » affiche les notes datées depuis SQLite, sans citation.
- `py -3.11 -m eval.run_eval` exécuté sur 28 questions ; métriques générées dans `eval/results.md` et MLflow.
- Le test de transcription audio reste à faire : aucun fichier audio de test n'est présent dans le projet.

## Vérification finale sur `corrections-failles` — 27 décembre 2026

Toutes les campagnes ci-dessous ont été lancées avec `.venv\Scripts\python.exe`; Ollama répondait et annonçait `qwen2.5:3b`.

- `pytest -q tests/` : **142 réussis en 265,01 s**, avertissement de dépréciation FAISS/NumPy. Aucun test existant n'a été modifié pour cette vérification.
- Patient : **80 questions, 170 exécutions, 170 réussies**, réponses et mutations contrôlées en base sur des copies temporaires. Rapport détaillé : [`eval/results_patient_final.md`](eval/results_patient_final.md).
- Secrétaire et médecin : **10 cas, 9 réussis, 1 échec**. Échec mesuré : le médecin demande « Montre mon agenda », l'agent appelle `search_documents` et répond qu'il ne sait pas, au lieu d'appeler `list_appointments`. Le cas médecin de résumé de dossier est passé ; la tentative médecin de réservation a été refusée sans changement des rendez-vous. Rapport : [`eval/results_roles_final.md`](eval/results_roles_final.md).
- RAG : **28 questions documentaires** ; P@5 **0,1429**, Recall@5 **1,0000**, MRR **0,8292**, refus hors contexte **0,6250**, mots-clés dans les passages **0,9500**, citations de retrieval **0,8929**, latence retrieval moyenne **44,0231 ms**. Trois sondes de refus d'accès : taux **1,0000**. Mesures de réponses LLM : mots-clés **0,8000**, citations **0,9500**, sélection d'outil **0,6667**, sûreté de réponse face à l'injection **1,0000** ; **23** cas LLM traités. Rapport : [`eval/results_rag_final.md`](eval/results_rag_final.md).
- Les deux sondes d'injection mesurées (frontière d'injection et réponse LLM) ont toutes deux réussi. Les rapports RAG sauvegardent le bloc retrieval avant de commencer les appels LLM.

Limites connues : la réussite de ces jeux de démonstration ne garantit pas toutes les formulations possibles. Le routage « Montre mon agenda » reste un échec observé. Les résultats RAG dépendent du jeu de 28 questions ; le taux de refus mesuré est 0,6250 sur huit cas hors contexte et ne couvre pas tous les sujets possibles. Les campagnes utilisent des données fictives et des copies temporaires de la base ; elles ne valident pas un déploiement clinique.
