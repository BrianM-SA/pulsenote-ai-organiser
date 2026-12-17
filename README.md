# PulseNote — AI Personal Organiser

A lightweight, AI-powered personal organiser built for **The Innoverse Junior Developer** mini-project brief. Paste messy meeting notes, voice-note transcripts, or brain dumps, and PulseNote extracts a concise summary, structured action items (with owners, resolved due dates, and priorities), ranks what matters most today, and lets you ask questions across all your saved notes.

---

## Features

1. **Make Sense of Messy Notes**
   - Paste any unstructured text (meeting notes, voice transcripts, study reminders) or load one of the 3 built-in samples in `samples/`.
   - Extracts a 2–3 sentence **Summary**, infers a **Project** tag, and extracts **Action Items** with `owner`, `due_date` (`YYYY-MM-DD`), `priority` (`High` / `Medium` / `Low`), and `confidence_note`.
   - **Difficult-case handling**:
     - Missing or vague owners (`"someone"`, `"TBD"`, omitted) → normalized to `Unassigned`.
     - Relative dates (`"by EOD"`, `"tomorrow"`, `"in 3 days"`, `"next Tuesday"`, `"end of week"`) → resolved deterministically to ISO `YYYY-MM-DD` dates.
     - Missing due dates → stored cleanly as `null` (`"No due date"`) rather than guessed.
2. **Keep You Organised**
   - Unified **All Action Items** dashboard persisted in SQLite (`organiser.db`), with search, status/priority/project filters, inline priority updates, completion toggling, and deletion.
   - **What Matters Most Today**: Automatically scores and surfaces the top 5 open tasks based on overdue status, due-date proximity, and priority.
3. **Ask Your Notes (Q&A)**
   - Ask natural-language questions across all saved notes and action items (e.g., *"What does Thabo need to do?"* or *"What is overdue?"*).
4. **Works With or Without an API Key**
   - Supports **Google Gemini** (`GEMINI_API_KEY`) and **OpenAI-compatible** endpoints (`OPENAI_API_KEY`, including OpenAI, Groq, OpenRouter, or local Ollama).
   - Automatically falls back to a built-in **Offline Smart Extractor** when no API key is configured, so anyone can clone and run the app immediately.

---

## How to Run Locally

### Prerequisites
- Python 3.10+

### Setup & Launch
```bash
# 1. Clone the repository
git clone https://github.com/BrianM-SA/pulsenote-ai-organiser.git
cd pulsenote-ai-organiser

# 2. Create and activate a virtual environment
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. (Optional) Configure an AI API key
cp .env.example .env
# Edit .env and add GEMINI_API_KEY or OPENAI_API_KEY (never commit .env!)

# 5. Start the application
python run.py
```

Open your browser to **http://127.0.0.1:8000**.

### Run Automated Tests
```bash
python -m pytest -v
```
The test suite (`tests/test_organiser.py`) tests relative date resolution and runs the full end-to-end API workflow across all 3 sample notes in `samples/`:
- `samples/1_team_standup_meeting.txt`
- `samples/2_messy_voice_note.txt`
- `samples/3_study_and_side_project.txt`

---

## Decisions Made & Why

- **FastAPI + SQLite + Vanilla JS (No Build Step)**: A single Python server serving both the REST API and static frontend means a reviewer can clone, install, and run the app in under a minute without Node/npm version issues, while SQLite provides zero-config persistence.
- **Dual-Mode AI (LLM + Deterministic Offline Fallback)**: Relying solely on an external API key means the app fails if a reviewer doesn't have a key handy or hits a rate limit. Adding a deterministic extractor and post-processor ensures the app always works reliably and degrades gracefully if an API call fails.
- **Explicit Reference Date & Post-Processing**: Instead of trusting raw LLM date strings, `resolve_due_date()` normalizes relative phrases (`"EOD"`, `"tomorrow"`, `"next Friday"`) against an explicit `reference_date` into `YYYY-MM-DD`, making sorting and overdue detection reliable.

---

## How I Used AI to Build It

- **Architecture & Scaffolding**: Used AI to draft the FastAPI route structure, SQLite schema, and responsive dark-mode CSS grid layout.
- **Prompt Engineering & Edge Cases**: Iterated with AI on the structured JSON extraction prompt and brainstormed messy note edge cases (unassigned tasks, relative dates, urgent blockers).
- **Test Generation**: Used AI to scaffold `pytest` test cases for the 3 sample notes and date-resolution edge cases, then ran and verified every test locally.

---

## One Place the AI Got It Wrong (and What I Did About It)

When testing messy notes like `"Weekly Client Delivery Standup - Monday Morning"` and `"Okay so today was hectic, remember to email Dr Govender..."`, the initial extraction logic made two mistakes:
1. It treated capitalized header/day words (`"Monday"`, `"Today"`, `"Urgent"`) as person names (`owner`) when they appeared at the start of a line.
2. Relative date phrases like `"next Tuesday"` or `"by EOD"` were sometimes left as unparsed text instead of `YYYY-MM-DD`, breaking chronological sorting in the daily focus list.

**Fix**: I added a stop-word filter in `_clean_owner()` / `_offline_analyze()` to exclude weekday and header words from owner matching, injected the explicit `reference_date` into the LLM prompt, and wrote `resolve_due_date()` in `app/ai_service.py` as a deterministic post-processor for both LLM and offline outputs—verified with unit tests in `tests/test_organiser.py`.

---

## What I Would Improve With More Time

- **Semantic Search (Embeddings)** for *Ask Your Notes* so questions match by meaning even when exact keywords differ.
- **Inline Editing & Calendar Export** (`.ics` download or Google Calendar sync) for due action items.
- **Voice-to-Text Upload** using Whisper/browser speech recognition so voice notes can be recorded directly in the UI.
- **Hosted Live Demo** on Render or Railway with multi-user authentication.
