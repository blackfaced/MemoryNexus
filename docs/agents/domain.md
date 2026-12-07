# Domain Docs

How engineering skills should consume MemoryNexus domain documentation.

## Layout

This is a single-context repository.

- Read root `AGENTS.md` first; it holds global hard boundaries and branch navigation pointers.
- Read root `GLOSSARY.md` for canonical terminology (active vs historical).
- Read relevant architecture decisions from `decisions/`. This repository uses `decisions/` for ADRs, not `docs/adr/`.
- Read `README.md`, `docs/TODO.md`, and focused docs under `docs/` or `apps/xiaomo/` for the area being changed.
- Read `CODING_STANDARDS.md` during code review for judgement-call invariants.

## Architecture decisions

Long-term decisions belong in `decisions/`, using the `ADR-00X-short-title.md` naming pattern. New ADRs must also update `decisions/README.md`.

Active starting ADRs and entry points:

- **ADR-027**: Local SQLite CLI personal-experiment feedback kernel (`Observation`, `Recommendation`, `Experiment`, `Outcome`) and freeze of the pre-ADR-027 legacy runtime.
- **ADR-028**: Shared task memory across local clients (`Task Identity`, `Task Record`, `Review Candidate`, `Task Context`).
- **ADR-029**: Repository onboarding and repeatable memory workflows.
- **ADR-030**: Current knowledge maintenance (correction-to-read delivery and pinned read-only bridge).
- **ADR-031**: Cross-host task relay and paired-device synchronization boundaries.
- **`apps/xiaomo/README.md`**: Optional macOS desktop client (`小魔`) consuming the local MemoryNexus CLI.

`ADR-001` through `ADR-026` document historical decisions and the frozen legacy runtime. Treat them as behavioral reference only unless an active issue explicitly targets legacy maintenance or contraction.

## Vocabulary and conflicts

Use active terms from `GLOSSARY.md`: `Task Identity`, `Task Record`, `Review Candidate`, `Task Context`, `Observation`, `Recommendation`, `Experiment`, and `Outcome`.

Pre-ADR-027 terms (`CognitiveSpace`, `Managed CognitiveSpace`, `Namespace`, `Source Record`, `Reference Adapter`, `Learning Attempt`, `Learner Journey Summary`, `Trace`, `FeedbackLoop`, `GrowthModel`, `PracticePlan`, `Surface`, `Thought Review`, `Dictation Coach`) describe the frozen legacy runtime and must not be introduced as dependencies of new work.

Do not introduce a competing agent-memory-retrieval system, generic memory cloud, second authoritative backend, or unapproved legacy expansion unless an ADR explicitly reopens that direction.

If work conflicts with an ADR or `AGENTS.md` boundary, flag the conflict explicitly rather than silently overriding it.
