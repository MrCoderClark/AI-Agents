from pathlib import Path

from agents_runtime.sandbox import SandboxRequest, docker_argv, write_source


def test_docker_argv_is_a_closed_container(tmp_path: Path) -> None:
    argv = docker_argv(
        SandboxRequest("python", "3.13", "uv run main.py", 1000),
        tmp_path,
        "agents-step-abc123",
    )
    assert argv[argv.index("--network") + 1] == "none"
    assert argv[argv.index("--cap-drop") + 1] == "ALL"
    assert "--privileged" not in argv
    assert not any("docker.sock" in part for part in argv)
    image = "ghcr.io/astral-sh/uv:python3.13-bookworm-slim"
    assert argv[argv.index(image) + 1 :] == ["uv", "run", "main.py"]


def test_write_source_creates_the_runtime_file(tmp_path: Path) -> None:
    write_source(
        tmp_path,
        SandboxRequest("python", "3.13", "uv run main.py", 1000, "print('hello')\n"),
    )
    assert (tmp_path / "main.py").read_text(encoding="utf-8") == "print('hello')\n"
    assert not (tmp_path / "main.js").exists()
    write_source(
        tmp_path,
        SandboxRequest("node", "24", "node main.js", 1000, "console.log('hello')\n"),
    )
    assert (tmp_path / "main.js").read_text(
        encoding="utf-8"
    ) == "console.log('hello')\n"


def test_write_source_leaves_an_empty_program_unwritten(tmp_path: Path) -> None:
    write_source(tmp_path, SandboxRequest("python", "3.13", "uv run main.py", 1000, ""))
    assert list(tmp_path.iterdir()) == []


def test_docker_argv_rejects_an_unknown_runtime(tmp_path: Path) -> None:
    try:
        docker_argv(
            SandboxRequest("python", "2", "python", 1000),
            tmp_path,
            "agents-step-abc123",
        )
    except ValueError as exc:
        assert str(exc) == "Runtime version is not supported"
    else:
        raise AssertionError("expected ValueError")
