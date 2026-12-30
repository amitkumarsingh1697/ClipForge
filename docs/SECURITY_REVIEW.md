# Security review and remediation plan

Phase Zero, 28 December 2026, commit `8e9e869`. Every risk in the earlier assessment was checked against the current code. "Reproduced" means it was triggered against the running app in an isolated folder, with fake credentials and a local listener.

## 1. Findings

Severity is given for the app as it is used today (**Local**: one person's Mac) and for a hosted, multi-tenant ClipForge (**Hosted**).

| ID | Finding | Local | Hosted | Evidence |
|---|---|---|---|---|
| S-01 | **No CSRF, Origin or Host check.** With no `API_TOKEN`, any request arriving from the same computer is trusted, whichever website caused it. Uploads and body-less POSTs were accepted with a foreign `Origin`, and reads with a foreign `Host`, which also allows DNS rebinding | High | Critical | Reproduced. `main.py:38` |
| S-02 | **A stored AI key can be sent anywhere.** `GET /api/llm/models?provider=claude&base_url=…` attaches the saved key to whatever address the caller names. Together with S-01, a link on a web page is enough | High | Critical | Reproduced: the listener received the key. `main.py:142` |
| S-03 | **Script injection without login.** `/auth/youtube/callback` prints its `error` parameter into HTML unescaped. The script runs on ClipForge's own origin, so it can use the API and read the token in localStorage | High | Critical | Reproduced. `main.py:529` |
| S-04 | **SSRF.** Links given to ingest, live and the rights check are fetched with no destination check | Low | Critical | Reproduced: the rights check fetched a loopback address, and ingest queued a cloud-metadata address |
| S-05 | **One shared token** gives full control. No users, roles, expiry or revocation | Low | Critical | `config.py:21` |
| S-06 | **No tenant isolation.** Every query is global and job ids are the only key | n/a | Critical | `job_store.py` |
| S-07 | **Token in URLs** (`?token=` on media and the YouTube link) and **in localStorage**. URLs reach access logs and history. The log filter does not mask `token=` | Medium | High | `main.py:38`, `index.html:528`, `logs.py:17` |
| S-08 | **Credentials in plaintext.** OAuth tokens are JSON files with mode 0600. AI keys are in `data/settings.json`, which is readable by every account on the computer (mode 0644) | Medium | Critical | Reproduced |
| S-09 | **OAuth over plain HTTP is enabled for the whole process** (`OAUTHLIB_INSECURE_TRANSPORT`), not only for localhost | Low | High | `auth_helpers.py:146` |
| S-10 | **No rate limits or quotas.** Token guesses, uploads and jobs are unlimited, and `limit` on `/api/jobs` has no ceiling | Low | High | Reproduced for `limit` |
| S-11 | **`javascript:` links are stored and rendered** as campaign page links. HTML escaping does not stop them | Low | High | Reproduced. `index.html` `loadCampaigns` |
| S-12 | **Docker publishes port 8000 on every interface**, over HTTP. Redis has no password but is not published | Medium | High | `docker-compose.yml` |
| S-13 | **No security headers** (CSP, frame, sniffing, HSTS), and `/docs` is public | Low | Medium | Reproduced |
| S-14 | **Internal errors are shown to the user.** Job errors store tracebacks, which `/api/jobs` returns | Low | Medium | `pipeline.py:199` |
| S-15 | **Untrusted media is parsed in the same container that holds the credentials.** ffmpeg, OpenCV and yt-dlp handle files from strangers | Low | High | `docker-compose.yml` |
| S-16 | **The containers run as root** | Low | Medium | `Dockerfile` |

### Checked and not a problem

- **Dependencies:** `pip-audit` found no known vulnerabilities in the versions installed on 28 December 2026. Versions are not locked, so this holds for that day only.
- **Secrets in git:** no tokens or keys matched the patterns searched across the full history.
- **SQL injection:** values are bound. Column names are built into SQL, but come only from code.
- **Shell injection:** ffmpeg and yt-dlp run without a shell.
- **Localhost trust behind a proxy** is narrower than reported. Uvicorn honours `X-Forwarded-For` from loopback, so a proxy that sends it is refused (503). A proxy or tunnel that does not send it is trusted completely (200). Both were reproduced.
- **Browser protection:** Chrome 142 and later [ask before a public website reaches a local address](https://developer.chrome.com/blog/local-network-access) in the background. Opening a link in a tab is not covered, and other browsers differ, so S-01 to S-03 still need fixing in the app.

## 2. Remediation plan

### First: harden today's app (H-1, before anything else)

Small, no redesign, and safe to merge on its own.

1. Accept only known `Host` values (localhost by default, `ALLOWED_HOSTS` for others).
2. Refuse state-changing requests whose `Origin` or `Sec-Fetch-Site` is foreign. Refuse cross-site navigation to `/api/*`.
3. Send a stored key only to that provider's own fixed address. A custom address must be saved first through `PUT /api/settings`, and gets only a key saved together with it.
4. Escape the callback, or return a fixed message.
5. Allow only `http` and `https` in stored links.
6. Add CSP and the other headers, write `settings.json` as 0600, mask `token=` in logs, cap `limit`.
7. Bind Docker to `127.0.0.1:8000`.

Each fix has a test that fails on the old code, in `tests/test_security.py`. **Done:** S-01, S-02, S-03, S-11, S-12, S-13 (HSTS comes with the HTTPS host in F-11), the local parts of S-08 (file permissions), the log part of S-07, the `limit` part of S-10, and S-14 (F-1). The rest is closed by design below.

### Then: by design in the hosted platform

| Area | Decision | Closes | Item |
|---|---|---|---|
| Sessions | Random 256-bit cookie, `__Host-`, `HttpOnly`, `Secure`, `SameSite=Lax`. Only its hash is stored. Rotated at login and privilege change, revocable per device. No JWT, so no refresh tokens in the browser | S-05, S-07 | F-3 |
| Passwords | argon2id, breached-password check, equal responses for unknown emails, limits per account and address | S-05, S-10 | F-3 |
| CSRF | `SameSite=Lax`, an `Origin` check and a per-session header token on every unsafe method | S-01 | F-3 |
| Authorisation | One `require(permission, client)` dependency. A test fails if any route lacks one | S-05, S-06 | F-5 |
| Tenant isolation | Scoped repositories, composite foreign keys and forced row-level security: see [MULTI_TENANCY_DESIGN.md](MULTI_TENANCY_DESIGN.md) | S-06 | F-2 |
| Credentials | Envelope encryption (AES-256-GCM, a data key per credential, workspace and row id as associated data). Master key from the host's secret store, with key ids for rotation | S-08 | F-6 |
| Outbound requests | Two layers. (1) `safe_fetch` for our own calls: resolve, reject non-public addresses, connect to the checked address, repeat at each redirect. (2) A filtering egress proxy for the media worker, because yt-dlp and ffmpeg resolve and redirect on their own, so an application check alone can be bypassed | S-04 | F-7 |
| AI endpoints | Tenants pick from a server-side provider list and never type an address. Local endpoints exist only in the local edition | S-02 | F-6 |
| Media | Private bucket, signed URLs for 10 minutes or less, server-made keys under `org/{id}/`, content checked with ffprobe | S-07 | F-7 |
| Worker isolation | The media worker runs as non-root with no OAuth keys, limited CPU, memory and time, and no route to the internal network. Publishing runs in another worker | S-15, S-16 | F-8 |
| OAuth | HTTPS redirect only, state bound to session and workspace, PKCE where supported | S-09 | W-6 |
| Front end | React escaping, no `dangerouslySetInnerHTML` (lint rule), CSP without inline script, one checked link component | S-03, S-11 | U-1 |
| Errors | Public error code and request id to the user, traceback only in logs | S-14 | F-1 |
| Supply chain | Locked dependencies, `pip-audit`, `npm audit` and secret scanning in CI | | F-1 |
| Audit log | Append-only at database level | | F-5 |
| Payments | The provider is asked for the truth. A signed webhook only says that something changed. The app can't choose a plan or change an invoice. Card details never reach us | | C-1 |
| Administrators | Made only with the database owner's login. The area needs a code from an authenticator app, for two hours, each code once. Its database functions check the session themselves, and show no content of customers. Its log is append-only | | C-3 |
| Leaving | A workspace is erased 30 days after its deletion, which the database checks itself. The password is asked again for deleting a workspace or an account | | C-4 |
| Server | Read-only containers without rights, the database on a closed network, and its owner's password only in the database's own containers | S-16 | C-5 |

## 3. Release gates

- **Before any outside user:** S-01 to S-12 closed, each with a test, and the cross-tenant suite passing.
- **Before paid launch:** an outside penetration test, a restore from backup rehearsed on the real server, and a written incident procedure.

YouTube policy, client authorisation and copyright are product and legal risks. They are covered as D-1 in [IMPLEMENTATION_ROADMAP.md](IMPLEMENTATION_ROADMAP.md).

## 4. Final review, stage 8

30 December 2026. Every module of the hosted edition was read again, next to the tests that cover it. **All findings S-01 to S-16 are closed in the hosted edition**, except that S-15's last part, no route from the workers to the host's metadata address, depends on the host.

### Found and fixed

| ID | Finding | Severity | Fixed by |
|---|---|---|---|
| S-17 | The process that opens strangers' videos got Razorpay's secrets in its environment, and could have read the worker's memory, where all keys are | Medium. It needs a hole in ffmpeg or OpenCV first | The secrets are left out, and a test fails for every new one that isn't. Processes that hold keys can't be read by others of the same user |
| S-18 | No general limit on requests, so one script could slow everybody down | Medium | `app/core/traffic.py`: per browser and per address |
| S-19 | Accounts that were never confirmed, ended sessions and old links stayed in the database for good | Low, a matter of privacy | Deleted hourly by the courier |
| S-20 | A killed worker left parts of a customer's video on its disk, outside of the cache's limit | Low | Downloads go to the job's own folder, which is always removed |
| S-21 | The privacy page left out the approval page's cookie and the technical log | Low | `web/src/site/Privacy.tsx` |

### Looked for and not found

- **Between agencies:** every table with `org_id` has forced row-level security, checked in the database's catalogue. Every function that goes around it has a fixed search path, can't be run by everybody, and gives back ids or counts, never content. A sweep asks every route with another agency's ids and gets 404.
- **Between clients of one agency:** the same sweep as an account manager, an approver of a client and a viewer who belong to another client. That part is new.
- **Signing in at platforms and Drive:** the answer can only be used once, by the person who started it, in the workspace where it began. Tokens never reach a page, except Google's short-lived one for its own file window.
- **Links without an account** (approval, reports): 256 random bits, stored as a hash, with an end, can be withdrawn, and only for one report or one round of approval.
- **Files:** names are made by the server, sizes are signed, and a job gets signed links instead of the storage key.
- **Payments:** a forged, repeated or old message from the provider changes nothing.
- **Spreadsheets:** text that a spreadsheet would run as a formula is defused in the CSV of a report.

### Accepted for now

- Normal accounts have no second factor. Passwords are checked against known leaks, and attempts are limited.
- The limits against floods count in each API process. A large attack has to be stopped in front of the server.
- `script-src` for the page `/drive` allows Google's address, because Google's file window needs it. No other page does.
- One key list (`CREDENTIAL_KEYS`) protects all stored credentials. A key service at the host would be better once there is a host.
