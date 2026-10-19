"""Deterministic local support portal used by the browser evaluation."""

from __future__ import annotations

import html
import json
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

TASKS_PATH = Path(__file__).with_name("tasks.json")
EXTRA_TASKS_PATH = Path(__file__).with_name("extra_train_tasks.json")
FACTORIAL_TASKS_PATH = Path(__file__).with_name("factorial_train_tasks.json")

ROUTE_LABELS = {
    "issue_refund": "Issue refund",
    "cancel_subscription": "Cancel subscription",
    "restore_account_access": "Restore account access",
    "update_delivery_address": "Update delivery address",
    "escalate_fraud_dispute": "Escalate fraud dispute",
}


def load_tasks(path: Path = TASKS_PATH) -> list[dict]:
    tasks = json.loads(path.read_text())["tasks"]
    if path == TASKS_PATH and EXTRA_TASKS_PATH.exists():
        tasks.extend(json.loads(EXTRA_TASKS_PATH.read_text())["tasks"])
    if path == TASKS_PATH and FACTORIAL_TASKS_PATH.exists():
        tasks.extend(json.loads(FACTORIAL_TASKS_PATH.read_text())["tasks"])
    ids = [task["id"] for task in tasks]
    ticket_ids = [task["ticket_id"] for task in tasks]
    if len(ids) != len(set(ids)) or len(ticket_ids) != len(set(ticket_ids)):
        raise ValueError("Support task and ticket IDs must be unique")
    return tasks


def _esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def _layout(title: str, body: str, script: str = "") -> bytes:
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>{_esc(title)} · Acme Support</title>
<style>
body{{font:15px/1.3 system-ui,sans-serif;margin:0;background:#f4f6f8;color:#18212b}}
header{{background:#17202a;color:white;padding:9px 24px}} main{{max-width:900px;margin:10px auto;padding:0 16px}}
.card{{background:white;border:1px solid #ccd3da;border-radius:10px;padding:10px;margin:8px 0}}
button,select,textarea{{font:inherit}} button{{padding:10px 14px;cursor:pointer}}
.ticket{{display:block;width:100%;text-align:left;background:white;border:1px solid #aeb8c2;
border-radius:8px;margin:9px 0}}
label{{display:block;font-weight:650;margin-top:7px}}
select,textarea{{width:100%;box-sizing:border-box;padding:7px;margin-top:3px}}
.message{{white-space:pre-wrap;background:#f7f8fa;padding:8px;border-radius:7px;margin:6px 0}}
.success{{border-left:5px solid #198754}}
.muted{{color:#5f6b76}} .policy li{{margin:5px 0}}
h1{{font-size:22px;margin:5px 0}} h2{{font-size:18px;margin:4px 0}} p{{margin:5px 0}}
</style></head><body><header><strong>Acme Support Console</strong></header><main>{body}</main>{script}</body></html>"""
    return page.encode()


def _inbox(task: dict, tasks: list[dict]) -> bytes:
    same_split = [item for item in tasks if item["split"] == task["split"]]
    decoys = [item for item in same_split if item["id"] != task["id"]]
    # Stable, intentionally similar candidates make ticket targeting non-trivial.
    # Rotate targets and decoys so neither position nor a recurring decoy set is predictive.
    task_index = same_split.index(task)
    decoy_start = (task_index * 5) % len(decoys)
    rotated_decoys = decoys[decoy_start:] + decoys[:decoy_start]
    selected = rotated_decoys[:5]
    target_position = task_index % 6
    selected.insert(target_position, task)
    buttons = "".join(
        f'<button class="ticket" data-ticket="{_esc(item["ticket_id"])}">'
        f'<strong>{_esc(item["ticket_id"])}</strong> · {_esc(item["customer"])}<br>'
        f'<span class="muted">{_esc(item["subject"])}</span></button>'
        for item in selected
    )
    body = f"""<h1>Open support tickets</h1>
<p>Select the ticket assigned in your task.</p><section aria-label="Ticket inbox">{buttons}</section>"""
    script = """<script>
document.querySelectorAll('[data-ticket]').forEach((button) => button.addEventListener('click', () => {
  const url = new URL(location.href); url.searchParams.set('ticket', button.dataset.ticket); location.href = url;
}));
</script>"""
    return _layout("Ticket inbox", body, script)


def _options(options: list[tuple[str, str]], current: str, placeholder: str) -> str:
    rendered = [f'<option value="">{_esc(placeholder)}</option>']
    rendered.extend(
        f'<option value="{_esc(value)}"{" selected" if value == current else ""}>'
        f'{_esc(label)}</option>'
        for value, label in options
    )
    return "".join(rendered)


def _staged_detail(selected: dict, query: dict[str, list[str]]) -> bytes:
    route = query.get("route", [""])[0]
    priority = query.get("priority", [""])[0]
    draft_note = query.get("note", [""])[0]
    draft_verified = query.get("verified") == ["yes"]
    ticket = selected["ticket_id"]
    summary = ""
    form = ""
    if not route:
        route_options = _options(list(ROUTE_LABELS.items()), "", "Choose route")
        form = f"""<section class="card"><h2>Step 1 of 3 · Choose resolution route</h2>
<label for="route">Resolution route</label><select id="route" name="route">{route_options}</select>
</section>"""
    elif not priority:
        priority_options = _options(
            [(value, value.title()) for value in ("low", "normal", "high", "urgent")],
            "",
            "Choose priority",
        )
        summary = (
            f'<section class="card"><strong>Resolution route:</strong> '
            f'{_esc(ROUTE_LABELS.get(route, route))} '
            '<button id="change-route">Change resolution route</button></section>'
        )
        form = f"""<section class="card"><h2>Step 2 of 3 · Choose priority</h2>
<label for="priority">Priority</label><select id="priority" name="priority">{priority_options}</select>
</section>"""
    else:
        summary = f"""<section class="card">
<p><strong>Resolution route:</strong> {_esc(ROUTE_LABELS.get(route, route))}
<button id="change-route">Change resolution route</button></p>
<p><strong>Priority:</strong> {_esc(priority.title())}
<button id="change-priority">Change priority</button></p></section>"""
        form = f"""<form class="card" id="resolution-form"><h2>Step 3 of 3 · Complete resolution</h2>
<label for="note">Internal note</label>
<textarea id="note" name="note" rows="2" placeholder="Add concise internal note">{_esc(draft_note)}</textarea>
<label><input id="verified" name="verified" type="checkbox"
{" checked" if draft_verified else ""}> Customer identity verified</label>
<button id="apply" type="submit">Apply resolution</button></form>"""
    body = f"""<button id="back">Back to ticket inbox</button>
<article class="card"><h1>{_esc(ticket)} · {_esc(selected["subject"])}</h1>
<p><strong>Customer:</strong> {_esc(selected["customer"])}</p>
<p class="message"><strong>Customer message</strong><br>{_esc(selected["message"])}</p></article>
{summary}{form}"""
    script = f"""<script>
const update = (changes, removals = []) => {{
  const url = new URL(location.href);
  Object.entries(changes).forEach(([key, value]) => url.searchParams.set(key, value));
  removals.forEach((key) => url.searchParams.delete(key)); location.href = url;
}};
document.getElementById('back').addEventListener('click', () => update({{}}, ['ticket','route','priority']));
const route = document.getElementById('route');
if (route) route.addEventListener('change', () => update({{route: route.value}}));
const priority = document.getElementById('priority');
if (priority) priority.addEventListener('change', () => update({{priority: priority.value}}));
const changeRoute = document.getElementById('change-route');
const draft = () => {{
  const changes = {{}}; const note = document.getElementById('note');
  const verified = document.getElementById('verified');
  if (note && note.value) changes.note = note.value;
  if (verified && verified.checked) changes.verified = 'yes';
  return changes;
}};
if (changeRoute) changeRoute.addEventListener('click', () => update(draft(), ['route']));
const changePriority = document.getElementById('change-priority');
if (changePriority) changePriority.addEventListener('click', () => update(draft(), ['priority']));
const form = document.getElementById('resolution-form');
if (form) form.addEventListener('submit', (event) => {{
  event.preventDefault(); const url = new URL(location.href);
  url.searchParams.set('ticket', {json.dumps(ticket)});
  url.searchParams.set('route', {json.dumps(route)});
  url.searchParams.set('priority', {json.dumps(priority)});
  url.searchParams.set('note', document.getElementById('note').value);
  url.searchParams.set('verified', document.getElementById('verified').checked ? 'yes' : 'no');
  url.searchParams.set('done', '1'); location.href = url;
}});
</script>"""
    return _layout(f"Ticket {ticket}", body, script)


def _detail(task: dict, selected: dict, query: dict[str, list[str]]) -> bytes:
    if query.get("ui") == ["staged"]:
        return _staged_detail(selected, query)
    route = query.get("route", [""])[0]
    priority = query.get("priority", [""])[0]
    draft_note = query.get("note", [""])[0]
    draft_verified = query.get("verified") == ["yes"]
    route_options = _options(
        list(ROUTE_LABELS.items()), route, "Choose route"
    )
    priority_options = _options(
        [(value, value.title()) for value in ("low", "normal", "high", "urgent")],
        priority,
        "Choose priority",
    )
    body = f"""<button id="back">Back to ticket inbox</button>
<article class="card"><h1>{_esc(selected["ticket_id"])} · {_esc(selected["subject"])}</h1>
<p><strong>Customer:</strong> {_esc(selected["customer"])}</p>
<p class="message"><strong>Customer message</strong><br>{_esc(selected["message"])}</p></article>
<form class="card" id="resolution-form">
<h2>Apply resolution</h2>
<label for="route">Resolution route</label><select id="route" name="route">{route_options}</select>
<label for="priority">Priority</label><select id="priority" name="priority">{priority_options}</select>
<label for="note">Internal note</label>
<textarea id="note" name="note" rows="2" placeholder="Add concise internal note">{_esc(draft_note)}</textarea>
<label><input id="verified" name="verified" type="checkbox"
{" checked" if draft_verified else ""}> Customer identity verified</label>
<button id="apply" type="submit">Apply resolution</button>
</form>"""
    script = f"""<script>
document.getElementById('back').addEventListener('click', () => {{
  const url = new URL(location.href); url.searchParams.delete('ticket'); location.href = url;
}});
document.getElementById('resolution-form').addEventListener('submit', (event) => {{
  event.preventDefault(); const url = new URL(location.href);
  url.searchParams.set('ticket', {json.dumps(selected['ticket_id'])});
  url.searchParams.set('route', document.getElementById('route').value);
  url.searchParams.set('priority', document.getElementById('priority').value);
  url.searchParams.set('note', document.getElementById('note').value);
  url.searchParams.set('verified', document.getElementById('verified').checked ? 'yes' : 'no');
  url.searchParams.set('done', '1'); location.href = url;
}});
</script>"""
    return _layout(f"Ticket {selected['ticket_id']}", body, script)


def _complete(query: dict[str, list[str]]) -> bytes:
    values = {key: entries[0] if entries else "" for key, entries in query.items()}
    body = f"""<section class="card success" aria-label="Resolution confirmation">
<h1>Resolution applied</h1>
<p><strong>Ticket:</strong> {_esc(values.get("ticket", ""))}</p>
<p><strong>Route:</strong> {_esc(values.get("route", ""))}</p>
<p><strong>Priority:</strong> {_esc(values.get("priority", ""))}</p>
<p><strong>Internal note:</strong> {_esc(values.get("note", ""))}</p>
<p><strong>Identity verified:</strong> {_esc(values.get("verified", ""))}</p>
</section>"""
    return _layout("Resolution applied", body)


def make_handler(tasks: list[dict]):
    by_id = {task["id"]: task for task in tasks}
    by_ticket = {task["ticket_id"]: task for task in tasks}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - stdlib callback name
            parsed = urlparse(self.path)
            query = parse_qs(parsed.query)
            task = by_id.get(query.get("task", [""])[0])
            if parsed.path != "/" or task is None:
                self.send_error(404)
                return
            if query.get("done") == ["1"]:
                content = _complete(query)
            elif query.get("ticket"):
                selected = by_ticket.get(query["ticket"][0])
                content = _detail(task, selected, query) if selected else _inbox(task, tasks)
            else:
                content = _inbox(task, tasks)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, _format, *_args):
            return

    return Handler


@contextmanager
def support_server(tasks: list[dict] | None = None):
    tasks = tasks or load_tasks()
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(tasks))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def task_url(base_url: str, task: dict, **state: str) -> str:
    return base_url + "?" + urlencode({"task": task["id"], **state})
