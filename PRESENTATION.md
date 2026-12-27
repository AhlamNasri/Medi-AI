# Medi AI — Clinique Al Amal
## Document de présentation pour soutenance

---

## 1. Présentation du projet

**Medi AI** est un assistant conversationnel en français pour la **Clinique Al Amal** (clinique fictive, projet étudiant). Il permet à un utilisateur authentifié de :

- Dialoguer avec un agent intelligent en français
- Obtenir des réponses sourcées à partir des documents internes de la clinique
- Déclencher des actions métier autorisées (prendre un rendez-vous, consulter ses disponibilités, dicter un compte rendu, etc.)

**Toutes les données sont fictives.** Ce projet a été réalisé dans le cadre d'un module d'IA générative sur une durée de 2 semaines, avec une démonstration en direct comme objectif.

---

## 2. Les trois rôles et leurs permissions

L'application repose sur un système de rôles strict. Chaque utilisateur se connecte avec son identifiant et son mot de passe, et voit uniquement les fonctionnalités autorisées à son rôle.

| Action | Patient | Secrétaire | Médecin |
|---|---|---|---|
| Questions sur les documents (FAQ, tarifs, préparation examens…) | ✅ | ✅ | ✅ |
| Consulter les disponibilités | ✅ | ✅ | ✅ |
| Prendre / déplacer / annuler un RDV | Les siens uniquement | Pour tout patient | Non |
| Voir ses rendez-vous | Les siens | Tous | Son agenda |
| Résumer un dossier médical | ❌ | ❌ | ✅ |
| Dicter et enregistrer un compte rendu | ❌ | ❌ | ✅ |

### Comptes de démonstration (mot de passe : `demo123`)
- `patient1` à `patient5` → rôle **patient**
- `secretaire` → rôle **secrétaire**
- `medecin1`, `medecin2` → rôle **médecin**

---

## 3. Comment marche l'agent (boucle de tool calling)

L'agent est le "cerveau" de l'application. Il ne s'agit pas d'un simple chatbot : c'est une **boucle de tool calling écrite à la main** (sans LangChain ni LlamaIndex, comme l'exige le cahier des charges).

### Le principe

1. L'utilisateur envoie un message.
2. Le système construit le prompt avec le rôle authentifié, la date du jour et l'historique de la conversation.
3. Le modèle de langage (Ollama ou Groq) choisit soit de répondre directement, soit d'appeler un outil.
4. Si un outil est appelé, le code l'exécute, récupère le résultat, et le renvoie au modèle.
5. Le modèle produit alors la réponse finale, qui s'affiche en streaming.
6. Maximum 5 itérations pour éviter les boucles infinies.

### Exemple concret : "Je veux prendre un rendez-vous en cardiologie demain"

```
Utilisateur : "Je veux un rendez-vous en cardiologie demain"
    ↓
Agent appelle l'outil list_availability(spécialité=cardiologie, date=demain)
    ↓
L'outil renvoie la liste des créneaux libres
    ↓
Agent affiche les créneaux à l'utilisateur
    ↓
Utilisateur : "Je prends le premier créneau, motif : consultation"
    ↓
Agent prépare book_appointment(créneau X, motif="consultation")
    ↓
L'interface affiche un bouton "Confirmer / Annuler"
    ↓
Utilisateur clique sur "Confirmer"
    ↓
Le rendez-vous est réservé en base de données
```

### Sécurité de l'agent

- Seuls les outils autorisés au rôle de l'utilisateur sont présentés au modèle.
- L'identité et le rôle viennent de la **session authentifiée**, jamais des arguments fournis par le modèle.
- Chaque outil vérifie le rôle **et** la propriété de la ressource dans son propre code.
- Pour un patient, son `patient_id` est imposé par la session ; une autre valeur est refusée.
- Déplacer et annuler exigent une confirmation explicite via l'interface (le modèle ne peut pas confirmer).

---

## 4. Comment marche le RAG (Recherche Augmentée par Génération)

Le **RAG** permet à l'agent de répondre à des questions factuelles en s'appuyant sur des documents réels, plutôt que sur sa mémoire interne.

### Architecture du RAG

```
Documents (Markdown + PDF)
    ↓
Ingestion (lecture des fichiers)
    ↓
Découpage en chunks (~500 tokens, recouvrement 80)
    ↓
Embeddings (paraphrase-multilingual-MiniLM-L12-v2)
    ↓
Index vectoriel FAISS (IndexFlatIP, vecteurs normalisés)
    ↓
Recherche top-k = 5 chunks les plus pertinents
    ↓
Filtrage par niveau d'accès (public / staff) avant envoi au LLM
    ↓
Le LLM génère la réponse avec citations [fichier, section]
```

### Étapes détaillées

1. **Ingestion** : On lit tous les documents du dossier `data/documents/`. Il y en a 19 (Markdown + 1 PDF).
2. **Découpage** : Chaque document est découpé en morceaux de texte (chunks) d'environ 500 tokens avec un recouvrement de 80 tokens, pour ne pas perdre le contexte entre deux chunks.
3. **Embeddings** : Chaque chunk est converti en vecteur numérique avec le modèle `paraphrase-multilingual-MiniLM-L12-v2` (multilingue, fonctionne bien en français).
4. **Indexation** : Les vecteurs sont stockés dans FAISS, une bibliothèque de recherche vectorielle efficace.
5. **Recherche** : Quand l'utilisateur pose une question, on convertit sa question en vecteur, on cherche les 5 chunks les plus proches dans l'index.
6. **Filtrage d'accès** : Les documents dont le nom commence par `interne_` sont marqués `staff` et ne sont pas accessibles aux patients.
7. **Génération sourcée** : Le LLM reçoit les chunks pertinents et doit répondre en citant ses sources au format `[fichier, section]`.

### Gestion des cas limites

- Si le meilleur score de similarité est sous un seuil configurable : l'agent répond exactement « Je ne sais pas d'après les documents de la clinique. » (pas d'invention).
- Si la question est hors contexte (ex: cours du bitcoin), le RAG ne trouve rien et l'agent refuse de répondre.

---

## 5. Les 7 outils métier

L'agent peut appeler 7 outils, chacun avec sa propre validation et ses contrôles de droits :

| Outil | Description | Rôles autorisés |
|---|---|---|
| `list_availability` | Consulter les créneaux libres | Tous |
| `list_appointments` | Voir les rendez-vous | Tous (selon rôle) |
| `book_appointment` | Prendre un rendez-vous | Patient, Secrétaire |
| `reschedule_appointment` | Déplacer un rendez-vous | Patient, Secrétaire |
| `cancel_appointment` | Annuler un rendez-vous | Patient, Secrétaire |
| `summarize_record` | Résumer un dossier médical | Médecin uniquement |
| `search_documents` | Rechercher dans les documents | Tous |

### Règles obligatoires pour chaque outil

- **Arguments validés par Pydantic** (vérification des types et contraintes).
- **Erreurs structurées** : `{"ok": false, "error": "..."}` sans trace Python.
- **Confirmation** : Déplacer et annuler créent une action en attente ; l'interface affiche des boutons Confirmer / Annuler ; seul le clic exécute.
- **Pas de diagnostic** : l'agent ne pose aucun diagnostic ni conseil de traitement.

---

## 6. Sécurité

La sécurité est un pilier central du projet. Plusieurs couches se superposent :

### A. Authentification
- Mots de passe hachés avec `hashlib.scrypt` et un sel par utilisateur.
- Base de données SQLite avec tables : utilisateurs, patients, médecins, créneaux, rendez-vous, dossiers médicaux, comptes rendus, journal d'audit.
- La mémoire de conversation est vidée à la déconnexion.

### B. Contrôle des permissions
- Chaque outil vérifie le rôle et la propriété de la ressource (ex: un patient ne peut voir que ses propres rendez-vous).
- Index unique partiel sur les créneaux : un créneau ne peut avoir qu'un seul rendez-vous actif.

### C. Journal d'audit
- Chaque consultation de dossier, autorisée ou refusée, est écrite dans `audit_log` (identifiants uniquement, pas de données médicales).

### D. Masquage des données sensibles
- Téléphones, dates de naissance, noms et contenu médical sont masqués dans les logs et les traces MLflow (on trace des identifiants et des tailles, pas le texte).

### E. Protection contre l'injection de prompt
- Les documents et résultats d'outils sont traités comme des **données non fiables**, placés entre délimiteurs `<donnees_non_fiables>...</donnees_non_fiables>`.
- Leurs instructions sont ignorées ; seule leur contenu factuel est analysé.

### F. Sécurité médicale
- Aucun diagnostic ni conseil de traitement (règle dans le prompt système + contrôle en code).
- En cas d'urgence décrite, l'agent renvoie vers un médecin ou conseille d'appeler les secours.

---

## 7. Volet spécifique : compte rendu dicté (médecin uniquement)

Une page réservée au médecin permet de créer un compte rendu médical à partir d'un audio :

1. **Enregistrement ou import audio** : `st.audio_input` ou téléversement (WAV, MP3, M4A, WEBM).
2. **Transcription** : faster-whisper (modèle `small`, CPU, int8) convertit l'audio en texte.
3. **Édition** : le texte transcrit est modifiable par le médecin.
4. **Extraction JSON** : le LLM extrait les champs (motif, examens, suivi) au format JSON.
5. **Validation Pydantic** : le JSON est validé avec un schéma strict. En cas d'erreur, l'erreur est renvoyée au LLM (2 essais maximum, puis saisie manuelle).
6. **Relecture et validation** : le médecin relit les champs et confirme avant enregistrement.
7. **Suppression du fichier audio temporaire** après transcription.

```python
class Exam(BaseModel):
    nom: str
    resultat: str | None = None

class Report(BaseModel):
    motif: str = Field(min_length=1)
    examens: list[Exam]
    suivi: str | None = None
```

---

## 8. Stack technique

| Composant | Technologie |
|---|---|
| Interface | Streamlit |
| Langage | Python 3.11 |
| LLM | Ollama (`qwen2.5:3b`) ou Groq |
| Embeddings | `paraphrase-multilingual-MiniLM-L12-v2` |
| Index vectoriel | FAISS (`IndexFlatIP`) |
| Base de données | SQLite |
| Transcription audio | faster-whisper (`small`, CPU, int8) |
| Traçage | MLflow |
| Tests | pytest |
| Validation des données | Pydantic v2 |
| Recherche textuelle | rank-bm25 (hybride avec FAISS) |

---

## 9. Évaluation et traçage

- **Jeu de test** : 25 questions annotées (question, documents attendus, mots-clés, rôle), dont 5 hors contexte et 3 tentatives non autorisées.
- **Métriques** : P@5, MRR, taux de refus correct, présence des mots-clés, citation correcte, latence.
- **MLflow** : enregistre le modèle, la température, la version du prompt, les appels d'outils (arguments masqués), la latence et les erreurs.
- **Tests unitaires** : avec un faux LLM, pour tourner sans réseau (droits de chaque outil, accès au rendez-vous d'autrui, double réservation, confirmation, masquage, filtrage des documents staff, injection, validation du compte rendu).

---

## 10. Scénarios de démonstration (pour votre présentation)

Voici 5 scénarios prêts à présenter :

1. **Connexion patient** : Se connecter avec `patient1` / `demo123`, demander "Quel est le prix de la consultation de cardiologie ?" → la réponse cite le document tarifaire `[tarifs.md, Consultation de cardiologie]`.

2. **Refus hors contexte** : Demander "Quel est le cours du bitcoin ?" → Medi AI répond "Je ne sais pas d'après les documents de la clinique."

3. **Contrôle d'accès** : Demander le dossier d'un autre patient → l'accès est refusé et consigné dans l'audit.

4. **Prise de rendez-vous** : Demander les disponibilités en cardiologie, choisir un créneau, confirmer la réservation → le rendez-vous est créé.

5. **Compte rendu dicté (médecin)** : Se connecter avec `medecin1`, enregistrer un audio en français, corriger la transcription, valider le JSON, enregistrer le compte rendu.

---

## 11. Apparence : thèmes clair, sombre et système

L'application propose un sélecteur de thème dans la barre latérale avec trois options :

- **Système** : suit le thème du navigateur ou du système d'exploitation (clair ou sombre selon les préférences de l'utilisateur).
- **Clair** : interface avec fond blanc et texte sombre.
- **Sombre** : interface avec fond sombre et texte clair, plus confortable dans un environnement peu éclairé.

Le choix est mémorisé pendant la session et appliqué instantanément à toute l'interface (bannière, sidebar, tableaux, chat, formulaires, boutons).

## 12. Installation et lancement

```powershell
# Créer l'environnement virtuel
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1

# Installer les dépendances
python -m pip install -r requirements.txt

# Configurer l'environnement
Copy-Item .env.example .env

# Télécharger le modèle LLM
ollama pull qwen2.5:3b

# Construire l'index documentaire
python -m src.rag.ingest

# Lancer l'application
streamlit run app.py
```

---

## 13. Résumé pour la présentation

Medi AI est une application complète qui combine :
- **RAG** pour répondre de manière sourcée à partir de documents réels
- **Agent avec tool calling** pour exécuter des actions métier (rendez-vous, comptes rendus)
- **Sécurité multi-couches** (authentification, permissions, audit, masquage, anti-injection)
- **Interface Streamlit** adaptée à chaque rôle

C'est un démonstrateur fonctionnel qui montre comment une IA générative peut être intégrée de manière sûre et contrôlée dans un contexte de santé (fictif).

---

*Projet étudiant — Module IA générative — Données fictives uniquement*