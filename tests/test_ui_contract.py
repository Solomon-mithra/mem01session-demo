from pathlib import Path

ROOT = Path(__file__).parents[1]


def test_workspace_contract():
    html = (ROOT / "mem01session_demo/templates/index.html").read_text()
    js = (ROOT / "mem01session_demo/static/app.js").read_text()
    css = (ROOT / "mem01session_demo/static/styles.css").read_text()
    for copy in [
        "Developer memory workstation",
        "New session",
        "Recall → reason → remember",
        "Observable agent context · no hidden reasoning",
        "Required to run",
        "Optional defaults",
        "Where do I live now, and what was my earlier monthly rent?",
        "What is my sister's name?",
    ]:
        assert copy in html
    assert 'role="tablist"' in html and 'aria-live="polite"' in html
    assert 'data-pane="chat"' in html and 'data-pane="inspector"' in html
    assert "remove_OPENAI_API_KEY" in html and "remove_DATABASE_URL" in html
    assert "event.shiftKey" in js and "textContent" in js
    assert "prefers-reduced-motion" in css
    assert "MEM01_BASE_URL" not in html + js


def test_no_external_assets_or_frontend_framework():
    html = (ROOT / "mem01session_demo/templates/index.html").read_text()
    assert "https://" not in html and "React" not in html and "next" not in html.lower()


def test_tabs_have_complete_aria_and_keyboard_contract():
    html = (ROOT / "mem01session_demo/templates/index.html").read_text()
    js = (ROOT / "mem01session_demo/static/app.js").read_text()
    css = (ROOT / "mem01session_demo/static/styles.css").read_text()
    for expected in (
        'id="tab-this-chat"',
        'aria-controls="inspector-content"',
        'role="tabpanel"',
        'aria-labelledby="tab-this-chat"',
        'id="mobile-tab-chat"',
        'aria-controls="conversation"',
        'id="mobile-tab-memory"',
        'aria-controls="inspector"',
        'tabindex="-1"',
    ):
        assert expected in html
    for key in ("ArrowLeft", "ArrowRight", "Home", "End"):
        assert key in js
    assert "min-height: 44px" in css


def test_partial_demo_auto_retries_and_remove_checkboxes_are_cleared():
    js = (ROOT / "mem01session_demo/static/app.js").read_text()
    compact = "".join(js.split())
    assert "!data.demo.initialized" in js
    assert 'input.type==="checkbox"' in compact
    assert 'input.type==="password"' not in compact
    assert '$ ("#settings-error")' not in js
    assert '$("#settings-error").textContent=""' in compact


def test_required_settings_are_plain_text_fields():
    html = (ROOT / "mem01session_demo/templates/index.html").read_text()
    compact = "".join(html.split())
    assert 'name="OPENAI_API_KEY"type="text"' in compact
    assert 'name="DATABASE_URL"type="text"' in compact
    assert 'type="password"' not in html


def test_readme_starts_the_demo_from_its_project_venv():
    readme = (ROOT / "README.md").read_text()
    assert "cd mem01session-demo" in readme
    assert "python -m uvicorn mem01session_demo.app:app --reload" in readme
    assert "\nuvicorn mem01session_demo.app:app --reload" not in readme


def test_inspector_uses_only_observed_phases_and_identifies_current_session():
    js = (ROOT / "mem01session_demo/static/app.js").read_text()
    compact = "".join(js.split())
    assert "chat.session_id" in js
    assert "observation?.phases||[]" in compact
    assert "No phases completed yet" in js
    assert "Completed inside one Mem01Session turn" not in js


def test_request_errors_tabs_and_drawer_have_one_safe_state_path():
    js = (ROOT / "mem01session_demo/static/app.js").read_text()
    compact = "".join(js.split())
    assert "response.text()" not in js
    assert "Server request failed" in js
    assert "response.json().catch" in js
    assert "function activateTabGroup" in js
    assert 'activateInspectorTab("recalled")' in js
    assert 'activateInspectorTab("this-chat")' in js
    assert 'setAttribute("aria-expanded","false")' in compact


def test_failure_reconciles_committed_prompt_and_suggestions_are_chat_scoped():
    html = (ROOT / "mem01session_demo/templates/index.html").read_text()
    js = (ROOT / "mem01session_demo/static/app.js").read_text()
    css = (ROOT / "mem01session_demo/static/styles.css").read_text()
    compact = "".join(js.split())
    assert 'id="suggestions" class="suggestions" hidden' in html
    assert "chat.suggestion" in js
    assert "const hasSuggestion" in js
    assert "await loadStatus()" in js
    assert "priorPromptCount" in js
    assert "refreshedPromptCount" in js
    assert "refreshedPromptCount>priorPromptCount" in compact
    assert '$("#message-input").value=text.trim()' in compact
    assert ".suggestions[hidden]" in css


def test_runtime_paths_are_not_derived_from_package_root():
    app_source = (ROOT / "mem01session_demo/app.py").read_text()
    assert "Path.cwd()" in app_source
    assert 'PACKAGE_ROOT / "static"' in app_source
    assert 'PACKAGE_ROOT / "templates"' in app_source


def test_chat_controls_default_disabled_and_share_one_readiness_sync():
    html = (ROOT / "mem01session_demo/templates/index.html").read_text()
    js = (ROOT / "mem01session_demo/static/app.js").read_text()
    assert 'id="new-session" class="primary full" type="button" disabled' in html
    assert 'id="message-input" rows="1" disabled' in html
    assert 'id="send" class="send" type="submit" disabled' in html
    assert 'type="button" disabled>Where do I live now' in html
    assert 'type="button" disabled>What is my sister' in html
    assert "function syncControls" in js
    assert "state.configuration?.ready" in js
    assert "state.busy" in js


def test_latency_is_per_assistant_and_quietly_styled():
    js = (ROOT / "mem01session_demo/static/app.js").read_text()
    css = (ROOT / "mem01session_demo/static/styles.css").read_text()
    assert "answer_latencies_ms" in js
    assert "Answered in" in js
    assert "id:${message.id}" in js
    assert "ordinal:${assistantIndex}" in js
    rule = css.split(".answer-latency", 1)[1].split("}", 1)[0]
    compact_rule = "".join(rule.split())
    assert "font-size:10px" in compact_rule or "font-size:9px" in compact_rule
    assert "font-weight:400" in compact_rule or "font-weight:normal" in compact_rule
    assert "color:var(--muted)" in compact_rule
    for forbidden in ("background", "border", "accent", "pill"):
        assert forbidden not in rule


def test_refresh_keeps_arrival_time_selection_and_per_session_observations():
    js = (ROOT / "mem01session_demo/static/app.js").read_text()
    compact = "".join(js.split())
    assert "observationsBySession" in js
    assert "observation:null" not in js
    assert 'setBusy("Updating memory…")' in js
    assert "request(statusPath)" in js
    assert "selectedWhenResponseArrives" in js
    assert "refreshGeneration" in js
    assert "result.memory_sync_pending" in js
    assert 'record.stored_at||record.stored||"dateunknown"' in compact
    assert "previousLifecycle" in js
    assert "data.warning" in js
    assert "currentObservation" in js
    assert "delete state.observationsBySession" not in js
    assert "generation !== state.refreshGeneration" in js
    assert "state.busy" in js


def test_only_post_answer_refresh_requests_memory_synchronization():
    js = (ROOT / "mem01session_demo/static/app.js").read_text()
    compact = "".join(js.split())
    assert "functionloadStatus(preserveSelection=false,syncMemory=false)" in compact
    assert 'syncMemory?"/api/status?sync_memory=true":"/api/status"' in compact
    assert "awaitloadStatus(true,true)" in compact


def test_unready_refresh_preserves_lifecycle_and_pending_observation():
    js = (ROOT / "mem01session_demo/static/app.js").read_text()
    compact = "".join(js.split())
    assert (
        "constlifecycleSynchronized=data.configuration.ready&&!data.warning;" in compact
    )
    assert "lifecycleSynchronized?chat:" in compact
    assert "if(lifecycleSynchronized)" in compact
    assert "if(!data.warning)" not in compact


def test_delete_dialog_and_settings_danger_zone_have_distinct_destructive_copy():
    html = (ROOT / "mem01session_demo/templates/index.html").read_text()
    compact = "".join(html.split())
    assert 'id="delete-dialog"' in html
    assert '<dialogid="delete-dialog"' in compact
    assert 'id="delete-title"' in html
    assert 'id="delete-copy"' in html
    assert 'id="delete-cancel"' in html
    assert 'id="delete-confirm"' in html
    assert 'id="clear-all-data"' in html
    assert "Danger zone" in html
    assert "Deletes all sessions, SQLite history, and durable memory." in html
    assert "Your .env settings stay saved." in html


def test_sidebar_delete_controls_are_separate_accessible_and_busy_synced():
    js = (ROOT / "mem01session_demo/static/app.js").read_text()
    compact = "".join(js.split())
    assert 'row.className="chat-row"' in compact
    assert "button.className=`chat-item${" in compact
    assert 'deleteButton.className="chat-delete"' in compact
    assert 'deleteButton.setAttribute("aria-label",`Delete${chat.label}`)' in compact
    assert "deleteButton.disabled=state.busy" in compact
    assert 'deleteButton.addEventListener("click",(event)=>{' in compact
    assert "event.stopPropagation()" in compact
    assert "openDeleteConfirmation(" in js
    assert "list.append(row)" in compact
    assert "button.append(deleteButton)" not in compact


def test_delete_requests_replace_server_state_and_clear_stale_observations():
    js = (ROOT / "mem01session_demo/static/app.js").read_text()
    compact = "".join(js.split())
    assert "request(`/api/sessions/${encodeURIComponent(target.sessionId)}`" in compact
    assert 'method:"DELETE"' in compact
    assert 'request("/api/demo/data",{method:"DELETE"})' in compact
    assert "function replaceDemoSnapshot" in js
    assert "replaceDemoSnapshot(data)" in js
    assert "state.observationsBySession = {}" in js
    assert "state.chats.splice" not in js
    assert "state.chats = state.chats.filter" not in js
    assert 'setBusy(target.kind === "session"' in js
    assert "Deleting session…" in js
    assert "Clearing all demo data…" in js
    destructive_body = js.split("async function confirmDeletion()", 1)[1].split(
        "async function sendMessage", 1
    )[0]
    assert "state.refreshGeneration += 1" in destructive_body
    assert destructive_body.index(
        "state.refreshGeneration += 1"
    ) < destructive_body.index("await request(")


def test_delete_confirmation_is_explicit_focus_safe_and_has_distinct_copy():
    js = (ROOT / "mem01session_demo/static/app.js").read_text()
    compact = "".join(js.split())
    assert "pendingDeletion" in js
    assert "Shared durable memory remains" in js
    assert "This cannot be undone" in js
    assert "Your .env settings remain saved" in js
    assert "if(!pendingDeletion||state.busy)return" in compact
    assert 'deleteDialog.addEventListener("cancel"' in compact
    assert "restoreDeleteFocus" in js
    assert "isConnected" in js
    assert "deleteDialog.close()" in js


def test_clear_all_closes_settings_and_controls_follow_readiness():
    html = (ROOT / "mem01session_demo/templates/index.html").read_text()
    js = (ROOT / "mem01session_demo/static/app.js").read_text()
    compact = "".join(js.split())
    assert 'id="settings-submit"' in html
    assert '$("#clear-all-data").disabled=!ready||state.busy' in compact
    assert '$("#settings-submit").disabled=state.busy' in compact
    assert '$("#settings-dialog").close()' in compact
    assert 'openDeleteConfirmation({kind:"all"' in compact
    assert 'querySelectorAll(".chat-delete")' in js


def test_settings_save_owns_busy_state_through_refresh_and_initialization():
    js = (ROOT / "mem01session_demo/static/app.js").read_text()
    compact = "".join(js.split())
    body = js.split("async function saveSettings(event)", 1)[1].split(
        "function activateTabGroup", 1
    )[0]
    assert "if(state.busy)return" in "".join(body.split())
    assert 'setBusy("Saving settings…")' in body
    assert body.index('setBusy("Saving settings…")') < body.index(
        'request("/api/settings"'
    )
    assert "await loadStatus()" in body
    assert "await initializeDemo(false)" in body
    assert "finally" in body
    assert body.rindex('setBusy("")') > body.index("await initializeDemo(false)")
    assert 'if (manageBusy) setBusy("Building the memory proof…")' in js
    assert "if(state.busy||!target)return" in compact


def test_empty_demo_state_is_actionable_and_never_auto_reinitializes():
    js = (ROOT / "mem01session_demo/static/app.js").read_text()
    compact = "".join(js.split())
    assert "No sessions yet" in js
    assert "No session selected" in js
    assert "Create a New session to start chatting" in js
    assert "No session to inspect" in js
    assert "if(!data.demo){replaceDemoSnapshot" in compact
    assert "data.demo.auto_initialize!==false" in compact
    assert compact.count("shouldAutoInitialize(data)") >= 3
    assert "innerHTML" not in js


def test_destructive_controls_are_restrained_touch_sized_and_motion_safe():
    html = (ROOT / "mem01session_demo/templates/index.html").read_text()
    css = (ROOT / "mem01session_demo/static/styles.css").read_text()
    compact = "".join(css.split())
    assert 'class="sidebar-spacer"' not in html
    assert 'id="clear-all-data" class="danger-button danger-trigger"' in html
    assert "#chat-list{" in compact
    assert "flex:1" in compact
    assert "min-height:0" in compact
    assert "overflow-y:auto" in compact
    assert ".chat-row{" in compact
    assert "grid-template-columns:minmax(0,1fr)44px" in compact
    assert ".chat-delete{" in compact
    assert ".danger-zone{" in compact
    assert ".danger-button{" in compact
    assert "#delete-dialog{" in compact
    assert "max-width:480px" in compact
    assert "transition:transform150ms" in compact
    assert "--ease-out:cubic-bezier(0.23,1,0.32,1)" in compact
    assert "transform:scale(0.97)" in compact
    assert "prefers-reduced-motion:reduce" in compact
    assert "@media(hover:hover)and(pointer:fine){.chat-delete:hover" in compact
    trigger_rule = css.split(".danger-trigger", 1)[1].split("}", 1)[0]
    confirm_rule = css.split("#delete-confirm", 1)[1].split("}", 1)[0]
    assert "background: transparent" in trigger_rule
    assert "color: var(--muted)" in trigger_rule
    assert "background: var(--accent)" in confirm_rule
    assert "color: #fff" in confirm_rule
