#!/usr/bin/env python3
"""Diff the Go CONTRACT surface between two revisions, by set arithmetic.

Agent 6 surfaces 1 through 4 (config and settings schema, REST response
fields, DB columns, CLI flags) all reduce to the same question: which names,
types and defaults that existed in the base revision no longer exist, or now
mean something different, in this one. That is computable. The agent currently
reads the diff and reasons about it, which is both expensive and exactly the
kind of enumeration a reader skips over.

What it reports, per changed Go file, base versus head:

  removed-field     a struct field that existed and no longer does
  removed-tag       a field that had a yaml/json/koanf/mapstructure key and
                    no longer does. Every existing config.yaml or client
                    payload using that key now silently loads as the zero value.
  renamed-tag       the same field's wire key changed. A rename is a removal
                    plus an addition as far as existing data is concerned.
  retyped-field     the Go type changed, so previously-serialized data may no
                    longer unmarshal
  changed-default   a flag or literal default changed, which silently alters
                    behaviour for every user who never set it
  removed-flag      a CLI flag that existed and no longer does
  tag-convention    (Agent 5 item 17) an ADDED field whose tag casing diverges
                    from its siblings in the same struct

That last one is the 2026-07-24 escaped defect: a new settings section shipped
a camelCase json tag while its own yaml key, the generated schema, the docs
and every sibling used lowercase. Every mechanical guard in that repo is keyed
on the yaml tag, so the json tag was wrong and everything stayed green.

What this deliberately does NOT do: decide whether a break is acceptable.
Whether a removed key has an alias, whether a rename ships a migration, and
whether an additive change regresses the user experience are all judgment, and
they stay with the agent. This produces the enumeration the judgment operates
on, which is the same division of labour i18n-check.sh uses.

Usage:
  contract_diff.py [base]     default base: HEAD
  contract_diff.py --json
"""

import argparse
import json
import os
import re
import subprocess
import sys


def sh(args, cwd=None):
    try:
        p = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=120)
        return p.returncode, p.stdout, p.stderr
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        return 127, "", ""


TAG_KEYS = ("yaml", "json", "koanf", "mapstructure", "toml", "gorm", "db")

TYPE_LINE = re.compile(r"^\s*type\s+(\w+)\s+struct\s*\{")
# FieldName Type `tags`   with the tag block optional.
FIELD_LINE = re.compile(r"^\s*([A-Z]\w*)\s+([^\s`/]+(?:\s*[^\s`/]+)*?)\s*(?:`([^`]*)`)?\s*(?://.*)?$")
TAG_PAIR = re.compile(r'(\w+):"([^"]*)"')

# pflag / cobra registration: name is the 2nd arg, default the 3rd.
FLAG_CALL = re.compile(
    r"\.(?:(String|Bool|Int|Int64|Uint|Float64|Duration|StringSlice|IntSlice)"
    r"(?:Var)?(?:P)?)\(\s*(?:&[\w.]+\s*,\s*)?\"([^\"]+)\"\s*,\s*(?:\"[^\"]*\"|[^,]+)\s*,")
FLAG_WITH_DEFAULT = re.compile(
    r"\.(?:(?:String|Bool|Int|Int64|Uint|Float64|Duration|StringSlice|IntSlice)"
    r"(?:Var)?(?:P)?)\(\s*(?:&[\w.]+\s*,\s*)?\"([^\"]+)\"\s*,\s*(?:\"[^\"]*\"\s*,\s*)?"
    r"([^,]+?)\s*,\s*\"")


def parse_go(text):
    """-> ({struct.field: {type, tags}}, {flagname: default})

    A deliberately shallow parser. It tracks `type X struct {` and brace depth,
    which is enough for tag and field extraction and cannot be confused by
    method bodies. Anything it fails to parse simply does not appear, and a
    field missing from BOTH sides produces no finding, so the failure mode is
    a missed report rather than a false one.
    """
    fields, flags = {}, {}
    struct = None
    depth = 0
    for line in text.split("\n"):
        stripped = line.strip()
        if struct is None:
            m = TYPE_LINE.match(line)
            if m:
                struct, depth = m.group(1), 1
                continue
        else:
            depth += line.count("{") - line.count("}")
            if depth <= 0:
                struct = None
                continue
            if not stripped or stripped.startswith("//"):
                continue
            m = FIELD_LINE.match(line)
            if m:
                fname, ftype, tagtxt = m.group(1), m.group(2).strip(), m.group(3) or ""
                tags = {k: v for k, v in TAG_PAIR.findall(tagtxt) if k in TAG_KEYS}
                fields["%s.%s" % (struct, fname)] = {"type": ftype, "tags": tags,
                                                     "raw": stripped[:160]}
                continue
        for m in FLAG_WITH_DEFAULT.finditer(line):
            flags[m.group(1)] = m.group(2).strip()
        for m in FLAG_CALL.finditer(line):
            flags.setdefault(m.group(2), "")
    return fields, flags


FINDINGS = []


def add(kind, severity, path, detail, note):
    FINDINGS.append({"kind": kind, "severity": severity, "file": path,
                     "detail": detail, "note": note})


def compare(path, base_txt, head_txt):
    bf, bfl = parse_go(base_txt)
    hf, hfl = parse_go(head_txt)

    for key, bv in bf.items():
        hv = hf.get(key)
        if hv is None:
            # Only interesting when it carried a wire contract; a removed
            # unexported-ish internal field is refactoring, not a break.
            if bv["tags"]:
                add("removed-field", "High", path,
                    "%s (was %s, tags %s)" % (key, bv["type"], bv["tags"]),
                    "Every stored value under this key now loads as the zero value. "
                    "Needs an alias, a migration, or a documented break.")
            continue
        if hv["type"] != bv["type"]:
            add("retyped-field", "High", path,
                "%s: %s -> %s" % (key, bv["type"], hv["type"]),
                "Existing serialized data (config file, DB row, API payload) may no "
                "longer unmarshal into the new type.")
        for tk in TAG_KEYS:
            b, h = bv["tags"].get(tk), hv["tags"].get(tk)
            if b and not h:
                add("removed-tag", "High", path, "%s: %s tag %r removed" % (key, tk, b),
                    "The wire key is the contract with every existing file and client. "
                    "Removing it orphans their values silently.")
            elif b and h and b != h:
                bkey, hkey = b.split(",")[0], h.split(",")[0]
                if bkey != hkey:
                    add("renamed-tag", "High", path,
                        "%s: %s key %r -> %r" % (key, tk, bkey, hkey),
                        "A rename is a removal plus an addition for existing data. Old key "
                        "keeps loading as the zero value unless an alias exists.")
                else:
                    # Same key, different options. omitempty and omitzero are NOT
                    # equivalent: omitempty never omits a struct, omitzero does, so
                    # a field that always appeared can start disappearing.
                    add("changed-tag-options", "Medium", path,
                        "%s: %s tag %r -> %r (key unchanged)" % (key, tk, b, h),
                        "Serialization options changed, so which values appear on the "
                        "wire changed. Confirm existing clients tolerate the new shape.")

    # Agent 5 item 17: a NEW field whose tag casing diverges from its siblings.
    added = [k for k in hf if k not in bf and hf[k]["tags"]]
    for key in added:
        struct = key.split(".")[0]
        sibs = [v for k, v in hf.items()
                if k.split(".")[0] == struct and k != key and v["tags"]]
        if len(sibs) < 2:
            continue
        for tk in TAG_KEYS:
            mine = hf[key]["tags"].get(tk)
            if not mine:
                continue
            sib_vals = [s["tags"][tk] for s in sibs if tk in s["tags"]]
            if len(sib_vals) < 2:
                continue
            def style(v):
                if v.islower():
                    return "lower"
                if "_" in v:
                    return "snake"
                if v[:1].islower() and any(c.isupper() for c in v):
                    return "camel"
                return "other"
            sib_styles = {style(v) for v in sib_vals}
            if len(sib_styles) == 1 and style(mine) not in sib_styles:
                add("tag-convention", "Medium", path,
                    "%s: new %s tag %r is %s, all %d siblings are %s"
                    % (key, tk, mine, style(mine), len(sib_vals), sib_styles.pop()),
                    "Every mechanical guard is usually keyed on ONE encoder, so a "
                    "divergent tag on another encoder passes every check while making "
                    "the API response inconsistent with the schema and the docs.")

    for name, bdef in bfl.items():
        if name not in hfl:
            add("removed-flag", "High", path, "flag %r removed" % name,
                "Scripts and unit files passing this flag now fail to start.")
        elif bdef and hfl[name] and bdef != hfl[name]:
            add("changed-default", "High", path,
                "flag %r default %s -> %s" % (name, bdef, hfl[name]),
                "Users who never set this flag inherit the new behaviour silently.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base", nargs="?", default="HEAD")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    rc, root, _ = sh(["git", "rev-parse", "--show-toplevel"])
    if rc != 0:
        sys.stderr.write("contract_diff: not a git repo\n")
        sys.exit(2)
    root = root.strip()

    rc, out, err = sh(["git", "-c", "core.quotepath=false", "diff", args.base,
                       "--no-renames", "--name-status"], cwd=root)
    if rc != 0:
        sys.stderr.write("contract_diff: git diff against %r failed: %s\n"
                         % (args.base, (err or "").strip()[:200]))
        sys.exit(2)
    # name-status, not name-only: a DELETED file is the most severe contract
    # break there is, and it has to be told apart from an unreadable one.
    changed = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        status, path = parts[0][:1], parts[-1]
        if path.endswith(".go") and not path.endswith("_test.go"):
            changed.append((status, path))
    files = [p for _, p in changed]

    for status, f in changed:
        rc, base_txt, _ = sh(["git", "show", "%s:%s" % (args.base, f)], cwd=root)
        if rc != 0:
            continue  # added in this changeset, so nothing to break
        if status == "D":
            # Compare against nothing. Every field, tag and flag the file
            # carried is reported removed, which is what deleting it did.
            compare(f, base_txt, "")
            continue
        try:
            head_txt = open(os.path.join(root, f), encoding="utf-8", errors="replace").read()
        except OSError as e:
            sys.stderr.write("contract_diff: cannot read %s (%s); treating as DELETED "
                             "rather than skipping it\n" % (f, e.__class__.__name__))
            compare(f, base_txt, "")
            continue
        compare(f, base_txt, head_txt)

    if args.json:
        print(json.dumps({"base": args.base, "files_compared": len(files),
                          "findings": FINDINGS}, indent=2))
        return

    print("=" * 78)
    print("CONTRACT DIFF vs %s   %d Go file(s) compared" % (args.base, len(files)))
    print("=" * 78)
    print()
    if not FINDINGS:
        print("No contract-surface change detected in struct tags, field types or")
        print("CLI flags. Agent 6 surfaces 5 and 6 (changed logic, primitive swaps)")
        print("are NOT covered here and still need the agent.")
        print()
        return

    order = {"High": 0, "Medium": 1, "Low": 2}
    for fnd in sorted(FINDINGS, key=lambda x: (order.get(x["severity"], 9), x["file"])):
        print("  [%s] %s  %s" % (fnd["severity"], fnd["kind"], fnd["file"]))
        print("        %s" % fnd["detail"])
        print("        %s" % fnd["note"])
        print()
    print("=" * 78)
    print("%d finding(s). These are the ENUMERATION, not the verdict: whether a break"
          % len(FINDINGS))
    print("is acceptable (alias present? migration shipped? additive but still a UX")
    print("regression?) stays with Agent 6, as do surfaces 5 and 6.")
    print("=" * 78)


if __name__ == "__main__":
    main()
