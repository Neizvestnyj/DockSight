# HTTP API

Use [Swagger UI](http://127.0.0.1:8000/docs) or `/openapi.json` for request parameters and schemas.
Routes below use the `/api/v1` prefix.

| Method       | Path                                           | Result                                                 |
|--------------|------------------------------------------------|--------------------------------------------------------|
| GET          | `/hosts`                                       | Configured host IDs and display names                  |
| GET          | `/system/status?host=local`                    | Safe configuration and independent availability checks |
| GET          | `/model-providers`                             | Configured providers and the default model             |
| GET          | `/model-providers/{provider}/models`           | Lazy, bounded model catalog and freshness              |
| GET          | `/hosts/{host}/containers`                     | Up to 200 inspected containers                         |
| GET          | `/hosts/{host}/container-search`               | Search local container summaries                      |
| GET          | `/hosts/{host}/containers/{id}`                | Sanitized snapshot                                     |
| GET          | `/hosts/{host}/containers/{id}/logs?lines=200` | Bounded timestamped logs                               |
| GET          | `/hosts/{host}/containers/{id}/stats`          | CPU/memory observations, null when unavailable         |
| GET          | `/hosts/{host}/stacks?kind=compose`            | Compose groups (`swarm` requires a manager)            |
| GET          | `/widgets/schema`                              | Versioned JSON Schema for response cards               |
| POST         | `/chat/turns`                                  | Legacy diagnostic SSE stream                           |
| POST         | `/actions`                                     | Prepare an action without executing it                 |
| GET          | `/actions/{id}`                                | Current action outcome                                 |
| POST         | `/actions/{id}/execute`                        | Explicitly confirmed execution                         |
| POST         | `/auth/login`                                  | First-party bearer-to-cookie login                     |
| GET          | `/auth/session`                                | Cookie actor, absolute expiry, and CSRF value          |
| POST         | `/auth/logout`                                 | Revoke cookie authority                                |
| GET / PATCH  | `/me/workspace`                                | Actor preferences with optimistic revision             |
| POST / GET   | `/investigations`                              | Create or page owned investigations                    |
| POST         | `/investigations/search`                       | Search owned chat titles, hosts, and questions          |
| GET / DELETE | `/investigations/{id}`                         | Detail or explicit inactive-history deletion           |
| PATCH        | `/investigations/{id}/workspace`               | Save supplied workspace fields                         |
| GET / POST   | `/investigations/{id}/turns`                   | Page saved turns or accept new work                    |
| GET          | `/turns/{id}`                                  | Authoritative saved turn                               |
| GET          | `/turns/{id}/events`                           | Committed snapshot SSE observation                     |
| POST         | `/turns/{id}/cancel`                           | Explicit Stop and saved terminal winner                |
| GET          | `/debug/model-trace`                           | Debug preview availability for a browser session       |
| POST         | `/turns/{id}/debug-trace`                      | Consume a one-time model preview                       |

## Requests and errors

- Protected routes accept `Authorization: Bearer TOKEN` or a first-party session cookie. The credentials determine the
  actor. `/health/live`, `/health/ready`, `/docs`, and `/openapi.json` are public. See
  [API tokens](configuration.md#api-tokens).
- API responses use `Cache-Control: no-store`. Request bodies are limited to 16 KiB. Host IDs select configured
  hosts only.
- HTTP errors include `code`, `message`, and a request ID when available. Validation errors omit submitted values.
  Check the HTTP status as well as the code. For example, `provider_not_configured` can be 422 or 503.
- Missing and foreign IDs share the same 404 response (`history_not_found` or `action_not_found`).
  After SSE headers, use the [snapshot](#snapshot-observation) or [legacy stream](#diagnostic-stream) error event.

## Browser authentication

| Route               | Authority and input                          | Result                                   |
|---------------------|----------------------------------------------|------------------------------------------|
| `POST /auth/login`  | Bearer, exact Origin, JSON `{}`              | Session view and rotated HttpOnly cookie |
| `GET /auth/session` | Cookie                                       | `{actor, expires_at, csrf_token}`        |
| `POST /auth/logout` | Cookie, exact Origin, JSON `{}`, CSRF header | 204 and expired cookie                   |

An explicit Authorization header selects bearer handling. Invalid credentials do not fall back to a cookie.
Cookie writes require the exact configured Origin, JSON, `X-CSRF-Token`, and non-cross-site Fetch Metadata if supplied.
Login applies the same transport checks with bearer authority in place of session CSRF.

The host-only `docksight_session` cookie uses `Path=/api/v1`, `HttpOnly`, `Secure`, and `SameSite=Lax`.
The defaults are eight hours absolute and one hour idle. Activity writes coalesce at 60 seconds and leave the absolute
expiry unchanged. Logout and credential rotation detach observers. Saved history and accepted work survive revocation.

Use `credentials: same-origin` for cookie requests and `credentials: omit` for separate-origin HTTPS bearer
requests. The latter reconnect after refresh. See [public-origin setup](configuration.md#public-origin-and-proxy-setup)
and [browser connection behavior](frontend.md#connection-and-recovery).

## Read responses

`GET /hosts` reads configuration without contacting Docker. Runtime responses contain redacted, allowlisted Docker
data. Docker's aggregate `health` (`starting`, `healthy`, `unhealthy`, or `null`) is independent of process `state`.
`last_healthcheck` is `passed` or `failed` if the latest probe from the current run is conclusive, otherwise `null`.
Older snapshots may omit it. Swarm service summaries return `null` for both health fields.

### Container search

`GET /hosts/{host}/container-search` matches `q` (1–128 characters) against names, images, and Compose projects as
a case-insensitive literal substring, and against IDs as a prefix. It searches all states on the selected host.
Supply both `group_kind` and `group_name` for an exact Compose or Swarm group. Swarm matches cover local containers.

Results are `{items, next_cursor}` in ascending ID order. `limit` is 1–50, default 20. Pass `before=next_cursor` with
the same host, query, and group. Use a returned ID to fetch details.

### Logs

The byte cap keeps the newest complete redacted lines in Docker output order. A tail scan over 8 MiB returns
`log_read_limit`. A timeout returns `runtime_timeout` without partial data. Diagnostic log excerpts can shorten the
oldest retained message and mark `truncated=true`.

## Saved investigations and workspaces

`POST /investigations` takes `{id: UUID, host: HostId}` and returns 201. Repeating the same ID, actor, and host reuses
the investigation. `GET /investigations/{id}` returns its metadata and workspace with a `turns` page from one snapshot.
Archives remain readable after their host or model is removed. Continuation requires a valid scope.

List, search, and turn pages return `{items, next_cursor}` with `limit` in 1–50. The investigation list and search
default to ten newest-active results. Turn pages default to twenty items in chronological order within each page.
Pass the opaque `next_cursor` as `before` with the same actor and query or investigation. Pages do not limit retention.

`POST /investigations/search` accepts `{q, limit?, before?}`. A nonblank `q` of up to 120 characters matches questions,
titles, and host IDs by case-insensitive literal substring. A question match includes `turn_id`, `excerpt`, and
half-open UTF-16 offsets `start` and `end`. A title-only or host-only match returns `match: null`.

Both workspace PATCH routes require `expected_revision` and update only supplied fields. Revisions are integers from
0 to 9,007,199,254,740,991. A stale write returns 409 `workspace_conflict` with the current workspace in `current`.
Investigation drafts are limited to 8,000 characters. Text exceeding bounds after redaction is rejected, as are
sensitive group identities.

`DELETE /investigations/{id}` returns 204 for owned, inactive history and conflicts while a turn runs. Deletion removes
the archive and workspace while retaining action records and submission tombstones. A retry of a deleted submission
returns 404 `history_deleted`. Unsupported snapshots return `history_unsupported` on direct reads or an unsupported
item in a page.

### Turn acceptance and Stop

`POST /investigations/{id}/turns` returns 202 `{snapshot: SavedTurn, created: bool}` after durable acceptance.
A question sends `kind: "question"`, `submission_id` (UUID), `expected_revision`, `query` (1–4,000 characters), and
optional `target` and `model`. Model selection is `{provider, model}`. Omission or `null` uses the configured default.

A clarification sends `kind: "clarification"`, `submission_id`, `expected_revision`, `clarification_of`,
`expected_parent_revision`, the exact saved `target`, and optional `model`. It uses the parent question verbatim.
Group targets are `{kind: "compose" | "swarm", name}`. Container targets are `{kind: "container", id, name}` with the
full 64-character Docker ID and observed name. The server revalidates the target against fresh observations.

Retry a lost acceptance response with the same `submission_id` and logical input. A matching receipt returns the saved
turn before current admission checks. Changed input conflicts. At most one turn runs per actor and host.

![Submit a saved turn, observe or reconnect, and explicitly stop](diagrams/saved-turn-observation.png)

`GET /turns/{id}` returns the authoritative snapshot. `POST /turns/{id}/cancel` settles the turn and returns the
winning terminal snapshot, including on repeated Stop or a race with completion. Restart marks abandoned running
turns `interrupted`. Reads never generate an answer or prepare a replacement action.

Saved states are `running`, `completed`, `awaiting_selection`, `failed`, `stopped`, and `interrupted`. Snapshots are
bounded to 2 MiB, 100 progress entries, and 133 trace steps. Storage failures return 503 `storage_unavailable`.
Capacity failures use `history_capacity`. See [process state and limits](configuration.md#process-state-and-recovery).

### Snapshot observation

`GET /turns/{id}/events` sends the latest committed full `SavedTurn`, coalesced newer revisions, and ten-second
heartbeats. Up to four observers can attach. A terminal snapshot closes the stream.

```text
event: turn.snapshot
id: 12
data: {"schema_version":1,"id":"turn-uuid","request_id":"original-request","revision":12,...}

: heartbeat

```

SSE IDs identify committed revisions. Reconnect by reading or observing the same turn to receive its latest snapshot.
A disconnect or loss of cookie authority detaches the observer while accepted work continues. The snapshot's
`request_id` belongs to the original submission. `X-Request-ID` identifies the observation request.
Mid-stream storage failures use `event: error` with `{schema_version: 1, code, message}`.

### Context usage

`include_context_budget=true` adds `context_budget` to saved turns returned by investigation detail, turn lists,
submission, turn reads, Stop, and snapshot SSE. Without the flag the field is omitted. The value is `null` before
the first measurement.

| Field                 | Meaning                                                    |
|-----------------------|------------------------------------------------------------|
| `used_tokens`         | Latest measured or estimated usage. Can be zero or `null`. |
| `window_tokens`       | Limit for the same scope, or `null` when unknown.          |
| `scope`               | `total` for a shared input and output window, or `input`.  |
| `measurement`         | `provider`, `estimate`, or `unavailable`.                  |
| `state`               | `ready` or `compacting`. Terminal snapshots use `ready`.   |
| `last_context_change` | Last completed context change, or `null`.                  |

A change has a rising turn-local `sequence` and a `kind` of `summarized`, `provider_compacted`, or `trimmed`.
`before_tokens` and `after_tokens` are both set for comparable counts or both `null`. Context reduction preserves
the saved archive. Terminal reads restore the last measurement even after an observer disconnects.

### Debug previews

`GET /debug/model-trace` returns `{available: boolean}` for a first-party cookie session.
`POST /investigations/{id}/turns?debug_trace=true` can return a one-time `X-DockSight-Debug-Trace-Key` header for a
newly accepted question. The question can be accepted without a preview.

After a turn is `completed`, `failed`, `stopped`, or `awaiting_selection`, send `POST /turns/{id}/debug-trace` with `{}`
and the key in that same header. Capturing and consuming previews require the first-party session with Origin and
CSRF checks. The key is bound to the actor, session, and turn. The response is `{turn_id, steps, truncated}`.
Unavailable previews return 404. Unclaimed previews expire 60 seconds after `finished_at`.

Preview rows contain screened `exploration`, `proposal`, or `rejected` details keyed by trace step ID.
Saved snapshots omit preview content. See [debug setup](configuration.md#debug-previews).

## Dependency status

`GET /system/status` reports independent `docker`, `provider_check`, and `model_check` results with `state`, `code`,
`message`, and a UTC `checked_at`. States are `available`, `unavailable`, and `not_checked`. Dependency failures are
HTTP 200 results. Invalid selection, unknown host, and authorization failures use HTTP errors.

Supply `host` to check Docker, and both `provider` and `model` to check a different configured selection. Omission uses
the default model and leaves Docker `not_checked` when no host is supplied. Provider unavailability can leave the model
`not_checked`. Metadata availability only establishes the result of the probe. `/health/live` checks the process,
and `/health/ready` also requires completed startup recovery and healthy storage.

## Model selection

`GET /model-providers` returns the default selection and configured provider metadata without a provider request.
Provider IDs include `ollama`, `openai`, `anthropic`, `gemini`, `deepseek`, and `compatible`.
`GET /model-providers/{provider}/models` returns `models: [{id}]`, state (`ready`, `stale`, or `unavailable`), a safe
`code`, nullable `checked_at`, and `refreshing`. A stale read can return the previous catalog while a refresh runs.
`refresh=true` requests a refresh and shares any fetch already in flight.

Saved turn requests use `model: {provider, model}`. Legacy requests use `model_selection`. Omitting selection uses the
server default. An unconfigured provider or unlisted model returns 422. Explicit defaults and configured fallback
aliases can be selected without a successful catalog read. See [model catalogs](configuration.md#model-catalogs).

## Diagnostic stream

`POST /chat/turns` is the compatibility stream for legacy clients. Send `host`, `query` (1–4,000 characters), optional
`session_id` and `submission_id` (UUIDs), and optional `model_selection`. Use streaming `fetch` or `curl -N`.

`turn.started.session_id` identifies the saved investigation. For follow-ups send the same session ID. Retry a lost
response with the same submission ID and input. Omitting `submission_id` creates a fresh submission. Sessions are bound
to the actor and host. A foreign or wrong-host session returns `turn.failed` with `session_not_found`.

| Event                                      | Meaning                                                         |
|--------------------------------------------|-----------------------------------------------------------------|
| `turn.started`                             | Contains the session ID.                                        |
| `tool.started`, `tool.completed`           | Tool progress.                                                  |
| `trace.started`, `trace.step`              | Trace identity and step updates. Merge steps by `id`.           |
| `answer.ready` or `clarification.required` | Validated answer or a choice among observed targets.            |
| `turn.completed` or `turn.failed`          | Terminal result. After headers, failures use SSE with HTTP 200. |

Events carry `schema_version: 1`, `request_id`, and `turn_id`. SSE comments are heartbeats. Retain received trace steps
if the stream fails. Saved trace rows and their legacy projection use `response: null` and `response_truncated: false`.
Use [saved snapshots](#snapshot-observation) to recover interrupted observation and the saved Stop route to cancel.

Use `group: {kind, name}` or `container_id` for explicit scope. The two are mutually exclusive. Provide a full Docker
ID. Explicit target failures do not fall back to another resource. To answer `clarification.required` via this route,
send the original query with the same `session_id` and one offered target.

| Generation code       | Meaning                                                   |
|-----------------------|-----------------------------------------------------------|
| `model_unavailable`   | The selected model is missing or inaccessible.            |
| `model_not_supported` | The provider rejected the request or required capability. |
| `model_context_limit` | The input exceeds the available model context.            |
| `model_truncated`     | Generation ended at its output limit or was truncated.    |

Before streaming, `model_unavailable` and `model_not_supported` map to HTTP 422. Provider response bodies are withheld.

## Host overview

Host and group reports are server-owned snapshots available independently of model-selected widgets.
In legacy SSE the fields below are under `answer.ready.answer`. Evidence references point to observations from the turn.

| Scope           | Answer field    | What the report covers                                                          |
|-----------------|-----------------|---------------------------------------------------------------------------------|
| Host incident   | `host_overview` | Up to 200 local containers, 32 displayed members, and 32 targets for narrowing. |
| Compose project | `group`         | Local containers in the observed project and their process and health state.    |
| Swarm stack     | `group`         | Services and desired/running task totals. Logs cover only the selected node.    |

Reports mark omitted inventory or evidence with `truncated`. Both can automatically attempt up to four local log reads
with up to 200 lines and 4 KiB per container. Per-member log coverage uses `collected`, `failed`, or `not_collected`.
A collected excerpt can be empty. Host `attention` flags observed candidates for review, separately from `running`.

Broad incident questions can collect a host overview before model exploration. Explicit container or group scope
limits observation to that target. Follow-up diagnoses collect fresh observations. Historical cards stay snapshots.

## Group targets and cause assessment

The server resolves explicit targets against Docker metadata. Ambiguity returns 1–32 observed candidates in
`selection.candidates`. Saved turns enter `awaiting_selection`. Legacy SSE sends `clarification.required` followed by
`turn.completed`. A clarification uses the original question and revalidates the selected target.

Optional `cause` records model-authored `immediate`, nullable `underlying`, up to four `unknowns`, and supporting
`evidence_ids`. Evidence references are validated. Cause text remains an assessment. Final narrative follows the
question language unless the operator requests another language. Evidence text and schema keys retain their values.

## Actions

`POST /actions` prepares an action using `host`, a full Docker `container_id`, and `operation` (`restart` or `stop`).
Diagnoses can already include prepared IDs in a card's `actions`. Optional `recommendation` points to an existing
`action_id` and can include a sanitized `reason` of up to 240 characters. If preparation fails with a typed error,
the card retains its facts and exposes `actions_code` with an empty `actions` list.

![Prepare or read an action, then explicitly confirm execution](diagrams/action-overview.png)

Review the exact target and operation before sending confirmation. Preparations expire after five minutes by default.
The server revalidates the target before dispatch.

```http
POST /api/v1/actions/ACTION_ID/execute
Authorization: Bearer TOKEN
Idempotency-Key: review-restart-1
Content-Type: application/json

{"confirmed": true}
```

Inspect the returned state (`prepared`, `running`, `succeeded`, `failed`, `expired`, or `indeterminate`) for the action
outcome. Use `GET /actions/{id}` to recover after a lost response. The same key can recover the retained execution.
A different key cannot execute the action again. A started mutation continues after disconnect.

`indeterminate` means the Docker outcome is unknown. Further mutations of that exact target stay blocked until
offline reconciliation, including after restart. Reading another unexpired preparation for that target returns 409
`target_indeterminate`. Never automatically retry a Docker mutation.
See the [action lifecycle](architecture.md#prepared-action-lifecycle) and
[reconciliation procedure](configuration.md#action-reconciliation).
