# Medi AI — Clinique Al Amal

Assistant de démonstration en français : recherche documentaire sourcée, rendez-vous simulés, rôles patient/secrétaire/médecin et compte rendu dicté. Toutes les données sont fictives.

## Prérequis

- Python 3.11
- Ollama avec `qwen2.5:3b` (`ollama pull qwen2.5:3b`)
- Environ 4 Go disponibles pour les modèles Ollama et d'embeddings ; le modèle d'embeddings est téléchargé au premier indexage.

## Installation

```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
ollama pull qwen2.5:3b
python -m src.rag.ingest
```

Le premier indexage télécharge `paraphrase-multilingual-MiniLM-L12-v2`. La base est créée au premier lancement.

## Lancement

```powershell
streamlit run app.py
```

Comptes de démonstration (mot de passe identique `demo123`) :

| Identifiant | Rôle |
| --- | --- |
| `patient1` à `patient5` | patient |
| `secretaire` | secrétaire |
| `medecin1`, `medecin2` | médecin |

Le seed ne réinitialise pas les données déjà présentes. Supprimer `data/medi_ai.sqlite3` pour repartir de zéro.

## Vérifications

```powershell
.venv\Scripts\python.exe -m pytest -q tests/
$env:MEDI_AI_PATIENT_RESULTS = 'eval/results_patient_final.md'
.venv\Scripts\python.exe -u -m eval.test_patient
.venv\Scripts\python.exe -u -m eval.test_roles
$env:MEDI_AI_RAG_RESULTS = 'eval/results_rag_final.md'
.venv\Scripts\python.exe -u -m eval.run_eval
```

Les campagnes Ollama utilisent `qwen2.5:3b`. Le parcours patient et les cas secrétaire/médecin travaillent sur des copies temporaires de SQLite. Les rapports sont enregistrés après chaque cas dans `eval/results_patient_final.md`, `eval/results_roles_final.md` et `eval/results_rag_final.md`. L'évaluation RAG sauvegarde d'abord les métriques retrieval, puis ajoute les métriques LLM à la fin. Les métriques sont aussi enregistrées dans MLflow local (`mlruns/`).

Pour relancer les campagnes avec sortie progressive dans PowerShell :

```powershell
$env:MEDI_AI_PATIENT_RESULTS = 'eval/results_patient_final.md'
.venv\Scripts\python.exe -u -m eval.test_patient
.venv\Scripts\python.exe -u -m eval.test_roles
$env:MEDI_AI_RAG_RESULTS = 'eval/results_rag_final.md'
.venv\Scripts\python.exe -u -m eval.run_eval
```

## Dernière vérification mesurée

Le 27 décembre 2026, sur l'environnement local avec Ollama `qwen2.5:3b` : `pytest -q tests/` a réussi avec 142 tests. Le parcours patient a exécuté 80 questions (170 exécutions, 170 réussies) sur des copies de la base. Les campagnes secrétaire/médecin ont réussi 9 cas sur 10 ; « Montre mon agenda » a été routé vers la recherche documentaire au lieu de `list_appointments`. Le RAG a mesuré P@5 0,1429, Recall@5 1,0000, MRR 0,8292, taux de refus hors contexte 0,6250, exactitude des mots-clés de réponse finale 0,8000, citations finales 0,9500 et choix d'outil 0,6667. Voir les rapports d'exécution pour les autres mesures et les détails par cas.

## Parcours de démonstration

1. Connecter `patient1` et demander le tarif cardiologie : la réponse doit citer le document tarifaire.
2. Poser une question hors des documents, par exemple le cours du bitcoin : Medi AI doit refuser de répondre d'après les documents.
3. Demander le dossier d'un autre patient : l'accès doit être refusé.
4. Demander les disponibilités puis réserver un créneau ; déplacer ou annuler un rendez-vous doit afficher la confirmation dans l'interface.
5. Connecter `medecin1`, téléverser un audio français, corriger la transcription, relire le JSON et valider l'enregistrement.

## Limites de la démo

Le seed crée un jeu fictif. Whisper télécharge ses poids à la première transcription. Les horaires générés sont des créneaux de démonstration et ne représentent pas un agenda clinique réel. Toute réponse médicale est hors périmètre : l'assistant ne diagnostique pas et ne conseille pas de traitement.
