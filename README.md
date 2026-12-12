# TenderLens — AI Tender Intelligence & Bid Assistant

**TenderLens** is an AI-powered tender intelligence and bid-readiness platform built for Indian small businesses (MSMEs). It ingests live **GeM** tenders and multi-page government tender PDFs, extracts eligibility and financial rules, recommends best-fit opportunities based on business qualifications, and answers complex queries with **page-level citations** using an **Advanced Hybrid RAG** pipeline.

---

## Key Features

- **Multi-PDF Tender Ingestion:** Upload multiple government tender PDFs (NIT, RFP, GeM Bid, Corrigendum) with page-number-preserving parsing (`PyMuPDF`).
- **Structured Eligibility Extraction:** Automatically extracts minimum turnover, experience, EMD amount, closing dates, MSME/Startup exemptions, required certifications, and technical specs using Google Gemini.
- **Qualification-Based Tender Recommendations:** Save your MSME business profile once and get ranked match scores (`Eligible`, `Partial Match`, `Not Eligible`) across all tenders.
- **Missing Document & Bid-Readiness Checklist:** Generates a per-tender readiness score flagging missing certificates/documents and MSME EMD/turnover exemptions.
- **Side-by-Side Tender Comparison:** Compare financial, eligibility, and compliance requirements across multiple tenders in one matrix.
- **Live GeM Tender Auto-Sync:** Built-in Playwright (headless Chromium) sync pulls live active bids from `bidplus.gem.gov.in` every 30 minutes and detects deadline/title updates automatically.
- **Deadline Alerts:** Background scheduler (`APScheduler`) monitors closing dates and surfaces critical/warning alerts.

---

## Advanced RAG Architecture

1. **Hybrid Search (Dense + Sparse):** Combines semantic vector search (`ChromaDB` + `all-MiniLM-L6-v2`) with keyword search (`BM25Okapi`) using **Reciprocal Rank Fusion (RRF)**—essential for exact tender IDs, ₹ amounts, and clause numbers.
2. **Metadata Filtering:** Filter retrieval by specific `tender_id`s, `doc_type`, `state`, and `msme_exemption`.
3. **Agentic Query Decomposition:** Breaks multi-part or comparative questions into focused sub-queries before retrieval.
4. **Cross-Encoder Reranking:** Reranks fused candidates with `cross-encoder/ms-marco-MiniLM-L-6-v2` before generation.
5. **Grounded Page-Level Citations:** Every answer cites exact tender names and page numbers with expandable source snippets.

---

## Tech Stack

- **Frontend:** Next.js (App Router, TypeScript, Tailwind CSS, Lucide Icons)
- **Backend:** FastAPI (Python), APScheduler, PyMuPDF, Playwright
- **AI / RAG:** Google Gemini (`google-genai`), ChromaDB, `sentence-transformers`, `rank-bm25`
- **Database:** MongoDB (`motor` async driver)

---

## Local Setup

### 1. Prerequisites
- Python 3.9+
- Node.js 18+
- MongoDB running locally on `mongodb://localhost:27017` (or a MongoDB Atlas URI)
- A Google Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey)

### 2. Backend Setup
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium

cp .env.example .env
# Add your GEMINI_API_KEY and MONGODB_URI to backend/.env

uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

### 3. Frontend Setup
```bash
cd frontend
npm install
npm run dev
```

Open **`http://localhost:3000`** in your browser. Click **"Sync Live GeM Tenders"** or **"Load Demo Tenders"**, or upload your own tender PDFs!
