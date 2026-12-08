# MariTrust — security review summary

**Audit R1 · 2026-12-08 · Coverage: reduced**

Static review and local dependency scans were performed. No production or third-party
system was tested. Gitleaks reported no secrets in the scanned worktree or textual Git
history; some historical binary objects could not be analyzed, so this is not a guarantee
that no secrets were ever present.

| ID | Severity | Confidence | Location | Finding and status |
|---|---|---|---|---|
| SEC-002 | High | Probable (8/10) | `requirements.txt:5`; local Python environment | **Partially corrected.** Twisted was updated to 26.10.0. Autobahn 24.4.2 and Pillow 12.3.0 remain vulnerable; the identified patched versions require Python >=3.11, while the demo environment is Python 3.10.11. The user chose to keep Python 3.10. |
| SEC-001 | Medium | Confirmed (9/10) | `dashboard/views.py:50, 96, 168` | **Corrected.** Declarants without a company could see imports whose operator was unset. Summary/progress views now return no imports, and the details view returns 404. Regression tests cover the three paths. |
| SEC-004 | Medium | To verify (5/10) | `accounts/management/commands/seed_demo.py:36` | A static scanner flagged a demo seed password/control. Confirm whether the seed can run outside local/demo and ensure no fixed demo credential is exposed in an accessible deployment. |
| SEC-005 | Medium | To verify (5/10) | `declarations/services/import_antaser.py:10, 340` | XML parsing was flagged for review. XXE/resource-exhaustion exploitability was not established; verify parser behavior for DTD/entities and impose appropriate input limits. |
| SEC-003 | Low for the MVT demo; potentially High if deployed | Confirmed advisories (7/10) | `lovable/frontend/package.json`; `lovable/frontend/bun.lock` | Vulnerable packages exist in the TanStack mockup. The user confirmed the demo uses Django MVT; the mockup is retained and is not part of that demo. Update before separately running or deploying it. |
| SEC-006 | Low | To verify (4/10) | `templates/dashboard/evaluations_manifestes.html:158, 166, 170`; `templates/dashboard/observation_equasis.html:13-14` | Dynamic `href` values were flagged. User control and dangerous URL schemes were not confirmed; trace their sources and restrict allowed schemes/destinations if needed. |

## Verification after selected fixes

- `dashboard.tests.EspaceDeclarantTests` and `dashboard.test_consumers`: 13 tests passed.
- `manage.py check`: passed.
- `pip check`: no broken requirements.
- Twisted 26.10.0, pypdf 7.3.1, and setuptools 84.2.1 were checked/updated locally. The detailed dependency notes are in `.security-audit/raw/python-post-remediation.txt`.
- No code from dependency advisories or secrets is reproduced here.

There are no critical findings in the reviewed scope. SEC-002 remains open in part, and
SEC-004 through SEC-006 remain unresolved or unverified. This review does not certify the
application as fully secure; it describes only the scope and checks recorded in
`.security-audit/FINDINGS.md` and `.security-audit/scope.md`.
