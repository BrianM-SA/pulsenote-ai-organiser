import json
import os
import re
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

import httpx

WEEKDAYS = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}

MONTHS = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}


def resolve_due_date(raw_due: Optional[str], ref_date: Optional[date] = None) -> Tuple[Optional[str], str]:
    """Resolve explicit or relative due-date text into ISO YYYY-MM-DD."""
    ref = ref_date or date.today()
    if not raw_due or not str(raw_due).strip():
        return None, "No due date"

    text = str(raw_due).strip()
    lower = text.lower()

    if lower in {"none", "null", "n/a", "tbd", "no due date", "unspecified"}:
        return None, "No due date"

    # ISO YYYY-MM-DD
    iso_match = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", text)
    if iso_match:
        return iso_match.group(1), text

    # Today / EOD / Tonight
    if any(k in lower for k in ["today", "eod", "end of day", "tonight"]):
        return ref.isoformat(), text

    # Tomorrow
    if "tomorrow" in lower:
        return (ref + timedelta(days=1)).isoformat(), text

    # In N days / weeks
    in_days = re.search(r"\bin\s+(\d+)\s+days?\b", lower)
    if in_days:
        return (ref + timedelta(days=int(in_days.group(1)))).isoformat(), text

    in_weeks = re.search(r"\bin\s+(\d+)\s+weeks?\b", lower)
    if in_weeks:
        return (ref + timedelta(weeks=int(in_weeks.group(1)))).isoformat(), text

    # End of week / this week -> Friday of current week
    if "end of week" in lower or "eow" in lower or "this week" in lower:
        days_to_fri = (4 - ref.weekday()) % 7
        return (ref + timedelta(days=days_to_fri)).isoformat(), text

    if "next week" in lower:
        days_to_next_mon = (7 - ref.weekday()) or 7
        return (ref + timedelta(days=days_to_next_mon)).isoformat(), text

    # Named weekday: "next Friday", "by Wednesday", "on Monday"
    for day_name, day_idx in WEEKDAYS.items():
        if re.search(rf"\b{day_name}\b", lower):
            delta = (day_idx - ref.weekday()) % 7
            if delta == 0 or "next" in lower:
                delta = delta + 7 if delta == 0 or ("next" in lower and delta < 7) else delta
            return (ref + timedelta(days=delta)).isoformat(), text

    # "15 Jan" / "Jan 15" / "15 January 2027"
    m1 = re.search(r"\b(\d{1,2})\s+(jan|january|feb|february|mar|march|apr|april|may|jun|june|jul|july|aug|august|sep|sept|september|oct|october|nov|november|dec|december)(?:\s+(\d{4}))?\b", lower)
    if m1:
        day_val = int(m1.group(1))
        month_val = MONTHS[m1.group(2)]
        year_val = int(m1.group(3)) if m1.group(3) else ref.year
        try:
            parsed = date(year_val, month_val, day_val)
            if not m1.group(3) and parsed < ref:
                parsed = date(year_val + 1, month_val, day_val)
            return parsed.isoformat(), text
        except ValueError:
            pass

    m2 = re.search(r"\b(jan|january|feb|february|mar|march|apr|april|may|jun|june|jul|july|aug|august|sep|sept|september|oct|october|nov|november|dec|december)\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?\b", lower)
    if m2:
        month_val = MONTHS[m2.group(1)]
        day_val = int(m2.group(2))
        year_val = int(m2.group(3)) if m2.group(3) else ref.year
        try:
            parsed = date(year_val, month_val, day_val)
            if not m2.group(3) and parsed < ref:
                parsed = date(year_val + 1, month_val, day_val)
            return parsed.isoformat(), text
        except ValueError:
            pass

    return None, text


def _infer_priority(text: str, due_iso: Optional[str], ref_date: date) -> str:
    lower = text.lower()
    if any(w in lower for w in ["urgent", "asap", "critical", "blocker", "immediately", "high priority", "must"]):
        return "High"
    if due_iso:
        try:
            d = datetime.strptime(due_iso, "%Y-%m-%d").date()
            if (d - ref_date).days <= 2:
                return "High"
        except ValueError:
            pass
    if any(w in lower for w in ["whenever", "eventually", "low priority", "nice to have", "someday"]):
        return "Low"
    return "Medium"


def _clean_owner(owner: Optional[str]) -> str:
    if not owner:
        return "Unassigned"
    cleaned = str(owner).strip().strip("@")
    if cleaned.lower() in {"", "none", "null", "n/a", "tbd", "someone", "anyone", "team", "unassigned", "unknown"}:
        return "Unassigned"
    return cleaned


def _extract_json_block(text: str) -> Dict[str, Any]:
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    else:
        brace = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if brace:
            cleaned = brace.group(0)
    return json.loads(cleaned)


def _offline_analyze(raw_text: str, project_hint: Optional[str], ref_date: date) -> Dict[str, Any]:
    """Deterministic fallback extractor when no LLM API key is configured."""
    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
    sentences: List[str] = []
    for ln in lines:
        ln_clean = re.sub(r"^[-*•\d.)\s]+", "", ln).strip()
        if ln_clean:
            sentences.append(ln_clean)

    action_verbs = (
        "send", "email", "call", "review", "update", "create", "build", "fix", "prepare",
        "submit", "schedule", "follow up", "check", "write", "finish", "complete", "deploy",
        "share", "draft", "book", "clean", "test", "ask", "confirm", "research", "need to",
        "needs to", "must", "should", "will", "todo", "action", "remember to", "don't forget",
    )

    items: List[Dict[str, Any]] = []
    summary_candidates: List[str] = []

    for sent in sentences:
        lower = sent.lower()
        is_action = (
            any(v in lower for v in action_verbs)
            or sent.startswith("[ ]")
            or "@" in sent
            or bool(re.search(r"\b(by|before|due)\s+", lower))
        )
        if not is_action:
            summary_candidates.append(sent)
            continue

        # Owner detection: "@Name", "Name to <verb>", "Name will <verb>", "Owner: Name"
        owner = "Unassigned"
        owner_match = (
            re.search(r"(?:owner|assigned to)\s*:\s*([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)", sent)
            or re.search(r"@([A-Za-z][A-Za-z0-9_.-]+)", sent)
            or re.search(r"^([A-Z][a-z]+)\s+(?:to|will|needs to|should|must)\b", sent)
            or re.search(r"^([A-Z][a-z]+)\s*:\s+", sent)
        )
        if owner_match:
            candidate = owner_match.group(1)
            if candidate.lower() not in {"today", "tomorrow", "monday", "tuesday", "wednesday", "thursday", "friday", "action", "todo", "note", "meeting", "urgent"}:
                owner = _clean_owner(candidate)
        elif re.search(r"\b(i need to|i will|i'll|i must|i should|my task)\b", lower):
            owner = "Me"

        # Due date detection
        due_phrase = None
        due_match = re.search(
            r"\b(?:by|before|due|on)\s+([A-Za-z0-9\s/-]{3,25}?)(?=[.,;]|$|\s+(?:and|so|because|for|with|to)\b)",
            sent,
            re.IGNORECASE,
        )
        if due_match:
            due_phrase = due_match.group(1).strip()
        else:
            rel_match = re.search(
                r"\b(today|eod|end of day|tonight|tomorrow|next week|end of week|this week|in \d+ days?|in \d+ weeks?|(?:next\s+)?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday))\b",
                lower,
            )
            if rel_match:
                due_phrase = rel_match.group(1)

        due_iso, raw_due_text = resolve_due_date(due_phrase, ref_date)

        # Clean task title
        title = re.sub(r"^(?:TODO|Action(?: Item)?)\s*:\s*", "", sent, flags=re.IGNORECASE).strip()
        title = re.sub(r"^\[ \]\s*", "", title).strip()
        if len(title) > 140:
            title = title[:137].rstrip() + "..."

        confidence_note = []
        if owner == "Unassigned":
            confidence_note.append("No owner specified in note")
        if due_iso is None:
            confidence_note.append("No explicit due date found")

        items.append(
            {
                "title": title,
                "owner": owner,
                "due_date": due_iso,
                "raw_due_text": raw_due_text,
                "priority": _infer_priority(sent, due_iso, ref_date),
                "confidence_note": "; ".join(confidence_note) if confidence_note else "Extracted with owner/date",
            }
        )

    if not items and sentences:
        # Ensure messy single-paragraph notes still yield a usable summary and at least one review item
        items.append(
            {
                "title": sentences[0][:120],
                "owner": "Unassigned",
                "due_date": None,
                "raw_due_text": "No due date",
                "priority": "Medium",
                "confidence_note": "No explicit action verbs found; captured top line for review",
            }
        )

    if summary_candidates:
        summary = " ".join(summary_candidates[:2])
    else:
        summary = f"Captured {len(items)} action item(s) from the note."
    if len(summary) > 320:
        summary = summary[:317].rstrip() + "..."

    project = project_hint.strip() if project_hint and project_hint.strip() else _infer_project(raw_text)
    return {
        "summary": summary,
        "project": project,
        "action_items": items,
        "provider_used": "Offline Smart Extractor",
    }


def _infer_project(text: str) -> str:
    lower = text.lower()
    if any(k in lower for k in ["exam", "lecture", "assignment", "study", "thesis", "course", "module"]):
        return "Studies"
    if any(k in lower for k in ["client", "sprint", "deploy", "api", "bug", "meeting", "roadmap", "standup"]):
        return "Work"
    if any(k in lower for k in ["portfolio", "github", "side project", "prototype", "app"]):
        return "Side Project"
    return "General"


def _build_prompt(raw_text: str, project_hint: Optional[str], ref_date: date) -> str:
    return f"""You are an AI personal organiser assistant. Today's reference date is {ref_date.isoformat()} ({ref_date.strftime('%A')}).

Analyze the messy note/transcript below and return ONLY valid JSON with this exact schema:
{{
  "summary": "2-3 sentence concise summary of the note",
  "project": "short project/category name (use '{project_hint}' if provided and sensible, otherwise infer from context like Work, Studies, Side Project, Personal)",
  "action_items": [
    {{
      "title": "clear, actionable task description",
      "owner": "person's name, 'Me' if first-person ('I need to...'), or 'Unassigned' if unclear",
      "due_date": "YYYY-MM-DD resolved relative to {ref_date.isoformat()}, or null if no date is mentioned",
      "raw_due_text": "exact date phrase from note (e.g. 'next Friday', 'by EOD') or 'No due date'",
      "priority": "High | Medium | Low",
      "confidence_note": "brief note if owner or date was ambiguous/missing"
    }}
  ]
}}

Note text:
\"\"\"
{raw_text}
\"\"\""""


async def _call_gemini(prompt: str, api_key: str) -> Dict[str, Any]:
    model = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
    }
    async with httpx.AsyncClient(timeout=25.0) as client:
        resp = await client.post(url, json=payload)
        resp.raise_for_status()
        data = resp.json()
        text = data["candidates"][0]["content"]["parts"][0]["text"]
        return _extract_json_block(text)


async def _call_openai_compat(prompt: str, api_key: str) -> Dict[str, Any]:
    base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {
        "model": model,
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": "Return only valid JSON matching the requested schema."},
            {"role": "user", "content": prompt},
        ],
    }
    async with httpx.AsyncClient(timeout=25.0) as client:
        resp = await client.post(f"{base_url}/chat/completions", headers=headers, json=payload)
        resp.raise_for_status()
        data = resp.json()
        text = data["choices"][0]["message"]["content"]
        return _extract_json_block(text)


async def analyze_note(
    raw_text: str,
    project_hint: Optional[str] = None,
    ref_date: Optional[date] = None,
) -> Dict[str, Any]:
    ref = ref_date or date.today()
    provider_pref = os.getenv("AI_PROVIDER", "auto").lower().strip()
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()

    prompt = _build_prompt(raw_text, project_hint, ref)
    parsed: Optional[Dict[str, Any]] = None
    provider_used = "Offline Smart Extractor"

    try:
        if provider_pref in {"auto", "gemini"} and gemini_key:
            parsed = await _call_gemini(prompt, gemini_key)
            provider_used = f"Gemini ({os.getenv('GEMINI_MODEL', 'gemini-2.0-flash')})"
        elif provider_pref in {"auto", "openai"} and openai_key:
            parsed = await _call_openai_compat(prompt, openai_key)
            provider_used = f"OpenAI-Compatible ({os.getenv('OPENAI_MODEL', 'gpt-4o-mini')})"
    except Exception:
        # Graceful fallback so the app never breaks on network/quota/JSON issues
        parsed = None

    if not parsed:
        return _offline_analyze(raw_text, project_hint, ref)

    # Normalize & validate LLM output against difficult cases
    normalized_items: List[Dict[str, Any]] = []
    for raw_item in parsed.get("action_items", []):
        title = str(raw_item.get("title", "")).strip()
        if not title:
            continue
        owner = _clean_owner(raw_item.get("owner"))
        raw_due = raw_item.get("raw_due_text") or raw_item.get("due_date")
        due_iso = raw_item.get("due_date")
        if due_iso and not re.match(r"^\d{4}-\d{2}-\d{2}$", str(due_iso)):
            due_iso, raw_due_resolved = resolve_due_date(str(due_iso), ref)
            raw_due = raw_due or raw_due_resolved
        elif not due_iso and raw_due:
            due_iso, raw_due = resolve_due_date(str(raw_due), ref)

        prio = str(raw_item.get("priority", "Medium")).capitalize()
        if prio not in {"High", "Medium", "Low"}:
            prio = _infer_priority(title, due_iso, ref)

        normalized_items.append(
            {
                "title": title,
                "owner": owner,
                "due_date": due_iso,
                "raw_due_text": str(raw_due) if raw_due else "No due date",
                "priority": prio,
                "confidence_note": raw_item.get("confidence_note") or "",
            }
        )

    return {
        "summary": str(parsed.get("summary") or "Note summarized.").strip(),
        "project": (project_hint.strip() if project_hint and project_hint.strip() else str(parsed.get("project") or "General").strip()),
        "action_items": normalized_items,
        "provider_used": provider_used,
    }


async def answer_question(question: str, notes: List[Dict[str, Any]], items: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Answer a natural-language question over stored notes and action items."""
    q_lower = question.lower().strip()
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    provider_pref = os.getenv("AI_PROVIDER", "auto").lower().strip()

    if (provider_pref in {"auto", "gemini"} and gemini_key) or (provider_pref in {"auto", "openai"} and openai_key):
        context_notes = "\n".join(
            f"- [{n['project']}] {n['title']}: {n['summary']}" for n in notes[:15]
        )
        context_items = "\n".join(
            f"- [{i['status']}] ({i['priority']}) {i['title']} | Owner: {i['owner']} | Due: {i['due_date'] or 'None'} | Project: {i['project']}"
            for i in items[:40]
        )
        prompt = (
            f"You are an AI organiser. Answer the user's question concisely using ONLY the stored notes and action items below.\n\n"
            f"Notes:\n{context_notes}\n\nAction Items:\n{context_items}\n\nQuestion: {question}"
        )
        try:
            if provider_pref in {"auto", "gemini"} and gemini_key:
                model = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gemini_key}"
                async with httpx.AsyncClient(timeout=20.0) as client:
                    resp = await client.post(url, json={"contents": [{"parts": [{"text": prompt}]}]})
                    resp.raise_for_status()
                    ans = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                    return {"answer": ans.strip(), "provider_used": f"Gemini ({model})"}
            elif openai_key:
                base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
                model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
                async with httpx.AsyncClient(timeout=20.0) as client:
                    resp = await client.post(
                        f"{base_url}/chat/completions",
                        headers={"Authorization": f"Bearer {openai_key}"},
                        json={"model": model, "messages": [{"role": "user", "content": prompt}]},
                    )
                    resp.raise_for_status()
                    ans = resp.json()["choices"][0]["message"]["content"]
                    return {"answer": ans.strip(), "provider_used": f"OpenAI-Compatible ({model})"}
        except Exception:
            pass

    # Offline keyword + status search fallback
    tokens = [t for t in re.findall(r"[a-z0-9]+", q_lower) if len(t) > 2]
    matched_items = []
    for it in items:
        haystack = f"{it['title']} {it['owner']} {it['project']} {it['status']} {it['priority']} {it.get('due_date') or ''}".lower()
        score = sum(1 for t in tokens if t in haystack)
        if "overdue" in q_lower and it["due_date"] and it["status"] == "Open" and it["due_date"] < date.today().isoformat():
            score += 3
        if "due" in q_lower and it["due_date"] and it["status"] == "Open":
            score += 1
        if "done" in q_lower and it["status"] == "Done":
            score += 2
        if score > 0:
            matched_items.append((score, it))

    matched_items.sort(key=lambda x: (-x[0], x[1].get("due_date") or "9999-12-31"))
    if matched_items:
        top = [x[1] for x in matched_items[:6]]
        lines = [
            f"• [{it['status']}] {it['title']} — Owner: {it['owner']}, Due: {it['due_date'] or 'No due date'} ({it['priority']})"
            for it in top
        ]
        answer = f"Found {len(matched_items)} relevant action item(s):\n" + "\n".join(lines)
    else:
        open_count = sum(1 for i in items if i["status"] == "Open")
        answer = f"No exact keyword matches found across {len(notes)} note(s) and {len(items)} action item(s) ({open_count} currently open)."
    return {"answer": answer, "provider_used": "Offline Smart Search"}
