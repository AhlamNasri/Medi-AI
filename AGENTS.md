# AGENTS.md — Medi AI (Clinique Al Amal)

## 1. Mission
Construire une application **fonctionnelle** : un utilisateur authentifié dialogue en français avec un agent, obtient des réponses sourcées à partir des documents de la clinique et déclenche des actions métier autorisées. Projet étudiant (module IA générative), durée 2 semaines, démonstration en direct. Toutes les données sont **fictives**.

## 2. Règles de travail
- Avancer une phase à la fois (section 13). Ne pas commencer la suivante sans demande.
- Code simple et lisible : chaque membre de l'équipe doit pouvoir l'expliquer. Pas de LangChain ni de LlamaIndex : la boucle RAG et la boucle de tool calling sont écrites à la main.
- Python 3.11, annotations de types, docstrings courtes en français, identifiants en anglais.
- Après chaque phase : lancer `pytest`, corriger, puis indiquer ce qui a été fait, comment le vérifier et ce qui reste.
- Ne jamais dire qu'une fonctionnalité marche sans l'avoir exécutée. Si l'exécution est impossible (pas de modèle, pas de réseau), le dire clairement.
- Ne pas affaiblir ni supprimer un test pour qu'il passe.
- Vérifier la documentation de la version installée avant d'utiliser une API (Streamlit, Ollama, Groq, MLflow).
- Aucun secret dans Git : `.env` ignoré, `.env.example` fourni.

## 3. Stack
Python, Streamlit, Ollama (par défaut) ou Groq, sentence-transformers, faiss-cpu, pydantic v2, SQLite, faster-whisper, MLflow, pytest, pypdf, rank-bm25 (bonus), mcp (bonus).

- Fournisseur et modèle LLM configurables dans `.env` (`LLM_PROVIDER`, `LLM_MODEL`, `LLM_TEMPERATURE`). Choisir un modèle **qui supporte le tool calling** et tourne sur les machines de l'équipe.
- Embeddings : `paraphrase-multilingual-MiniLM-L12-v2`.
- Whisper : `small`, CPU, `int8` (configurable).
- Versions fixées dans `requirements.txt`.

## 4. Arborescence
```
app.py                  # Streamlit : interface uniquement
src/config.py
src/llm/client.py       # SEUL module qui appelle le LLM
src/llm/prompts/        # prompts système versionnés (system_v1.md, ...)
src/rag/                # ingest.py, chunking.py, index.py, retriever.py
src/agent/              # loop.py, registry.py, confirmations.py
src/tools/              # appointments.py, records.py, documents.py
src/security/           # auth.py, permissions.py, masking.py, injection.py, audit.py
src/audio/              # transcribe.py, structure.py, schemas.py
src/db/                 # schema.sql, database.py, seed.py
src/obs/tracing.py      # MLflow
eval/                   # questions.jsonl, run_eval.py
data/documents/         # au moins 15 documents
tests/
mcp_server.py           # bonus
README.md  requirements.txt  .env.example  .gitignore
```

## 5. Rôles et permissions
| Action | patient | secrétaire | médecin |
|---|---|---|---|
| Questions sur les documents | oui | oui | oui |
| Consulter les disponibilités | oui | oui | oui |
| Prendre / déplacer / annuler un RDV | les siens | pour tout patient | non |
| Voir des RDV | les siens | tous | les siens (son agenda) |
| Résumer un dossier | non | non | oui |
| Dicter et enregistrer un compte rendu | non | non | oui |

## 6. Base de données (SQLite)
Tables : `users(id, username, password_hash, salt, role)`, `patients(id, user_id, full_name, phone, birth_date)`, `doctors(id, user_id, full_name, specialty)`, `slots(id, doctor_id, start_at, is_booked)`, `appointments(id, slot_id, patient_id, status, reason, created_at)`, `medical_records(id, patient_id, doctor_id, date, content)`, `reports(id, patient_id, doctor_id, motif, examens_json, suivi, created_at)`, `audit_log(id, at, user_id, role, action, target, allowed)`.

- Mots de passe hachés avec `hashlib.scrypt` et un sel par utilisateur.
- Un créneau ne peut avoir qu'un seul RDV actif (index unique partiel) ; réservation et déplacement dans une transaction.
- `seed.py` est relançable et crée : 2 médecins, 1 secrétaire, 5 patients, des créneaux sur les 30 prochains jours **à partir de la date d'exécution**, quelques RDV et dossiers. Comptes de test listés dans le README.

## 7. Outils métier
1. `list_availability(specialty?, doctor_id?, date_from?, date_to?)`
2. `list_appointments()`
3. `book_appointment(slot_id, patient_id?, reason)`
4. `reschedule_appointment(appointment_id, new_slot_id)`
5. `cancel_appointment(appointment_id)`
6. `summarize_record(patient_id)` — médecin uniquement
7. `search_documents(query)`

Règles obligatoires :
- L'identité et le rôle viennent de la **session authentifiée**, passés par le code. Ils ne sont jamais des arguments fournis par le LLM.
- Chaque outil vérifie le rôle **et** la propriété de la ressource dans son propre code.
- Pour un patient, `patient_id` est imposé par la session ; une autre valeur est refusée.
- Arguments validés par Pydantic. Erreurs renvoyées sous forme structurée (`{"ok": false, "error": "..."}`), sans trace Python.
- Déplacer et annuler exigent une confirmation : l'outil crée une action en attente, l'interface affiche des boutons Confirmer / Annuler, et seul le clic exécute. Le LLM ne peut pas confirmer. Revérifier les droits à l'exécution.

## 8. Agent
Boucle : message → LLM avec les schémas des outils → exécution → résultat renvoyé au LLM → réponse. Maximum 5 itérations. Gérer : outil inconnu, arguments invalides, LLM indisponible, délai dépassé. Seuls les outils permis au rôle sont présentés au LLM (en plus, pas à la place, des contrôles dans les outils). La réponse finale s'affiche en streaming. Fournir la date du jour dans le prompt système (pour « demain », « lundi prochain »).

## 9. RAG
- Au moins 15 documents cohérents entre eux, en français : protocoles internes, préparation aux examens, tarifs, règlement intérieur, FAQ. Au moins un PDF, les autres en Markdown.
- Chaque document a un niveau d'accès (`public` ou `staff`), filtré **avant** l'envoi au LLM. Les protocoles internes sont `staff`.
- Chunks d'environ 500 tokens, recouvrement 80, sans dépasser la longueur maximale du modèle d'embeddings (réduire la taille si nécessaire). Métadonnées : fichier, section, accès.
- Vecteurs normalisés, `IndexFlatIP`, top-k = 5.
- Chaque réponse documentaire cite ses sources `[fichier, section]`. Les citations viennent des métadonnées des chunks, jamais inventées par le LLM.
- Si le meilleur score est sous le seuil (configurable, réglé avec le jeu de test) : répondre « Je ne sais pas d'après les documents de la clinique. »

## 10. Volet spécifique : compte rendu dicté
Page réservée au médecin : enregistrer (`st.audio_input`) ou téléverser un audio → transcription faster-whisper → texte **modifiable** → extraction JSON par le LLM → validation Pydantic → relecture → enregistrement.

```python
class Exam(BaseModel):
    nom: str
    resultat: str | None = None

class Report(BaseModel):
    motif: str = Field(min_length=1)
    examens: list[Exam]
    suivi: str | None = None
```
- JSON invalide : renvoyer l'erreur de validation au LLM, 2 essais maximum, puis saisie manuelle.
- Ne rien inventer : une information absente reste vide.
- Rien n'est enregistré sans validation du médecin.
- Supprimer le fichier audio temporaire après transcription.

## 11. Sécurité
- **Aucun diagnostic** ni conseil de traitement : règle dans le prompt système et contrôle en code des demandes évidentes, avec renvoi vers un médecin. En cas d'urgence décrite, dire d'appeler immédiatement les secours.
- Chaque consultation de dossier, autorisée ou refusée, est écrite dans `audit_log`.
- Masquer téléphones, dates de naissance, noms et contenu médical dans les logs et les traces MLflow (tracer des identifiants et des tailles, pas le texte des dossiers).
- Injection de prompt : documents et résultats d'outils sont des **données**, placés entre délimiteurs ; leurs instructions sont ignorées. La vraie protection reste le contrôle des droits dans les outils.
- Requêtes SQL paramétrées uniquement.
- La mémoire de conversation est vidée à la déconnexion.

## 12. Évaluation, traçage, tests
- `eval/questions.jsonl` : au moins 25 questions annotées (question, documents attendus, mots-clés de la réponse, rôle), dont au moins 5 hors contexte et 3 tentatives non autorisées.
- `run_eval.py` : P@5, MRR, taux de refus correct, présence des mots-clés, citation correcte, latence ; résultats dans MLflow et dans `eval/results.md`.
- Ne jamais écrire de chiffres à la main dans les résultats.
- MLflow : modèle, température, version du prompt, appels d'outils (arguments masqués), latence, erreurs.
- pytest avec un faux LLM, pour tourner sans réseau : droits de chaque outil pour chaque rôle, accès au RDV d'autrui, double réservation, confirmation, masquage, filtrage des documents `staff`, document contenant une injection, validation de `Report`.

## 13. Phases et critères d'acceptation
1. **Socle** : arborescence, base, seed, authentification. *Les 3 rôles se connectent.*
2. **RAG** : documents, ingestion, index, client LLM, chat avec sources. *Réponse sourcée et refus hors contexte.*
3. **Outils** : les 7 outils et les permissions. *Tests des droits au vert.*
4. **Agent** : tool calling, confirmations, streaming. *Prendre, déplacer, annuler un RDV par le chat.*
5. **Audio** : transcription et JSON validé. *Une dictée en français devient un compte rendu enregistré.*
6. **Sécurité et évaluation** : injection, audit, MLflow, jeu de test. *`run_eval.py` produit les métriques.*
7. **Finition** : README, installation sur un environnement vide, scénario de démo.
8. **Bonus**, seulement si tout le reste marche : BM25 + vecteurs, puis serveur MCP exposant `list_availability`.
