# oni-ai-social-i18n

Public content downloads for ONI Social Life. The Mod includes six offline base packs and
reads this repository's `content-packs.json` when a player opens Online packs.

- `extensionPacks` lists available downloads with their versions, languages, compatible runtime
  contracts, dependencies, paths, and SHA-256 checksums.
- `baseReleases` maps each synchronized Mod version to a base content version and six
  immutable pack files under `base-packs/<modVersion>/`. The Mod release workflow owns these files.
- `baseSnapshot` records the latest six base packs under `base-packs/current/` for this
  branch. Mod pushes to `main` or `release/test` update the matching i18n branch.
- Official optional dialogue is authored under `locales/zh/dlc*`; community packs may use any of
  the six supported locales and live under `community-packs/`.
- Players can download merged extensions without waiting for a new Mod release. See
  [CONTRIBUTING.md](CONTRIBUTING.md) for the PR workflow.

The structured catalogs below retain the original schema-v2 editorial structure and validation.
The Mod repository owns the active source for bundled base content. The complete stable locale
set is `zh`, `en`, `ko`, `ru`, `ja`, and `vi`.

- `contracts/` owns language-neutral UI keys, prompt IDs, storylets, Chronicle pools and slots.
- `locales/<locale>/` owns that locale's complete text, Dialogue candidates and Chronicle
  templates. Candidate/template IDs are stable only within their locale.
- `links/` records optional translation/adaptation provenance and never enters runtime identity.
- `provenance/` binds every non-Chinese content file to the exact reviewed Chinese source hash;
  stale source or target hashes block stable/shipped locales.
- `glossary.json` owns terminology across all six planned release languages. A `null` target
  term means that language has not yet received an approved translation.
- `dist/` is deterministic generated runtime input. Never edit it by hand.
- `manifest.json` alone controls locale lifecycle and shipping. Only complete `stable` locales
  ship; machine-generated `draft` content never does.

Run `make export` to regenerate `dist/` and the public index. Run `make check` before review.

Translate and review the target locale directly in the same JSON structure as the Chinese source.
Keeping IDs, turns, slots, variables and scene context in place avoids a lossy export/re-import step.
Review evidence is recorded separately; only approved JSON changes may advance authoring status.

## Fallback boundaries

UI and Prompt resolve one key at a time. Dialogue resolves one complete `storyletId` pool;
Chronicle resolves one complete `poolId`. Resolved exports always record `resolvedLocale`, so a
fallback pool cannot masquerade as requested-locale content or mix languages inside one unit.

Stable locales require 100% exact native UI and Prompt content plus an exact native pool for
every Dialogue storylet and Chronicle pool. Any normal fallback is a release error. Draft and
stale entries remain structurally validated but are excluded from dist.

## Optional DLC packs

The original pack uses `locales/zh/dlc.json`. Additional independent packs use
`locales/zh/dlc/<packId>.json` and keep their runtime pack ID as their filename. Each schema-v2 wrapper
contains `locale`, `status`, `approved`, `exportable`, `contractRevision`, and raw
runtime `content` (`pack` plus whole-beat `documents`). `make validate` checks draft
packs, including facts, partition coverage, one six-tone anchor per ordinary slot,
and the static 24-character text limit. Runtime checks the limit again after binding
dynamic placeholders.

Normal export writes the original pack to `dist/dlc/zh.json` and each named pack to
`dist/dlc/zh.<packId>.json`. Each pack requires the exact combination
`status: "reviewed"`, `approved: true`, `exportable: true`, and `contractRevision: 1`.
A valid `draft` keeps both flags false and exports nothing; inconsistent approval
flags fail validation. This family does not require six-language copies or alter
the existing UI, Prompt, Dialogue, or Chronicle completeness gates and fallback rules.

The runtime manifest adds optional `dlcPacks` entries only for exported packs. Each
entry records `locale`, `path`, `packId`, `version`, `packFormat`, `contractVersion`,
`contractRevision`, and the SHA-256 `hash` of the exact UTF-8 pack bytes, including
their final newline. These entries enter the root `snapshotHash`; legacy locale
`familyHashes` and snapshots remain independent. With no approved DLC, all existing
runtime files retain their original bytes. Approval tests use explicit temporary
fixture copies and never change the real source approval state.

## Chronicle stability and compatibility

Every locale has `stability/chronicle.json`. Published `(locale, templateId)` identities are never
reused; retired templates stay present with `deprecated: true`. Old-save mappings live under
`contracts/compatibility/` and the frozen compatibility dist. Compatibility does not require a
new locale to copy historical zh/en IDs.
