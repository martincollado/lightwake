# Security policy

## Supported versions

Until the first stable release only the latest commit on `main` is supported. After that, the
latest minor release receives security fixes.

## Reporting a vulnerability

Please do **not** open a public issue. Report privately through GitHub's "Report a vulnerability"
(private security advisory) on this repository. Include what you found, how to reproduce it, and
the version or commit. If you cannot use GitHub advisories, contact the maintainers at the address
published on the repository profile.

You can expect an acknowledgement within 5 working days and a status update within 14 days. We
credit reporters in the release notes unless you prefer otherwise.

## Scope and hardening notes

- Tenancy isolation relies on PostgreSQL row-level security with the restricted `lightwake_app` role;
  a bypass of it is a critical issue.
- `DEV_AUTH_BYPASS` disables sign-in and exists for local development only. Reports that depend on
  it being enabled on an exposed instance are not vulnerabilities.
- Provider API keys are stored encrypted with `SECRETS_KEY`; reports about key handling are in scope.
- The project ships no telemetry.
