"""Independent DLC authoring validation and pure, approval-gated export.

i18nlib registers the legacy and named pack sources with the dlc-locale schema, includes
validate_dlc(root) in authoring_report, and merges export_dlc(root)'s UTF-8
bytes plus optional pack metadata into normal export_dist. This module never
writes dist or changes authoring approval.
"""

from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NamedTuple

TONES = ("impatient", "slow", "loud", "cold", "witty", "literary")
PLACEHOLDER_RE = re.compile(
    r"\{([A-Za-z][A-Za-z0-9]*(?:\.[A-Za-z][A-Za-z0-9]*)*)(?::([A-Za-z][A-Za-z0-9]*))?\}")
HAN_RE = re.compile(r"[\u3007\u3400-\u4DBF\u4E00-\u9FFF\uF900-\uFAFF\U00020000-\U0002FA1F]")
STAGE_BANDS = {
    "new": "unfamiliar", "acquainted": "unfamiliar", "friend": "friend",
    "best_friend": "friend", "crush": "friend", "lover": "lover",
    "partner": "lover", "cold_war": "cold_war", "ex": "ex",
}
RIVAL_REPLY = "dlc/rival.reply"
SPECIAL_REPLIES = {RIVAL_REPLY, "dlc/rival.bystander", "dlc/gossip.reply"}
PRIOR_REPLY = ("dlc/reply", "reply", "prior")
RESPONSE_MEANING_FACTS = {
    "food_stock": (("dlc.world.edible_calories", "dlc.value.world.edible.calories.kcal"),),
    "food_portion": (("dlc.meal.active_edible", "dlc.meal.portion_calories",
                      "dlc.value.meal.portion.calories.kcal"),),
    "food_named": (
        ("dlc.meal.active_edible", "dlc.value.meal.active.edible.name"),
        ("dlc.work.active_food_recipe", "dlc.value.work.active.food.recipe.output.name"),
        ("dlc.room.visible_edible", "dlc.value.room.visible.edible.name"),
    ),
    "food_same": (("dlc.meal.active_edible", "dlc.meal.peer_same_food"),),
    "food_taste": (
        ("dlc.meal.active_edible", "dlc.meal.quality_high"),
        ("dlc.meal.active_edible", "dlc.meal.quality_low"),
    ),
    "shared_work": (("dlc.memory.mutual_shared_work",),),
}
SLEEP_GOSSIP_DISCLOSURE = "dlc.gossip.sleep_direct"
COMPANY_RECOVERY_DISCLOSURE = "dlc.company.recovery.self"
# Same-slot qualification signature from ExpressionPackReader. The output tune,
# addressee, intent, response meaning and exact next/pairedFrom links belong to individual lines.
SIGNATURE_FIELDS = (
    "attributeExpression", "kind", "stage", "memory", "attribute",
    "attributeTarget", "level", "state", "parameter", "topic", "truth",
    "requiredFacts", "evidence", "logicAction", "communicates",
)


class _CandidateLink(NamedTuple):
    where: str
    expression: dict[str, Any]
    cell_values: tuple[str, ...]
    sole_speaker: str
    s01_opening: bool

    @property
    def is_pair_source(self) -> bool:
        return (self.sole_speaker == "a" and not self.expression.get("topic") and
                (self.s01_opening or self.expression["kind"] == "paired"))


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"),
                      parse_constant=lambda value: (_ for _ in ()).throw(
                          ValueError(f"non-finite JSON number {value}")))


def source_paths(root: Path) -> list[Path]:
    return sorted((*root.glob("locales/*/dlc.json"), *root.glob("locales/*/dlc/*.json")))


def _schema(root: Path) -> dict[str, Any]:
    return _load(root / "schemas/dlc-locale.schema.json")


def _schema_errors(value: Any, schema: dict[str, Any], label: str,
                   schema_validator=None) -> list[str]:
    if schema_validator is not None:
        return schema_validator(value, schema, label)
    # Lazy import permits i18nlib to import this module without a cycle. Reuse
    # its existing dependency-free schema subset; no legacy schema is changed.
    from i18nlib import validate_json_schema
    return validate_json_schema(value, schema, label)


def _utf16_length(text: str) -> int:
    return len(text.encode("utf-16-le", errors="surrogatepass")) // 2


def _contains_control(text: str) -> bool:
    return any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in text)


def _valid_expression_string(key: str) -> bool:
    return bool(key.strip()) and _utf16_length(key) <= 256 and not _contains_control(key)


def _static_text_errors(text: str, label: str, contract: dict[str, Any],
                        request: dict[str, Any], *, tone: bool = False,
                        bound_actors: tuple[str, ...] | None = None) -> list[str]:
    errors = []
    if "<" in text or ">" in text:
        errors.append(f"{label}: rich-text markup is not permitted")
    if "\n" in text or "\r" in text:
        errors.append(f"{label}: expression text must not contain newlines")
    stripped = PLACEHOLDER_RE.sub("", text)
    if "{" in stripped or "}" in stripped:
        errors.append(f"{label}: malformed runtime placeholder")
    # V2Renderer counts each occurrence at its declared maximum. Only the
    # runtime can check the resulting text after binding its actual values.
    budget = len(HAN_RE.findall(stripped))
    for name, form in PLACEHOLDER_RE.findall(text):
        maximum = request["placeholders"].get(name)
        if maximum is None:
            errors.append(f"{label}: placeholder {name!r} is unavailable or has no Han budget in this request")
        elif form and form not in contract["personForms"]:
            errors.append(f"{label}: unknown person form {form!r} on {name!r}")
        elif form and name not in request["actors"]:
            errors.append(f"{label}: person forms apply only to actors, got {name!r}")
        else:
            if bound_actors is not None and name in request["actors"] and name not in bound_actors:
                errors.append(f"{label}: actor placeholder {name!r} is unbound in this reply beat")
            budget += maximum + bool(form)
    max_han = contract["maxHan"]
    if budget > max_han:
        errors.append(f"{label}: static Han budget {budget} exceeds {max_han} Han characters")
    limit = contract["toneMaxUtf16" if tone else "turnMaxUtf16"]
    width = _utf16_length(text)
    if width > limit:
        errors.append(f"{label}: template exceeds {limit} UTF-16 code units (actual {width})")
    if tone and (not text.strip() or _contains_control(text)):
        errors.append(f"{label}: tone text must not be blank or contain control characters")
    return errors


def _slot_signature(candidate: dict[str, Any]) -> str:
    expression = candidate["expression"]
    values = {field: expression.get(field, [] if field in (
        "requiredFacts", "evidence", "communicates") else (
            "known" if field == "attributeExpression" else
            "listener" if field == "attributeTarget" else ""))
              for field in SIGNATURE_FIELDS}
    for field in ("requiredFacts", "evidence", "communicates"):
        values[field] = sorted(values[field])
    values["when"] = candidate.get("when", {})
    return _canonical(values)


def _special_reply_errors(candidate: dict[str, Any], cell: dict[str, Any],
                          request: str, beat: str, allowed_levels: list[str],
                          where: str) -> list[str]:
    errors = []
    expression = candidate["expression"]
    level = expression.get("level")
    tune = expression.get("tune", "chat")
    rival = request == RIVAL_REPLY
    if candidate["turns"][0]["speaker"] != "a" or expression.get("named") != ("b" if rival else None):
        addressee = "named listener b" if rival else "no named addressee"
        errors.append(f"{where}: {request} requires speaker a and {addressee}")
    if rival:
        if expression.get("attribute") != "rival" or (
                level is not None and level not in allowed_levels):
            errors.append(f"{where}: rival reply requires the rival attribute and a level allowed for this beat, if supplied")
        if tune in {"apologize", "announce"} or (
                tune == "affection" and (beat, level) != ("rival.affection", "fond")):
            errors.append(f"{where}: outgoing tune is unavailable for this rival reply")
    elif expression.get("attribute") or level is not None or tune != "chat":
        errors.append(f"{where}: {request} requires chat without an attribute or level")
    if (candidate.get("when") or expression["truth"] != "C" or cell.get("band") or
            expression.get("attributeTarget", "listener") != "listener" or
            expression.get("attributeExpression", "known") != "known" or
            any(expression.get(field) for field in (
                "stage", "memory", "state", "parameter", "topic", "next", "pairedFrom",
                "requiredFacts", "evidence", "communicates", "logicAction"))):
        errors.append(f"{where}: {request} must not add guards, facts, links or an attribute declaration")
    if rival and level is not None:
        if expression["kind"] != "attribute" or candidate.get("fallback", False):
            errors.append(f"{where}: a graded rival reply requires kind attribute without top-level fallback")
    elif expression["kind"] != "fallback" or candidate.get("fallback") is not True:
        errors.append(f"{where}: {request} requires kind fallback and top-level fallback true")
    for key, value in (("id", candidate["id"]), ("slot", expression["slot"])):
        if not _valid_expression_string(value):
            errors.append(f"{where}: {key} requires a nonblank key of at most 256 UTF-16 code units without control characters")
    return errors


def _condition_facts(condition: dict[str, Any]) -> Iterator[str]:
    for key, value in condition.items():
        if key == "$not":
            yield from _condition_facts(value)
        elif key == "$any":
            for branch in value:
                yield from _condition_facts(branch)
        else:
            yield key


def _disclosure_errors(candidate: dict[str, Any], request: str, situation: str,
                       beat: str, gossip: dict[str, list[str]], where: str) -> list[str]:
    errors = []
    expression = candidate["expression"]
    required = set(expression["requiredFacts"])
    if request != "dlc/topic":
        used = required.union(_condition_facts(candidate.get("when", {})))
        unavailable = used.intersection(gossip) | {
            binding for bindings in gossip.values() for binding in bindings if binding in used
        }
        if unavailable:
            errors.append(f"{where}: dlc/topic gossip facts or bindings are unavailable in {request}: "
                          f"{', '.join(sorted(unavailable))}")
    claims = expression["communicates"]
    if not claims:
        return errors
    speakers = [turn["speaker"] for turn in candidate["turns"]]
    addresses_listener = speakers == ["a"] and expression.get("named", "b") == "b"
    for claim in claims:
        if claim == COMPANY_RECOVERY_DISCLOSURE:
            if ((request, situation, beat) != ("dlc/expression", "S05", "accept") or
                    expression.get("state") != "self.recovered" or len(claims) != 1 or
                    not addresses_listener):
                errors.append(f"{where}: {claim} requires the sole disclosure from speaker a to listener b "
                              "on S05/accept with state self.recovered")
            continue
        if (request, situation, expression.get("topic"), expression["kind"]) != (
                "dlc/topic", "topic", "gossip", "topic") or not addresses_listener:
            errors.append(f"{where}: {claim} requires a dlc/topic gossip line from speaker a to listener b")
            continue
        bindings = set(gossip[claim])
        if claim not in expression["evidence"] or not required.issuperset({claim} | bindings):
            errors.append(f"{where}: {claim} requires the claim in requiredFacts and evidence "
                          "and its bindings in requiredFacts")
        sleep = claim == SLEEP_GOSSIP_DISCLOSURE
        text = candidate["turns"][0]["text"]
        if sleep and not _valid_expression_string(text):
            errors.append(f"{where}.turns[0].text: sleep disclosure requires nonblank text within "
                          "256 UTF-16 code units and without control characters")
        bodies = [("turns[0].text", text)]
        bodies.extend((f"tones.{tone}", text) for tone, text in candidate.get("tones", {}).items())
        for body, text in bodies:
            names = {name for name, _ in PLACEHOLDER_RE.findall(text)}
            if not names.issuperset(bindings):
                errors.append(f"{where}.{body}: {claim} must render its exact disclosure bindings")
            if sleep and "third" in names:
                errors.append(f"{where}.{body}: actor placeholder 'third' is unbound in a sleep disclosure")
    return errors


def _response_meaning_errors(candidate: dict[str, Any], request: str,
                             situation: str, where: str) -> list[str]:
    expression = candidate["expression"]
    plain_meaning = expression.get("responseMeaning")
    tone_meanings = candidate.get("toneResponseMeanings")
    if plain_meaning is None and tone_meanings is None:
        return []
    turns = candidate["turns"]
    if ((request, situation, expression["kind"]) != ("dlc/topic", "topic", "topic")
            or [turn["speaker"] for turn in turns] != ["a"]):
        return [f"{where}: responseMeaning requires a topic line from speaker a"]
    tones = candidate.get("tones")
    if tone_meanings is not None and (tones is None or not tone_meanings.keys() <= tones.keys()):
        return [f"{where}: toneResponseMeanings requires corresponding tone text"]

    lines = [("turns[0].text", turns[0]["text"], plain_meaning)]
    meanings = tone_meanings if tone_meanings is not None else dict.fromkeys(tones or {}, plain_meaning)
    lines.extend((f"tones.{tone}", text, meanings.get(tone)) for tone, text in (tones or {}).items())
    required = set(expression["requiredFacts"])
    errors = []
    for location, text, meaning in lines:
        if meaning is None:
            continue
        anchors = [facts for facts in RESPONSE_MEANING_FACTS[meaning] if required.issuperset(facts)]
        names = {name for name, _ in PLACEHOLDER_RE.findall(text)}
        if not anchors:
            error = f"responseMeaning {meaning!r} requires its exact source facts"
        elif meaning == "shared_work" and "dlc.memory.mutual_shared_work" not in expression["evidence"]:
            error = "shared_work responseMeaning requires mutual shared work evidence"
        elif not any(all(fact in names for fact in facts if fact.startswith("dlc.value.")) for facts in anchors):
            error = f"responseMeaning {meaning!r} requires its exact bindings"
        else:
            continue
        errors.append(f"{where}.{location}: {error}")
    return errors


def _document_errors(document: dict[str, Any], schema: dict[str, Any],
                     label: str, candidates_by_id: dict[tuple[str, str], _CandidateLink],
                     document_keys: set[tuple[str, str, str, str]]) -> list[str]:
    errors: list[str] = []
    request, locale = document["request"], document["locale"]
    text_contract = schema["x-dlc-text"]
    text_request = text_contract["requests"][request]
    gossip = schema["x-dlc-gossip-disclosures"]["bindings"]
    header = document["expression"]
    situation, beat = header["situation"], header["beat"]
    prior_reply = (request, situation, beat) == PRIOR_REPLY
    if prior_reply:
        # The prior turn supplies the reply category. There are no bindings on this beat.
        text_request = {"actors": [], "placeholders": {}}
    key = (request, locale, situation, beat)
    if key in document_keys:
        errors.append(f"{label}: duplicate whole-beat document {situation}/{beat}")
    document_keys.add(key)
    definition = schema.get("x-dlc-beats", {}).get(f"{request}:{situation}/{beat}")
    # Runtime dispatch pins these reply beats to the responder's directed band.
    direct_band = beat.removesuffix(".direct") if (
        definition is not None and (request, situation) == ("dlc/reply", "reply") and
        beat.endswith(".direct")) else ""
    bound_actors = ("a", "b") if direct_band else None
    bystander_reply = request == "dlc/bystander.reply"
    special_reply = prior_reply or request in SPECIAL_REPLIES
    rival_levels = (definition or {}).get("levels", [])
    partition = header["partition"]
    axis, domain = partition["axis"], partition["values"]
    if definition is None:
        errors.append(f"{label}: unregistered DLC beat {request}:{situation}/{beat}")
    else:
        expected = definition["cells"]
        declared_values = set(domain)
        legacy = definition.get("legacyCells")
        if legacy is not None and declared_values == {value for cell in legacy for value in cell}:
            expected = legacy
        if axis != definition["axis"]:
            errors.append(f"{label}: partition axis differs from revision 1 contract")
        if declared_values != {value for cell in expected for value in cell}:
            errors.append(f"{label}: whole-beat domain differs from revision 1 contract")
        actual_cells = [frozenset(cell["values"]) for cell in partition["cells"]]
        if sorted(map(sorted, actual_cells)) != sorted(map(sorted, expected)):
            errors.append(f"{label}: whole-beat cells differ from revision 1 contract")
    cells: dict[str, dict[str, Any]] = {}
    seen_values: set[str] = set()
    for cell in partition["cells"]:
        cell_id = cell["id"]
        if special_reply and not _valid_expression_string(cell_id):
            errors.append(f"{label}: cell id requires a nonblank key of at most 256 UTF-16 code units without control characters")
        if cell_id in cells:
            errors.append(f"{label}: duplicate cell id {cell_id!r}")
        cells[cell_id] = cell
        for value in cell["values"]:
            if value not in domain or value in seen_values:
                errors.append(f"{label}: partition overlap or out-of-domain value {value!r}")
            seen_values.add(value)
        if axis == "stage":
            bands = {STAGE_BANDS.get(value) for value in cell["values"]}
            if None in bands or len(bands) != 1 or (
                    "band" in cell and cell["band"] not in bands):
                errors.append(f"{label}: stage cell crosses relationship bands")
    if seen_values != set(domain):
        errors.append(f"{label}: partition does not cover the whole beat")
    slots: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    covered: set[str] = set()
    for index, candidate in enumerate(document["candidates"]):
        where = f"{label}.candidates[{index}]"
        candidate_id = candidate["id"]
        identity = (locale, f"{request}:{candidate_id}")
        if identity in candidates_by_id:
            errors.append(f"{where}: duplicate candidate id {candidate_id!r}")
        expression, turns = candidate["expression"], candidate["turns"]
        cell = cells.get(expression["cell"])
        candidates_by_id[identity] = _CandidateLink(
            where, expression, tuple(cell["values"]) if cell else (),
            turns[0]["speaker"] if len(turns) == 1 else "",
            (request, situation, beat) == ("dlc/expression", "S01", "open"))
        if cell is None:
            errors.append(f"{where}: expression references unknown cell")
            continue
        slots[(expression["cell"], expression["slot"])].append(candidate)
        if len(turns) != 1:
            errors.append(f"{where}: DLC expression requires exactly one turn")
        introduction = candidate.get("gatheringIntroduction")
        if introduction is not None:
            if not introduction:
                errors.append(f"{where}.gatheringIntroduction: mark the plain text or at least one tone")
            gathering_opener = (situation in {"S01", "S07"} and expression["kind"] == "memory"
                                or situation == "S07" and expression["kind"] == "featured")
            if ((request, beat, expression.get("memory")) != ("dlc/expression", "open", "gathering")
                    or not gathering_opener or [turn["speaker"] for turn in turns] != ["a"]):
                errors.append(f"{where}.gatheringIntroduction: requires a supported S01 or S07 shared gathering opener from a")
            if not set(introduction.get("tones", ())) <= candidate.get("tones", {}).keys():
                errors.append(f"{where}.gatheringIntroduction: marked tones require their own tone anchor")
        if "weight" in candidate and not math.isfinite(candidate["weight"]):
            errors.append(f"{where}: weight must be finite")
        for turn_index, turn in enumerate(turns):
            errors.extend(_static_text_errors(
                turn["text"], f"{where}.turns[{turn_index}].text", text_contract, text_request,
                bound_actors=bound_actors))
        for tone, text in candidate.get("tones", {}).items():
            errors.extend(_static_text_errors(
                text, f"{where}.tones.{tone}", text_contract, text_request,
                tone=True, bound_actors=bound_actors))
        if expression["truth"] != "C" and not expression["evidence"]:
            errors.append(f"{where}: truth A/B requires evidence")
        if expression["kind"] == "topic" and (
                not expression.get("topic") or not expression["requiredFacts"]):
            errors.append(f"{where}: topic requires topic and requiredFacts")
        if expression.get("topic") and axis == "topic" and situation == "topic" and (
                expression["topic"] not in cell["values"]):
            errors.append(f"{where}: topic does not match its partition cell")
        errors.extend(_disclosure_errors(candidate, request, situation, beat, gossip, where))
        errors.extend(_response_meaning_errors(candidate, request, situation, where))
        if expression.get("stage") and axis == "stage" and (
                expression["stage"] not in cell["values"]):
            errors.append(f"{where}: stage is outside its cell")
        if direct_band:
            if expression.get("stage") and STAGE_BANDS[expression["stage"]] != direct_band:
                errors.append(f"{where}: stage cannot qualify for this direct reply beat")
            if any(turn["speaker"] != "a" for turn in turns) or expression.get("named", "b") != "b":
                errors.append(f"{where}: this direct reply beat requires speaker a and the current listener b")
        if bystander_reply:
            if any(turn["speaker"] != "a" for turn in turns) or expression.get("named", "b") != "b":
                errors.append(f"{where}: bystander reply requires speaker a and, if named, its actual listener b")
            if candidate.get("fallback") is not True:
                errors.append(f"{where}: bystander reply top-level fallback must be true")
            # The host offers only an ordinary, fact-free aside. A heard affection
            # cell may still be answered without the bystander expressing affection.
            if (expression["kind"] != "fallback" or
                    any(expression.get(field) for field in ("level", "topic", "next", "communicates")) or
                    expression.get("tune") == "affection" or
                    expression.get("presentationIntent") == "affection" or
                    expression.get("attributeExpression", "known") != "known" or
                    expression.get("attributeTarget") == "absent_partner"):
                errors.append(f"{where}: bystander reply must be an ordinary fallback without private metadata or affectionate output")
        if special_reply:
            errors.extend(_special_reply_errors(candidate, cell, request, beat, rival_levels, where))
        if expression["kind"] == "fallback":
            covered.add(expression["cell"])
            if (not special_reply and (candidate.get("when", {}) or expression["truth"] != "C" or
                    expression["requiredFacts"] or expression["evidence"] or
                    any(expression.get(field) for field in (
                        "memory", "attribute", "state", "parameter", "logicAction")))):
                errors.append(f"{where}: fallback must have no additional qualification")
            if axis == "stage" and expression.get("stage") and len(cell["values"]) != 1:
                errors.append(f"{where}: fallback stage narrows a multi-value cell")
            if axis != "stage" and (expression.get("stage") or cell.get("band")):
                errors.append(f"{where}: fallback does not cover its whole partition cell")
        kind = expression["kind"]
        if (kind == "paired") != ("pairedFrom" in expression):
            errors.append(f"{where}: pairedFrom is required only for a paired expression")
        if kind == "paired" and (
                (request, situation, axis) != ("dlc/reply", "reply", "tune") or
                beat not in {"friend", "lover"} or expression.get("named") != "b" or
                (expression.get("stage") and STAGE_BANDS.get(expression["stage"]) != beat)):
            errors.append(f"{where}: paired expression requires a friend or lover tune reply with addressee b and a matching stage if declared")
        if kind in {"featured", "paired"} and "tones" in candidate:
            errors.append(f"{where}: {kind} slot must not have tones")
    if bystander_reply or special_reply:
        # The runtime stores tone anchors under a joined key within each document.
        slot_keys: set[str] = set()
        for cell_id, slot_id in slots:
            key = f"{cell_id}:{slot_id}"
            if key in slot_keys:
                errors.append(f"{label}: {request} slots collide on production key {key!r}")
            slot_keys.add(key)
    for slot, candidates in slots.items():
        if len({_slot_signature(candidate) for candidate in candidates}) != 1:
            errors.append(f"{label}: slot {slot!r} mixes qualification metadata or guards")
        if all(candidate["expression"]["kind"] in {"featured", "paired"} for candidate in candidates):
            continue
        anchors = [candidate for candidate in candidates if "tones" in candidate]
        if len(anchors) != 1 or set(anchors[0]["tones"]) != set(TONES):
            errors.append(f"{label}: slot {slot!r} requires one complete six-tone anchor")
    for cell_id in cells:
        if situation == "topic":
            if not any(slot[0] == cell_id for slot in slots):
                errors.append(f"{label}: topic cell {cell_id!r} has no candidates")
        elif cell_id not in covered:
            errors.append(f"{label}: fallback missing for cell {cell_id!r}")
    return errors


def _link_errors(candidates: dict[tuple[str, str], _CandidateLink]) -> list[str]:
    errors: list[str] = []
    successors: dict[tuple[str, str], tuple[str, str]] = {}
    for key, candidate in candidates.items():
        locale, identity = key
        expression = candidate.expression
        for field in ("next", "pairedFrom"):
            reference = expression.get(field)
            if reference and (_utf16_length(reference) > 256 or _contains_control(reference)):
                errors.append(f"{candidate.where}: {field} requires a reference of at most 256 UTF-16 code units without control characters")
        next_id = expression.get("next")
        if next_id:
            target_key = (locale, next_id)
            target = candidates.get(target_key)
            if next_id == identity or not target or not target.sole_speaker:
                errors.append(f"{candidate.where}: next must reference another single-turn same-locale pack candidate")
            elif target.expression["kind"] == "paired":
                if (target.expression.get("pairedFrom") != identity or not candidate.is_pair_source or
                        expression.get("tune", "chat") not in target.cell_values):
                    errors.append(f"{candidate.where}: next and pairedFrom must link the exact S01 turn to a reply cell that accepts its tune")
                else:
                    successors[key] = target_key
        if expression["kind"] == "paired":
            source_id = expression.get("pairedFrom")
            source = candidates.get((locale, source_id)) if source_id else None
            if (source_id == identity or candidate.sole_speaker != "a" or
                    not source or not source.is_pair_source or source.expression.get("next") != identity):
                errors.append(f"{candidate.where}: pairedFrom must refer to a single-turn S01 opener or paired reply linking back to this speaker-a turn")

    reachable: set[tuple[str, str]] = set()
    for key, candidate in candidates.items():
        if candidate.expression["kind"] == "paired":
            continue
        successor = successors.get(key)
        while successor is not None and successor not in reachable:
            reachable.add(successor)
            successor = successors.get(successor)
    for key, candidate in candidates.items():
        if candidate.expression["kind"] == "paired" and key not in reachable:
            errors.append(f"{candidate.where}: paired reply must trace back to an S01 opener")
    return errors


def validate_dlc(root: Path, *, schema_validator=None) -> list[str]:
    """Validate present DLC source files, including legitimate non-exportable drafts.

    Revision 1 is Chinese-only and pins supported beat domains in its own schema.
    No file is required before this family is introduced. Errors use the same
    path-prefixed string format as i18nlib.authoring_report.
    """
    root = Path(root)
    paths = source_paths(root)
    if not paths:
        return []
    try:
        schema = _schema(root)
    except (OSError, UnicodeError, ValueError) as error:
        return [f"schemas/dlc-locale.schema.json: invalid or missing schema ({error})"]
    errors: list[str] = []
    pack_ids: set[str] = set()
    for path in paths:
        label = path.relative_to(root).as_posix()
        try:
            payload = _load(path)
        except (OSError, UnicodeError, ValueError) as error:
            errors.append(f"{label}: invalid JSON ({error})")
            continue
        shape_errors = _schema_errors(payload, schema, label, schema_validator)
        errors.extend(shape_errors)
        if shape_errors:
            continue  # Never traverse malformed nested objects as valid shapes.
        pack_id = payload["content"]["pack"]["id"]
        if pack_id in pack_ids:
            errors.append(f"{label}: duplicate DLC pack id {pack_id!r}")
        pack_ids.add(pack_id)
        if path.parent.name == "dlc" and path.stem != pack_id:
            errors.append(f"{label}: named pack filename must match pack id {pack_id!r}")
        if payload["locale"] != path.relative_to(root / "locales").parts[0]:
            errors.append(f"{label}: locale does not match source directory")
        reviewed = payload["status"] == "reviewed"
        if payload["approved"] is not reviewed or payload["exportable"] is not reviewed:
            errors.append(f"{label}: approval flags must be draft/false/false or reviewed/true/true")
        candidates: dict[tuple[str, str], _CandidateLink] = {}
        document_keys: set[tuple[str, str, str, str]] = set()
        total = 0
        for index, document in enumerate(payload["content"]["documents"]):
            total += len(document["candidates"])
            if document["locale"] != payload["locale"]:
                errors.append(f"{label}: document locale differs from wrapper")
            errors.extend(_document_errors(document, schema,
                f"{label}.content.documents[{index}]", candidates, document_keys))
        if total > 10000:
            errors.append(f"{label}: pack exceeds 10000 candidates")
        errors.extend(_link_errors(candidates))
        if len((_canonical(payload["content"]) + "\n").encode("utf-8")) > 16 * 1024 * 1024:
            errors.append(f"{label}: runtime pack exceeds 16 MiB")
    return sorted(set(errors))


def reviewed_exports(root: Path, *, schema_validator=None):
    """Yield the dist path, approved wrapper and canonical bytes as UTF-8 text."""
    root = Path(root)
    errors = validate_dlc(root, schema_validator=schema_validator)
    if errors:
        raise ValueError("DLC authoring validation failed:\n" + "\n".join(errors))
    for path in source_paths(root):
        payload = _load(path)
        if (payload["status"] == "reviewed" and payload["approved"] is True and
                payload["exportable"] is True and payload["contractRevision"] == 1):
            locale = payload["locale"]
            relative = (f"dlc/{locale}.{path.stem}.json" if path.parent.name == "dlc"
                        else f"dlc/{locale}.json")
            yield relative, payload, _canonical(payload["content"]) + "\n"


def export_dlc(root: Path, *, schema_validator=None) -> dict[str, str]:
    """Return canonical runtime packs relative to dist, without filesystem writes."""
    return {relative: text for relative, _, text in reviewed_exports(root, schema_validator=schema_validator)}
