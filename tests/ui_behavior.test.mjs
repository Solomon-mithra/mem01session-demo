import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const APP_PATH = fileURLToPath(
  new URL("../mem01session_demo/static/app.js", import.meta.url),
);

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((resolvePromise, rejectPromise) => {
    resolve = resolvePromise;
    reject = rejectPromise;
  });
  return { promise, reject, resolve };
}

class MockClassList {
  constructor() {
    this.values = new Set();
  }

  add(value) {
    this.values.add(value);
  }

  remove(value) {
    this.values.delete(value);
  }

  toggle(value, force) {
    const enabled = force === undefined ? !this.values.has(value) : Boolean(force);
    if (enabled) this.values.add(value);
    else this.values.delete(value);
    return enabled;
  }
}

class MockElement {
  constructor(tagName = "div") {
    this.tagName = tagName.toUpperCase();
    this.answerLatencies = {};
    this.attributes = new Map();
    this.children = [];
    this.classList = new MockClassList();
    this.className = "";
    this.dataset = {};
    this.disabled = false;
    this.formEntries = [];
    this.hidden = false;
    this.isConnected = true;
    this.listeners = new Map();
    this.open = false;
    this.tabIndex = 0;
    this.type = "";
    this.value = "";
    this._textContent = "";
  }

  get textContent() {
    return this._textContent;
  }

  set textContent(value) {
    this._textContent = String(value);
    if (value === "") this.children = [];
  }

  addEventListener(type, listener) {
    const listeners = this.listeners.get(type) || [];
    listeners.push(listener);
    this.listeners.set(type, listeners);
  }

  append(...children) {
    this.children.push(...children);
  }

  close() {
    this.open = false;
  }

  closest() {
    return null;
  }

  focus() {
    this.focused = true;
  }

  querySelector(selector) {
    if (selector === "[data-prompt]") {
      return this.children.find((child) => child.dataset?.prompt !== undefined) || null;
    }
    return null;
  }

  querySelectorAll(selector) {
    if (selector === "button") {
      return this.children.filter((child) => child.tagName === "BUTTON");
    }
    if (selector === "input") return [];
    return [];
  }

  requestSubmit() {}

  setAttribute(name, value) {
    this.attributes.set(name, String(value));
  }

  showModal() {
    this.open = true;
  }
}

function configuration(ready = true) {
  return { optional: [], ready, required: [] };
}

function chat(sessionId = "session-old") {
  return {
    answer_latencies_ms: {},
    label: "01 · Existing chat",
    lifecycle: [],
    messages: [],
    session_id: sessionId,
    sqlite_item_count: 0,
  };
}

function demoSnapshot(chats, selectedSessionId = null, initialized = true) {
  return {
    auto_initialize: initialized,
    chats,
    initialized,
    selected_session_id: selectedSessionId,
    user_id: "demo-user",
  };
}

function response(payload) {
  return {
    json: async () => payload,
    ok: true,
    status: 200,
  };
}

async function createHarness() {
  const source = await readFile(APP_PATH, "utf8");
  const elements = new Map();
  const created = [];
  const tab = new MockElement("button");
  tab.dataset.tab = "this-chat";
  tab.setAttribute("aria-selected", "true");
  const paneTab = new MockElement("button");
  paneTab.dataset.pane = "chat";

  const element = (selector, tagName = "div") => {
    if (!elements.has(selector)) elements.set(selector, new MockElement(tagName));
    return elements.get(selector);
  };
  for (const selector of [
    "#chat-list",
    "#clear-all-data",
    "#composer",
    "#config-summary .status-dot",
    "#config-summary small",
    "#delete-cancel",
    "#delete-confirm",
    "#delete-copy",
    "#delete-dialog",
    "#delete-title",
    "#drawer-toggle",
    "#inspector-content",
    "#message-input",
    "#messages",
    "#new-session",
    "#run-status",
    "#send",
    "#settings-close",
    "#settings-dialog",
    "#settings-error",
    "#settings-form",
    "#settings-open",
    "#settings-submit",
    "#sidebar",
    "#suggestions",
    ".app-shell",
    ".pane-header .eyebrow",
  ]) {
    element(selector);
  }
  element("#settings-form", "form");
  element("#message-input", "textarea");
  element("#send", "button");
  element("#new-session", "button");
  element("#clear-all-data", "button");
  element("#settings-submit", "button");

  const document = {
    createElement(tagName) {
      const createdElement = new MockElement(tagName);
      created.push(createdElement);
      return createdElement;
    },
    querySelector(selector) {
      if (selector === "[data-tab][aria-selected=true]") return tab;
      if (selector.startsWith("[data-tab=")) return tab;
      return element(selector);
    },
    querySelectorAll(selector) {
      if (selector === "[data-tab]") return [tab];
      if (selector === "[data-pane]") return [paneTab];
      if (selector === "[data-prompt]") return [];
      if (selector === ".chat-delete") {
        return created.filter((candidate) => candidate.className === "chat-delete");
      }
      return [];
    },
  };

  const calls = [];
  const queues = new Map();
  const key = (path, method = "GET") => `${method.toUpperCase()} ${path}`;
  const enqueue = (path, method = "GET") => {
    const pending = deferred();
    const queueKey = key(path, method);
    const queue = queues.get(queueKey) || [];
    queue.push(pending);
    queues.set(queueKey, queue);
    return pending;
  };
  const initial = enqueue("/api/status");
  initial.resolve(
    response({
      configuration: configuration(false),
      demo: demoSnapshot([], null, true),
    }),
  );

  const fetch = (path, options = {}) => {
    const requestKey = key(path, options.method || "GET");
    calls.push(requestKey);
    const queue = queues.get(requestKey) || [];
    const pending = queue.shift();
    if (!pending) return Promise.reject(new Error(`No response queued for ${requestKey}`));
    return pending.promise;
  };

  class MockFormData {
    constructor(form) {
      this.values = form.formEntries;
    }

    entries() {
      return this.values[Symbol.iterator]();
    }
  }

  const context = vm.createContext({
    console,
    document,
    fetch,
    FormData: MockFormData,
    queueMicrotask,
    setTimeout,
  });
  const exportHooks = `
    globalThis.__testHooks = {
      confirmDeletion,
      initializeDemo,
      loadStatus,
      openDeleteConfirmation,
      renderSidebar,
      saveSettings,
      setBusy,
      state,
      syncControls,
    };
  `;
  vm.runInContext(`${source}\n${exportHooks}`, context, { filename: APP_PATH });
  await new Promise((resolve) => setImmediate(resolve));

  return {
    calls,
    controls: {
      clearAll: element("#clear-all-data"),
      message: element("#message-input"),
      newSession: element("#new-session"),
      send: element("#send"),
      settingsSubmit: element("#settings-submit"),
    },
    document,
    elements,
    enqueue,
    form: element("#settings-form"),
    hooks: context.__testHooks,
  };
}

function saveEvent(form) {
  return { currentTarget: form, preventDefault() {} };
}

async function nextTurn() {
  await new Promise((resolve) => setImmediate(resolve));
}

function assertSaveControlsDisabled(harness) {
  assert.equal(harness.controls.settingsSubmit.disabled, true);
  assert.equal(harness.controls.clearAll.disabled, true);
  assert.equal(harness.controls.newSession.disabled, true);
  assert.equal(harness.controls.message.disabled, true);
  assert.equal(harness.controls.send.disabled, true);
  const deleteButtons = harness.document.querySelectorAll(".chat-delete");
  assert.ok(deleteButtons.length > 0);
  deleteButtons.forEach((button) => assert.equal(button.disabled, true));
}

function prepareReadyChat(harness) {
  const existing = chat();
  harness.hooks.state.configuration = configuration(true);
  harness.hooks.state.chats = [existing];
  harness.hooks.state.selectedSessionId = existing.session_id;
  harness.hooks.renderSidebar();
  harness.hooks.syncControls();
  return existing;
}

test("an older status response cannot resurrect a deleted session", async () => {
  const harness = await createHarness();
  const existing = prepareReadyChat(harness);
  const oldStatus = harness.enqueue("/api/status");
  const statusPromise = harness.hooks.loadStatus();
  const deletion = harness.enqueue(`/api/sessions/${existing.session_id}`, "DELETE");
  const trigger = harness.document.querySelectorAll(".chat-delete")[0];
  harness.hooks.openDeleteConfirmation({
    kind: "session",
    label: existing.label,
    sessionId: existing.session_id,
    trigger,
  });
  const deletePromise = harness.hooks.confirmDeletion();

  deletion.resolve(response(demoSnapshot([], null, false)));
  await deletePromise;
  oldStatus.resolve(
    response({
      configuration: configuration(true),
      demo: demoSnapshot([existing], existing.session_id, true),
    }),
  );

  assert.equal(await statusPromise, null);
  assert.deepEqual(harness.hooks.state.chats, []);
});

test("a pending settings save rejects a second submission", async () => {
  const harness = await createHarness();
  prepareReadyChat(harness);
  const settings = harness.enqueue("/api/settings", "POST");
  const first = harness.hooks.saveSettings(saveEvent(harness.form));
  const second = harness.hooks.saveSettings(saveEvent(harness.form));

  assert.equal(
    harness.calls.filter((call) => call === "POST /api/settings").length,
    1,
  );
  settings.resolve(response({ ok: true }));
  const status = harness.enqueue("/api/status");
  await nextTurn();
  status.resolve(
    response({
      configuration: configuration(true),
      demo: demoSnapshot([chat()], "session-old", true),
    }),
  );
  await Promise.all([first, second]);
});

test("save keeps every conflicting control disabled across all three stages", async () => {
  const harness = await createHarness();
  prepareReadyChat(harness);
  const settings = harness.enqueue("/api/settings", "POST");
  const status = harness.enqueue("/api/status");
  const initialize = harness.enqueue("/api/demo/initialize", "POST");
  const saving = harness.hooks.saveSettings(saveEvent(harness.form));

  assertSaveControlsDisabled(harness);
  settings.resolve(response({ ok: true }));
  await nextTurn();
  assertSaveControlsDisabled(harness);
  status.resolve(
    response({
      configuration: configuration(true),
      demo: {
        ...demoSnapshot([chat()], "session-old", false),
        auto_initialize: true,
      },
    }),
  );
  await nextTurn();
  assertSaveControlsDisabled(harness);
  initialize.resolve(response(demoSnapshot([chat()], "session-old", true)));
  await saving;

  assert.equal(harness.hooks.state.busy, false);
  assert.equal(harness.controls.settingsSubmit.disabled, false);
});

test("settings and status failures both release the save lock", async (t) => {
  await t.test("settings POST rejection", async () => {
    const harness = await createHarness();
    prepareReadyChat(harness);
    const settings = harness.enqueue("/api/settings", "POST");
    const saving = harness.hooks.saveSettings(saveEvent(harness.form));
    settings.reject(new Error("settings failed"));
    await saving;
    assert.equal(harness.hooks.state.busy, false);
    assert.equal(harness.controls.settingsSubmit.disabled, false);
  });

  await t.test("status rejection", async () => {
    const harness = await createHarness();
    prepareReadyChat(harness);
    const settings = harness.enqueue("/api/settings", "POST");
    const status = harness.enqueue("/api/status");
    const saving = harness.hooks.saveSettings(saveEvent(harness.form));
    settings.resolve(response({ ok: true }));
    await nextTurn();
    status.reject(new Error("status failed"));
    await saving;
    assert.equal(harness.hooks.state.busy, false);
    assert.equal(harness.controls.settingsSubmit.disabled, false);
  });
});

test("initializeDemo(false) preserves its parent busy lock", async () => {
  const harness = await createHarness();
  prepareReadyChat(harness);
  harness.hooks.setBusy("Parent operation…");
  const initialize = harness.enqueue("/api/demo/initialize", "POST");
  const initializing = harness.hooks.initializeDemo(false);
  initialize.resolve(response(demoSnapshot([chat()], "session-old", true)));
  await initializing;

  assert.equal(harness.hooks.state.busy, true);
  assertSaveControlsDisabled(harness);
  harness.hooks.setBusy("");
});
