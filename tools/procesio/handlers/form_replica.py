"""form-replica - run a form's real event chains offline, behind any login gate.

Serves a local page that draws the form from its own DTO and runs its own chains (FORM_LOAD and
every element trigger: RUN_JAVASCRIPT in a sandbox whose parent is the page, MAP_FORM_DATA,
RUN_PROCESS as publish / upload / launch / variables), against a local server that answers each
process from the mocks file. Nothing reaches the platform: the page talks only to 127.0.0.1, and
every request it makes is recorded at /__requests. Drive it headless with the `web` tool or
Playwright and assert on the DOM, on window.__replica (log, errors, model(), value()) and on the
requests. FORM-DEV-GUIDE/07 §4 says what a replica must reproduce and why.

JSON in / JSON out: one JSON line with the URL and the chain inventory, then it serves until
stopped (Ctrl-C). `--dry-run` prints the same inventory and exits.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from tools._lib import fileroot
from tools.procesio import processread
from tools.procesio.actiondef import ActionDef
from tools.procesio.errors import ProcesioAPIError, UsageError
from tools.procesio.flowmodel import callers as _c
from tools.procesio.flowmodel import replica as _r
from tools.procesio.handlers.common import add_profile_arg

ASSETS = Path(__file__).resolve().parents[1] / "assets" / "replica"
HOST = "127.0.0.1"
_GUID = r"[0-9a-fA-F-]{36}"
_PUBLISH = re.compile(rf"^/api/FormProcess/({_GUID})/({_GUID})/publish$", re.I)
_UPLOAD = re.compile(rf"^/api/FormProcess/({_GUID})/([\w-]+)/upload$", re.I)
_LAUNCH = re.compile(rf"^/api/FormProcess/({_GUID})/([\w-]+)/launch$", re.I)
_VARIABLES = re.compile(rf"^/api/FormProcess/({_GUID})/({_GUID})/([\w-]+)/variables$", re.I)
CSP = ("default-src 'self' 'unsafe-inline' data: blob:; img-src 'self' data: blob:; "
       "connect-src 'self'; frame-src 'self' data: blob: about:")


class ReplicaState:
    """What the local API knows: the mock answers, the runs it started, every request it got."""

    def __init__(self, model: dict):
        self.model = model
        self.procs = model["server"]["processes"]
        self.instances: dict[str, dict] = {}
        self.requests: list[dict] = []
        self.lock = threading.Lock()

    def record(self, method: str, path: str, query: dict, body) -> None:
        with self.lock:
            self.requests.append({"at": round(time.time(), 3), "method": method, "path": path,
                                  "query": query, "body": body})

    def _status(self, proc: dict) -> int:
        scenario = proc.get("scenario") or ""
        if scenario == "fail":
            return 40
        if scenario.startswith("status:"):
            return int(scenario.split(":", 1)[1])
        return 50

    def publish(self, pid: str, inputs) -> dict:
        """The publish answer: the run id and the process variables (what the form maps names by)."""
        proc = self.procs.get(_c.low(pid)) or {"values": {}, "variables": []}
        inst = str(uuid.uuid4())
        self.instances[inst] = {"pid": pid, "inputs": inputs}
        known = {_c.low(v["id"]): v for v in proc.get("variables") or []}
        for vid, v in proc.get("values", {}).items():
            known.setdefault(vid, {"id": vid, "name": v["name"], "type": v.get("type")})
        return {"id": inst, "variables": [{"id": v["id"], "name": v["name"], "type": v.get("type"),
                                           "isList": bool(v.get("isList")), "defaultValue": None}
                                          for v in known.values()]}

    def answer(self, pid: str, inst: str) -> dict:
        """The variables answer of a run: its status and every variable with its mocked value."""
        proc = self.procs.get(_c.low(pid)) or {"values": {}, "scenario": None}
        run = self.instances.get(inst) or {}
        scenario = proc.get("scenario") or ""
        delay = int(scenario.split(":", 1)[1]) / 1000 if scenario.startswith("delay:") else 0
        if delay and time.time() - run.get("launched", time.time()) < delay:
            return {"status": 20, "variables": []}
        return {"status": self._status(proc),
                "variables": [{"id": vid, "name": v["name"], "type": v.get("type"), "defaultValue": v["value"]}
                              for vid, v in proc.get("values", {}).items()]}

    def launch_sync(self, pid: str, inst: str) -> dict:
        """A sync launch answers with the run's output values by NAME, its status and its errors."""
        proc = self.procs.get(_c.low(pid)) or {"values": {}, "scenario": None}
        status = self._status(proc)
        outputs = {v["name"]: v["value"] for v in proc.get("values", {}).values() if v.get("type") in (30, None)}
        return {"instanceId": inst, "status": status, "variable": outputs,
                "error": [] if status == 50 else [{"message": "the mocked run did not finish (scenario)"}]}


def _handler(state: ReplicaState):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):            # the action's stdout carries one JSON line only
            return

        def _send(self, status: int, body, ctype="application/json"):
            raw = body if isinstance(body, (bytes, bytearray)) else (
                json.dumps(body).encode("utf-8") if ctype == "application/json" else str(body).encode("utf-8"))
            self.send_response(status)
            self.send_header("Content-Type", ctype + ("; charset=utf-8" if not ctype.startswith("image") else ""))
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            if ctype == "text/html":
                # nothing on the page reaches past 127.0.0.1: srcdoc sandboxes inherit this policy
                self.send_header("Content-Security-Policy", CSP)
            self.end_headers()
            self.wfile.write(raw)

        def _allowed(self) -> bool:
            # a page from another origin may not read the replica (DNS rebinding): loopback names only
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
            if host in ("127.0.0.1", "localhost", "::1"):
                return True
            self._send(403, {"error": "the replica answers only on 127.0.0.1"})
            return False

        def _body(self):
            try:
                n = max(0, int(self.headers.get("Content-Length") or 0))
            except ValueError:
                n = 0
            raw = self.rfile.read(n) if n else b""
            if "multipart/form-data" in (self.headers.get("Content-Type") or ""):
                return {"multipart_bytes": len(raw), "fileId": self.headers.get("fileId"),
                        "variableName": self.headers.get("variableName")}
            try:
                return json.loads(raw.decode("utf-8")) if raw else None
            except ValueError:
                return raw.decode("utf-8", "replace")

        def do_GET(self):
            if not self._allowed():
                return
            url = urlparse(self.path)
            path, query = url.path, {k: v[0] for k, v in parse_qs(url.query).items()}
            if path in ("/", "/index.html"):
                return self._send(200, (ASSETS / "index.html").read_bytes(), "text/html")
            if path == "/engine.js":
                return self._send(200, (ASSETS / "engine.js").read_bytes(), "application/javascript")
            if path == "/form.css":
                return self._send(200, state.model["engine"]["code"]["css"], "text/css")
            if path == "/model.json":
                return self._send(200, state.model["engine"])
            if path == "/__requests":
                with state.lock:
                    return self._send(200, list(state.requests))
            if path == "/favicon.ico":
                return self._send(204, b"", "image/x-icon")
            state.record("GET", path, query, None)
            m = _VARIABLES.match(path)
            if m:
                return self._send(200, state.answer(m.group(2), m.group(3)))
            return self._send(404, {"error": "the replica does not serve " + path})

        def do_POST(self):
            if not self._allowed():
                return
            url = urlparse(self.path)
            path, query = url.path, {k: v[0] for k, v in parse_qs(url.query).items()}
            body = self._body()
            if path == "/__reset":
                with state.lock:
                    state.requests.clear()
                return self._send(200, {"reset": True})
            state.record("POST", path, query, body)
            m = _PUBLISH.match(path)
            if m:
                return self._send(200, state.publish(m.group(2), body))
            m = _UPLOAD.match(path)
            if m:
                return self._send(200, {"uploaded": True})
            m = _LAUNCH.match(path)
            if m:
                inst = m.group(2)
                pid = body.get("flowTemplateId") if isinstance(body, dict) else None
                if not pid or inst not in state.instances:
                    return self._send(400, {"error": "a launch needs a published run and its flowTemplateId"})
                run = state.instances[inst]
                run["launched"] = time.time()
                if str(query.get("runSynchronous")).lower() == "true":
                    scenario = (state.procs.get(_c.low(pid)) or {}).get("scenario") or ""
                    if scenario.startswith("delay:"):
                        time.sleep(int(scenario.split(":", 1)[1]) / 1000)
                    return self._send(200, state.launch_sync(pid, inst))
                return self._send(200, {"instanceId": inst})
            return self._send(404, {"error": "the replica does not serve " + path})

    return Handler


def start(model: dict, port: int = 0) -> tuple[ThreadingHTTPServer, ReplicaState]:
    """Bind the replica on 127.0.0.1 (port 0: any free port) and serve it from a thread."""
    state = ReplicaState(model)
    server = ThreadingHTTPServer((HOST, port), _handler(state))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, state


# -- the action --------------------------------------------------------------------------------

def _read_json(path: str | None, what: str):
    if not path:
        return None
    p = Path(path)
    if not p.exists():
        raise UsageError(f"{what} {path}: no such file")
    try:
        return json.loads(p.read_bytes().decode("utf-8-sig"))
    except ValueError as e:
        raise UsageError(f"{what} {path}: not JSON ({e})")


def _read_text(path: str | None, what: str) -> str:
    if not path:
        return ""
    p = Path(path)
    if not p.exists():
        raise UsageError(f"{what} {path}: no such file")
    return p.read_bytes().decode("utf-8-sig")


def _args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--in", dest="in_path", required=True,
                   help="the form: a form-get JSON file (a sibling <name>.code.json from form-get-code "
                        "adds its CSS/JS), or a live form id")
    p.add_argument("--procs", type=fileroot.arg, help="a folder of process definitions (get-process answers, exports or a "
                                   "workspace-dump); default: read each RUN_PROCESS target live")
    p.add_argument("--mocks", type=fileroot.arg, help='JSON file: {"<process id or title>": {"<variable>": value}, '
                                   '"scenario": {"<process>": "fail" | "delay:<ms>" | "status:<n>"}}')
    p.add_argument("--code-css", type=fileroot.arg, dest="code_css", help="CSS file to use instead of the form's own (test a build)")
    p.add_argument("--code-js", type=fileroot.arg, dest="code_js", help="JS file to use instead of the form's own (test a build)")
    p.add_argument("--plan", type=fileroot.arg, help='JSON file of config values to apply first: {"<element id|name>": {"<config>": value}}')
    p.add_argument("--port", type=int, default=8765, help="local port (default 8765; 0 picks a free one)")
    p.add_argument("--sandbox-idle-ms", dest="sandbox_idle_ms", type=int, default=60000,
                   help="how long a script run may stay silent before it counts as over (default 60000, "
                        "the platform's; a script that throws holds the form this long, as it does live)")
    p.add_argument("--offline", action="store_true",
                   help="never read the platform: without --procs, processes run with their variables "
                        "addressed by id")
    p.add_argument("--dry-run", dest="dry_run", action="store_true",
                   help="print the routes and the chain inventory, then exit without serving")


def _client(args):
    from tools.procesio.client import ProcesioClient
    client = ProcesioClient(getattr(args, "profile", None), environment=getattr(args, "environment", None))
    if getattr(args, "workspace_id", None):
        client.workspace_id = args.workspace_id
    return client


def _live(args, path: str):
    return _client(args).get(path)


def load_inputs(args) -> dict:
    """Everything `build` needs, from the arguments."""
    guid = re.fullmatch(_GUID, str(args.in_path or ""))
    code = {"css": _read_text(args.code_css, "--code-css"), "js": _read_text(args.code_js, "--code-js")}
    in_file = fileroot.resolve(args.in_path)      # an id resolves to a name that is not on disk
    if guid and not in_file.exists():
        if args.offline:
            raise UsageError("--in is a form id, but --offline reads nothing live: pass a form-get file")
        form_raw = _live(args, f"/api/FormTemplate/{args.in_path}")
    else:
        form_raw = _read_json(str(in_file), "--in")
        sibling = in_file.with_name(in_file.stem + ".code.json")
        if sibling.exists():
            own = _read_json(str(sibling), "code") or {}
            code = {"css": code["css"] or own.get("css") or "",
                    "js": code["js"] or own.get("javascript") or own.get("js") or ""}
    form = _c.form_of(form_raw)
    if not form:
        raise UsageError("--in is not a form template (form-get output or a bare template)")
    processes = {}
    if args.procs:
        from tools.procesio.handlers.census import load_dump
        for f in load_dump(args.procs)["flows"]:
            processes[_c.low(f.get("id"))] = f
    elif not args.offline:
        for pid in _r.process_targets(_r.form_data(form)):
            try:
                flows = _c.flows_of(processread.read_as_caller(_client(args), pid))
            except ProcesioAPIError:
                flows = []
            if flows:
                processes[_c.low(pid)] = flows[0]
    return {"form_raw": form_raw, "processes": processes,
            "mocks": _read_json(args.mocks, "--mocks") or {},
            "plan": _read_json(args.plan, "--plan") or {}, "code": code,
            "sandbox_idle_ms": getattr(args, "sandbox_idle_ms", 60000)}


def form_replica(args) -> dict:
    inputs = load_inputs(args)
    try:
        model = _r.build(**inputs)
    except ValueError as e:
        raise UsageError(str(e))
    report = {**model["summary"], "chains": _r.inventory(model),
              "routes": ["GET /", "GET /model.json", "GET /__requests", "POST /__reset",
                         "POST /api/FormProcess/{form}/{process}/publish",
                         "POST /api/FormProcess/{form}/{instance}/upload",
                         "POST /api/FormProcess/{form}/{instance}/launch",
                         "GET /api/FormProcess/{form}/{process}/{instance}/variables"]}
    if args.dry_run:
        return {"url": None, **report}
    try:
        server, _ = start(model, args.port)
    except OSError as e:
        raise UsageError(f"cannot bind {HOST}:{args.port} ({e}); pass another --port")
    url = f"http://{HOST}:{server.server_address[1]}/"
    sys.stdout.write(json.dumps({"url": url, **report}, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()
    sys.exit(0)                                       # the one JSON line is already out


ACTIONS = {
    "form-replica": ActionDef(
        func=form_replica, add_args=_args, needs_client=False,
        description="Serve a local replica of a form that draws it from its own DTO and runs its REAL "
                    "chains (FORM_LOAD, input/click/step triggers; RUN_JAVASCRIPT in a sandbox whose "
                    "parent is the page, MAP_FORM_DATA, RUN_PROCESS as publish/upload/launch/variables) "
                    "against a local server answering from a mocks file, so steps a public visitor "
                    "cannot reach (behind a login check) can be driven headless. Nothing reaches the "
                    "platform. Prints {url, elements, chains, processes, mocked, unmocked} and serves "
                    "until stopped; --dry-run prints the inventory only."),
}
