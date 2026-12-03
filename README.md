# AdaptiveAgent

AdaptiveAgent is a local-first research project for building and evaluating retrieval-augmented generation (RAG) assistants. It combines a Next.js chat UI, a FastAPI backend, and a LangGraph workflow that retrieves evidence before answering.

The project is built for questions over a knowledge base: upload a document, ask a question, and inspect the retrieved sources alongside the answer and its confidence and risk signals.

## What it does

- **Document Q&A:** Upload supported documents, index their contents, and retrieve relevant passages for chat.
- **Evidence-aware responses:** Stream answers and carry citations, confidence, and risk information through the workflow. These signals help you inspect an answer; they don’t guarantee it is correct.
- **Configurable inference and retrieval:** Ollama is the default model provider, and Chroma is the default vector store. Cloud model fallback and alternative stores such as pgvector, Qdrant, and Pinecone require configuration and, where applicable, optional dependencies.
- **Evaluation:** Score saved retrieval predictions offline and compare changes to chunking, embeddings, or ranking on the same dataset.

## Architecture

```mermaid
flowchart LR
    UI["Next.js chat UI"] --> API["FastAPI"]
    API --> G["LangGraph workflow"]
    G --> R["Retrieval and evidence"]
    R --> V["Vector store"]
    G --> M["Model inference"]
    G --> C["Confidence, risk, and evaluation"]
    C -. " refine or request approval " .-> G
    G --> S["Streamed answer and citations"]
    S --> UI
```

PostgreSQL is used for persistent state and checkpoints, and Redis supports caching. The default backend model in the configuration is `qwen2.5:7b` via Ollama.

## Try it

### Run the retrieval benchmark offline

From the repository root, with Python 3.11 or newer:

```bash
python scripts/evaluate_retrieval.py benchmarks/predictions.sample.jsonl --k 5
```

The scorer only needs Python’s standard library. It reports Recall@K, Precision@K, MRR, and nDCG@K for saved predictions. The included examples are a smoke test of the scorer, not a measure of the live agent’s accuracy. See the [evaluation guide](docs/EVALUATION.md) for how to record a reproducible run.

### Run the frontend

From the repository root, with Node.js 20 or newer:

```bash
cd frontend
npm ci
npm run dev
```

Open [http://localhost:3000](http://localhost:3000). The interface can start without inference services; chat and uploads need a running backend. Point the API base setting at the backend’s API prefix, for example `http://localhost:8000/api` for a local backend.

### Full-stack development status

The backend uses Python 3.11+, and [the Docker Compose definition](infra/docker-compose.yml) describes the local service stack. A clean backend package/container build on `main` is currently blocked; [PR #39](https://github.com/YogendraChukka01/AdaptiveAgent/pull/39) tracks the packaging and API configuration fixes. Its backend lint and full Compose validation are still open. The frontend and offline scorer above are the supported starting points in the meantime.

When working on the backend, use [the backend environment template](backend/.env.example) to see the required settings. Keep real values in local environment variables or an external secret store; never commit them. The Compose file uses its own environment variables, including PostgreSQL and pgAdmin credentials. Copying an app environment file alone does not configure Compose.

## API reference

When the backend is running locally, open [Swagger UI](http://localhost:8000/docs) or call the [health endpoint](http://localhost:8000/health).

| Method | Route | Purpose |
| --- | --- | --- |
| GET | `/health` | Inspect backend health |
| POST | `/api/upload` | Ingest a document |
| POST | `/api/chat` | Ask a question; supports streaming |
| GET | `/api/chat/pending` | List pending approvals |
| POST | `/api/chat/approve` | Submit an approval decision |

### Data and deployment

Local inference is the default, not a guarantee that data never leaves the machine. Cloud inference, hosted vector stores, web search, or tracing can send data outside your environment if enabled. Keep external integrations off for sensitive documents unless you have reviewed their data handling. This repository is a development project, not a production-hardening checklist.

## Repository layout

| Path | Contents |
| --- | --- |
| [`backend/`](backend/) | FastAPI service, graph, retrieval, and tests |
| [`frontend/`](frontend/) | Next.js chat interface |
| [`infra/`](infra/) | Compose and monitoring configuration |
| [`benchmarks/`](benchmarks/) | Sample labeled queries and saved retrieval predictions |
| [`scripts/`](scripts/) | Setup, verification, and the benchmark scorer |
| [`docs/`](docs/) | Project notes and evaluation guidance |

## Development checks

```bash
# Frontend (after npm ci)
cd frontend
npm run typecheck
npm run lint
npm run build
```

Backend CI runs Ruff, mypy, pytest, and a dependency advisory scan. See [CI configuration](.github/workflows/ci.yml) for the current checks. When reporting an evaluation result, include the commit, dataset, model and retrieval settings, and the command used.

## License

[MIT](LICENSE).
