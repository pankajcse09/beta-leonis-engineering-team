"""Fake Claude Code CLI used by the Beta Leonis test-suite.

It never contacts any service. It mimics the subset of the CLI that
Beta Leonis relies on: ``--version``, ``auth status --json`` and an
interactive session driven by simple line commands.
"""

import glob
import json
import os
import re
import sys


def write_result(task_id, mode):
    path = os.path.join(".beta-leonis", "tasks", task_id, "RESULT.md")
    status = (
        "BETA-LEONIS-STATUS: COMPLETE"
        if mode.startswith("complete")
        else "BETA-LEONIS-STATUS: BLOCKED: missing database credentials"
    )
    folder = os.path.dirname(path)
    first = not glob.glob(os.path.join(folder, "RESULT-attempt-*"))
    # Reported on the first attempt only, as if the rework fixed it.
    finding = {
        "complete-code-finding": "CODE HIGH: total is wrong in app.py",
        "complete-design-finding": "DESIGN MEDIUM: orders need their own table",
    }.get(mode) if first and task_id.endswith("-review") else None
    owasp = "".join("BETA-LEONIS-OWASP: A%02d PASS\n" % number for number in range(1, 11))
    risk = {
        "complete-secret": "BETA-LEONIS-RISK: LOW\n",
        "complete-owasp": "BETA-LEONIS-RISK: LOW\n",
        "complete-change-request": "BETA-LEONIS-CHANGE-REQUEST: Export orders as CSV\nBETA-LEONIS-RISK: LOW\n",
        "complete-change": "BETA-LEONIS-RISK: LOW\n",
        "complete-code-finding": "BETA-LEONIS-RISK: %s\n" % ("HIGH" if first else "LOW"),
        "complete-design-finding": "BETA-LEONIS-RISK: MEDIUM\n",
        "complete": "BETA-LEONIS-RISK: LOW\n",
        "complete-edits": "BETA-LEONIS-RISK: LOW\n",
        "complete-high-risk": "BETA-LEONIS-RISK: HIGH: SQL injection in the search endpoint\n",
    }.get(mode, "") + owasp
    if finding:
        risk = "BETA-LEONIS-FINDING: %s\n" % finding + risk
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("# Result for %s\n\nDid the work.\n\n%s%s\n" % (task_id, risk, status))


def _envelope(text, is_error=False):
    print(json.dumps({"type": "result", "subtype": "error" if is_error else "success",
                      "is_error": is_error, "result": text, "session_id": "fake"}))
    return 0


def _json_after(prompt, marker):
    match = re.search(re.escape(marker) + r"[^:\n]*JSON: (\{.*\})\s*$", prompt, re.MULTILINE)
    return json.loads(match.group(1)) if match else None


def _business_plan(users):
    must = ["Employee records", "Department management"]
    should, could, future = ["Reporting"], [], ["Payroll integration"]
    in_scope = ["Manage employee records", "Manage departments"]
    for message in users:
        for item in re.findall(r"(?im)\badd:\s*(.+)$", message):
            item = item.strip()
            if item not in must:
                must.append(item)
                in_scope.append(item)
        for item in re.findall(r"(?im)\bremove:\s*(.+)$", message):
            item = item.strip()
            for bucket in (must, should, could, future, in_scope):
                if item in bucket:
                    bucket.remove(item)
        for item, target in re.findall(r"(?im)\bpriority:\s*(.+?)\s*->\s*(must|should|could|future)\s*$", message):
            item = item.strip()
            for bucket in (must, should, could, future):
                if item in bucket:
                    bucket.remove(item)
            {"must": must, "should": should, "could": could, "future": future}[target].append(item)
    return {
        "title": "Employee Management",
        "business_context": {
            "problem_statement": "HR tracks employees in spreadsheets.",
            "business_objective": "Give HR one place to manage employees and departments.",
            "expected_value": "Less manual work and accurate employee data.",
            "target_users": ["HR administrators", "Managers"],
            "stakeholders": ["HR director"],
        },
        "scope": {"in_scope": in_scope, "out_of_scope": ["Payroll processing"],
                  "workflows": ["HR onboards a new employee"], "business_rules": ["Only HR can delete employees"],
                  "constraints": ["Employee data is confidential"]},
        "deliverables": {
            "capability_groups": [{"name": "Workforce records", "description": "Core records", "features": list(must)}],
            "expected_outcomes": ["Single source of employee truth"],
            "delivery_phases": [{"name": "Phase 1", "goals": ["Core records"]}],
            "acceptance_criteria": ["HR can add, edit and archive employees"],
        },
        "assumptions": {"confirmed": [], "to_confirm": ["Around 200 employees"], "open_questions": [],
                        "risks": ["Data quality of the spreadsheet import"], "dependencies": []},
        "priorities": {"must_have": must, "should_have": should, "could_have": could, "future_scope": future},
    }


def _requirements(plan, extra=None, invalid=False):
    features = list(plan["priorities"]["must_have"]) + list(extra or [])
    frs, stories = [], []
    for index, feature in enumerate(features, start=1):
        frs.append({"id": "FR-%03d" % index, "title": feature, "description": "The system supports %s." % feature,
                    "rationale": "Business objective BO-1", "priority": "must", "stakeholders": ["HR administrators"],
                    "acceptance_criteria": ["%s works for HR" % feature], "dependencies": [],
                    "capability_id": "CAP-1", "status": "confirmed"})
        stories.append({"id": "US-%03d" % index, "role": "HR administrator", "capability": "to use %s" % feature,
                        "benefit": "HR saves time", "requirement_ids": ["FR-999" if invalid else "FR-%03d" % index],
                        "acceptance_criteria": [{"id": "AC-%03d" % index, "text": "Given HR, when using %s, then it works" % feature}]})
    return {
        "introduction": {"purpose": "SRS", "business_context": plan["business_context"]["problem_statement"],
                         "product_scope": "Initial release"},
        "stakeholders": [{"name": "HR director", "description": "Sponsor"}],
        "user_roles": [{"role": "HR administrator", "description": "Manages employees", "permissions": ["delete employees"]}],
        "business_objectives": [{"id": "BO-1", "objective": plan["business_context"]["business_objective"]}],
        "capabilities": [{"id": "CAP-1", "name": "Workforce records", "objective_ids": ["BO-1"]}],
        "functional_requirements": frs,
        "non_functional_requirements": [{"id": "NFR-001", "category": "Security and privacy", "title": "Confidentiality",
                                         "description": "Only authorised roles see employee data.", "measure": None,
                                         "priority": "must", "status": "assumption", "acceptance_criteria": []}],
        "user_stories": stories,
        "workflows": [{"id": "WF-1", "name": "Onboarding", "actors": ["HR administrator"], "main_flow": ["Create record"],
                       "alternative_flows": [], "exception_flows": ["Duplicate employee"], "business_rules": ["BR-1"]}],
        "business_rules": [{"id": "BR-1", "rule": "Only HR administrators can delete employees"}],
        "data_requirements": [{"entity": "Employee", "description": "A person employed", "key_attributes": ["name"]}],
        "external_interactions": [], "constraints": ["Confidential data"], "dependencies": [],
        "risks": [{"risk": "Data quality", "impact": "medium", "mitigation": "Validate import"}],
        "assumptions": [{"id": "AS-1", "text": "Around 200 employees"}],
        "open_questions": [{"id": "OQ-1", "question": "Required availability?", "impact": "NFR targets"}],
    }


def headless(argv):
    if "--tools" not in argv or argv[argv.index("--tools") + 1] != "":
        return _envelope("tools were not disabled", is_error=True)
    if "ANTHROPIC_API_KEY" in os.environ:
        return _envelope("api key leaked into environment", is_error=True)
    prompt = sys.stdin.read()
    kind = (re.search(r"BETA-LEONIS-JOB: (\w+)", prompt) or [None, ""])[1]
    if "FAKE-SLOW" in prompt:
        import time
        time.sleep(1.5)

    if kind == "business_turn":
        users = [json.loads(item) for item in re.findall(r'^USER: (".*")$', prompt, re.MULTILINE)]
        latest = users[-1] if users else ""
        if "FAKE-ALWAYS-BAD" in latest or ("FAKE-BAD-JSON" in latest and "CORRECTION REQUIRED" not in prompt):
            return _envelope("Sure! Here is your plan without JSON.")
        if "FAKE-ASK" in latest and "FORCE-PLAN: yes" not in prompt:
            return _envelope(json.dumps({"reply": "A few questions first.", "plan": None, "change_summary": [],
                                         "questions": [{"question": "Who approves leave?", "reason": "Affects workflows"}]}))
        has_plan = "CURRENT BUSINESS PLAN (version" in prompt
        return _envelope(json.dumps({
            "reply": "Here is the refined plan. Do you need further refinement?",
            "questions": [], "plan": _business_plan(users),
            "change_summary": ["Applied your feedback"] if has_plan else [],
        }))

    if kind in {"requirements_generate", "requirements_revise"}:
        plan = _json_after(prompt, "APPROVED BUSINESS PLAN")
        invalid = any("FAKE-INVALID-REQS" in f for f in plan["priorities"]["must_have"])
        if kind == "requirements_generate":
            return _envelope(json.dumps({"reply": "Requirements generated.", "change_summary": [],
                                         "scope_change": {"material": False, "explanation": ""},
                                         "document": _requirements(plan, invalid=invalid)}))
        feedback = json.loads(re.search(r'^LATEST USER FEEDBACK: (".*")$', prompt, re.MULTILINE).group(1))
        if "SCOPE" in feedback:
            return _envelope(json.dumps({"reply": "That changes the business scope.", "document": None,
                                         "change_summary": [], "scope_change": {
                                             "material": True, "explanation": "Payroll is out of scope in the business plan."}}))
        current = _json_after(prompt, "CURRENT REQUIREMENTS")
        extra = [fr["title"] for fr in current["functional_requirements"]
                 if fr["title"] not in plan["priorities"]["must_have"]]
        extra += [item.strip() for item in re.findall(r"(?i)add requirement:\s*(.+)", feedback)]
        return _envelope(json.dumps({"reply": "Requirements revised.", "change_summary": ["Applied feedback"],
                                     "scope_change": {"material": False, "explanation": ""},
                                     "document": _requirements(plan, extra=extra, invalid=invalid)}))

    return _envelope("unknown job", is_error=True)


def main(argv):
    if "-p" in argv:
        return headless(argv)

    if argv[:1] == ["--version"]:
        print("9.9.9 (Fake Claude Code)")
        return 0

    if argv[:2] == ["auth", "status"]:
        print(json.dumps({
            "loggedIn": True,
            "authMethod": "claude.ai",
            "apiProvider": "firstParty",
            "subscriptionType": "pro",
            "email": "private@example.invalid",
            "orgId": "secret-org",
        }))
        return 0

    print("FAKE CLAUDE READY", flush=True)
    print("TTY=%s" % sys.stdin.isatty(), flush=True)
    print("APIKEY=%s" % ("present" if "ANTHROPIC_API_KEY" in os.environ else "absent"), flush=True)
    print("ARGS=%s" % json.dumps(argv[:6]), flush=True)

    # Unattended behaviour for automatic-chain tests: a ".fake-auto" file in
    # the workspace makes the fake agent write RESULT.md for its task with
    # the given status line, then wait at the prompt like Claude Code does.
    if os.path.exists(".fake-auto"):
        with open(".fake-auto", encoding="utf-8") as handle:
            mode = handle.read().strip().lower()
        match = re.search(r"\.beta-leonis/tasks/([A-Za-z0-9_-]+)/", " ".join(argv))
        if match and mode in {"complete", "complete-high-risk", "complete-no-risk", "complete-edits", "complete-secret", "complete-code-finding", "complete-design-finding", "complete-owasp", "complete-change", "complete-change-request", "blocked"}:
            if mode == "complete-edits":
                with open("app.py", "a", encoding="utf-8") as handle:
                    handle.write("# edited by %s\n" % match.group(1))
            if mode == "complete-secret":
                with open("settings.py", "w", encoding="utf-8") as handle:
                    handle.write("KEY = '%s'\n" % ("AK" + "IA" + "ABCDEFGHIJKLMNOP"))
            if mode == "complete-owasp" and match.group(1).endswith("-impl"):
                with open("db.py", "w", encoding="utf-8") as handle:
                    handle.write("db.execute(f\"SELECT * FROM t WHERE id={x}\")\n")
            if mode == "complete-change":
                srs = os.path.join(".beta-leonis", "approved", "SRS.md")
                target = srs if os.path.exists(srs) else os.path.join("docs", "requirements", "requirements.md")
                with open(target, "a", encoding="utf-8") as handle:
                    handle.write("Guests can check out without an account.\n")
            write_result(match.group(1), mode)
            print("AUTO RESULT WRITTEN %s" % mode, flush=True)

    while True:
        try:
            line = input("fake> ").strip()
        except EOFError:
            return 0

        if line == "write-plan":
            plan = {
                "tasks": [
                    {"task_id": "req", "title": "Gather requirements", "description": "Write requirements and acceptance criteria.", "assigned_agent_id": "product_manager", "depends_on": [], "risk_level": "low"},
                    {"task_id": "arch", "title": "Design architecture", "description": "Design architecture, data model and APIs.", "assigned_agent_id": "solution_architect", "depends_on": ["req"], "risk_level": "medium"},
                    {"task_id": "impl", "title": "Implement service", "description": "Implement the service with unit tests.", "assigned_agent_id": "developer", "depends_on": ["arch"], "risk_level": "high"},
                    {"task_id": "review", "title": "Review code", "description": "Review the code for security and quality.", "assigned_agent_id": "code_reviewer", "depends_on": ["impl"], "risk_level": "medium"},
                    {"task_id": "qa", "title": "Test service", "description": "Write and run automated tests.", "assigned_agent_id": "qa_engineer", "depends_on": ["impl"], "risk_level": "medium"},
                    {"task_id": "ops", "title": "Prepare Docker build", "description": "Write Dockerfile and CI configuration.", "assigned_agent_id": "devops_engineer", "depends_on": ["review", "qa"], "risk_level": "high"},
                ]
            }
            with open("plan.json", "w", encoding="utf-8") as handle:
                json.dump(plan, handle)
            print("PLAN WRITTEN", flush=True)

        elif line == "write-result":
            for task_md in glob.glob(".beta-leonis/tasks/*/TASK.md"):
                result = os.path.join(os.path.dirname(task_md), "RESULT.md")
                with open(result, "w", encoding="utf-8") as handle:
                    handle.write("# Result\n\nDid the work.\n")
            print("RESULT WRITTEN", flush=True)

        elif line == "write-result-complete":
            for task_md in glob.glob(".beta-leonis/tasks/*/TASK.md"):
                write_result(os.path.basename(os.path.dirname(task_md)), "complete")
            print("RESULT WRITTEN", flush=True)

        elif line == "exit":
            print("BYE", flush=True)
            return 0

        elif line:
            print("ECHO %s" % line, flush=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
