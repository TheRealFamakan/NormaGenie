"""
app.py - Serveur backend RAG pour NormaGenie
Charge l'index rag_chunks.json, recherche les passages pertinents (TF-IDF + boost references NM)
et interroge l'API Groq pour generer des reponses sourcees.
Sert aussi les fichiers statiques (index.html, data/) pour une utilisation locale simple.
"""

import json
import os
import re
import unicodedata
from pathlib import Path

import numpy as np
import requests
from dotenv import load_dotenv
from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
INDEX_FILE = BASE_DIR / "rag_chunks.json"

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip()
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"

app = Flask(__name__, static_folder=None)
CORS(app)

# Etat global de l'index
CHUNKS = []
VECTORIZER = None
TFIDF_MATRIX = None
NORM_CODES_PER_CHUNK = []


def normalize_code(text: str) -> str:
    """Normalise une reference de norme (ex: 'NM 10.1.008' -> '101008') pour matching exact."""
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]", "", t)


def extract_norm_numbers(query: str):
    """Extrait les numeros de normes mentionnes dans la question (ex: 10.1.008, 13 1 034)."""
    patterns = re.findall(r"(?:nm\s*)?\d{2}[\s\.\-]+\d[\s\.\-]+\d{2,3}", query, re.IGNORECASE)
    return [re.sub(r"[^0-9]", "", p) for p in patterns]


def load_index():
    global CHUNKS, VECTORIZER, TFIDF_MATRIX, NORM_CODES_PER_CHUNK
    if not INDEX_FILE.exists():
        raise FileNotFoundError(
            f"Fichier d'index introuvable : {INDEX_FILE}. Lancez d'abord 'python build_index.py'."
        )

    with open(INDEX_FILE, "r", encoding="utf-8") as f:
        CHUNKS = json.load(f)

    texts = [c["text"] for c in CHUNKS]
    VECTORIZER = TfidfVectorizer(
        strip_accents="unicode",
        lowercase=True,
        ngram_range=(1, 2),
        max_features=60000,
        sublinear_tf=True,
    )
    TFIDF_MATRIX = VECTORIZER.fit_transform(texts)
    NORM_CODES_PER_CHUNK = [normalize_code(c.get("ref", "") + " " + c.get("title", "")) for c in CHUNKS]
    print(f"Index RAG charge : {len(CHUNKS)} morceaux prets.")


def search_chunks(query: str, top_k: int = 6):
    if not CHUNKS or TFIDF_MATRIX is None:
        return []

    q_vec = VECTORIZER.transform([query])
    scores = cosine_similarity(q_vec, TFIDF_MATRIX).flatten()

    # Boost si la question cite explicitement une reference de norme (ex: 10.1.008)
    norm_nums = extract_norm_numbers(query)
    if norm_nums:
        for i, code in enumerate(NORM_CODES_PER_CHUNK):
            for num in norm_nums:
                if num in code:
                    scores[i] += 0.45

    # Leger boost pour les fiches pedagogiques structurees
    for i, c in enumerate(CHUNKS):
        if c.get("source_type") == "fiche" and scores[i] > 0.05:
            scores[i] += 0.08

    ranked_indices = np.argsort(scores)[::-1]

    selected = []
    seen_texts = set()
    per_ref_count = {}

    for idx in ranked_indices:
        score = float(scores[idx])
        if score <= 0.03 and len(selected) >= 2:
            break
        if score <= 0.01:
            break

        chunk = CHUNKS[int(idx)]
        sig = chunk["text"][:120]
        if sig in seen_texts:
            continue

        ref = chunk.get("ref", "")
        # Limiter a 3 morceaux max d'une meme norme pour garder des sources variees
        if per_ref_count.get(ref, 0) >= 3 and not norm_nums:
            continue

        seen_texts.add(sig)
        per_ref_count[ref] = per_ref_count.get(ref, 0) + 1
        selected.append((chunk, score))
        if len(selected) >= top_k:
            break

    return selected


def call_groq(question: str, retrieved, history=None):
    if not GROQ_API_KEY:
        raise ValueError("Cle API Groq manquante. Verifiez la variable GROQ_API_KEY dans .env.")

    context_blocks = []
    for idx, (chunk, score) in enumerate(retrieved, start=1):
        context_blocks.append(
            f"[Source {idx}] Reference: {chunk['ref']} | Titre: {chunk['title']} | "
            f"Domaine: {chunk['domain']} | Emplacement: {chunk['page']}\n"
            f"{chunk['text']}"
        )

    context_text = "\n\n---\n\n".join(context_blocks) if context_blocks else "Aucun extrait trouve dans l'index."

    system_prompt = (
        "Tu es l'assistant pedagogique de NormaGenie, dedie aux normes marocaines du genie civil.\n"
        "Regles strictes :\n"
        "1. Reponds en francais clair, structure et pedagogique pour un etudiant ou ingenieur en genie civil.\n"
        "2. Appuie-toi UNIQUEMENT sur les extraits de normes fournis ci-dessous.\n"
        "3. Cite toujours les references exactes des normes utilisees (ex: NM 10.1.008, page ou fiche).\n"
        "4. Si l'extrait indique qu'une norme est uniquement un PDF scanne sans texte extrait ou que "
        "l'information demandee n'est pas dans les extraits, dis-le honnetement sans inventer de valeurs numeriques, "
        "et invite l'utilisateur a ouvrir le PDF source.\n"
        "5. N'utilise aucun emoji dans tes reponses."
    )

    messages = [{"role": "system", "content": system_prompt}]

    if history and isinstance(history, list):
        for msg in history[-4:]:
            role = msg.get("role")
            content = msg.get("content", "")
            if role in ("user", "assistant") and content:
                messages.append({"role": role, "content": content[:1000]})

    user_prompt = (
        f"Extraits des normes disponibles :\n\n{context_text}\n\n"
        f"=== Question de l'utilisateur ===\n{question}"
    )
    messages.append({"role": "user", "content": user_prompt})

    resp = requests.post(
        GROQ_URL,
        headers={
            "Authorization": f"Bearer {GROQ_API_KEY}",
            "Content-Type": "application/json",
        },
        json={
            "model": GROQ_MODEL,
            "messages": messages,
            "temperature": 0.2,
            "max_tokens": 1200,
        },
        timeout=45,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Erreur API Groq ({resp.status_code}) : {resp.text[:300]}")

    data = resp.json()
    return data["choices"][0]["message"]["content"].strip()


@app.route("/health", methods=["GET"])
def health():
    return jsonify({
        "status": "ok",
        "chunks": len(CHUNKS),
        "model": GROQ_MODEL,
        "groq_configured": bool(GROQ_API_KEY),
    })


@app.route("/api/ask", methods=["POST"])
def api_ask():
    body = request.get_json(silent=True) or {}
    question = (body.get("question") or "").strip()
    history = body.get("history") or []

    if not question:
        return jsonify({"error": "Veuillez saisir une question."}), 400

    try:
        retrieved = search_chunks(question, top_k=6)
        answer = call_groq(question, retrieved, history=history)

        sources = []
        seen_src = set()
        for chunk, score in retrieved:
            key = (chunk["ref"], chunk["page"])
            if key in seen_src:
                continue
            seen_src.add(key)
            sources.append({
                "ref": chunk["ref"],
                "title": chunk["title"],
                "domain": chunk["domain"],
                "page": chunk["page"],
                "path": chunk["path"],
                "source_type": chunk["source_type"],
                "score": round(score, 3),
                "excerpt": chunk["text"][:220].replace("\n", " ") + "...",
            })

        return jsonify({"answer": answer, "sources": sources})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


# Servir index.html et data/ en local pour demarrage en 1 clic
@app.route("/")
def serve_index():
    return send_from_directory(BASE_DIR, "index.html")


@app.route("/<path:filename>")
def serve_static(filename):
    target = BASE_DIR / filename
    if target.exists() and target.is_file():
        return send_from_directory(BASE_DIR, filename)
    return jsonify({"error": "Fichier non trouve"}), 404


# Charger l'index au demarrage (compatible gunicorn et python app.py)
load_index()

if __name__ == "__main__":
    port = int(os.getenv("PORT", 5000))
    print(f"NormaGenie RAG pret sur http://localhost:{port}")
    app.run(host="0.0.0.0", port=port, debug=False)
