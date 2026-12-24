import re

from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[3]

WORKSPACE_NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}")
SUBDIRECTORY_PATTERN = re.compile(r"[A-Za-z0-9._][A-Za-z0-9_.-]{0,119}")


def _default_root() -> Path:
    try:
        from jarvis_factory.config.settings import get_settings

        configured = get_settings().workspace_root
    except Exception:  # pragma: no cover - settings unavailable
        configured = None

    if configured:
        return Path(configured).expanduser()

    return PROJECT_ROOT / "workspaces"


class WorkspaceManager:
    """Creates isolated workspaces for engineering tasks."""

    def __init__(self, root: Path | str | None = None):
        self.workspace_root = (
            Path(root).expanduser() if root else _default_root()
        )

        if self.workspace_root.is_symlink():
            raise RuntimeError(
                "Workspace root cannot be a symbolic link"
            )

        self.workspace_root.mkdir(
            parents=True,
            exist_ok=True,
        )

        self.workspace_root = self.workspace_root.resolve()

    def _validate_name(self, name: str) -> None:
        if not isinstance(name, str) or not WORKSPACE_NAME_PATTERN.fullmatch(name):
            raise ValueError("Invalid task ID")

    def _check_contained(self, path: Path) -> Path:
        resolved = path.resolve(strict=True)

        if not resolved.is_relative_to(self.workspace_root):
            raise PermissionError(
                "Workspace path escaped the approved root"
            )

        return resolved

    def create(self, task_id: str) -> Path:

        self._validate_name(task_id)

        workspace = self.workspace_root / task_id

        if workspace.is_symlink():
            raise RuntimeError(
                "Task workspace cannot be a symbolic link"
            )

        workspace.mkdir(
            parents=False,
            exist_ok=True,
        )

        return self._check_contained(workspace)

    def resolve_existing(self, name: str) -> Path:
        """Resolve an existing workspace without creating it."""

        self._validate_name(name)

        workspace = self.workspace_root / name

        if workspace.is_symlink():
            raise PermissionError(
                "Task workspace cannot be a symbolic link"
            )

        if not workspace.is_dir():
            raise LookupError("Workspace not found")

        return self._check_contained(workspace)

    def subdirectory(self, workspace: Path, *parts: str) -> Path:
        """Create a nested directory inside a workspace safely.

        Every component is validated, and no component may be a
        symbolic link, so the result cannot escape the workspace.
        """

        workspace = self._check_contained(Path(workspace))
        current = workspace

        for part in parts:
            if not SUBDIRECTORY_PATTERN.fullmatch(part) or set(part) == {"."}:
                raise ValueError(f"Invalid workspace path component: {part!r}")

            current = current / part

            if current.is_symlink():
                raise PermissionError(
                    "Workspace subdirectory cannot be a symbolic link"
                )

            current.mkdir(exist_ok=True)

        resolved = current.resolve(strict=True)

        if not resolved.is_relative_to(workspace):
            raise PermissionError("Workspace path escaped the approved root")

        return resolved

    def safe_file(self, directory: Path, filename: str) -> Path:
        """Return a file path inside directory, refusing symlinks."""

        if not SUBDIRECTORY_PATTERN.fullmatch(filename) or set(filename) == {"."}:
            raise ValueError("Invalid file name")

        directory = self._check_contained(Path(directory))
        candidate = directory / filename

        if candidate.is_symlink():
            raise PermissionError("Workspace files cannot be symbolic links")

        return candidate
