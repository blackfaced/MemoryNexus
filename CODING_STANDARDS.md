# Coding Standards (Review Reference)

Read this file during **code review**, not implementation. Mechanical checks (formatting, Clippy, Rust tests, Python syntax, workflow/XiaoMo unit tests) live in `.github/workflows/ci.yml`; this file covers judgement calls that deterministic linters cannot enforce.

## 1. Error vs empty-state semantics

- Distinguish unreadable/missing sources from genuinely empty state. A missing database, unreadable session directory, or temporarily absent rollout file must surface an explicit source error and preserve last-known pending state rather than reporting zero items (see `#377`).
- Multi-source collectors (such as `apps/xiaomo/workboard.py`) must isolate single-source failures or oversized payloads so one bad record surfaces an error and stays recoverable without blocking healthy agents (see `#378`).

## 2. Authority, confirmation, and exact digests

- Keep `reported` execution, `candidate` review outputs, and `owner_confirmed` records strictly separated. Automatic capture or review generation must never silently promote content to confirmed authority.
- For digest-gated operations (such as bootstrap `apply` or publication approvals), confirm the code/Skill stops on digest mismatch and requires fresh owner confirmation rather than re-hashing and applying automatically.

## 3. Revision chains, staleness, and withdrawal

- Corrections must supersede earlier revisions and mark dependent summaries/candidates stale instead of appending contradictory parallel text.
- Withdrawals and retractions must purge or exclude withdrawn content from default reads, Lens/bridge inputs, and historical revision leaks while keeping only minimal identity/tombstone metadata needed to block re-import (see `#361`, `#382`).

## 4. Ledger isolation and fail-closed reads

- Keep task ledgers and personal-experiment ledgers separate; reject wrong database formats without mutation.
- On ledger read, schema, or binding failure, fail closed with an actionable error. Never silently create a missing formal ledger, switch to a fallback database, or substitute chat history / hidden provider memory.

## 5. Evidence and acceptance honesty

- Keep simulated/synthetic preflight results explicitly labeled as simulated and separate from real-client acceptance.
- Cross-client verification claims must reflect real client runs, never relabeled `client` tags; client-reported CLI events must not be described as server-side model-input proof.

## 6. Health and personal-experiment boundary

- Personal-experiment code, prompts, and Skills must never diagnose, interpret medical documents, prescribe treatment, or claim clinical effectiveness. Raw external advisor reports/transcripts remain ephemeral by default.

## 7. Frozen legacy runtime boundary

- Pre-ADR-027 surfaces (`src/api/`, `src/bin/memorynexus-mcp.rs`, PostgreSQL/Qdrant paths, `CognitiveSpace`, Reference/Study Buddy Adapters) are frozen until `#283` passes.
- Changes in legacy modules are acceptable only when fixing defects that block safe operation, audit/withdrawal correctness (like `#382`), or future contraction — never for new features or schema expansion.
