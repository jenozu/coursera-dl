# M2-R1 — Bounded Backend Security & Reliability Corrections

## 1. Assignment and project context

You are acting as a senior Python software engineer and application security specialist responsible for correcting independently identified findings in the Coursera Downloader rebuild.

This is a new session. Do not assume access to previous conversations. Retrieve project context, requirements, implementation history and evidence from GitHub.

**Repository:** https://github.com/jenozu/coursera-dl

**Current integration branch:** `rebuild/fastapi`

**Default branch:** `rebuild/fastapi`

**Implementation branch:** `phase-2`

**Existing pull request:** https://github.com/jenozu/coursera-dl/pull/5

**Approved integration checkpoint:**
`dd8570172c563bc4f95a32c8786cfc7827e754ca`

**Independently reviewed implementation checkpoint:**
`fbd8d6a11d966cfa528b492c788e2c96092c76ae`

**Harness version:** 2.2.1

**Existing hosted CI:**
https://github.com/jenozu/coursera-dl/actions/runs/52610671423

### Project objective

Rebuild the existing Streamlit application into a local-first learning-material manager using:

- Python and FastAPI.
- Plain HTML, CSS and JavaScript.
- SQLite for jobs and metadata.
- Local filesystem storage.
- Windows as the primary deployment environment.
- No paid services or external infrastructure.

The application must operate within authorized course access and permitted downloading capabilities. Authentication and access restrictions must not be bypassed.

### Current milestone status

- M0 — Preparation: merged.
- M1 — Critical fixes: merged.
- M2 — Backend core: implemented, awaiting corrections and approval.
- M3 through M8: not authorized for implementation.

The original M2 implementation reported 118 passing tests, 30 skipped tests, successful gate 13 verification and green hosted CI across Windows and Ubuntu on Python 3.11 and 3.12.

ChatGPT subsequently conducted an independent static code and security review and identified five findings requiring bounded investigation and correction.

## 2. Mandatory context recovery and preflight

Before modifying anything, retrieve and review:

- `AGENTS.md`
- `CLAUDE.md`
- `MASTER_PLAN.md`
- `.claude/rules/memory.md`
- `.claude/rules/project.md`, if present
- `.claude/harness.json`
- `.claude/HARNESS_VERSION`
- `.taskmaster/tasks/tasks.json`
- `.taskmaster/docs/manual-checks.md`
- `.taskmaster/docs/human-checklist.md`
- `docs/audit/AUDIT_REPORT.md`
- `docs/audit/ARCHITECTURE_RECOMMENDATION.md`
- `docs/audit/IMPROVEMENT_ROADMAP.md`
- `docs/reports/M1_RECONCILIATION.md`
- `docs/reports/M2_IMPLEMENTATION.md`
- PR #5 implementation patches and relevant tests.

Locate equivalent paths if any listed documentation has moved.

Verify:

1. The integration branch matches the approved checkpoint.
2. PR #5 remains open and targets `rebuild/fastapi`.
3. The implementation branch matches the reviewed checkpoint.
4. The default branch remains `rebuild/fastapi`.
5. Harness version remains 2.2.1.
6. Existing M2 implementation and test evidence are present.
7. Deferred manual checks remain accurately documented.
8. Your environment supports the repository and execution operations required.

Stop and report any material checkpoint discrepancy before implementation.

If preflight passes, proceed directly with the authorized corrections. Additional approval is not required for the five findings below.

## 3. Authorized correction scope

### M2-F01 — Cookie domain and destination validation

Priority: High

Relevant files:

- `coursera_app/engine.py`
- `coursera_app/services/auth_service.py`
- Related authentication helpers and tests.

Independent review identified substring-based domain validation and flattening of scoped cookies into an unscoped dictionary.

Required investigation and corrections:

- Enforce exact domain or legitimate subdomain validation.
- Preserve appropriate cookie domain, path and secure restrictions.
- Prevent credential transmission to unauthorized destinations, including redirects.
- Reject malformed cookie fields and control characters that could corrupt Netscape cookie serialization.
- Inspect related browser and manual authentication paths for the same weakness.
- Preserve synthetic fake-server testing without weakening production security.
- Add regression tests covering legitimate and illegitimate domains, cookie scope and unauthorized destinations.

### M2-F02 — Windows path-length enforcement

Priority: Medium

Relevant file: `coursera_app/security.py`

The existing implementation shortens the final filename but may still exceed the intended path limit when parent directories are too long or collision suffixes are appended.

Required investigation and corrections:

- Enforce the final path-length invariant after sanitization and deduplication.
- Handle excessively long parent paths through controlled application errors.
- Preserve extensions and deterministic collision handling.
- Preserve filesystem containment protections.
- Cover Windows-specific reserved names and relevant Unicode edge cases.
- Add boundary and regression tests.

### M2-F03 — Temporary cookie-file isolation

Priority: Medium

Relevant files: `coursera_app/engine.py` and applicable startup code.

The existing cleanup routine may remove active cookie files belonging to another application instance. Windows confidentiality also depends on inherited filesystem permissions.

Required investigation and corrections:

- Establish appropriately private temporary storage.
- Prevent concurrent application instances from deleting each other's active cookie files.
- Distinguish stale files from active files.
- Verify Windows permission assumptions where execution capabilities permit.
- Handle cleanup failures without exposing credentials.
- Add synthetic concurrency, isolation and cleanup tests.
- Document any Windows-specific limitations that cannot be verified.

### M2-F04 — Incomplete typed-error boundary

Priority: Medium

Relevant files:

- `coursera_app/engine.py`
- `coursera_app/download_engine.py`
- Relevant error classes.

Some filesystem and temporary-file operations occur outside the typed exception-handling boundary.

Required investigation and corrections:

- Ensure relevant filesystem and temporary-file failures become appropriate typed application errors.
- Cover permission failures, disk-full conditions and directory creation failures.
- Preserve meaningful error classification.
- Prevent sensitive information from appearing in user-facing errors.
- Add regression tests for each corrected failure path.

### M2-F05 — Logging redaction coverage

Priority: Medium

Relevant file: `coursera_app/logging_setup.py`

The existing redaction filter is attached to a rotating file handler. Other handlers may process the original record before redaction occurs.

Required investigation and corrections:

- Assess redaction across existing and newly registered logging handlers.
- Prevent sensitive information from reaching console and file handlers through handler-order differences.
- Cover exception messages, escaped cookie values and signed URLs.
- Add multi-handler regression tests.
- Preserve useful non-sensitive diagnostic information.
- Do not prematurely implement M5 application-wide logging integration.

## 4. Evidence-based correction procedure

The independent findings were identified through static review. They are not claims of successfully reproduced exploits.

For each finding:

1. Retrieve the relevant original implementation.
2. Independently substantiate or reproduce the reported behavior.
3. Identify the root cause and reachable threat model.
4. Add a regression test demonstrating the issue where feasible.
5. Implement the smallest appropriate correction.
6. Verify the regression test and existing behavior.
7. Record the final disposition and remaining limitations.

If a finding is incorrect, already mitigated or not applicable, document the evidence rather than blindly implementing an unnecessary change.

Do not undertake broad architectural refactoring.

## 5. Dependency vulnerability assessment

The original M2 implementation reported a Pillow dependency advisory inherited through Streamlit. The independent review identified CVE-2026-137940 as the advisory requiring assessment.

Independently verify:

- The exact advisory identifier.
- Installed dependency versions.
- Affected and fixed version ranges.
- Dependency chain.
- Actual application exposure.
- Availability of a compatible patched release.
- Whether immediate remediation is necessary.

Do not introduce an unverified dependency upgrade, suppress an advisory or weaken security checks simply to obtain green CI.

If remediation must be deferred, document the justification, residual risk and reassessment milestone.

## 6. Harness execution requirements

Retain Master Harness v2.2.1.

Use the existing harness verification procedures wherever supported.

If operating through Claude Chat rather than Claude Code, and subagent execution is unavailable, perform the bounded tasks sequentially and document the procedural deviation.

The existing harness may be configured for automatic merging. Owner authorization explicitly overrides automatic merging for this assignment.

Do not invoke any operation that automatically merges PR #5.

## 7. Verification requirements

After completing the corrections:

- Run Ruff.
- Run the complete pytest suite.
- Repeat Taskmaster verification gate 13.
- Run the applicable engine contract checks.
- Run the dependency security audit.
- Verify existing M1 and M2 functionality remains intact.
- Verify legacy Streamlit compatibility.
- Confirm that no new tests were improperly skipped or disabled.
- Preserve deferred manual checks as NOT YET PERFORMED.
- Use synthetic credentials, fixtures and local fake servers only.
- Record exact commands, environments, results and limitations.

Distinguish tests actually executed from tests merely inspected.

Green CI alone is not sufficient evidence that dependency auditing passed, because the existing workflow permits pip-audit failures.

## 8. Mandatory persistent deliverables

Publish the independent correction assignment itself at:

`docs/reports/M2_R1_ASSIGNMENT.md`

Publish the correction report at:

`docs/reports/M2_R1_CORRECTIONS.md`

Publish supporting verification evidence under:

`docs/evidence/m2-r1/`

Include, where applicable:

- Finding-by-finding reproduction evidence.
- Regression test references.
- Original and corrected behavior.
- Requirements traceability.
- Test commands and results.
- Dependency advisory assessment.
- Remaining risks and limitations.
- Final finding dispositions.
- Independent verification instructions.

Update relevant Taskmaster records, implementation documentation and project memory without incorrectly marking deferred checks as passed.

All deliverables must be retrievable directly from GitHub by a subsequent independent reviewer without requiring access to this conversation.

## 9. Repository publication

You are authorized to modify application code, tests and project documentation strictly within the M2-R1 correction scope.

Continue using the existing `phase-2` branch and PR #5.

- Commit corrections in logically scoped commits.
- Push the corrected implementation and evidence.
- Update PR #5 with the correction summary.
- Verify the remote implementation SHA.
- Verify the PR target and changed-file scope.
- Verify hosted CI results for the corrected checkpoint.

Do not create an unnecessary replacement PR.

If repository writes or execution capabilities are unavailable, report the limitation explicitly and provide the deliverables you can substantiate.

## 10. Prohibited actions

- Do not merge PR #5.
- Do not modify `main`.
- Do not change the default branch.
- Do not delete branches.
- Do not upgrade or redesign the harness.
- Do not weaken security checks.
- Do not access live Coursera.
- Do not use real authentication credentials in tests.
- Do not bypass access restrictions.
- Do not introduce paid services.
- Do not begin M3.
- Do not expand beyond the authorized findings without approval.

## 11. Final handoff and stopping condition

Stop after the correction round, verification and repository publication.

Provide:

1. Executive summary.
2. Original and corrected implementation checkpoints.
3. PR #5 link.
4. Finding-by-finding disposition.
5. Changed-file summary.
6. Local test results.
7. Hosted CI results and links.
8. Dependency advisory disposition.
9. Outstanding manual checks.
10. Remaining risks and environment limitations.
11. Published report and evidence links.
12. Merge-readiness recommendation.
13. A self-contained handoff for independent correction-specific verification.

Do not merge or proceed to M3. An independent verification of M2-R1 will follow before owner approval.