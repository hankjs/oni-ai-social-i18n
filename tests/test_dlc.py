"""Pure Python tests for the isolated DLC family; no dist or real approvals."""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from dlc import TONES, export_dlc, validate_dlc
from i18nlib import authoring_report, export_dist, validate_catalog, validate_schema_files


def draft_fixture() -> dict:
    values = ["chat", "invite", "tease"]
    candidates = []
    for value in values:
        for index in (1, 2):
            candidate = {
                "id": f"fixture.reply.{value}.p{index:02}", "fallback": True,
                "when": {}, "weight": 1,
                "expression": {"cell": value, "slot": "base", "kind": "fallback",
                    "truth": "C", "requiredFacts": [], "evidence": [],
                    "communicates": [], "tune": "chat", "named": "b",
                    "presentationIntent": "none"},
                "turns": [{"speaker": "a", "text": "随便说两句就好。"}],
            }
            if index == 1:
                candidate["tones"] = {tone: "闲话也能随意说。" for tone in TONES}
            candidates.append(candidate)
    return {
        "schemaVersion": 2, "locale": "zh", "status": "draft",
        "approved": False, "exportable": False, "contractRevision": 1,
        "content": {"pack": {"packFormat": 2, "id": "fixture.dlc", "version": "1",
            "title": {"zh": "显式测试夹具"}, "requires": {"contractVersion": 2}},
            "documents": [{"request": "dlc/reply", "locale": "zh",
                "expression": {"schema": "social-dlc-v4", "situation": "reply",
                    "beat": "unfamiliar", "partition": {"axis": "tune",
                        "values": values,
                        "cells": [{"id": value, "values": [value]} for value in values]}},
                "candidates": candidates}]},
    }


def paired_fixture() -> dict:
    payload = draft_fixture()
    documents = payload["content"]["documents"]
    reply = documents[0]
    reply["expression"]["beat"] = "friend"
    anchor = copy.deepcopy(reply["candidates"][0])
    stages = ["friend", "best_friend", "crush", "lover", "partner"]
    opening = {"request": "dlc/expression", "locale": "zh",
        "expression": {"schema": "social-dlc-v4", "situation": "S01", "beat": "open",
            "partition": {"axis": "stage", "values": stages,
                "cells": [{"id": stage, "values": [stage]} for stage in stages]}},
        "candidates": []}
    for stage in stages:
        row = copy.deepcopy(anchor)
        row["id"] = f"fixture.open.{stage}"
        row["expression"]["cell"] = stage
        opening["candidates"].append(row)
    first = opening["candidates"][0]
    del first["expression"]["named"]
    del first["expression"]["tune"]  # The reader defaults to chat.
    sibling = copy.deepcopy(first)
    sibling["id"] = "fixture.open.friend.sibling"
    del sibling["tones"]
    opening["candidates"].append(sibling)

    def link(source, request, ident, cell, tune):
        row = copy.deepcopy(anchor)
        row.update(id=ident, fallback=False)
        del row["tones"]
        row["expression"].update(kind="paired", cell=cell, slot="paired", tune=tune,
            pairedFrom=f"{request}:{source['id']}")
        source["expression"]["next"] = f"dlc/reply:{ident}"
        reply["candidates"].append(row)
        return row

    response = link(first, "dlc/expression", "fixture.pair.reply", "chat", "tease")
    link(response, "dlc/reply", "fixture.pair.tail", "tease", "chat")
    link(sibling, "dlc/expression", "fixture.pair.sibling", "chat", "chat")
    documents.append(opening)
    return payload


def direct_fixture() -> dict:
    payload = draft_fixture()
    original = payload["content"]["documents"][0]
    documents = []
    for band in ("unfamiliar", "friend", "lover"):
        values = ["care", "complain", "thank", "remember"]
        if band == "lover":
            values.extend(("tease", "invite"))
        document = copy.deepcopy(original)
        document["expression"].update(beat=f"{band}.direct", partition={
            "axis": "tune", "values": values,
            "cells": [{"id": value, "values": [value]} for value in values]})
        document["candidates"] = []
        for value in values:
            for index in range(1, 5):
                row = copy.deepcopy(original["candidates"][0 if index == 1 else 1])
                row["id"] = f"fixture.direct.{band}.{value}.p{index:02}"
                row["expression"]["cell"] = value
                document["candidates"].append(row)
        documents.append(document)
    payload["content"]["documents"] = documents
    return payload


def bystander_fixture() -> dict:
    payload = draft_fixture()
    original = payload["content"]["documents"][0]
    documents = []
    tunes = ["tease", "care", "invite", "complain", "thank", "remember", "chat"]
    for band, values in (("friend", tunes), ("lover", [*tunes, "affection"])):
        document = {
            "request": "dlc/bystander.reply", "locale": "zh",
            "expression": {"schema": "social-dlc-v4", "situation": "reply",
                "beat": f"{band}.bystander", "partition": {"axis": "tune", "values": values,
                    "cells": [{"id": value, "values": [value]} for value in values]}},
            "candidates": [],
        }
        for value in values:
            for index, prototype in enumerate(original["candidates"][:2], 1):
                row = copy.deepcopy(prototype)
                row["id"] = f"fixture.bystander.{band}.{value}.p{index}"
                row["expression"]["cell"] = value
                document["candidates"].append(row)
        documents.append(document)
    payload["content"]["documents"] = documents
    return payload


def special_reply_fixture() -> dict:
    payload = draft_fixture()
    template = payload["content"]["documents"][0]["candidates"][0]
    documents = []

    def document(request, beat, axis, values):
        doc = {
            "request": request, "locale": "zh",
            "expression": {"schema": "social-dlc-v4", "situation": "reply", "beat": beat,
                "partition": {"axis": axis, "values": values,
                    "cells": [{"id": value, "values": [value]} for value in values]}},
            "candidates": [],
        }
        documents.append(doc)
        return doc

    def add_slot(doc, cell, slot, **metadata):
        row = copy.deepcopy(template)
        row["id"] = f"{doc['expression']['beat']}.{cell}.{slot}"
        row["expression"].update(cell=cell, slot=slot, **metadata)
        if row["expression"]["kind"] == "attribute":
            row["fallback"] = False
        if doc["request"] != "dlc/rival.reply":
            del row["expression"]["named"]
        sibling = copy.deepcopy(row)
        sibling["id"] += ".sibling"
        del sibling["tones"]
        doc["candidates"].extend((row, sibling))

    for tune in ("tease", "care", "invite", "complain", "thank", "remember", "chat", "affection"):
        direct = document("dlc/rival.reply", f"rival.{tune}", "attribute", ["rival"])
        add_slot(direct, "rival", "generic", attribute="rival")
        if tune in {"care", "thank", "invite", "affection"}:
            add_slot(direct, "rival", "fond", kind="attribute", attribute="rival", level="fond", tune=tune)
        if tune in {"tease", "complain", "care"}:
            add_slot(direct, "rival", "enemy", kind="attribute", attribute="rival", level="enemy", tune=tune)
    aside = document("dlc/rival.bystander", "rival.bystander", "role", ["bystander"])
    add_slot(aside, "bystander", "base")
    gossip = ["together", "sickness", "sleep", "argument", "work", "attribute"]
    received = document("dlc/gossip.reply", "gossip.received", "occasion", gossip)
    for category in gossip:
        add_slot(received, category, "base")
    payload["content"]["documents"] = documents
    return payload


class DlcTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        (self.root / "schemas").mkdir()
        shutil.copyfile(ROOT / "schemas/dlc-locale.schema.json",
                        self.root / "schemas/dlc-locale.schema.json")
        self.path = self.root / "locales/zh/dlc.json"
        self.path.parent.mkdir(parents=True)
        self.payload = draft_fixture()
        self.write()

    def write(self) -> None:
        self.path.write_text(json.dumps(self.payload, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")

    def first(self) -> dict:
        return self.payload["content"]["documents"][0]["candidates"][0]

    def review_fixture_copy(self) -> None:
        # Approval is simulated only in this explicit temporary fixture copy.
        self.payload = copy.deepcopy(self.payload)
        self.payload.update(status="reviewed", approved=True, exportable=True)
        self.write()

    def assert_invalid(self, expected: str) -> None:
        self.write()
        errors = validate_dlc(self.root)
        self.assertTrue(any(expected in error for error in errors), errors)
        with self.assertRaises(ValueError):
            export_dlc(self.root)

    def test_draft_validates_but_never_exports_or_mutates(self) -> None:
        before = self.path.read_bytes()
        self.assertEqual([], validate_dlc(self.root))
        self.assertEqual({}, export_dlc(self.root))
        self.assertEqual(before, self.path.read_bytes())
        self.assertFalse((self.root / "dist").exists())

    def gathering_introduction_fixture(self) -> tuple[dict, dict]:
        document = self.payload["content"]["documents"][0]
        values = ["confession", "best_friends", "partnership"]
        document["request"] = "dlc/expression"
        document["expression"].update(situation="S07", beat="open", partition={
            "axis": "occasion", "values": values,
            "cells": [{"id": value, "values": [value]} for value in values]})
        for index, candidate in enumerate(document["candidates"]):
            candidate["expression"]["cell"] = values[index // 2]
        anchor = copy.deepcopy(document["candidates"][0])
        anchor.update(id="fixture.s07.gathering.anchor", fallback=False)
        anchor["expression"].update(kind="memory", memory="gathering", slot="gathering")
        sibling = copy.deepcopy(anchor)
        sibling["id"] = "fixture.s07.gathering.sibling"
        del sibling["tones"]
        document["candidates"].extend([anchor, sibling])
        return anchor, sibling

    def test_gathering_introduction_metadata_survives_approved_export_per_wording(self) -> None:
        anchor, sibling = self.gathering_introduction_fixture()
        anchor["gatheringIntroduction"] = {"tones": ["cold"]}
        sibling["gatheringIntroduction"] = {"plain": True}
        self.write()
        self.assertEqual([], validate_dlc(self.root))
        self.assertEqual({}, export_dlc(self.root))
        self.review_fixture_copy()
        self.assertEqual(self.payload["content"], json.loads(export_dlc(self.root)["dlc/zh.json"]))

    def test_gathering_introduction_accepts_s01_tone_and_rejects_s02(self) -> None:
        documents = self.payload["content"]["documents"] = paired_fixture()["content"]["documents"][-1:]
        document = documents[0]
        for candidate in document["candidates"]:
            candidate["expression"].pop("next", None)
        anchor = copy.deepcopy(next(row for row in document["candidates"] if row["expression"]["cell"] == "lover"))
        anchor.update(id="fixture.s01.gathering.anchor", fallback=False, gatheringIntroduction={"tones": ["impatient"]})
        anchor["expression"].update(kind="memory", memory="gathering", slot="gathering")
        document["candidates"].append(anchor)
        self.write()
        self.assertEqual([], validate_dlc(self.root))
        self.assertEqual({}, export_dlc(self.root))
        self.review_fixture_copy()
        self.assertEqual(self.payload["content"], json.loads(export_dlc(self.root)["dlc/zh.json"]))
        self.payload["content"]["documents"][0]["expression"]["situation"] = "S02"
        self.assert_invalid("requires a supported S01 or S07 shared gathering opener from a")

    def test_gathering_introduction_rejects_wrong_turn_scope_and_tone_owner(self) -> None:
        anchor, sibling = self.gathering_introduction_fixture()
        anchor["gatheringIntroduction"] = {"plain": True}
        anchor["turns"][0]["speaker"] = "b"
        self.assert_invalid("requires a supported S01 or S07 shared gathering opener from a")
        anchor["turns"][0]["speaker"] = "a"
        del anchor["gatheringIntroduction"]
        sibling["gatheringIntroduction"] = {"tones": ["cold"]}
        self.assert_invalid("marked tones require their own tone anchor")
        del sibling["gatheringIntroduction"]
        fallback = self.payload["content"]["documents"][0]["candidates"][0]
        fallback["gatheringIntroduction"] = {"plain": True}
        self.assert_invalid("requires a supported S01 or S07 shared gathering opener from a")
        del fallback["gatheringIntroduction"]
        for marker in ({}, {"plain": False}, {"tones": []}, {"tones": ["cold", "cold"]}, {"tones": ["unknown"]}):
            with self.subTest(marker=marker):
                anchor["gatheringIntroduction"] = marker
                self.assert_invalid("gatheringIntroduction")

    def test_special_reply_draft_and_approved_export_cover_all_twenty_two_slots(self) -> None:
        self.payload = special_reply_fixture()
        docs = self.payload["content"]["documents"]
        self.assertEqual(10, len(docs))
        self.assertEqual(22, sum(len(doc["candidates"]) // 2 for doc in docs))
        # A grade can omit the false flag and still render through its sibling's anchor.
        del docs[0]["candidates"][3]["fallback"]
        docs[8]["candidates"][0]["tones"]["loud"] = "{third}也听着呢。"
        docs[9]["candidates"][0]["turns"][0]["text"] = "{b}，原来是这样。"
        self.write()
        self.assertEqual([], validate_dlc(self.root))
        self.assertEqual({}, export_dlc(self.root))
        self.review_fixture_copy()
        self.assertEqual(self.payload["content"], json.loads(export_dlc(self.root)["dlc/zh.json"]))

    def test_special_reply_rejects_wrong_cast_and_unavailable_placeholders(self) -> None:
        cases = (
            (0, "speaker", "b", "requires speaker a and named listener b"),
            (0, "named", None, "requires speaker a and named listener b"),
            (0, "named", "third", "requires speaker a and named listener b"),
            (0, "impatient", "{third}也在。", "placeholder 'third' is unavailable"),
            (8, "speaker", "third", "requires speaker a and no named addressee"),
            (8, "named", "b", "requires speaker a and no named addressee"),
            (8, "impatient", "{b.name}也在。", "placeholder 'b.name' is unavailable"),
            (9, "speaker", "b", "requires speaker a and no named addressee"),
            (9, "named", "b", "requires speaker a and no named addressee"),
            (9, "body", "{dlc.value.gossip.sickness.direct.patient}呢？", "is unavailable"),
            (9, "impatient", "{third}也在。", "placeholder 'third' is unavailable"),
        )
        for index, field, value, error in cases:
            with self.subTest(document=index, field=field, value=value):
                self.payload = special_reply_fixture()
                candidate = self.payload["content"]["documents"][index]["candidates"][0]
                if field == "speaker":
                    candidate["turns"][0]["speaker"] = value
                elif field == "body":
                    candidate["turns"][0]["text"] = value
                elif field in TONES:
                    candidate["tones"][field] = value
                elif value is None:
                    candidate["expression"].pop(field)
                else:
                    candidate["expression"][field] = value
                self.assert_invalid(error)

    def test_special_reply_rejects_invalid_metadata_and_false_fallbacks(self) -> None:
        cases = (
            (0, 0, "expression.attribute", "kindred", "requires the rival attribute"),
            (0, 2, "expression.level", "fond", "a level allowed for this beat"),
            (0, 2, "expression.level", "rival", "a level allowed for this beat"),
            (0, 2, "fallback", True, "without top-level fallback"),
            (0, 2, "expression.kind", "fallback", "without top-level fallback"),
            (0, 0, "fallback", False, "top-level fallback true"),
            (0, 0, "expression.tune", "affection", "outgoing tune is unavailable"),
            (0, 2, "expression.tune", "announce", "outgoing tune is unavailable"),
            (7, 0, "expression.tune", "affection", "outgoing tune is unavailable"),
            (8, 1, "fallback", None, "top-level fallback true"),
            (8, 0, "expression.tune", "tease", "requires chat"),
            (8, 0, "expression.attribute", "rival", "without an attribute or level"),
            (8, 0, "expression.attributeTarget", "third", "must not add guards"),
            (9, 0, "expression.attributeExpression", "reveal", "must not add guards"),
            (9, 0, "expression.stage", "friend", "must not add guards"),
            (9, 0, "expression.truth", "A", "must not add guards"),
            (9, 0, "expression.communicates", ["dlc.gossip.sickness_direct"], "must not add guards"),
            (9, 0, "expression.requiredFacts", ["dlc.gossip.sickness_direct"], "must not add guards"),
            (9, 1, "when", {"dlc.gossip.sickness_direct": True}, "must not add guards"),
            (9, 1, "expression.next", "dlc/gossip.reply:gossip.received.together.base", "must not add guards"),
            (9, 1, "expression.topic", "gossip", "must not add guards"),
        )
        for index, row, field, value, error in cases:
            with self.subTest(document=index, row=row, field=field, value=value):
                self.payload = special_reply_fixture()
                candidate = self.payload["content"]["documents"][index]["candidates"][row]
                owner, _, key = field.rpartition(".")
                target = candidate[owner] if owner else candidate
                if value is None:
                    target.pop(key)
                else:
                    target[key] = value
                self.assert_invalid(error)

    def test_special_reply_rejects_bad_beat_keys_and_missing_coverage(self) -> None:
        for action, error in (
                ("beat", "unregistered DLC beat"), ("axis", "partition axis differs"),
                ("missing-fallback", "fallback missing for cell"),
                ("multiple-turns", "DLC expression requires exactly one turn"),
                ("band", "must not add guards"), ("blank-slot", "slot requires a nonblank key"),
                ("wide-cell", "cell id requires a nonblank key"),
                ("duplicate-id", "duplicate candidate id"), ("mixed", "mixes qualification"),
                ("no-anchor", "requires one complete six-tone anchor"),
                ("repeat-anchor", "requires one complete six-tone anchor"),
                ("partial-anchor", "missing required property 'cold'")):
            with self.subTest(action=action):
                self.payload = special_reply_fixture()
                first, second = self.payload["content"]["documents"][:2]
                first_row, sibling, grade, *_ = first["candidates"]
                if action == "beat":
                    first["expression"]["beat"] = "rival.announce"
                elif action == "axis":
                    first["expression"]["partition"]["axis"] = "tune"
                elif action == "missing-fallback":
                    first["candidates"] = first["candidates"][2:]
                elif action == "multiple-turns":
                    first_row["turns"].extend(first_row["turns"][:])
                elif action == "band":
                    first["expression"]["partition"]["cells"][0]["band"] = "friend"
                elif action == "blank-slot":
                    first_row["expression"]["slot"] = "  "
                elif action == "wide-cell":
                    first["expression"]["partition"]["cells"][0]["id"] = "🙂" * 129
                elif action == "duplicate-id":
                    second["candidates"][0]["id"] = first_row["id"]
                elif action == "mixed":
                    grade["expression"]["slot"] = first_row["expression"]["slot"]
                elif action == "no-anchor":
                    first_row.pop("tones")
                elif action == "repeat-anchor":
                    sibling["tones"] = first_row["tones"]
                else:
                    first_row["tones"].pop("cold")
                self.assert_invalid(error)

    def test_special_reply_joined_slot_key_cannot_alias_distinct_gossip_cells(self) -> None:
        self.payload = special_reply_fixture()
        gossip = self.payload["content"]["documents"][9]
        for old_cell, cell, slot in (("together", "p:q", "r"), ("sickness", "p", "q:r")):
            entry = next(row for row in gossip["expression"]["partition"]["cells"] if row["id"] == old_cell)
            entry["id"] = cell
            for row in gossip["candidates"]:
                if row["expression"]["cell"] == old_cell:
                    row["expression"].update(cell=cell, slot=slot)
        self.assert_invalid("slots collide on production key 'p:q:r'")

    def test_special_reply_accepts_exact_legacy_gossip_reply_domain(self) -> None:
        self.payload = special_reply_fixture()
        gossip = self.payload["content"]["documents"][-1]
        partition = gossip["expression"]["partition"]
        partition["values"].remove("sleep")
        partition["cells"] = [cell for cell in partition["cells"] if cell["id"] != "sleep"]
        gossip["candidates"] = [row for row in gossip["candidates"]
                                if row["expression"]["cell"] != "sleep"]
        self.write()
        self.assertEqual([], validate_dlc(self.root))
        self.assertEqual({}, export_dlc(self.root))
        self.review_fixture_copy()
        self.assertEqual(self.payload["content"], json.loads(export_dlc(self.root)["dlc/zh.json"]))

    def test_special_reply_rejects_an_incomplete_or_unregistered_domain(self) -> None:
        self.payload = special_reply_fixture()
        gossip = self.payload["content"]["documents"][-1]
        partition = gossip["expression"]["partition"]
        partition["values"].remove("work")
        partition["cells"] = [cell for cell in partition["cells"] if cell["id"] != "work"]
        gossip["candidates"] = [row for row in gossip["candidates"]
                                if row["expression"]["cell"] != "work"]
        self.assert_invalid("whole-beat domain differs")

        self.payload = special_reply_fixture()
        partition = self.payload["content"]["documents"][-1]["expression"]["partition"]
        partition["values"].append("tired")
        partition["cells"].append({"id": "tired", "values": ["tired"]})
        self.assert_invalid("whole-beat domain differs")

    def test_sleep_disclosure_requires_witness_proof_and_names_in_every_rendering(self) -> None:
        self.payload = json.loads((ROOT / "locales/zh/dlc.json").read_bytes())
        self.payload.update(status="draft", approved=False, exportable=False)
        document = next(doc for doc in self.payload["content"]["documents"]
                        if doc["request"] == "dlc/topic" and doc["expression"]["beat"] == "work")
        self.payload["content"]["documents"] = [document]
        document["expression"]["beat"] = "passing"
        row = next(row for row in document["candidates"]
                   if row["expression"]["communicates"] == ["dlc.gossip.sickness_direct"])
        claim = "dlc.gossip.sleep_direct"
        sleeper = "dlc.value.gossip.sleep.direct.actor"
        body = f"我听见{{{sleeper}}}突然惊醒了。"
        row["expression"].update(requiredFacts=[claim, sleeper], evidence=[claim], communicates=[claim])
        row["when"] = {claim: True}
        row["turns"][0]["text"] = body
        row["tones"] = dict.fromkeys(TONES, body)
        self.write()
        self.assertEqual([], validate_dlc(self.root))
        self.assertEqual({}, export_dlc(self.root))

        boundary = body + "🙂" + "." * (254 - len(body))
        row["turns"][0]["text"] = boundary
        row["tones"]["impatient"] = f"{{a}}跟{{b}}说，{{{sleeper}}}没睡好。"
        row["tones"]["slow"] = f"{{pair}}见{{{sleeper}}}没睡好。"
        row["tones"]["literary"] = f"{{{sleeper}}}没睡好，{{dlc.value.work.current.target.name}}还没完。"
        self.write()
        self.assertEqual([], validate_dlc(self.root))

        for container, field, invalid, message in (
                (row["expression"], "evidence", [], "claim in requiredFacts and evidence"),
                (row["expression"], "requiredFacts", [sleeper], "claim in requiredFacts and evidence"),
                (row["expression"], "requiredFacts", [claim], "its bindings in requiredFacts"),
                (row["expression"], "topic", "literal", "requires a dlc/topic gossip line"),
                (row["expression"], "named", "third", "from speaker a to listener b"),
                (row["turns"][0], "text", body.replace(sleeper, "b"), "turns[0].text: " + claim),
                (row["tones"], "impatient", body.replace(sleeper, "b"), "tones.impatient: " + claim),
                (row["turns"][0], "text", body + "\t", "without control characters"),
                (row["turns"][0], "text", boundary + ".", "within 256 UTF-16 code units"),
                (row["turns"][0], "text", "{third:subject}" + body, "unbound in a sleep disclosure"),
                (row["tones"], "cold", "{third}" + body, "unbound in a sleep disclosure"),
                (row["when"], claim, "true", "expected type boolean")):
            with self.subTest(field=field, invalid=invalid):
                prior = container.get(field)
                container[field] = invalid
                self.assert_invalid(message)
                if prior is None:
                    del container[field]
                else:
                    container[field] = prior

        self.review_fixture_copy()
        self.assertEqual(self.payload["content"], json.loads(export_dlc(self.root)["dlc/zh.json"]))

    def test_pair_disclosure_requires_exact_proof_names_and_speaker(self) -> None:
        self.payload = json.loads((ROOT / "locales/zh/dlc.json").read_bytes())
        self.payload.update(status="draft", approved=False, exportable=False)
        document = next(doc for doc in self.payload["content"]["documents"]
                        if doc["request"] == "dlc/topic" and doc["expression"]["beat"] == "work")
        self.payload["content"]["documents"] = [document]
        row = next(row for row in document["candidates"]
                   if row["expression"]["communicates"] == ["dlc.gossip.sickness_direct"])
        claim = "dlc.gossip.rival_attribute_direct"
        first = "dlc.value.gossip.rival.attribute.direct.actor"
        second = "dlc.value.gossip.rival.attribute.direct.paired.actor"
        text = f"{{{first}}}和{{{second}}}一向合不来。"
        row["expression"].update(requiredFacts=[claim, first, second], evidence=[claim], communicates=[claim])
        row["when"] = {claim: True}
        row["turns"][0]["text"] = text
        row["tones"] = dict.fromkeys(TONES, text)
        self.write()
        self.assertEqual([], validate_dlc(self.root))
        self.assertEqual({}, export_dlc(self.root))
        for container, key, value, error in (
                (row["expression"], "requiredFacts", [claim, first], "its bindings in requiredFacts"),
                (row["expression"], "evidence", ["unrelated"], "claim in requiredFacts and evidence"),
                (row["expression"], "topic", "literal", "requires a dlc/topic gossip line"),
                (row["turns"][0], "speaker", "b", "from speaker a to listener b"),
                (row["turns"][0], "text", text.replace(second, "b"), "turns[0].text: " + claim),
                (row["tones"], "witty", text.replace(second, "b"), "tones.witty: " + claim)):
            with self.subTest(key=key):
                prior = container[key]
                container[key] = value
                self.assert_invalid(error)
                container[key] = prior
        self.review_fixture_copy()
        self.assertEqual(self.payload["content"], json.loads(export_dlc(self.root)["dlc/zh.json"]))

    def test_non_topic_requests_cannot_use_disclosure_flags_or_bindings(self) -> None:
        row = self.first()
        row["expression"]["communicates"] = ["dlc.gossip.sleep_direct"]
        self.assert_invalid("requires a dlc/topic gossip line")
        row["expression"]["communicates"] = ["dlc.gossip.sickness_direct"]
        self.assert_invalid("requires a dlc/topic gossip line")
        row["expression"]["communicates"] = ["dlc.company.recovery.self"]
        self.assert_invalid("on S05/accept with state self.recovered")
        row["expression"]["communicates"] = []
        row["expression"]["requiredFacts"] = ["dlc.value.gossip.sleep.direct.actor"]
        row["when"] = {"$any": [{"$not": {"dlc.gossip.sleep_direct": True}}]}
        self.assert_invalid("dlc/topic gossip facts or bindings are unavailable in dlc/reply: "
                            "dlc.gossip.sleep_direct, dlc.value.gossip.sleep.direct.actor")
        row["expression"]["requiredFacts"] = ["dlc.value.gossip.kindred.direct.actor"]
        row["when"] = {"$any": [{"$not": {"dlc.gossip.kindred_direct": True}}]}
        self.assert_invalid("dlc/topic gossip facts or bindings are unavailable in dlc/reply: "
                            "dlc.gossip.kindred_direct, dlc.value.gossip.kindred.direct.actor")

    def test_additional_person_to_person_reply_matrix_is_valid_but_draft(self) -> None:
        self.payload = direct_fixture()
        documents = self.payload["content"]["documents"]
        self.assertEqual([4, 4, 6], [len(doc["expression"]["partition"]["cells"])
                                   for doc in documents])
        rows = [row for doc in documents for row in doc["candidates"]]
        self.assertEqual(56, len(rows))
        self.assertEqual(84, sum(len(row.get("tones", {})) for row in rows))
        self.write()
        self.assertEqual([], validate_dlc(self.root))
        self.assertEqual({}, export_dlc(self.root))

    def test_direct_reply_does_not_accept_other_beats_axes_or_tune_cells(self) -> None:
        for index, value in ((0, "tease"), (0, "invite"), (1, "tease"), (1, "invite"), (2, "chat")):
            with self.subTest(beat=index, incoming=value):
                self.payload = direct_fixture()
                partition = self.payload["content"]["documents"][index]["expression"]["partition"]
                partition["values"].append(value)
                partition["cells"].append({"id": value, "values": [value]})
                self.assert_invalid("whole-beat domain differs")
        self.payload = direct_fixture()
        header = self.payload["content"]["documents"][0]["expression"]
        header["partition"]["axis"] = "topic"
        self.assert_invalid("partition axis differs")
        header["partition"]["axis"] = "tune"
        header["partition"]["cells"][0]["values"].extend(header["partition"]["cells"].pop(1)["values"])
        self.assert_invalid("whole-beat cells differ")
        header["beat"] = "ex.direct"
        self.assert_invalid("unregistered DLC beat")

    def test_direct_reply_requires_a_whole_cell_fallback_and_complete_tone_anchor(self) -> None:
        self.payload = direct_fixture()
        document = self.payload["content"]["documents"][0]
        document["expression"]["partition"]["cells"][0]["band"] = "unfamiliar"
        self.assert_invalid("fallback does not cover its whole partition cell")
        del document["expression"]["partition"]["cells"][0]["band"]
        self.first()["expression"]["stage"] = "new"
        self.assert_invalid("fallback does not cover its whole partition cell")
        del self.first()["expression"]["stage"]
        tones = self.first()["tones"]
        cold = tones.pop("cold")
        self.assert_invalid("missing required property 'cold'")
        tones["cold"] = cold
        del self.first()["tones"]
        self.assert_invalid("requires one complete six-tone anchor")
        self.first()["tones"] = tones
        document["candidates"][1]["tones"] = copy.deepcopy(tones)
        self.assert_invalid("requires one complete six-tone anchor")
        del document["candidates"][:4]
        self.assert_invalid("fallback missing for cell 'care'")

    def test_direct_reply_requires_actual_responder_listener_and_matching_stage(self) -> None:
        self.payload = direct_fixture()
        for doc, stage in zip(self.payload["content"]["documents"], ("acquainted", "crush", "partner")):
            with self.subTest(stage=stage):
                row = copy.deepcopy(doc["candidates"][0])
                row.update(id=f"fixture.direct.guard.{stage}", fallback=False)
                row["expression"].update(slot="remembered", kind="memory", memory="care", stage=stage)
                doc["candidates"].append(row)
                del row["expression"]["named"]
                self.write()
                self.assertEqual([], validate_dlc(self.root))
                row["turns"][0]["speaker"] = "b"
                self.assert_invalid("requires speaker a and the current listener b")
                row["turns"][0]["speaker"] = "a"
                row["expression"]["named"] = "a"
                self.assert_invalid("requires speaker a and the current listener b")
                row["expression"]["named"] = "b"
                row["expression"]["stage"] = "friend" if stage != "crush" else "partner"
                self.assert_invalid("stage cannot qualify for this direct reply beat")
                del row["tones"]
                row["expression"].update(kind="paired", stage=stage,
                    pairedFrom="dlc/expression:fixture.open.friend")
                self.assert_invalid("paired expression requires a friend or lover tune reply")
                doc["candidates"].pop()

    def test_direct_reply_text_requires_bound_actors_in_plain_and_every_tone(self) -> None:
        self.payload = direct_fixture()
        forms = ("subject", "object", "possessive", "possessiveCapitalized",
                 "pairSubject", "pairObject", "pairPossessive", "pairReflexive")
        for doc in self.payload["content"]["documents"]:
            row = doc["candidates"][0]
            del row["expression"]["named"]
            row["expression"]["tune"] = "invite"
            turn = row["turns"][0]
            for form in ("", *(":" + form for form in forms)):
                with self.subTest(beat=doc["expression"]["beat"], form=form):
                    turn["text"] = f"{{third{form}}}也听到了。"
                    self.assert_invalid("turns[0].text: actor placeholder 'third' is unbound")
            turn["text"] = "{a}听到{b:subject}说话了。"
            for tone in TONES:
                with self.subTest(beat=doc["expression"]["beat"], tone=tone):
                    row["tones"][tone] = "{third:subject}说得对。"
                    self.assert_invalid(f"tones.{tone}: actor placeholder 'third' is unbound")
                    row["tones"][tone] = "同意{b:object}的话。"
        self.write()
        self.assertEqual([], validate_dlc(self.root))

    def test_direct_reply_actor_scope_does_not_change_ordinary_or_paired_contract(self) -> None:
        self.payload = paired_fixture()
        reply = self.payload["content"]["documents"][0]
        self.first()["turns"][0]["text"] = "{third}也在听。"
        self.first()["tones"]["cold"] = "{third:subject}也在。"
        reply["candidates"][-1]["turns"][0]["text"] = "{third:object}也知道。"
        self.write()
        self.assertEqual([], validate_dlc(self.root))

    def test_bystander_heard_affection_and_actor_bindings_validate_but_never_export_as_draft(self) -> None:
        self.payload = bystander_fixture()
        row = self.payload["content"]["documents"][1]["candidates"][-2]
        self.assertEqual("affection", row["expression"]["cell"])
        self.assertEqual("chat", row["expression"]["tune"])
        row["expression"].pop("named")
        row["turns"][0]["text"] = "{b}，{third:possessive}东西在这儿。"
        row["tones"] = dict.fromkeys(TONES, "{pair}也听听{third}的意思。")
        self.write()
        self.assertEqual([], validate_dlc(self.root))
        self.assertEqual({}, export_dlc(self.root))
        self.review_fixture_copy()
        self.assertEqual(self.payload["content"], json.loads(export_dlc(self.root)["dlc/zh.json"]))

    def test_bystander_uses_only_production_beats_and_complete_tune_cells(self) -> None:
        cases = (("beat", "unfamiliar.bystander", "unregistered DLC beat"),
                 ("axis", "stage", "partition axis differs"),
                 ("friend-extra", "affection", "whole-beat domain differs"),
                 ("lover-extra", "apologize", "whole-beat domain differs"),
                 ("lover-extra", "announce", "whole-beat domain differs"),
                 ("merged", "care", "whole-beat cells differ"),
                 ("tone", "cold", "missing required property 'cold'"),
                 ("tone-anchor", "", "requires one complete six-tone anchor"))
        for field, value, reason in cases:
            with self.subTest(field=field, value=value):
                self.payload = bystander_fixture()
                documents = self.payload["content"]["documents"]
                document = documents[1 if field.startswith("lover") else 0]
                header = document["expression"]
                partition = header["partition"]
                if field == "beat":
                    header["beat"] = value
                elif field == "axis":
                    partition["axis"] = value
                elif field.endswith("extra"):
                    partition["values"].append(value)
                    partition["cells"].append({"id": value, "values": [value]})
                elif field == "merged":
                    partition["cells"][0]["values"].append(value)
                    partition["cells"].pop(1)
                elif field == "tone":
                    document["candidates"][0]["tones"].pop(value)
                else:
                    document["candidates"][0].pop("tones")
                self.assert_invalid(reason)

    def test_bystander_rejects_wrong_cast_turn_count_and_metadata(self) -> None:
        for field, value, reason in (
                ("speaker", "b", "bystander reply requires speaker a"),
                ("speaker", "third", "bystander reply requires speaker a"),
                ("named", "third", "bystander reply requires speaker a"),
                ("named", "a", "bystander reply requires speaker a"),
                ("extra-turn", "a", "DLC expression requires exactly one turn"),
                ("stage", "friend", "does not cover its whole partition cell"),
                ("kind", "featured", "must be an ordinary fallback"),
                ("requiredFacts", ["dlc.meal.active_edible"], "fallback must have no additional qualification"),
                ("evidence", ["dlc.meal.active_edible"], "fallback must have no additional qualification"),
                ("logicAction", "leave", "fallback must have no additional qualification"),
                ("topic", "gossip", "must be an ordinary fallback"),
                ("next", "dlc/bystander.reply:fixture.bystander.friend.tease.p2", "must be an ordinary fallback"),
                ("tune", "affection", "must be an ordinary fallback"),
                ("communicates", ["dlc.gossip.sickness_direct"], "must be an ordinary fallback")):
            with self.subTest(field=field, value=value):
                self.payload = bystander_fixture()
                candidate = self.first()
                if field == "speaker":
                    candidate["turns"][0]["speaker"] = value
                elif field == "extra-turn":
                    candidate["turns"].append({"speaker": value, "text": "别着急。"})
                else:
                    candidate["expression"][field] = value
                self.assert_invalid(reason)

    def test_bystander_requires_true_fallback_and_rejects_affection_intent_for_every_line(self) -> None:
        for candidate_index in (0, 1):  # Six-tone anchor and ordinary sibling.
            for change, reason in (
                    ("false-fallback", "top-level fallback must be true"),
                    ("missing-fallback", "top-level fallback must be true"),
                    ("affection-intent", "affectionate output")):
                with self.subTest(candidate_index=candidate_index, change=change):
                    self.payload = bystander_fixture()
                    row = self.payload["content"]["documents"][0]["candidates"][candidate_index]
                    if change == "false-fallback":
                        row["fallback"] = False
                    elif change == "missing-fallback":
                        del row["fallback"]
                    else:
                        self.assertEqual("chat", row["expression"]["tune"])
                        row["expression"]["presentationIntent"] = "affection"
                    self.assert_invalid(reason)

    def test_bystander_slot_keys_distinguish_pairs_within_each_document(self) -> None:
        self.payload = bystander_fixture()
        friend, lover = self.payload["content"]["documents"]

        def rename_slot(document, old_cell, new_cell, slot):
            cell = next(row for row in document["expression"]["partition"]["cells"] if row["id"] == old_cell)
            cell["id"] = new_cell
            for row in document["candidates"]:
                if row["expression"]["cell"] == old_cell:
                    row["expression"].update(cell=new_cell, slot=slot)

        rename_slot(friend, "tease", "r", "x:y")
        rename_slot(lover, "care", "r:x", "y")
        self.write()
        self.assertEqual([], validate_dlc(self.root))
        self.assertEqual({}, export_dlc(self.root))
        rename_slot(friend, "care", "r:x", "y")
        self.assert_invalid("slots collide on production key 'r:x:y'")

    def test_bystander_plain_and_all_voices_reject_unavailable_or_overlong_bindings(self) -> None:
        for voice in (None, *TONES):
            for text, reason in (
                    ("{a.name}", "is unavailable"),
                    ("{dlc.value.gossip.sickness.direct.patient}", "is unavailable"),
                    ("{pair:subject}", "person forms apply only to actors"),
                    ("字" * 20 + "{third}", "static Han budget 25")):
                with self.subTest(voice=voice, text=text):
                    self.payload = bystander_fixture()
                    candidate = self.first()
                    if voice is None:
                        candidate["turns"][0]["text"] = text
                    else:
                        candidate["tones"][voice] = text
                    self.assert_invalid(reason)

    def test_reviewed_fixture_exports_only_canonical_raw_pack(self) -> None:
        self.review_fixture_copy()
        self.assertEqual([], validate_dlc(self.root))
        files = export_dlc(self.root)
        self.assertEqual(["dlc/zh.json"], list(files))
        text = files["dlc/zh.json"]
        self.assertEqual(self.payload["content"], json.loads(text))
        self.assertEqual(json.dumps(self.payload["content"], ensure_ascii=False,
            sort_keys=True, separators=(",", ":")) + "\n", text)
        self.assertEqual(files, export_dlc(self.root))
        self.assertFalse((self.root / "dist").exists())

    def test_mismatched_approval_flags_are_rejected(self) -> None:
        for status in ("draft", "reviewed"):
            for approved in (False, True):
                for exportable in (False, True):
                    if approved == exportable == (status == "reviewed"):
                        continue
                    with self.subTest(status=status, approved=approved, exportable=exportable):
                        self.payload = draft_fixture()
                        self.payload.update(status=status, approved=approved, exportable=exportable)
                        self.assert_invalid("approval flags")

    def test_revision_must_be_exactly_one(self) -> None:
        self.payload["contractRevision"] = 2
        self.assert_invalid("expected constant")

    def test_unknown_fields_are_rejected_at_every_object_boundary(self) -> None:
        for location in ("wrapper", "content", "pack", "requires", "document",
                         "header", "partition", "cell", "candidate", "expression",
                         "turn", "tones", "when"):
            with self.subTest(location=location):
                self.payload = draft_fixture()
                content = self.payload["content"]
                doc = content["documents"][0]
                header = doc["expression"]
                candidate = self.first()
                target = {"wrapper": self.payload, "content": content,
                    "pack": content["pack"], "requires": content["pack"]["requires"],
                    "document": doc, "header": header, "partition": header["partition"],
                    "cell": header["partition"]["cells"][0], "candidate": candidate,
                    "expression": candidate["expression"], "turn": candidate["turns"][0],
                    "tones": candidate["tones"], "when": candidate["when"]}[location]
                target["unknownField"] = True
                self.assert_invalid("unknown property")

    def test_missing_tone_is_rejected(self) -> None:
        del self.first()["tones"]["literary"]
        self.assert_invalid("missing required property 'literary'")

    def test_slot_requires_exactly_one_six_tone_anchor(self) -> None:
        candidates = self.payload["content"]["documents"][0]["candidates"]
        for missing in (True, False):
            with self.subTest(missing=missing):
                self.payload = draft_fixture()
                candidates = self.payload["content"]["documents"][0]["candidates"]
                if missing:
                    del candidates[0]["tones"]
                else:
                    candidates[1]["tones"] = copy.deepcopy(candidates[0]["tones"])
                self.assert_invalid("one complete six-tone anchor")

    def test_duplicate_candidate_ids_are_rejected(self) -> None:
        candidates = self.payload["content"]["documents"][0]["candidates"]
        candidates[1]["id"] = candidates[0]["id"]
        self.assert_invalid("duplicate candidate id")

    def test_whole_beat_cannot_shrink_its_own_domain(self) -> None:
        doc = self.payload["content"]["documents"][0]
        doc["expression"]["partition"]["values"].remove("tease")
        doc["expression"]["partition"]["cells"].pop()
        doc["candidates"] = doc["candidates"][:4]
        self.assert_invalid("whole-beat domain differs")

    def test_missing_fallback_cell_and_duplicate_beat_are_rejected(self) -> None:
        doc = self.payload["content"]["documents"][0]
        doc["candidates"] = doc["candidates"][:4]
        self.assert_invalid("fallback missing")
        self.payload = draft_fixture()
        self.payload["content"]["documents"].append(
            copy.deepcopy(self.payload["content"]["documents"][0]))
        self.assert_invalid("duplicate whole-beat document")

    def test_required_truth_and_fact_declarations_cannot_be_omitted(self) -> None:
        for field in ("truth", "requiredFacts", "evidence", "communicates"):
            with self.subTest(field=field):
                self.payload = draft_fixture()
                del self.first()["expression"][field]
                self.assert_invalid(f"missing required property '{field}'")

    def test_static_length_tracks_renderer_and_leaves_dynamic_values_to_runtime(self) -> None:
        text = "字" * 22 + "〇𠀀，OK。……—"
        self.first()["turns"][0]["text"] = text
        self.write()
        self.assertEqual([], validate_dlc(self.root))
        self.first()["tones"]["slow"] = text + "𠀀"
        self.assert_invalid(".tones.slow: static Han budget 25 exceeds 24 Han characters")

    def test_turn_and_tone_utf16_boundaries_and_required_tone_text(self) -> None:
        turn = self.first()["turns"][0]
        tones = self.first()["tones"]
        turn["text"] = "x" * 398 + "🙂"
        tones["slow"] = "x" * 254 + "🙂"
        self.write()
        self.assertEqual([], validate_dlc(self.root))
        for text in ("x" * 257, "x" * 255 + "🙂"):
            tones["slow"] = text
            self.assert_invalid(".tones.slow: template exceeds 256 UTF-16 code units (actual 257)")
        for text in ("\u3000 ", "字\x1f", "字\u0085"):
            tones["slow"] = text
            self.assert_invalid(".tones.slow: tone text must not be blank or contain control characters")
        tones["slow"] = "x" * 256
        turn["text"] = "x" * 399 + "🙂"
        self.assert_invalid(".turns[0].text: template exceeds 400 UTF-16 code units (actual 401)")

    def test_placeholder_budget_counts_repetitions_and_actor_forms(self) -> None:
        turn = self.first()["turns"][0]
        for text, extra in (("字" * 19 + "{b}", "字"),
                            ("〇𠀀{pair}{pair}", "字"),
                            ("字" * 18 + "{third:possessive}", "字")):
            with self.subTest(text=text):
                turn["text"] = text + "，OK。"
                self.write()
                self.assertEqual([], validate_dlc(self.root))
                turn["text"] += extra
                self.assert_invalid(".turns[0].text: static Han budget 25 exceeds 24 Han characters")
        for text, reason in (("{b:invented}", "unknown person form"),
                             ("{pair:object}", "person forms apply only to actors"),
                             ("{past.habit.place:subject}", "person forms apply only to actors"),
                             ("{a.affinity}", "no Han budget")):
            with self.subTest(text=text):
                turn["text"] = text
                self.assert_invalid(reason)

    def test_budget_uses_the_document_request_for_bindings_and_variables(self) -> None:
        self.payload = paired_fixture()
        reply, opening = self.payload["content"]["documents"]
        real_docs = json.loads((ROOT / "locales/zh/dlc.json").read_bytes())["content"]["documents"]
        topic = next(doc for doc in real_docs if doc["request"] == "dlc/topic")
        self.payload["content"]["documents"].append(topic)
        opening_tone = opening["candidates"][0]["tones"]
        opening_tone["slow"] = "字" * 14 + "{past.milestone.place}"
        topic_turn = next(candidate["turns"][0] for candidate in topic["candidates"]
                          if "responseMeaning" not in candidate["expression"])
        topic_turn["text"] = "字" * 19 + "{dlc.value.meal.active.edible.name}{dlc.value.meal.portion.calories.kcal}"
        self.write()
        self.assertEqual([], validate_dlc(self.root))
        opening_tone["slow"] += "字"
        self.assert_invalid(".tones.slow: static Han budget 25")
        opening_tone["slow"] = "继续。"
        topic_turn["text"] += "字"
        self.assert_invalid(".turns[0].text: static Han budget 25")
        topic_turn["text"] = "{past.milestone.place}"
        self.assert_invalid("'past.milestone.place' is unavailable")
        topic_turn["text"] = "继续。"
        reply["candidates"][0]["tones"]["slow"] = "{dlc.value.meal.active.edible.name}"
        self.assert_invalid("'dlc.value.meal.active.edible.name' is unavailable")

    def test_response_meaning_requires_the_original_utterance_and_facts(self) -> None:
        real_docs = json.loads((ROOT / "locales/zh/dlc.json").read_bytes())["content"]["documents"]
        topic = next(doc for doc in real_docs if doc["request"] == "dlc/topic")
        self.payload["content"]["documents"].append(topic)
        food = next(candidate for candidate in topic["candidates"]
                    if candidate["expression"].get("responseMeaning") == "food_named")
        work = next(candidate for candidate in topic["candidates"]
                    if candidate["expression"].get("responseMeaning") == "shared_work")
        self.write()
        self.assertEqual([], validate_dlc(self.root))

        reply = self.first()["expression"]
        reply["responseMeaning"] = "food_named"
        self.assert_invalid("responseMeaning requires a topic line from speaker a")
        del reply["responseMeaning"]
        name = "dlc.value.meal.active.edible.name"
        food["expression"]["requiredFacts"].remove(name)
        self.assert_invalid("responseMeaning 'food_named' requires its exact source facts")
        food["expression"]["requiredFacts"].append(name)
        cold = food["tones"]["cold"]
        food["tones"]["cold"] = "我还在吃。"
        self.assert_invalid(".tones.cold: responseMeaning 'food_named' requires its exact bindings")
        food["tones"]["cold"] = cold
        work["expression"]["truth"] = "C"
        work["expression"]["evidence"].clear()
        self.assert_invalid("shared_work responseMeaning requires mutual shared work evidence")

    def test_response_meaning_sparse_tone_overrides_survive_export(self) -> None:
        real_docs = json.loads((ROOT / "locales/zh/dlc.json").read_bytes())["content"]["documents"]
        topic = next(doc for doc in real_docs if doc["request"] == "dlc/topic")
        self.payload["content"]["documents"].append(topic)
        food = next(candidate for candidate in topic["candidates"]
                    if candidate["expression"].get("responseMeaning") == "food_named")
        food["toneResponseMeanings"] = {"loud": "food_named"}
        food["tones"]["cold"] = "我还在吃。"
        self.review_fixture_copy()
        exported = json.loads(export_dlc(self.root)["dlc/zh.json"])
        rows = exported["documents"][-1]["candidates"]
        emitted = next(row for row in rows if row["id"] == food["id"])
        self.assertEqual(food, emitted)
        self.assertNotIn("cold", emitted["toneResponseMeanings"])
        food = next(row for row in self.payload["content"]["documents"][-1]["candidates"]
                    if row["id"] == food["id"])
        food["toneResponseMeanings"]["cold"] = "food_named"
        self.assert_invalid(".tones.cold: responseMeaning 'food_named' requires its exact bindings")
        del food["tones"]
        self.assert_invalid("toneResponseMeanings requires corresponding tone text")

    def test_prior_reply_has_no_independent_bindings_or_qualification(self) -> None:
        real_docs = json.loads((ROOT / "locales/zh/dlc.json").read_bytes())["content"]["documents"]
        prior = next(doc for doc in real_docs if doc["expression"]["beat"] == "prior")
        self.payload["content"]["documents"].append(prior)
        self.write()
        self.assertEqual([], validate_dlc(self.root))
        candidate = prior["candidates"][0]
        loud = candidate["tones"]["loud"]
        candidate["tones"]["loud"] = "我听见了，{b}！"
        self.assert_invalid("'b' is unavailable")
        candidate["tones"]["loud"] = loud
        candidate["expression"]["parameter"] = "food_stock"
        self.assert_invalid("must not add guards, facts, links or an attribute declaration")
        del candidate["expression"]["parameter"]
        prior["candidates"].pop()
        self.assert_invalid("fallback missing for cell 'neutral'")

    def test_plain_output_metadata_may_vary_but_qualification_may_not(self) -> None:
        candidate = self.payload["content"]["documents"][0]["candidates"][1]
        candidate["expression"].update(tune="tease", named="a", presentationIntent="speak")
        self.write()
        self.assertEqual([], validate_dlc(self.root))
        candidate["expression"]["topic"] = "foodie"
        self.assert_invalid("mixes qualification metadata")

    def test_paired_links_preserve_tone_anchor_and_export_approval(self) -> None:
        self.payload = paired_fixture()
        self.write()
        self.assertEqual([], validate_dlc(self.root))
        self.assertEqual({}, export_dlc(self.root))
        self.payload.update(approved=True, exportable=True)
        self.assert_invalid("approval flags")
        self.review_fixture_copy()
        self.assertEqual(self.payload["content"], json.loads(export_dlc(self.root)["dlc/zh.json"]))

    def test_paired_reply_requires_exact_metadata_and_single_turn(self) -> None:
        for field, value, reason in (
            ("pairedFrom", None, "pairedFrom is required"),
            ("pairedFrom", "no-reference", "value does not match"),
            ("stage", "lover", "a matching stage"),
            ("named", None, "addressee b"),
            ("named", "a", "addressee b"),
            ("cell", "base", "unknown cell"),
            ("slot", "base", "mixes qualification"),
            ("kind", "featured", "pairedFrom is required only"),
        ):
            with self.subTest(field=field, value=value):
                self.payload = paired_fixture()
                metadata = self.payload["content"]["documents"][0]["candidates"][-3]["expression"]
                if value is None:
                    del metadata[field]
                else:
                    metadata[field] = value
                self.assert_invalid(reason)
        self.payload = paired_fixture()
        reply = self.payload["content"]["documents"][0]
        reply["expression"]["beat"] = "unfamiliar"
        self.assert_invalid("paired expression requires a friend or lover tune reply")
        reply["expression"]["beat"] = "friend"
        row = reply["candidates"][-3]
        row["tones"] = copy.deepcopy(reply["candidates"][0]["tones"])
        self.assert_invalid("paired slot must not have tones")
        del row["tones"]
        row["turns"].append(copy.deepcopy(row["turns"][0]))
        self.assert_invalid("requires exactly one turn")
        row["turns"].pop()
        row["turns"][0]["speaker"] = "b"
        self.assert_invalid("this speaker-a turn")

    def test_paired_source_requires_exact_local_reciprocal_link_and_tune(self) -> None:
        for change, reason in (
            ({"next": None}, "linking back"),
            ({"next": "dlc/expression:fixture.open.friend"}, "next must reference another"),
            ({"next": "dlc/reply:cross.pack.only"}, "next must reference another"),
            ({"next": "dlc/reply:fixture.pair.sibling"}, "must link the exact S01 turn"),
            ({"tune": "invite"}, "accepts its tune"),
            ({"topic": "foodie"}, "must link the exact S01 turn"),
        ):
            with self.subTest(change=change):
                self.payload = paired_fixture()
                opening = self.payload["content"]["documents"][1]["candidates"][0]
                for field, value in change.items():
                    if value is None:
                        del opening["expression"][field]
                    else:
                        opening["expression"][field] = value
                self.assert_invalid(reason)
        self.payload = paired_fixture()
        self.payload["content"]["documents"][1]["locale"] = "en"
        self.assert_invalid("expected constant 'zh'")
        self.payload = paired_fixture()
        reply, opening = self.payload["content"]["documents"]
        opening["candidates"][0]["turns"][0]["speaker"] = "b"
        self.assert_invalid("single-turn S01 opener")
        del opening["candidates"][0]["expression"]["next"]
        common = reply["candidates"][0]
        common["expression"]["next"] = "dlc/reply:fixture.pair.reply"
        reply["candidates"][-3]["expression"]["pairedFrom"] = f"dlc/reply:{common['id']}"
        self.assert_invalid("single-turn S01 opener")

    def test_reciprocal_paired_cycle_requires_an_s01_root(self) -> None:
        self.payload = paired_fixture()
        reply, opening = self.payload["content"]["documents"]
        del opening["candidates"][0]["expression"]["next"]
        response, tail, _ = reply["candidates"][-3:]
        response["expression"]["pairedFrom"] = f"dlc/reply:{tail['id']}"
        tail["expression"]["next"] = f"dlc/reply:{response['id']}"
        self.assert_invalid("paired reply must trace back to an S01 opener")
        tail["expression"]["pairedFrom"] = f"dlc/reply:{tail['id']}"
        self.assert_invalid("linking back to this speaker-a turn")

    def test_legacy_next_stays_single_direction_and_literal(self) -> None:
        doc = self.payload["content"]["documents"][0]
        first, second, *rest = doc["candidates"]
        first["expression"]["next"] = f"dlc/reply:{second['id']}"
        self.write()
        self.assertEqual([], validate_dlc(self.root))
        first["expression"]["next"] = f"dlc/reply:{first['id']}"
        self.assert_invalid("next must reference another")
        first["expression"]["next"] = f"dlc/reply:{rest[0]['id']}"
        rest[0]["turns"].append(copy.deepcopy(rest[0]["turns"][0]))
        self.assert_invalid("next must reference another single-turn")

    def test_pair_references_use_the_reader_utf16_limit(self) -> None:
        self.payload = paired_fixture()
        reply, opening = self.payload["content"]["documents"]
        root = opening["candidates"][0]
        child = reply["candidates"][-3]
        root["id"] = "x" + "𠀀" * 120
        child["expression"]["pairedFrom"] = f"dlc/expression:{root['id']}"
        self.write()
        self.assertEqual([], validate_dlc(self.root))  # 15 + 241 UTF-16 code units
        root["id"] += "x"
        child["expression"]["pairedFrom"] = f"dlc/expression:{root['id']}"
        self.assert_invalid("pairedFrom requires a reference of at most 256 UTF-16")

    def test_topic_axis_and_bool_fact_guards_are_supported(self) -> None:
        topics = ["foodie", "anxious", "gossip", "literal", "sentimental", "irritable"]
        doc = self.payload["content"]["documents"][0]
        doc.update(request="dlc/topic")
        doc["expression"].update(situation="topic", beat="meal", partition={
            "axis": "topic", "values": topics,
            "cells": [{"id": topic, "values": [topic]} for topic in topics]})
        anchor = copy.deepcopy(self.first())
        doc["candidates"] = []
        for topic in topics:
            candidate = copy.deepcopy(anchor)
            fact = {"sentimental": "dlc.memory.mutual_habit_here",
                    "gossip": "dlc.gossip.companionship_direct"}.get(
                        topic, "dlc.cell.oxygen_mass")
            candidate.update(id="fixture.topic." + topic, fallback=False,
                when={fact: True})
            candidate["expression"].update(cell=topic, slot="point", kind="topic",
                topic=topic, requiredFacts=[fact])
            doc["candidates"].append(candidate)
        self.write()
        self.assertEqual([], validate_dlc(self.root))
        self.review_fixture_copy()
        self.assertIn("dlc/zh.json", export_dlc(self.root))
        self.first()["when"]["dlc.cell.oxygen_mass"] = "true"
        self.assert_invalid("expected type boolean")

    def test_retired_meal_fact_names_cannot_reenter_source(self) -> None:
        for fact in ("dlc.memory.mutual_meal_habit_here", "dlc.gossip.meal_together_direct"):
            with self.subTest(fact=fact):
                self.payload = draft_fixture()
                self.first()["expression"]["requiredFacts"] = [fact]
                self.assert_invalid("is not in")
                self.payload = draft_fixture()
                self.first()["when"][fact] = True
                self.assert_invalid("unknown property")


class NormalDlcExportTests(unittest.TestCase):
    """Exercise the normal authoring/export pipeline using explicit fixture copies."""

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "i18n"
        shutil.copytree(ROOT, self.root,
                        ignore=shutil.ignore_patterns(".git", "__pycache__", "dlc"))
        self.path = self.root / "locales/zh/dlc.json"
        self.payload = draft_fixture()
        self.write()

    def write(self) -> None:
        self.path.write_text(json.dumps(self.payload, ensure_ascii=False) + "\n",
                             encoding="utf-8")

    def legacy_exports(self) -> dict[str, bytes]:
        self.path.unlink()
        try:
            return export_dist(self.root)
        finally:
            self.write()

    def test_normal_draft_export_preserves_every_legacy_byte(self) -> None:
        before = self.path.read_bytes()
        legacy = self.legacy_exports()
        files = export_dist(self.root)
        self.assertEqual([], validate_catalog(self.root))
        self.assertEqual(legacy, files)
        self.assertTrue(all(isinstance(value, bytes) for value in files.values()))
        self.assertFalse(any(path.startswith("dlc/") for path in files))
        self.assertNotIn("dlcPacks", json.loads(files["manifest.json"]))
        self.assertEqual(before, self.path.read_bytes())

    def test_normal_reviewed_fixture_exports_own_pack_and_hashed_manifest(self) -> None:
        legacy = self.legacy_exports()
        self.payload.update(status="reviewed", approved=True, exportable=True)
        self.write()
        before = self.path.read_bytes()
        self.assertEqual([], validate_catalog(self.root))
        files = export_dist(self.root)
        self.assertEqual(set(legacy) | {"dlc/zh.json"}, set(files))
        self.assertEqual({path: data for path, data in legacy.items()
                          if path != "manifest.json"},
                         {path: data for path, data in files.items()
                          if path not in {"manifest.json", "dlc/zh.json"}})
        data = files["dlc/zh.json"]
        self.assertIsInstance(data, bytes)
        self.assertEqual(self.payload["content"], json.loads(data))
        self.assertEqual(export_dlc(self.root)["dlc/zh.json"].encode("utf-8"), data)
        manifest = json.loads(files["manifest.json"])
        self.assertEqual([{"locale": "zh", "path": "dlc/zh.json",
            "packId": "fixture.dlc", "version": "1", "packFormat": 2,
            "contractVersion": 2, "contractRevision": 1,
            "hash": "sha256:" + hashlib.sha256(data).hexdigest()}],
            manifest["dlcPacks"])
        unsigned = {key: value for key, value in manifest.items() if key != "snapshotHash"}
        canonical = json.dumps(unsigned, ensure_ascii=False, sort_keys=True,
                               separators=(",", ":")).encode("utf-8")
        self.assertEqual("sha256:" + hashlib.sha256(canonical).hexdigest(),
                         manifest["snapshotHash"])
        legacy_manifest = json.loads(legacy["manifest.json"])
        self.assertEqual(legacy_manifest,
            {**{key: value for key, value in manifest.items() if key != "dlcPacks"},
             "snapshotHash": legacy_manifest["snapshotHash"]})
        self.assertEqual(files, export_dist(self.root))
        self.assertEqual(before, self.path.read_bytes())
        # Materialize only the explicit temporary fixture's expected output so
        # the normal CLI can verify its reviewed pack without touching real dist.
        for relative, data in files.items():
            path = self.root / "dist" / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        result = subprocess.run([sys.executable, str(self.root / "tools/export.py"),
            "--root", str(self.root), "--check"], capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertIn(f"dist is clean ({len(files)} files)", result.stdout)
        self.assertEqual(before, self.path.read_bytes())

    def test_normal_schema_route_and_semantic_report_reject_bad_dlc(self) -> None:
        self.payload["unknownField"] = True
        self.write()
        self.assertTrue(any("locales/zh/dlc.json" in error and "unknown property" in error
                            for error in validate_schema_files(self.root)))
        self.payload = draft_fixture()
        candidates = self.payload["content"]["documents"][0]["candidates"]
        candidates[1]["id"] = candidates[0]["id"]
        self.write()
        errors, _ = authoring_report(self.root)
        self.assertTrue(any("duplicate candidate id" in error for error in errors), errors)
        with self.assertRaisesRegex(ValueError, "DLC authoring validation failed"):
            export_dist(self.root)

    def test_named_packs_are_signed_independently_of_the_legacy_pack(self) -> None:
        extra = copy.deepcopy(self.payload)
        extra["content"]["pack"]["id"] = "fixture.extra"
        extra.update(status="reviewed", approved=True, exportable=True)
        path = self.path.parent / "dlc/fixture.extra.json"
        path.parent.mkdir()
        path.write_text(json.dumps(extra, ensure_ascii=False))
        path_in_dist = "dlc/zh.fixture.extra.json"
        files = export_dist(self.root)
        self.assertEqual([path_in_dist], [e["path"] for e in json.loads(files["manifest.json"])["dlcPacks"]])
        self.assertEqual(extra["content"], json.loads(files[path_in_dist]))
        self.payload.update(status="reviewed", approved=True, exportable=True)
        self.write()
        files = export_dist(self.root)
        entries = json.loads(files["manifest.json"])["dlcPacks"]
        self.assertEqual({"dlc/zh.json", path_in_dist}, {e["path"] for e in entries})
        for entry in entries:
            self.assertEqual("sha256:" + hashlib.sha256(files[entry["path"]]).hexdigest(), entry["hash"])
        extra["content"]["pack"]["id"] = self.payload["content"]["pack"]["id"]
        path.write_text(json.dumps(extra, ensure_ascii=False))
        self.assertTrue(any("duplicate DLC pack id" in error for error in validate_dlc(self.root)))

    def test_normal_pipeline_rejects_inconsistent_approval(self) -> None:
        self.payload.update(exportable=True)
        self.write()
        errors = validate_catalog(self.root)
        self.assertTrue(any("approval flags" in error for error in errors), errors)
        with self.assertRaisesRegex(ValueError, "approval flags"):
            export_dist(self.root)

    def test_direct_alias_import_loads_adjacent_family_without_global_path_changes(self) -> None:
        before_path = list(sys.path)
        before_module = sys.modules.get("dlc")
        spec = importlib.util.spec_from_file_location(
            "explicit_local_source_i18n", self.root / "tools/i18nlib.py")
        lib = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(lib)
        self.assertEqual([], lib.validate_catalog(self.root))
        self.assertEqual(export_dist(self.root), lib.export_dist(self.root))
        self.assertEqual(before_path, sys.path)
        self.assertIs(before_module, sys.modules.get("dlc"))


if __name__ == "__main__":
    unittest.main()
