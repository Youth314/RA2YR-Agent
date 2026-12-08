#!/usr/bin/env python3
"""Drive one prepared match through the MCP stdio server end to end.

The harness is deliberately protocol-level: it starts ``scripts/run_mcp.py``,
speaks JSON-RPC over its stdin/stdout, and only uses tools the server actually
publishes. That keeps the test independent of DSH presets while still covering
the real transport, the match lifecycle, seat binding and ``game_python``.

Typical runs::

    # Protocol handshake and tool list, no game process
    python3 scripts/e2e_match.py --dry-run

    # Register, start, connect seat 0 and run the baseline scenario
    python3 scripts/e2e_match.py --config config/game-runtime.local.json

    # Same, but reuse an already running match
    python3 scripts/e2e_match.py --config config/game-runtime.local.json --no-start

The scenario is submitted as ``game_python`` code, so it sees ``game`` as a
global. A scenario prints a JSON summary and raises to fail the run.
"""

from __future__ import annotations

import argparse
import json
import queue
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[1]
RUN_MCP = ROOT / "scripts" / "run_mcp.py"
DEFAULT_SCENARIO = ROOT / "scripts" / "e2e" / "basic_match.py"
DEFAULT_CONFIG = ROOT / "config" / "game-runtime.local.json"
CLIENT_META = "ra2yr/client"
PROTOCOL_VERSION = "2024-11-05"
#: Server-side stages; GameStage.IN_GAME is 2 in the engine snapshot.
IN_GAME = 2


class HarnessError(RuntimeError):
    """The server, the transport or a tool did not behave as expected."""


class ToolFailure(HarnessError):
    """A tool answered with ``isError``; the message is the server's text."""


class StdioClient:
    """One MCP child process spoken to over line-delimited JSON-RPC."""

    def __init__(self, config: Path | None = None, *, command: Sequence[str] | None = None,
                 timeout: float = 90.0) -> None:
        self._command = list(command) if command is not None else [
            sys.executable, str(RUN_MCP)]
        if command is None and config is not None:
            self._command += ["--config", str(config)]
        self._process = subprocess.Popen(
            self._command, cwd=str(ROOT), text=True, bufsize=1,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self._timeout = timeout
        self._next_id = 0
        self._inbox: queue.Queue[Any] = queue.Queue()
        self._stderr: deque[str] = deque(maxlen=200)
        self._closed = False
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()

    def _read_stdout(self) -> None:
        assert self._process.stdout is not None
        try:
            for line in self._process.stdout:
                line = line.strip()
                if line:
                    self._inbox.put(line)
        finally:
            self._inbox.put(None)

    def _read_stderr(self) -> None:
        assert self._process.stderr is not None
        for line in self._process.stderr:
            self._stderr.append(line.rstrip())

    def _send(self, message: Mapping[str, Any]) -> None:
        if self._closed or self._process.stdin is None:
            raise HarnessError("the MCP server is already closed")
        try:
            self._process.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
            self._process.stdin.flush()
        except (BrokenPipeError, OSError) as error:
            raise HarnessError(self._exit_message()) from error

    def request(self, method: str, params: Mapping[str, Any] | None = None, *,
                client: str | None = None, timeout: float | None = None) -> Any:
        """Send one request and return its result; notifications are skipped."""
        self._next_id += 1
        request_id = self._next_id
        message: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id, "method": method}
        body = dict(params or {})
        if client is not None:
            # The caller identity travels out of band, matching the DSH bridge.
            body["_meta"] = {**dict(body.get("_meta") or {}), CLIENT_META: client}
        if body or params is not None:
            message["params"] = body
        self._send(message)
        deadline = time.monotonic() + (self._timeout if timeout is None else timeout)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise HarnessError(f"{method} timed out after {timeout or self._timeout:g}s")
            try:
                line = self._inbox.get(timeout=remaining)
            except queue.Empty:
                raise HarnessError(
                    f"{method} timed out after {timeout or self._timeout:g}s") from None
            if line is None:
                raise HarnessError(self._exit_message())
            try:
                answer = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(answer, Mapping) or answer.get("id") != request_id:
                # A notification (or another response) is not this request's answer.
                continue
            if "error" in answer:
                error = answer.get("error") or {}
                raise HarnessError(f"{method}: {error.get('message', 'unknown error')}")
            return answer.get("result")

    def call(self, name: str, arguments: Mapping[str, Any] | None = None, *,
             client: str | None = None, timeout: float | None = None) -> dict[str, Any]:
        """Call one tool and return its payload; ``isError`` raises."""
        result = self.request(
            "tools/call", {"name": name, "arguments": dict(arguments or {})},
            client=client, timeout=timeout)
        if not isinstance(result, Mapping):
            raise HarnessError(f"{name}: malformed tool result")
        if result.get("isError"):
            text = _text(result)
            raise ToolFailure(f"{name}: {text}")
        structured = result.get("structuredContent")
        if isinstance(structured, Mapping):
            return dict(structured)
        text = _text(result)
        try:
            value = json.loads(text)
        except json.JSONDecodeError:
            return {"text": text}
        if not isinstance(value, Mapping):
            return {"value": value}
        return dict(value)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._process.stdin is not None:
            try:
                self._process.stdin.close()
            except OSError:
                pass
        try:
            self._process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self._process.terminate()
            try:
                self._process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait(timeout=5)
        for stream in (self._process.stdout, self._process.stderr):
            try:
                if stream is not None:
                    stream.close()
            except OSError:
                pass

    def stderr_tail(self, limit: int = 20) -> str:
        return "\n".join(list(self._stderr)[-limit:])

    def _exit_message(self) -> str:
        code = self._process.poll()
        tail = self.stderr_tail()
        text = f"the MCP server exited (code {code})"
        return f"{text}:\n{tail}" if tail else text

    def __enter__(self) -> "StdioClient":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


def _text(result: Mapping[str, Any]) -> str:
    content = result.get("content")
    if isinstance(content, list):
        parts = [item.get("text") for item in content
                 if isinstance(item, Mapping) and isinstance(item.get("text"), str)]
        if parts:
            return "\n".join(parts)
    return ""


def _tool_names(client: StdioClient) -> set[str]:
    result = client.request("tools/list", {})
    tools = result.get("tools") if isinstance(result, Mapping) else None
    if not isinstance(tools, list):
        raise HarnessError("tools/list did not return a tool array")
    return {tool["name"] for tool in tools if isinstance(tool, Mapping)}


def _wait_in_game(client: StdioClient, seat: str, timeout: float) -> dict[str, Any]:
    """Poll the seat through game_python until the snapshot reports in-game."""
    deadline = time.monotonic() + timeout
    last: str = "no answer"
    while time.monotonic() < deadline:
        try:
            payload = client.call(
                "game_python",
                {"code": "print(game.observe.game_info().get('stage'))", "timeout_s": 20},
                client=seat)
        except ToolFailure as error:
            # Loading and a not-yet-reachable port are both retried; the game
            # may still be booting, which is normal for start_match.
            last = str(error)
        else:
            text = (payload.get("stdout") or "").strip()
            if payload.get("status") != "ok":
                last = str(payload.get("exception") or payload)
            elif text == str(IN_GAME):
                return payload
            else:
                last = f"stage={text or '?'}"
        time.sleep(2)
    raise HarnessError(f"seat {seat} did not reach in_game within {timeout:g}s ({last})")


def _run_scenario(client: StdioClient, seat: str, scenario: Path,
                  timeout: float) -> dict[str, Any]:
    try:
        code = scenario.read_text(encoding="utf-8")
    except OSError as error:
        raise HarnessError(f"cannot read scenario {scenario}: {error}") from error
    payload = client.call(
        "game_python",
        {"code": code, "timeout_s": min(timeout, 120)},
        client=seat, timeout=timeout + 10)
    status = payload.get("status")
    stdout = (payload.get("stdout") or "").strip()
    stderr = (payload.get("stderr") or "").strip()
    if status != "ok":
        exception = payload.get("exception") or {}
        message = exception.get("message") if isinstance(exception, Mapping) else exception
        details = "\n".join(part for part in (stderr, str(message or "")) if part)
        raise HarnessError(f"scenario failed ({status}): {details or 'no details'}")
    if stderr:
        print(f"scenario stderr:\n{stderr}", file=sys.stderr)
    try:
        summary = json.loads(stdout) if stdout else {}
    except json.JSONDecodeError:
        summary = {"stdout": stdout}
    return summary if isinstance(summary, dict) else {"stdout": stdout}


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", type=Path,
                        default=DEFAULT_CONFIG if DEFAULT_CONFIG.is_file() else None,
                        help="game runtime config passed to run_mcp.py")
    parser.add_argument("--dry-run", action="store_true",
                        help="handshake and list tools; do not touch a match")
    parser.add_argument("--no-start", action="store_true",
                        help="reuse a match whose game processes already run")
    parser.add_argument("--stop", action="store_true",
                        help="stop the match after the scenario, on success or failure")
    parser.add_argument("--seat", type=int, default=0, help="seat index to drive (default 0)")
    parser.add_argument("--scenario", type=Path, default=DEFAULT_SCENARIO,
                        help="game_python scenario file")
    parser.add_argument("--timeout", type=float, default=90.0, help="per-request timeout")
    parser.add_argument("--start-timeout", type=float, default=600.0,
                        help="start_match timeout")
    parser.add_argument("--ready-timeout", type=float, default=240.0,
                        help="time the seat may take to reach in_game")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    started = False
    match_id: str | None = None
    client = StdioClient(args.config, timeout=args.timeout)
    try:
        client.request("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "ra2yr-e2e", "version": "0.1.0"},
        })
        names = _tool_names(client)
        required = {"game_python", "register_match", "get_seat_keys", "start_match",
                    "stop_match", "connect_seat"}
        missing = sorted(required - names)
        if missing:
            raise HarnessError("server is missing required tools: " + ", ".join(missing))
        if args.dry_run:
            print(f"PASS handshake: {len(names)} tools, game_python present")
            return 0

        registered = client.call("register_match", {})
        match_id = registered.get("match_id")
        if not isinstance(match_id, str) or not match_id:
            raise HarnessError("register_match did not return a match id")
        keys = client.call("get_seat_keys", {"match": match_id})
        seats = keys.get("seats") or []
        chosen = [seat for seat in seats if seat.get("seat_index") == args.seat]
        if not chosen:
            raise HarnessError(f"match {match_id} has no seat {args.seat}")
        key = chosen[0].get("key")
        if not isinstance(key, str) or not key:
            raise HarnessError(f"no key for seat {args.seat}")

        if not args.no_start:
            client.call("start_match", {"match": match_id}, timeout=args.start_timeout)
            started = True
        seat_client = f"e2e-seat-{args.seat}"
        bound = client.call("connect_seat", {"key": key}, client=seat_client)
        if bound.get("seat_index") != args.seat:
            raise HarnessError(f"connect_seat bound seat {bound.get('seat_index')}, "
                               f"expected {args.seat}")
        _wait_in_game(client, seat_client, args.ready_timeout)
        summary = _run_scenario(client, seat_client, args.scenario, args.timeout)
        print(json.dumps({"match": match_id, "seat": args.seat, "scenario": summary},
                         ensure_ascii=False, indent=2))
        print("PASS e2e scenario")
        return 0
    except (HarnessError, OSError) as error:
        print(f"FAIL {error}", file=sys.stderr)
        return 1
    finally:
        if args.stop and match_id is not None:
            try:
                client.call("stop_match", {"match": match_id, "force": True})
                print(f"stopped match {match_id}")
            except HarnessError as error:
                print(f"could not stop match {match_id}: {error}", file=sys.stderr)
        elif started:
            print(f"match {match_id} is still running; pass --stop to end it",
                  file=sys.stderr)
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
