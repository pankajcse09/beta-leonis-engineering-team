"""Business plan and requirements documents.

These Pydantic models describe the structured documents produced in the
business-first workflow:

* ``BusinessPlanContent`` — the business-level plan refined with the user
  (no technology choices, no implementation tasks).
* ``RequirementsDocument`` — the Product Manager's software requirements
  specification derived from an approved business plan.

The module also holds deterministic helpers that never involve Claude:
requirement validation, the traceability matrix, version diffs ("what
changed") and Markdown rendering of the approved artifacts.
"""

from __future__ import annotations

import re

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


Text = str
SHORT = 300
LONG = 4000


def _clean_list(values, limit: int, max_len: int = 1000) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values or []:
        if not isinstance(value, str):
            continue
        item = " ".join(value.split())[:max_len]
        key = item.casefold()
        if item and key not in seen:
            seen.add(key)
            result.append(item)
        if len(result) >= limit:
            break
    return result


class _Model(BaseModel):
    # Claude may add fields we do not use; ignore them instead of failing.
    model_config = ConfigDict(extra="ignore")


# ---------------------------------------------------------------------------
# Business plan
# ---------------------------------------------------------------------------


class BusinessContext(_Model):
    problem_statement: str = Field(default="", max_length=LONG)
    business_objective: str = Field(default="", max_length=LONG)
    expected_value: str = Field(default="", max_length=LONG)
    target_users: list[str] = Field(default_factory=list)
    stakeholders: list[str] = Field(default_factory=list)

    @field_validator("target_users", "stakeholders", mode="before")
    @classmethod
    def _lists(cls, value):
        return _clean_list(value, 40)


class BusinessScope(_Model):
    in_scope: list[str] = Field(default_factory=list)
    out_of_scope: list[str] = Field(default_factory=list)
    workflows: list[str] = Field(default_factory=list)
    business_rules: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)

    @field_validator("*", mode="before")
    @classmethod
    def _lists(cls, value):
        return _clean_list(value, 80)


class CapabilityGroup(_Model):
    name: str = Field(min_length=1, max_length=SHORT)
    description: str = Field(default="", max_length=LONG)
    features: list[str] = Field(default_factory=list)

    @field_validator("features", mode="before")
    @classmethod
    def _lists(cls, value):
        return _clean_list(value, 60)


class DeliveryPhase(_Model):
    name: str = Field(min_length=1, max_length=SHORT)
    goals: list[str] = Field(default_factory=list)

    @field_validator("goals", mode="before")
    @classmethod
    def _lists(cls, value):
        return _clean_list(value, 40)


class Deliverables(_Model):
    capability_groups: list[CapabilityGroup] = Field(default_factory=list, max_length=40)
    expected_outcomes: list[str] = Field(default_factory=list)
    delivery_phases: list[DeliveryPhase] = Field(default_factory=list, max_length=20)
    acceptance_criteria: list[str] = Field(default_factory=list)

    @field_validator("expected_outcomes", "acceptance_criteria", mode="before")
    @classmethod
    def _lists(cls, value):
        return _clean_list(value, 80)


class AssumptionsAndQuestions(_Model):
    confirmed: list[str] = Field(default_factory=list)
    to_confirm: list[str] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)

    @field_validator("*", mode="before")
    @classmethod
    def _lists(cls, value):
        return _clean_list(value, 60)


class Priorities(_Model):
    must_have: list[str] = Field(default_factory=list)
    should_have: list[str] = Field(default_factory=list)
    could_have: list[str] = Field(default_factory=list)
    future_scope: list[str] = Field(default_factory=list)

    @field_validator("*", mode="before")
    @classmethod
    def _lists(cls, value):
        return _clean_list(value, 80)


class BusinessPlanContent(_Model):
    title: str = Field(min_length=1, max_length=200)
    business_context: BusinessContext = Field(default_factory=BusinessContext)
    scope: BusinessScope = Field(default_factory=BusinessScope)
    deliverables: Deliverables = Field(default_factory=Deliverables)
    assumptions: AssumptionsAndQuestions = Field(default_factory=AssumptionsAndQuestions)
    priorities: Priorities = Field(default_factory=Priorities)


class ClarifyingQuestion(_Model):
    question: str = Field(min_length=1, max_length=1000)
    reason: str = Field(default="", max_length=1000)


class BusinessAssistantTurn(_Model):
    """What Claude returns for one round of the business conversation."""

    reply: str = Field(min_length=1, max_length=6000)
    questions: list[ClarifyingQuestion] = Field(default_factory=list, max_length=10)
    plan: BusinessPlanContent | None = None
    change_summary: list[str] = Field(default_factory=list)

    @field_validator("change_summary", mode="before")
    @classmethod
    def _lists(cls, value):
        return _clean_list(value, 30)


# Sections compared when showing "what changed" between versions.
BUSINESS_DIFF_FIELDS: list[tuple[str, tuple[str, ...]]] = [
    ("Target users", ("business_context", "target_users")),
    ("Stakeholders", ("business_context", "stakeholders")),
    ("In scope", ("scope", "in_scope")),
    ("Out of scope", ("scope", "out_of_scope")),
    ("Business workflows", ("scope", "workflows")),
    ("Business rules", ("scope", "business_rules")),
    ("Constraints", ("scope", "constraints")),
    ("Expected outcomes", ("deliverables", "expected_outcomes")),
    ("Acceptance criteria", ("deliverables", "acceptance_criteria")),
    ("Confirmed assumptions", ("assumptions", "confirmed")),
    ("Assumptions to confirm", ("assumptions", "to_confirm")),
    ("Open questions", ("assumptions", "open_questions")),
    ("Risks", ("assumptions", "risks")),
    ("Dependencies", ("assumptions", "dependencies")),
]

PRIORITY_BUCKETS = ("must_have", "should_have", "could_have", "future_scope")
PRIORITY_LABELS = {
    "must_have": "Must have",
    "should_have": "Should have",
    "could_have": "Could have",
    "future_scope": "Future scope",
}

TEXT_FIELDS = [
    ("Problem statement", ("business_context", "problem_statement")),
    ("Business objective", ("business_context", "business_objective")),
    ("Expected business value", ("business_context", "expected_value")),
]


def _get(data: dict, path: tuple[str, ...]):
    value = data
    for key in path:
        value = (value or {}).get(key)
    return value


def diff_business_plans(previous: dict | None, current: dict) -> list[dict]:
    """Deterministic list of changes between two business plan versions."""

    if not previous:
        return []

    changes: list[dict] = []

    if previous.get("title") != current.get("title"):
        changes.append({"section": "Title", "type": "changed", "before": previous.get("title"), "after": current.get("title")})

    for label, path in TEXT_FIELDS:
        before, after = _get(previous, path) or "", _get(current, path) or ""
        if before.strip() != after.strip():
            changes.append({"section": label, "type": "changed", "before": before, "after": after})

    for label, path in BUSINESS_DIFF_FIELDS:
        before = _get(previous, path) or []
        after = _get(current, path) or []
        before_keys = {item.casefold(): item for item in before}
        after_keys = {item.casefold(): item for item in after}
        for key, item in after_keys.items():
            if key not in before_keys:
                changes.append({"section": label, "type": "added", "item": item})
        for key, item in before_keys.items():
            if key not in after_keys:
                changes.append({"section": label, "type": "removed", "item": item})

    def groups(data):
        return {
            group["name"].casefold(): group
            for group in (_get(data, ("deliverables", "capability_groups")) or [])
        }

    before_groups, after_groups = groups(previous), groups(current)
    for key, group in after_groups.items():
        if key not in before_groups:
            changes.append({"section": "Capabilities", "type": "added", "item": group["name"]})
        else:
            old = {f.casefold() for f in before_groups[key].get("features", [])}
            for feature in group.get("features", []):
                if feature.casefold() not in old:
                    changes.append({"section": f"Capability: {group['name']}", "type": "added", "item": feature})
            new = {f.casefold() for f in group.get("features", [])}
            for feature in before_groups[key].get("features", []):
                if feature.casefold() not in new:
                    changes.append({"section": f"Capability: {group['name']}", "type": "removed", "item": feature})
    for key, group in before_groups.items():
        if key not in after_groups:
            changes.append({"section": "Capabilities", "type": "removed", "item": group["name"]})

    def bucket_map(data):
        mapping = {}
        for bucket in PRIORITY_BUCKETS:
            for item in _get(data, ("priorities", bucket)) or []:
                mapping[item.casefold()] = (bucket, item)
        return mapping

    before_priority, after_priority = bucket_map(previous), bucket_map(current)
    for key, (bucket, item) in after_priority.items():
        if key not in before_priority:
            changes.append({"section": "Priorities", "type": "added", "item": item, "after": PRIORITY_LABELS[bucket]})
        elif before_priority[key][0] != bucket:
            changes.append({
                "section": "Priorities",
                "type": "reprioritized",
                "item": item,
                "before": PRIORITY_LABELS[before_priority[key][0]],
                "after": PRIORITY_LABELS[bucket],
            })
    for key, (bucket, item) in before_priority.items():
        if key not in after_priority:
            changes.append({"section": "Priorities", "type": "removed", "item": item, "before": PRIORITY_LABELS[bucket]})

    return changes


# ---------------------------------------------------------------------------
# Requirements specification
# ---------------------------------------------------------------------------

Priority = Literal["must", "should", "could", "wont"]
ReqStatus = Literal["confirmed", "assumption"]

ID_PATTERN = re.compile(r"^[A-Z]{2,4}-[A-Z0-9]{1,8}$")


def _norm_priority(value):
    if isinstance(value, str):
        lowered = value.strip().lower().replace("-", "_").replace(" ", "_")
        for key in ("must", "should", "could", "wont", "won't"):
            if lowered.startswith(key):
                return "wont" if key in {"wont", "won't"} else key
    return "should"


def _norm_status(value):
    if isinstance(value, str) and value.strip().lower() in {"confirmed", "assumption"}:
        return value.strip().lower()
    return "assumption"


class Introduction(_Model):
    purpose: str = Field(default="", max_length=LONG)
    business_context: str = Field(default="", max_length=LONG)
    product_scope: str = Field(default="", max_length=LONG)


class Stakeholder(_Model):
    name: str = Field(min_length=1, max_length=SHORT)
    description: str = Field(default="", max_length=LONG)


class UserRole(_Model):
    role: str = Field(min_length=1, max_length=SHORT)
    description: str = Field(default="", max_length=LONG)
    permissions: list[str] = Field(default_factory=list)

    @field_validator("permissions", mode="before")
    @classmethod
    def _lists(cls, value):
        return _clean_list(value, 40)


class BusinessObjective(_Model):
    id: str = Field(min_length=1, max_length=20)
    objective: str = Field(min_length=1, max_length=LONG)


class Capability(_Model):
    id: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=SHORT)
    objective_ids: list[str] = Field(default_factory=list)


class FunctionalRequirement(_Model):
    id: str = Field(min_length=1, max_length=20)
    title: str = Field(min_length=1, max_length=SHORT)
    description: str = Field(default="", max_length=LONG)
    rationale: str = Field(default="", max_length=LONG)
    priority: Priority = "should"
    stakeholders: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    capability_id: str | None = Field(default=None, max_length=20)
    status: ReqStatus = "confirmed"

    @field_validator("priority", mode="before")
    @classmethod
    def _priority(cls, value):
        return _norm_priority(value)

    @field_validator("status", mode="before")
    @classmethod
    def _status(cls, value):
        return _norm_status(value)

    @field_validator("stakeholders", "acceptance_criteria", "dependencies", mode="before")
    @classmethod
    def _lists(cls, value):
        return _clean_list(value, 40)


class NonFunctionalRequirement(_Model):
    id: str = Field(min_length=1, max_length=20)
    category: str = Field(default="General", max_length=80)
    title: str = Field(min_length=1, max_length=SHORT)
    description: str = Field(default="", max_length=LONG)
    measure: str | None = Field(default=None, max_length=1000)
    priority: Priority = "should"
    status: ReqStatus = "assumption"
    acceptance_criteria: list[str] = Field(default_factory=list)

    @field_validator("priority", mode="before")
    @classmethod
    def _priority(cls, value):
        return _norm_priority(value)

    @field_validator("status", mode="before")
    @classmethod
    def _status(cls, value):
        return _norm_status(value)

    @field_validator("acceptance_criteria", mode="before")
    @classmethod
    def _lists(cls, value):
        return _clean_list(value, 20)


class AcceptanceCriterion(_Model):
    id: str = Field(min_length=1, max_length=20)
    text: str = Field(min_length=1, max_length=2000)


class UserStory(_Model):
    id: str = Field(min_length=1, max_length=20)
    role: str = Field(min_length=1, max_length=SHORT)
    capability: str = Field(min_length=1, max_length=1000)
    benefit: str = Field(min_length=1, max_length=1000)
    requirement_ids: list[str] = Field(default_factory=list)
    acceptance_criteria: list[AcceptanceCriterion] = Field(default_factory=list, max_length=30)

    @property
    def sentence(self) -> str:
        return f"As a {self.role}, I want {self.capability}, so that {self.benefit}."


class BusinessWorkflow(_Model):
    id: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=SHORT)
    actors: list[str] = Field(default_factory=list)
    main_flow: list[str] = Field(default_factory=list)
    alternative_flows: list[str] = Field(default_factory=list)
    exception_flows: list[str] = Field(default_factory=list)
    business_rules: list[str] = Field(default_factory=list)

    @field_validator("actors", "main_flow", "alternative_flows", "exception_flows", "business_rules", mode="before")
    @classmethod
    def _lists(cls, value):
        return _clean_list(value, 40)


class BusinessRule(_Model):
    id: str = Field(min_length=1, max_length=20)
    rule: str = Field(min_length=1, max_length=2000)


class DataRequirement(_Model):
    entity: str = Field(min_length=1, max_length=SHORT)
    description: str = Field(default="", max_length=2000)
    key_attributes: list[str] = Field(default_factory=list)

    @field_validator("key_attributes", mode="before")
    @classmethod
    def _lists(cls, value):
        return _clean_list(value, 40)


class Risk(_Model):
    risk: str = Field(min_length=1, max_length=2000)
    impact: str = Field(default="", max_length=1000)
    mitigation: str = Field(default="", max_length=2000)


class Assumption(_Model):
    id: str = Field(min_length=1, max_length=20)
    text: str = Field(min_length=1, max_length=2000)


class OpenQuestion(_Model):
    id: str = Field(min_length=1, max_length=20)
    question: str = Field(min_length=1, max_length=2000)
    impact: str = Field(default="", max_length=1000)


class RequirementsDocument(_Model):
    introduction: Introduction = Field(default_factory=Introduction)
    stakeholders: list[Stakeholder] = Field(default_factory=list, max_length=40)
    user_roles: list[UserRole] = Field(default_factory=list, max_length=40)
    business_objectives: list[BusinessObjective] = Field(default_factory=list, max_length=40)
    capabilities: list[Capability] = Field(default_factory=list, max_length=60)
    functional_requirements: list[FunctionalRequirement] = Field(default_factory=list, max_length=300)
    non_functional_requirements: list[NonFunctionalRequirement] = Field(default_factory=list, max_length=150)
    user_stories: list[UserStory] = Field(default_factory=list, max_length=300)
    workflows: list[BusinessWorkflow] = Field(default_factory=list, max_length=60)
    business_rules: list[BusinessRule] = Field(default_factory=list, max_length=150)
    data_requirements: list[DataRequirement] = Field(default_factory=list, max_length=80)
    external_interactions: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    risks: list[Risk] = Field(default_factory=list, max_length=60)
    assumptions: list[Assumption] = Field(default_factory=list, max_length=100)
    open_questions: list[OpenQuestion] = Field(default_factory=list, max_length=100)

    @field_validator("external_interactions", "constraints", "dependencies", mode="before")
    @classmethod
    def _lists(cls, value):
        return _clean_list(value, 60)


class ScopeChange(_Model):
    material: bool = False
    explanation: str = Field(default="", max_length=3000)


class RequirementsTurn(_Model):
    """What the Product Manager returns for a generation or revision."""

    reply: str = Field(min_length=1, max_length=6000)
    document: RequirementsDocument | None = None
    change_summary: list[str] = Field(default_factory=list)
    scope_change: ScopeChange = Field(default_factory=ScopeChange)

    @field_validator("change_summary", mode="before")
    @classmethod
    def _lists(cls, value):
        return _clean_list(value, 30)


def requirements_stats(doc: dict) -> dict:
    frs = doc.get("functional_requirements", [])
    nfrs = doc.get("non_functional_requirements", [])
    stories = doc.get("user_stories", [])
    criteria = (
        sum(len(item.get("acceptance_criteria", [])) for item in frs)
        + sum(len(item.get("acceptance_criteria", [])) for item in nfrs)
        + sum(len(item.get("acceptance_criteria", [])) for item in stories)
    )
    return {
        "functional_requirements": len(frs),
        "non_functional_requirements": len(nfrs),
        "user_stories": len(stories),
        "acceptance_criteria": criteria,
        "open_questions": len(doc.get("open_questions", [])),
        "unconfirmed_assumptions": len(doc.get("assumptions", []))
        + sum(1 for item in frs + nfrs if item.get("status") == "assumption"),
        "workflows": len(doc.get("workflows", [])),
        "business_objectives": len(doc.get("business_objectives", [])),
    }


def traceability(doc: dict) -> dict:
    """Business objective → capability → requirement → story → criteria."""

    objectives = doc.get("business_objectives", [])
    capabilities = doc.get("capabilities", [])
    frs = doc.get("functional_requirements", [])
    stories = doc.get("user_stories", [])

    stories_by_fr: dict[str, list[dict]] = {}
    for story in stories:
        for fr_id in story.get("requirement_ids", []):
            stories_by_fr.setdefault(fr_id, []).append(story)

    rows: list[dict] = []
    covered_objectives: set[str] = set()
    for objective in objectives:
        caps = [cap for cap in capabilities if objective["id"] in cap.get("objective_ids", [])]
        if not caps:
            rows.append({"objective_id": objective["id"], "objective": objective["objective"],
                         "capability_id": None, "capability": None, "requirement_id": None,
                         "requirement": None, "story_ids": [], "criteria_count": 0, "covered": False})
            continue
        for cap in caps:
            cap_frs = [fr for fr in frs if fr.get("capability_id") == cap["id"]]
            if not cap_frs:
                rows.append({"objective_id": objective["id"], "objective": objective["objective"],
                             "capability_id": cap["id"], "capability": cap["name"], "requirement_id": None,
                             "requirement": None, "story_ids": [], "criteria_count": 0, "covered": False})
                continue
            for fr in cap_frs:
                linked = stories_by_fr.get(fr["id"], [])
                criteria = len(fr.get("acceptance_criteria", [])) + sum(
                    len(story.get("acceptance_criteria", [])) for story in linked
                )
                covered = bool(criteria)
                if covered:
                    covered_objectives.add(objective["id"])
                rows.append({
                    "objective_id": objective["id"],
                    "objective": objective["objective"],
                    "capability_id": cap["id"],
                    "capability": cap["name"],
                    "requirement_id": fr["id"],
                    "requirement": fr["title"],
                    "story_ids": [story["id"] for story in linked],
                    "criteria_count": criteria,
                    "covered": covered,
                })

    uncovered = [o["id"] for o in objectives if o["id"] not in covered_objectives]
    return {
        "rows": rows,
        "objectives_total": len(objectives),
        "objectives_covered": len(objectives) - len(uncovered),
        "uncovered_objectives": uncovered,
        "requirements_without_stories": [fr["id"] for fr in frs if fr["id"] not in stories_by_fr],
    }


def validate_requirements(doc: dict) -> dict:
    """Structural checks. Errors block approval; warnings are shown."""

    errors: list[str] = []
    warnings: list[str] = []

    frs = doc.get("functional_requirements", [])
    nfrs = doc.get("non_functional_requirements", [])
    stories = doc.get("user_stories", [])
    objectives = doc.get("business_objectives", [])
    capabilities = doc.get("capabilities", [])

    if not frs:
        errors.append("The specification has no functional requirements.")
    if not stories:
        errors.append("The specification has no user stories.")
    if not objectives:
        errors.append("No business objectives are listed, so traceability cannot be checked.")

    seen: dict[str, str] = {}
    groups = [
        ("business objective", objectives),
        ("capability", capabilities),
        ("functional requirement", frs),
        ("non-functional requirement", nfrs),
        ("user story", stories),
        ("workflow", doc.get("workflows", [])),
        ("business rule", doc.get("business_rules", [])),
        ("assumption", doc.get("assumptions", [])),
        ("open question", doc.get("open_questions", [])),
    ]
    for kind, items in groups:
        for item in items:
            identifier = item.get("id")
            if identifier in seen:
                errors.append(f"Duplicate ID {identifier} ({seen[identifier]} and {kind}).")
            else:
                seen[identifier] = kind
    for story in stories:
        for criterion in story.get("acceptance_criteria", []):
            if criterion["id"] in seen:
                errors.append(f"Duplicate ID {criterion['id']} (acceptance criterion).")
            else:
                seen[criterion["id"]] = "acceptance criterion"

    objective_ids = {o["id"] for o in objectives}
    capability_ids = {c["id"] for c in capabilities}
    fr_ids = {fr["id"] for fr in frs}

    for cap in capabilities:
        for objective_id in cap.get("objective_ids", []):
            if objective_id not in objective_ids:
                errors.append(f"Capability {cap['id']} refers to unknown objective {objective_id}.")
    for fr in frs:
        if not fr.get("acceptance_criteria"):
            errors.append(f"{fr['id']} has no acceptance criteria.")
        if fr.get("capability_id") and fr["capability_id"] not in capability_ids:
            errors.append(f"{fr['id']} refers to unknown capability {fr['capability_id']}.")
        if not fr.get("capability_id"):
            warnings.append(f"{fr['id']} is not linked to a business capability.")
        for dependency in fr.get("dependencies", []):
            if re.fullmatch(r"FR-[A-Z0-9]+", dependency) and dependency not in fr_ids:
                warnings.append(f"{fr['id']} depends on unknown requirement {dependency}.")
    for story in stories:
        if not story.get("acceptance_criteria"):
            errors.append(f"{story['id']} has no acceptance criteria.")
        if not story.get("requirement_ids"):
            warnings.append(f"{story['id']} is not linked to a functional requirement.")
        for fr_id in story.get("requirement_ids", []):
            if fr_id not in fr_ids:
                errors.append(f"{story['id']} refers to unknown requirement {fr_id}.")
    for nfr in nfrs:
        if nfr.get("status") == "confirmed" and not nfr.get("measure"):
            warnings.append(f"{nfr['id']} is marked confirmed but has no measurable target.")

    trace = traceability(doc)
    for objective_id in trace["uncovered_objectives"]:
        warnings.append(f"Business objective {objective_id} is not covered by any requirement with acceptance criteria.")
    if trace["requirements_without_stories"]:
        warnings.append(
            "Requirements without user stories: " + ", ".join(trace["requirements_without_stories"][:20])
        )

    coverage = (
        "complete"
        if objectives and not trace["uncovered_objectives"]
        else ("partial" if trace["objectives_covered"] else "none")
    )

    return {"errors": errors, "warnings": warnings, "coverage": coverage}


def diff_requirements(previous: dict | None, current: dict) -> list[dict]:
    if not previous:
        return []
    changes: list[dict] = []
    sections = [
        ("Functional requirements", "functional_requirements", "title"),
        ("Non-functional requirements", "non_functional_requirements", "title"),
        ("User stories", "user_stories", "capability"),
        ("Workflows", "workflows", "name"),
        ("Business rules", "business_rules", "rule"),
        ("Assumptions", "assumptions", "text"),
        ("Open questions", "open_questions", "question"),
    ]
    for label, key, title in sections:
        before = {item["id"]: item for item in previous.get(key, [])}
        after = {item["id"]: item for item in current.get(key, [])}
        for identifier, item in after.items():
            if identifier not in before:
                changes.append({"section": label, "type": "added", "item": f"{identifier} {item.get(title, '')}".strip()})
            elif item != before[identifier]:
                changes.append({"section": label, "type": "changed", "item": f"{identifier} {item.get(title, '')}".strip()})
        for identifier, item in before.items():
            if identifier not in after:
                changes.append({"section": label, "type": "removed", "item": f"{identifier} {item.get(title, '')}".strip()})
    return changes


# ---------------------------------------------------------------------------
# Markdown rendering (artifacts handed to downstream agents)
# ---------------------------------------------------------------------------


def _bullets(items, empty="- (none)") -> str:
    return "\n".join(f"- {item}" for item in items) if items else empty


def _cell(value) -> str:
    return str(value or "").replace("|", "\\|").replace("\n", " ")


def render_business_plan_markdown(plan: dict, version: int, approved_at: str | None = None) -> str:
    ctx = plan.get("business_context", {})
    scope = plan.get("scope", {})
    deliverables = plan.get("deliverables", {})
    assumptions = plan.get("assumptions", {})
    priorities = plan.get("priorities", {})

    capability_text = "\n\n".join(
        f"### {group['name']}\n\n{group.get('description', '')}\n\n{_bullets(group.get('features', []))}"
        for group in deliverables.get("capability_groups", [])
    ) or "(none)"
    phases = "\n".join(
        f"{index}. **{phase['name']}** — {'; '.join(phase.get('goals', []))}"
        for index, phase in enumerate(deliverables.get("delivery_phases", []), start=1)
    ) or "(none)"

    status = f"Approved {approved_at}" if approved_at else "Draft"
    return f"""# Business Plan — {plan.get('title', '')}

Version {version} · {status}

## Business context

**Problem statement.** {ctx.get('problem_statement', '')}

**Business objective.** {ctx.get('business_objective', '')}

**Expected business value.** {ctx.get('expected_value', '')}

**Target users.**
{_bullets(ctx.get('target_users', []))}

**Stakeholders.**
{_bullets(ctx.get('stakeholders', []))}

## Scope

### In scope
{_bullets(scope.get('in_scope', []))}

### Out of scope
{_bullets(scope.get('out_of_scope', []))}

### Key business workflows
{_bullets(scope.get('workflows', []))}

### Business rules
{_bullets(scope.get('business_rules', []))}

### Constraints
{_bullets(scope.get('constraints', []))}

## Proposed deliverables

{capability_text}

### Expected outcomes
{_bullets(deliverables.get('expected_outcomes', []))}

### Delivery phases
{phases}

### Business acceptance criteria
{_bullets(deliverables.get('acceptance_criteria', []))}

## Assumptions and questions

### Confirmed assumptions
{_bullets(assumptions.get('confirmed', []))}

### Assumptions to confirm
{_bullets(assumptions.get('to_confirm', []))}

### Open questions
{_bullets(assumptions.get('open_questions', []))}

### Risks
{_bullets(assumptions.get('risks', []))}

### Dependencies
{_bullets(assumptions.get('dependencies', []))}

## Priorities

| Must have | Should have | Could have | Future scope |
| --- | --- | --- | --- |
| {'<br>'.join(map(_cell, priorities.get('must_have', [])))} | {'<br>'.join(map(_cell, priorities.get('should_have', [])))} | {'<br>'.join(map(_cell, priorities.get('could_have', [])))} | {'<br>'.join(map(_cell, priorities.get('future_scope', [])))} |
"""


def render_srs_markdown(doc: dict, *, title: str, version: int, business_plan_version: int, approved_at: str | None = None) -> str:
    intro = doc.get("introduction", {})
    stats = requirements_stats(doc)
    trace = traceability(doc)
    status = f"Approved {approved_at}" if approved_at else "Draft for review"

    def table(headers, rows):
        head = "| " + " | ".join(headers) + " |\n| " + " | ".join("---" for _ in headers) + " |\n"
        return head + "\n".join("| " + " | ".join(_cell(c) for c in row) + " |" for row in rows) if rows else "(none)"

    frs = "\n\n".join(
        f"### {fr['id']} — {fr['title']}\n\n"
        f"- **Priority:** {fr['priority']} · **Status:** {fr['status']}"
        f"{' · **Capability:** ' + fr['capability_id'] if fr.get('capability_id') else ''}\n"
        f"- **Stakeholders:** {', '.join(fr.get('stakeholders', [])) or '—'}\n"
        f"- **Dependencies:** {', '.join(fr.get('dependencies', [])) or '—'}\n\n"
        f"{fr.get('description', '')}\n\n*Rationale:* {fr.get('rationale', '')}\n\n"
        f"**Acceptance criteria**\n{_bullets(fr.get('acceptance_criteria', []))}"
        for fr in doc.get("functional_requirements", [])
    ) or "(none)"

    stories = "\n\n".join(
        f"### {story['id']}\n\nAs a {story['role']}, I want {story['capability']}, so that {story['benefit']}.\n\n"
        f"Requirements: {', '.join(story.get('requirement_ids', [])) or '—'}\n\n"
        + _bullets([f"{ac['id']}: {ac['text']}" for ac in story.get("acceptance_criteria", [])])
        for story in doc.get("user_stories", [])
    ) or "(none)"

    workflows = "\n\n".join(
        f"### {wf['id']} — {wf['name']}\n\nActors: {', '.join(wf.get('actors', [])) or '—'}\n\n"
        f"**Main flow**\n" + "\n".join(f"{i}. {step}" for i, step in enumerate(wf.get("main_flow", []), 1))
        + f"\n\n**Alternative flows**\n{_bullets(wf.get('alternative_flows', []))}"
        + f"\n\n**Exception flows**\n{_bullets(wf.get('exception_flows', []))}"
        + f"\n\n**Business rules**\n{_bullets(wf.get('business_rules', []))}"
        for wf in doc.get("workflows", [])
    ) or "(none)"

    return f"""# Software Requirements Specification — {title}

Requirements version {version} · based on business plan version {business_plan_version} · {status}

| Functional | Non-functional | User stories | Acceptance criteria | Open questions | Unconfirmed assumptions |
| --- | --- | --- | --- | --- | --- |
| {stats['functional_requirements']} | {stats['non_functional_requirements']} | {stats['user_stories']} | {stats['acceptance_criteria']} | {stats['open_questions']} | {stats['unconfirmed_assumptions']} |

## 1. Introduction

**Purpose.** {intro.get('purpose', '')}

**Business context.** {intro.get('business_context', '')}

**Product scope.** {intro.get('product_scope', '')}

## 2. Stakeholders and user roles

{table(['Stakeholder', 'Description'], [[s['name'], s.get('description', '')] for s in doc.get('stakeholders', [])])}

{table(['Role', 'Description', 'Permissions'], [[r['role'], r.get('description', ''), '; '.join(r.get('permissions', []))] for r in doc.get('user_roles', [])])}

## 3. Business objectives and capabilities

{table(['ID', 'Objective'], [[o['id'], o['objective']] for o in doc.get('business_objectives', [])])}

{table(['ID', 'Capability', 'Objectives'], [[c['id'], c['name'], ', '.join(c.get('objective_ids', []))] for c in doc.get('capabilities', [])])}

## 4. Functional requirements

{frs}

## 5. Non-functional requirements

{table(['ID', 'Category', 'Requirement', 'Measure', 'Priority', 'Status'], [[n['id'], n.get('category', ''), f"{n['title']}: {n.get('description', '')}", n.get('measure') or 'To be confirmed', n['priority'], n['status']] for n in doc.get('non_functional_requirements', [])])}

## 6. User stories

{stories}

## 7. Business workflows

{workflows}

## 8. Business rules

{table(['ID', 'Rule'], [[r['id'], r['rule']] for r in doc.get('business_rules', [])])}

## 9. Data requirements (business level)

{table(['Entity', 'Description', 'Key attributes'], [[d['entity'], d.get('description', ''), ', '.join(d.get('key_attributes', []))] for d in doc.get('data_requirements', [])])}

## 10. External interactions, constraints and dependencies

**External interactions**
{_bullets(doc.get('external_interactions', []))}

**Constraints**
{_bullets(doc.get('constraints', []))}

**Dependencies**
{_bullets(doc.get('dependencies', []))}

## 11. Risks

{table(['Risk', 'Impact', 'Mitigation'], [[r['risk'], r.get('impact', ''), r.get('mitigation', '')] for r in doc.get('risks', [])])}

## 12. Assumptions requiring confirmation

{table(['ID', 'Assumption'], [[a['id'], a['text']] for a in doc.get('assumptions', [])])}

## 13. Open questions (unresolved business decisions)

{table(['ID', 'Question', 'Impact'], [[q['id'], q['question'], q.get('impact', '')] for q in doc.get('open_questions', [])])}

## 14. Traceability

Objectives covered: {trace['objectives_covered']} of {trace['objectives_total']}.

{table(['Objective', 'Capability', 'Requirement', 'User stories', 'Criteria'], [[r['objective_id'], r['capability_id'] or '—', r['requirement_id'] or '—', ', '.join(r['story_ids']) or '—', r['criteria_count']] for r in trace['rows']])}
"""
