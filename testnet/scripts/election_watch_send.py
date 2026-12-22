#!/usr/bin/env python3
"""Election watch: deliver the events that are waiting.

`dispatch` sends pending events oldest first, one message per event, through
the sender it is given, and marks each one sent only after the sender accepted
it. The message is rendered when it is sent, from the state as it is then.

What is promised is at least one attempt per event, under one stable id:

- a crash after the sender accepted a message and before that is stored sends
  the same event again, with the same id in its first line;
- an event the sender refuses stays pending and is tried again on the next
  call; it does not hold back the events behind it;
- after two failures in one call the rest waits for the next call, so an
  outage costs two timeouts and not one per waiting event.

Recorded and delivered are different facts: an event exists from the slot that
produced it, and `sent` says only that the sender took it.

The state lock is never held during a send. The sending lock is the
coordinator monitor's own, so the two never use the relay at the same time; if
it is taken, nothing is sent and the next call tries again.
"""

from __future__ import annotations

import fcntl
import subprocess
from pathlib import Path
from typing import Any, Callable

import election_watch as watch

Json = dict[str, Any]
Sender = Callable[[str], None]
# Below the relay's own limit for one message, with room for its prefix.
TEXT_LIMIT = 2200
MAX_PER_CALL = 8
MAX_FAILURES_PER_CALL = 2
SEND_TIMEOUT_SECONDS = 60


class SendError(Exception):
    """The sender did not take the message. The cause is not inspected."""


def fit(text: str, limit: int = TEXT_LIMIT) -> str:
    """The message within the limit: the first line, which carries the event id,
    always; then as many whole lines as fit, and a count of those left out."""
    if len(text) <= limit:
        return text
    lines = text.split("\n")
    for kept in range(len(lines) - 1, 0, -1):
        note = f"\n({len(lines) - kept} more lines not shown; the state file has them)"
        shorter = "\n".join(lines[:kept]) + note
        if len(shorter) <= limit:
            return shorter
    return lines[0][:limit]


def relay_sender(
    python: str, relay: Path, alert: Json, run: Callable[..., Any] = subprocess.run
) -> Sender:
    """A sender that hands one message to the alert relay's `notify`, on stdin."""
    argv = [
        python,
        str(relay),
        "notify",
        "--token-file",
        alert["token_file"],
        "--chat-file",
        alert["chat_file"],
        "--state-dir",
        alert["state_dir"],
        "--text-file",
        "-",
    ]

    def send(text: str) -> None:
        try:
            done = run(
                argv,
                input=text,
                capture_output=True,
                text=True,
                timeout=SEND_TIMEOUT_SECONDS,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise SendError(type(exc).__name__) from exc
        # The relay's output is not reflected: it could carry what it was given.
        if done.returncode != 0:
            raise SendError(f"exit {done.returncode}")

    return send


def dispatch(directory: Path, sending_lock: Path, send: Sender) -> Json:
    """Send what is pending. Returns {"busy", "sent": [ids], "failed": [ids], "left"}."""
    result: Json = {"busy": False, "sent": [], "failed": [], "left": 0}
    with sending_lock.open("a") as sending:
        try:
            fcntl.flock(sending, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            result["busy"] = True
            return result
        tried: set[str] = set()
        while len(tried) < MAX_PER_CALL and len(result["failed"]) < MAX_FAILURES_PER_CALL:
            with watch.locked(directory) as load:
                state = load()
                event = next((e for e in watch.pending(state) if e["id"] not in tried), None)
                text = None if event is None else fit(watch.render(event, state))
            if event is None or text is None:
                break
            event_id = event["id"]
            tried.add(event_id)
            try:
                send(text)
            except SendError:
                result["failed"].append(event_id)
                continue
            watch.commit(
                directory, lambda state, event_id=event_id: watch.mark_sent(state, event_id)
            )
            result["sent"].append(event_id)
        with watch.locked(directory) as load:
            result["left"] = len(watch.pending(load()))
    return result
