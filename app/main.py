import os
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.ai_service import analyze_note, answer_question
from app.database import (
    create_note_with_items,
    delete_action_item,
    delete_note,
    init_db,
    list_action_items,
    list_notes,
    update_action_item,
)

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"
SAMPLES_DIR = BASE_DIR / "samples"

app = FastAPI(title="AI Personal Organiser", version="1.0.0")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.on_event("startup")
def on_startup() -> None:
    init_db()


class AnalyzeNoteRequest(BaseModel):
    title: Optional[str] = Field(default=None, max_length=160)
    project: Optional[str] = Field(default=None, max_length=80)
    raw_text: str = Field(..., min_length=5)
    reference_date: Optional[date] = None


class UpdateActionItemRequest(BaseModel):
    title: Optional[str] = None
    owner: Optional[str] = None
    due_date: Optional[str] = None
    priority: Optional[str] = None
    status: Optional[str] = None
    project: Optional[str] = None


class AskRequest(BaseModel):
    question: str = Field(..., min_length=2)


@app.get("/")
def serve_home():
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/api/health")
def health_check():
    provider = os.getenv("AI_PROVIDER", "auto")
    has_gemini = bool(os.getenv("GEMINI_API_KEY", "").strip())
    has_openai = bool(os.getenv("OPENAI_API_KEY", "").strip())
    active = "Offline Smart Extractor"
    if provider in {"auto", "gemini"} and has_gemini:
        active = f"Gemini ({os.getenv('GEMINI_MODEL', 'gemini-2.0-flash')})"
    elif provider in {"auto", "openai"} and has_openai:
        active = f"OpenAI-Compatible ({os.getenv('OPENAI_MODEL', 'gpt-4o-mini')})"
    return {"status": "ok", "active_provider": active}


@app.get("/api/samples")
def get_samples() -> List[Dict[str, str]]:
    samples: List[Dict[str, str]] = []
    if not SAMPLES_DIR.exists():
        return samples
    for fp in sorted(SAMPLES_DIR.glob("*.txt")):
        content = fp.read_text(encoding="utf-8").strip()
        first_line = content.splitlines()[0] if content else fp.stem
        samples.append(
            {
                "id": fp.stem,
                "name": fp.stem.replace("_", " ").title(),
                "preview": first_line[:90],
                "content": content,
            }
        )
    return samples


@app.post("/api/notes/analyze")
async def analyze_and_save_note(payload: AnalyzeNoteRequest):
    result = await analyze_note(
        raw_text=payload.raw_text,
        project_hint=payload.project,
        ref_date=payload.reference_date,
    )
    title = (payload.title or "").strip()
    if not title:
        first_line = payload.raw_text.strip().splitlines()[0][:60]
        title = first_line if first_line else "Untitled Note"

    saved = create_note_with_items(
        title=title,
        project=result["project"],
        raw_text=payload.raw_text,
        summary=result["summary"],
        provider_used=result["provider_used"],
        action_items=result["action_items"],
    )
    return saved


@app.get("/api/notes")
def get_notes():
    return list_notes()


@app.delete("/api/notes/{note_id}")
def remove_note(note_id: int):
    if not delete_note(note_id):
        raise HTTPException(status_code=404, detail="Note not found")
    return {"deleted": True, "id": note_id}


def _priority_score(item: Dict[str, Any], today_str: str) -> int:
    if item["status"] == "Done":
        return -999
    score = {"High": 30, "Medium": 15, "Low": 5}.get(item["priority"], 10)
    due = item.get("due_date")
    if due:
        try:
            days_left = (datetime.strptime(due, "%Y-%m-%d").date() - datetime.strptime(today_str, "%Y-%m-%d").date()).days
            if days_left < 0:
                score += 50  # Overdue
            elif days_left == 0:
                score += 40  # Due today
            elif days_left <= 3:
                score += 25  # Due soon
            elif days_left <= 7:
                score += 10
        except ValueError:
            pass
    return score


@app.get("/api/action-items")
def get_action_items(
    status: Optional[str] = Query(default=None),
    project: Optional[str] = Query(default=None),
    priority: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
):
    items = list_action_items(status=status, project=project, priority=priority, search=search)
    today_str = date.today().isoformat()
    for it in items:
        it["urgency_score"] = _priority_score(it, today_str)
        it["is_overdue"] = bool(it["status"] == "Open" and it.get("due_date") and it["due_date"] < today_str)
        it["is_due_today"] = bool(it["status"] == "Open" and it.get("due_date") == today_str)
    return items


@app.get("/api/focus")
def get_daily_focus():
    """Return top 5 open action items ranked by urgency + priority."""
    open_items = list_action_items(status="Open")
    today_str = date.today().isoformat()
    for it in open_items:
        it["urgency_score"] = _priority_score(it, today_str)
        it["is_overdue"] = bool(it.get("due_date") and it["due_date"] < today_str)
        it["is_due_today"] = bool(it.get("due_date") == today_str)
    ranked = sorted(open_items, key=lambda x: (-x["urgency_score"], x.get("due_date") or "9999-12-31"))
    return {
        "date": today_str,
        "top_focus": ranked[:5],
        "stats": {
            "open": len(open_items),
            "overdue": sum(1 for i in open_items if i["is_overdue"]),
            "due_today": sum(1 for i in open_items if i["is_due_today"]),
            "done": len(list_action_items(status="Done")),
        },
    }


@app.patch("/api/action-items/{item_id}")
def patch_action_item(item_id: int, payload: UpdateActionItemRequest):
    updates = {k: v for k, v in payload.model_dump().items() if v is not None}
    updated = update_action_item(item_id, updates)
    if not updated:
        raise HTTPException(status_code=404, detail="Action item not found")
    return updated


@app.delete("/api/action-items/{item_id}")
def remove_action_item(item_id: int):
    if not delete_action_item(item_id):
        raise HTTPException(status_code=404, detail="Action item not found")
    return {"deleted": True, "id": item_id}


@app.post("/api/ask")
async def ask_notes(payload: AskRequest):
    notes = list_notes()
    items = list_action_items()
    return await answer_question(payload.question, notes, items)
