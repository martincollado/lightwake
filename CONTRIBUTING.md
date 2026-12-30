# Contributing

Thanks for helping. This project is licensed under AGPL-3.0-or-later; by contributing you agree
your work is released under the same license. Source files carry the header
`# SPDX-License-Identifier: AGPL-3.0-or-later` (or the `//` equivalent).

## Contributor License Agreement (CLA)

The project has an open core model (ADR-046): the Community edition is AGPL-3.0-or-later and
the maintainers also publish other editions. For that, external contributions will need a
Contributor License Agreement, and no external contribution will be merged without a signed
one. The CLA text is being drafted by the owner with legal review and is **not in force yet**:
there is no `CLA.md` and no CLA bot is active. Until it is, please open an issue to discuss a
larger change before investing time in it. When the CLA exists, this section will link to it
and the pull request check will say what to do.

## Ground rules

- **Code, identifiers, comments, API and commit messages are in English.** UI text goes through the
  i18n catalogs (English and Spanish); never hard-code a user-facing string.
- **Conventional commits**: `feat(domain): ...`, `fix(mcp): ...`, `docs: ...`, `chore(ci): ...`.
  One logical change per branch and pull request. Database migrations go in their own PR.
- **No secrets and no personal data** in the repository, issues or fixtures: no keys, tokens,
  private paths, real names, private photos or video. Example data is invented (`fixtures/example`).
- New dependencies need a license compatible with AGPL-3.0 and a version ceiling.
- Architecture decisions that touch the data model, auth, money or several services need an ADR in
  `docs/adr/` (see its README).
- Row-level security is mandatory: every table with `workspace_id` is `ENABLE`d and `FORCE`d with
  a policy, and requests run as the restricted `lightwake_app` role.

## Setup

Tasks run with [Task](https://taskfile.dev) (`brew install go-task`); `task --list` shows them all.
The web and canvas packages need Node 26, pnpm 11 (the package manager) and
[Bun](https://bun.sh) 1.5.0, which runs the web unit tests and type checks `packages/canvas-ui`
(ADR-056). `astro dev`, `astro check`, the build, vitest and the clipper stay on Node.

```sh
task install        # uv sync --all-packages
task install-web    # pnpm install in apps/web
task up             # postgres and the GCS emulator via docker compose
task migrate
```

## Before you open a pull request

```sh
task verify         # ruff, ty ratchet and pytest: identical to the CI check
task lint-web && task test-web   # when you touched apps/web
```

CI must be green; the aggregate `verify` job is the required check. Add or update tests with your
change. Security issues go through [SECURITY.md](SECURITY.md), not public issues.

## Conduct

Participation is governed by the [Code of Conduct](CODE_OF_CONDUCT.md).
