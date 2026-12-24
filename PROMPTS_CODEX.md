# Prompts pour Codex

Avant de commencer : créer un dépôt Git vide, y placer `AGENTS.md` à la racine et le PDF du sujet dans `docs/sujet.pdf`.

## Prompt unique (mode automatique)
```
Lis AGENTS.md et docs/sujet.pdf. Vérifie ma machine (Python, RAM, GPU, Ollama) et choisis le modèle.
Réalise ensuite les phases 1 à 7 à la suite, sans me demander d'accord entre les phases,
en respectant les règles de la section 2. À chaque phase : tests, vérification des critères,
commit, mise à jour de PROGRESS.md. Utilise le vrai modèle pour les essais du RAG et de l'agent.
À la fin, fais la phase 8 seulement si tout le reste marche, puis donne-moi les commandes de
lancement, les comptes de test et la liste de ce que je dois vérifier à la main.
```

## Si la session s'arrête avant la fin
```
Lis AGENTS.md et PROGRESS.md, vérifie l'état du code avec les tests,
puis continue à partir de la première phase non terminée, sans me demander d'accord.
```

## En cas d'erreur
```
Voici la commande lancée, le message d'erreur complet et ce que j'attendais : [coller ici].
Trouve la cause, explique-la, corrige-la et ajoute un test qui l'aurait détectée.
```
