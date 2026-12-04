"""
build_index.py - Construit l'index RAG (rag_chunks.json) a partir :
1. Des fiches pedagogiques structurees dans index.html (NORMS_DATA)
2. Du texte extrait des PDF dans data/Normes Marocaines  Classees/
3. Des metadonnees (titre, reference, domaine) de tous les PDF disponibles (y compris les scans)
"""

import json
import os
import re
import unicodedata
from pathlib import Path
from pypdf import PdfReader

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
INDEX_HTML = BASE_DIR / "index.html"
OUTPUT_FILE = BASE_DIR / "rag_chunks.json"

CHUNK_SIZE = 900      # caracteres par morceau
CHUNK_OVERLAP = 150   # chevauchement entre morceaux


def clean_text(text: str) -> str:
    if not text:
        return ""
    text = text.replace("\x00", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def split_chunks(text: str, chunk_size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP):
    text = clean_text(text)
    if not text:
        return []
    if len(text) <= chunk_size:
        return [text]

    chunks = []
    start = 0
    while start < len(text):
        end = start + chunk_size
        if end < len(text):
            # Essayer de couper proprement sur une fin de phrase ou un espace
            for sep in [". ", ".\n", "\n", " "]:
                pos = text.rfind(sep, start + int(chunk_size * 0.6), end)
                if pos != -1:
                    end = pos + len(sep)
                    break
        chunk = text[start:end].strip()
        if len(chunk) > 40:
            chunks.append(chunk)
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return chunks


def extract_norms_from_html():
    """Extrait les 77 fiches pedagogiques de NORMS_DATA dans index.html."""
    html = INDEX_HTML.read_text(encoding="utf-8")
    m = re.search(r"const NORMS_DATA = \[(.*?)\];\s*\n", html, re.DOTALL)
    if not m:
        print("Attention: NORMS_DATA non trouve dans index.html")
        return []

    raw_array = "[" + m.group(1) + "]"
    # Convertir les cles JS non quotees en JSON valide pour parsing simple
    # Plus sur : parser objet par objet via regex sur les champs connus
    fiches = []
    obj_blocks = re.findall(r"\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", m.group(1))
    for block in obj_blocks:
        def get_str(key):
            km = re.search(rf'\b{key}\s*:\s*"((?:[^"\\]|\\.)*)"', block)
            return km.group(1).encode("utf-8").decode("unicode_escape") if km else ""

        def get_list(key):
            lm = re.search(rf'\b{key}\s*:\s*\[(.*?)\]', block, re.DOTALL)
            if not lm:
                return []
            return re.findall(r'"((?:[^"\\]|\\.)*)"', lm.group(1))

        ref = get_str("ref")
        title = get_str("title")
        if not ref or not title:
            continue
        fiches.append({
            "id": get_str("id"),
            "ref": ref,
            "title": title,
            "domain": get_str("domain"),
            "domainLabel": get_str("domainLabel"),
            "year": get_str("year"),
            "path": get_str("path"),
            "objectif": get_str("objectif"),
            "equipements": get_list("equipements"),
            "modeOperatoire": get_str("modeOperatoire"),
            "criteres": get_str("criteres"),
            "application": get_str("application"),
        })
    return fiches


def guess_domain(rel_path: str) -> str:
    p = rel_path.upper()
    if "BETON" in p:
        return "Beton"
    if "ENROBE" in p:
        return "Enrobes"
    if "GRANULAT" in p:
        return "Granulats"
    if "LIANTS" in p or "BITUME" in p:
        return "Liants & Bitumes"
    if "SOLS" in p:
        return "Sols"
    return "Non classees"


def guess_ref_from_filename(filename: str) -> str:
    stem = Path(filename).stem
    m = re.match(r"^(NM[\s\.\-\[\]0-9]+)", stem, re.IGNORECASE)
    if m:
        return re.sub(r"\s+", " ", m.group(1)).strip()
    return stem[:30]


def main():
    chunks = []
    chunk_id = 0

    # 1. Indexer les fiches pedagogiques de index.html
    fiches = extract_norms_from_html()
    print(f"Fiches pedagogiques extraites de index.html : {len(fiches)}")
    fiche_by_norm_path = {}
    for f in fiches:
        norm_p = unicodedata.normalize("NFC", f["path"])
        fiche_by_norm_path[norm_p] = f
        equip_str = ", ".join(f["equipements"]) if f["equipements"] else "Non precise"
        text = (
            f"Fiche pedagogique - {f['ref']} : {f['title']} ({f['domainLabel']}, {f['year']}).\n"
            f"Objectif : {f['objectif']}\n"
            f"Equipements necessaires : {equip_str}.\n"
            f"Mode operatoire : {f['modeOperatoire']}\n"
            f"Criteres de conformite : {f['criteres']}\n"
            f"Domaines d'application : {f['application']}"
        )
        chunks.append({
            "id": chunk_id,
            "source_type": "fiche",
            "ref": f["ref"],
            "title": f["title"],
            "domain": f["domainLabel"],
            "page": "Fiche",
            "path": f["path"],
            "text": text,
        })
        chunk_id += 1

    # 2. Indexer tous les PDF dans data/
    pdf_files = []
    for dirpath, _, filenames in os.walk(DATA_DIR):
        if "__MACOSX" in dirpath:
            continue
        for fname in sorted(filenames):
            if fname.lower().endswith(".pdf"):
                pdf_files.append(Path(dirpath) / fname)

    print(f"Fichiers PDF trouves : {len(pdf_files)}")
    pdf_with_text = 0
    pdf_scanned_only = 0
    pdf_errors = 0

    # Trouver le sous-dossier racine "Normes Marocaines  Classées" pour construire des chemins relatifs propres
    root_folder_name = None
    for item in DATA_DIR.iterdir():
        if item.is_dir() and "Normes" in item.name:
            root_folder_name = item.name
            break

    for pdf_path in pdf_files:
        try:
            rel_from_data = pdf_path.relative_to(DATA_DIR).as_posix()
            if root_folder_name and rel_from_data.startswith(root_folder_name + "/"):
                rel_path = rel_from_data[len(root_folder_name) + 1:]
            else:
                rel_path = rel_from_data
        except ValueError:
            rel_path = pdf_path.name

        norm_rel = unicodedata.normalize("NFC", rel_path)
        fiche_meta = fiche_by_norm_path.get(norm_rel)
        ref = fiche_meta["ref"] if fiche_meta else guess_ref_from_filename(pdf_path.name)
        title = fiche_meta["title"] if fiche_meta else Path(pdf_path.name).stem
        domain = fiche_meta["domainLabel"] if fiche_meta else guess_domain(rel_path)

        extracted_pages = 0
        try:
            reader = PdfReader(str(pdf_path))
            for page_idx, page in enumerate(reader.pages, start=1):
                page_text = clean_text(page.extract_text() or "")
                if len(page_text) < 40:
                    continue
                extracted_pages += 1
                for part in split_chunks(page_text):
                    chunks.append({
                        "id": chunk_id,
                        "source_type": "pdf",
                        "ref": ref,
                        "title": title,
                        "domain": domain,
                        "page": f"p.{page_idx}",
                        "path": rel_path,
                        "text": f"[{ref} - {title} | {domain} | Page {page_idx}]\n{part}",
                    })
                    chunk_id += 1

            if extracted_pages > 0:
                pdf_with_text += 1
            else:
                pdf_scanned_only += 1
                # Ajouter une entree catalogue pour que le RAG sache que le PDF existe
                if not fiche_meta:
                    chunks.append({
                        "id": chunk_id,
                        "source_type": "catalogue",
                        "ref": ref,
                        "title": title,
                        "domain": domain,
                        "page": "PDF scanne",
                        "path": rel_path,
                        "text": f"Norme disponible au catalogue (document PDF scanne) : {ref} - {title}. Domaine : {domain}. Fichier : {pdf_path.name}.",
                    })
                    chunk_id += 1
        except Exception:
            pdf_errors += 1
            if not fiche_meta:
                chunks.append({
                    "id": chunk_id,
                    "source_type": "catalogue",
                    "ref": ref,
                    "title": title,
                    "domain": domain,
                    "page": "Catalogue",
                    "path": rel_path,
                    "text": f"Norme referencee au catalogue : {ref} - {title}. Domaine : {domain}. Fichier : {pdf_path.name}.",
                })
                chunk_id += 1

    OUTPUT_FILE.write_text(json.dumps(chunks, ensure_ascii=False), encoding="utf-8")
    size_mb = OUTPUT_FILE.stat().st_size / (1024 * 1024)
    print("\n--- Resume de l'indexation ---")
    print(f"PDF avec texte extrait : {pdf_with_text}")
    print(f"PDF scannes (sans texte) : {pdf_scanned_only}")
    print(f"PDF en erreur de lecture : {pdf_errors}")
    print(f"Total de morceaux (chunks) indexes : {len(chunks)}")
    print(f"Fichier genere : {OUTPUT_FILE} ({size_mb:.2f} Mo)")


if __name__ == "__main__":
    main()
