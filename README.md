# HEC Policy Assistant: Multi-Agent RAG

A question-answering system over official HEC (Higher Education Commission, Pakistan) policy PDFs. Three cooperating agents retrieve the relevant policy text, check it against the user's question or scenario, and write an answer with an exact citation (policy name, section, clause and PDF page) for every claim. Questions can be written in English or Roman Urdu.

## Features

- **Multi-agent pipeline**: Router, Compliance Auditor and Citation agents (see below).
- **Exact citations**: policy name, section, clause and page are built from stored metadata by code, never typed by the LLM.
- **Compliance verdicts**: for personal scenarios (for example "my thesis has 25% similarity") the system returns `compliant`, `non_compliant`, `partially_compliant` or `insufficient_information`. Plain informational questions return `not_applicable`.
- **Multi-query retrieval**: 2 to 4 sub-queries, reciprocal rank fusion, keyword re-ranking and neighbour chunks for lists that continue across chunks.
- **Policy filter**: search all policies or only the ones you select.
- **PDF upload**: add a new policy PDF from the UI; it is chunked and indexed immediately.
- **Chat UI**: React interface with a policies sidebar, chat window, cited-sources panel, verdict badges and an "audit details" view.
## Screenshots

![Chat screen with policy filter](screenshots/chat-empty.png)

![Answer with exact citations and sources panel](screenshots/chat-answer.png)

![Compliance verdict for a personal scenario](screenshots/chat-verdict.png)

## How it works

```
Question
   |
   v
1. Router / Retriever agent    LLM writes 2-4 search queries -> ChromaDB search
   |                          -> rank fusion -> keyword re-rank -> top chunks
   v
2. Compliance / Auditor agent  Reads only the retrieved sources and returns a verdict,
   |                          findings (met / violated / unclear / info) and missing info
   v
3. Citation & Response agent   Writes the final answer in the user's language with
                               [S1]-style markers; code expands them into exact citations
```

Design choices that keep answers tied to the documents:

- The auditor and citation agents are instructed to use only the retrieved sources.
- Bullet points without a source marker are dropped from the final answer.
- If even the best chunk scores below a threshold, the system answers "insufficient information" instead of guessing.

## Tech stack

| Layer | Technology |
| --- | --- |
| Backend | Python, FastAPI |
| Vector store | ChromaDB (persistent) |
| Embeddings | `sentence-transformers/all-MiniLM-L6-v2` |
| PDF parsing | PyMuPDF |
| LLM | Groq API (default `openai/gpt-oss-20b`, configurable) |
| Frontend | React (Vite), Tailwind CSS |

## Indexed policies

| policy_id | Document |
| --- | --- |
| `gep` | HEC Graduate Education Policy |
| `uge` | HEC Undergraduate Education Policy |
| `harassment` | HEC Policy on Protection Against Harassment |
| `plagiarism` | HEC Anti-Plagiarism Policy |
| `exam` | HEC Final Examination Policy Guidelines |
| `odl` | HEC Open and Distance Learning (ODL) Policy |

The PDFs are in `backend/docs`. They are HEC's public documents.

## Project structure

```
hec-policy-rag/
├── backend/
│   ├── docs/            policy PDFs
│   ├── ingest.py        PDF parsing, chunking, embedding, ChromaDB search
│   ├── agents.py        Router, Auditor and Citation agents + run_pipeline()
│   ├── main.py          FastAPI app
│   ├── check_setup.py   environment check
│   └── requirements.txt
└── frontend/
    └── src/
        ├── App.jsx
        ├── api.js
        └── components/  Sidebar, ChatWindow, MessageBubble, RichText, SourcesPanel
```

## Setup (Windows, PowerShell)

Requirements: Python 3.10 or newer, Node.js 20 or newer, and a free [Groq API key](https://console.groq.com).

### 1. Backend

```powershell
cd backend
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Create `backend/.env`:

```
GROQ_API_KEY=your_key_here
GROQ_MODEL=openai/gpt-oss-20b
```

Optionally set `GROQ_CITATION_MODEL` to use a different model for the final answer. It defaults to `GROQ_MODEL`.

Build the index (first run downloads the embedding model):

```powershell
python ingest.py
```

Start the API:

```powershell
uvicorn main:app --reload --port 8000
```

Interactive API docs: `http://127.0.0.1:8000/docs`

### 2. Frontend

In a second terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. The backend allows CORS only from this address, and Vite is configured with `strictPort` so it will not silently move to another port. To point the UI at a different API address, set `VITE_API_URL`.

## API

| Method | Endpoint | Description |
| --- | --- | --- |
| GET | `/api/health` | Status and number of indexed chunks |
| GET | `/api/policies` | List of indexed policies |
| POST | `/api/chat` | Run the pipeline. Body: `message`, optional `policy_ids`, optional `history` |
| POST | `/api/upload` | Upload a PDF (form fields: `file`, optional `policy_id`, `policy_name`) and index it |

Example:

```powershell
Invoke-RestMethod -Uri http://127.0.0.1:8000/api/chat -Method Post -ContentType "application/json" -Body '{"message":"What is the maximum similarity index allowed in a thesis?","policy_ids":["plagiarism"]}'
```

The response contains `answer`, `verdict`, `summary`, `findings`, `missing_info`, `sources` (with exact `citation`), `sub_queries` and `timings`.

CLI test without the UI:

```powershell
python agents.py "Mere MS thesis ka similarity index 25% hai, kya ye theek hai?" --policy plagiarism
```

## Limitations

- **Not legal advice.** Always check the official document before making a decision.
- The auditor sees only a few retrieved extracts of each policy, not the full document. A list that is split across chunks can be incomplete (for example, all penalty types in a section).
- LLM output can still contain mistakes. Compare important answers with the cited page.
- On the Groq free plan, requests are limited per minute and per day. The code retries on rate-limit errors with backoff.
- Retrieval quality depends on how well the PDF text and headings are extracted.

## Roadmap

- Tune neighbour-chunk retrieval for long lists
- Automated evaluation set of questions with expected citations
- Deployment guide

## License

No license has been added yet.