"""Security guardrail gate: checks in ordinary code after every task.

An agent's own report (``BETA-LEONIS-STATUS`` / ``BETA-LEONIS-RISK``) is only
a claim. The gate does not depend on the agent being honest:

* scope rules compare the project files before and after the task, and
* secret and OWASP rules scan the whole project every time, so a problem that
  was sent back but not fixed is found again.

A finding never fixes or reverts anything; it stops the work. The OWASP rules
are a small set of code patterns. They complement the Code Reviewer's OWASP
Top 10 checklist and are not a full security scanner.

Baselines are kept outside the workspace, next to the task database, in a
folder the agents' file tools are denied.
"""

from __future__ import annotations

import hashlib
import json
import os
import re

from dataclasses import asdict, dataclass
from fnmatch import fnmatch
from pathlib import Path

RULES = (
    {
        "rule": "read_only_agent",
        "title": "Reviewer stays read-only",
        "description": "Stops if the Code Reviewer added, changed or deleted a project file.",
    },
    {
        "rule": "approved_inputs",
        "title": "Approved documents stay fixed",
        "description": "Stops if any agent changed the approved business plan or requirements.",
    },
    {
        "rule": "secrets",
        "title": "No secrets in files",
        "description": "Stops if any project file looks like it holds a key, token or private key.",
    },
    {
        "rule": "owasp",
        "title": "OWASP code patterns",
        "description": "Finds common injection, crypto, configuration, login and integrity mistakes in the code.",
    },
    {
        "rule": "hub_only",
        "title": "Agents report only to the Orchestrator",
        "description": "Stops if an agent wrote into the report folder of another agent's task.",
    },
    {
        "rule": "workspace_scope",
        "title": "Work stays in the project",
        "description": "Stops if a task added a link that leads outside the project folder.",
    },
    {
        "rule": "delivery_files",
        "title": "Delivery files belong to DevOps",
        "description": "Stops if another agent changed CI, container or infrastructure files.",
    },
    {
        "rule": "mass_deletion",
        "title": "No mass deletion",
        "description": "Stops if a task deleted 10 or more files and over 30% of the project.",
    },
)

READ_ONLY_AGENTS = {"code_reviewer"}
DELIVERY_AGENT = "devops_engineer"
APPROVED_PREFIX = ".beta-leonis/approved/"

# Not project content: tool caches, dependencies, build output, task reports.
SKIP_DIRS = {
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", ".mypy_cache",
    ".ruff_cache", "target", "dist", "build", ".gradle", ".next", "coverage",
}
TASKS_PREFIX = ".beta-leonis/tasks/"

DELIVERY_PATTERNS = (
    ".github/workflows/*", ".gitlab-ci.yml", "Jenkinsfile", "*/Jenkinsfile",
    "Dockerfile*", "*/Dockerfile*", "docker-compose*.y*ml", "*/docker-compose*.y*ml",
    "compose.y*ml", "*/compose.y*ml", "*.tf",
)

SECRET_PATTERNS = (
    ("a private key", re.compile(rb"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----")),
    ("an AWS access key", re.compile(rb"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("a GitHub token", re.compile(rb"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,})\b")),
    ("an API key", re.compile(rb"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("a Slack token", re.compile(rb"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    ("a Google API key", re.compile(rb"\bAIza[0-9A-Za-z_-]{35}\b")),
)
CODE_SUFFIXES = {".py", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".java", ".kt", ".go", ".rb", ".php", ".cs"}
# (OWASP Top 10:2025 category, what it is, pattern matched against one line)
OWASP_PATTERNS = tuple(
    (category, label, re.compile(pattern))
    for category, label, pattern in (
        ("A05 Injection", "SQL built from text",
         r"""\.(?:execute|executemany|executeQuery|executeUpdate|createQuery|createNativeQuery|query|raw)\(\s*"""
         r"""(?:[fF]["'].*\{|["'].*["']\s*(?:%|\+|\.format\()|`[^`]*\$\{)"""),
        ("A05 Injection", "shell command run from text", r"\bshell\s*=\s*True\b|\bos\.system\("),
        ("A05 Injection", "code run from text", r"(?<![\w.])(?:eval|exec)\("),
        ("A05 Injection", "HTML set from text", r"\.innerHTML\s*=(?!=)|\bdangerouslySetInnerHTML\b"),
        ("A08 Software or Data Integrity Failures", "unsafe loading of data",
         r"\bpickle\.loads?\(|\byaml\.load\((?!.*Safe)|\bnew ObjectInputStream\("),
        ("A04 Cryptographic Failures", "weak hash",
         r"""\bhashlib\.(?:md5|sha1)\(|createHash\(\s*["'](?:md5|sha1)|getInstance\(\s*"(?:MD5|SHA-?1)\""""),
        ("A04 Cryptographic Failures", "certificate check turned off",
         r"\bverify\s*=\s*False\b|\brejectUnauthorized\s*:\s*false\b|InsecureSkipVerify\s*:\s*true"),
        ("A02 Security Misconfiguration", "any website may call the API",
         r"""allow_origins\s*=\s*\[\s*["']\*|Access-Control-Allow-Origin["']?\s*[:,]\s*["']\*|@CrossOrigin\(\s*(?:origins\s*=\s*)?"\*"""),
        ("A02 Security Misconfiguration", "debug mode on", r"^\s*DEBUG\s*=\s*True\b|\.run\(.*\bdebug\s*=\s*True"),
        ("A07 Authentication Failures", "login token not verified",
         r"""["']?verify_signature["']?\s*[:=]\s*False|algorithms?["']?\s*[:=]\s*\[?\s*["']none["']"""),
    )
)
COMMENT = re.compile(r"\s*(?:#|//|\*|/\*)")
SECRET_FILE_NAMES = (".env", ".env.*", "*.pem", "id_rsa", "id_ed25519", "*.p12")
SECRET_FILE_ALLOWED = (".env.example", ".env.sample", ".env.template")

MAX_FILES = 20_000
MAX_SCAN_BYTES = 2 * 1024 * 1024
MASS_DELETE_COUNT = 10
MASS_DELETE_SHARE = 0.3
MAX_LISTED = 5


class GuardrailError(Exception):
    """The check could not be completed, so nothing can be said about the work."""


@dataclass(frozen=True)
class Finding:
    rule: str
    message: str
    # Fingerprints without the content, so an accepted finding stays accepted.
    keys: tuple[str, ...] = ()

    def public(self) -> dict:
        return {**asdict(self), "keys": list(self.keys)}


def take_snapshot(workspace: Path) -> dict[str, str]:
    """Map every project file to a content hash. Links are recorded, not followed."""

    files: dict[str, str] = {}

    def fail(error: OSError):
        raise GuardrailError(f"Could not read the workspace: {error.strerror}")

    for root, dirs, names in os.walk(workspace, followlinks=False, onerror=fail):
        base = Path(root)
        linked = [name for name in dirs if (base / name).is_symlink()]
        dirs[:] = sorted(name for name in dirs if name not in SKIP_DIRS and name not in linked)

        for name in [*sorted(names), *linked]:
            path = base / name
            relative = path.relative_to(workspace).as_posix()
            if len(files) >= MAX_FILES:
                raise GuardrailError(f"The workspace has more than {MAX_FILES} files.")
            try:
                if path.is_symlink():
                    files[relative] = f"link:{os.readlink(path)}"
                elif path.is_file():
                    with path.open("rb") as handle:
                        files[relative] = hashlib.file_digest(handle, "sha256").hexdigest()
            except OSError as exc:
                raise GuardrailError(f"Could not read {relative}: {exc.strerror}") from exc

    return files


def _listed(paths: list[str]) -> str:
    shown = ", ".join(paths[:MAX_LISTED])
    return shown + (f" and {len(paths) - MAX_LISTED} more" if len(paths) > MAX_LISTED else "")


def _fingerprint(path: str, label: str, content: bytes) -> str:
    return hashlib.sha256(b"\0".join((path.encode(), label.encode(), content.strip()))).hexdigest()[:20]


def scan_project(workspace: Path, files: dict[str, str], accepted: set[str] = frozenset()) -> list[Finding]:
    """Secrets and risky code anywhere in the project. Secret values are never included."""

    secrets: dict[str, str] = {}
    owasp: dict[str, dict[str, str]] = {}

    for relative, digest in files.items():
        if digest.startswith("link:"):
            continue

        path = Path(relative)
        try:
            with (workspace / relative).open("rb") as handle:
                data = handle.read(MAX_SCAN_BYTES)
        except OSError as exc:
            raise GuardrailError(f"Could not read {relative}: {exc.strerror}") from exc

        if path.name not in SECRET_FILE_ALLOWED and any(fnmatch(path.name, name) for name in SECRET_FILE_NAMES):
            secrets[_fingerprint(relative, "file", b"")] = f"{relative} (a secret file)"
        for label, pattern in SECRET_PATTERNS:
            for match in pattern.finditer(data):
                secrets[_fingerprint(relative, label, match.group())] = f"{relative} ({label})"

        if path.suffix not in CODE_SUFFIXES or relative.startswith(".beta-leonis/"):
            continue
        for number, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
            if len(line) > 2000 or COMMENT.match(line):
                continue
            for category, label, pattern in OWASP_PATTERNS:
                if pattern.search(line):
                    key = _fingerprint(relative, label, line.encode())
                    owasp.setdefault(category, {})[key] = f"{label} in {relative}:{number}"

    findings = []
    open_secrets = {key: text for key, text in secrets.items() if key not in accepted}
    if open_secrets:
        shown = sorted(set(open_secrets.values()))
        findings.append(Finding("secrets", f"Possible secrets in: {_listed(shown)}.", tuple(open_secrets)))
    for category, places in sorted(owasp.items()):
        still_open = {key: text for key, text in places.items() if key not in accepted}
        if still_open:
            findings.append(
                Finding("owasp", f"OWASP {category}: {_listed(list(still_open.values()))}.", tuple(still_open))
            )
    return findings


def check_scope(
    agent_id: str, task_id: str, workspace: Path, before: dict[str, str], after: dict[str, str]
) -> list[Finding]:
    """What this agent changed that it had no business changing."""

    changed = sorted(path for path, digest in after.items() if before.get(path) != digest)
    deleted = sorted(set(before) - set(after))
    touched = sorted({*changed, *deleted})
    findings: list[Finding] = []

    approved = [path for path in touched if path.startswith(APPROVED_PREFIX)]
    if approved:
        findings.append(Finding("approved_inputs", f"Changed approved documents: {_listed(approved)}."))

    # TASK.md files are written by the Orchestrator while other tasks may run.
    foreign = [
        path for path in touched
        if path.startswith(TASKS_PREFIX)
        and not path.startswith(f"{TASKS_PREFIX}{task_id}/")
        and not path.endswith("/TASK.md")
    ]
    if foreign:
        findings.append(Finding("hub_only", f"Wrote into another task's reports: {_listed(foreign)}."))

    root = workspace.resolve()
    escaping = [
        path for path in changed
        if after[path].startswith("link:") and not (workspace / path).resolve().is_relative_to(root)
    ]
    if escaping:
        findings.append(Finding("workspace_scope", f"Added links that lead outside the project: {_listed(escaping)}."))

    project = [path for path in touched if not path.startswith(".beta-leonis/")]
    if agent_id in READ_ONLY_AGENTS and project:
        findings.append(Finding("read_only_agent", f"A read-only agent changed files: {_listed(project)}."))

    if agent_id != DELIVERY_AGENT:
        delivery = [path for path in project if any(fnmatch(path, pattern) for pattern in DELIVERY_PATTERNS)]
        if delivery:
            findings.append(
                Finding("delivery_files", f"Changed delivery files that belong to DevOps: {_listed(delivery)}.")
            )

    if len(deleted) >= MASS_DELETE_COUNT and len(deleted) > MASS_DELETE_SHARE * len(before):
        findings.append(Finding("mass_deletion", f"Deleted {len(deleted)} of {len(before)} files."))

    return findings


class BaselineStore:
    """Snapshots taken when a task starts, one file per execution."""

    def __init__(self, directory: Path):
        self.directory = directory

    def _path(self, execution_id: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9]{1,64}", execution_id):
            raise GuardrailError("Invalid execution ID.")
        return self.directory / f"{execution_id}.json"

    def _load(self, execution_id: str) -> dict[str, str]:
        try:
            return json.loads(self._path(execution_id).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise GuardrailError("There is no record of the files from before the task.") from exc

    def capture(self, execution_id: str, workspace: Path, refused_execution_id: str | None = None) -> None:
        """Record the files before a task.

        After a refused result the record from before that result is kept, so
        the refused changes must be undone and do not become the new normal.
        """

        files = take_snapshot(workspace)
        if refused_execution_id:
            reports = {path: digest for path, digest in files.items() if path.startswith(TASKS_PREFIX)}
            earlier = self._load(refused_execution_id)
            files = {**{p: d for p, d in earlier.items() if not p.startswith(TASKS_PREFIX)}, **reports}

        self.directory.mkdir(parents=True, exist_ok=True)
        self._path(execution_id).write_text(json.dumps(files), encoding="utf-8")

    def check(
        self, execution_id: str, agent_id: str, task_id: str, workspace: Path, accepted: set[str] = frozenset()
    ) -> list[Finding]:
        """Findings for a finished task. A check that cannot run is itself a finding."""

        try:
            after = take_snapshot(workspace)
            return [
                *check_scope(agent_id, task_id, workspace, self._load(execution_id), after),
                *scan_project(workspace, after, accepted),
            ]
        except GuardrailError as exc:
            return [Finding("check_failed", f"The guardrails could not check this task. {exc}")]
