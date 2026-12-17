const el = (id) => document.getElementById(id);

let allProjects = new Set();

async function api(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!res.ok) {
    const err = await res.text();
    throw new Error(err || `HTTP ${res.status}`);
  }
  return res.json();
}

async function loadHealth() {
  try {
    const data = await api("/api/health");
    el("provider-badge").textContent = `AI: ${data.active_provider}`;
  } catch {
    el("provider-badge").textContent = "AI: Offline";
  }
}

async function loadSamples() {
  const samples = await api("/api/samples");
  const container = el("sample-buttons");
  container.innerHTML = "";
  samples.forEach((s, idx) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn btn-ghost btn-sm";
    btn.textContent = `Sample ${idx + 1}`;
    btn.title = s.name;
    btn.onclick = () => {
      el("note-title").value = s.name;
      el("note-text").value = s.content;
    };
    container.appendChild(btn);
  });
}

async function loadFocus() {
  const data = await api("/api/focus");
  el("focus-date").textContent = `Reference Date: ${data.date}`;
  el("stat-open").textContent = data.stats.open;
  el("stat-today").textContent = data.stats.due_today;
  el("stat-overdue").textContent = data.stats.overdue;
  el("stat-done").textContent = data.stats.done;

  const list = el("focus-list");
  if (!data.top_focus.length) {
    list.innerHTML = `<p class="muted">All caught up! No open action items.</p>`;
    return;
  }
  list.innerHTML = "";
  data.top_focus.forEach((it) => {
    list.appendChild(renderItemCard(it, true));
  });
}

async function loadItems() {
  const params = new URLSearchParams();
  const status = el("filter-status").value;
  const priority = el("filter-priority").value;
  const project = el("filter-project").value;
  const search = el("filter-search").value.trim();

  if (status) params.set("status", status);
  if (priority) params.set("priority", priority);
  if (project) params.set("project", project);
  if (search) params.set("search", search);

  const items = await api(`/api/action-items?${params.toString()}`);
  const list = el("items-list");
  if (!items.length) {
    list.innerHTML = `<p class="muted">No matching action items.</p>`;
    return;
  }
  list.innerHTML = "";
  items.forEach((it) => list.appendChild(renderItemCard(it, false)));
}

function renderItemCard(it, compact = false) {
  const card = document.createElement("div");
  card.className = `item-card ${it.status === "Done" ? "done" : ""}`;

  const left = document.createElement("div");
  left.className = "item-left";

  const cb = document.createElement("input");
  cb.type = "checkbox";
  cb.checked = it.status === "Done";
  cb.onchange = async () => {
    await api(`/api/action-items/${it.id}`, {
      method: "PATCH",
      body: JSON.stringify({ status: cb.checked ? "Done" : "Open" }),
    });
    await refreshAll();
  };

  const info = document.createElement("div");
  const title = document.createElement("div");
  title.className = "item-title";
  title.textContent = it.title;

  const meta = document.createElement("div");
  meta.className = "item-meta";

  const prioBadge = document.createElement("span");
  prioBadge.className = `badge badge-${it.priority.toLowerCase()}`;
  prioBadge.textContent = it.priority;

  const projBadge = document.createElement("span");
  projBadge.className = "badge badge-project";
  projBadge.textContent = it.project;

  const ownerSpan = document.createElement("span");
  ownerSpan.textContent = `Owner: ${it.owner}`;

  const dueSpan = document.createElement("span");
  if (it.due_date) {
    dueSpan.textContent = `Due: ${it.due_date}${it.is_overdue ? " (OVERDUE)" : it.is_due_today ? " (TODAY)" : ""}`;
    if (it.is_overdue) dueSpan.style.color = "#fca5a5";
  } else {
    dueSpan.textContent = "Due: None";
  }

  meta.append(prioBadge, projBadge, ownerSpan, dueSpan);
  info.append(title, meta);
  left.append(cb, info);
  card.appendChild(left);

  if (!compact) {
    const actions = document.createElement("div");
    actions.className = "item-actions";

    const sel = document.createElement("select");
    ["High", "Medium", "Low"].forEach((p) => {
      const opt = document.createElement("option");
      opt.value = p;
      opt.textContent = p;
      if (it.priority === p) opt.selected = true;
      sel.appendChild(opt);
    });
    sel.onchange = async () => {
      await api(`/api/action-items/${it.id}`, {
        method: "PATCH",
        body: JSON.stringify({ priority: sel.value }),
      });
      await refreshAll();
    };

    const delBtn = document.createElement("button");
    delBtn.className = "btn btn-sm btn-danger-ghost";
    delBtn.textContent = "Delete";
    delBtn.onclick = async () => {
      await api(`/api/action-items/${it.id}`, { method: "DELETE" });
      await refreshAll();
    };

    actions.append(sel, delBtn);
    card.appendChild(actions);
  }
  return card;
}

async function loadNotes() {
  const notes = await api("/api/notes");
  el("notes-count").textContent = `${notes.length} note(s)`;
  allProjects = new Set(notes.map((n) => n.project));

  const projSelect = el("filter-project");
  const current = projSelect.value;
  projSelect.innerHTML = `<option value="All">All Projects</option>`;
  [...allProjects].sort().forEach((p) => {
    const opt = document.createElement("option");
    opt.value = p;
    opt.textContent = p;
    if (p === current) opt.selected = true;
    projSelect.appendChild(opt);
  });

  const list = el("notes-list");
  if (!notes.length) {
    list.innerHTML = `<p class="muted">No saved notes yet.</p>`;
    return;
  }
  list.innerHTML = "";
  notes.forEach((n) => {
    const div = document.createElement("div");
    div.className = "note-card";
    div.innerHTML = `
      <div class="note-card-top">
        <strong>${escapeHtml(n.title)}</strong>
        <div>
          <span class="badge badge-project">${escapeHtml(n.project)}</span>
          <span class="badge badge-muted">${n.done_items}/${n.total_items} done</span>
          <button class="btn btn-sm btn-danger-ghost" data-del="${n.id}">Delete</button>
        </div>
      </div>
      <p class="note-summary">${escapeHtml(n.summary)}</p>
    `;
    div.querySelector(`[data-del="${n.id}"]`).onclick = async () => {
      await api(`/api/notes/${n.id}`, { method: "DELETE" });
      await refreshAll();
    };
    list.appendChild(div);
  });
}

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

el("note-form").onsubmit = async (e) => {
  e.preventDefault();
  const btn = el("analyze-btn");
  btn.disabled = true;
  btn.textContent = "Analyzing...";
  try {
    const res = await api("/api/notes/analyze", {
      method: "POST",
      body: JSON.stringify({
        title: el("note-title").value,
        project: el("note-project").value,
        raw_text: el("note-text").value,
      }),
    });
    el("latest-result").classList.remove("hidden");
    el("res-project").textContent = res.project;
    el("res-provider").textContent = res.provider_used;
    el("res-summary").textContent = res.summary;
    const ul = el("res-items");
    ul.innerHTML = "";
    res.action_items.forEach((it) => {
      const li = document.createElement("li");
      li.textContent = `${it.title} — [${it.owner} | ${it.due_date || "No due date"} | ${it.priority}]`;
      ul.appendChild(li);
    });
    await refreshAll();
  } catch (err) {
    alert("Failed to analyze note: " + err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "Extract Summary & Action Items";
  }
};

el("clear-btn").onclick = () => {
  el("note-title").value = "";
  el("note-project").value = "";
  el("note-text").value = "";
};

el("ask-form").onsubmit = async (e) => {
  e.preventDefault();
  const q = el("ask-input").value.trim();
  if (!q) return;
  const box = el("ask-answer");
  box.classList.remove("hidden");
  box.textContent = "Thinking...";
  try {
    const res = await api("/api/ask", {
      method: "POST",
      body: JSON.stringify({ question: q }),
    });
    box.textContent = `${res.answer}\n\n— Answered via ${res.provider_used}`;
  } catch (err) {
    box.textContent = "Error: " + err.message;
  }
};

["filter-status", "filter-priority", "filter-project"].forEach((id) => {
  el(id).onchange = loadItems;
});
el("filter-search").oninput = loadItems;

async function refreshAll() {
  await Promise.all([loadFocus(), loadNotes(), loadItems()]);
}

(async function init() {
  await loadHealth();
  await loadSamples();
  await refreshAll();
})();
