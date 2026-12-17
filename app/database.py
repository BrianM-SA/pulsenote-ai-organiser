import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

DEFAULT_DB_PATH = os.getenv("DATABASE_PATH", "organiser.db")


def get_db_path() -> str:
    return os.getenv("DATABASE_PATH", DEFAULT_DB_PATH)


@contextmanager
def get_conn():
    conn = sqlite3.connect(get_db_path())
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                project TEXT NOT NULL DEFAULT 'General',
                raw_text TEXT NOT NULL,
                summary TEXT NOT NULL,
                provider_used TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS action_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                note_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                owner TEXT NOT NULL DEFAULT 'Unassigned',
                due_date TEXT,
                raw_due_text TEXT,
                priority TEXT NOT NULL DEFAULT 'Medium',
                status TEXT NOT NULL DEFAULT 'Open',
                project TEXT NOT NULL DEFAULT 'General',
                notes_context TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (note_id) REFERENCES notes(id) ON DELETE CASCADE
            );
            """
        )


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def create_note_with_items(
    title: str,
    project: str,
    raw_text: str,
    summary: str,
    provider_used: str,
    action_items: List[Dict[str, Any]],
) -> Dict[str, Any]:
    now = _now_iso()
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO notes (title, project, raw_text, summary, provider_used, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (title, project, raw_text, summary, provider_used, now),
        )
        note_id = cur.lastrowid

        saved_items = []
        for item in action_items:
            item_cur = conn.execute(
                """
                INSERT INTO action_items
                    (note_id, title, owner, due_date, raw_due_text, priority, status, project, notes_context, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 'Open', ?, ?, ?)
                """,
                (
                    note_id,
                    item["title"],
                    item.get("owner") or "Unassigned",
                    item.get("due_date"),
                    item.get("raw_due_text"),
                    item.get("priority") or "Medium",
                    project,
                    item.get("confidence_note"),
                    now,
                ),
            )
            saved_items.append(
                {
                    "id": item_cur.lastrowid,
                    "note_id": note_id,
                    "title": item["title"],
                    "owner": item.get("owner") or "Unassigned",
                    "due_date": item.get("due_date"),
                    "raw_due_text": item.get("raw_due_text"),
                    "priority": item.get("priority") or "Medium",
                    "status": "Open",
                    "project": project,
                    "notes_context": item.get("confidence_note"),
                    "created_at": now,
                }
            )

    return {
        "id": note_id,
        "title": title,
        "project": project,
        "raw_text": raw_text,
        "summary": summary,
        "provider_used": provider_used,
        "created_at": now,
        "action_items": saved_items,
    }


def list_notes() -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT n.*,
                   (SELECT COUNT(*) FROM action_items a WHERE a.note_id = n.id) AS total_items,
                   (SELECT COUNT(*) FROM action_items a WHERE a.note_id = n.id AND a.status = 'Done') AS done_items
            FROM notes n
            ORDER BY n.id DESC
            """
        ).fetchall()
        return [dict(r) for r in rows]


def list_action_items(
    status: Optional[str] = None,
    project: Optional[str] = None,
    priority: Optional[str] = None,
    search: Optional[str] = None,
) -> List[Dict[str, Any]]:
    query = """
        SELECT a.*, n.title AS note_title
        FROM action_items a
        JOIN notes n ON a.note_id = n.id
        WHERE 1=1
    """
    params: List[Any] = []
    if status and status != "All":
        query += " AND a.status = ?"
        params.append(status)
    if project and project != "All":
        query += " AND a.project = ?"
        params.append(project)
    if priority and priority != "All":
        query += " AND a.priority = ?"
        params.append(priority)
    if search:
        query += " AND (LOWER(a.title) LIKE ? OR LOWER(a.owner) LIKE ? OR LOWER(a.project) LIKE ?)"
        like = f"%{search.lower()}%"
        params.extend([like, like, like])

    query += " ORDER BY CASE WHEN a.status = 'Open' THEN 0 ELSE 1 END, COALESCE(a.due_date, '9999-12-31') ASC, a.id DESC"
    with get_conn() as conn:
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]


def update_action_item(item_id: int, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    allowed = {"title", "owner", "due_date", "priority", "status", "project"}
    fields = {k: v for k, v in updates.items() if k in allowed}
    if not fields:
        return None
    set_clause = ", ".join(f"{k} = ?" for k in fields)
    params = list(fields.values()) + [item_id]
    with get_conn() as conn:
        conn.execute(f"UPDATE action_items SET {set_clause} WHERE id = ?", params)
        row = conn.execute(
            "SELECT a.*, n.title AS note_title FROM action_items a JOIN notes n ON a.note_id = n.id WHERE a.id = ?",
            (item_id,),
        ).fetchone()
        return dict(row) if row else None


def delete_action_item(item_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM action_items WHERE id = ?", (item_id,))
        return cur.rowcount > 0


def delete_note(note_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))
        return cur.rowcount > 0
