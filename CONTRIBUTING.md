# Contributing to ONI Social Life content

Open a PR against `main` to add or update an online extension.

## Community packs

1. Create a v2 runtime JSON pack in the ONI Social Life Web pack editor or use an existing pack
   as a format reference. Use a stable unique ID such as `community.author-topic.zh` and save
   the JSON as `community-packs/<packId>.json`.
2. Set `pack.version` to a version such as `1.0.0` and provide a default display title.
   Each file contains exactly one locale (`en`, `ja`, `ko`, `ru`, `vi`, or `zh`).
   Use content requests, facts, and variables supported by the Mod's v2 contract.
3. If the pack requires another published pack, add an entry for your pack to
   `content-packs.json` with its `id` and `requiresPacks` list. The export fills in all
   remaining fields. Increase the pack version when updating released pack bytes.
4. Run `make export` and `make check`. Test the pack in the game's content pack manager
   against the target Mod release and include the validation result in your PR.
   The game performs the same runtime validation again on download.

## Official optional dialogue

Edit the source wrapper under `locales/zh/dlc.json` or `locales/zh/dlc/<packId>.json`. Keep its
existing pack and candidate IDs. Use draft flags until it is reviewed and ready to distribute.
Run `make export` and `make check` and commit the source, generated exports, and indexed version
together.

## Base packs

Submit changes for bundled text to the Mod repository. Its release workflow mirrors the
six base packs and updates `baseReleases` in the root index. The public repository accepts
extension and community content PRs independently of the Mod release schedule.
