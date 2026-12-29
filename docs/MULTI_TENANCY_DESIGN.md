# Multi-tenancy design

Design from Phase Zero. Built: the four layers (F-2) and the roles (F-5, F-9). The tenant is the agency workspace (`organizations`). Clients are separated inside it.

```
Platform → Agency workspace → Members
                            → Clients → Brands → Campaigns → Projects → Clips → Posts → Analytics
                                      → Social accounts
```

A person has one login and can belong to several workspaces. The active workspace is part of the URL (`/api/v1/orgs/{org}/…`), not hidden state, so two browser tabs on two agencies cannot mix.

## 1. Four layers

A mistake in any one layer must not leak data.

1. **Request:** `get_context` loads the session, the membership for `{org}` and the role. No membership gives 404, so workspaces cannot be discovered.
2. **Query:** services receive a `TenantSession` that adds `org_id` to every query. Raw sessions are not importable from `modules/`.
3. **Foreign keys:** children reference parents by `(org_id, parent_id)`, and by `(org_id, client_id, parent_id)` where the client matters. A campaign cannot use another client's brand, even through a bug.
4. **Row-level security:** forced on every tenant table. The app connects as a role that owns nothing and cannot bypass it. No workspace set means no rows.

Layers 3 and 4 were tested on PostgreSQL 16 with `docs/schema/design_v1.sql` and `docs/schema/check_isolation.sql`: reads, updates, deletes and inserts across tenants, cross-tenant and cross-client references, and the empty context.

**Connection pooling:** the workspace is set with `SET LOCAL` inside each transaction, so it cannot survive into the next request on a reused connection.

**Work that crosses tenants** goes through a few narrow `SECURITY DEFINER` functions that return ids only: claim the next job, and find due posts. The caller then opens a normal tenant transaction. Invitation links carry the workspace id beside the secret, so they need no such function.

**Global tables** (`users`, `sessions`, `user_tokens`, `plans`) have no row-level security. Only the identity module may read them, and other modules see people through memberships.

## 2. Roles

Permissions are strings checked on the server. Roles are rows, so a workspace can edit them. Eight are seeded.

| Permission group | Owner | Admin | Account manager | Content manager | Editor | Reviewer | Client approver | Viewer |
|---|---|---|---|---|---|---|---|---|
| `billing.manage`, `org.delete` (also downloading everything) | ✓ | | | | | | | |
| `org.manage`, `members.manage` | ✓ | ✓ | | | | | | |
| `clients.create` | ✓ | ✓ | | | | | | |
| `clients.manage`, `accounts.connect` | ✓ | ✓ | ✓ | | | | | |
| `brands.manage`, `campaigns.manage` | ✓ | ✓ | ✓ | ✓ | | | | |
| `sources.create`, `clips.edit`, `clips.render` | ✓ | ✓ | ✓ | ✓ | ✓ | | | |
| `review.internal` | ✓ | ✓ | ✓ | ✓ | | ✓ | | |
| `review.client` (decide for the client) | | | | | | | ✓ | |
| `posts.schedule`, `posts.publish` | ✓ | ✓ | ✓ | ✓ | | | | |
| `analytics.view`, `reports.view` | ✓ | ✓ | ✓ | ✓ | | ✓ | ✓ | ✓ |
| `reports.send` | ✓ | ✓ | ✓ | | | | | |
| `audit.view` | ✓ | ✓ | | | | | | |
| **Clients visible** | all | all | assigned | assigned | assigned | assigned | assigned | assigned |

Rules that cannot be switched off:

- A workspace always keeps at least one owner. Nobody can grant a permission they do not hold.
- Nobody can change or remove a member or role that can do more than they can. The owner role cannot be edited.
- Agency staff cannot decide for the client. If an agency records an approval received by phone, it is stored as recorded by that person, with a required note.
- Client approvers and other external roles see only approved work or work sent to them, never internal comments, scores or costs. They are not paid seats.
- An unassigned client gives 404, the same as one that does not exist.

## 3. Everything else that must be separated

| Resource | Separation |
|---|---|
| Files | Server-made keys `org/{org}/client/{client}/…`. Signed only after the row is loaded through a tenant session |
| Jobs | Carry the workspace id. The worker opens a tenant context from the claimed row, never from the message |
| Scratch folders | One per job, deleted afterwards, also after a crash |
| Caches and rate limits | Keys start with the workspace id |
| Credentials | Workspace and row id are bound into the encryption, so a row copied to another tenant does not decrypt |
| Learning | One model per client. No sharing between clients or agencies |
| AI prompts | Built from one client's data only |
| Logs | Carry workspace and job ids, never media, transcripts or tokens |
| Admins | See usage, accounts, payments and job health, through `admin_…` database functions that check for an open administrator session. There is no way for them to open customer media. If support ever needs one, it has to be a time-limited grant from the workspace, and audited |

## 4. Tests that keep it true

- **Route sweep:** a test walks every registered route with agency B's session and agency A's ids and expects 404. A new route without a permission check fails it automatically.
- **Role matrix:** the table above is a parametrised test.
- **Schema check:** every table with `org_id` must have forced row-level security and a composite unique key.
- **Files, jobs, caches:** signed URLs, worker context and cache keys have their own cross-tenant tests.
- **Five clients:** the end-to-end scenario in the roadmap checks that five brands never mix in rendered output.

## 5. Leaving

- **Export:** a job writes the workspace's data and media to an archive.
- **Delete:** 30 days of recoverable deletion, then rows, files, credentials (revoked at the platform first) and search data are removed. Backups expire on their own schedule, which the privacy policy must state.
- **Per client:** the same for one client.
