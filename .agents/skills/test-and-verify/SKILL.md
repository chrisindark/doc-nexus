---
name: test-and-verify
description: Step-by-step test execution, linting, doc-check, and quality gates for doc-nexus.
---

# Test and Verification Quality Gates

Use this skill to run syntax checks, linter validations, capability truth assertions, and the test suite.

## 1. Quality Gates (Run in Order)

### Gate 1: Code Linting & Formatting
```bash
poetry run ruff check .
```
To automatically fix formatting or safe linter issues:
```bash
poetry run ruff check --fix .
```

### Gate 2: Capability & Doc Drift Verification
Validates that documented capabilities in `README.md` match real source symbols and test needles in `docs/capability-evidence.json`:
```bash
poetry run python scripts/check_doc_capabilities.py
```

### Gate 3: Unit & Integration Tests
Run the full test suite with verbose output:
```bash
poetry run pytest -v
```

Run a specific test file:
```bash
poetry run pytest tests/test_api_isolation.py -v
poetry run pytest tests/test_verbatim_markdown.py -v
```

## 2. Testing Invariants
- Tests use in-memory SQLite and in-memory embedded Qdrant (`DeterministicMockEmbeddingService(dimension=64)`).
- Never make live network requests or load heavy ML models during automated tests.
- Every API route test must assert strict `X-Tenant-ID` multi-tenant isolation.
