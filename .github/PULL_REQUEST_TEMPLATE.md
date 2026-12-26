# Pull Request

## Summary

<!-- What does this PR do? Why? -->

## Phase / MTS reference

<!-- Which MTS section does this implement? (e.g. "MTS §3.4 documents module") -->

## Checklist

### Code quality
- [ ] Tests added/updated (unit + integration)
- [ ] Lint passes (ruff, eslint)
- [ ] Type-check passes (mypy, tsc)
- [ ] Coverage ≥ 80% on changed services
- [ ] OpenAPI updated if route changed (run `make openapi`)
- [ ] CHANGELOG entry added (if user-facing)

### Security & isolation (MTS §5.3)
- [ ] No secret in code (gitleaks clean)
- [ ] No DB write without `org_id` + RLS assertion
- [ ] Permission check on every protected resource
- [ ] PII scrubber applied to new log emissions
- [ ] No raw prompts/completions logged
- [ ] Audit emit on every state-changing action

### Reliability (MTS §5.2)
- [ ] Idempotency-Key honored on writes
- [ ] Async work via Celery (not API hot path)
- [ ] OTel spans added on public methods
- [ ] Errors map to RFC 7807
- [ ] Failure path documented
- [ ] Runbook updated (if new alert or alert-worthy behavior)

### AI (if applicable, MTS §8)
- [ ] Eval harness impact assessed
- [ ] Golden set updated (if behavior change)
- [ ] Cost per call estimated

## Testing performed

<!-- What did you run? Paste key output if relevant. -->

## Screenshots / recordings

<!-- If UI change, attach before/after. -->

## Risks

<!-- Anything reviewer should know? Backwards compat? Migration? -->

## Linked issues

<!-- Closes #... or references. -->