/* SmartAlexa prototype UI – plain JavaScript, no build step. */

const state = {
  tab: "projects",
  projects: [],
  cars: [],
  currentId: null,      // the backing project id (also used by cars)
  currentCarId: null,
  project: null,
  nodes: [],
  systems: [],
  collapsed: new Set(),
  attachTo: null,
};

const $ = (id) => document.getElementById(id);

async function readResponse(response) {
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

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  return readResponse(response);
}

async function apiUpload(path, formData) {
  const response = await fetch(path, { method: "POST", body: formData });
  return readResponse(response);
}

async function loadMode() {
  const health = await api("/api/health");
  const badge = $("mode-badge");
  badge.textContent = health.mock ? "MOCK-läge" : `Gemini: ${health.model}`;
  badge.classList.toggle("mock", Boolean(health.mock));
}

// ---------- main tabs and sidebar ----------

async function switchTab(tab) {
  state.tab = tab;
  state.currentId = null;
  state.currentCarId = null;
  clearProject();

  document.querySelector(".app").classList.toggle("cars-mode", tab === "cars");
  $("tab-projects").classList.toggle("active", tab === "projects");
  $("tab-cars").classList.toggle("active", tab === "cars");
  $("tab-projects").setAttribute("aria-selected", String(tab === "projects"));
  $("tab-cars").setAttribute("aria-selected", String(tab === "cars"));
  $("new-project-form").hidden = tab !== "projects";
  $("new-car-form").hidden = tab !== "cars";
  $("project-list").hidden = tab !== "projects";
  $("car-list").hidden = tab !== "cars";
  $("delete-project").hidden = true;
  $("delete-car").hidden = true;

  await loadEntities();
}

async function loadEntities() {
  if (state.tab === "cars") return loadCars();
  return loadProjects();
}

async function loadProjects() {
  const data = await api("/api/projects");
  state.projects = data.projects;
  renderSidebar();

  const stillExists = state.projects.some((p) => p.id === state.currentId);
  if (stillExists) {
    await selectEntity(state.currentId);
  } else if (state.projects.length) {
    await selectEntity(state.projects[0].id);
  } else {
    clearProject();
  }
}

async function loadCars() {
  const data = await api("/api/cars");
  state.cars = data.cars;
  renderSidebar();

  const stillExists = state.cars.some((c) => c.project_id === state.currentId);
  if (stillExists) {
    await selectEntity(state.currentId);
  } else if (state.cars.length) {
    await selectEntity(state.cars[0].project_id);
  } else {
    clearProject();
  }
}

function renderSidebar() {
  const isCar = state.tab === "cars";
  const list = $(isCar ? "car-list" : "project-list");
  const items = isCar ? state.cars : state.projects;
  list.innerHTML = "";

  if (!items.length) {
    const li = document.createElement("li");
    li.className = "empty";
    li.textContent = isCar
      ? "Inga bilar ännu – skapa en ovan."
      : "Inga projekt ännu – skapa ett ovan.";
    list.appendChild(li);
    return;
  }

  for (const item of items) {
    const backingId = isCar ? item.project_id : item.id;
    const li = document.createElement("li");
    if (backingId === state.currentId) li.classList.add("active");

    const button = document.createElement("button");
    button.type = "button";
    const name = document.createElement("strong");
    name.textContent = item.name;
    const meta = document.createElement("span");
    const bits = [];
    if (isCar && item.registration) bits.push(item.registration);
    if (isCar && item.model_year) bits.push(String(item.model_year));
    bits.push(
      item.node_count
        ? `${item.node_count} reparationer`
        : "Inga reparationer"
    );
    bits.push(
      item.message_count ? `${item.message_count} meddelanden` : "Tomt samtal"
    );
    meta.textContent = bits.join(" • ");
    button.append(name, meta);
    button.addEventListener("click", () => selectEntity(backingId));

    li.appendChild(button);
    list.appendChild(li);
  }
}

async function selectEntity(id) {
  state.currentId = id;
  state.currentCarId = state.tab === "cars"
    ? state.cars.find((car) => car.project_id === id)?.id ?? null
    : null;

  const url = state.currentCarId
    ? `/api/cars/${state.currentCarId}`
    : `/api/projects/${id}`;
  const [project, tree] = await Promise.all([
    api(url),
    api(`/api/projects/${id}/nodes`),
  ]);
  state.project = project;
  state.nodes = tree.nodes;
  state.systems = tree.systems || [];
  loadCollapsed();
  renderSidebar();
  renderProject();
}

// ---------- project / car detail ----------

function renderProject() {
  const project = state.project;
  if (!project) return clearProject();

  const car = project.car;
  const details = car
    ? [car.registration, car.model_year].filter(Boolean).join(" • ")
    : "";
  $("project-title").textContent = details ? `${project.name} (${details})` : project.name;
  $("chat-panel").hidden = false;
  $("notes-panel").hidden = false;
  $("tree-panel").hidden = false;
  $("delete-project").hidden = state.tab !== "projects";
  $("delete-car").hidden = state.tab !== "cars";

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
    if (message.structured && !message.committed_node_id) {
      const save = makeButton(
        "Spara som reparation",
        () => commitStructured(message.id)
      );
      save.classList.add("structured-save");
      div.appendChild(save);
    }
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

  $("stats-panel").hidden = false;
  renderStats();
  renderTree();
  renderSystemOptions();
}

function clearProject() {
  state.currentId = null;
  state.currentCarId = null;
  state.project = null;
  state.nodes = [];
  $("project-title").textContent = state.tab === "cars"
    ? "Välj eller skapa en bil"
    : "Välj eller skapa ett projekt";
  $("chat-panel").hidden = true;
  $("notes-panel").hidden = true;
  $("stats-panel").hidden = true;
  $("search-panel").hidden = true;
  $("tree-panel").hidden = true;
  $("delete-project").hidden = true;
  $("delete-car").hidden = true;
  resetNodeForm();
  resetAttachmentForm();
  renderSidebar();
}

// ---------- stats, search and AI commits ----------

async function renderStats() {
  if (!state.currentId) return;
  try {
    const data = await api(`/api/projects/${state.currentId}/stats`);
    const bits = [
      `${data.repair_count} reparationer`,
      `Totalt ${data.total_cost_sek} kr`,
    ];
    if (data.last_performed_at) bits.push(`Senast ${data.last_performed_at}`);
    if (data.max_km) bits.push(`${data.max_km} km`);
    $("stats-summary").textContent = bits.join(" • ");

    const bars = $("stats-bars");
    bars.innerHTML = "";
    const largest = Math.max(1, ...data.systems.map((item) => item.cost_sek));
    for (const item of data.systems) {
      const row = document.createElement("div");
      row.className = "stat-row";
      const label = document.createElement("span");
      label.textContent = item.name;
      const track = document.createElement("div");
      track.className = "stat-track";
      const fill = document.createElement("div");
      fill.className = "stat-fill";
      fill.style.width = `${Math.max(4, (item.cost_sek / largest) * 100)}%`;
      fill.style.background = item.color;
      track.appendChild(fill);
      const value = document.createElement("span");
      value.textContent = `${item.cost_sek} kr`;
      row.append(label, track, value);
      bars.appendChild(row);
    }
  } catch (error) {
    $("stats-summary").textContent = error.message;
  }
}

function renderSearchResults(data) {
  const box = $("search-results");
  box.innerHTML = "";
  $("search-panel").hidden = false;
  let total = 0;
  const group = (title, items, describe) => {
    if (!items.length) return;
    const heading = document.createElement("h4");
    heading.textContent = title;
    const list = document.createElement("ul");
    list.className = "notes";
    for (const item of items) {
      const li = document.createElement("li");
      li.textContent = describe(item);
      list.appendChild(li);
    }
    box.append(heading, list);
    total += items.length;
  };
  group("Projekt & bilar", data.projects, (item) => item.name);
  group("Anteckningar", data.notes, (item) => item.text);
  group("Reparationer", data.nodes, (item) => item.title);
  group("Chatt", data.messages, (item) => item.content);
  if (!total) {
    const hint = document.createElement("p");
    hint.className = "hint";
    hint.textContent = "Inga träffar.";
    box.appendChild(hint);
  }
}

async function commitStructured(messageId) {
  if (!state.currentId) return;
  try {
    await api("/api/chat/commit", {
      method: "POST",
      body: JSON.stringify({ project_id: state.currentId, message_id: messageId }),
    });
    await selectEntity(state.currentId);
  } catch (error) {
    alert(error.message);
  }
}

// ---------- repair tree ----------

function makeButton(text, handler, danger = false) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = text;
  if (danger) button.classList.add("danger", "small");
  else button.classList.add("small");
  button.addEventListener("click", handler);
  return button;
}

function collapsedStorageKey() {
  return `smartalexa-tree-collapsed:${state.currentId}`;
}

function loadCollapsed() {
  try {
    state.collapsed = new Set(
      JSON.parse(localStorage.getItem(collapsedStorageKey()) || "[]")
    );
  } catch (error) {
    state.collapsed = new Set();
  }
}

function saveCollapsed() {
  localStorage.setItem(collapsedStorageKey(), JSON.stringify([...state.collapsed]));
}

function renderSystemOptions(selectedId) {
  const select = $("node-system");
  const previous = selectedId ?? select.value;
  select.innerHTML = "";
  for (const system of state.systems) {
    const option = document.createElement("option");
    option.value = String(system.id);
    option.textContent = system.name;
    select.appendChild(option);
  }
  if (previous && [...select.options].some((option) => option.value === String(previous))) {
    select.value = String(previous);
  }
}

function renderTree() {
  const list = $("tree-list");
  list.innerHTML = "";
  if (!state.nodes.length) {
    const li = document.createElement("li");
    li.className = "empty";
    li.textContent = "Inga reparationer ännu – lägg till den första posten nedan.";
    list.appendChild(li);
    return;
  }

  const systemIds = new Set(state.systems.map((system) => system.id));
  const groups = state.systems.map((system) => ({
    key: `s:${system.id}`,
    name: system.name,
    color: system.color,
    nodes: state.nodes.filter((node) => node.system_id === system.id),
  }));
  groups.push({
    key: "u",
    name: "Övrigt",
    color: "#687386",
    nodes: state.nodes.filter(
      (node) => node.system_id === null || !systemIds.has(node.system_id)
    ),
  });

  for (const group of groups) {
    if (!group.nodes.length) continue;

    const groupItem = document.createElement("li");
    groupItem.className = "system-branch";
    groupItem.style.setProperty("--system-color", group.color);

    const header = document.createElement("button");
    header.type = "button";
    header.className = "system-head";
    const dot = document.createElement("span");
    dot.className = "system-dot";
    const name = document.createElement("strong");
    name.textContent = group.name;
    const count = document.createElement("span");
    count.className = "node-meta";
    count.textContent = `${group.nodes.length} reparationer`;
    header.append(dot, name, count);

    const branch = document.createElement("ul");
    branch.className = "tree system-children";
    const isCollapsed = state.collapsed.has(group.key);
    if (isCollapsed) {
      branch.hidden = true;
      header.classList.add("collapsed");
    }
    header.setAttribute("aria-expanded", String(!isCollapsed));
    header.addEventListener("click", () => {
      const collapsed = !branch.hidden;
      branch.hidden = collapsed;
      header.classList.toggle("collapsed", collapsed);
      header.setAttribute("aria-expanded", String(!collapsed));
      if (collapsed) state.collapsed.add(group.key);
      else state.collapsed.delete(group.key);
      saveCollapsed();
    });
    groupItem.appendChild(header);

    const system = state.systems.find((item) => `s:${item.id}` === group.key);
    if (system) {
      const tools = document.createElement("div");
      tools.className = "system-tools";
      const rename = makeButton("Byt namn", async () => {
        const next = prompt("Nytt namn på systemet:", system.name);
        if (!next || !next.trim()) return;
        try {
          await api(`/api/systems/${system.id}`, {
            method: "POST",
            body: JSON.stringify({ name: next.trim() }),
          });
          await reloadTree();
        } catch (error) {
          alert(error.message);
        }
      });
      const color = document.createElement("input");
      color.type = "color";
      color.value = system.color;
      color.title = "Byt färg";
      color.className = "system-color-input";
      color.addEventListener("change", async () => {
        try {
          await api(`/api/systems/${system.id}`, {
            method: "POST",
            body: JSON.stringify({ color: color.value }),
          });
          await reloadTree();
        } catch (error) {
          alert(error.message);
        }
      });
      tools.append(
        rename,
        color,
        makeButton("Ta bort system", async () => {
          if (!confirm(`Ta bort systemet "${system.name}"? Reparationerna flyttas till Övrigt.`)) return;
          try {
            await api(`/api/systems/${system.id}`, { method: "DELETE" });
            await reloadTree();
          } catch (error) {
            alert(error.message);
          }
        }, true)
      );
      groupItem.appendChild(tools);
    }

    groupItem.appendChild(branch);

    const byId = new Map(group.nodes.map((node) => [node.id, node]));
    const children = new Map();
    for (const node of group.nodes) {
      const parentId =
        node.parent_id && byId.has(node.parent_id) ? node.parent_id : null;
      if (!children.has(parentId)) children.set(parentId, []);
      children.get(parentId).push(node);
    }

    const renderNode = (node) => {
      const li = document.createElement("li");
      li.className = `tree-node${node.deleted_at ? " deleted" : ""}`;

      const card = document.createElement("div");
      card.className = "node-card";

      const head = document.createElement("div");
      head.className = "node-head";
      const title = document.createElement("strong");
      title.textContent = node.deleted_at
        ? `${node.title} (raderad)`
        : node.title;
      const meta = document.createElement("span");
      meta.className = "node-meta";
      const bits = [];
      if (node.performed_at) bits.push(node.performed_at);
      if (node.category) bits.push(node.category);
      if (node.mileage_km !== null) bits.push(`${node.mileage_km} km`);
      if (node.cost_sek !== null) bits.push(`${node.cost_sek} kr`);
      meta.textContent = bits.join(" • ");
      head.append(title, meta);
      card.appendChild(head);

      const description = document.createElement("p");
      description.className = "node-description";
      description.textContent = node.description;
      card.appendChild(description);

      if (node.attachments.length) {
        const files = document.createElement("div");
        files.className = "attachments";
        for (const attachment of node.attachments) {
          const wrap = document.createElement("span");
          wrap.className = "attachment";
          const link = document.createElement("a");
          link.href = attachment.url;
          link.target = "_blank";
          link.rel = "noopener";
          if (attachment.content_type.startsWith("image/")) {
            const image = document.createElement("img");
            image.src = attachment.url;
            image.alt = attachment.filename;
            image.loading = "lazy";
            link.appendChild(image);
          } else {
            link.textContent = `📄 ${attachment.filename}`;
          }
          wrap.appendChild(link);
          wrap.appendChild(
            makeButton("×", () => removeAttachment(attachment.id))
          );
          files.appendChild(wrap);
        }
        card.appendChild(files);
      }

      const actions = document.createElement("div");
      actions.className = "node-actions";
      if (node.deleted_at) {
        actions.append(
          makeButton("Ångra radering", () => restoreDeletedNode(node.id))
        );
      } else {
        actions.append(
          makeButton("Svara", () => startReply(node.id)),
          makeButton("Redigera", () => startEditNode(node.id)),
          makeButton("Bifoga fil", () => startAttachment(node.id)),
          makeButton("Ta bort", () => removeNode(node.id), true)
        );
      }
      card.appendChild(actions);

      li.appendChild(card);

      const kids = children.get(node.id) || [];
      if (kids.length) {
        const childList = document.createElement("ul");
        childList.className = "tree-children";
        for (const kid of kids) childList.appendChild(renderNode(kid));
        li.appendChild(childList);
      }
      return li;
    };

    for (const root of children.get(null) || []) {
      branch.appendChild(renderNode(root));
    }
    list.appendChild(groupItem);
  }
}

async function reloadTree(selectedSystemId) {
  if (!state.currentId) return;
  const data = await api(`/api/projects/${state.currentId}/nodes`);
  state.nodes = data.nodes;
  state.systems = data.systems || [];
  loadCollapsed();
  renderTree();
  renderSystemOptions(selectedSystemId || undefined);
  renderStats();
}

function resetNodeForm() {
  $("node-form").reset();
  $("node-parent-id").value = "";
  $("node-edit-id").value = "";
  $("node-parent-label").hidden = true;
  $("node-cancel-reply").hidden = true;
  $("node-cancel-edit").hidden = true;
  $("node-submit").textContent = "Spara reparation";
  $("new-system-form").hidden = true;
}

function startEditNode(nodeId) {
  const node = state.nodes.find((item) => item.id === nodeId);
  if (!node) return;
  $("node-edit-id").value = String(nodeId);
  $("node-title").value = node.title;
  $("node-description").value = node.description;
  $("node-performed-at").value = node.performed_at || "";
  $("node-mileage").value = node.mileage_km ?? "";
  $("node-cost").value = node.cost_sek ?? "";
  $("node-parent-id").value = node.parent_id ?? "";
  renderSystemOptions(node.system_id);
  $("node-submit").textContent = "Uppdatera reparation";
  $("node-cancel-edit").hidden = false;
  $("node-form").scrollIntoView({ behavior: "smooth", block: "nearest" });
}

async function restoreDeletedNode(nodeId) {
  try {
    await api(`/api/nodes/${nodeId}/restore`, { method: "POST" });
    await reloadTree();
  } catch (error) {
    alert(error.message);
  }
}

function startReply(nodeId) {
  const node = state.nodes.find((item) => item.id === nodeId);
  $("node-parent-id").value = String(nodeId);
  $("node-parent-label").textContent = `Svar på: ${node ? node.title : nodeId}`;
  $("node-parent-label").hidden = false;
  $("node-cancel-reply").hidden = false;
  $("node-title").focus();
  $("node-form").scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function resetAttachmentForm() {
  $("attachment-form").hidden = true;
  $("attachment-file").value = "";
  state.attachTo = null;
}

function startAttachment(nodeId) {
  const node = state.nodes.find((item) => item.id === nodeId);
  state.attachTo = nodeId;
  $("attachment-target").textContent = `Bifogas: ${node ? node.title : nodeId}`;
  $("attachment-form").hidden = false;
  $("attachment-form").scrollIntoView({ behavior: "smooth", block: "nearest" });
}

async function removeNode(nodeId) {
  if (!confirm("Ta bort den här reparationen? Posten markeras som raderad men historiken finns kvar.")) return;
  try {
    await api(`/api/nodes/${nodeId}`, { method: "DELETE" });
    if (state.attachTo === nodeId) resetAttachmentForm();
    await reloadTree();
  } catch (error) {
    alert(error.message);
  }
}

async function removeAttachment(attachmentId) {
  if (!confirm("Ta bort bilagan?")) return;
  try {
    await api(`/api/attachments/${attachmentId}`, { method: "DELETE" });
    await reloadTree();
  } catch (error) {
    alert(error.message);
  }
}

// ---------- events ----------

$("tab-projects").addEventListener("click", () => switchTab("projects"));
$("tab-cars").addEventListener("click", () => switchTab("cars"));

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
    await selectEntity(project.id);
  } catch (error) {
    alert(error.message);
  }
});

$("new-car-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const name = $("new-car-name").value.trim();
  if (!name) return;
  try {
    const car = await api("/api/cars", {
      method: "POST",
      body: JSON.stringify({
        name,
        registration: $("new-car-reg").value.trim(),
        model_year: $("new-car-year").value.trim(),
      }),
    });
    $("new-car-name").value = "";
    $("new-car-reg").value = "";
    $("new-car-year").value = "";
    await loadCars();
    await selectEntity(car.project_id);
  } catch (error) {
    alert(error.message);
  }
});

$("delete-project").addEventListener("click", async () => {
  if (!state.currentId || !state.project) return;
  if (!confirm(`Ta bort "${state.project.name}" och allt dess innehåll?`)) return;
  try {
    await api(`/api/projects/${state.currentId}`, { method: "DELETE" });
    await loadProjects();
  } catch (error) {
    alert(error.message);
  }
});

$("delete-car").addEventListener("click", async () => {
  if (!state.currentCarId || !state.project) return;
  if (!confirm(`Ta bort "${state.project.name}", dess träd och chatt?`)) return;
  try {
    await api(`/api/cars/${state.currentCarId}`, { method: "DELETE" });
    await loadCars();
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
    const result = await api("/api/chat", {
      method: "POST",
      body: JSON.stringify({ project_id: state.currentId, message }),
    });
    if (window.speechSynthesis && result.reply) {
      const spoken = new SpeechSynthesisUtterance(result.reply);
      spoken.lang = "sv-SE";
      speechSynthesis.speak(spoken);
    }
    await selectEntity(state.currentId);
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
    await selectEntity(state.currentId);
  } catch (error) {
    alert(error.message);
  }
});

$("node-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!state.currentId) return;
  const systemId = $("node-system").value || null;
  const editId = $("node-edit-id").value;
  const payload = {
    title: $("node-title").value,
    description: $("node-description").value,
    system_id: systemId,
    performed_at: $("node-performed-at").value,
    mileage_km: $("node-mileage").value,
    cost_sek: $("node-cost").value,
    parent_id: $("node-parent-id").value || null,
  };
  try {
    if (editId) {
      await api(`/api/nodes/${editId}`, {
        method: "PUT",
        body: JSON.stringify(payload),
      });
    } else {
      await api(`/api/projects/${state.currentId}/nodes`, {
        method: "POST",
        body: JSON.stringify(payload),
      });
    }
    resetNodeForm();
    await reloadTree(systemId);
  } catch (error) {
    alert(error.message);
  }
});

$("node-cancel-reply").addEventListener("click", resetNodeForm);
$("attachment-cancel").addEventListener("click", resetAttachmentForm);

$("toggle-new-system").addEventListener("click", () => {
  const form = $("new-system-form");
  form.hidden = !form.hidden;
  if (!form.hidden) $("new-system-name").focus();
});

$("add-system").addEventListener("click", async () => {
  if (!state.currentId) return;
  const name = $("new-system-name").value.trim();
  if (!name) return;
  try {
    const system = await api(`/api/projects/${state.currentId}/systems`, {
      method: "POST",
      body: JSON.stringify({ name, color: $("new-system-color").value }),
    });
    $("new-system-name").value = "";
    $("new-system-form").hidden = true;
    await reloadTree(system.id);
  } catch (error) {
    alert(error.message);
  }
});

$("attachment-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!state.attachTo) return;
  const input = $("attachment-file");
  if (!input.files.length) return;
  const formData = new FormData();
  formData.append("file", input.files[0]);
  try {
    await apiUpload(`/api/nodes/${state.attachTo}/attachments`, formData);
    resetAttachmentForm();
    await reloadTree();
  } catch (error) {
    alert(error.message);
  }
});

$("node-cancel-edit").addEventListener("click", resetNodeForm);

$("search-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const query = $("search-input").value.trim();
  if (!query) return;
  try {
    const data = await api(`/api/search?q=${encodeURIComponent(query)}`);
    renderSearchResults(data);
  } catch (error) {
    alert(error.message);
  }
});

$("alexa-run").addEventListener("click", async () => {
  const utterance = $("alexa-input").value.trim();
  if (!utterance) return;
  const output = $("alexa-output");
  output.textContent = "Kör...";
  try {
    const result = await api("/api/alexa-simulate", {
      method: "POST",
      body: JSON.stringify({ utterance, project_id: state.currentId }),
    });
    output.textContent = `SmartAlexa: ${result.speech}`;
    if (window.speechSynthesis && result.speech) {
      const spoken = new SpeechSynthesisUtterance(result.speech);
      spoken.lang = "sv-SE";
      speechSynthesis.speak(spoken);
    }
  } catch (error) {
    output.textContent = error.message;
  }
});

$("voice-mic").addEventListener("click", () => {
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Recognition) {
    alert("Talenigenkänning stöds inte i den här webbläsaren.");
    return;
  }
  const recognition = new Recognition();
  recognition.lang = "sv-SE";
  recognition.interimResults = false;
  recognition.onresult = (event) => {
    $("chat-input").value = event.results[0][0].transcript;
    $("chat-form").requestSubmit();
  };
  recognition.onerror = (event) => alert(`Mikrofonfel: ${event.error}`);
  recognition.start();
});

$("backup-button").addEventListener("click", async () => {
  const status = $("backup-status");
  const button = $("backup-button");
  button.disabled = true;
  status.textContent = "Skapar backup...";
  try {
    const result = await api("/api/backup", { method: "POST" });
    status.textContent = `Sparad: ${result.file}`;
  } catch (error) {
    status.textContent = `Misslyckades: ${error.message}`;
  } finally {
    button.disabled = false;
  }
});

(async () => {
  try {
    await loadMode();
  } catch (error) {
    $("mode-badge").textContent = "Servern svarar inte";
  }
  try {
    await loadEntities();
  } catch (error) {
    alert(`Kunde inte ladda data: ${error.message}`);
  }
})();
