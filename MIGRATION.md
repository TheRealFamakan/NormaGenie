# Guide d'utilisation et de migration - NormaGenie RAG

Ce guide explique comment lancer l'application avec son assistant RAG en local, et comment la transferer facilement vers le compte de votre collegue (GitHub + hebergement gratuit Render).

## 1. Architecture du projet

- `index.html` : Interface web complete (navigation, fiches, quiz, et onglet Assistant IA).
- `build_index.py` : Script Python qui extrait le texte des PDF et des fiches pedagogiques pour generer `rag_chunks.json`.
- `rag_chunks.json` : Index texte pret a l'emploi (3663 morceaux, ~3.5 Mo). Pas besoin de GPU ni de re-indexer a chaque demarrage.
- `app.py` : Serveur Flask qui charge `rag_chunks.json`, recherche les passages pertinents (TF-IDF + correspondance de references NM) et interroge l'API Groq (`llama-3.3-70b-versatile`).
- `.env` : Contient la cle API Groq (ignore par Git via `.gitignore` pour ne jamais exposer la cle sur GitHub).

## 2. Lancer en local (sur votre PC ou celui de votre collegue)

1. Installer Python 3.10+ puis les dependances :
   ```bash
   pip install -r requirements.txt
   ```
2. Copier `.env.example` en `.env` et renseigner la cle Groq :
   ```env
   GROQ_API_KEY=gsk_votre_cle_ici
   GROQ_MODEL=openai/gpt-oss-120b
   PORT=5000
   ```
3. Demarrer le serveur :
   ```bash
   python app.py
   ```
4. Ouvrir dans le navigateur : `http://localhost:5000`

## 3. Migrer le projet vers votre collegue (GitHub + Render gratuit)

### Etape A : Transferer le depot GitHub
Votre collegue peut soit :
- Faire un **Fork** du depot `https://github.com/TheRealFamakan/NormaGenie`, soit
- Recevoir le dossier complet (sans `.env`), creer son propre depot GitHub et pousser le code (`git push`).

Note de securite : la cle API Groq ayant ete partagee pendant le developpement, il est recommande que votre collegue cree sa propre cle gratuite sur `https://console.groq.com` (ou que vous regeneriez la votre).

### Etape B : Deployer le backend RAG gratuitement sur Render
1. Creer un compte gratuit sur `https://render.com` et connecter le compte GitHub de votre collegue.
2. Cliquer sur **New +** > **Web Service** et selectionner le depot `NormaGenie`.
3. Configurer :
   - **Runtime** : `Python 3`
   - **Build Command** : `pip install -r requirements.txt`
   - **Start Command** : `gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --timeout 120`
4. Dans **Environment Variables**, ajouter :
   - `GROQ_API_KEY` = la cle API Groq
   - `GROQ_MODEL` = `openai/gpt-oss-120b`
5. Cliquer sur **Create Web Service**. Render fournira une URL publique (ex: `https://normagenie-rag.onrender.com`).

### Etape C : Relier GitHub Pages au backend Render
1. Dans `index.html`, renseigner la constante `DEFAULT_REMOTE_RAG_URL` avec l'URL Render :
   ```javascript
   const DEFAULT_REMOTE_RAG_URL = 'https://normagenie-rag.onrender.com';
   ```
2. Pousser la modification sur GitHub (`git add index.html && git commit -m "Config URL RAG" && git push`).
3. Activer GitHub Pages sur la branche `main` (Settings > Pages).
   *(Vous pouvez aussi saisir l'URL Render directement dans l'interface web via le bouton "Configurer serveur API" sans modifier le code.)*
