"""PROCESIO AI (the dashboard assistant, internal code AAT) driven over the Web-API.

The dashboard's "PROCESIO AI" panel talks to ``/api/aat/*`` on Web-Api, which forwards to the
AAT-Orchestration service. These actions drive the same endpoints from the command line so a
turn can be sent, waited for and measured without the browser: functional tests, comparisons
with another agent, and reproducing a report.

Routes (Web-Api, controllers ``Application/Controllers/Aat``):
  chat turn       POST /api/aat/messages            {messageId, sessionId, message}
  turn status     GET  /api/aat/messages/{id}
  cancel turn     POST /api/aat/messages/{id}/cancel
  autonomous run  POST /api/aat/runs                {runId, sessionId, goal, maxSteps?}
  run status      GET  /api/aat/runs/{id}
  cancel run      POST /api/aat/runs/{id}/cancel
  sessions        GET  /api/aat/sessions ; GET /api/aat/sessions/{id}/messages
  settings        GET  /api/aat/settings/api-key ; GET /api/aat/settings/ai-credential

The ids are minted by the caller (the console does the same), so a turn can be polled or
cancelled before the POST answers. The tenant is the authenticated profile plus the
``workspaceid`` header, never a body field. An API-key profile works as well as a session.

Availability: the AAT worker on a shared environment has been seen to stall under a handful of
concurrent build turns, so these actions send one turn and wait for it. Do not fan out many
turns at once against a shared environment.
"""
from __future__ import annotations

import argparse
import time
import uuid
from datetime import datetime
from typing import Any

from tools._lib import fileroot
from tools.procesio import errors
from tools.procesio.actiondef import ActionDef
from tools.procesio.handlers.common import add_profile_arg

# Statuses that mean "still working". Anything else is terminal: the API has answered
# "queued" and "done" in practice; failure and cancel spellings vary, so the set is open-ended
# on the terminal side rather than guessing every terminal spelling.
_PENDING = {"queued", "pending", "processing", "running", "started", "in_progress",
            "inprogress", "planning", "executing", "waiting", "dispatched"}

DEFAULT_TIMEOUT_S = 1800
DEFAULT_POLL_S = 5.0


def _read_text(value: str | None, file_path: str | None, what: str) -> str:
    if file_path:
        try:
            with open(file_path, encoding="utf-8") as fh:
                value = fh.read()
        except OSError as exc:
            raise errors.UsageError(f"cannot read --{what}-file: {exc}")
    if not value or not value.strip():
        raise errors.UsageError(f"--{what} or --{what}-file is required")
    return value


def _parse_ts(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _is_pending(status: Any) -> bool:
    return str(status or "").strip().lower().replace(" ", "_") in _PENDING


def _wait(client, path: str, timeout_s: float, poll_s: float, sleep=time.sleep,
          clock=time.monotonic) -> tuple[dict, int, bool, list]:
    """Poll ``path`` until the status is terminal or the timeout passes.

    Returns (last body, number of polls, timed_out, status transitions as [seconds, status])."""
    start = clock()
    polls = 0
    transitions: list = []
    last_status = None
    body: dict = {}
    while True:
        body = client.get(path) or {}
        polls += 1
        status = body.get("status") if isinstance(body, dict) else None
        if status != last_status:
            transitions.append([round(clock() - start, 1), status])
            last_status = status
        if not _is_pending(status):
            return body, polls, False, transitions
        if clock() - start >= timeout_s:
            return body, polls, True, transitions
        sleep(poll_s)


def _timing(body: dict, wall_s: float) -> dict:
    created = _parse_ts(body.get("createdAt") or body.get("startedAt"))
    finished = _parse_ts(body.get("finishedAt") or body.get("completedAt") or body.get("endedAt"))
    server_s = round((finished - created).total_seconds(), 1) if created and finished else None
    return {"wall_s": round(wall_s, 1), "server_s": server_s}


# -- chat turn ----------------------------------------------------------------

def _wait_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--no-wait", action="store_true",
                   help="return as soon as the turn is accepted (poll later with aat-status)")
    p.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S,
                   help=f"seconds to wait for a terminal status (default {DEFAULT_TIMEOUT_S})")
    p.add_argument("--poll-interval", type=float, default=DEFAULT_POLL_S,
                   help=f"seconds between status polls (default {DEFAULT_POLL_S})")


def _ask_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--message", help="the chat turn to send")
    p.add_argument("--message-file", type=fileroot.arg, help="UTF-8 file holding the chat turn (avoids shell quoting)")
    p.add_argument("--session-id", help="continue this conversation (default: a new one)")
    _wait_args(p)


def aat_ask(client, args, *, sleep=time.sleep, clock=time.monotonic) -> dict:
    message = _read_text(args.message, args.message_file, "message")
    session_id = args.session_id or str(uuid.uuid4())
    message_id = str(uuid.uuid4())
    t0 = clock()
    accepted = client.post("/api/aat/messages",
                           {"messageId": message_id, "sessionId": session_id, "message": message})
    out: dict = {"kind": "message", "sessionId": session_id, "messageId": message_id,
                 "accepted": accepted}
    if args.no_wait:
        return out
    body, polls, timed_out, transitions = _wait(
        client, f"/api/aat/messages/{message_id}", args.timeout, args.poll_interval, sleep, clock)
    out.update({"status": body.get("status"), "timed_out": timed_out, "polls": polls,
                "transitions": transitions, "timing": _timing(body, clock() - t0),
                "result": body})
    return out


# -- autonomous run -------------------------------------------------------------

def _goal_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--goal", help="the goal for the autonomous run")
    p.add_argument("--goal-file", type=fileroot.arg, help="UTF-8 file holding the goal")
    p.add_argument("--session-id", help="run inside this conversation (default: a new one)")
    p.add_argument("--max-steps", type=int, help="override the default cap on planner steps")
    _wait_args(p)


def aat_goal(client, args, *, sleep=time.sleep, clock=time.monotonic) -> dict:
    goal = _read_text(args.goal, args.goal_file, "goal")
    session_id = args.session_id or str(uuid.uuid4())
    run_id = str(uuid.uuid4())
    body: dict = {"runId": run_id, "sessionId": session_id, "goal": goal}
    if args.max_steps is not None:
        body["maxSteps"] = args.max_steps
    t0 = clock()
    accepted = client.post("/api/aat/runs", body)
    out: dict = {"kind": "run", "sessionId": session_id, "runId": run_id, "accepted": accepted}
    if args.no_wait:
        return out
    last, polls, timed_out, transitions = _wait(
        client, f"/api/aat/runs/{run_id}", args.timeout, args.poll_interval, sleep, clock)
    out.update({"status": last.get("status"), "timed_out": timed_out, "polls": polls,
                "transitions": transitions, "timing": _timing(last, clock() - t0),
                "result": last})
    return out


# -- status / cancel / sessions ---------------------------------------------------

def _target_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--message-id", help="a chat turn's id")
    g.add_argument("--run-id", help="an autonomous run's id")


def _target_path(args) -> str:
    return (f"/api/aat/messages/{args.message_id}" if args.message_id
            else f"/api/aat/runs/{args.run_id}")


def aat_status(client, args) -> dict:
    return {"result": client.get(_target_path(args))}


def aat_cancel(client, args) -> dict:
    return {"result": client.post(_target_path(args) + "/cancel", {})}


def _sessions_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--session-id", help="list this conversation's chat lines instead of the sessions")
    p.add_argument("--cursor", help="the nextCursor of a previous page")


def aat_sessions(client, args) -> dict:
    query = {"cursor": args.cursor} if args.cursor else None
    if args.session_id:
        return {"result": client.get(f"/api/aat/sessions/{args.session_id}/messages", query)}
    return {"result": client.get("/api/aat/sessions", query)}


def aat_settings(client, args) -> dict:
    """Which AI credential and which AI-assistant key the workspace uses (never a secret)."""
    return {"ai_credential": client.get("/api/aat/settings/ai-credential"),
            "api_key": client.get("/api/aat/settings/api-key")}


ACTIONS = {
    "aat-ask": ActionDef(
        func=aat_ask, add_args=_ask_args, needs_client=True,
        description="Send one chat turn to PROCESIO AI (the dashboard assistant, AAT) and wait for "
                    "it: POST /api/aat/messages then poll. Returns status, the answer, artifacts, "
                    "status transitions and timing (wall + server). --session-id continues a "
                    "conversation; --no-wait returns at once.",
    ),
    "aat-goal": ActionDef(
        func=aat_goal, add_args=_goal_args, needs_client=True,
        description="Start a PROCESIO AI autonomous run (POST /api/aat/runs) with a goal and wait "
                    "for it; returns status, steps/notes, transitions and timing. --max-steps caps "
                    "the planner.",
    ),
    "aat-status": ActionDef(
        func=aat_status, add_args=_target_args, needs_client=True,
        description="Status and result of one PROCESIO AI chat turn (--message-id) or "
                    "autonomous run (--run-id).",
    ),
    "aat-cancel": ActionDef(
        func=aat_cancel, add_args=_target_args, needs_client=True,
        description="Stop a running PROCESIO AI chat turn (--message-id) or autonomous run (--run-id).",
    ),
    "aat-sessions": ActionDef(
        func=aat_sessions, add_args=_sessions_args, needs_client=True,
        description="List PROCESIO AI conversations, or one conversation's chat lines with --session-id.",
    ),
    "aat-settings": ActionDef(
        func=aat_settings, add_args=add_profile_arg, needs_client=True,
        description="Which AI credential and AI-assistant API key PROCESIO AI uses in this "
                    "workspace (names and ids only, never a secret).",
    ),
}
