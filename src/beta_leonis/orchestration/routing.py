"""Root-cause routing: which agent has to fix an observation.

The Code Reviewer and QA report to the Orchestrator only, one line per
observation::

    BETA-LEONIS-FINDING: DESIGN|CODE|SECURITY|TEST LOW|MEDIUM|HIGH|CRITICAL: text

``route`` turns such a report plus the security gate's own findings into one
decision: advance, send the work back to the responsible agent, or stop for
the human. It never advances past an open problem, and whatever it cannot
place with certainty goes to the human.
"""

from __future__ import annotations

import re

from dataclasses import dataclass, field

from beta_leonis.orchestration import workflow_policy as wf

REPORTING_AGENTS = ("code_reviewer", "qa_engineer")
OWNERS = {
    "DESIGN": "solution_architect",
    "CODE": "developer",
    "SECURITY": "developer",
    "TEST": "qa_engineer",
}
REWORK_LEVELS = {"MEDIUM", "HIGH"}

FINDING_LINE = re.compile(r"^[ \t]*BETA-LEONIS-FINDING:[ \t]*(.*)$", re.IGNORECASE | re.MULTILINE)
FINDING = re.compile(r"(DESIGN|CODE|SECURITY|TEST)\s+(LOW|MEDIUM|HIGH|CRITICAL)\s*[:-]\s*(\S.*)", re.IGNORECASE)

# OWASP Top 10:2025, https://owasp.org/Top10/2025/
OWASP = {
    "A01": "Broken Access Control",
    "A02": "Security Misconfiguration",
    "A03": "Software Supply Chain Failures",
    "A04": "Cryptographic Failures",
    "A05": "Injection",
    "A06": "Insecure Design",
    "A07": "Authentication Failures",
    "A08": "Software or Data Integrity Failures",
    "A09": "Security Logging and Alerting Failures",
    "A10": "Mishandling of Exceptional Conditions",
}
OWASP_LINE = re.compile(
    r"^[ \t]*BETA-LEONIS-OWASP:[ \t]*(A(?:0[1-9]|10))[ \t:=-]+(PASS|FAIL|N/A)\b", re.IGNORECASE | re.MULTILINE
)

ADVANCE, REWORK, HUMAN = "advance", "rework", "human"


@dataclass(frozen=True)
class Observation:
    kind: str
    level: str
    text: str
    agent_id: str

    def line(self) -> str:
        return f"[{self.kind} {self.level}] {self.text}"

    def public(self) -> dict:
        return {"kind": self.kind, "level": self.level, "text": self.text, "agent_id": self.agent_id}


@dataclass
class Route:
    action: str
    reason: str = ""
    target_task_id: str | None = None
    # task_id -> what that task has to address
    notes: dict[str, list[str]] = field(default_factory=dict)
    # Security gate findings covered by this rework, to notice repeats.
    keys: list[str] = field(default_factory=list)


def parse_observations(text: str | None) -> tuple[list[Observation], list[str]]:
    """Return (observations, lines that look like a finding but are not valid)."""

    observations, invalid = [], []
    for match in FINDING_LINE.finditer(text or ""):
        body = match.group(1).strip()
        found = FINDING.fullmatch(body)
        if found is None:
            invalid.append(body[:200])
            continue
        kind = found.group(1).upper()
        observations.append(Observation(kind, found.group(2).upper(), found.group(3).strip()[:500], OWNERS[kind]))
    return observations, invalid


def parse_owasp(text: str | None) -> dict[str, str]:
    """Category -> result. FAIL wins when a category is reported twice."""

    results: dict[str, str] = {}
    for match in OWASP_LINE.finditer(text or ""):
        category, result = match.group(1).upper(), match.group(2).upper()
        if results.get(category) != "FAIL":
            results[category] = result
    return results


def ancestors(task: dict, tasks: list[dict]) -> list[dict]:
    """Everything a task builds on, nearest first."""

    by_id = {item["task_id"]: item for item in tasks}
    found, seen, level = [], {task["task_id"]}, list(task["depends_on"])
    while level:
        following = []
        for task_id in level:
            if task_id in seen or task_id not in by_id:
                continue
            seen.add(task_id)
            found.append(by_id[task_id])
            following.extend(by_id[task_id]["depends_on"])
        level = following
    return found


def _responsible(agent_id: str, held: dict, tasks: list[dict]) -> dict | None:
    if held["assigned_agent_id"] == agent_id:
        return held
    for task in ancestors(held, tasks):
        if task["assigned_agent_id"] == agent_id and task["status"] == "completed":
            return task
    # Not done yet (QA after a review): it gets the note before it starts.
    return next(
        (t for t in tasks if t["assigned_agent_id"] == agent_id and t["status"] in {"queued", "blocked"}), None
    )


def _human_reason(held: dict, text: str | None, observations: list[Observation], invalid: list[str]) -> str | None:
    """Reports that must not be acted on, or advanced, without a person."""

    task_id = held["task_id"]
    if invalid:
        return f"{task_id} reported a finding the Orchestrator cannot route: {invalid[0]}"

    critical = next((item for item in observations if item.level == "CRITICAL"), None)
    if critical:
        return f"{task_id} reported a CRITICAL finding: {critical.text}"

    if held["assigned_agent_id"] not in wf.RISK_AGENTS:
        return None

    risk, _note = wf.parse_result_risk(text)
    routed_high = any(item.level == "HIGH" for item in observations)
    if risk is None or risk == "CRITICAL" or (risk == "HIGH" and not routed_high):
        return wf.risk_stop_reason(held, text)

    owasp = parse_owasp(text)
    missing = [category for category in OWASP if category not in owasp]
    if missing:
        return f"{task_id} did not report the OWASP checks for {', '.join(missing)}."

    failed = [category for category, result in owasp.items() if result == "FAIL"]
    if failed and not any(
        item.kind in {"SECURITY", "DESIGN"} and item.level in REWORK_LEVELS for item in observations
    ):
        return f"{task_id} failed OWASP {', '.join(sorted(failed))} without a finding that says what to fix."

    return None


def route(
    held: dict,
    tasks: list[dict],
    text: str | None,
    gate_findings: list[dict],
    already_sent: set[str] = frozenset(),
) -> Route:
    """Decide what happens to a finished task's result."""

    task_id = held["task_id"]

    # Leaked secrets, tampering and scope violations are never handed back to
    # an agent automatically: a person has to know they happened.
    hard = [item for item in gate_findings if item["rule"] != "owasp"]
    if hard:
        return Route(HUMAN, f"Guardrails stopped {task_id}. " + " ".join(item["message"] for item in gate_findings))

    reporting = held["assigned_agent_id"] in REPORTING_AGENTS
    observations, invalid = parse_observations(text) if reporting else ([], [])

    if reporting and (reason := _human_reason(held, text, observations, invalid)):
        return Route(HUMAN, reason)

    # The gate's code patterns go to whoever wrote the code.
    writer = held["assigned_agent_id"] if held["assigned_agent_id"] == "solution_architect" else "developer"
    keys = [key for item in gate_findings for key in item["keys"]]
    repeated = already_sent.intersection(keys)
    if repeated:
        return Route(
            HUMAN,
            f"The security gate still finds the same problem after rework of {task_id}. "
            + " ".join(item["message"] for item in gate_findings),
        )

    to_fix = [item for item in observations if item.level in REWORK_LEVELS]
    to_fix += [Observation("SECURITY", "HIGH", item["message"], writer) for item in gate_findings]
    if not to_fix:
        return Route(ADVANCE)

    notes: dict[str, list[str]] = {}
    redo: list[dict] = []
    for item in to_fix:
        owner = _responsible(item.agent_id, held, tasks)
        if owner is None:
            return Route(HUMAN, f"{task_id}: no task of this plan can fix this finding: {item.line()}")
        notes.setdefault(owner["task_id"], []).append(item.line())
        if owner["status"] == "completed" or owner["task_id"] == task_id:
            redo.append(owner)

    if not redo:
        return Route(ADVANCE, notes=notes)

    # Start with the root cause. Later agents run again after it anyway.
    target = min(redo, key=lambda task: wf.AUTO_AGENTS.index(task["assigned_agent_id"]))
    return Route(REWORK, "", target["task_id"], notes, keys)
