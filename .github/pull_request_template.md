# Pull request

## Summary

Describe the problem this change addresses and the outcome it produces. Link related issues or discussions with `Fixes #123` where appropriate.

## Change type

- [ ] Bug fix
- [ ] New feature
- [ ] Documentation or example update
- [ ] Refactor or internal maintenance
- [ ] Test or tooling change
- [ ] Security hardening

## Validation

List the exact commands, environments, or manual checks used to validate this change.

```text
pytest
ruff check src tests
mypy src/vigil
```

- [ ] I ran the relevant automated tests.
- [ ] I added or updated tests for behavior changes, or explained why this is not applicable.
- [ ] I updated documentation, examples, or changelog entries where public behavior changed.

## VIGIL invariants

Explain the impact on persistent Demesne state, approval boundariExplain the vernance, provider credentials, gateways, and backwards compatibility. Write `No impact` for each area that is not affected.

| Area | Impact and mitigation |
|---|---|
| Persistent state and recovery | |
| High- or critical-risk approvals | |
| Model selection and human consent | |
| Credentials, redaction, and privacy | |
| Gateway or provider compatibility | |

## Final checks

- [ ] I reviewed the diff for secrets, private data, generated artefacts, and unrelated changes.
- [ ] I followed the [contribution guide](../CONTRIBUTING.md) and [code of conduct](../CODE_OF_CONDUCT.md).
- [ ] I did not include unpatched security-vulnerability details in this public pull request.
