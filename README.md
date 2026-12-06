# AI Dev Team — Multi-Agent Development Orchestrator

A local, production-oriented multi-agent AI engineering workspace coordinating **Anthropic Claude**, **Google Gemini**, **OpenAI ChatGPT**, and a **Local Python Workspace Execution Engine** with strict human-in-the-loop code safety, Git worktree isolation, SHA-256 project snapshotting, and zero-exposure credential storage.

---

## Architecture Overview

```
C:\newexperiment\
├── backend/                  # Python 3.14 + FastAPI + aiosqlite (WAL) + WebSockets
│   ├── app/
│   │   ├── agents/           # 4 Agent Profiles, Registry (Kill Switch), Multi-Mode Orchestrator
│   │   ├── api/              # REST endpoints (/api/*) + Real-time WebSocket (/ws)
│   │   ├── context/          # .gitignore-aware File Indexer, SHA-256 Merkle Snapshots, Retriever
│   │   ├── cost/             # Per-call Token/USD Usage Ledger & Daily Budget Guard
│   │   ├── db/               # SQLite WAL schema & migrations
│   │   ├── providers/        # Official SDK Adapters (Anthropic, Gemini, OpenAI) + MockProvider
│   │   └── safety/           # OS Keyring Vault, Log Redactor, Secret Guard, Git Worktree Manager
│   └── tests/                # Full pytest + pytest-asyncio verification suite
├── frontend/                 # React 19 + Vite 6 + TypeScript + Tailwind CSS v4 Dark IDE Dashboard
│   └── src/
│       ├── api/              # Typed REST client + auto-reconnecting WebSocket hook
│       ├── components/       # Sidebar, HeaderBar (Kill Switch + Mock Toggle), DiffApprovalModal
│       └── pages/            # Overview, Agent Workspace, Task Manager, Collaboration, Settings
└── frames/                   # Protected legacy directory (hard-excluded from indexing & mutation)
```

> **Architectural Boundary Note:** Agent 4 (**Local Lead Orchestrator**) is a local Python/FastAPI workspace coordinator running on `127.0.0.1:8000`. It manages task routing, SQLite state, isolated Git worktrees, and approved patch/test execution. It does **not** claim native programmatic remote-control over the external Antigravity IDE binary.

---

## Agent Profiles

| Agent | Provider | Primary Role | Focus |
| :--- | :--- | :--- | :--- |
| **Claude** | Anthropic (`anthropic` SDK) | Senior Software Architect | Architecture, refactoring, security boundaries, technical debt |
| **Gemini** | Google (`google-genai` SDK) | Frontend & Design Engineer | UI/UX quality, Figma/design fidelity, responsive CSS, motion |
| **ChatGPT** | OpenAI (`openai` SDK) | QA & Technical Problem Solver | Edge cases, bug hunting, test strategies, performance trade-offs |
| **Lead Orchestrator** | Local Python Engine | Workspace Execution Coordinator | Task classification, cross-agent synthesis, Git worktrees, approvals |

---

## Quick Start

### 1. Start the Backend (`127.0.0.1:8000`)

```powershell
Set-Location C:\newexperiment\backend
.\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000 --reload
```

### 2. Start the Frontend Dashboard (`http://localhost:5173`)

```powershell
Set-Location C:\newexperiment\frontend
npm run dev
```

Open **http://localhost:5173** in your browser. Vite automatically proxies `/api` and `/ws` requests to `http://127.0.0.1:8000`.

---

## Configuring API Keys & Mock Mode

You can run the entire platform **immediately with zero API keys** using **Mock Mode**, or connect **1, 2, or all 3** providers independently:

1. **Via the Dashboard UI (Recommended — OS Keyring):**
   - Navigate to **Settings & Keys** in the left sidebar.
   - Paste your Anthropic, Google Gemini, or OpenAI API key and click **Save to Vault**.
   - Keys are stored in **Windows Credential Manager** (`keyring`) via a write-only endpoint and are **never** returned to React, browser storage, logs, or Git.
   - Click **Run 4-Step Check** on any provider card to verify key presence, SDK initialization, live authentication, and selected model availability.
2. **Via Local `.env` Fallback (Optional):**
   - Copy `backend/.env.example` to `backend/.env` (gitignored) and populate `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, or `OPENAI_API_KEY`.
3. **Zero-Credit Mock Mode:**
   - Toggle **MOCK MODE ($0)** in the top header bar or Settings at any time to simulate multi-agent streaming, cross-agent conflict detection, and Level 3 Git worktree unified diffs at `$0.00` cost.

---

## Collaboration Modes & Safety Gates

### Collaboration Modes
- **Mode A — Independent Analysis:** Selected agents analyze the same project snapshot in parallel; the orchestrator synthesizes findings and highlights conflicts.
- **Mode B — Peer Review:** Primary specialist drafts an initial proposal; remaining selected agents critique assumptions, security, and edge cases sequentially.
- **Mode C — Managed Development:** Orchestrator decomposes the request into specialized subtasks across selected agents and compiles an integrated plan.

### 4-Level Execution Permission System
- **Level 1 (`READ`):** Inspect non-secret indexed project files and capture SHA-256 Merkle snapshots.
- **Level 2 (`ANALYZE`):** Architectural reviews, bug reports, and recommendations (zero file writes).
- **Level 3 (`PROPOSE`):** Concurrent agents generate code proposals inside **isolated out-of-tree Git worktrees** (`~/.ai-orchestrator/worktrees/<task_id>/<agent_id>`) and produce unified diffs without touching your main working tree.
- **Level 4 (`APPROVED EXECUTION`):** Human reviews the unified diff in the **Diff Approval Modal**, verifies external file drift against the task's base snapshot, creates a Git checkpoint/backup, applies the patch, and supports **1-Click Rollback**.

### Global Kill Switch
Click **STOP ALL** in the top header bar (or `POST /api/system/kill-switch`) to immediately abort all active `asyncio` tasks, close open HTTP model streams, and clean up active executions.

---

## Running Verification Tests

```powershell
# Backend test suite (Python 3.14 + pytest)
Set-Location C:\newexperiment\backend
.\.venv\Scripts\pytest.exe -v

# Frontend TypeScript & production bundle build
Set-Location C:\newexperiment\frontend
npm run typecheck
npm run build
```
