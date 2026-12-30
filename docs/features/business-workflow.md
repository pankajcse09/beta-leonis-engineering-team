# Business-first workflow

Starts from a business need instead of a technical specification, with two
approvals. The [README](../../README.md#business-first-workflow) explains each
stage and page.

1. A conversation produces versions of a business plan.
2. **Gate 1:** you approve the latest version. This creates and approves the
   engineering plan and starts the Product Manager.
3. The Product Manager generates the requirements. You review and refine them.
4. **Gate 2:** you approve the requirements. The approved package is written to
   `.beta-leonis/approved/` and the automatic chain starts.

## Code

| What | Where |
| --- | --- |
| Workflow and both gates | `orchestration/business_service.py` |
| Formats and validation | `orchestration/business_models.py` |
| Prompts | `orchestration/business_prompts.py` |
| Claude calls (print mode, no tools) | `integrations/claude_headless.py` |
| Storage | `memory/business_store.py` |
| Routes | `api/business_routes.py` |
| Pages | `BusinessPlanning.tsx`, `RequirementsReview.tsx` |
| Tests | `tests/integration/test_business_workflow.py`, `tests/unit/test_business_models.py` |

## Keep in mind

- These plans use the `business_gated` mode, which cannot be chosen for Plan
  Builder imports.
- Versions are never rewritten. Approvals use conditional updates in a
  transaction, so a double click cannot approve twice.
- The Product Manager task is handled on the Requirements Review page, not in
  the Execution Queue.
