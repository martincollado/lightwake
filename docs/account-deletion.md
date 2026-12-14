# Deleting your account

A person deletes their own account from the app (Account → Profile). It is immediate and cannot be
undone. API: `GET /v1/me/deletion` (what would happen) and `DELETE /v1/me` with
`{"confirm_email": "<their email>"}`. Both take a **web session only**: no personal token, no OAuth
grant, and there is no MCP tool. The logic is `lightwake_domain.services.accounts`.

## What happens to each workspace

| The person is… | Result |
| --- | --- |
| not an owner, or another owner exists | they leave; the workspace keeps its content |
| the only owner and somebody else is in it | **refused** (`sole_owner`) until another person is made an owner (Settings → Team) or the others are removed |
| the only owner and nobody else is in it | the workspace is deleted with the account, everything in it included |
| …and it is the instance's first workspace while others exist | **refused** (`instance_workspace`): the instance API key and the first sign-in point at it; the operator settles it |

The edition may add reasons (`Entitlements.account_deletion_blockers`, see
[extension-points.md](extension-points.md)). It is asked about every workspace the person owns,
co-owned ones included: where billing exists, one with a subscription that would charge again holds
the deletion back even if the person would only leave it, since they may be who pays.

## What is deleted, and what stays

- **Deleted:** the login and its sessions and linked sign-ins; memberships, with their team and
  project access, notifications and preferences; personal MCP tokens and OAuth grants; the person's
  chats with the assistant, private notes and capture receipts in every workspace; invitations sent
  to their email, queued or sent notification mail, and sign-in links waiting to be used. On an
  edition with a support desk (`SupportDesk`), their support tickets too: the desk is told after
  the deletion (its optional `forget` companion), and prunes on its own if that call fails.
- **Stays, without their name:** what they made in workspaces that go on (projects, comments and the
  rest of the content). A comment keeps its text with no author; a mention of them in somebody
  else's comment becomes `@—`, also in the excerpt other people's notifications keep. A name that an
  imported project left as plain text (the author of a thread or comment) is emptied in the
  workspaces they leave when it is exactly one of their names; a namesake's would be emptied too.
- **Stays, without their email:** the workspace's audit log. Its `actor` keeps the opaque internal
  id (`web:<user id>`), as do `generations.approved_by`, `proposals.created_by`,
  `client_shares.created_by` and `gear_models.accepted_by`; with the login gone, it names nobody.
- **Deleted:** the platform audit trail (`audit_events`) rows whose `actor_id` is their id (their
  sign-ins, with address and browser, and what they did). Events about them that others caused name
  their id only, never their address, and expire with the retention (`AUDIT_RETENTION_DAYS`).
- **Written:** one `account.deleted` audit event, kept for the retention period: the actor is a keyed
  fingerprint of the address (`h:` + HMAC-SHA256 with a key derived from `SECRETS_KEY`, so the
  address cannot be recovered from it), no address or browser, and only the number of workspaces
  in its metadata. Without `SECRETS_KEY` (a dev instance) nothing is written.
- **Not reached:** names or addresses that people typed into the content itself (a crew list, the
  text of a comment, an exported file or an automatic snapshot of a project that goes on), and
  imported author names written differently or kept in a workspace they are no longer in.

`accounts.USER_COLUMNS` lists every column that refers to a person. A test reads the database model
and fails when a new one is missing from the list.

## Files and retention

The database rows go in the request. The files of a deleted workspace are noted in `storage_purges`
(same transaction) and removed by the worker: it looks at start-up and then once a day, and leaves
each one at least an hour so a running upload cannot write after the purge. A note is only dropped
by a pass made a day or more after the deletion, which also takes what a job that was already
running stored meanwhile. A pass removes a bounded number of objects, so it does not hold jobs back;
one that stops at that cap is followed by another a minute later.

Invitations to the person's address and the address in audit logs are removed in **every**
workspace of the instance, not only the ones they belong to: both also name people who left or were
only invited. Whatever looks through a whole table or workspace (the audit log, comments, imported
names, sign-in links, the person's private rows, the search for invitations) runs before the lock that joins and role changes
wait for; under it, rows are changed by id. Object versioning or
soft delete in the bucket, database backups and logs follow the operator's own retention: publish it
in your privacy policy.
