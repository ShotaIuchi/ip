#!/usr/bin/env python3
"""What the inbox skills write, the judgment of the answers and the notice, as code (spec 「形と判定のスクリプト」).

skills/ask/references/record.md is the source; its 「判定と書く値の確かめ」 gives what each form of store.md 「スクリプト」
takes on stdin and gives: `write` checks a db_write's ops by the hook's rules (../hooks/allow.py imports this file),
`judge` the answers of a settled read, `answer` the answer inbox:answer is to write, `notice` makes a notice, `name`
checks a box's name. The page (templates/inbox-data.js) judges answers the same way (the tests run both on the same
examples). Strings meet the credential shapes line by line, as in scan.py; no output shows a value. Exit code 0 when
all is well, 1 when something does not fit, 2 with {"error": ...} when the input cannot be read.
"""

from __future__ import annotations

import json
import re
import sys
from collections import namedtuple
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.dont_write_bytecode = True  # importing scan.py leaves no __pycache__ in the plugin's directory
sys.path.insert(0, str(Path(__file__).resolve().parent))
import scan  # noqa: E402  (scan.py, next to this file: the credential shapes and reading the input)

QUESTION_ID = r"d-[0-9]{8}-[0-9]{6}-[a-z0-9]{4}"
NAME = re.compile(r"(?!\.\.?(?:/|$))[A-Za-z0-9_.~:@+-]{1,100}")  # asker and key (record.md 「ID と名前の文字」)
ASSET_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
# The characters of a note and of an answerer's or an answer's ID (spec 「写す量の上限」; the page's NOTE_MAX and ID_MAX)
NOTE_MAX, ID_MAX = 2000, 128
CONFLICTS_MAX, INVALID_MAX = 10, 20  # the copies a question holds; the rest only counted (conflictsMore, invalidMore)
# What one document is estimated to hold at most: under the 256 KiB of record.md 「大きさ」, whose value is not confirmed.
DOC_BYTES = 200 * 1024
KINDS, VIAS = ("pick", "amend", "text", "skip"), ("page", "chat")
STATES = {"taken": "受け取り済み", "closed": "閉じた"}
# What JavaScript's trim() takes away (WhiteSpace, LineTerminator and the Zs characters): the page tells a note that is
# only blank by trim(), and record.py must tell it the same, by a list of its own (Python's isspace() differs).
SPACES = frozenset("\t\n\v\f\r \xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
                   "\u2028\u2029\u202f\u205f\u3000\ufeff")
# What a notice does not show (spec 「通知」), as of Unicode 16.0 and fixed here so every python3 agrees: controls, format,
# surrogates, private use, noncharacters and the planes with nothing assigned (not unassigned characters elsewhere).
HIDDEN = ((0x00, 0x1F), (0x7F, 0x9F), (0xAD, 0xAD), (0x600, 0x605), (0x61C, 0x61C), (0x6DD, 0x6DD), (0x70F, 0x70F),
          (0x890, 0x891), (0x8E2, 0x8E2), (0x180E, 0x180E), (0x200B, 0x200F), (0x202A, 0x202E), (0x2060, 0x2064),
          (0x2066, 0x206F), (0xD800, 0xF8FF), (0xFDD0, 0xFDEF), (0xFEFF, 0xFEFF), (0xFFF9, 0xFFFB), (0xFFFE, 0xFFFF),
          (0x110BD, 0x110BD), (0x110CD, 0x110CD), (0x13430, 0x1343F), (0x1BCA0, 0x1BCA3), (0x1D173, 0x1D17A),
          (0x1FFFE, 0x1FFFF), (0x2FFFE, 0x2FFFF), (0x3FFFE, 0xDFFFF), (0xE0001, 0xE0001), (0xE0020, 0xE007F),
          (0xEFFFE, 0x10FFFF))
NOTICE_HEAD = "受け箱「{name}」に問いが来ました: "
NOTICE_MARKS = (("<", "＜"), (">", "＞"), ("&", "＆"), ("://", ":／／"))
NOTICE_MAX, BOX_NAME_MAX = 300, 40
TIME = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})[Tt ]([0-9]{2}):([0-9]{2}):([0-9]{2})(?:\.([0-9]+))?"
                  r"([Zz]|[+-][0-9]{2}:?[0-9]{2})?")
EPOCH = datetime.min.replace(tzinfo=timezone.utc)  # where an answer whose time is unread sorts (it is not used)


InputError = scan.InputError  # an input that cannot be read: exit code 2
Test = namedtuple("Test", "test reason")  # a shape told by a test of the value, and why a value fails it
Nullable = namedtuple("Nullable", "shape")  # a shape, or null
UpTo = namedtuple("UpTo", "shape most")  # a list of at most `most` items, each of the shape


def blank(text: str) -> bool:
    """Whether JavaScript's trim() leaves nothing of the text."""
    return all(char in SPACES for char in text)


def doc_name(text) -> bool:
    """An answerer's or an answer's ID, in a path or a ref (record.md 「ID と名前の文字」): not empty, no `/`, not . or .."""
    return isinstance(text, str) and text not in ("", ".", "..") and "/" not in text


# The paths of record.md 「コレクション」 the unattended skills write; answers/<ID> and meta/settings are not among them.
PATHS = {"decision": re.compile(rf"decisions/{QUESTION_ID}").fullmatch,  # an answer's IDs: as doc_name() takes them
         "answer": re.compile(r"answers/(?!\.\.?/)[^/]+/items/(?!\.\.?\Z)[^/]+").fullmatch,
         "key": re.compile(rf"keys/{NAME.pattern}/k/{NAME.pattern}").fullmatch,
         "ledger": re.compile(rf"uploads/{QUESTION_ID}").fullmatch}
WRITTEN = {"op", "path", "data", "ifVersion"}
OP_KEYS = {"set": WRITTEN, "update": WRITTEN, "delete": WRITTEN - {"data"}}

# The shapes of what the unattended skills write (record.md): a word of TYPES (its types; never a bool); a tuple (one of
# these values, of the same type); a pattern (a string it matches whole); a Test; a Nullable; a list of one shape or an
# UpTo; a dict (exactly these fields; one ending in "?" may be left out, the rest are there even when empty or null).
TYPES = {"text": (str,), "text?": (str, type(None)), "int": (int,)}
TYPE_NAMES = {"text": "文字", "text?": "文字か null", "int": "整数"}
LINE = Test(lambda value: isinstance(value, str) and not blank(value) and value.splitlines() == [value],
            "空白だけでない1行の文字でない")
FILLED = Test(lambda value: isinstance(value, str) and not blank(value), "空白だけでない文字でない")
HTTPS = Test(lambda value: isinstance(value, str) and bool(re.fullmatch(r"https://\S+", value)), "https の URL でない")
COUNT = Test(lambda value: type(value) is int and value >= 0, "0 以上の整数でない")
OPTION = {"id": "text", "what": "text", "pros": "text", "cons": "text", "userImpact": "text"}
EVIDENCE = {"label": "text", "url?": HTTPS, "text?": "text", "asset?": ASSET_ID, "type?": ("image", "file")}
TASK = {"key?": Nullable(LINE), "title": "text", "url?": Nullable(HTTPS)}
NEW_QUESTION = {  # what `ask` sets: record.md 「問い」 without the fields of a later update
    "schema": (1,), "asker": NAME, "key?": NAME, "task?": TASK, "title": LINE, "question": FILLED, "background": FILLED,
    "options": [OPTION], "recommended": Nullable({"option": "text", "reason": "text"}), "evidence?": [EVIDENCE],
    "impact?": {"resume": "text", "blocked": ["text"]}, "refs?": [{"label": "text", "url": HTTPS}], "status": ("open",),
    "createdAt": "text"}
QUESTION_FIELDS = {field.rstrip("?") for field in NEW_QUESTION}
COPY = {"ref": "text", "by": "text", "kind": KINDS, "option": "text?", "note": "text?", "via": VIAS, "receivedAt": "text"}
INVALID = UpTo({"ref": "text", "by": "text", "receivedAt": "text", "reason": ("shape", "secret")}, INVALID_MAX)
NOTIFIED, INVALID_ONLY = {"notifiedAt": "text"}, {"invalid": INVALID, "invalidMore": COUNT}
TAKING = {"status": ("taken",), "takenAt": "text", "adopted": COPY, "conflicts": UpTo(COPY, CONFLICTS_MAX),
          "conflictsMore": COUNT, "invalid": INVALID, "invalidMore": COUNT}
CLOSING = {"status": ("closed",), "closedAt": "text", "closedEpoch": "int", "closeNote": "text?"}
QUESTION_UPDATES = (NOTIFIED, INVALID_ONLY, TAKING, CLOSING)
KEY = {"decision": re.compile(QUESTION_ID)}
LEDGER = {"assets": [ASSET_ID]}


def shown(key: str, patterns) -> str:
    """A key as a place shows it: its name when it is a plain name that matches no shape, else `?` (as scan.py does)."""
    return key if scan.PLAIN_KEY.fullmatch(key) and not scan.match_lines(key, patterns) else "?"


def misfits(value, shape, where: str, patterns) -> list[tuple[str, str]]:
    """(where, why) for each part of the value that is not of the shape (see TYPES); none when it is."""
    if isinstance(shape, Test):
        return [] if shape.test(value) else [(where, shape.reason)]
    if isinstance(shape, Nullable):
        return [] if value is None else misfits(value, shape.shape, where, patterns)
    if isinstance(shape, re.Pattern):
        return [] if isinstance(value, str) and shape.fullmatch(value) else [(where, "決まった形の文字でない")]
    if isinstance(shape, tuple) and not isinstance(shape, UpTo):
        if any(type(value) is type(option) and value == option for option in shape):
            return []
        return [(where, "決まった値（" + "・".join(json.dumps(option) for option in shape) + "）でない")]
    if isinstance(shape, (list, UpTo)):
        inner, most = (shape[0], None) if isinstance(shape, list) else (shape.shape, shape.most)
        if not isinstance(value, list):
            return [(where, "一覧でない")]
        found = [(where, f"{most} 件を超える")] if most is not None and len(value) > most else []
        items = [(f"{where}[{index}]", item) for index, item in enumerate(value)]
        return found + [hit for place, item in items for hit in misfits(item, inner, place, patterns)]
    if isinstance(shape, dict):
        if not isinstance(value, dict):
            return [(where, "オブジェクトでない")]
        fields = {field.rstrip("?"): inner for field, inner in shape.items()}
        found = [(f"{where}.{field}", "無い") for field in shape if not field.endswith("?") and field not in value]
        for key, item in value.items():
            place = f"{where}.{shown(key, patterns)}"
            found += misfits(item, fields[key], place, patterns) if key in fields else [(place, "決まった項目でない")]
        return found
    fits = isinstance(value, TYPES[shape]) and not isinstance(value, bool)
    return [] if fits else [(where, f"{TYPE_NAMES[shape]}でない")]


def across(data: dict, where: str) -> list[tuple[str, str]]:
    """The rules across a new question's fields: options' IDs are A, B, C… in order; a recommendation names one."""
    options = records(data.get("options"))
    found = [(f"{where}.options[{index}].id", "A から順の英大文字でない") for index, option in enumerate(options)
             if option.get("id") != chr(ord("A") + index) or index >= 26]
    recommended = data.get("recommended")
    if isinstance(recommended, dict) and recommended.get("option") not in [option.get("id") for option in options]:
        found.append((f"{where}.recommended.option", "選択肢の id に無い"))
    return found


def delete_marks(value, where: str, patterns) -> list[str]:
    """The places of the mark that removes a field (`__delete__`), as a key anywhere in the value."""
    places, stack = [], [(where, value)]
    while stack:
        where, value = stack.pop()
        if isinstance(value, dict):
            places += [f"{where}.__delete__"] if "__delete__" in value else []
            stack += [(f"{where}.{shown(key, patterns)}", item) for key, item in value.items()]
        elif isinstance(value, list):
            stack += [(f"{where}[{index}]", item) for index, item in enumerate(value)]
    return places


def size(value) -> int:  # the bytes stored (record.md 「大きさ」): JSON without spaces, strings as UTF-8 (no escapes)
    if isinstance(value, str):
        return len(value.encode("utf-8", "surrogatepass")) + 2
    if isinstance(value, (dict, list)):
        items = [size(key) + 1 + size(item) for key, item in value.items()] if isinstance(value, dict) else [*map(size, value)]
        return 2 + sum(items) + max(len(items) - 1, 0)
    return len(json.dumps(value))


# The most a taking adds to a question that has its notifiedAt (spec 「写す量の上限」): the copy of the largest answer
# (IDs of ID_MAX and a note of NOTE_MAX characters of four bytes), no other copy, counts as large as the 25,000 documents
# of a DB and times at their longest. ask writes no question that leaves less room, so its first answer is always taken.
WIDE, LATEST, COUNTED = chr(0x1F600), "2026-12-09T04:00:00.123456789+09:00", 25000
TAKING_ROOM = size({"notifiedAt": LATEST, "status": "taken", "takenAt": LATEST, "conflicts": [], "conflictsMore": COUNTED, "invalid": [],
                    "invalidMore": COUNTED, "adopted": {"ref": f"{WIDE * ID_MAX}/{WIDE * ID_MAX}", "by": WIDE * ID_MAX, "kind": "amend",
                                                  "option": "Z", "note": WIDE * NOTE_MAX, "via": "page", "receivedAt": LATEST}})


def op_problems(op, where: str, patterns) -> list[tuple[str, str]]:
    """(where, why) for each way one op of a db_write is not one the unattended ask, check or close writes."""
    if not isinstance(op, dict):
        return [(where, "オブジェクトでない")]
    kind = op.get("op")
    if not isinstance(kind, str) or kind not in OP_KEYS:
        return [(f"{where}.op", "set・update・delete のどれでもない")]
    found = [(f"{where}.{shown(key, patterns)}", f"{kind} に無い項目") for key in op if key not in OP_KEYS[kind]]
    version = op.get("ifVersion")
    if "ifVersion" in op and not (type(version) is int and version >= 1):
        found.append((f"{where}.ifVersion", "1 以上の整数でない"))
    elif kind == "set" and "ifVersion" in op:
        found.append((f"{where}.ifVersion", "set に版がある（新しい文書は版を付けずに作る）"))
    elif kind != "set" and "ifVersion" not in op:
        found.append((f"{where}.ifVersion", f"{kind} に版が無い（読んだ版を付ける）"))
    path, data = op.get("path"), op.get("data")
    target = next((name for name, fits in PATHS.items() if isinstance(path, str) and fits(path)), None)
    if target is None:
        found.append((f"{where}.path", "record.md の書き込み先の形でない"))
    if kind == "delete":
        return found
    if not isinstance(data, dict):
        return found + [(f"{where}.data", "オブジェクトでない")]
    found += [(place, "項目を消す印") for place in delete_marks(data, f"{where}.data", patterns)]
    room = TAKING_ROOM if target == "decision" and kind == "set" else 0  # a new question leaves room for its taking
    if size(data) + room > DOC_BYTES:
        found.append((f"{where}.data", f"1文書の上限の見積もり（{DOC_BYTES} バイト{'。受け取りの余地を含める' if room else ''}）を超える"))
    if target == "decision":
        status = data["status"] if isinstance(data.get("status"), str) else "?" if "status" in data else None  # what names an update
        shape = NEW_QUESTION if kind == "set" else {"taken": TAKING, "closed": CLOSING, None: NOTIFIED if "notifiedAt" in data
                                                    else INVALID_ONLY if "invalid" in data else None}.get(status)
        if shape is None:
            found.append((f"{where}.data", "問いの update の形（notifiedAt・受け取り・形の違う答え・閉じる）のどれでもない"))
        else:
            found += misfits(data, shape, f"{where}.data", patterns)
            found += across(data, f"{where}.data") if shape is NEW_QUESTION else []
    elif target in ("key", "ledger"):
        found += misfits(data, KEY if target == "key" else LEDGER, f"{where}.data", patterns)
    elif target == "answer":
        found.append((f"{where}.op", "答えは消すだけ（set・update は人が動かす answer が書く）"))
    return found


def write_problems(ops, patterns) -> list[dict]:
    """Where and why the ops of a db_write are not what the unattended skills write (the hook allows none but [])."""
    if not isinstance(ops, list) or not ops:
        return [{"where": "$.ops", "reason": "空でない一覧でない"}]
    problems = []
    for index, op in enumerate(ops):
        where = f"$.ops[{index}]"
        problems += [{"where": place, "reason": reason} for place, reason in op_problems(op, where, patterns)]
        hits = scan.match_json(op["data"], patterns, f"{where}.data") if isinstance(op, dict) and "data" in op else []
        problems += [{"where": hit["where"], "reason": f"認証の値によくある形（{hit['pattern']}、{hit['line']} 行目）"} for hit in hits]
    return problems


def shaped(value, patterns) -> bool:
    """Whether a value is a string with a credential shape in one of its lines."""
    return isinstance(value, str) and bool(scan.match_lines(value, patterns))


def masked(value: str, patterns) -> str:
    """A ref (or an ID) with each shaped part as `?`, and the whole as `?` when it still has a shape (record.md 「問い」)."""
    parts = value.split("/")
    joined = "/".join("?" if shaped(part, patterns) else part for part in parts) if len(parts) == 2 else value
    return "?" if shaped(joined, patterns) else joined


def fits_answer(fields: dict, question: dict, decision_id: str) -> bool:
    """record.md 「答えの形の確かめ」 but for the credential shapes, as the page's fitsShape() judges it."""
    ids = [option.get("id") for option in records(question.get("options"))]
    kind, option, note, via = (fields.get(name) for name in ("kind", "option", "note", "via"))
    picks, writes = kind in ("pick", "amend"), kind in ("amend", "text")
    option_fits = isinstance(option, str) and option in ids if picks else "option" in fields and option is None
    note_fits = isinstance(note, str) and not blank(note) if writes else "note" in fields and isinstance(note, TYPES["text?"])
    short = not isinstance(note, str) or len(note) <= NOTE_MAX
    known = isinstance(kind, str) and kind in KINDS and isinstance(via, str) and via in VIAS
    same = isinstance(fields.get("decision"), str) and fields["decision"] == decision_id
    return same and known and option_fits and note_fits and short


def same_ref(copy: dict, answer: dict, patterns) -> bool:
    """Whether an invalid answer's copy names this answer, as the page's sameRef() reads it (`?`: a shaped part)."""
    parts = copy["ref"].split("/") if isinstance(copy.get("ref"), str) else []
    values = {1: [f"{answer['by']}/{answer['id']}"], 2: [answer["by"], answer["id"]]}.get(len(parts))
    return bool(values) and all(written == value or (written == "?" and shaped(value, patterns))
                                for written, value in zip(parts, values))


def reason_of(answer: dict, question: dict, decision_id: str, listed: list[dict], patterns) -> str | None:
    """Why the answer is not used (as the page's judgedAnswers()), or None: the reason it is listed with in invalid;
    "secret" when a value it copies has a credential shape; "shape" when it fails the rest or its content is unread."""
    for copy in listed:
        if same_ref(copy, answer, patterns):
            return "secret" if copy.get("reason") == "secret" else "shape"
    fields = answer["data"]
    copied = [f"{answer['by']}/{answer['id']}", answer["by"], answer["id"], answer["updatedAt"],
              *(fields.get(name) for name in ("kind", "option", "note", "via") if fields is not None)]
    if any(shaped(value, patterns) for value in copied):
        return "secret"
    named = len(answer["by"]) <= ID_MAX and len(answer["id"]) <= ID_MAX and answer.get("time", True) is not None
    return None if named and fields is not None and fits_answer(fields, question, decision_id) else "shape"


def received(value: str) -> datetime | None:
    """An answer's server time, RFC 3339 by any python3 (µs at most, UTC if no offset, ±hhmm too, 60 s as 59), or None."""
    try:
        *parts, fraction, offset = TIME.fullmatch(value).groups()
        zone = offset if offset and offset not in "Zz" else "+00:00"
        shift = (-1 if zone[0] == "-" else 1) * timedelta(hours=int(zone[1:3]), minutes=int(zone[-2:]))
        seconds = (int(parts[5]) - (parts[5] == "60"), int((fraction or "0")[:6].ljust(6, "0")))  # a leap second as 59
        return datetime(*map(int, parts[:5]), *seconds, tzinfo=timezone(shift))
    except (AttributeError, ValueError):  # no match, or no date or offset there is
        return None


def read_question(given, keys: set) -> tuple[str, dict]:
    """The question's ID and document of an input of judge or answer, whose keys are these."""
    if not isinstance(given, dict) or set(given) != keys:
        raise InputError("標準入力が {" + ", ".join(f'"{key}"' for key in sorted(keys)) + "} の形でない")
    decision = given["decision"]
    if not (isinstance(decision, dict) and set(decision) == {"id", "data"} and isinstance(decision["id"], str)
            and isinstance(decision["data"], dict)):
        raise InputError('decision が {"id": <問いの ID>, "data": <問いの文書>} の形でない')
    if decision["data"].get("status") not in ("open", "taken", "closed"):
        raise InputError("問いの status が open・taken・closed のどれでもない")
    return decision["id"], decision["data"]


def read_answer(ref, data, decision_id: str, where: str) -> dict:
    """An answer ({"by", "id", "data"}) of a ref and the document, or null when a read gave no content (too large)."""
    parts = ref.split("/") if isinstance(ref, str) else []
    if len(parts) != 2 or not all(doc_name(part) for part in parts):
        raise InputError(f"{where} の ref が <答えた人の ID>/<答えの ID> でない")
    if not (data is None or (isinstance(data, dict) and data.get("decision") == decision_id)):
        raise InputError(f"{where} の data がこの問いの答え（decision がその ID のオブジェクトか null）でない")
    return {"by": parts[0], "id": parts[1], "data": data}


def read_judged(given) -> tuple[str, dict, list[dict], str]:
    """The question's ID and document, its answers ({"by", "id", "updatedAt", "time", "data"}) and now, as given."""
    decision_id, question = read_question(given, {"decision", "answers", "now"})
    answers, now = given["answers"], given["now"]
    if not isinstance(answers, list) or not isinstance(now, str):
        raise InputError("answers が一覧でないか、now が文字でない")
    read = []
    for index, answer in enumerate(answers):
        where = f"answers[{index}]"
        if not (isinstance(answer, dict) and set(answer) - {"version"} == {"ref", "updatedAt", "data"}
                and isinstance(answer["updatedAt"], str)):
            raise InputError(f'{where} が {{"ref", "version", "updatedAt": <文字>, "data"}} の形でない')
        found = read_answer(answer["ref"], answer["data"], decision_id, where)
        if any(found["by"] == other["by"] and found["id"] == other["id"] for other in read):
            raise InputError(f"{where} の ref がほかの答えと同じ")
        read.append({**found, "updatedAt": answer["updatedAt"], "time": received(answer["updatedAt"])})
    return decision_id, question, read, now


def records(value) -> list[dict]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def fitted(question: dict, write: dict, field: str, copies: list, cap: int, most: int) -> dict:
    """The write with the copies added to its field in order while it holds at most cap and the question with the write
    stays within most bytes; the rest counted in the field's More (measured at its largest, so counting adds no byte)."""
    write = {**write, f"{field}More": len(copies)}
    used, kept = size({**question, **write}), list(write[field])
    for copy in copies:
        grows = size(copy) + (1 if kept else 0)  # and the comma before it
        if len(kept) < cap and used + grows <= most:
            used, kept = used + grows, kept + [copy]
    return {**write, field: kept, f"{field}More": len(write[field]) + len(copies) - len(kept)}


def judge(given, patterns) -> dict:
    """The state, the copies and what to write for a question and a settled read of its answers (see the top)."""
    decision_id, question, answers, now = read_judged(given)
    listed = records(question.get("invalid"))
    reasons = [reason_of(answer, question, decision_id, listed, patterns) for answer in answers]
    more = {name: question[name] if COUNT.test(question.get(name)) else 0 for name in ("conflictsMore", "invalidMore")}
    if question["status"] != "open":
        return {"state": STATES[question["status"]], "reasons": reasons, "unused": len(listed) + more["invalidMore"],
                "adopted": question["adopted"] if isinstance(question.get("adopted"), dict) else None,
                "conflicts": records(question.get("conflicts")), "invalid": listed, **more, "write": None, "problems": []}
    first = sorted(zip(answers, reasons), key=lambda pair: (pair[0]["time"] or EPOCH, f"{pair[0]['by']}/{pair[0]['id']}"))
    copies = [{"ref": f"{answer['by']}/{answer['id']}", "by": answer["by"], **{name: answer["data"][name] for name in (
        "kind", "option", "note", "via")}, "receivedAt": answer["updatedAt"]} for answer, reason in first if reason is None]
    # invalid keeps what is listed (masked again); pending: the answers not listed yet, masked, unless their ref is there
    invalid = [{**copy, **({"ref": masked(copy["ref"], patterns)} if isinstance(copy.get("ref"), str) else {}),
                **({"by": masked(copy["by"], patterns)} if isinstance(copy.get("by"), str) else {})} for copy in listed]
    pending = []
    for answer, reason in first:
        ref = masked(f"{answer['by']}/{answer['id']}", patterns)
        if reason and not any(same_ref(copy, answer, patterns) for copy in listed) and ref not in [
                copy.get("ref") for copy in invalid + pending]:
            pending.append({"ref": ref, "by": masked(answer["by"], patterns), "receivedAt": answer["updatedAt"], "reason": reason})
    adopted = copies[0] if copies else None
    if copies:  # the adopted answer always; then the conflicts and the invalid answers that fit, the rest counted
        write = {"status": "taken", "takenAt": now, "adopted": adopted, "conflicts": [], "invalid": invalid}
        write = fitted(question, write, "conflicts", copies[1:], CONFLICTS_MAX, DOC_BYTES)
        write = fitted(question, write, "invalid", pending, INVALID_MAX, DOC_BYTES)
    else:  # only what fits besides the room kept for a taking, so that a later answer can still be taken
        write = fitted(question, {"invalid": invalid}, "invalid", pending, INVALID_MAX, DOC_BYTES - TAKING_ROOM)
    copied = {name: write.get(name, 0 if "More" in name else []) for name in ("conflicts", "conflictsMore", "invalid", "invalidMore")}
    if not copies and len(write["invalid"]) == len(listed) and write["invalidMore"] <= more["invalidMore"]:
        write = None
    problems = []
    if write is not None:  # what is to be written is checked again, by the hook's rule, and estimated with the question
        op = {"op": "update", "path": f"decisions/{decision_id}", "ifVersion": 1, "data": write}
        places = (("$.ops[0].data", "$.write"), ("$.ops[0].path", "$.decision.id"))
        for problem in write_problems([op], patterns):
            where = next((new + problem["where"][len(old):] for old, new in places if problem["where"].startswith(old)),
                         problem["where"])
            problems.append({"where": where, "reason": problem["reason"]})
        if size({**question, **write}) > DOC_BYTES:
            problems.append({"where": "$.write", "reason": f"書くと問いの文書が1文書の上限の見積もり（{DOC_BYTES} バイト）を超える"})
    return {"state": "答えあり" if copies else "未回答", "reasons": reasons, "unused": len(answers) - len(copies),
            "adopted": adopted, **copied, "write": None if problems else write, "problems": problems}


def answer_reason(given, patterns) -> dict:
    """Why the answer inbox:answer is about to write would not be used, by judge's rules, or None."""
    decision_id, question = read_question(given, {"decision", "ref", "data"})
    found = read_answer(given["ref"], given["data"], decision_id, "$")
    if found["data"] is None:
        raise InputError("data が答えの文書でない")
    listed = records(question.get("invalid"))
    return {"reason": reason_of({**found, "updatedAt": None}, question, decision_id, listed, patterns)}


def notice_text(text: str) -> str:
    """A text as the notice carries it (spec 「通知」): what does not show (HIDDEN but spaces) and ` taken out first, so
    no later step leaves :// or two spaces; runs of spaces made one; < > & and :// replaced; cut at NOTICE_MAX."""
    spaces = SPACES - {chr(0xFEFF)}  # a zero-width no-break space does not show: it is taken out, not made a space
    kept = "".join(char for char in text if char in spaces or not (char == "`" or any(
        low <= ord(char) <= high for low, high in HIDDEN)))
    line = "".join(" " if char in spaces else char for char in kept)
    line = re.sub(" {2,}", " ", line)
    for mark, replacement in NOTICE_MARKS:
        line = line.replace(mark, replacement)
    return line[:NOTICE_MAX]


def box_name_fits(name) -> bool:
    """Whether a box's name can head a notice: 1 to BOX_NAME_MAX characters, all of them as notice_text leaves them."""
    return isinstance(name, str) and 0 < len(name) <= BOX_NAME_MAX and not blank(name) and notice_text(name) == name


def is_notice(message, name: str, url: str, patterns) -> bool:
    """Whether a message is a notice of the box: its head, a text notice_text leaves as it is in code marks, a link."""
    if not isinstance(message, str) or not box_name_fits(name) or scan.match_lines(message, patterns):
        return False
    lines = message.split("\n")
    head = NOTICE_HEAD.format(name=name)
    if len(lines) != 2 or not lines[0].startswith(head + "`") or not lines[0].endswith("`"):
        return False
    part, link = lines[0][len(head) + 1:-1], lines[1]
    fits = bool(part) and not blank(part) and notice_text(part) == part
    return fits and link.startswith(url + "#") and bool(re.fullmatch(QUESTION_ID, link[len(url) + 1:]))


def notice(given, patterns) -> dict:
    """The two lines of the notice of a question, or where and why they cannot be made."""
    if not isinstance(given, dict) or set(given) != {"name", "task", "title", "url", "id"}:
        raise InputError('標準入力が {"name", "task", "title", "url", "id"} の形でない')
    task, title = given["task"], given["title"]
    if not (task is None or isinstance(task, str)) or not isinstance(title, str):
        raise InputError("task が文字か null でないか、title が文字でない")
    problems = name_check({"name": given["name"]})["problems"]
    problems += [] if HTTPS.test(given["url"]) else [{"where": "$.url", "reason": HTTPS.reason}]
    identified = isinstance(given["id"], str) and re.fullmatch(QUESTION_ID, given["id"])
    problems += [] if identified else [{"where": "$.id", "reason": "問いの ID の形でない"}]
    part = notice_text(f"{task} {title}" if task else title)
    problems += [] if part and not blank(part) else [{"where": "$.title", "reason": "通知に出せる文字が無い"}]
    if problems:
        return {"ok": False, "message": None, "problems": problems}
    message = NOTICE_HEAD.format(name=given["name"]) + f"`{part}`\n{given['url']}#{given['id']}"
    if not is_notice(message, given["name"], given["url"], patterns):
        return {"ok": False, "message": None, "problems": [{"where": "$", "reason": "認証の値によくある形がある"}]}
    return {"ok": True, "message": message, "problems": []}


def name_check(given) -> dict:
    if not isinstance(given, dict) or set(given) != {"name"}:
        raise InputError('標準入力が {"name"} の形でない')
    reason = f"受け箱の名前の決まり（{BOX_NAME_MAX} 文字以下で、通知が変えない文字だけ）に合わない"
    fits = box_name_fits(given["name"])
    return {"ok": fits, "problems": [] if fits else [{"where": "$.name", "reason": reason}]}


def main(argv: list[str]) -> int:
    try:
        if len(argv) != 1 or argv[0] not in ("write", "judge", "answer", "notice", "name"):
            raise InputError("引数が正しくない（write・judge・answer・notice・name のどれか1つだけ）")
        given, patterns = scan.read_question(), scan.load_patterns()
        if argv[0] == "write" and not (isinstance(given, dict) and set(given) == {"ops"}):
            raise InputError('標準入力が {"ops": [...]} の形でない')
        problems = write_problems(given["ops"], patterns) if argv[0] == "write" else None
        run = {"judge": judge, "answer": answer_reason, "notice": notice, "name": lambda given, _: name_check(given)}.get(argv[0])
        result = run(given, patterns) if run else {"ok": not problems, "problems": problems}
        code = 1 if result.get("problems") or result.get("reason") else 0
        output = json.dumps(result, ensure_ascii=False)
    except InputError as error:
        output, code = json.dumps({"error": str(error)}, ensure_ascii=False), 2
    except Exception as error:  # anything else that keeps the input from being read: never an exit without the JSON
        output, code = json.dumps({"error": f"入力を読めない（{type(error).__name__}）"}, ensure_ascii=False), 2
    sys.stdout.buffer.write(output.encode("utf-8", "backslashreplace") + b"\n")
    sys.stdout.flush()
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
