#!/usr/bin/env bash
# gate-lint.sh - structural checks on the gate skill itself.
#
# The gate's own doctrine is that a check with no artifact is a check that
# silently does not run. This is that artifact for the skill's maintenance
# rules. Run it after every edit to the skill.
#
# It enforces:
#   1. SKILL.md stays under the size budget (it is a runbook, not a checklist)
#   2. no checklist item exceeds the per-item byte budget
#   3. every `Read the detail section "X"` citation resolves to a real heading
#   4. checklist item numbering has no duplicates within an agent
#   5. every ledger entry has exactly one index row, and vice versa
#   6. no em dashes or en dashes anywhere in the skill
#   7. no patterns file exceeds the split threshold
#   8. no numbered item is parked below Detail Sections without a checklist entry
#
# Usage: gate-lint.sh [--quiet]
# Exit 0 clean, 1 if any check failed.

set -uo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

SKILL_MAX_BYTES="${SKILL_MAX_BYTES:-32768}"
# Item budgets, set from the post-compaction distribution (median 332B, p90 863B).
# A plain item is capped below the "full case history" shape that caused the bloat
# (the original oversized items ran 1500-2000B of narrative). A MERGED hazard class
# earns more room, because its sub-bullets are the dialect list that makes one item
# cover what four used to, and that content is the point. LEAD caps the item's
# opening statement either way, so a merged item cannot bloat its own preamble.
ITEM_MAX_BYTES="${ITEM_MAX_BYTES:-1400}"
ITEM_MAX_MERGED_BYTES="${ITEM_MAX_MERGED_BYTES:-4000}"
ITEM_LEAD_MAX_BYTES="${ITEM_LEAD_MAX_BYTES:-1100}"
PATTERNS_MAX_BYTES="${PATTERNS_MAX_BYTES:-81920}"
QUIET=0
[[ "${1:-}" == "--quiet" ]] && QUIET=1

export ROOT SKILL_MAX_BYTES ITEM_MAX_BYTES ITEM_MAX_MERGED_BYTES ITEM_LEAD_MAX_BYTES PATTERNS_MAX_BYTES QUIET

python3 - <<'PY'
import os, re, sys, glob

ROOT = os.environ['ROOT']
SKILL_MAX = int(os.environ['SKILL_MAX_BYTES'])
ITEM_MAX  = int(os.environ['ITEM_MAX_BYTES'])
ITEM_MERGED_MAX = int(os.environ['ITEM_MAX_MERGED_BYTES'])
LEAD_MAX  = int(os.environ['ITEM_LEAD_MAX_BYTES'])
PAT_MAX   = int(os.environ['PATTERNS_MAX_BYTES'])
QUIET     = os.environ['QUIET'] == '1'

fails, warns = [], []
def fail(c, m): fails.append((c, m))
def warn(c, m): warns.append((c, m))
def ok(c, m):
    if not QUIET: print(f"  ok    {c}: {m}")

skill_path = os.path.join(ROOT, 'SKILL.md')
ref_glob   = sorted(glob.glob(os.path.join(ROOT, 'reference', '*.md')))
all_md     = [skill_path] + ref_glob

# --- 1. SKILL.md size budget ------------------------------------------------
n = os.path.getsize(skill_path)
if n > SKILL_MAX:
    fail('size', f"SKILL.md is {n} bytes, over the {SKILL_MAX} budget by {n-SKILL_MAX}. "
                 "Move a check into its patterns file, or merge it into an existing hazard class.")
else:
    ok('size', f"SKILL.md {n} bytes (budget {SKILL_MAX}, {SKILL_MAX-n} spare)")

# --- 2. per-item byte budget + 4. duplicate numbering -----------------------
item_re = re.compile(r'^(\d+)\. ', re.M)
for f in ref_glob:
    base = os.path.basename(f)
    if not base.startswith('patterns-agent'):
        continue
    txt = open(f).read()
    m = re.search(r'^## Checklist\s*$', txt, re.M)
    if not m:
        continue
    end = re.search(r'^## Detail Sections\s*$', txt[m.end():], re.M)
    chunk = txt[m.end(): m.end() + (end.start() if end else len(txt))]

    starts = [(mm.start(), int(mm.group(1))) for mm in item_re.finditer(chunk)]
    seen, dups = {}, []
    oversize, leadover = [], []
    for i, (pos, num) in enumerate(starts):
        stop = starts[i+1][0] if i+1 < len(starts) else len(chunk)
        body = chunk[pos:stop].strip()
        if num in seen:
            dups.append(num)
        seen[num] = True
        # retired placeholders are exempt from the size budget by construction
        if '*(retired' in body:
            continue
        # A merged hazard class is an item with sub-bullets listing its dialects.
        sub = re.search(r'^\s+- ', body, re.M)
        cap = ITEM_MERGED_MAX if sub else ITEM_MAX
        lead = len(body[:sub.start()]) if sub else len(body)
        if len(body) > cap:
            oversize.append((num, len(body), cap))
        if lead > LEAD_MAX:
            leadover.append((num, lead))
    if dups:
        fail('numbering', f"{base}: duplicate item number(s) {sorted(set(dups))}")
    else:
        ok('numbering', f"{base}: {len(starts)} items, no duplicates")
    if oversize:
        detail = ', '.join(f"item {a} ({b}B > {c}B)" for a, b, c in sorted(oversize, key=lambda x: -x[1])[:6])
        more = '' if len(oversize) <= 6 else f" (+{len(oversize)-6} more)"
        fail('item-size', f"{base}: {len(oversize)} item(s) over budget: {detail}{more}. "
                          "Move the narrative into the item's detail section.")
    else:
        ok('item-size', f"{base}: all items within budget ({ITEM_MAX}B plain / {ITEM_MERGED_MAX}B merged)")

    # --- 8. items parked below Detail Sections with no checklist entry -------
    # Repeating an item's full text under its own detail heading is the
    # convention here and is fine. A numbered, bold-titled block whose number
    # has NO checklist item is not: triggers.py slices only the checklist
    # region and the budget and duplicate checks above measure only that
    # region, so such an item is never gated, never budgeted, and invisible to
    # an agent scanning the checklist, while still reading like one. Agent 7
    # carried three of these in a prior run; the promotion that fixed them is the
    # remedy this check enforces.
    if end:
        det_txt = txt[m.end() + end.start():]
        parked = {int(mm.group(1)) for mm in re.finditer(r'^(\d+)\. \*\*', det_txt, re.M)}
        orphans = sorted(parked - set(seen))
        if orphans:
            fail('parked-items', f"{base}: detail-section item(s) {orphans} have no checklist entry, "
                                 "so they are never sliced, never budgeted, and never read as items. "
                                 "Add a compact checklist item citing the detail section.")
        else:
            ok('parked-items', f"{base}: {len(parked)} detail-section item number(s) all have checklist entries")
    if leadover:
        detail = ', '.join(f"item {a} ({b}B)" for a, b in sorted(leadover, key=lambda x: -x[1])[:6])
        fail('item-lead', f"{base}: {len(leadover)} item(s) whose opening statement exceeds {LEAD_MAX}B: "
                          f"{detail}. Split the statement into sub-bullets or shorten it.")

# --- 3. detail-section citations resolve ------------------------------------
heads = set()
for f in ref_glob:
    for line in open(f):
        if line.startswith('## '):
            heads.add(line[3:].strip())
refs = {}
cite_re = re.compile(r'Read the detail sections?((?:\s*"[^"]+"(?:\s*,|\s*and)?)+)')
for f in all_md:
    flat = re.sub(r'\s+', ' ', open(f).read())
    for mm in cite_re.finditer(flat):
        for q in re.findall(r'"([^"]+)"', mm.group(1)):
            refs.setdefault(q, set()).add(os.path.basename(f))
missing = {k: v for k, v in refs.items() if k not in heads}
if missing:
    for k, v in sorted(missing.items()):
        fail('xref', f"unresolved detail section {k!r} cited in {sorted(v)}")
else:
    ok('xref', f"all {len(refs)} detail-section citations resolve")

# --- 5. ledger index parity -------------------------------------------------
led = os.path.join(ROOT, 'reference', 'escaped-defects.md')
if os.path.exists(led):
    lines = open(led).read().split('\n')
    try:
        istart = next(i for i, l in enumerate(lines) if l.startswith('## Index'))
        iend   = next(i for i, l in enumerate(lines[istart+1:], istart+1) if l.strip() == '---')
    except StopIteration:
        istart = iend = None
    if istart is None:
        fail('ledger', "escaped-defects.md has no '## Index' section")
    else:
        entry_dates, index_dates = {}, {}
        for l in lines:
            mm = re.match(r'^## (20\d\d-\d\d-\d\d)', l)
            if mm:
                entry_dates[mm.group(1)] = entry_dates.get(mm.group(1), 0) + 1
        for l in lines[istart:iend]:
            mm = re.match(r'^- (20\d\d-\d\d-\d\d)', l)
            if mm:
                index_dates[mm.group(1)] = index_dates.get(mm.group(1), 0) + 1
        ne, ni = sum(entry_dates.values()), sum(index_dates.values())
        bad = []
        for d in sorted(set(entry_dates) | set(index_dates)):
            e, i = entry_dates.get(d, 0), index_dates.get(d, 0)
            if e != i:
                bad.append(f"{d}: {e} entries vs {i} index rows")
        if bad:
            fail('ledger', f"index/entry mismatch ({ne} entries, {ni} rows): " + '; '.join(bad))
        else:
            ok('ledger', f"{ne} entries, {ni} index rows, every date balances")

# --- 6. no em/en dashes -----------------------------------------------------
dash_hits = []
# Every text file the skill ships, not just markdown and shell. The Python
# helpers, the trigger table and the README are all prose surfaces too, and the
# rule is absolute.
dash_scan = (all_md
             + sorted(glob.glob(os.path.join(ROOT, 'scripts', '*.sh')))
             + sorted(glob.glob(os.path.join(ROOT, 'scripts', '*.py')))
             + sorted(glob.glob(os.path.join(ROOT, 'tests', '*.sh')))
             + sorted(glob.glob(os.path.join(ROOT, 'reference', '*.json')))
             + [p for p in [os.path.join(ROOT, 'README.md')] if os.path.exists(p)])
for f in dash_scan:
    for ln, line in enumerate(open(f, encoding='utf-8'), 1):
        if any(ord(ch) in (0x2014, 0x2013) for ch in line):
            dash_hits.append(f"{os.path.basename(f)}:{ln}")
if dash_hits:
    fail('dashes', f"{len(dash_hits)} line(s) contain em/en dashes: {', '.join(dash_hits[:8])}"
                   + ('' if len(dash_hits) <= 8 else ' ...'))
else:
    ok('dashes', "no em or en dashes")

# --- 7. patterns file split threshold ---------------------------------------
big = [(os.path.basename(f), os.path.getsize(f)) for f in ref_glob
       if os.path.basename(f).startswith('patterns-agent') and os.path.getsize(f) > PAT_MAX]
if big:
    for b, s in big:
        warn('split', f"{b} is {s}B, over the {PAT_MAX}B split threshold. "
                      "Split it like patterns-agent2 (a -part2 continuation with a pointer at the top).")
else:
    ok('split', f"all patterns files under {PAT_MAX}B")

# --- report -----------------------------------------------------------------
print()
for c, m in warns: print(f"  WARN  {c}: {m}")
for c, m in fails: print(f"  FAIL  {c}: {m}")
print()
if fails:
    print(f"gate-lint: {len(fails)} failure(s), {len(warns)} warning(s)")
    sys.exit(1)
print(f"gate-lint: clean ({len(warns)} warning(s))")
PY
