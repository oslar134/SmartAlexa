/* SmartAlexa prototype UI – plain JavaScript, no build step. */

const state = { projects: [], currentId: null, project: null };

const $ = (id) => document.getElementById(id);

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  let data;
  try {
    data = await response.json();
  } catch (error) {
    data = {};
  }
  if (!response.ok) {
    throw new Error(data.error || `HTTP ${response.status}`);
  }
  return data;
}

async function loadMode() {
  const health = await api("/api/health");
  const badge = $("mode-badge");
  badge.textContent = health.mock ? "MOCK-läge" : `Gemini: ${health.model}`;
  badge.classList.toggle("mock", Boolean(health.mock));
}

async function loadProjects() {
  const data = await api("/api/projects");
  state.projects = data.projects;
  renderProjects();

  const stillExists = state.projects.some((p) => p.id === state.currentId);
  if (stillExists) {
    await selectProject(state.currentId);
  } else if (state.projects.length) {
    await selectProject(state.projects[0].id);
  } else {
    clearProject();
  }
}

function renderProjects() {
  const list = $("project-list");
  list.innerHTML = "";

  if (!state.projects.length) {
    const li = document.createElement("li");
    li.className = "empty";
    li.textContent = "Inga projekt ännu – skapa ett ovan.";
    list.appendChild(li);
    return;
  }

  for (const project of state.projects) {
    const li = document.createElement("li");
    if (project.id === state.currentId) li.classList.add("active");

    const button = document.createElement("button");
    button.type = "button";
    const name = document.createElement("strong");
    name.textContent = project.name;
    const meta = document.createElement("span");
    meta.textContent = project.message_count
      ? `${project.message_count} meddelanden`
      : "Tomt samtal";
    button.append(name, meta);
    button.addEventListener("click", () => selectProject(project.id));

    li.appendChild(button);
    list.appendChild(li);
  }
}

async function selectProject(id) {
  state.currentId = id;
  state.project = await api(`/api/projects/${id}`);
  renderProjects();
  renderProject();
}

function renderProject() {
  const project = state.project;
  if (!project) return clearProject();

  $("project-title").textContent = project.name;
  $("chat-panel").hidden = false;
  $("notes-panel").hidden = false;
  $("delete-project").hidden = false;

  const messages = $("messages");
  messages.innerHTML = "";
  if (!project.messages.length) {
    const empty = document.createElement("div");
    empty.className = "empty-message";
    empty.textContent = "Säg hej till SmartAlexa...";
    messages.appendChild(empty);
  }
  for (const message of project.messages) {
    const div = document.createElement("div");
    div.className = `message ${message.role}`;
    const label = document.createElement("div");
    label.className = "label";
    label.textContent = message.role === "user" ? "Du" : "SmartAlexa";
    const body = document.createElement("div");
    body.className = "body";
    body.textContent = message.content;
    div.append(label, body);
    messages.appendChild(div);
  }
  messages.scrollTop = messages.scrollHeight;

  const notes = $("notes-list");
  notes.innerHTML = "";
  if (!project.notes.length) {
    const li = document.createElement("li");
    li.className = "empty";
    li.textContent = "Inga anteckningar sparade.";
    notes.appendChild(li);
  } else {
    for (const note of project.notes) {
      const li = document.createElement("li");
      li.textContent = note.text;
      notes.appendChild(li);
    }
  }
}

function clearProject() {
  state.currentId = null;
  state.project = null;
  $("project-title").textContent = "Välj eller skapa ett projekt";
  $("chat-panel").hidden = true;
  $("notes-panel").hidden = true;
  $("delete-project").hidden = true;
}

$("new-project-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const input = $("new-project-name");
  const name = input.value.trim();
  if (!name) return;
  try {
    const project = await api("/api/projects", {
      method: "POST",
      body: JSON.stringify({ name }),
    });
    input.value = "";
    await loadProjects();
    await selectProject(project.id);
  } catch (error) {
    alert(error.message);
  }
});

$("delete-project").addEventListener("click", async () => {
  if (!state.currentId || !state.project) return;
  if (!confirm(`Ta bort "${state.project.name}" och allt dess innehåll?`)) return;
  try {
    await api(`/api/projects/${state.currentId}`, { method: "DELETE" });
    state.currentId = null;
    await loadProjects();
  } catch (error) {
    alert(error.message);
  }
});

$("chat-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const input = $("chat-input");
  const message = input.value.trim();
  if (!message || !state.currentId) return;

  input.value = "";
  const button = $("chat-form").querySelector("button");
  button.disabled = true;
  try {
    await api("/api/chat", {
      method: "POST",
      body: JSON.stringify({ project_id: state.currentId, message }),
    });
    await selectProject(state.currentId);
  } catch (error) {
    alert(error.message);
  } finally {
    button.disabled = false;
    input.focus();
  }
});

$("chat-input").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    $("chat-form").requestSubmit();
  }
});

$("note-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const input = $("note-input");
  const text = input.value.trim();
  if (!text || !state.currentId) return;
  try {
    await api(`/api/projects/${state.currentId}/notes`, {
      method: "POST",
      body: JSON.stringify({ text }),
    });
    input.value = "";
    await selectProject(state.currentId);
  } catch (error) {
    alert(error.message);
  }
});

(async () => {
  try {
    await loadMode();
  } catch (error) {
    $("mode-badge").textContent = "Servern svarar inte";
  }
  try {
    await loadProjects();
  } catch (error) {
    alert(`Kunde inte ladda projekt: ${error.message}`);
  }
})();
