# Archiving and deleting a project

The logic is `lightwake_domain.services.project_deletion`.

| | Who | API | MCP |
| --- | --- | --- | --- |
| Archive | editors of the project | `POST /v1/projects/{ref}/archive` | `update_project` with status `archived` |
| Recover | editors of the project | `POST /v1/projects/{ref}/recover` | `update_project` with another status |
| What deleting takes | the owner | `GET /v1/projects/{ref}/deletion` | |
| Delete | the owner | `DELETE /v1/projects/{ref}?confirm=<title>` | `delete_project` |

**Archiving** takes a project off the list and frees its slot of the plan. Recovering it puts back
the status it had (`projects.archived_from`) and takes a slot, so it can be refused with
`project_limit`.

**Deleting** cannot be undone. It is refused (409 `project_generating`) while the project has
generations approved or running: they are already paid for.

## What stays

- **What it spent.** Counted generations stay without a project, under its title
  (`generations.deleted_project_title`), so the month's total, the monthly cap and the daily limits
  do not give money back. Prompts, provider ids and errors are removed. Only the owner sees them.
  Budgets nobody approved, discarded generations and failures that cost nothing go.
- **Files used elsewhere** (a library reference, a narrator's sample, a gear photo, a shot of
  another project) become files of the workspace.
- **My sites, the gear, the narrators and the library**, which never belonged to a project.

## The files

Objects are stored once per workspace and content, so two files can share one. The deletion queues
`purge_project_files` jobs that run an hour later and remove an object only when no file of the
workspace has its key. Backups keep them until they expire.

## Rolling back the server

Go back by image, never by downgrading the database. A server older than migration 0072 running on
the new schema deletes a project without writing its title on what it spent, and every member would
see those rows: do not delete projects while an old image is up.
