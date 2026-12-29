"""Guards that keep the Unity game repository read-only."""

from __future__ import annotations

from pathlib import Path


class UnityRepoWriteError(RuntimeError):
    """Raised when a write would touch the Unity game repository."""


def resolve_unity_root(unity_repo: Path) -> Path:
    return unity_repo.expanduser().resolve()


def is_inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def assert_read_only_unity_path(path: Path, unity_repo: Path) -> Path:
    resolved = path.expanduser().resolve()
    root = resolve_unity_root(unity_repo)
    if not is_inside(resolved, root) and resolved != root:
        raise FileNotFoundError(f"Path is outside the Unity repo: {resolved}")
    return resolved


def assert_forge_write_path(path: Path, unity_repo: Path, forge_root: Path) -> Path:
    resolved = path.expanduser().resolve()
    unity_root = resolve_unity_root(unity_repo)
    if is_inside(resolved, unity_root) or resolved == unity_root:
        raise UnityRepoWriteError(
            f"Refusing to write into the Unity repo ({unity_root}): {resolved}"
        )
    forge = forge_root.resolve()
    if not is_inside(resolved, forge) and resolved != forge:
        raise UnityRepoWriteError(f"Forge writes must stay inside {forge}: {resolved}")
    return resolved


def read_text_readonly(path: Path, unity_repo: Path) -> str:
    resolved = assert_read_only_unity_path(path, unity_repo)
    with resolved.open("r", encoding="utf-8") as handle:
        return handle.read()
