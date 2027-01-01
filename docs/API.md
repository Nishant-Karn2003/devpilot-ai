# API guide

Base URL for local work is `http://127.0.0.1:8000`. Interactive OpenAPI is available at `/docs`. Authenticated endpoints use `Authorization: Bearer <access_token>`. Passwords are sent only to the backend over the local/dev connection and stored as Argon2 hashes.

## Authentication

- `POST /api/auth/register` and `POST /api/auth/login`: JSON `{ "email": "...", "password": "12+ chars" }`, return a bearer token and user.
- `GET /api/auth/me`: current account.

## Source and reports

- `POST /api/analyses` — JSON `{ "code": "...", "language": "python|javascript|typescript", "file_name": "src/example.py", "problem_url": "optional LeetCode problem URL" }`; returns `200` with the completed report. Python Two Sum submissions receive a deterministic complexity profile; other problem URLs do not imply a correctness judgment.
- `GET /api/analyses?limit=20&offset=0` — current account's paginated reports.
- `GET /api/analyses/{analysis_id}` — status, findings, analyzer summary and quality-gate result.
- `POST /api/diffs` — JSON `{ "diff": "unified diff text" }`; supported files only. Added lines are analyzed as a fragment and the completed report is returned.
- `POST /api/dependency-scans` — JSON `{ "ecosystem": "python|npm", "manifest": "...", "lockfile": "..." }`; persists an inventory and queries OSV for exact versions only.
- `GET /api/dependency-scans?limit=20&offset=0` and `GET /api/dependency-scans/{scan_id}` — current account's scan history/report.
- `GET /api/analytics/overview` — aggregate snapshot calculated from this account's stored analyses.
- `GET /health` — API/database state and a boolean provider-configuration indicator; no credentials are returned.
- `POST /api/classify` — classify source text or a supported URL without executing submitted content.
- `POST /api/github/repository` — retrieve metadata for a public GitHub repository.
- `POST /api/github/repository/analyze` — fetch and analyze at most 12 supported source files (100 KB total) from a public repository; returns one persisted multi-file report. It falls back to a public repository page and an in-memory archive capped at 10 MB when the unauthenticated GitHub API quota is exhausted. Repository configuration and submitted code are never executed.
- `POST /api/problems/resolve` — retrieve official Codeforces metadata. Other supported competitive-programming URLs return an explicit manual-input response.

Analysis and diff submission may include `fail_on_severity` (`critical`, `high`, `medium`, or `low`). A finding at or above the selected severity threshold fails the per-analysis quality gate; a syntax error also fails it.

## Review and patch actions

- `POST /api/analyses/{analysis_id}/ai-review` — explicit provider call; source is pattern-redacted first. Returns `503` when not configured/provider unavailable and rejects invalid evidence.
- `POST /api/analyses/{analysis_id}/patch-suggestions?finding_id={finding_id}` — creates a persisted, safe unused-import diff preview.
- `PATCH /api/patch-suggestions/{suggestion_id}` — JSON `{ "decision": "accepted|rejected" }`; records the review decision without applying the patch.

Dependency scans support requirements-style Python manifests/lockfiles and npm `package.json` with lockfile v2/v3. They do not install packages. Exact package names/versions are sent to `https://api.osv.dev`; no code or manifest text is sent to that service. Missing lock resolution is marked unscanned; “no advisory returned” is not proof of safety. All private resource operations verify ownership server-side. Errors use meaningful HTTP status codes and do not include internal stack traces. There is no GitHub source checkout, local repository filesystem, webhook, or test-execution API.
