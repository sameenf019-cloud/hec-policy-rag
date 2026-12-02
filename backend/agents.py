"""
agents.py - HEC Policy Multi-Agent RAG

Three agents:
  1. Router / Retriever Agent  -> LLM makes 2-4 sub-queries, multi-query search + rerank
  2. Compliance / Auditor Agent -> verdict + findings, strictly grounded in retrieved sources
  3. Citation & Response Agent  -> final answer with exact policy name, section/clause, page

Run from the backend/ folder with the venv active:
    python agents.py "how to file a harassment complaint"
    python agents.py "Mera CGPA 3.0 hai, kya PhD admission mil sakta hai?" --policy gep
"""

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

from dotenv import load_dotenv
from groq import APIConnectionError, APIStatusError, Groq, InternalServerError, RateLimitError

from ingest import get_collection, get_embedder, list_indexed_policies, search

# Make Windows PowerShell print any character safely
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# ----------------------------------------------------------------------------
# Configuration
# ----------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")
# the citation agent writes the final answer, so it can use a different model that
# follows the reply-language instruction well (set GROQ_CITATION_MODEL in .env)
CITATION_MODEL = os.getenv("GROQ_CITATION_MODEL", MODEL)
# minimum max_tokens per reasoning effort (small values return EMPTY content on gpt-oss)
REASONING_MIN_TOKENS = {"low": 2500, "medium": 3500}
MAX_RETRIES = 5

TOP_K = 7                    # best chunks sent to the auditor (neighbor chunks are added on top)
NEIGHBOR_TOP_N = 3           # how many of the best chunks also bring their next chunk
MAX_CONTEXT_CHARS = 10000    # about 2.5K tokens, safe for the Groq free-plan per-minute limits
MIN_BEST_SCORE = 0.25        # if even the best chunk is below this, answer "insufficient information"
HISTORY_TURNS = 4            # last N chat messages given to the router
CITATION_SNIPPET_CHARS = 250 # text per source shown to the citation agent (kept small for token limits)

VERDICTS = {
    "compliant",
    "non_compliant",
    "partially_compliant",
    "insufficient_information",
    "not_applicable",        # plain informational question, no scenario to evaluate
}

STOPWORDS = {
    "what", "which", "that", "this", "with", "from", "have", "does", "about", "into",
    "their", "there", "them", "they", "your", "will", "shall", "must", "should",
    "policy", "policies", "rules", "rule", "university", "student", "students", "hec",
    "kya", "hai", "hain", "mera", "meri", "mere", "kaise", "aur", "ke", "ki", "ka",
}

# common Roman Urdu words, used to detect the language of the question
# (words that are also common English words, like "to", "me", "main", were removed)
ROMAN_URDU_WORDS = {
    "kya", "hai", "hain", "mera", "meri", "mere", "mujhe", "mein", "ke", "ki",
    "ka", "ko", "se", "liye", "nahi", "nahin", "hoon", "hun", "hota", "hoti", "karna",
    "kaise", "kaisay", "kitna", "kitni", "kitne", "aur", "agar", "kab", "kahan",
    "wala", "wali", "sakta", "sakti", "sakte", "chahiye", "batao", "bataye", "bataen",
}


class LLMError(RuntimeError):
    """Raised when the Groq call fails after all retries."""


# ----------------------------------------------------------------------------
# Groq helper (retry with exponential backoff, empty-content handling)
# ----------------------------------------------------------------------------
_client = None


def get_client() -> Groq:
    global _client
    if _client is None:
        key = os.getenv("GROQ_API_KEY")
        if not key:
            raise LLMError("GROQ_API_KEY is missing. Add it to backend/.env")
        _client = Groq(api_key=key)
    return _client


def _retry_after_seconds(error, fallback: float) -> float:
    """Read the 'retry-after' header from a 429 response if Groq sent one."""
    try:
        headers = error.response.headers
        value = headers.get("retry-after")
        if value:
            return min(max(float(value), 1.0) + 1.0, 60.0)
    except Exception:
        pass
    return fallback


def call_llm(system: str, user: str, max_tokens: int = 1200,
             temperature: float = 0.1, effort: str = "low", model: str = None) -> str:
    """One chat completion. `effort` only matters for reasoning models (gpt-oss).
    `model` overrides the default MODEL for this one call."""
    client = get_client()
    model = model or MODEL
    is_reasoning = "gpt-oss" in model.lower()   # reasoning models need a bigger max_tokens
    tokens = max(max_tokens, REASONING_MIN_TOKENS.get(effort, 2500)) if is_reasoning else max_tokens
    delay = 3.0
    last_problem = "unknown error"

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            kwargs = dict(
                model=model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                temperature=temperature,
                max_tokens=tokens,
            )
            if is_reasoning:
                kwargs["extra_body"] = {"reasoning_effort": effort}

            response = client.chat.completions.create(**kwargs)
            text = (response.choices[0].message.content or "").strip()
            text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
            if text:
                return text

            # empty content (reasoning model ran out of tokens): retry with more tokens
            last_problem = "empty response from model"
            tokens = min(tokens * 2, 8000)
            print(f"  [llm] empty response, retrying with max_tokens={tokens} ...")

        except RateLimitError as error:
            message = str(error)
            if "too large" in message.lower():
                raise LLMError(
                    "Request is too large for the Groq per-minute token limit. "
                    "Lower TOP_K or MAX_CONTEXT_CHARS in agents.py."
                ) from error
            wait = _retry_after_seconds(error, delay)
            last_problem = "rate limited (429)"
            print(f"  [llm] rate limited, waiting {wait:.0f}s (attempt {attempt}/{MAX_RETRIES}) ...")
            time.sleep(wait)
            delay = min(delay * 2, 30.0)

        except (APIConnectionError, InternalServerError) as error:
            last_problem = f"network/server error: {error}"
            print(f"  [llm] {last_problem}; retrying in {delay:.0f}s ...")
            time.sleep(delay)
            delay = min(delay * 2, 30.0)

        except APIStatusError as error:
            # 413 (too large), 404 (model missing), 400 and other errors that retrying will not fix
            raise LLMError(f"Groq API error ({error.status_code}): {error}") from error

    raise LLMError(f"Groq call failed after {MAX_RETRIES} attempts: {last_problem}")


def parse_json(text: str):
    """Extract the first JSON object from the model output. Returns dict or None."""
    if not text:
        return None
    cleaned = re.sub(r"```(?:json)?", "", text).strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        data = json.loads(cleaned[start:end + 1])
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        return None


def call_llm_json(system: str, user: str, max_tokens: int = 1200, effort: str = "low"):
    """Call the LLM and parse JSON; one repair retry if the output was not valid JSON."""
    text = call_llm(system, user, max_tokens=max_tokens, effort=effort)
    data = parse_json(text)
    if data is not None:
        return data
    retry_user = user + "\n\nIMPORTANT: Return ONLY one valid JSON object. No prose, no code fences."
    return parse_json(call_llm(system, retry_user, max_tokens=max_tokens, effort=effort))


def detect_language(text: str) -> str:
    """Rough language hint for the final answer: Urdu script, Roman Urdu, or English."""
    if re.search(r"[\u0600-\u06FF]", text):
        return "Urdu (Urdu script)"
    words = re.findall(r"[a-zA-Z]+", text.lower())
    hits = sum(1 for w in words if w in ROMAN_URDU_WORDS)
    if hits >= 2:
        return "Roman Urdu (Urdu written in English letters)"
    return "English"


# ----------------------------------------------------------------------------
# AGENT 1: Router / Retriever
# ----------------------------------------------------------------------------
ROUTER_SYSTEM = """You are the Router agent of a RAG system over HEC (Higher Education Commission, Pakistan) policy PDFs.
Turn the user's question into search queries for a semantic search engine.

Rules:
- Produce 2 to 4 different, short sub-queries (5-12 words each).
- Use the wording that policy documents use (e.g. "complaints and reporting procedure", "penalties", "eligibility criteria", "minimum CGPA requirement").
- If the question has several parts or touches several topics, cover each part with its own sub-query.
- Use the chat history to resolve follow-up questions, so every sub-query stands alone.
- Always write the sub-queries in English, even if the question is in Roman Urdu or Urdu.
- relevant_policies: ids of the policies most likely to contain the answer (max 3), chosen ONLY from the policy list given. Use [] if unsure.

Return ONLY valid JSON, exactly in this shape:
{"sub_queries": ["...", "..."], "relevant_policies": ["gep"]}"""


def _history_text(history) -> str:
    if not history:
        return "(none)"
    lines = []
    for turn in history[-HISTORY_TURNS:]:
        role = "User" if turn.get("role") == "user" else "Assistant"
        lines.append(f"{role}: {str(turn.get('content', ''))[:300]}")
    return "\n".join(lines)


def router_agent(question: str, history=None, policy_ids=None):
    """Return (sub_queries, relevant_policy_ids)."""
    policies = list_indexed_policies()
    valid_ids = {p["policy_id"] for p in policies}
    policy_list = "\n".join(f"- {p['policy_id']}: {p['policy_name']}" for p in policies)

    user = (
        f"POLICIES:\n{policy_list}\n\n"
        f"CHAT HISTORY:\n{_history_text(history)}\n\n"
        f"QUESTION:\n{question}"
    )

    sub_queries, relevant = [], []
    try:
        data = call_llm_json(ROUTER_SYSTEM, user, max_tokens=400)
        if data:
            sub_queries = [str(q).strip() for q in data.get("sub_queries", []) if str(q).strip()]
            relevant = [p for p in data.get("relevant_policies", []) if p in valid_ids]
    except LLMError as error:
        print(f"  [router] LLM failed, using the raw question as the query: {error}")

    if not sub_queries:
        sub_queries = [question]
    return sub_queries[:4], relevant[:3]


def _chunk_key(hit) -> str:
    m = hit["metadata"]
    return f"{m['policy_id']}_p{m['page']}_c{m['chunk_index']}"


def _keywords(queries) -> set:
    words = set()
    for q in queries:
        for w in re.findall(r"[a-zA-Z]{4,}", q.lower()):
            if w not in STOPWORDS:
                words.add(w)
    return words


def add_neighbors(results, collection, top_n: int = NEIGHBOR_TOP_N):
    """Lists in policies are often split across chunks (for example the items under
    'Minor Penalty:'). For the best hits, also fetch the chunk that comes right after
    them in the same policy and place it directly after its hit."""
    have = {(h["metadata"]["policy_id"], h["metadata"]["chunk_index"]) for h in results}
    output = []
    for position, hit in enumerate(results):
        output.append(hit)
        if position >= top_n:
            continue
        m = hit["metadata"]
        next_key = (m["policy_id"], m["chunk_index"] + 1)
        if next_key in have:
            continue
        try:
            data = collection.get(
                where={"$and": [{"policy_id": m["policy_id"]},
                                {"chunk_index": m["chunk_index"] + 1}]},
                include=["documents", "metadatas"],
            )
        except Exception:
            continue
        if data["documents"]:
            have.add(next_key)
            output.append({
                "text": data["documents"][0],
                "metadata": data["metadatas"][0],
                "score": hit["score"],   # a neighbor inherits the score of the hit it follows
            })
    return output


def retrieve(sub_queries, policy_ids=None, relevant_policies=None, top_k: int = TOP_K):
    """Multi-query search -> reciprocal rank fusion -> keyword rerank -> top_k unique chunks
    (+ the next chunk of the best hits)."""
    collection = get_collection()
    model = get_embedder()

    ranked_lists = []
    for q in sub_queries:
        ranked_lists.append(search(q, n_results=6, policy_ids=policy_ids,
                                   collection=collection, model=model))
        # extra focused search in the policies the router thinks are relevant
        if not policy_ids and relevant_policies:
            ranked_lists.append(search(q, n_results=4, policy_ids=relevant_policies,
                                       collection=collection, model=model))

    fused, best_score, hit_by_key = {}, {}, {}
    for hits in ranked_lists:
        for rank, hit in enumerate(hits):
            key = _chunk_key(hit)
            fused[key] = fused.get(key, 0.0) + 1.0 / (60 + rank)   # RRF
            best_score[key] = max(best_score.get(key, 0.0), hit["score"])
            hit_by_key[key] = hit

    # rerank bonus: query words that appear in the section heading / chunk text
    # (this pushes real sections like "COMPLAINTS AND REPORTING" above annex examples)
    keywords = _keywords(sub_queries)
    for key, hit in hit_by_key.items():
        section = hit["metadata"]["section"].lower()
        body = hit["text"].lower()
        in_section = sum(1 for w in keywords if w in section)
        in_body = sum(1 for w in keywords if w in body)
        fused[key] += 0.006 * min(in_section, 3) + 0.001 * min(in_body, 5)

    ordered = sorted(fused, key=fused.get, reverse=True)[:top_k]
    results = []
    for key in ordered:
        hit = dict(hit_by_key[key])
        hit["score"] = best_score[key]
        results.append(hit)
    return add_neighbors(results, collection)


# ----------------------------------------------------------------------------
# Shared formatting
# ----------------------------------------------------------------------------
def clean_section(section: str) -> str:
    """Make section labels readable: '3.3CGPA' -> '3.3 CGPA', trim long labels at a word boundary."""
    section = (section or "").strip()
    section = re.sub(r"^(\d+(?:\.\d+)*)(?=[A-Za-z])", r"\1 ", section)
    section = re.sub(r"\s+", " ", section)
    if len(section) > 60:
        section = section[:60].rsplit(" ", 1)[0] + "\u2026"
    return section


def build_sources(hits):
    """Number the hits S1, S2, ... and keep the exact metadata for citations."""
    sources = []
    for i, hit in enumerate(hits, start=1):
        m = hit["metadata"]
        sources.append({
            "ref": f"S{i}",
            "policy_id": m["policy_id"],
            "policy_name": m["policy_name"],
            "section": m["section"],
            "clauses": m["clauses"],
            "page": m["page"],
            "text": hit["text"],
            "score": hit["score"],
        })
    return sources


def format_context(sources, max_chars: int = MAX_CONTEXT_CHARS):
    """Text block for the auditor. Returns (context_text, sources_actually_included)."""
    blocks, used, total = [], [], 0
    for s in sources:
        header = (f"[{s['ref']}] Policy: {s['policy_name']} | Section: {clean_section(s['section'])} | "
                  f"Clauses: {s['clauses'] or '-'} | PDF page: {s['page']}")
        block = f"{header}\n{s['text']}"
        if total + len(block) > max_chars and used:
            break
        blocks.append(block)
        used.append(s)
        total += len(block)
    return "\n\n".join(blocks), used


def format_citation(source) -> str:
    """Exact human-readable citation built from metadata (never written by the LLM)."""
    parts = [source["policy_name"]]
    section = clean_section(source["section"])
    if section and section.lower() != "general":
        parts.append(f'Section "{section}"')

    clauses = (source["clauses"] or "").strip()
    # if the "clause" is just the section's own number (e.g. section "13. Penalties", clause "13"),
    # or a value like "3.3" from a "3.3 CGPA" heading, do not print it as a clause
    section_number = re.match(r"^(\d+(?:\.\d+)*)", section)
    if clauses and not (section_number and clauses == section_number.group(1)):
        parts.append(f"Clause {clauses}")

    parts.append(f"p. {source['page']}")
    return ", ".join(parts)


# ----------------------------------------------------------------------------
# AGENT 2: Compliance / Auditor
# ----------------------------------------------------------------------------
AUDITOR_SYSTEM = """You are the Compliance Auditor agent for HEC (Pakistan) policies.
You receive a user question or scenario and numbered policy SOURCES ([S1], [S2], ...).

Strict rules:
- Use ONLY the given sources. Never use outside knowledge, never guess numbers, durations or penalties.
- Check EVERY requirement in the sources that is relevant to the question, including mandatory prerequisites (for example a required earlier degree).
- INFORMATIONAL QUESTIONS: if the user only asks what a rule, procedure, penalty or right is (even when phrased as "if a student does X, what happens?"), the verdict is "not_applicable" and every finding has status "info". Use compliant / non_compliant / partially_compliant ONLY when the user states THEIR OWN concrete facts (their CGPA, dates, marks, actions) that must be checked against a rule.
- BE SPECIFIC: copy the exact details from the sources into each finding: every penalty or consequence BY NAME, durations, deadlines, numbers, who decides, who to appeal to and within how many days. Never write vague words such as "a penalty", "minimum penalty" or "a process" when the source names the actual thing. If a list is long, give one finding per item or group.
- NUMBERS: when the user gives a value (CGPA, credit hours, years, marks, percentage), write the REQUIRED value and the USER'S value inside the finding and compare them carefully. Example: a minimum CGPA of 3.3 and a user CGPA of 3.0 means the requirement is NOT met, because 3.0 is lower than 3.3.
- NO INFERENCE: never guess the user's value for a sub-part. If the user gave only an overall number, a rule about a section-level or single-source limit is "unclear" (never "violated"), and put what the user should check in missing_info. Never use words like "likely", "may" or "suggests" in a finding whose status is "violated".
- NO ABSENCE CLAIMS: you only see a few extracts of each policy, not the whole document. Never write that the policy "does not provide", "does not specify", "has no" or "does not list" something unless a source explicitly says so. If the extracts do not show a detail, write a finding that starts with "Not shown in the retrieved text:" (status "info" for informational questions, otherwise "unclear") and also add it to missing_info.
- Text like "3.3 CGPA" in a heading or table is normally a requirement value, not a clause number.
- If at least one relevant requirement is clearly violated, the verdict MUST be "non_compliant" (or "partially_compliant" if other requirements are met). Never use "insufficient_information" in that case; list the unknown facts in missing_info instead.
- CONSISTENCY: when the user gave their own value and the verdict is "non_compliant", the violated requirement must be its own finding with status "violated" that contains both the required value and the user's value.
- If the sources do not contain what is needed, the verdict is "insufficient_information".

Verdicts:
- "compliant": the user's own facts clearly meet all relevant requirements.
- "non_compliant": the user's own facts clearly violate at least one relevant requirement and the scenario fails overall.
- "partially_compliant": some requirements are met, others are violated or unclear.
- "insufficient_information": sources or user facts are not enough to decide.
- "not_applicable": the user asked a plain informational question (no personal facts to evaluate).

Return ONLY valid JSON, exactly in this shape:
{
  "verdict": "one of the verdicts above",
  "summary": "1-2 sentence conclusion in English",
  "findings": [
    {"point": "specific requirement/penalty/step, and (if given) the user's value, in English", "status": "met | violated | unclear | info", "source_ids": ["S1"]}
  ],
  "missing_info": ["what the user should still tell us, if anything"]
}
At most 8 findings. Every finding must cite at least one source id that really supports it."""


def auditor_agent(question: str, context: str) -> dict:
    user = f"QUESTION / SCENARIO:\n{question}\n\nSOURCES:\n{context}"
    # medium reasoning effort: the auditor must compare numbers and rules carefully
    data = call_llm_json(AUDITOR_SYSTEM, user, max_tokens=1800, effort="medium") or {}

    verdict = str(data.get("verdict", "")).strip().lower()
    if verdict not in VERDICTS:
        verdict = "insufficient_information"

    findings = []
    for f in data.get("findings", []) or []:
        if isinstance(f, dict) and f.get("point"):
            findings.append({
                "point": str(f["point"]),
                "status": str(f.get("status", "info")),
                "source_ids": [str(x) for x in (f.get("source_ids") or [])],
            })

    return {
        "verdict": verdict,
        "summary": str(data.get("summary", "")),
        "findings": findings,
        "missing_info": [str(x) for x in (data.get("missing_info") or [])],
    }


# ----------------------------------------------------------------------------
# AGENT 3: Citation & Response
# ----------------------------------------------------------------------------
CITATION_SYSTEM = """You are the Citation & Response agent for HEC (Pakistan) policies.
You receive the user's question, a verified analysis and numbered SOURCES.
Write the final answer for the user.

Rules:
- Write in the language given in REPLY LANGUAGE. Keep policy names, clause numbers and technical terms in English.
- Use ONLY the facts that appear in the ANALYSIS. Do NOT add any detail that is not in the analysis (for example do not say a complaint must be "written" or "must include" something unless the analysis says so). Do not use your own knowledge.
- Do NOT give advice, next steps or recommendations unless the ANALYSIS itself states them. Use the exact wording of numbers from the analysis: "maximum 19%" must not become "below 19%".
- Be specific: name each penalty, step, deadline, number and authority exactly as the analysis gives them. Never replace a named item with a vague phrase.
- Put a source marker like [S1] (or [S1][S3]) at the end of EVERY bullet point and every factual sentence, using the source ids from the analysis. Use only marker ids that exist in SOURCES.
- NEVER write page numbers, clause numbers, section names or policy names yourself. The system turns the markers into exact citations.
- NEVER mention the words "auditor", "analysis", "findings" or "sources" in the answer.
- If the verdict is "not_applicable", do NOT write any verdict line; go straight to the answer.
- Otherwise start with one line stating the verdict in plain words (compliant / not compliant / partially compliant / not enough information).
- Then give a short direct answer, then 2-8 bullet points. When the user gave a number, state the required value and the user's value.
- If information is missing, say clearly what the user should provide.
- Be concise and clear. No headings, no long introductions."""

CITE_RE = re.compile(r"\[\s*(S\d+(?:\s*,\s*S\d+)*)\s*\]")


def citation_agent(question: str, audit: dict, sources) -> dict:
    # only the sources the auditor used (fallback: top 3) go into this prompt, to save tokens
    wanted = []
    for f in audit["findings"]:
        for ref in f["source_ids"]:
            if ref not in wanted:
                wanted.append(ref)
    chosen = [s for s in sources if s["ref"] in wanted] or sources[:3]

    source_text = "\n\n".join(
        f"[{s['ref']}] {s['policy_name']} | {clean_section(s['section'])}\n{s['text'][:CITATION_SNIPPET_CHARS]}"
        for s in chosen
    )
    audit_text = json.dumps(
        {"verdict": audit["verdict"], "summary": audit["summary"],
         "findings": audit["findings"], "missing_info": audit["missing_info"]},
        ensure_ascii=False,
    )
    language = detect_language(question)
    user = (
        f"REPLY LANGUAGE: {language}\n\n"
        f"QUESTION:\n{question}\n\nANALYSIS:\n{audit_text}\n\nSOURCES:\n{source_text}\n\n"
        f"FINAL REMINDER: write the whole answer in {language}. The analysis is in English, "
        f"so translate it; do not copy English sentences."
    )

    try:
        raw = call_llm(CITATION_SYSTEM, user, max_tokens=900, temperature=0.2,
                       model=CITATION_MODEL)
    except LLMError as error:
        # if the citation model is missing or fails, fall back to the main model
        print(f"  [citation] {CITATION_MODEL} failed ({error}); falling back to {MODEL}")
        raw = call_llm(CITATION_SYSTEM, user, max_tokens=900, temperature=0.2)

    # safety net: drop a leading "Not applicable" line if the model wrote one anyway
    if audit["verdict"] == "not_applicable":
        lines = raw.splitlines()
        if lines and re.match(r"(?i)^\W*not applicable", lines[0].strip()):
            raw = "\n".join(lines[1:]).lstrip()

    # drop bullet lines that have no source marker (they are not backed by a source)
    kept = []
    for line in raw.splitlines():
        is_bullet = line.lstrip().startswith(("-", "*", "\u2022"))
        if is_bullet and not CITE_RE.search(line):
            continue
        kept.append(line)
    raw = "\n".join(kept)

    by_ref = {s["ref"]: s for s in sources}
    cited_refs = []

    def expand(match):
        refs = [r.strip() for r in match.group(1).split(",")]
        parts = []
        for r in refs:
            if r in by_ref:
                citation = format_citation(by_ref[r])
                if citation not in parts:        # skip identical citations
                    parts.append(citation)
                if r not in cited_refs:
                    cited_refs.append(r)
        return f"({'; '.join(parts)})" if parts else ""

    raw = re.sub(r"\]\s*\[(?=S\d)", ", ", raw)   # "[S2][S3]" -> "[S2, S3]"
    answer = CITE_RE.sub(expand, raw)
    # also count sources the auditor relied on
    for ref in wanted:
        if ref in by_ref and ref not in cited_refs:
            cited_refs.append(ref)
    cited_refs.sort(key=lambda r: int(r[1:]))

    def source_dict(s):
        return {
            "ref": s["ref"],
            "policy_id": s["policy_id"],
            "policy_name": s["policy_name"],
            "section": clean_section(s["section"]),
            "clauses": s["clauses"],
            "page": s["page"],
            "snippet": s["text"][:400],
            "score": s["score"],
            "citation": format_citation(s),
        }

    final_sources = [source_dict(s) for s in sources if s["ref"] in cited_refs]
    if not final_sources:
        final_sources = [source_dict(s) for s in sources[:3]]
    return {"answer": answer.strip(), "sources": final_sources}


# ----------------------------------------------------------------------------
# Pipeline (used by main.py)
# ----------------------------------------------------------------------------
def run_pipeline(message: str, policy_ids=None, history=None) -> dict:
    """Router -> Auditor -> Citation. Returns a dict ready to send as JSON."""
    timings = {}

    t = time.time()
    sub_queries, relevant = router_agent(message, history, policy_ids)
    hits = retrieve(sub_queries, policy_ids=policy_ids or None, relevant_policies=relevant)
    timings["retrieval"] = round(time.time() - t, 2)

    if not hits or max(h["score"] for h in hits) < MIN_BEST_SCORE:
        return {
            "answer": ("I could not find anything relevant to this question in the indexed HEC "
                       "policies. Please rephrase, or select a different policy."),
            "verdict": "insufficient_information",
            "summary": "No relevant policy text was found.",
            "findings": [],
            "missing_info": [],
            "sources": [],
            "sub_queries": sub_queries,
            "timings": timings,
        }

    sources = build_sources(hits)
    context, used_sources = format_context(sources)

    t = time.time()
    audit = auditor_agent(message, context)
    timings["auditor"] = round(time.time() - t, 2)

    t = time.time()
    final = citation_agent(message, audit, used_sources)
    timings["citation"] = round(time.time() - t, 2)

    return {
        "answer": final["answer"],
        "verdict": audit["verdict"],
        "summary": audit["summary"],
        "findings": audit["findings"],
        "missing_info": audit["missing_info"],
        "sources": final["sources"],
        "sub_queries": sub_queries,
        "timings": timings,
    }


# ----------------------------------------------------------------------------
# CLI test
# ----------------------------------------------------------------------------
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Test the HEC multi-agent pipeline")
    parser.add_argument("question", type=str, help="question or scenario")
    parser.add_argument("--policy", type=str, action="append",
                        help="policy_id filter (repeat for more), e.g. --policy gep")
    args = parser.parse_args()

    print(f"Model: {MODEL}  |  Citation model: {CITATION_MODEL}")
    try:
        result = run_pipeline(args.question, policy_ids=args.policy)
    except LLMError as error:
        print(f"\nLLM error: {error}")
        sys.exit(1)

    print("\nSub-queries:")
    for q in result["sub_queries"]:
        print(f"  - {q}")
    print(f"\nVerdict: {result['verdict']}")
    print(f"Summary: {result['summary']}")
    print("\nFindings:")
    for f in result["findings"]:
        print(f"  [{f['status']}] {f['point']}  {f['source_ids']}")
    print("\n" + "=" * 80)
    print(result["answer"])
    print("=" * 80)
    print("\nSources:")
    for s in result["sources"]:
        print(f"  [{s['ref']}] score={s['score']}  {s['citation']}")
    print(f"\nTimings (sec): {result['timings']}")