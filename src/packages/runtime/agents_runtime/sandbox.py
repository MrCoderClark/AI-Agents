"""Run one runtime step in a disposable Docker container.

The container is the sandbox on Windows. It has no network, a dropped
capability set, a read-only root, and it is removed when the step ends.
The host process environment is not passed into the container.
"""

from __future__ import annotations

import shlex
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol
from uuid import uuid4

_MAX_TIMEOUT_MS = 120_000
_OUTPUT_CAP = 100_000
_SOURCE_CAP = 100_000
_IMAGES: dict[tuple[str, str], str] = {
    ("python", "3.13"): "ghcr.io/astral-sh/uv:python3.13-bookworm-slim",
    ("node", "24"): "node:24-bookworm-slim",
}


@dataclass(frozen=True)
class SandboxRequest:
    runtime: Literal["python", "node"]
    version: str
    entry: str
    timeout_ms: int
    source: str = ""


@dataclass(frozen=True)
class SandboxResult:
    exit_code: int | None
    stdout: str
    stderr: str
    duration_ms: int
    error_message: str | None


class Sandbox(Protocol):
    def run(self, request: SandboxRequest) -> SandboxResult: ...


def docker_argv(request: SandboxRequest, host_dir: Path, name: str) -> list[str]:
    image = _IMAGES.get((request.runtime, request.version))
    if image is None:
        message = "Runtime version is not supported"
        raise ValueError(message)
    suffix = name.removeprefix("agents-step-")
    if not name.startswith("agents-step-") or not suffix.isalnum():
        message = "Invalid container name"
        raise ValueError(message)
    entry = shlex.split(request.entry, posix=True)
    if not entry or any("\x00" in part for part in entry):
        message = "Entry is empty"
        raise ValueError(message)
    workdir = host_dir.resolve()
    if not workdir.is_dir():
        message = "Workspace is missing"
        raise ValueError(message)
    return [
        "docker",
        "run",
        "--rm",
        "--name",
        name,
        "--network",
        "none",
        "--memory",
        "512m",
        "--pids-limit",
        "8",
        "--cpus",
        "1",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--read-only",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,size=64m",
        "-e",
        "HOME=/tmp",
        "-e",
        "UV_CACHE_DIR=/tmp/uv-cache",
        "-v",
        f"{workdir}:/workspace:rw",
        "-w",
        "/workspace",
        image,
        *entry,
    ]


def write_source(host_dir: Path, request: SandboxRequest) -> None:
    """Write the node program into the workspace as main.py or main.js."""
    if request.source == "":
        return
    if "\x00" in request.source or len(request.source) > _SOURCE_CAP:
        message = "Source is not valid text"
        raise ValueError(message)
    filename = "main.py" if request.runtime == "python" else "main.js"
    root = host_dir.resolve()
    path = (root / filename).resolve()
    if path.parent != root:
        message = "Source path is not in the workspace"
        raise ValueError(message)
    path.write_text(request.source, encoding="utf-8", newline="\n")


class DockerSandbox:
    def run(self, request: SandboxRequest) -> SandboxResult:
        timeout_ms = min(max(request.timeout_ms, 1), _MAX_TIMEOUT_MS)
        name = f"agents-step-{uuid4().hex[:12]}"
        started = time.perf_counter()
        try:
            with tempfile.TemporaryDirectory(prefix="agents-step-") as raw:
                workspace = Path(raw)
                write_source(workspace, request)
                argv = docker_argv(request, workspace, name)
                return _run_argv(argv, name, timeout_ms, started)
        except ValueError as exc:
            return _result(started, exit_code=None, error_message=str(exc))


def _run_argv(
    argv: list[str],
    name: str,
    timeout_ms: int,
    started: float,
) -> SandboxResult:
    try:
        completed = subprocess.run(
            argv,
            capture_output=True,
            timeout=timeout_ms / 1000,
            check=False,
        )
    except FileNotFoundError:
        return _result(started, exit_code=None, error_message="Docker is not running.")
    except subprocess.TimeoutExpired as exc:
        subprocess.run(
            ["docker", "kill", name],
            capture_output=True,
            timeout=15,
            check=False,
        )
        stdout, stdout_cut = _clip(exc.stdout)
        stderr, stderr_cut = _clip(exc.stderr)
        message = "The step exceeded its timeout."
        if stdout_cut or stderr_cut:
            message = f"{message} Output was truncated."
        return _result(
            started,
            exit_code=None,
            stdout=stdout,
            stderr=stderr,
            error_message=message,
        )
    stdout, stdout_cut = _clip(completed.stdout)
    stderr, stderr_cut = _clip(completed.stderr)
    error_message = None
    if completed.returncode != 0:
        fallback = f"Container exited {completed.returncode}."
        error_message = stderr.strip() or fallback
    if stdout_cut or stderr_cut:
        note = "Output was truncated."
        stderr = f"{stderr}\n{note}" if stderr else note
    return _result(
        started,
        exit_code=completed.returncode,
        stdout=stdout,
        stderr=stderr,
        error_message=error_message,
    )


def _result(
    started: float,
    *,
    exit_code: int | None,
    stdout: str = "",
    stderr: str = "",
    error_message: str | None,
) -> SandboxResult:
    duration_ms = int((time.perf_counter() - started) * 1000)
    return SandboxResult(
        exit_code=exit_code,
        stdout=stdout,
        stderr=stderr,
        duration_ms=duration_ms,
        error_message=error_message,
    )


def _clip(payload: bytes | str | None) -> tuple[str, bool]:
    if payload is None:
        return "", False
    if isinstance(payload, bytes):
        text = payload.decode("utf-8", errors="replace")
    else:
        text = payload
    if len(text) <= _OUTPUT_CAP:
        return text, False
    return text[:_OUTPUT_CAP], True
