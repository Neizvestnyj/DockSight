# Changelog

Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Versions: [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
Date new releases by the latest commit for that version. Version links show the corresponding changes.

## [1.3.0] - 2026-12-12

### Added

- DeepSeek API support in the model selector, with model discovery, status checks, and structured Docker diagnoses.

### Changed

- Streamline the quick start and add reference tables for browser deployment, verification, and recovery.

## [1.2.0] - 2026-12-12

### Added

- Suggest Restart in the initial diagnosis when current observations support another startup attempt.
- Add an opt-in model preview for a single request in the browser's diagnostic trace.

### Changed

- Refresh backend and frontend runtime and development dependencies.
- Rotate automatic host log reads across projects and standalone containers within each severity level. Track skipped
  and failed reads separately from collected excerpts omitted from the model input.
- Shorten the HTTP API reference and diagram how to submit, reconnect to, and stop a saved diagnosis.

### Fixed

- Recognize quoted log evidence, Docker state labels, and valid causal wording in local model checks.
- Explain observed exit codes in diagnoses and container facts. Keep missing healthcheck results neutral for
  running containers.
- Review Restart against logs from the current container run and report Docker log collection gaps from the host snapshot.
- Give saved chat deletion a visible heading, wrap long chat titles, and explain what is removed or retained.
- Name evidence links by source, briefly highlight the matching observation, and keep source list selections in place.
- Use visible evidence labels for assistive technology and support trace navigation when scrolling is unavailable.
- Serve debug availability in saved API browser fixtures without affecting scenario-specific requests.

### Security

- Update ESLint's transitive `cross-spawn` dependency to address a Windows command injection advisory.

## [1.1.0] - 2026-12-02

### Added

- Show live context usage in the composer with `≈` for estimates. Report compaction and history omitted from model
  input separately from the token count.
- Fit Ollama, Google Gemini, and configured compatible requests to their context limits. Retain a recap for
  follow-ups, shorten oversized tool results for the model, and preserve the full investigation archive.
  Exact Gemini limit declarations take precedence over model metadata.
- Use native context compaction for supported OpenAI and Anthropic models while retaining fresh evidence for final
  diagnoses and preserving context-change indicators across saved turn reads.

### Changed

- Prepare dated changelog headings and version comparison links before merge for automated release publication.

## [1.0.0] - 2026-11-25

### Added

- Install DockSight with Docker Compose from a release. The backend and a web image that serves the built interface
  run behind one loopback origin, keep cookie login, stream diagnoses without buffering, and store state on a named
  volume. See `deploy/INSTALL.md`. Model access from Docker Desktop on macOS and Windows is not verified yet.
- Smoke-test the packaged deployment in CI with a deterministic local model, including login, session restore after
  backend recreation, streaming, and Docker inventory through the non-root backend.
- Publish each new version automatically after Backend, Frontend, and Secret scanning pass on the same `master`
  push. Releases contain `vX.Y.Z` images for Linux `amd64` and `arm64` that passed the smoke test, the changelog notes,
  and digest-pinned installation files. Failed publications resume the same draft and never move a published tag.
- Install, update, or install only the backend with one command: `install.sh` for Linux and macOS and `install.ps1`
  for Windows. The installer verifies the release `compose.yaml`, generates the API token, detects the Docker socket
  group, keeps existing settings on reruns, and prints the address and token.

### Fixed

- Return `runtime_timeout` without partial output when a Docker log read hits its deadline on Windows. Previously the
  deadline could fire slightly early and return `runtime_unavailable` or, over SSH with a TTY, a truncated log tail.

## [0.9.2] - 2026-11-23

### Changed

- Require an explicit request to send changes to a remote repository before pushing a branch.

### Fixed

- Stabilize the Docker log error-status test on slower CI runners while keeping checks for unread error bodies.

### Security

- Scan Git history for secrets with Gitleaks on pull requests to `master` and pushes to `master`.

## [0.9.1] - 2026-11-22

### Added

- Document the database schema by feature area, with foreign keys, cascade deletion, and retained records.

### Changed

- Require 95% combined backend coverage and 90% frontend line coverage. Add regression coverage for saved chat
  recovery, provider and Docker failures, and offline state maintenance.
- Start Demo with a new investigation. Open a simulated diagnosis with **View example** and return to the entry
  screen with **Exit Demo**.

### Fixed

- Explain how to retry or use Demo when the API connection fails at startup.

## [0.9.0] - 2026-11-21

### Added

- Search saved chats by question text, title, or host and open the matching question directly.
- Find containers on the selected host or group by name, ID prefix, image, or Compose project.

### Changed

- Close empty chat and container searches on outside clicks and retain entered queries.

### Fixed

- Show the last recorded healthcheck result for stopped containers and avoid false failures after normal stops.
- Show both diagnosis destinations for chats with questions or a draft and explain blocked actions on the button.
- Allow saved questions when the API confirms the selected model and the browser cannot read its catalog.
- Show active diagnoses in saved chats and remove the open-chat prompt from a new empty editor.
- Open saved chats directly from container details, including chats previously left on a container.
- Explain why sign-in is required when a connection retry finds an invalid session.
- Block diagnosis while another chat is working on the same host and show the localized reason on the action.

## [0.8.3] - 2026-11-20

### Changed

- Place the language selector beside the DockSight logo on the sign-in screen.
- Move chat storage details into workspace help and make the sign-out button easier to identify.

### Fixed

- Start a separate chat when diagnosing another container. Offer explicit continuation and keep earlier chats and drafts.
- Save a new chat after draft text or a diagnosis. Wait for model and scope checks before reporting unavailability.
- Keep text-field focus within the field border, including the model search and question editor.
- Report a Docker log timeout when the container metadata request exhausts the log read deadline.

## [0.8.2] - 2026-11-19

### Added

- Add the XERJ Corpus Hub contributor badge to the README.

### Changed

- Raise backend and frontend coverage floors in CI and show measured coverage in the README badges.
- Use one DockSight release version for the backend and frontend and enforce it in CI.
- Run the live browser diagnostics scenario once with a test API in frontend CI to catch UI and API contract drift.
- Refresh backend and frontend dependencies, CI tools, and Docker images. Frontend development requires Node.js 24.15
  or later in the Node.js 24 LTS line.

### Fixed

- Stabilize the browser test for automatic recovery after Docker status failures and stopping polls after rejected
  authorization.

### Removed

- Remove generated Design Taste files from version control.

## [0.8.1] - 2026-11-19

### Changed

- Organize the frontend by product capability, shared contracts, transport adapters, and application assembly while
  retaining investigation, session, and action behavior.
- Measure frontend coverage for all production TypeScript files and check module dependency boundaries.
- Keep frontend presentation styles with their owning controls and product modules.
- Enforce frontend type, accessibility, style, dependency, and unused-code checks locally and in CI.
- Enforce source ownership and provision frontend dependencies for shared backend CI checks.
- Document frontend module boundaries and investigation recovery behavior.
- Add a single command for verification, SQLite browser checks, and the local live test matrix.
- Preserve manual Markdown table alignment when updating documentation.

### Fixed

- Keep text entered during initial chat creation visible and save it after the chat is acknowledged.
- Ignore late initial chat replies after their workspace disconnects, preventing stale draft and preference writes.
- Block action confirmation after failed or mismatched reads until the original target is checked again.
- Restore live browser checks for saved investigations and the CSS Modules interface.

## [0.8.0] - 2026-11-11

### Added

- Saved API chats retain cards, evidence, clarification attempts, and bounded progress. The browser pages older chats
  and answers, restores acknowledged drafts and exact selections, and preserves local text on revision conflicts.
  Explicit history deletion preserves submission receipts and action protection.
- Local SQLite storage includes packaged forward migrations, exclusive process ownership, stopped-server status,
  and byte-preserving backups that reject source-file and source-sidecar destinations. The backend image prepares
  `/var/lib/docksight` for a durable directory mount.
- Durable action claims, dispatch markers, outcomes, and audit retain idempotency and exact-target uncertainty guards
  across restart. Cancelled callers retain an owned execution handoff.
- Supervised diagnostic jobs survive observer loss, deduplicate submission receipts, and stop only through explicit
  cancellation or shutdown. Startup marks abandoned work interrupted without resuming generation. Continuations use
  bounded successful question/summary context and collect fresh runtime evidence independently of the display archive.
- Offline state commands inspect, back up, migrate, and explicitly reconcile blocked targets under the backend lock.
  Reconciliation requires a fresh Docker observation and operator acknowledgement, preserves the unknown outcome,
  and invalidates old preparations without resending Docker commands.
- First-party browser login restores actor-bound sessions through an HttpOnly cookie with hash-only SQLite storage,
  absolute and idle expiry, credential-rotation revocation, and CSRF protection. Bearer API access remains available.
- History and workspace endpoints restore saved turns, handle revision conflicts, and accept duplicate-safe submissions.
  Snapshot streams reconnect without generation. Legacy chat streams share the retained diagnostic runner.

### Fixed

- System status browser checks wait for the stale response before advancing simulated time, avoiding timing failures.
- Diagnostic services start on Python 3.12 and 3.13 when type-only annotations reference the diagnostic use case.
- The connection form prefills the current browser's API address and distinguishes rejected browser origins,
  insecure-cookie configuration, and invalid tokens from an invalid API address.
- Focus refresh and deliberate navigation preserve unsaved draft ownership and observe accepted work started in
  another tab.
  Removed-host archives remain last-active without changing configured host preferences.
  Stop addresses the current saved turn without resubmitting work or detaching a newer turn after a late response.
- Active browser sessions remain refreshable at the supported minimum idle timeout. Session maintenance removes only
  expired or revoked browser records in batches of at most 100 and preserves saved history and action protection.
- Repeated Stop and shutdown requests share diagnostic cancellation without interrupting terminal cleanup or leaving
  saved turns running after their worker exits. Disconnecting a Stop caller preserves the owned cleanup.
- Creating a saved investigation enforces both byte quotas before saving its initial workspace and model context.
  Rejected creation preserves existing archives and actor preferences.
- A dispatch-marker commit that settles after its action deadline cannot send a late Docker command.
- Offline reconciliation audits the executing OS account independently of inherited username environment variables.
  An unavailable OS identity leaves the target blocked and its audit unchanged.
- Sanitized draft bounds and target labels are checked before storage without disabling unrelated writes.
  Archive reads withhold inconsistent snapshots and keep active turn metadata consistent with the initial turn page.
- Action reads keep blocked exact targets unavailable. Durable audit retains originating request and diagnostic turn
  correlation after history deletion and restart.
- Backups reject existing destination journals and remove only partial files created by the failed invocation.

### Changed

- SQLite is the default state backend. Startup locks, migrates, and recovers state before readiness. Shutdown settles
  diagnostic and action work before closing adapters. Explicit memory mode retains its session capacity and idle expiry.
- Keep temporary agent plans and review artifacts out of version control.
- Architecture checks keep SQLAlchemy, Alembic, and file-locking libraries inside adapters.
- Browser startup restores first-party cookie sessions before offering explicit Demo entry. Separate-origin bearer
  access remains transient. Detached diagnostic views recover accepted work through reads without resubmitting it.
  Reopened action review requires current server state and renewed confirmation without preparing a replacement.
- Isolated HTTP-process and production-browser checks cover SQLite crash recovery, reloads, tab conflicts, and saved
  action protection. Opt-in checks use owned Docker resources and an existing local model for recovery and continuation.
  HTTPS authentication fixtures keep their cookie policy independent of local HTTP configuration.
- Configuration and contributor guides document exact browser origins, durable volume ownership, offline state recovery,
  and dedicated persistence checks. Native backend diagrams and English Demo screenshots match the saved-chat workflow.

## [0.7.0] - 2026-11-01

### Added

- `make update-deps` upgrades backend and frontend runtime and dev dependencies within declared version ranges.
- `DOCKSIGHT_API_TOKENS` defines named operators, each with its own bearer token. Diagnostic sessions and prepared
  actions belong to the operator whose token created them, and audit records name that operator.
  `DOCKSIGHT_API_TOKEN` keeps working as the `operator` identity.

### Changed

- Shorter README, contributor guide, and technical references, with shared Markdown style rules.
- Action-store regression coverage protects owner isolation, retention, concurrent claims, cancellation, and
  indeterminate target blocks.
- Backend failures carry transport-independent categories. The HTTP adapter translates them into the existing
  response statuses without changing public error codes, messages, or diagnostic stream events.
- Architecture checks enforce independent inbound and outbound adapters, with concrete wiring confined to bootstrap.

### Fixed

- Dependency updates keep pytest compatible with the unused-fixture check.
- Browser checks wait for selection menus to finish rendering before reading their option target, avoiding
  timing-dependent failures immediately after opening a menu.

### Security

- Frontend tooling uses minimatch `11.0.1` or newer within `11.x` to fix CVE-2026-118764.
- The compatible provider no longer falls back to `OPENAI_API_KEY` or `DOCKSIGHT_OPENAI_API_KEY`, so an OpenAI key is
  never sent to a third-party or local endpoint. Use `DOCKSIGHT_MODEL_API_KEY` or `DOCKSIGHT_COMPATIBLE_API_KEY`.

## [0.6.0] - 2026-11-01

### Added

- Apache-2.0 license for the public repository and third-party notices in frontend builds.
- Docker healthcheck status appears separately from process state in container facts, diagnostic cards, inventory,
  and Compose members. Running unhealthy containers receive bounded diagnostic logs even without restarts.
  Missing health observations remain unknown. Probe commands and output are not exposed.
- Local Docker/model regression scenarios cover clean shutdowns, OOM, unexplained exits, failing healthchecks, and
  dependency follow-ups. Checks flag selected contradictions in explanations and recommendations, including unsupported
  claims that failures are unrelated. Other claims still need review.

### Changed

- Consolidated setup guides for host scope, evidence limits, providers, and connection errors, with current English Demo
  screenshots and diagnostic diagrams. README now covers diagnosis and confirmed actions, with CI and license badges.
  Release links point to merged commits. Contributor rules omit a stale version.
- Selection menus share custom styling, keyboard navigation, typeahead, and explicit selected or disabled states.
  Optional diagnostic-scope guidance appears beside a help button, available by hover, focus, or tap.
- Container card headers show process state only, with healthchecks in separate facts. Stopped containers identify the
  last reported check. Exited states are neutral and nonzero exit codes are highlighted.
- General incident questions return a bounded host overview across projects and ungrouped containers, with observed
  state, log coverage, collection limits, and optional focused investigations. Named ambiguity still requires a target
  choice. Additional log reads retain their evidence, and unavailable actions preserve collected observations.
  Updated diagnostic diagrams and documentation. Live regressions use mixed hosts and production log limits.

### Fixed

- Docker log deadline regressions send valid multiplexed frames during slow delivery, avoiding platform-dependent
  scan-limit failures in the timeout scenario.
- Healthy Compose-group diagnoses offer model cards only when their required data was collected. Group-only evidence
  supports group cards without unsupported individual-container cards. Final generation and repair share this
  restriction. No-card replies preserve empty public card lists through provider schema conversion.
- Host model projections limit repeated member detail. Final generation omits unvalidated prose drafts across scopes
  and recaps bounded latest lifecycle facts. Causal guidance separates clean shutdowns and unknown stop reasons from
  old errors. Model explanations still require review. Schema guidance places unresolved causes in unknowns.
  Repeated reads reuse current-turn evidence references. Redundant tool batches end exploration.
  Follow-ups label earlier questions and summaries as historical context and collect fresh facts.
  Ollama context-window exhaustion is distinguished from the response token limit, with localized guidance.
- Docker log tails retain transport timeouts and abort at a fixed deadline. Stalled or slowly delivered responses
  release worker capacity and cannot return partial logs as a successful read or prevent backend shutdown.

## [0.5.0] - 2026-10-31

### Fixed

- The Docker diagnosis/restart regression uses precollected container and log evidence and reports stream failures
  directly instead of failing with a missing-answer lookup.
- Provider/model selection initializes on Python 3.12 and 3.13 by deferring type-only settings annotations.
  Backend CI uses Node.js 24 actions and a fixed Ubuntu image. A compatibility failure leaves the other version running.
- Language selection fits its option labels without clipping.
- Dialogs close on an outside click while preserving drafts and prepared actions. Clicks inside and text selection
  remain within the dialog without dismissing it.
- Model generation distinguishes missing or inaccessible models from unsupported requests, with guidance
  to check the model name and API-key access. Provider response bodies remain private.
- Bounded Docker logs and diagnostic byte budgets retain the latest output. Viewers show the retained UTC date range and
  order. Oversized scans return an error.
- Final and repair schemas restrict evidence references to the current turn.
  A noisy SQL-log follow-up covers exact-container evidence, card content, and response language.
- Explicit container references preserve container scope when a Compose project has the same name,
  allowing dependency follow-ups to continue the existing conversation with fresh observations. Server tool scope keeps
  earlier group context from adding unrelated container cards to the new answer. Exact-target status and bounded logs
  are collected before model exploration. The server fills missing cards from those facts.
  Status remains available when logs fail.
- Untyped container/project name collisions ask which resource to investigate. The choice retains the question and
  conversation. Container reads use a freshly validated full Docker ID.
- Diagnostics and New investigation open an empty conversation, clear the draft, and focus the question input.
- Bare incident questions ask which observed Compose project or Swarm stack to diagnose when several are available,
  before collecting unrelated container logs. Named-group questions retain automatic scope resolution.
- Choosing a clarification scope continues the original question in one history entry. The selected group stays visible
  while the diagnosis runs. Unrelated answers and the next question's draft are preserved.
- Log-only answers keep the container name captured by Docker in panel headings and observation sources, even when the
  model omits the status card or its snapshot evidence.

### Added

- Header provider/model selection with searchable catalogs, server-managed credentials, and temporary per-tab choices.
  Catalogs refresh on demand with bounded caching and retain previous choices on failure. Switching preserves the
  investigation and prepared actions. Requests without a selection use the configured default model.
- A graceful-shutdown live scenario checks tail retention and detects unsupported attribution of process stops to SQL
  request errors. The causal check currently exposes a remaining local-model limitation.
- Gemini provider with a default Google endpoint, environment-based API keys, metadata checks, and preserved tool-call
  signatures for multi-step diagnostics. The status panel recognizes Gemini. Configuration uses 3.5 Flash-Lite because
  Google restricts 2.5 Flash-Lite generation for new users.
- An opt-in two-turn live regression checks group-to-dependency follow-ups in the same session against isolated Docker
  workloads and local models, including a container/project name collision and original evidence retention.
- An unscoped live scenario checks clarification before model calls and the selected project's complete failure cards.
  Language assertions distinguish verbatim Docker log text from model-authored explanations.

## [0.4.0] - 2026-10-30

### Added

- Opt-in end-to-end diagnostics using isolated Docker Compose workloads and configurable local Ollama models, including
  real browser flows, exact-resource evidence checks, and retained diagnostic artifacts.
- Optional root Make commands with English help for setup, development servers, checks, tests, and frontend builds.

### Changed

- Informal group names resolve against observed Compose/Swarm targets. Ambiguous requests offer a choice and continue
  the original question with the selected scope, preserving the follow-up draft.
- Each container's state, logs, and environment appear together with links to original observations. Action controls are
  more prominent. Log, trace, and observation disclosures animate while respecting reduced motion.
- Backend hooks and CI enforce 90% combined line and branch coverage, with missing-line output and optional HTML
  reports. Live Docker/model checks are selected by integration risk and remain opt-in.
- Numeric release versions stay aligned across backend metadata and the lockfile. Release notes use dated categories
  and summarize related outcomes across commits.

### Fixed

- Identical model card proposals no longer produce duplicate cards or prepare duplicate action controls.
- Ollama structured responses use schema descriptions. Validation rejects placeholder or reference-only causes.
  Repair instructions preserve separate container cards and action constraints.

## [0.3.0] - 2026-10-29

### Added

- Compose-project and Swarm-stack diagnostics with participant states, service replica counts, and explicit coverage
  gaps. Failure logs cover up to four local problem containers. Remote Swarm-node logs and group-wide mutations are
  unsupported.
- Optional group selection and resource-grouped evidence sources with observation times and direct links from cards.

### Changed

- Setup, configuration, examples, and contributor documentation are consolidated around refreshed English demo
  screenshots.
- Local hooks reject commits and direct pushes to `master`. Contribution rules require ongoing release notes.

### Fixed

- Free-form questions resolve known group names and unambiguous typos before model exploration. Collected problem
  containers retain factual cards even when the model omits them.
- Evidence IDs cannot be used as Docker resource IDs. Explanations distinguish immediate failures from unresolved causes
  and follow the question's language.
- Returning through the logo preserves the active diagnosis. The question shortcut appears only when its input is
  offscreen.

## [0.2.0] - 2026-10-28

### Added

- Responsive React workspace with Docker inventory, evidence-linked investigations, and confirmed actions.
- Visibly separate demo scenarios for trying investigations and confirmed actions without Docker or a model.
- Read-only container overview for state, metrics, logs, and allowlisted environment values, with automatic inventory
  refresh that preserves earlier diagnostic observations.
- Authenticated streaming diagnoses with tool progress, cancellation, connection-error recovery, and linked evidence
  cards.
- Independent API, Docker, provider, and model availability indicators, including checks that do not generate model
  answers.
- Temporary per-turn traces with durations, available token usage, sanitized model responses, tool calls,
  and validation errors.

### Changed

- Suggested actions are distinct from other permitted operations. Confirmation identifies the exact prepared target, and
  lost execution responses are recovered by reading the action without automatically repeating a Docker mutation.

### Fixed

- Mixed-container model proposals resolve to the correct resources. Inventory refresh, host navigation, and composer
  layouts preserve usable controls across desktop and mobile views.

### Security

- API credentials remain in browser memory. Logs, environment values, and API/model text render as text.

## [0.1.0] - 2026-10-27

### Added

- Authenticated REST API and SSE diagnostics with typed UI cards and evidence references, plus public health and API
  docs.
- Docker inventory, state, logs, metrics, allowlisted environment values, and stack summaries over local, verified SSH,
  or mTLS connections.
- Configurable Ollama, OpenAI, Anthropic, and OpenAI-compatible model adapters.
- Host-scoped diagnostic sessions with bounded tool work, concurrency limits, and turn deadlines. Session and action
  state is held in memory, resets on restart, and requires a single backend worker.
- Expiring restart/stop proposals with explicit confirmation, target revalidation, idempotency, and execution audit
  events.
- Non-root Python 3.14 backend image, reproducible Compose failures, and an HTTP demo client.
- Hexagonal backend boundaries, strict quality checks, API/architecture guides, and editable Draw.io diagrams.

### Security

- Models receive read-only tools. Tool arguments, resource scope, and evidence references are validated. Inspect fields
  and environment values are allowlisted, and logs are sanitized before model requests or application logging.
- Prepared actions are bound to the caller and exact target. Unknown mutation outcomes block conflicting actions.
  Runtime mutations are never retried automatically.

[1.3.0]: https://github.com/Neizvestnyj/DockSight/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/Neizvestnyj/DockSight/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/Neizvestnyj/DockSight/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/Neizvestnyj/DockSight/compare/b7edadae82e4dbb6ee15c84ff77725599f5e7838...v1.0.0
[0.9.2]: https://github.com/Neizvestnyj/DockSight/compare/e2f3e24f812b4476729d8667b8fc40c00e54184f...b7edadae82e4dbb6ee15c84ff77725599f5e7838
[0.9.1]: https://github.com/Neizvestnyj/DockSight/compare/0c0e44e43fa51d5bb73d4b795069efb753db44ab...e2f3e24f812b4476729d8667b8fc40c00e54184f
[0.9.0]: https://github.com/Neizvestnyj/DockSight/compare/9b3c9ad9a5d0e286dbfce2ec9e9b2b1ab803f415...0c0e44e43fa51d5bb73d4b795069efb753db44ab
[0.8.3]: https://github.com/Neizvestnyj/DockSight/compare/b54aceecda216fb6c276638c120bae21814f9b40...9b3c9ad9a5d0e286dbfce2ec9e9b2b1ab803f415
[0.8.2]: https://github.com/Neizvestnyj/DockSight/compare/0fc86b6bbaea631f299d85501052d08a5cb145c9...b54aceecda216fb6c276638c120bae21814f9b40
[0.8.1]: https://github.com/Neizvestnyj/DockSight/compare/35d18d7...0fc86b6
[0.8.0]: https://github.com/Neizvestnyj/DockSight/compare/ea1929b...35d18d7
[0.7.0]: https://github.com/Neizvestnyj/DockSight/compare/3c69d1a...ea1929b
[0.6.0]: https://github.com/Neizvestnyj/DockSight/compare/093f3c7e0a90251cfe73aba503576bd2280cca12...3c69d1ac9d2316bf84582ec230c5290779967cf7
[0.5.0]: https://github.com/Neizvestnyj/DockSight/compare/83c8fa477bfc63aa4c0d4f21f33bf676c0649e41...093f3c7e0a90251cfe73aba503576bd2280cca12
[0.4.0]: https://github.com/Neizvestnyj/DockSight/compare/5ac9a9ed6db7ec57b6ae3848365fb24adfc25b32...83c8fa477bfc63aa4c0d4f21f33bf676c0649e41
[0.3.0]: https://github.com/Neizvestnyj/DockSight/compare/bced0aeab5c9287e4dd4916e9b6631b5a017cdf9...5ac9a9ed6db7ec57b6ae3848365fb24adfc25b32
[0.2.0]: https://github.com/Neizvestnyj/DockSight/compare/bc073208b7a7f7ec33f227ffa70c3fb895fd3680...bced0aeab5c9287e4dd4916e9b6631b5a017cdf9
[0.1.0]: https://github.com/Neizvestnyj/DockSight/commit/bc073208b7a7f7ec33f227ffa70c3fb895fd3680
