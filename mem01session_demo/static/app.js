"use strict";

const state = {
  configuration: null,
  chats: [],
  selectedSessionId: null,
  busy: false,
  observationsBySession: {},
  refreshGeneration: 0,
};

let pendingDeletion = null;

const $ = (selector) => document.querySelector(selector);

async function request(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(
      data?.error?.message ||
        `Server request failed (${response.status}). Check Settings and retry.`,
    );
  }
  if (!data) throw new Error("Server request failed. Check Settings and retry.");
  return data;
}

function selected() {
  return state.chats.find((chat) => chat.session_id === state.selectedSessionId);
}

function currentObservation() {
  return state.observationsBySession[state.selectedSessionId] || null;
}

function syncControls() {
  const ready = Boolean(state.configuration?.ready);
  const hasSession = Boolean(selected());
  $("#new-session").disabled = !ready || state.busy;
  $("#message-input").disabled = !ready || state.busy || !hasSession;
  $("#send").disabled = !ready || state.busy || !hasSession;
  const suggestions = $("#suggestions");
  const suggestionReady = ready && !state.busy && hasSession && !suggestions.hidden;
  suggestions
    .querySelectorAll("button")
    .forEach((button) => (button.disabled = !suggestionReady));
  document
    .querySelectorAll(".chat-delete")
    .forEach((button) => (button.disabled = state.busy));
  $("#clear-all-data").disabled = !ready || state.busy;
  $("#settings-submit").disabled = state.busy;
}

function setBusy(label) {
  state.busy = Boolean(label);
  const status = $("#run-status");
  if (label) {
    delete status.dataset.error;
    status.textContent = label;
  } else if (!status.dataset.error) {
    status.textContent = "Ready";
  }
  syncControls();
}

function showError(message) {
  const status = $("#run-status");
  status.dataset.error = "true";
  status.textContent = message;
}

function renderSidebar() {
  const list = $("#chat-list");
  list.textContent = "";
  if (!state.chats.length) {
    const empty = document.createElement("p");
    empty.className = "chat-list-status";
    empty.textContent = "No sessions yet";
    list.append(empty);
    return;
  }
  state.chats.forEach((chat) => {
    const row = document.createElement("div");
    row.className = "chat-row";
    const button = document.createElement("button");
    button.type = "button";
    button.className = `chat-item${
      chat.session_id === state.selectedSessionId ? " selected" : ""
    }`;
    const label = document.createElement("span");
    label.textContent = chat.label;
    const detail = document.createElement("small");
    detail.textContent = `${chat.sqlite_item_count || 0} SQLite items`;
    button.append(label, detail);
    button.addEventListener("click", () => selectSession(chat.session_id));
    const deleteButton = document.createElement("button");
    deleteButton.type = "button";
    deleteButton.className = "chat-delete";
    deleteButton.textContent = "×";
    deleteButton.setAttribute("aria-label", `Delete ${chat.label}`);
    deleteButton.disabled = state.busy;
    deleteButton.addEventListener("click", (event) => {
      event.stopPropagation();
      openDeleteConfirmation({
        kind: "session",
        sessionId: chat.session_id,
        label: chat.label,
        trigger: deleteButton,
      });
    });
    row.append(button, deleteButton);
    list.append(row);
  });
}

function messageLatencyKey(message, assistantIndex) {
  return typeof message.id === "string" && message.id
    ? `id:${message.id}`
    : `ordinal:${assistantIndex}`;
}

function renderConversation() {
  const chat = selected();
  if (!chat) {
    $(".pane-header .eyebrow").textContent = "NO SESSION";
    $("#chat-title").textContent = "No session selected";
    const messages = $("#messages");
    messages.textContent = "";
    const empty = document.createElement("div");
    empty.className = "empty-state";
    const title = document.createElement("h2");
    title.textContent = "No session selected";
    const copy = document.createElement("p");
    copy.textContent = "Create a New session to start chatting.";
    empty.append(title, copy);
    messages.append(empty);
    $("#suggestions").hidden = true;
    syncControls();
    return;
  }
  $(".pane-header .eyebrow").textContent = `SESSION ${chat.session_id}`;
  $("#chat-title").textContent = chat.label.replace(/^\d+ · /, "");
  const messages = $("#messages");
  messages.textContent = "";
  if (!chat.messages?.length) {
    const empty = document.createElement("div");
    empty.className = "empty-state";
    const title = document.createElement("h2");
    title.textContent = "A clean session that remembers";
    const copy = document.createElement("p");
    copy.textContent =
      "This SQLite history is empty. Durable user memory can still be recalled.";
    empty.append(title, copy);
    messages.append(empty);
  } else {
    let assistantIndex = -1;
    chat.messages.forEach((message) => {
      if (message.role === "assistant") assistantIndex += 1;
      const row = document.createElement("div");
      row.className = `message ${message.role}`;
      const bubble = document.createElement("div");
      bubble.className = "bubble";
      bubble.textContent = message.content;
      row.append(bubble);
      if (message.role === "assistant") {
        const key = messageLatencyKey(message, assistantIndex);
        const latency = chat.answer_latencies_ms?.[key];
        if (typeof latency === "number" && Number.isFinite(latency) && latency >= 0) {
          const meta = document.createElement("small");
          meta.className = "answer-latency";
          meta.textContent = `Answered in ${(latency / 1000).toFixed(2)}s`;
          row.append(meta);
        }
      }
      messages.append(row);
    });
  }
  const hasSuggestion =
    typeof chat.suggestion === "string" &&
    chat.suggestion.length > 0 &&
    !chat.messages?.length;
  $("#suggestions").hidden = !hasSuggestion;
  if (hasSuggestion) {
    const proof = $("#suggestions [data-prompt]");
    proof.dataset.prompt = chat.suggestion;
    proof.textContent = chat.suggestion;
  }
  syncControls();
}

function card(title, copy) {
  const element = document.createElement("div");
  element.className = "explain-card";
  const body = document.createElement("div");
  const strong = document.createElement("strong");
  strong.textContent = title;
  const paragraph = document.createElement("p");
  paragraph.textContent = copy;
  body.append(strong, paragraph);
  element.append(body);
  return element;
}

function renderInspector(tab = "this-chat") {
  const target = $("#inspector-content");
  target.textContent = "";
  target.setAttribute("aria-labelledby", `tab-${tab}`);
  const chat = selected();
  const observation = currentObservation();
  if (tab === "this-chat") {
    if (!chat) {
      target.append(
        card("No session to inspect", "Create a New session, then send a message to inspect its memory context."),
      );
      return;
    }
    target.append(
      card(
        `Session ${chat.session_id}`,
        `${chat.sqlite_item_count || 0} raw SQLite items. Only this conversation is in short-term history; other chats are not replayed.`,
      ),
    );
  } else if (tab === "recalled") {
    const records = observation?.recalled || [];
    if (!records.length) {
      target.append(
        card(
          "No captured recall yet",
          "Send a prompt in this session to observe the bounded records supplied to that turn.",
        ),
      );
    }
    records.forEach((record) =>
      target.append(
        card(
          record.content || "Memory record",
          `${record.source || "stored"} · ${record.stored_at || record.stored || "date unknown"}`,
        ),
      ),
    );
  } else if (tab === "lifecycle") {
    const records = observation?.lifecycle?.length
      ? observation.lifecycle
      : chat?.lifecycle || [];
    if (!records.length) {
      target.append(
        card(
          "No lifecycle records available",
          "Lifecycle state appears after memory synchronization completes.",
        ),
      );
    }
    records.forEach((record) =>
      target.append(
        card(
          record.content || "Belief",
          `${record.status || "unknown"} · ${record.source || "unknown source"}`,
        ),
      ),
    );
  } else {
    const phases = observation?.phases || [];
    if (!phases.length) {
      target.append(
        card("No phases completed yet", "Send a prompt to observe the phases completed for that turn."),
      );
      return;
    }
    const labels = {
      sqlite_history: "SQLite loaded this chat",
      bounded_recall: "Bounded memory recalled",
      agent_call: "OpenAI agent answered",
      belief_update: "Belief lifecycle updated",
    };
    phases.forEach((phase, index) =>
      target.append(
        card(`0${index + 1} · ${labels[phase] || phase}`, "Observed for the selected turn."),
      ),
    );
  }
}

function selectSession(sessionId) {
  state.selectedSessionId = sessionId;
  renderSidebar();
  renderConversation();
  activateInspectorTab("this-chat");
  $("#sidebar").classList.remove("open");
  $("#drawer-toggle").setAttribute("aria-expanded", "false");
}

function mergeStatusDemo(data, preserveSelection) {
  if (!data.demo) {
    replaceDemoSnapshot({ chats: [], selected_session_id: null });
    return;
  }
  const lifecycleSynchronized = data.configuration.ready && !data.warning;
  const selectedWhenResponseArrives = state.selectedSessionId;
  const previousLifecycle = Object.fromEntries(
    state.chats.map((chat) => [chat.session_id, chat.lifecycle || []]),
  );
  state.chats = data.demo.chats.map((chat) =>
    lifecycleSynchronized
      ? chat
      : { ...chat, lifecycle: previousLifecycle[chat.session_id] || [] },
  );
  const arrivalSelectionExists = state.chats.some(
    (chat) => chat.session_id === selectedWhenResponseArrives,
  );
  state.selectedSessionId =
    preserveSelection && arrivalSelectionExists
      ? selectedWhenResponseArrives
      : data.demo.selected_session_id;
  if (lifecycleSynchronized) {
    state.chats.forEach((chat) => {
      const observation = state.observationsBySession[chat.session_id];
      if (!observation) return;
      const phases = observation.phases.includes("belief_update")
        ? observation.phases
        : [...observation.phases, "belief_update"];
      state.observationsBySession[chat.session_id] = {
        ...observation,
        lifecycle: chat.lifecycle || [],
        phases,
        memory_sync_pending: false,
      };
    });
  }
  renderSidebar();
  renderConversation();
  const active = $("[data-tab][aria-selected=true]");
  activateInspectorTab(active?.dataset.tab || "this-chat");
}

function replaceDemoSnapshot(snapshot) {
  state.chats = snapshot.chats || [];
  state.selectedSessionId = snapshot.selected_session_id || null;
  state.observationsBySession = {};
  renderSidebar();
  renderConversation();
  const active = $("[data-tab][aria-selected=true]");
  activateInspectorTab(active?.dataset.tab || "this-chat");
}

function shouldAutoInitialize(data) {
  if (!data?.configuration.ready) return false;
  if (!data.demo) return true;
  return !data.demo.initialized && data.demo.auto_initialize !== false;
}

async function loadStatus(preserveSelection = false, syncMemory = false) {
  const generation = ++state.refreshGeneration;
  try {
    const statusPath = syncMemory ? "/api/status?sync_memory=true" : "/api/status";
    const data = await request(statusPath);
    if (generation !== state.refreshGeneration) return null;
    state.configuration = data.configuration;
    mergeStatusDemo(data, preserveSelection);
    const ready = data.configuration.ready;
    $("#config-summary small").textContent = data.warning
      ? data.warning.message
      : ready
        ? "Required variables configured"
        : "Required or valid variables missing";
    $("#config-summary .status-dot").classList.toggle(
      "ready",
      ready && !data.warning,
    );
    data.configuration.required.forEach((item) => {
      $(`#${item.name}-status`).textContent = item.configured ? "Configured" : "Missing";
    });
    data.configuration.optional.forEach((item) => {
      const input = $(`[name=${item.name}]`);
      if (input) input.value = item.value;
    });
    syncControls();
    if (data.warning) showError(data.warning.message);
    if (!ready && !$("#settings-dialog").open) $("#settings-dialog").showModal();
    return data;
  } catch (error) {
    if (generation === state.refreshGeneration) showError(error.message);
    syncControls();
    return null;
  }
}

async function initializeDemo(manageBusy = true) {
  if (manageBusy) setBusy("Building the memory proof…");
  try {
    const data = await request("/api/demo/initialize", { method: "POST" });
    replaceDemoSnapshot(data);
  } catch (error) {
    showError(error.message);
    $("#settings-dialog").showModal();
  } finally {
    if (manageBusy) setBusy("");
  }
}

async function createSession() {
  setBusy("Creating session…");
  try {
    const chat = await request("/api/sessions", { method: "POST" });
    state.chats.push(chat);
    selectSession(chat.session_id);
  } catch (error) {
    showError(error.message);
  } finally {
    setBusy("");
  }
}

function restoreDeleteFocus(trigger) {
  if (trigger?.isConnected && !trigger.closest("dialog:not([open])")) {
    trigger.focus();
    return;
  }
  const fallback = state.configuration?.ready ? $("#new-session") : $("#settings-open");
  fallback?.focus();
}

function closeDeleteConfirmation(restoreFocus = true) {
  const trigger = pendingDeletion?.trigger;
  pendingDeletion = null;
  const deleteDialog = $("#delete-dialog");
  if (deleteDialog.open) deleteDialog.close();
  if (restoreFocus) restoreDeleteFocus(trigger);
}

function openDeleteConfirmation(target) {
  if (state.busy || !target) return;
  pendingDeletion = target;
  if (target.kind === "session") {
    $("#delete-title").textContent = `Delete “${target.label}”?`;
    $("#delete-copy").textContent =
      "This deletes this session and its SQLite history. Shared durable memory remains available to other sessions.";
    $("#delete-confirm").textContent = "Delete session";
  } else {
    $("#delete-title").textContent = "Clear all demo data?";
    $("#delete-copy").textContent =
      "This permanently deletes every session, all SQLite history, and durable memory. This cannot be undone. Your .env settings remain saved.";
    $("#delete-confirm").textContent = "Clear all data";
  }
  $("#delete-dialog").showModal();
  $("#delete-cancel").focus();
}

async function confirmDeletion() {
  if (!pendingDeletion || state.busy) return;
  const target = pendingDeletion;
  pendingDeletion = null;
  $("#delete-dialog").close();
  state.refreshGeneration += 1;
  setBusy(target.kind === "session" ? "Deleting session…" : "Clearing all demo data…");
  try {
    const data =
      target.kind === "session"
        ? await request(`/api/sessions/${encodeURIComponent(target.sessionId)}`, {
            method: "DELETE",
          })
        : await request("/api/demo/data", { method: "DELETE" });
    replaceDemoSnapshot(data);
  } catch (error) {
    showError(error.message);
  } finally {
    setBusy("");
    restoreDeleteFocus(target.trigger);
  }
}

async function sendMessage(text) {
  const chat = selected();
  if (!chat || !text.trim() || state.busy) return;
  const prompt = text.trim();
  const sessionId = chat.session_id;
  const priorPromptCount = (chat.messages || []).filter(
    (message) => message.role === "user" && message.content === prompt,
  ).length;
  setBusy("Recalling durable memory…");
  const optimistic = { role: "user", content: prompt };
  chat.messages = [...(chat.messages || []), optimistic];
  renderConversation();
  try {
    const result = await request(
      `/api/sessions/${encodeURIComponent(sessionId)}/messages`,
      { method: "POST", body: JSON.stringify({ message: prompt }) },
    );
    const answeredChat = state.chats.find((item) => item.session_id === sessionId);
    if (answeredChat) {
      answeredChat.messages = result.messages;
      answeredChat.sqlite_item_count = result.sqlite_item_count;
      answeredChat.answer_latencies_ms = result.answer_latencies_ms;
    }
    state.observationsBySession[sessionId] = result;
    renderConversation();
    renderSidebar();
    if (state.selectedSessionId === sessionId) activateInspectorTab("recalled");
    if (result.warning) showError(result.warning.message);
    if (result.memory_sync_pending) {
      setBusy("Updating memory…");
      await loadStatus(true, true);
    }
  } catch (error) {
    const current = state.chats.find((item) => item.session_id === sessionId);
    if (current) current.messages = current.messages.filter((message) => message !== optimistic);
    await loadStatus(true);
    const refreshed = state.chats.find((item) => item.session_id === sessionId);
    const refreshedPromptCount = (refreshed?.messages || []).filter(
      (message) => message.role === "user" && message.content === prompt,
    ).length;
    const persisted = refreshedPromptCount > priorPromptCount;
    if (!persisted) $("#message-input").value = text.trim();
    showError(error.message);
  } finally {
    setBusy("");
  }
}

async function saveSettings(event) {
  event.preventDefault();
  if (state.busy) return;
  setBusy("Saving settings…");
  const element = event.currentTarget;
  try {
    const form = new FormData(element);
    const values = {};
    const remove = [];
    for (const [key, value] of form.entries()) {
      if (key.startsWith("remove_")) remove.push(key.slice(7));
      else values[key] = String(value);
    }
    await request("/api/settings", {
      method: "POST",
      body: JSON.stringify({ values, remove }),
    });
    element.querySelectorAll("input").forEach((input) => {
      if (input.type === "checkbox") input.checked = false;
    });
    $("#settings-error").textContent = "";
    $("#settings-dialog").close();
    const data = await loadStatus();
    if (shouldAutoInitialize(data)) {
      await initializeDemo(false);
    }
  } catch (error) {
    $("#settings-error").textContent = error.message;
  } finally {
    setBusy("");
  }
}

function activateTabGroup(selector, tab, onActivate, focus = false) {
  const tabs = [...document.querySelectorAll(selector)];
  tabs.forEach((item) => {
    const active = item === tab;
    item.setAttribute("aria-selected", String(active));
    item.tabIndex = active ? 0 : -1;
  });
  if (focus) tab.focus();
  onActivate(tab);
}

function activateInspectorTab(name, focus = false) {
  const tab = $(`[data-tab="${name}"]`);
  activateTabGroup(
    "[data-tab]",
    tab,
    (item) => renderInspector(item.dataset.tab),
    focus,
  );
}

function wireTabs(selector, onActivate) {
  const tabs = [...document.querySelectorAll(selector)];
  tabs.forEach((tab, index) => {
    tab.addEventListener("click", () => activateTabGroup(selector, tab, onActivate));
    tab.addEventListener("keydown", (event) => {
      let next = index;
      if (event.key === "ArrowRight") next = (index + 1) % tabs.length;
      else if (event.key === "ArrowLeft") next = (index - 1 + tabs.length) % tabs.length;
      else if (event.key === "Home") next = 0;
      else if (event.key === "End") next = tabs.length - 1;
      else return;
      event.preventDefault();
      activateTabGroup(selector, tabs[next], onActivate, true);
    });
  });
}

$("#composer").addEventListener("submit", (event) => {
  event.preventDefault();
  const input = $("#message-input");
  const value = input.value;
  input.value = "";
  sendMessage(value);
});
$("#message-input").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    $("#composer").requestSubmit();
  }
});
document
  .querySelectorAll("[data-prompt]")
  .forEach((button) =>
    button.addEventListener("click", () => sendMessage(button.dataset.prompt)),
  );
wireTabs("[data-tab]", (tab) => renderInspector(tab.dataset.tab));
wireTabs("[data-pane]", (tab) =>
  document
    .querySelector(".app-shell")
    .classList.toggle("show-inspector", tab.dataset.pane === "inspector"),
);
$("#settings-open").addEventListener("click", () => $("#settings-dialog").showModal());
$("#settings-close").addEventListener("click", () => $("#settings-dialog").close());
$("#settings-form").addEventListener("submit", saveSettings);
$("#clear-all-data").addEventListener("click", (event) => {
  $("#settings-dialog").close();
  openDeleteConfirmation({ kind: "all", trigger: event.currentTarget });
});
const deleteDialog = $("#delete-dialog");
$("#delete-cancel").addEventListener("click", () => closeDeleteConfirmation());
$("#delete-confirm").addEventListener("click", confirmDeletion);
deleteDialog.addEventListener("cancel", (event) => {
  event.preventDefault();
  closeDeleteConfirmation();
});
$("#new-session").addEventListener("click", createSession);
$("#drawer-toggle").addEventListener("click", (event) => {
  const open = $("#sidebar").classList.toggle("open");
  event.currentTarget.setAttribute("aria-expanded", String(open));
});
loadStatus().then((data) => {
  if (shouldAutoInitialize(data)) {
    initializeDemo();
  }
});
