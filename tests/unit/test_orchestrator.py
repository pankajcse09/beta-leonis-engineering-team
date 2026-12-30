import unittest

from beta_leonis.orchestration.orchestrator import next_step, rework_targets

AGENTS = {
    "req": ("product_manager", []),
    "arch": ("solution_architect", ["req"]),
    "impl": ("developer", ["arch"]),
    "review": ("code_reviewer", ["impl"]),
    "qa": ("qa_engineer", ["impl"]),
    "ops": ("devops_engineer", ["review", "qa"]),
}


def tasks(**statuses):
    return [
        {
            "task_id": key, "title": key, "assigned_agent_id": agent, "depends_on": deps,
            "status": statuses.get(key, "blocked"), "last_error": None, "created_at": "1", "plan_id": "p",
        }
        for key, (agent, deps) in AGENTS.items()
    ]


def plan(**extra):
    return {
        "status": "approved", "workflow_mode": "gated_auto", "requirements_status": "approved",
        "auto_paused_reason": None, **extra,
    }


DONE_TO_IMPL = {"req": "completed", "arch": "completed", "impl": "completed"}


class NextStepTests(unittest.TestCase):
    def check(self, step, owner, kind, task_id=None, actions=()):
        self.assertEqual(
            (step["owner"], step["kind"], step["task_id"], tuple(step["actions"])), (owner, kind, task_id, actions)
        )

    def test_human_gates(self):
        self.check(next_step(plan(status="awaiting_approval"), tasks(), set()), "human", "approve_plan")
        waiting = plan(requirements_status=None)
        self.check(next_step(waiting, tasks(req="queued"), set()), "human", "start_agent", "req", ("start",))
        self.check(next_step(waiting, tasks(req="completed", arch="queued"), set()), "human", "approve_requirements")
        ready = tasks(**DONE_TO_IMPL, review="completed", qa="completed", ops="queued")
        self.check(next_step(plan(), ready, set()), "human", "start_agent", "ops", ("start",))

    def test_agents_run_in_order(self):
        both = tasks(**DONE_TO_IMPL, qa="queued", review="queued")
        self.check(next_step(plan(), both, set()), "agent", "starting", "review")
        running = tasks(**DONE_TO_IMPL, qa="queued", review="running")
        self.check(next_step(plan(), running, {"review"}), "agent", "working", "review")

    def test_stopped_result_waits_for_human(self):
        held = tasks(**DONE_TO_IMPL, qa="queued", review="running")
        step = next_step(plan(auto_paused_reason="review reported HIGH risk: x"), held, set())
        self.check(step, "human", "review_result", "review", ("accept", "send_back"))
        self.assertEqual(step["message"], "review reported HIGH risk: x")
        # A failed task has no result to accept.
        failed = tasks(**DONE_TO_IMPL, qa="queued", review="failed")
        self.check(next_step(plan(), failed, set()), "human", "review_result", "review", ("send_back",))

    def test_paused_finished_and_stuck(self):
        ready = tasks(**DONE_TO_IMPL, review="queued")
        self.check(next_step(plan(auto_paused_reason="Paused by you."), ready, set()), "human", "paused", None, ("resume",))
        self.check(next_step(plan(), tasks(**dict.fromkeys(AGENTS, "completed")), set()), "done", "finished")
        self.check(next_step(plan(), tasks(req="completed", arch="cancelled"), set()), "human", "stuck")

    def test_rework_targets(self):
        items = {task["task_id"]: task for task in tasks(**DONE_TO_IMPL, review="running")}
        ids = [target["task_id"] for target in rework_targets(items["review"], list(items.values()))]
        self.assertEqual(ids, ["impl", "arch", "review"])


if __name__ == "__main__":
    unittest.main()
