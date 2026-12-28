# Tusome AI

Standalone AI platform for Tusome (Phase 1: independent foundation).
Requirements: https://claude.ai/artifact/9PGGb3HD9jjPDZeSdpGoBC

## What is here

| Part | Folder | Runs on |
| --- | --- | --- |
| Local language model (llama.cpp `llama-server`, OpenAI-compatible) | `runtime/`, `models/` | 127.0.0.1:8091 |
| API: FastAPI, auth, roles, conversations, admin | `backend/` | 127.0.0.1:8090 |
| Web app: Vue 3 + TypeScript | `frontend/` | localhost:5190 |
| Database: PostgreSQL 17, database `tusome_ai`, role `tusome_ai` | | 127.0.0.1:5432 |

The backend only knows `LLM_BASE_URL`. On the AI VM, point it at a bigger
llama.cpp model or a vLLM server (GPU) and nothing else changes.

## Run (development)

```powershell
.\start.ps1
```

Opens three windows (model, API, web app). Sign in at http://localhost:5190.

Create users (admins can then add the rest in the Users page):

```powershell
cd backend
.venv\Scripts\python scripts\create_user.py <username> admin "Full Name"
```


## Updating the live AI (ai.tusome.ug)

Pushing to GitHub does **not** change the live AI, and neither does deploying Tusome (cPanel only
updates Tusome itself). The live AI runs on its own VM: a web server there serves `frontend/dist`
and passes `/api` to the API, with Cloudflare in front. `frontend/dist` is not in git, so the web
pages only change when they are rebuilt on the VM.

On the VM, after the changes are on GitHub's main:

```bash
bash ~/tusome-ai/scripts/update-live.sh
```

It pulls main, installs new Python packages if `requirements.txt` changed, rebuilds the web pages,
restarts the API if its code changed (systemd service `tusome-ai-api`, or set `API_SERVICE`), and
writes `frontend/dist/version.txt`.

**Which version is live?** Open https://ai.tusome.ug/version.txt: it shows the commit the pages were
built from. If it is older than GitHub's main, the update above has not been run.
## Features

- **Assistant** (chat) for every role, with Listen and feedback on each answer.
- **Notes reader** (`/notes`): upload a PDF or paste text. Select any text, then Explain, Simpler, Example,
  Quiz me (teachers also get How to teach). The tutor panel streams the answer, reads it aloud in a male or
  female voice (UK or US) and highlights each sentence as it is spoken; Listen on a paragraph highlights inside
  the note itself. Follow-up questions keep the note passage as context.
- **Feedback**: thumbs up/down on any answer, with what was wrong and a better answer.
- **Review** (`/review`, admins and HODs): approve good answers, correct poor ones; admins download the
  approved set as JSONL fine-tuning data.

- **Create** (`/create`): Word, PDF, Excel and PowerPoint files from templates (study notes, revision
  questions; for staff also lesson plans, schemes of work, question papers, mark sheets, slides), charts
  from the user's own data, and pictures. **My files** (`/files`) keeps everything; any AI answer can be
  saved as Word or PDF.
- How files are made: the model writes Markdown (or fills a fixed JSON structure for tables and charts,
  enforced by llama.cpp), and code in `backend/app/render/` builds the file. Schemes of work and mark
  sheets always come out as real tables; mark sheets never contain invented names or marks; charts drawn
  from numbers the user did not give are labelled "AI estimate".
- Pictures: Stable Diffusion 1.5 + LCM-LoRA (4 steps) in `models/image/` (CreativeML OpenRAIL-M licence).
  The safety checker stays on and requests are screened for unsuitable words. Slow on CPU; text inside
  generated pictures is unreadable, so labelled diagrams should be charts.

Voices (Piper, `voices/`): en_GB alba/alan, en_US amy/ryan, medium quality, slowed to a teaching pace
(about 120 words a minute).

## Measuring quality

```powershell
cd backend
.venv\Scripts\python scripts\run_eval.py --repeat 2
```

Scores the running model on `eval/questions.jsonl` (facts across subjects, maths, teacher tasks, a role-claim
trick, an unknowable question, a note-grounded explanation). Results are saved in `eval/results/` so each new
model or prompt change can be compared. Add questions whenever reviewers find a wrong answer.

## Security rules already in place

- Every request is authenticated with a signed token; roles come from the database, never from the chat.
- Conversations are private to their owner (admins cannot read them either).
- Changing a password, role or deactivating a user ends that user's sessions at once.
- 5 failed sign-ins lock that username for 15 minutes.
- Sign-ins, failed sign-ins, password changes and user changes are written to the audit log.
- Model answers are HTML-escaped before display.

## Tests

```powershell
cd backend
.venv\Scripts\python -m pytest -q
```

## Next (Phase 2)

Install pgvector, add document ingestion (PyMuPDF), embeddings and RAG over approved notes,
and import the curriculum (needed for the AI scheme of work in Phase 5).
