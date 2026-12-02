"""
ingest.py - HEC Policy RAG: PDF ingestion + vector indexing (ChromaDB)

Run from the backend/ folder with the venv active:
    python ingest.py                          # rebuild the index from all PDFs in docs/
    python ingest.py --keep                   # add PDFs without deleting the existing index
    python ingest.py --test "your question"   # run a test search on the index
    python ingest.py --test "question" --policy gep   # test search on one policy only
    python ingest.py --sections uge           # print the section labels found for a policy
"""

import argparse
import re
import sys
import time
import unicodedata
from collections import Counter
from pathlib import Path

import chromadb
import pymupdf
from sentence_transformers import SentenceTransformer

# Make Windows PowerShell print any character safely
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# ----------------------------------------------------------------------------
# Configuration
# ----------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent
DOCS_DIR = BASE_DIR / "docs"
CHROMA_DIR = BASE_DIR / "chroma_db"
COLLECTION_NAME = "hec_policies"

EMBED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"

CHUNK_SIZE = 1000      # target characters per chunk
CHUNK_OVERLAP = 150    # characters repeated at the start of the next chunk
MIN_CHUNK_CHARS = 40   # ignore fragments with fewer new characters than this

# filename -> (policy_id, display name)
POLICY_CATALOG = {
    "Graduate-Education-Policy.pdf": ("gep", "HEC Graduate Education Policy"),
    "Undergraduate-Education-Policy.pdf": ("uge", "HEC Undergraduate Education Policy"),
    "Anti-Harassment-Policy.pdf": ("harassment", "HEC Policy on Protection Against Harassment"),
    "Anti-Plagiarism-Policy.pdf": ("plagiarism", "HEC Anti-Plagiarism Policy"),
    "Final-Examination-Policy-Guidelines.pdf": ("exam", "HEC Final Examination Policy Guidelines"),
    "ODL-Policy.pdf": ("odl", "HEC Open and Distance Learning (ODL) Policy"),
}

# ----------------------------------------------------------------------------
# Text cleaning and heading / clause detection
# ----------------------------------------------------------------------------
KEYWORD_HEADING_RE = re.compile(
    r"^(Section|SECTION|Article|ARTICLE|Chapter|CHAPTER|Clause|CLAUSE|Part|PART|"
    r"Annex|ANNEX|Annexure|ANNEXURE|Appendix|APPENDIX)\s+[0-9IVXLivxl]+\b.{0,90}$"
)
NUMBERED_HEADING_RE = re.compile(r"^\d{1,2}(?:\.\d{1,2}){0,3}[.)]?\s+[A-Z][^.!?;]{2,90}$")
CLAUSE_RE = re.compile(r"^\(?(\d{1,2}(?:\.\d{1,2}){1,3})\.?\)?(?:\s|$)")
PAGE_NOISE_RE = re.compile(r"^(page\s*)?\d+(\s*(of|/)\s*\d+)?$", re.IGNORECASE)
TOC_LEADER_RE = re.compile(r"(\.\s?){5,}\s*\d*\s*$")


def clean_line(line: str) -> str:
    line = unicodedata.normalize("NFKC", line)  # fixes ligatures like "ﬁ" -> "fi"
    line = line.replace("\u00a0", " ").replace("\u200b", "")
    return re.sub(r"\s+", " ", line).strip()


def is_noise(text: str) -> bool:
    return bool(PAGE_NOISE_RE.match(text) or TOC_LEADER_RE.search(text))


def normalize_repeat(text: str) -> str:
    return re.sub(r"\d+", "#", text.lower())


def is_heading(line: dict, body_size: float) -> bool:
    text = line["text"]
    words = text.split()
    if not words or len(text) > 90 or len(words) > 12:
        return False
    if text.endswith((",", ";")):
        return False

    emphasized = line["bold"] or (body_size > 0 and line["size"] >= body_size + 1.0)

    if KEYWORD_HEADING_RE.match(text):
        return emphasized or len(words) <= 8
    if NUMBERED_HEADING_RE.match(text):
        return emphasized or len(words) <= 6
    if (
        emphasized
        and len(words) <= 10
        and re.match(r"^[A-Z0-9]", text)
        and not text.endswith(".")
        and len(re.findall(r"[A-Za-z]", text)) >= 4
    ):
        return True
    return False


# ----------------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------------
def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def policy_info(pdf_path: Path):
    """Return (policy_id, policy_name) for a PDF."""
    if pdf_path.name in POLICY_CATALOG:
        return POLICY_CATALOG[pdf_path.name]
    stem = pdf_path.stem
    return slugify(stem), re.sub(r"[-_]+", " ", stem).strip()


_embedder = None


def get_embedder() -> SentenceTransformer:
    global _embedder
    if _embedder is None:
        print(f"Loading embedding model: {EMBED_MODEL} ...")
        _embedder = SentenceTransformer(EMBED_MODEL)
    return _embedder


def get_collection(reset: bool = False):
    client = chromadb.PersistentClient(path=str(CHROMA_DIR))
    if reset:
        try:
            client.delete_collection(COLLECTION_NAME)
        except Exception:
            pass
    return client.get_or_create_collection(name=COLLECTION_NAME)


def extract_pages(pdf_path: Path):
    """Return a list of (page_number, lines). Each line is a dict with text, bold, size.
    Page numbers are PDF page positions (1-based)."""
    pages = []
    doc = pymupdf.open(str(pdf_path))
    try:
        for index, page in enumerate(doc, start=1):
            lines = []
            data = page.get_text("dict", sort=True)
            for block in data.get("blocks", []):
                if block.get("type") != 0:
                    continue
                for line in block.get("lines", []):
                    spans = [s for s in line.get("spans", []) if s.get("text", "").strip()]
                    if not spans:
                        continue
                    text = clean_line("".join(s["text"] for s in spans))
                    if not text:
                        continue
                    bold = all(
                        (s.get("flags", 0) & 16) or "bold" in s.get("font", "").lower()
                        for s in spans
                    )
                    size = max(s.get("size", 0) for s in spans)
                    lines.append({"text": text, "bold": bool(bold), "size": round(size, 1)})
            pages.append((index, lines))
    finally:
        doc.close()
    return pages


def body_font_size(pages) -> float:
    counter = Counter()
    for _, lines in pages:
        for line in lines:
            counter[line["size"]] += len(line["text"])
    return counter.most_common(1)[0][0] if counter else 0.0


def find_running_lines(pages) -> set:
    """Lines repeated on many pages (running headers / footers) - removed from the text."""
    if len(pages) < 4:
        return set()
    counts = Counter()
    for _, lines in pages:
        counts.update({normalize_repeat(l["text"]) for l in lines})
    threshold = max(3, int(0.4 * len(pages)))
    return {
        text
        for text, count in counts.items()
        if count >= threshold and len(text) <= 120 and len(re.findall(r"[a-z]", text)) >= 8
    }


# ----------------------------------------------------------------------------
# Chunking
# ----------------------------------------------------------------------------
def make_chunk(policy_id, policy_name, source_file, page_no, section, index, text, clause_refs):
    return {
        "id": f"{policy_id}_p{page_no}_c{index}",
        "text": text.strip(),
        "metadata": {
            "policy_id": policy_id,
            "policy_name": policy_name,
            "source_file": source_file,
            "page": page_no,
            "section": section,
            "clauses": ", ".join(clause_refs[:8]),
            "chunk_index": index,
        },
    }


def clause_refs_for(clause_list, section):
    """Clause numbers for a chunk: those found in its text, else the number in its heading."""
    if clause_list:
        return clause_list
    match = re.match(r"^(?:Section|Article|Clause|Chapter|Part)?\s*(\d{1,2}(?:\.\d{1,2}){0,3})(?=[.)]?(?:\s|$))", section)
    return [match.group(1)] if match else []


def chunk_pdf(pdf_path: Path, policy_id: str, policy_name: str):
    """Split one PDF into section-aware chunks. Chunks never cross page boundaries,
    so every chunk has an exact page number."""
    pages = extract_pages(pdf_path)
    body_size = body_font_size(pages)
    running = find_running_lines(pages)

    chunks = []
    section = "General"
    last_clause = ""

    for page_no, lines in pages:
        buffer = ""
        fresh = 0            # new characters added since the last chunk was emitted
        clause_list = []     # clause numbers (like 4.1, 4.2) found in the current chunk
        just_headed = False  # True while only headings have been read so far

        for line in lines:
            text = line["text"]
            if is_noise(text) or normalize_repeat(text) in running:
                continue

            heading = is_heading(line, body_size)

            # a new section starts: close the previous chunk first
            if heading and not just_headed:
                if fresh >= MIN_CHUNK_CHARS:
                    refs = clause_refs_for(clause_list, section)
                    chunks.append(make_chunk(policy_id, policy_name, pdf_path.name,
                                             page_no, section, len(chunks) + 1, buffer, refs))
                buffer = ""
                fresh = 0
                clause_list = []

            match = CLAUSE_RE.match(text)
            if match:
                last_clause = match.group(1)
                if last_clause not in clause_list:
                    clause_list.append(last_clause)

            if heading:
                if just_headed:
                    section = (section + " " + text)[:120]
                    buffer += text + " "
                else:
                    section = text
                    buffer = text + " "
                just_headed = True
                continue

            just_headed = False
            buffer += text + " "
            fresh += len(text)

            if len(buffer) >= CHUNK_SIZE:
                refs = clause_refs_for(clause_list, section)
                chunks.append(make_chunk(policy_id, policy_name, pdf_path.name,
                                         page_no, section, len(chunks) + 1, buffer, refs))
                tail = buffer[-CHUNK_OVERLAP:]
                buffer = tail[tail.find(" ") + 1:] if " " in tail else tail
                fresh = 0
                clause_list = []

        if fresh >= MIN_CHUNK_CHARS:
            refs = clause_refs_for(clause_list, section)
            chunks.append(make_chunk(policy_id, policy_name, pdf_path.name,
                                     page_no, section, len(chunks) + 1, buffer, refs))

    return chunks


# ----------------------------------------------------------------------------
# Indexing
# ----------------------------------------------------------------------------
def index_chunks(chunks, collection, model, batch_size: int = 64):
    for start in range(0, len(chunks), batch_size):
        batch = chunks[start:start + batch_size]
        # The policy name and section are added to the text that gets embedded,
        # so searches like "graduate policy PhD" match the right document.
        embed_texts = [
            f"{c['metadata']['policy_name']} | {c['metadata']['section']}\n{c['text']}"
            for c in batch
        ]
        embeddings = model.encode(
            embed_texts, normalize_embeddings=True, show_progress_bar=False
        ).tolist()
        collection.upsert(
            ids=[c["id"] for c in batch],
            documents=[c["text"] for c in batch],
            embeddings=embeddings,
            metadatas=[c["metadata"] for c in batch],
        )


def ingest_pdf(pdf_path, collection=None, model=None, policy_id=None, policy_name=None):
    """Index one PDF (re-indexing it if it already exists). Returns a stats dict.
    Also used by the /api/upload endpoint later."""
    pdf_path = Path(pdf_path)
    collection = collection or get_collection()
    model = model or get_embedder()

    default_id, default_name = policy_info(pdf_path)
    policy_id = policy_id or default_id
    policy_name = policy_name or default_name

    chunks = chunk_pdf(pdf_path, policy_id, policy_name)
    if not chunks:
        raise ValueError(f"No text could be extracted from {pdf_path.name}")

    # remove old version of this policy so re-uploads don't create duplicates
    collection.delete(where={"policy_id": policy_id})
    index_chunks(chunks, collection, model)

    return {
        "policy_id": policy_id,
        "policy_name": policy_name,
        "source_file": pdf_path.name,
        "pages": max(c["metadata"]["page"] for c in chunks),
        "chunks": len(chunks),
        "sections": len({c["metadata"]["section"] for c in chunks}),
        "with_clauses": sum(1 for c in chunks if c["metadata"]["clauses"]),
    }


def ingest_all(reset: bool = True):
    pdfs = sorted(DOCS_DIR.glob("*.pdf"))
    if not pdfs:
        print(f"No PDFs found in {DOCS_DIR}")
        return []

    collection = get_collection(reset=reset)
    model = get_embedder()

    results = []
    for pdf in pdfs:
        start = time.time()
        print(f"Indexing {pdf.name} ...", end=" ", flush=True)
        stats = ingest_pdf(pdf, collection=collection, model=model)
        print(f"done ({time.time() - start:.1f}s)")
        results.append(stats)

    print("\n" + "=" * 90)
    print(f"{'ID':<12}{'Policy':<46}{'Pages':>6}{'Chunks':>8}{'Sections':>9}{'w/Clause':>9}")
    print("-" * 90)
    for r in results:
        print(f"{r['policy_id']:<12}{r['policy_name'][:44]:<46}{r['pages']:>6}"
              f"{r['chunks']:>8}{r['sections']:>9}{r['with_clauses']:>9}")
    print("-" * 90)
    print(f"Total chunks in database: {collection.count()}")
    print(f"Database folder: {CHROMA_DIR}")
    return results


# ----------------------------------------------------------------------------
# Query helpers (reused by agents.py and main.py)
# ----------------------------------------------------------------------------
def list_indexed_policies(collection=None):
    """Return one summary dict per indexed policy."""
    collection = collection or get_collection()
    data = collection.get(include=["metadatas"])
    policies = {}
    for meta in data["metadatas"]:
        entry = policies.setdefault(meta["policy_id"], {
            "policy_id": meta["policy_id"],
            "policy_name": meta["policy_name"],
            "source_file": meta["source_file"],
            "chunks": 0,
            "pages": 0,
        })
        entry["chunks"] += 1
        entry["pages"] = max(entry["pages"], meta["page"])
    return sorted(policies.values(), key=lambda p: p["policy_name"])


def search(query, n_results=5, policy_ids=None, collection=None, model=None):
    """Semantic search. policy_ids filters to specific policies (None = all)."""
    collection = collection or get_collection()
    model = model or get_embedder()

    query_embedding = model.encode([query], normalize_embeddings=True).tolist()

    where = None
    if policy_ids:
        ids = list(policy_ids)
        where = {"policy_id": ids[0]} if len(ids) == 1 else {"policy_id": {"$in": ids}}

    result = collection.query(
        query_embeddings=query_embedding,
        n_results=n_results,
        where=where,
        include=["documents", "metadatas", "distances"],
    )

    hits = []
    for text, meta, dist in zip(result["documents"][0], result["metadatas"][0], result["distances"][0]):
        # embeddings are normalized, so cosine similarity = 1 - (squared L2 distance) / 2
        hits.append({"text": text, "metadata": meta, "score": round(1 - dist / 2, 4)})
    return hits


def run_test_search(query: str, policy_id=None):
    print(f"\nQuery: {query}")
    if policy_id:
        print(f"Filter: policy_id = {policy_id}")
    hits = search(query, n_results=4, policy_ids=[policy_id] if policy_id else None)
    if not hits:
        print("No results. Did you run `python ingest.py` first?")
        return
    for i, hit in enumerate(hits, start=1):
        m = hit["metadata"]
        snippet = hit["text"][:350].replace("\n", " ")
        print(f"\n[{i}] score={hit['score']}  {m['policy_name']}  |  page {m['page']}")
        print(f"    section: {m['section']}")
        print(f"    clauses: {m['clauses'] or '-'}")
        print(f"    {snippet}...")


def show_sections(policy_id: str, limit: int = 60):
    """Print the distinct section labels found for one policy (to check heading detection)."""
    collection = get_collection()
    data = collection.get(where={"policy_id": policy_id}, include=["metadatas"])
    if not data["metadatas"]:
        print(f"No chunks found for policy_id '{policy_id}'")
        return
    seen = {}
    for meta in sorted(data["metadatas"], key=lambda m: m["chunk_index"]):
        seen.setdefault(meta["section"], (meta["page"], meta["clauses"]))
    print(f"\n{len(seen)} distinct sections in '{policy_id}' (showing up to {limit}):\n")
    for i, (label, (page, clauses)) in enumerate(seen.items()):
        if i >= limit:
            print("   ...")
            break
        print(f"  p{page:<3} {label[:70]:<72} clauses: {clauses or '-'}")


# ----------------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------------
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ingest HEC policy PDFs into ChromaDB")
    parser.add_argument("--keep", action="store_true", help="keep the existing index and add/update PDFs")
    parser.add_argument("--test", type=str, help="run a test search instead of ingesting")
    parser.add_argument("--policy", type=str, help="policy_id filter for --test (e.g. gep, uge, plagiarism)")
    parser.add_argument("--sections", type=str, help="print section labels found for a policy_id")
    args = parser.parse_args()

    if args.sections:
        show_sections(args.sections)
    elif args.test:
        run_test_search(args.test, args.policy)
    else:
        ingest_all(reset=not args.keep)