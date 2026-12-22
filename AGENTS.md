# Working on xkit

xkit is an unofficial async Python client and JSON CLI for X (Twitter). Start with [README.md](README.md) and [SECURITY.md](SECURITY.md). The [portable skill](.agents/skills/xkit/SKILL.md) covers integration tasks.

## Local development

From the repository root, use a Python 3.10+ virtual environment. Install with `python -m pip install -e '.[dev]'`. Run `python -m pytest -q` and `python -m xkit.cli --help`. Tests must work without real X credentials, network requests or external side effects. Keep fixtures synthetic.

## Contracts

- Keep exports in xkit/__init__.py aligned with examples. The CLI entry point is xkit.cli:main.
- XClient owns one account and closes its action session on async context exit. Keep ct0 synchronized. A profile lookup for another user must never replace the authenticated username.
- Search returns dictionaries. Preserve string IDs, integer counters and list-valued urls. Test both standalone handles and keyword queries.
- For follow checks, distinguish boolean relationships from numeric counters. A missing state is unknown. A failed verification must never trigger an automatic repeat write.
- Treat authorization as a write. Preserve OAuth state checks and header isolation across redirects. Never use live sessions to test a patch.
- Update the README, CLI help and relevant tests when changing a contract. Use relative links and keep machine-specific paths out of the repository.
