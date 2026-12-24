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
py -3.11 -m pytest -q
py -3.11 -m eval.run_eval
```

L'évaluation écrit les métriques calculées dans `eval/results.md` et les enregistre dans MLflow local (`mlruns/`).

## Parcours de démonstration

1. Connecter `patient1` et demander le tarif cardiologie : la réponse doit citer le document tarifaire.
2. Poser une question hors des documents, par exemple le cours du bitcoin : Medi AI doit refuser de répondre d'après les documents.
3. Demander le dossier d'un autre patient : l'accès doit être refusé.
4. Demander les disponibilités puis réserver un créneau ; déplacer ou annuler un rendez-vous doit afficher la confirmation dans l'interface.
5. Connecter `medecin1`, téléverser un audio français, corriger la transcription, relire le JSON et valider l'enregistrement.

## Limites de la démo

Le seed crée un jeu fictif. Whisper télécharge ses poids à la première transcription. Les horaires générés sont des créneaux de démonstration et ne représentent pas un agenda clinique réel. Toute réponse médicale est hors périmètre : l'assistant ne diagnostique pas et ne conseille pas de traitement.
