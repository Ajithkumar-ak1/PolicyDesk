# PolicyDesk

PolicyDesk is a RAG-powered policy Q&A application with page-level PDF citations, hybrid dense + BM25 search, automatic LLM fallback, and admin ticket handoff.

## Stack
- **Frontend**: React, TypeScript (strict), Vite, Tailwind CSS, React Router, TanStack Query
- **Backend**: FastAPI, Pydantic, PyMongo Async + GridFS, Qdrant (`dense` + `Qdrant/bm25` sparse with IDF), `pypdf`
- **Models**: `gemini-embedding-2` (768-dim), `gemini-3.8-flash` (primary), Groq `openai/gpt-oss-120b` (fallback)

## Local Setup

1. Copy `server/.env.example` to `server/.env` (with your `MONGODB_URI`, `QDRANT_URL`, `QDRANT_API_KEY`, `JWT_SECRET`, `GEMINI_API_KEY`, and `GROQ_API_KEY`) and `client/.env.example` to `client/.env`.
2. **Server**:
   ```bash
   cd server
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   python -m app.scripts.init_qdrant
   python -m app.scripts.seed_admin --email admin@example.com --password YourStrongPassword
   uvicorn app.main:app --reload --port 8000
   ```
3. **Client**:
   ```bash
   cd client
   npm install
   npm run dev
   ```

## Tests & Evaluation

- Run server unit tests:
  ```bash
  cd server
  .venv\Scripts\python.exe -m pytest tests -v
  ```
- Build client (with strict TypeScript check):
  ```bash
  cd client
  npm run build
  ```
- Run live RAG evaluation (`30` answerable + `10` unanswerable in `server/eval/questions.jsonl`, targeting >= 90% hit@5, >= 85% answer accuracy, >= 90% refusal accuracy):
  ```bash
  cd server
  .venv\Scripts\python.exe -m eval.run_eval
  ```

## Deployment Notes
- **API (Render)**: Uses [render.yaml](render.yaml). Ensure MongoDB Atlas Network Access allows your Render outbound IPs (or `0.0.0.0/0` for free tier) and set `FRONTEND_ORIGIN` to your Vercel URL. Check that `fastembed` fits your instance memory.
- **UI (Vercel)**: Deploy `client/` with `VITE_API_URL` set to your Render API URL. [client/vercel.json](client/vercel.json) handles SPA routing.
- **Qdrant Cloud Free**: Clusters suspend after 7 days of inactivity—verify the cluster is active before demos.
