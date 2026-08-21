#!/usr/bin/env python3
"""Slice each agent's patterns file down to what this changeset can actually hit.

Why this exists
---------------
Every agent reads its whole patterns file, every round. Measured on this skill:

    agent 2  38,466 tokens (both parts)      agent 7  14,770
    agent 3  22,587 tokens (both parts)      agent 6   6,792
    agent 5  15,204                          agent 8   6,573

A `small` changeset with everything dispatched reads about 115k tokens of
checklist BEFORE a single diff line. A `large` one shards Tier A across up to
6 bundles, so agents 1+2+3 cost 6 x 64,748, roughly 388k per round, up to 3
rounds. That dwarfs the code under review.

Most of it cannot apply. Agent 2 item 41 is about shell snippets. Item 27 is
about scanning a nullable DB column. Item 23 is about filesystem walks. A
three-file Go handler change can hit none of them, and the agent still reads
every word.

The contract (this is the part that matters)
--------------------------------------------
Suppression is FAIL-OPEN and deterministic, the same guarantee scope.sh gives
for file selection. Specifically:

  * An item is suppressed ONLY when it is explicitly classified `gated` in
    reference/triggers.json AND either none of its trigger patterns appear
    anywhere in the changed files or the diff, or its `requires` clause is
    contradicted by a KNOWN repository fact.
  * An item nobody classified is ALWAYS live. Adding a checklist item without
    touching this file costs coverage nothing.
  * Classes `always` and the security/data-loss items are never suppressible.
  * Any error at all (missing manifest, unreadable file, bad regex, failed
    discovery) yields the UNSLICED file. Degrading to full cost is always
    preferred to degrading coverage.

The `requires` clause is what keeps a precondition-dependent hazard portable
instead of forcing it to be deleted. "Configuration captured at construction
goes stale" is a real High-severity defect in a repo that reloads config at
runtime, and not a defect at all in one that does not; the item states the
hazard and `requires` states the precondition. It is the only fail-closed
mechanism here, so it suppresses on a known contradicting value and nothing
else: unknown, absent, malformed and discovery-failed all leave the item live.

Detail sections are sliced too, because that is where the tokens are: agent 2's
checklist is about 15KB of its 154KB. A section is dropped only when it is
cited exclusively by suppressed items, or when the only languages it contains
fenced examples for are absent from the changeset. Both are computed from the
file itself, so there is no second table to keep in sync.

Every slice writes a header stating the item count kept, the count suppressed,
and the trigger that was absent for each, so the agent's mandated
"checklist items loaded" line stays auditable and a wrong suppression is
visible in the report rather than silent.

Usage:
  triggers.py --scope /tmp/gate-scope.json --out /tmp/gate-checklists [--base REF]
  triggers.py --audit          validate the trigger table against the patterns files
  triggers.py --stats          show what would be sliced, without writing
"""

import argparse
import json
import os
import re
import subprocess
import sys

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REF_DIR = os.path.join(SKILL_DIR, "reference")
TRIGGER_FILE = os.path.join(REF_DIR, "triggers.json")

# Extension to language, for both changeset flavour and fenced-block matching.
EXT_LANG = {
    ".go": "go", ".s": "go", ".S": "go",
    ".rs": "rust",
    ".ts": "ts", ".tsx": "ts", ".js": "ts", ".jsx": "ts", ".mjs": "ts", ".cjs": "ts",
    ".svelte": "svelte", ".vue": "svelte", ".html": "svelte",
    ".css": "css", ".scss": "css",
    ".sh": "bash", ".bash": "bash",
    ".sql": "sql",
    ".yml": "yaml", ".yaml": "yaml",
    ".py": "python",
}
FENCE_ALIAS = {
    "go": "go", "golang": "go",
    "rust": "rust", "rs": "rust",
    "ts": "ts", "typescript": "ts", "js": "ts", "javascript": "ts", "tsx": "ts",
    "svelte": "svelte", "html": "svelte",
    "css": "css", "scss": "css",
    "bash": "bash", "sh": "bash", "shell": "bash", "console": "bash",
    "sql": "sql", "yaml": "yaml", "yml": "yaml", "json": "yaml",
    "python": "python", "py": "python",
}


def sh(args, cwd=None):
    try:
        p = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=120)
        return p.returncode, p.stdout, p.stderr
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        return 127, "", ""


def _refuse_symlink(path, what):
    """Fixed /tmp paths are shared-namespace paths: any local user can
    pre-create one as a symlink and redirect this read or write somewhere else.
    The paths themselves are part of the documented runbook, so harden the
    access instead of renaming them."""
    if os.path.islink(path):
        sys.stderr.write("triggers: refusing to use %s %r because it is a symlink.\n"
                         % (what, path))
        sys.exit(2)


def _safe_write(path, data):
    """Write without following a symlink at the destination."""
    _refuse_symlink(path, "output file")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    flags |= getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(data)


# ---------------------------------------------------------------------------
# changeset facts
# ---------------------------------------------------------------------------

def load_changeset(scope_path, base, only_files=None):
    """Return (paths, blob, languages, diff_empty), or None on any failure,
    meaning 'slice nothing', because a wrong changeset picture is worse than no
    slice. `diff_empty` lets a caller distinguish "the changeset does not
    contain this construct" from "there was no diff to look at", which are the
    same suppression and completely different bugs.

    `only_files` restricts the picture to one bundle. That is where most of the
    saving lives: gate shards Tier A per bundle, and a bundle is ~8 files of ONE
    area, so a datastore bundle triggers none of the shell, frontend or
    filesystem-walk items that the whole changeset collectively does. Slicing
    against the union of every changed file gives each shard the union of every
    area's checklist, which is close to no slice at all."""
    rc, root, _ = sh(["git", "rev-parse", "--show-toplevel"])
    if rc != 0:
        return None
    root = root.strip()

    paths = []
    if only_files:
        paths = list(only_files)
    elif scope_path and os.path.exists(scope_path):
        _refuse_symlink(scope_path, "scope manifest")
        try:
            data = json.load(open(scope_path, encoding="utf-8"))
            paths = [f["path"] for f in data.get("files", []) if f.get("reviewable")]
        except (OSError, json.JSONDecodeError, KeyError, TypeError):
            paths = []
    # Mirror scope.sh Phase 1 semantics: an explicit base wins, else staged
    # changes if any exist, else the working tree. A bare `git diff` sees only
    # UNSTAGED changes, so a fully-staged changeset produced an empty path list
    # and the slicer quietly did nothing at all.
    # Shared resolver. Resolving this locally is what produced the worst
    # coverage hole this tool has had: on a committed branch every local
    # resolver returned an empty range, so the blob carried no diff and every
    # trigger keyed on an ADDED line was suppressed while the tool printed a
    # large saving.
    rng, rng_why, _ = _discover_mod().resolve_range(root, base)
    if rng is None:
        sys.stderr.write("triggers: %s; refusing to slice (fail-open).\n" % rng_why)
        return None

    if not paths and not only_files:
        rc, out, _ = sh(["git", "-c", "core.quotepath=false", "diff"] + rng +
                        ["--no-renames", "--name-only"], cwd=root)
        if rc != 0:
            return None
        paths = [p for p in out.splitlines() if p]
    if not paths:
        return None

    # The blob is the full content of every changed file plus the diff itself.
    # Full content matters: a wiring gap is an absence, and several triggers key
    # on surrounding context the diff does not show.
    chunks = []
    rc, diff, _ = sh(["git", "-c", "core.quotepath=false", "diff"] + rng +
                     ["--no-renames", "-U3", "--"] + paths, cwd=root)
    if rc != 0:
        # Several triggers key on diff lines only (items 38 and 39 fire on an
        # ADDED comment, `^\+\s*//`). With no diff those never match, so a git
        # failure would suppress exactly those items while everything else
        # looked normal. Refuse to slice instead of slicing on partial input.
        sys.stderr.write("triggers: git diff failed; refusing to slice (fail-open), "
                         "agents get the full patterns files.\n")
        return None
    diff_empty = not diff.strip()
    if diff:
        chunks.append(diff)
    unreadable = []
    for p in paths:
        fp = os.path.join(root, p)
        try:
            if os.path.getsize(fp) < 2_000_000:
                chunks.append(open(fp, encoding="utf-8", errors="replace").read())
            else:
                unreadable.append(p)
        except OSError:
            unreadable.append(p)

    # ANY unreadable file means the blob is incomplete, so every content trigger
    # that keys on that file's contents misses and its items are suppressed for
    # a reason that has nothing to do with the changeset. That is fail-CLOSED,
    # the exact opposite of this file's stated contract.
    #
    # This used to tolerate partial reads and only refuse when NOTHING was
    # readable, which left the 90%-unreadable case silently suppressing most of
    # the checklist. The all-unreadable case is easy to hit by accident (running
    # with --files from the wrong working directory produced a 13-of-41 slice
    # that printed a 43% saving and was a coverage hole); the partial case is
    # harder to hit and identical in kind.
    if unreadable:
        sys.stderr.write(
            "triggers: %d of %d named file(s) could not be read from %s (%s). "
            "The trigger blob would be incomplete, so refusing to slice "
            "(fail-open); agents get the full patterns files.\n"
            % (len(unreadable), len(paths), root, ", ".join(unreadable[:3])))
        return None
    blob = "\n".join(chunks)

    langs = set()
    for p in paths:
        ext = os.path.splitext(p)[1]
        if ext in EXT_LANG:
            langs.add(EXT_LANG[ext])
    return paths, blob, langs, diff_empty


# ---------------------------------------------------------------------------
# patterns file parsing
# ---------------------------------------------------------------------------

ITEM_RE = re.compile(r"^(\d+)\. ", re.M)
CITE_RE = re.compile(r'Read the detail sections?((?:\s*"[^"]+"(?:\s*,|\s*and)?)+)')


def split_file(text):
    """-> (preamble, checklist_text, details_text).

    A `-part2` continuation file has no `## Checklist`; it is detail sections
    all the way down. Returning the whole file as preamble made it unsliceable,
    which quietly exempted 77,041 bytes of agent 2 and 43,469 of agent 3 from
    every measurement. Those files are half the agent's bytes, so treat a
    missing checklist as "detail-only" rather than "unsliceable".
    """
    m = re.search(r"^## Checklist\s*$", text, re.M)
    if not m:
        d = re.search(r"^## Detail Sections\s*$", text, re.M)
        if d:
            return text[:d.start()], "", text[d.start():]
        first = re.search(r"^## ", text, re.M)
        if first:
            return text[:first.start()], "", text[first.start():]
        return text, "", ""
    pre = text[:m.start()]
    rest = text[m.end():]
    d = re.search(r"^## Detail Sections\s*$", rest, re.M)
    if not d:
        return pre, rest, ""
    return pre, rest[:d.start()], rest[d.start():]


def parse_items(chunk):
    """-> [(number, body_text)] in file order."""
    starts = [(mm.start(), int(mm.group(1))) for mm in ITEM_RE.finditer(chunk)]
    out = []
    for i, (pos, num) in enumerate(starts):
        stop = starts[i + 1][0] if i + 1 < len(starts) else len(chunk)
        out.append((num, chunk[pos:stop]))
    return out


def parse_sections(details):
    """-> [(title, full_text)] for each `## ` heading under Detail Sections."""
    lines = details.split("\n")
    idx = [i for i, ln in enumerate(lines) if ln.startswith("## ")]
    out = []
    for k, i in enumerate(idx):
        j = idx[k + 1] if k + 1 < len(idx) else len(lines)
        out.append((lines[i][3:].strip(), "\n".join(lines[i:j])))
    return out


def cited_sections(body):
    names = set()
    flat = re.sub(r"\s+", " ", body)
    for mm in CITE_RE.finditer(flat):
        for q in re.findall(r'"([^"]+)"', mm.group(1)):
            names.add(q)
    return names


def section_languages(text):
    langs = set()
    for m in re.finditer(r"^```([A-Za-z]+)", text, re.M):
        a = FENCE_ALIAS.get(m.group(1).lower())
        if a:
            langs.add(a)
    return langs


# Words too common to distinguish one hazard from another. Anything here is
# ignored when building a section's topic keywords, so a section whose only
# vocabulary is generic keeps itself alive rather than being dropped.
STOP = set("""
the a an and or not but for of in on to at by is are was were be been being with
from into over under this that these those it its as if then else when while do
does did done can could should would may might must shall will new old use used
using code file files line lines func function method value values type types
return returns error errors err nil true false test tests case cases check checks
one two three all any each every only same other another when what which why how
go golang string int bool byte struct interface map slice array pointer package
import const var defer range make len cap append copy print printf sprintf
example bad good note flag flags item items agent section detail read write
data set get put post call calls caller callers name names path paths
""".split())

# A section survives when ANY of its keywords appears in the changeset, so the
# bar is deliberately low. Sections whose vocabulary is entirely generic keep
# every keyword filtered out by STOP, land on an empty keyword set, and are
# therefore never dropped.
def section_keywords(title, text):
    kws = set()
    # Package-qualified symbols in fenced code are the sharpest signal:
    # os.Create, sql.NullString, http.Transport, audiotemp.UniquePath.
    for m in re.finditer(r"\b([a-z][a-z0-9_]{2,})\.([A-Z]\w{2,})\b", text):
        kws.add(m.group(1))
        kws.add(m.group(2))
    # Distinctive words from the heading. A heading names the hazard, so it
    # carries the topic even when the body is prose.
    for w in re.findall(r"[A-Za-z][A-Za-z0-9_-]{3,}", title):
        lw = w.lower()
        if lw not in STOP:
            kws.add(w)
    return {k for k in kws if k.lower() not in STOP and len(k) > 3}


def represented_languages(sections):
    """Every language this agent's detail sections carry a fenced example for.

    The language criterion in section_applies() drops a section whose examples
    are all in languages absent from the changeset. That is only sound when the
    file has examples in the changeset's language SOMEWHERE: if it has none, the
    criterion drops nearly every section and replaces them with nothing, so it
    is measuring the file's coverage of the language rather than the section's
    relevance to the changeset.

    Measured when Rust was added: 307 detail sections across the patterns files,
    0 of them carrying a Rust example. Enabling the criterion for a Rust
    changeset on that corpus would have dropped 206 sections and reported the
    difference as a saving, which is the same hole the trigger dialects were
    just fixed for one layer up. So the criterion switches itself off for a
    language the file cannot speak, and switches back on by itself as examples
    in that language get added.
    """
    langs = set()
    for _title, stext in sections:
        langs |= section_languages(stext)
    return langs


def section_applies(title, text, blob, langs):
    """-> (keep, reason_if_dropped).

    Two independent gates, both computed from the section itself so there is no
    second table to drift:

      language  a section whose fenced examples are ALL in languages absent from
                the changeset cannot apply to it.
      topic     a section with a narrow vocabulary, none of which appears
                anywhere in the changed files, is about a hazard this code does
                not contain.

    Both fail open. No fences means no language verdict; no distinctive
    vocabulary means no topic verdict.
    """
    sl = section_languages(text)
    if sl and langs and not (sl & langs):
        return False, "languages %s absent" % ",".join(sorted(sl))
    kws = section_keywords(title, text)
    if len(kws) >= 3:
        for k in kws:
            if re.search(r"\b%s\b" % re.escape(k), blob, re.I):
                return True, None
        return False, "no keyword hit (%s...)" % ", ".join(sorted(kws)[:4])
    return True, None


# ---------------------------------------------------------------------------
# trigger evaluation
# ---------------------------------------------------------------------------

def load_triggers():
    try:
        return json.load(open(TRIGGER_FILE, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


_FACTS = None


def load_facts():
    """Discovered repository facts, once per process. Any failure yields {},
    which makes every `requires` clause pass: unknown must never suppress."""
    global _FACTS
    if _FACTS is None:
        try:
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            import discover
            _FACTS = discover.load()
        except Exception:
            _FACTS = {}
    return _FACTS


def _discover_mod():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import discover
    return discover


try:
    MISSING = _discover_mod().MISSING
except Exception:                      # discovery unavailable: nothing resolves
    MISSING = object()


def resolve_fact(path, facts):
    """Resolve a dotted fact path like `config_reload.present` against the fact
    set. Returns MISSING when any hop is absent.

    Delegates to discover.py so the walk and the FACT_PATHS declaration the
    audit validates against cannot drift apart. Two copies of this were the
    obvious next instance of the duplicated-logic hazard seen eight times.
    """
    try:
        return _discover_mod().resolve_path(facts, path)
    except Exception:
        return MISSING


def _matches(actual, expected):
    if expected == "nonempty":
        return bool(actual)
    if expected == "empty":
        return not actual
    return actual == expected


def requires_ok(spec, facts):
    """-> (ok, reason_if_suppressed).

    A `requires` clause gates an item on the repository's discovered shape,
    which is how a hazard that only exists under a precondition stays portable:
    "config captured at construction goes stale" is a real defect in a project
    that reloads config at runtime and a non-issue in one that does not.

    This is the ONLY fail-closed mechanism in the slicer, so it is deliberately
    narrow. It suppresses solely on a KNOWN value that contradicts the
    requirement. An unknown fact, an absent fact, a discovery failure or a
    malformed clause all leave the item live, exactly like every other path
    through this file."""
    req = spec.get("requires")
    if not req or not isinstance(req, dict):
        return True, None
    for path, expected in req.items():
        actual = resolve_fact(path, facts)
        if actual is MISSING or actual is None:
            continue  # unknown never suppresses
        if not _matches(actual, expected):
            return False, "repo fact %s is %r, item applies when %r" % (
                path, actual, expected)
    return True, None


def trigger_hit(spec, paths, blob, facts=None, diff_empty=False):
    """True when the item is live. Any malformed spec returns True."""
    ok, why = requires_ok(spec, facts if facts is not None else {})
    if not ok:
        return False, why
    # A `requires`-only item has no content or path trigger to hit. Passing the
    # precondition IS the trigger; falling through to the loops below would
    # suppress it for having matched nothing, which inverts the whole clause.
    if not spec.get("paths") and not spec.get("content"):
        return True, None
    try:
        for rx in spec.get("paths", []):
            cr = re.compile(rx)
            if any(cr.search(p) for p in paths):
                return True, None
        for rx in spec.get("content", []):
            if re.search(rx, blob):
                return True, None
    except re.error:
        return True, None
    absent = spec.get("content", []) + spec.get("paths", [])
    # Distinguish "the changeset does not contain this" from "there was no diff
    # to look at". They are the same suppression and completely different bugs,
    # and conflating them cost a reporter a misdiagnosis: diff-keyed items were
    # filed as a trigger-table fault when the real cause was an empty range one
    # script over. Say which it was.
    if diff_empty and any(rx.lstrip("(?m)").startswith("^\\+") or "^\\+" in rx
                          for rx in spec.get("content", [])):
        return False, ("THE DIFF WAS EMPTY, so this item's added-line trigger "
                       "could not match. This is NOT a statement about the "
                       "changeset. Check the review range.")
    return False, "no changed file or diff line matches %s" % ", ".join(absent[:3])


# ---------------------------------------------------------------------------
# slicing
# ---------------------------------------------------------------------------

AGENT_FILES = {
    "1": ["patterns-agent1.md"],
    "2": ["patterns-agent2.md", "patterns-agent2-part2.md"],
    "3": ["patterns-agent3.md", "patterns-agent3-part2.md"],
    "4": ["patterns-agent4.md"],
    "5": ["patterns-agent5.md"],
    "6": ["patterns-agent6.md"],
    "7": ["patterns-agent7.md"],
    "8": ["patterns-agent8.md"],
    "9": ["patterns-agent9.md", "patterns-agent9-rust.md", "patterns-agent9-ts.md"],
}


def slice_agent(agent, files, triggers, paths, blob, langs, facts=None,
                diff_empty=False):
    """-> (sliced_text, stats). Returns None when there is nothing to slice.

    Two passes, deliberately. An agent's checklist lives in part 1 and half its
    detail sections live in part 2, so a per-file pass cannot know whether a
    part-2 section is cited by a live part-1 item. Slicing each file in
    isolation would drop sections a live item explicitly asked for.
    """
    table = triggers.get(agent, {})
    facts = facts if facts is not None else {}
    kept_items, dropped_items, dropped_secs = [], [], []
    orig_bytes = 0
    parsed = []

    # --- pass 1: read every file, decide which items are live ---------------
    live_cites, all_cites = set(), set()
    for fname in files:
        fp = os.path.join(REF_DIR, fname)
        try:
            text = open(fp, encoding="utf-8").read()
        except OSError:
            continue
        orig_bytes += len(text)
        pre, checklist, details = split_file(text)
        items = parse_items(checklist) if checklist else []
        live_bodies = []
        for num, body in items:
            all_cites |= cited_sections(body)
            spec = table.get(str(num))
            if not spec or spec.get("class") != "gated":
                live_bodies.append(body)
                live_cites |= cited_sections(body)
                kept_items.append(num)
                continue
            hit, absent = trigger_hit(spec, paths, blob, facts, diff_empty)
            if hit:
                live_bodies.append(body)
                live_cites |= cited_sections(body)
                kept_items.append(num)
            else:
                dropped_items.append((num, absent))
        parsed.append((fname, pre, checklist, details, live_bodies, text))

    if not parsed:
        return None, None

    # --- pass 2: emit, using the agent-wide citation sets --------------------
    out_parts = []
    for fname, pre, checklist, details, live_bodies, text in parsed:
        if not checklist and not details:
            out_parts.append(text)
            continue

        parts = [pre.rstrip(), ""]
        if checklist:
            parts += ["## Checklist", "", "".join(live_bodies).rstrip(), ""]

        if details:
            secs = parse_sections(details)
            # Fail-open on language: if this file carries no example in ANY of
            # the changeset's languages, the language criterion cannot tell
            # relevance from absence, so it is disabled rather than allowed to
            # drop everything. See represented_languages().
            sec_langs = represented_languages(secs)
            lang_view = langs if (langs & sec_langs) else set()
            if checklist:
                parts += ["---", "", "## Detail Sections", ""]
            for title, stext in secs:
                if title == "Detail Sections":
                    continue
                # Cited by a live item: keep unconditionally. The item asked for
                # it by name, which outranks any heuristic.
                if title in live_cites:
                    parts += [stext.rstrip(), ""]
                    continue
                if title in all_cites:
                    dropped_secs.append(title)
                    continue
                keep, _why = section_applies(title, stext, blob, lang_view)
                if not keep:
                    dropped_secs.append(title)
                    continue
                parts += [stext.rstrip(), ""]
        out_parts.append("\n".join(parts))

    body = "\n\n".join(out_parts)
    stats = {
        "agent": agent,
        "kept": sorted(set(kept_items)),
        "dropped": dropped_items,
        "orig_bytes": orig_bytes,
        "new_bytes": len(body),
        "dropped_sections": dropped_secs,
    }
    return body, stats


HEADER = """<!-- SLICED CHECKLIST, generated by scripts/triggers.py -->

**This is a slice of `{files}` for THIS changeset, not the whole file.**

{kept} of {total} checklist items are live. {ndrop} were suppressed: either no
changed file and no diff line contains the construct they fire on, or a
discovered repository fact contradicts their precondition. Suppression is
deterministic and fail-open: an unclassified item is always kept, an unknown
repository fact never suppresses, and any error yields the full file.

Report your checklist-loaded line as: **{kept} items loaded (sliced from {total};
{ndrop} suppressed as inapplicable)**. If a suppressed item below looks like it
SHOULD apply to this changeset, say so in your report. That is a bug in the
trigger table and it needs to be visible, not worked around.

{droplist}
---

"""


def render_header(stats, files):
    total = len(stats["kept"]) + len(stats["dropped"])
    if stats["dropped"]:
        rows = "\n".join(
            "- item %s: %s" % (n, a or "no reason recorded")
            for n, a in sorted(stats["dropped"]))
        droplist = "Suppressed items:\n\n" + rows + "\n"
    else:
        droplist = "No items were suppressed.\n"
    return HEADER.format(files=", ".join(files), kept=len(stats["kept"]),
                         total=total, ndrop=len(stats["dropped"]), droplist=droplist)


# ---------------------------------------------------------------------------
# modes
# ---------------------------------------------------------------------------

def do_audit():
    """Every item named in the trigger table must exist in the patterns file.
    A stale number means an item was renumbered and is now gated by accident."""
    triggers = load_triggers()
    problems, ngated, ntotal = [], 0, 0
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import discover
        known_facts = set(discover.FACT_PATHS)
    except Exception as exc:
        problems.append("cannot import discover.py to validate `requires` "
                        "clauses: %s" % exc)
        known_facts = set()
    for agent, files in AGENT_FILES.items():
        nums = set()
        for fname in files:
            fp = os.path.join(REF_DIR, fname)
            if not os.path.exists(fp):
                continue
            _, checklist, _ = split_file(open(fp, encoding="utf-8").read())
            nums |= {n for n, _ in parse_items(checklist)}
        ntotal += len(nums)
        table = triggers.get(agent, {})
        for k, spec in table.items():
            if k.startswith("_"):
                continue  # documentation keys
            if not k.isdigit():
                problems.append("agent %s: non-numeric key %r" % (agent, k))
                continue
            if int(k) not in nums:
                problems.append(
                    "agent %s: trigger for item %s but that item does not exist "
                    "(renumbered? it would be gated by accident)" % (agent, k))
            if spec.get("class") == "gated":
                ngated += 1
                if not spec.get("content") and not spec.get("paths") \
                        and not spec.get("requires"):
                    problems.append("agent %s item %s: gated with no trigger patterns" % (agent, k))
                # A typo'd fact path resolves to MISSING, which fails open, so
                # the item stays live and the gate silently does nothing. That
                # is the safe direction and an invisible bug, which is exactly
                # the pair this audit exists to separate.
                req = spec.get("requires")
                if req is not None and not isinstance(req, dict):
                    # requires_ok() ignores a malformed clause at runtime, which
                    # leaves the item silently ungated. The audit is where that
                    # has to surface; iterating it instead walked a string
                    # character by character and reported each char as a fact.
                    problems.append(
                        "agent %s item %s: `requires` must be an object, got %s"
                        % (agent, k, type(req).__name__))
                    req = {}
                for path in (req or {}):
                    # The FULL dotted path, not just its first segment. A typo in
                    # a nested key (`config_reload.is_present`) resolves to
                    # missing and fails open, so the item stays live forever and
                    # the gate silently does nothing.
                    if path not in known_facts:
                        problems.append(
                            "agent %s item %s: requires unknown fact path %r. "
                            "It would fail open and never gate anything. "
                            "Known paths: %s"
                            % (agent, k, path, ", ".join(sorted(known_facts))))
    for p in problems:
        print("FAIL " + p)
    if problems:
        return 1
    print("triggers: %d items across %d agents, %d gated, %d always-live, table consistent"
          % (ntotal, len(AGENT_FILES), ngated, ntotal - ngated))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scope", default="/tmp/gate-scope.json")
    ap.add_argument("--out", default="/tmp/gate-checklists")
    ap.add_argument("--base", default=None)
    ap.add_argument("--audit", action="store_true")
    ap.add_argument("--stats", action="store_true")
    ap.add_argument("--files", default=None,
                    help="comma-separated file list: slice for ONE bundle rather than "
                         "the whole changeset. Use this when sharding Tier A.")
    ap.add_argument("--agents", default=None,
                    help="comma-separated agent numbers to slice (default: all)")
    args = ap.parse_args()

    if args.audit:
        sys.exit(do_audit())

    only = [f.strip() for f in args.files.split(",") if f.strip()] if args.files else None
    cs = load_changeset(args.scope, args.base, only)
    if cs is None:
        print("triggers: no changeset detected. Agents read the FULL patterns files.")
        print("This is the fail-open path and it is correct, just not cheap.")
        return
    paths, blob, langs, diff_empty = cs
    facts = load_facts()
    triggers = load_triggers()
    if not triggers:
        print("triggers: reference/triggers.json missing or unreadable.")
        print("Agents read the FULL patterns files (fail-open).")
        return

    if not args.stats:
        _refuse_symlink(args.out, "output directory")
        os.makedirs(args.out, exist_ok=True)

    if diff_empty and paths:
        print("!" * 78)
        print("WARNING: %d file(s) named but the DIFF IS EMPTY." % len(paths))
        print("Every trigger keyed on an added line will be suppressed, and that")
        print("suppression says nothing about the changeset. Check the review")
        print("range (scope.sh prints it) before trusting any saving below.")
        print("!" * 78)
        print()
    print("=" * 78)
    print("CHECKLIST SLICING   %d changed file(s), languages: %s"
          % (len(paths), ", ".join(sorted(langs)) or "none detected"))
    print("=" * 78)
    print()
    print("%-7s %-9s %-9s %-8s %s" % ("AGENT", "ITEMS", "BYTES", "SAVED", "OUTPUT"))
    print("%-7s %-9s %-9s %-8s %s" % ("-" * 7, "-" * 9, "-" * 9, "-" * 8, "-" * 30))

    tot_o = tot_n = 0
    wanted = {a.strip() for a in args.agents.split(",")} if args.agents else None
    for agent, files in sorted(AGENT_FILES.items()):
        if wanted and agent not in wanted:
            continue
        body, stats = slice_agent(agent, files, triggers, paths, blob, langs,
                                  facts, diff_empty)
        if body is None:
            continue
        header = render_header(stats, files) if stats["kept"] or stats["dropped"] else ""
        full = header + body
        tot_o += stats["orig_bytes"]
        tot_n += len(full)
        pct = 0 if not stats["orig_bytes"] else \
            100 - int(100 * len(full) / stats["orig_bytes"])
        dest = os.path.join(args.out, "agent%s.md" % agent)
        if not args.stats:
            _safe_write(dest, full)
        print("%-7s %-9s %-9s %-8s %s"
              % (agent,
                 "%d/%d" % (len(stats["kept"]), len(stats["kept"]) + len(stats["dropped"])),
                 "%dk->%dk" % (stats["orig_bytes"] // 1024, len(full) // 1024),
                 "%d%%" % pct,
                 dest if not args.stats else "(stats only)"))

    print()
    saved = tot_o - tot_n
    print("Total %dk -> %dk, saved %dk (~%d tokens) per full dispatch round."
          % (tot_o // 1024, tot_n // 1024, saved // 1024, saved // 4))
    print()
    print("Hand each agent its own file. Suppression is fail-open: an unclassified")
    print("item is always kept, and any error yields the unsliced file. Tell each")
    print("agent to flag a suppressed item that looks like it should have applied.")


if __name__ == "__main__":
    main()
