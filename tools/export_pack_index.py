#!/usr/bin/env python3
"""Maintain the public repository's root content-packs.json."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
LOCALES = ("en", "ja", "ko", "ru", "vi", "zh")
ID = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*")
VERSION = re.compile(r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?")
DLC_PATH = re.compile(r"(?:dist/dlc|community-packs)/[a-z0-9]+(?:[._-][a-z0-9]+)*\.json")
DAILY_PACK = "hank.social-dlc.daily-topics.zh"
DIALOGUE_PACK = "hank.social-dlc.everyday-dialogue.zh"


def read_json(path: Path) -> dict:
    return json.loads(path.read_bytes())


def read_verified(root: Path, relative: str, digest: str) -> dict:
    raw = (root / relative).read_bytes()
    if len(raw) > 16 * 1024 * 1024 or hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError(f"Pack size or hash mismatch: {relative}")
    return json.loads(raw)


def community_items(root: Path):
    for source in sorted(root.glob("community-packs/*.json")):
        pack_id = source.stem
        if not pack_id.startswith("community.") or source.is_symlink():
            raise ValueError(f"Community pack must use the community.* namespace: {source.name}")
        path = source.relative_to(root).as_posix()
        if source.stat().st_size > 16 * 1024 * 1024:
            raise ValueError(f"Community pack exceeds 16 MiB: {path}")
        raw = source.read_bytes()
        payload = json.loads(raw)
        pack = payload["pack"]
        documents = payload["documents"]
        if not isinstance(documents, list) or not documents:
            raise ValueError(f"Community pack has no documents: {path}")
        locales = {document["locale"] for document in documents}
        if len(locales) != 1 or not locales.issubset(LOCALES):
            raise ValueError(f"Community pack must contain one supported locale: {path}")
        candidate_count = 0
        for document in documents:
            candidates = document["candidates"]
            if not isinstance(candidates, list) or not candidates or not document["request"]:
                raise ValueError(f"Community pack has an empty document or request: {path}")
            candidate_count += len(candidates)
        if candidate_count > 10000:
            raise ValueError(f"Community pack exceeds 10000 candidates: {path}")
        yield {
            "packId": pack_id, "version": pack["version"],
            "contractVersion": pack["requires"]["contractVersion"],
            "locale": next(iter(locales)), "hash": hashlib.sha256(raw).hexdigest(),
        }, path


def verify_base(root: Path, mod_version: str, release: dict, directory: str) -> None:
    if not VERSION.fullmatch(mod_version) or not VERSION.fullmatch(release["contentVersion"]):
        raise ValueError(f"Invalid base release version: {mod_version}")
    rows = release["packs"]
    if sorted(row["locale"] for row in rows) != list(LOCALES):
        raise ValueError(f"Base release {mod_version} must have all six language packs")
    for row in rows:
        pack_id = "hank.base." + row["locale"]
        path = f"{directory}/{pack_id}.json"
        if row["id"] != pack_id or row["path"] != path:
            raise ValueError(f"Invalid base pack path or id: {row['id']}")
        pack = read_verified(root, path, row["sha256"])["pack"]
        if (pack["id"], pack["packFormat"], pack["requires"]["contractVersion"]) != (
            pack_id, 2, release["contractVersion"]
        ):
            raise ValueError(f"Base pack identity mismatch: {path}")


def build(root: Path, old: dict) -> dict:
    required_fields = {"schemaVersion", "baseReleases", "extensionPacks"}
    if old.get("schemaVersion") != 1 or set(old) - {"baseSnapshot"} != required_fields:
        raise ValueError("Invalid content-packs.json")
    entries = old["extensionPacks"]
    dependencies = {row["id"]: row["requiresPacks"] for row in entries}
    if len(dependencies) != len(entries):
        raise ValueError("Duplicate extension id")
    dependencies.setdefault(DAILY_PACK, [DIALOGUE_PACK])

    releases = old["baseReleases"]
    for mod_version, release in releases.items():
        verify_base(root, mod_version, release, f"base-packs/{mod_version}")
    snapshot = old.get("baseSnapshot")
    if "baseSnapshot" in old:
        verify_base(root, snapshot["modVersion"], snapshot, "base-packs/current")

    packs = {}
    official = read_json(root / "dist/manifest.json").get("dlcPacks", [])
    sources = [(item, "dist/" + item["path"]) for item in official]
    sources.extend(community_items(root))
    for item, path in sources:
        pack_id = item["packId"]
        if (len(pack_id) > 120 or not ID.fullmatch(pack_id)
                or pack_id.startswith("hank.base.") or pack_id in packs):
            raise ValueError(f"Invalid or duplicate extension id: {pack_id}")
        if not DLC_PATH.fullmatch(path) or not VERSION.fullmatch(item["version"]):
            raise ValueError(f"Invalid extension path or version: {path}")
        digest = item["hash"].removeprefix("sha256:")
        pack = read_verified(root, path, digest)["pack"]
        if (pack["id"], pack["version"], pack["packFormat"], pack["requires"]["contractVersion"]) != (
            pack_id, item["version"], 2, item["contractVersion"]
        ):
            raise ValueError(f"Extension pack identity mismatch: {path}")
        title = pack["title"]
        if (not isinstance(title, dict) or "default" not in title
                or any(not isinstance(value, str) or not value.strip()
                       or len(value.encode("utf-16-le")) > 240
                       or any(unicodedata.category(char) == "Cc" for char in value)
                       for value in title.values())):
            raise ValueError(f"Invalid pack title: {pack_id}")
        requires = dependencies.get(pack_id, [])
        if not isinstance(requires, list) or not all(isinstance(value, str) for value in requires):
            raise ValueError(f"Invalid dependencies: {pack_id}")
        packs[pack_id] = {
            "id": pack_id,
            "version": pack["version"],
            "title": title,
            "locale": item["locale"],
            "contractVersion": item["contractVersion"],
            "path": path,
            "sha256": digest,
            "requiresPacks": sorted(set(requires)),
        }

    if len(packs) > 500:
        raise ValueError("The public catalog exceeds 500 packs")

    def visit(pack_id: str, active: set[str], complete: set[str], contract: int) -> None:
        if pack_id in complete:
            return
        if (pack_id in active or pack_id not in packs or len(active) + len(complete) >= 16
                or packs[pack_id]["contractVersion"] != contract):
            raise ValueError(f"Missing, circular or incompatible dependency: {pack_id}")
        active.add(pack_id)
        for required in packs[pack_id]["requiresPacks"]:
            visit(required, active, complete, contract)
        active.remove(pack_id)
        complete.add(pack_id)

    for pack_id, entry in packs.items():
        visit(pack_id, set(), set(), entry["contractVersion"])
    index = {"schemaVersion": 1, "baseReleases": releases,
             "extensionPacks": [packs[pack_id] for pack_id in sorted(packs)]}
    if snapshot is not None:
        index["baseSnapshot"] = snapshot
    return index


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    try:
        path = ROOT / "content-packs.json"
        old = read_json(path) if path.exists() else {
            "schemaVersion": 1, "baseReleases": {}, "extensionPacks": []}
        expected = json.dumps(build(ROOT, old), ensure_ascii=False, indent=2) + "\n"
        if len(expected.encode("utf-8")) > 1024 * 1024:
            raise ValueError("The public catalog exceeds 1 MiB")
        if args.check:
            if not path.exists() or path.read_text(encoding="utf-8") != expected:
                raise ValueError("content-packs.json is out of date")
        else:
            path.write_text(expected, encoding="utf-8")
        return 0
    except (OSError, KeyError, TypeError, ValueError) as error:
        print(f"Pack index: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
