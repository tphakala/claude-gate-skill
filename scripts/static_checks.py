#!/usr/bin/env python3
"""Deterministic gate checks: the ones a matcher can decide without a model.

Companion to scope.sh and i18n-check.sh, and built on the same contract. It
DECIDES nothing that needs judgment. Each finding carries a confidence:

  decided    the construct is the defect. Fix it. No triage needed, no reading
             of surrounding code required to know it is wrong.
  candidate  the construct is where the defect lives WHEN it is one. The agent
             still triages. Same role i18n-check.sh's `identical` list plays.

Splitting those two is the whole point. A tool that emits only candidates just
moves the reading cost around; a tool that claims everything is decided
manufactures false positives the fix wave then acts on, which the ledger says
is already the gate's largest defect source.

Scope is the CHANGED files, taken from git, so a clean repo produces no output
and cost scales with the diff rather than the tree.

Usage:
  static_checks.py [--base REF] [--all] [--json] [--only ID,ID]

Exit: always 0. Findings are input to triage, not a gate verdict of their own.
"""

import argparse
import json
import os
import re
import subprocess
import sys

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

DECIDED = "decided"
CANDIDATE = "candidate"


def sh(args, cwd=None):
    try:
        p = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=120)
        return p.returncode, p.stdout, p.stderr
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError) as e:
        return 127, "", str(e)


def repo_root():
    rc, out, _ = sh(["git", "rev-parse", "--show-toplevel"])
    if rc != 0:
        sys.stderr.write("static_checks: not a git repo\n")
        sys.exit(2)
    return out.strip()


def changed_files(base, want_all, root):
    """-> list of changed paths that exist on disk.

    Every git call here is rc-checked. An unchecked one turns any git failure
    (bad ref, timeout, no git) into an empty list, which prints "no changed
    files, nothing to scan" and reads exactly like a clean changeset. That is
    the same defect review caught in contract_diff.py, and it was sitting in
    this file's primary entry path.
    """
    if want_all:
        rc, out, err = sh(["git", "ls-files"], cwd=root)
        if rc != 0:
            sys.stderr.write("static_checks: git ls-files failed: %s\n" % (err or "").strip()[:200])
            sys.exit(2)
        return [f for f in out.splitlines()
                if f and os.path.exists(os.path.join(root, f))]
    # Shared resolver: see discover.resolve_range. A locally-resolved empty
    # range on a committed branch made this scan zero files and print
    # "no changed files, nothing to scan", which reads as a clean changeset.
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import discover
        rng, why, _ = discover.resolve_range(root, base)
        if rng is None:
            sys.stderr.write("static_checks: %s\n" % why)
            return []
    except Exception as e:
        # Fall back to the PREVIOUS semantics (staged, else working tree), not to
        # the working tree alone: bare `git diff` misses a fully-staged
        # changeset, which is the same empty-scan-reads-as-clean hole this
        # resolver exists to close. Loud, because a silent degrade here is
        # indistinguishable from a clean repo.
        sys.stderr.write("static_checks: range resolution failed (%s: %s); "
                         "falling back to staged-else-worktree\n"
                         % (type(e).__name__, e))
        if base:
            rng = [base]
        else:
            rc, _, _ = sh(["git", "diff", "--cached", "--quiet"], cwd=root)
            rng = ["HEAD"] if rc == 1 else []
    rc, out, err = sh(
        ["git", "-c", "core.quotepath=false", "diff"] + rng + ["--no-renames", "--name-only"],
        cwd=root,
    )
    if rc != 0:
        sys.stderr.write("static_checks: git diff %s failed: %s\n"
                         % (" ".join(rng) or "(worktree)", (err or "").strip()[:200]))
        sys.exit(2)
    return [f for f in out.splitlines() if f and os.path.exists(os.path.join(root, f))]


def astgrep_bin():
    for b in ("ast-grep", "sg"):
        rc, _, _ = sh([b, "--version"])
        if rc == 0:
            return b
    return None


SG = None  # resolved at run time

# Checks whose matcher is ast-grep. Without the binary they return zero findings,
# which is indistinguishable from a clean result unless it is recorded as a skip.
# Keep in sync with the sg_find / sg_rule call sites; tests/run-tests.sh asserts
# each of these ids is defined, so a rename here cannot silently drop one.
AST_DEPENDENT_CHECKS = (
    "ctx-err-collapsed", "deepequal-in-time-file", "discarded-teardown",
    "dst-unsafe-day-math", "in-place-artifact-write", "log-sprintf-eager",
    "per-call-http-client", "truncate-24h-utc",
    "rust-in-place-artifact-write", "rust-partial-cmp-unwrap",
    "rust-systemtime-unwrap",
)


def _sg_parse(out):
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        return []
    return [(m.get("file", ""),
             m.get("range", {}).get("start", {}).get("line", 0) + 1,
             (m.get("lines") or "").strip())
            for m in data]


def sg_find(pattern, lang, files, root):
    """Run ast-grep with a bare pattern. Returns [(relpath, line1based, text)].

    Only safe for patterns that parse standalone. Several Go expressions do NOT:
    tree-sitter-go needs a statement context, so `$T.Truncate(24 * time.Hour)`
    parses to an ERROR node and silently matches nothing forever. Use sg_rule()
    for those. tests/run-tests.sh asserts every pattern here actually fires, so
    a silently-dead matcher fails the suite instead of passing the gate.
    """
    if not SG or not files:
        return []
    rc, out, _ = sh([SG, "run", "-p", pattern, "-l", lang, "--json=compact"] + files, cwd=root)
    if rc not in (0, 1) or not out.strip():
        return []
    return _sg_parse(out)


def sg_rule(context, selector, lang, files, root):
    """Run ast-grep with a context/selector rule, for patterns that need a
    surrounding construct to parse. `context` is a complete, parseable snippet
    containing the pattern; `selector` names the node kind to actually match."""
    if not SG or not files:
        return []
    import tempfile
    rule = ("id: gate\nlanguage: %s\nseverity: warning\nmessage: gate\n"
            "rule:\n  pattern:\n    context: %s\n    selector: %s\n"
            % (lang, json.dumps(context), selector))
    fd, path = tempfile.mkstemp(suffix=".yml")
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(rule)
        rc, out, _ = sh([SG, "scan", "-r", path, "--json=compact"] + files, cwd=root)
        if rc not in (0, 1) or not out.strip():
            return []
        return _sg_parse(out)
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


TAG_RX = None


def iter_tags(txt):
    """Yield (tagtext, offset) for markup tags, treating {...} as opaque.

    A naive <[^>]*> truncates at the first `>` inside a Svelte expression, and
    every handler is an arrow function, so `onmouseenter={() => show()}` cuts
    the tag in half and every attribute after it becomes invisible. That turned
    a correct control in the fixtures into a false positive.
    """
    i, n = 0, len(txt)
    while i < n:
        if txt[i] != "<":
            i += 1
            continue
        if i + 1 < n and not (txt[i + 1].isalpha() or txt[i + 1] == "/"):
            i += 1
            continue
        j = i + 1
        depth = 0
        quote = None
        while j < n:
            c = txt[j]
            if quote:
                if c == quote:
                    quote = None
            elif c in "\"'":
                quote = c
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
            elif c == ">" and depth <= 0:
                break
            j += 1
        if j >= n:
            return
        yield txt[i:j + 1], i
        i = j + 1


def grep_lines(files, root, pattern, flags=0):
    """Plain per-line regex over files. Used where ast-grep has no parser
    (.svelte) or where the construct is not syntactic (prose, class strings)."""
    rx = re.compile(pattern, flags)
    hits = []
    for f in files:
        p = os.path.join(root, f)
        try:
            with open(p, encoding="utf-8", errors="replace") as fh:
                for i, line in enumerate(fh, 1):
                    if rx.search(line):
                        hits.append((f, i, line.strip()[:200]))
        except OSError:
            continue
    return hits


def by_ext(files, exts):
    return [f for f in files if os.path.splitext(f)[1].lower() in exts]


def not_test(files):
    return [f for f in files
            if not f.endswith("_test.go")
            and not re.search(r"\.(test|spec)\.[cm]?[jt]sx?$", f)]


def only_test(files):
    return [f for f in files if f.endswith("_test.go")]


# ---------------------------------------------------------------------------
# findings
# ---------------------------------------------------------------------------

FINDINGS = []
SKIPPED = []


def add(check, item, confidence, severity, file, line, text, message):
    FINDINGS.append({
        "check": check,
        "agent_item": item,
        "confidence": confidence,
        "severity": severity,
        "file": file,
        "line": line,
        "snippet": text,
        "message": message,
    })


def skip(check, why):
    """Record a check that deliberately did not run, and why.

    Same three-valued contract verify.sh uses, for the same reason: a check that
    did not run is not a check that passed, and a report has to be able to say
    which it was. Without this a discovery-gated check would be indistinguishable
    from one that ran and found nothing."""
    SKIPPED.append({"check": check, "why": why})


_FACTS = None


def discover_facts():
    """Repository shape, discovered once per process.

    Reads GATE_DISCOVER_JSON when the gate run has already discovered, so a full
    dispatch pays for discovery once rather than once per script."""
    global _FACTS
    if _FACTS is None:
        try:
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            import discover
            _FACTS = discover.load()
        except Exception as e:  # discovery must never take the checks down
            sys.stderr.write("static_checks: discovery unavailable (%s: %s); "
                             "discovery-gated checks will be SKIPPED, not guessed\n"
                             % (type(e).__name__, e))
            _FACTS = {}
    return _FACTS


# ---------------------------------------------------------------------------
# Go checks
# ---------------------------------------------------------------------------

def go_checks(files, root):
    go = by_ext(files, {".go"})
    if not go:
        return
    src = not_test(go)
    tests = only_test(go)

    # A2 item 22c. ctx.Err() != nil is three-valued and this collapses it to
    # two, burying DeadlineExceeded. Confirmed escaped defect (2026-07-20).
    for f, ln, tx in sg_find("$CTX.Err() != nil", "go", go, root):
        add("ctx-err-collapsed", "A2-22c", CANDIDATE, "High", f, ln, tx,
            "ctx.Err() is three-valued. This branch treats DeadlineExceeded and Canceled "
            "identically. If only cancellation is meant, use errors.Is(ctx.Err(), context.Canceled); "
            "grep upward for context.WithTimeout on the path supplying this ctx.")

    # A2 item 8b. Truncate works in UTC, so this is never local midnight.
    for f, ln, tx in sg_rule("func f() { _ = $T.Truncate(24 * time.Hour) }",
                             "call_expression", "go", go, root):
        add("truncate-24h-utc", "A2-8b", DECIDED, "High", f, ln, tx,
            "Truncate(24*time.Hour) yields UTC midnight, not the day boundary in any other zone. "
            "Extract calendar components on value.In(loc) instead.")

    # A2 item 8a. DST-unsafe day arithmetic.
    for ctx in ("func f() { _ = $N * 24 * time.Hour }",
                "func f() { _ = 24 * time.Hour * $N }"):
        for f, ln, tx in sg_rule(ctx, "binary_expression", "go", go, root):
            add("dst-unsafe-day-math", "A2-8a", CANDIDATE, "Medium", f, ln, tx,
                "N*24h is not a calendar day across a DST transition. Use AddDate(0,0,N) when this "
                "is a date boundary. Not a finding when the value is a genuine duration.")

    # A3 item 10. fmt.Sprintf allocates even when the level is disabled.
    for lvl in ("Debug", "Info", "Warn", "Error"):
        for f, ln, tx in sg_rule("func f() { $L.%s(fmt.Sprintf($$$A)) }" % lvl,
                                 "call_expression", "go", go, root):
            add("log-sprintf-eager", "A3-10", DECIDED, "Low", f, ln, tx,
                "fmt.Sprintf runs even when the level is disabled. Use the ...f variant "
                "(log.%sf) so formatting is lazy." % lvl.lower())

    # A2 item 19. OS-specific error-string classification.
    for f, ln, tx in grep_lines(go, root, r'"signal: killed"|exit status 13[79]|"exit status 143"'):
        add("os-specific-error-string", "A2-19", CANDIDATE, "Medium", f, ln, tx,
            "Classifying an error by an OS-specific string or exit code is unreliable across "
            "platforms. Check the portable signal first (ctx.Err(), errors.Is, a typed error).")

    # A2 item 6. Fixed temp suffix: two concurrent writers share one path.
    for f, ln, tx in grep_lines(src, root, r'\+\s*"\.(temp|tmp)"'):
        add("fixed-temp-suffix", "A2-6", CANDIDATE, "High", f, ln, tx,
            "A temp path built by concatenating a fixed suffix collides between concurrent "
            "writers; the loser's rename fails and the artifact is lost. Use a unique temp path "
            "(os.CreateTemp or the project's audiotemp helper) then rename.")

    # A2 item 6. In-place write of a consumer-visible artifact.
    for pat in ("os.Create($P)", "os.WriteFile($P, $$$)"):
        for f, ln, tx in sg_find(pat, "go", src, root):
            add("in-place-artifact-write", "A2-6", CANDIDATE, "Medium", f, ln, tx,
                "Writing straight to the serving path lets a reader see a partial file and leaves "
                "a corrupt artifact if the process dies mid-write. Needs temp+fsync+rename WHEN the "
                "artifact is consumer-visible. Not a finding for scratch files or append-only logs.")

    # A1. A transport per request defeats keep-alive and leaks goroutines.
    for pat in ("&http.Transport{$$$}", "&http.Client{$$$}"):
        for f, ln, tx in sg_find(pat, "go", src, root):
            add("per-call-http-client", "A1-6", CANDIDATE, "Medium", f, ln, tx,
                "Each http.Transport owns a connection pool and background goroutines. A finding "
                "only when this is inside a handler, loop, or per-call helper; fine at package "
                "scope or built once at startup.")

    # A2 item 18. ORDER BY a non-unique column with no tiebreaker.
    order_rx = r'\.Order\(\s*"([^"]+)"'
    for f, ln, tx in grep_lines(src, root, order_rx):
        m = re.search(order_rx, tx)
        if not m:
            continue
        cols = m.group(1).lower()
        last = cols.split(",")[-1].strip()
        if not last or re.match(r"^(id|.*\.id|.*_id)\b", last):
            continue
        if re.search(r"(_at|date|time|count|confidence|name|score)", cols):
            add("order-no-tiebreaker", "A2-18", CANDIDATE, "High", f, ln, tx,
                "ORDER BY a non-unique key has no total order, so LIMIT/OFFSET pages silently skip "
                "and duplicate rows. Append a unique tiebreaker (\", id DESC\"). Not a finding if "
                "the key is already unique or no consumer observes the order.")

    # A2 item 8f. reflect.DeepEqual sees the monotonic reading and the loc
    # pointer, so it compares two time.Time that .Equal calls equal.
    def _reads(path):
        try:
            return open(os.path.join(root, path), encoding="utf-8", errors="replace").read()
        except OSError:
            return ""

    time_files = [f for f in go
                  if re.search(r'^\s*("time"|\w+\s+"time")', _reads(f), re.M)]
    for f, ln, tx in sg_find("reflect.DeepEqual($A, $B)", "go", time_files, root):
        add("deepequal-in-time-file", "A2-8f", CANDIDATE, "Medium", f, ln, tx,
            "This file imports time. reflect.DeepEqual on a time.Time compares the monotonic "
            "reading and the loc pointer too, so it fails for values .Equal calls equal. "
            "Confirm neither operand is or contains a time.Time.")

    # A7 item 13. A discarded Close in teardown masks the leak it should catch.
    for pat in ("_ = $X.Close()", "_ = $X.Stop()", "_ = $X.Shutdown($$$)"):
        for f, ln, tx in sg_find(pat, "go", tests, root):
            add("discarded-teardown", "A7-13", DECIDED, "Low", f, ln, tx,
                "A discarded teardown error in a test masks handle, lock and fd leaks that later "
                "surface as flakiness. Use assert.NoError(t, x.Close()) (assert, not require, so it "
                "does not Goexit from the cleanup goroutine).")

    # A7 item 12. An absolute wall-clock bound measures the runner, not the code.
    for f, ln, tx in grep_lines(tests, root,
                                r'assert\.(Less|LessOrEqual)\(\s*t\s*,\s*\w*([Ee]lapsed|[Dd]uration|[Tt]ook)'):
        add("wallclock-upper-bound", "A7-12", CANDIDATE, "Medium", f, ln, tx,
            "An absolute duration upper bound measures CPU load, -race and syscall cost, not "
            "correctness. Assert the result, or downgrade to t.Logf. Carve-out: an injected fake "
            "clock, or a generous CI-safe bound with a documented reason.")


# ---------------------------------------------------------------------------
# Rust checks
# ---------------------------------------------------------------------------

# A Rust integration test or benchmark is a DIRECT child of `tests/` or
# `benches/` at a crate root. Matching any path containing `tests/` would also
# claim this repo's own `tests/fixtures/*.rs`, and a crate that groups its
# integration tests under `tests/integration/` gets treated as source, which
# over-fires the source checks rather than under-firing them.
RS_TESTPATH = re.compile(r"(^|/)(tests|benches)/[^/]+\.rs$")

# std::sync guards are NOT held across an await safely; tokio::sync's are.
# Distinguishing them is the whole check, so match the import rather than the
# bare type name.
STD_SYNC_RE = re.compile(
    r"use\s+std::sync::[^;]*\b(Mutex|RwLock)\b|\bstd::sync::(Mutex|RwLock)\b")


def _read(root, path):
    try:
        with open(os.path.join(root, path), encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def rust_checks(files, root):
    rs = by_ext(files, {".rs"})
    if not rs:
        return
    src = [f for f in rs if not RS_TESTPATH.search(f)]

    text = {f: _read(root, f) for f in rs}

    # A2 item 4. A std::sync guard is not Send, so holding one across an await
    # either fails to compile in a spawned task or, in a single-threaded or
    # LocalSet context, deadlocks the executor. tokio::sync::Mutex exists for
    # exactly this and is the fix.
    await_std_lock = [f for f in src
                      if "async fn" in text[f] and STD_SYNC_RE.search(text[f])
                      and ".await" in text[f]]
    for f, ln, tx in grep_lines(await_std_lock, root, r"\.(lock|read|write)\(\)"):
        add("rust-std-lock-in-async", "A2-4", CANDIDATE, "High", f, ln, tx,
            "This file has an async fn, an .await and a std::sync guard. A std guard held "
            "across an await point is not Send and stalls or deadlocks the executor. Confirm "
            "this guard is dropped before any .await; if it is not, use tokio::sync::Mutex.")

    # A2 item 4. Blocking the executor thread outright.
    blocking = [f for f in src if "async fn" in text[f]]
    for f, ln, tx in grep_lines(
            blocking, root,
            r"\bthread::sleep\(|reqwest::blocking|\.blocking_(send|recv|lock|read|write)\("):
        add("rust-blocking-call-in-async", "A2-4", CANDIDATE, "High", f, ln, tx,
            "A blocking call in a file with async fns stalls the whole executor thread, not "
            "just this task. Use the async equivalent (tokio::time::sleep, the non-blocking "
            "client) or move it to spawn_blocking. Not a finding if this call is only "
            "reachable from a sync entry point.")

    # A2 item 18. partial_cmp is None for NaN, so this panics on the first one.
    # The construct IS the defect: a total order built out of a partial one.
    for pat in ("$A.partial_cmp($B).unwrap()", "$A.partial_cmp($B).expect($M)"):
        for f, ln, tx in sg_find(pat, "rust", rs, root):
            add("rust-partial-cmp-unwrap", "A2-18", DECIDED, "High", f, ln, tx,
                "partial_cmp returns None for NaN, so this panics on the first NaN rather "
                "than ordering it. Use total_cmp for floats, or handle None explicitly.")

    # A2 item 8. SystemTime is not monotonic. duration_since returns Err when
    # the wall clock has moved backwards, which NTP does routinely.
    for f, ln, tx in sg_find("$T.duration_since($E).unwrap()", "rust", rs, root):
        add("rust-systemtime-unwrap", "A2-8", CANDIDATE, "Medium", f, ln, tx,
            "duration_since returns Err when the wall clock moved backwards, so this panics "
            "on an NTP step. Only SystemTime returns a Result here; Instant does not. Use "
            "unwrap_or_default, or Instant for elapsed time. Not a finding in a short-lived "
            "CLI where a panic is an acceptable outcome.")

    # A2 item 18. Ordering on a non-unique key with no tiebreaker. `.then` and
    # `then_with` are the Rust spelling of the secondary key, so a comparator
    # that has one is not a finding.
    # The whole sort CALL, not one line of it. Rust comparators wrap constantly,
    # and a per-line read got both directions wrong: a key on the continuation
    # line was never seen (missed hazard), and a `.then_with` tiebreaker on the
    # continuation line was never seen either (false positive on correct code).
    # The suffix is MANDATORY. `.sort()` and `.sort_unstable()` take T: Ord,
    # which is a total order by definition, so they can never be this defect;
    # matching them made `names.sort()` a High finding.
    sort_rx = re.compile(r"\.sort(_unstable)?(_by|_by_key)\(")

    def _code_only(line):
        """Paren depth must count CODE parens. Counting the raw line let an
        unmatched paren in a trailing comment swallow later lines (hiding a real
        hazard) and one inside a string literal break the read early (flagging
        correct code). Same blanking the unsafe scanner below already uses."""
        out = re.sub(r'"(?:[^"\\]|\\.)*"', '""', line)
        return re.sub(r"//.*$", "", out)

    for f in rs:
        lines = text[f].split("\n")
        for i, line in enumerate(lines):
            if not sort_rx.search(line):
                continue
            # Read to paren balance, with a generous cap: a comparator whose
            # tiebreaker sits past the cap reads as having none.
            tx, depth = "", 0
            for j in range(i, min(i + 40, len(lines))):
                tx += " " + lines[j].strip()
                code = _code_only(lines[j])
                depth += code.count("(") - code.count(")")
                if depth <= 0:
                    break
            tx = tx.strip()[:400]
            ln = i + 1
            if re.search(r"\.then(_with)?\(|\bcmp::Reverse\b", tx):
                continue
            # A tuple key ending in a unique field IS a total order, and the Go
            # sibling `order-no-tiebreaker` has always carried this guard.
            if re.search(r"\bid\b", tx):
                continue
            if not re.search(r"(_at|_time|date|time|count|name|score|created|updated|priority)",
                             tx, re.I):
                continue
            add("rust-sort-no-tiebreaker", "A2-18", CANDIDATE, "High", f, ln, tx,
                "Sorting on a non-unique key gives no total order, so equal keys come back in an "
                "arbitrary order that changes between runs and between sort implementations. "
                "Chain a unique secondary key with .then_with(...). Not a finding if the key is "
                "already unique or no consumer observes the order.")

    # A2 item 6. Writing straight to the serving path.
    for pat in ("File::create($P)", "fs::write($P, $$$D)"):
        for f, ln, tx in sg_find(pat, "rust", src, root):
            add("rust-in-place-artifact-write", "A2-6", CANDIDATE, "Medium", f, ln, tx,
                "Writing straight to the serving path lets a reader see a partial file and "
                "leaves a corrupt artifact if the process dies mid-write. Needs "
                "tempfile + sync_all + rename WHEN the artifact is consumer-visible. Not a "
                "finding for scratch files or append-only logs.")

    # A2 item 6. A fixed temp suffix: two concurrent writers share one path.
    for f, ln, tx in grep_lines(
            src, root,
            r'with_extension\("te?mp"\)|format!\("[^"]*\.te?mp"|\+\s*"\.te?mp"'):
        add("rust-fixed-temp-suffix", "A2-6", CANDIDATE, "High", f, ln, tx,
            "A temp path built from a fixed suffix collides between concurrent writers; the "
            "loser's rename fails and the artifact is lost. Use tempfile::NamedTempFile in "
            "the destination directory, then persist it.")

    # A7 item 12. An absolute wall-clock bound measures the runner, not the
    # code. Over every .rs file, not only test paths: `assert!` is std here, so
    # the construct appears in source too and is the same defect there.
    for f, ln, tx in grep_lines(
            rs, root,
            r"assert!\(\s*[^;]*\b(elapsed|duration|took)\b[^;]*[<>]"):
        add("rust-wallclock-upper-bound", "A7-12", CANDIDATE, "Medium", f, ln, tx,
            "An absolute duration bound measures CPU load, debug-vs-release and syscall cost, "
            "not correctness, and it is the classic CI flake. Assert the result instead. "
            "Carve-out: an injected fake clock, or a generous bound with a documented reason.")

    # A2 item 11. An unsafe block with no stated invariant. The Rust convention
    # (and clippy's undocumented_unsafe_blocks) is a `// SAFETY:` comment
    # immediately above, and its absence means nobody wrote down what makes the
    # block sound, so no reviewer can check it.
    for f in rs:
        lines = text[f].split("\n")
        for i, line in enumerate(lines):
            # A comment or doc comment MENTIONING unsafe is not an unsafe block,
            # and neither is the word inside a string literal. Without these two
            # filters a 6-case probe produced 5 findings of which 4 were false:
            # commented-out code, a string body, prose, and a doc comment
            # telling the reader NOT to write `unsafe impl`.
            if re.match(r"\s*(//|/\*|\*)", line):
                continue
            stripped = re.sub(r'"(?:[^"\\]|\\.)*"', '""', line)
            stripped = re.sub(r"//.*$", "", stripped)
            if not re.search(r"\bunsafe\s*(\{|impl\b)", stripped):
                continue
            # Look back over comment and attribute lines only. A blank line or
            # real code between the note and the block means it is not this
            # block's note.
            documented = False
            j = i - 1
            while j >= 0:
                prev = lines[j].strip()
                if not prev:
                    break
                if re.search(r"\b(SAFETY|Safety)\b", prev):
                    documented = True
                    break
                if prev.startswith("//") or prev.startswith("#[") or prev.startswith("*"):
                    j -= 1
                    continue
                break
            if re.search(r"\b(SAFETY|Safety)\b", line):
                documented = True
            if not documented:
                add("rust-unsafe-undocumented", "A2-11", CANDIDATE, "Medium", f, i + 1,
                    line.strip()[:200],
                    "An unsafe block with no `// SAFETY:` comment states no invariant, so "
                    "there is nothing for a reviewer to check and nothing for the next "
                    "editor to preserve. Write down what makes it sound.")


# ---------------------------------------------------------------------------
# Frontend checks
# ---------------------------------------------------------------------------

# Component-library class names. Originally this list was one project's ban on
# daisyUI, which is a stack preference and not portable: in a repo that DOES
# depend on daisyUI the same finding is simply wrong.
#
# The portable hazard underneath it is that a class belonging to no declared
# dependency and to no stylesheet in the repo resolves to nothing at all. No
# build error, no runtime error, an unstyled element. That is a defect in any
# project, and it is decidable from the manifest plus the stylesheets, which is
# what `discover.py` supplies.
UI_LIB_CLASSES = (
    "btn|btn-primary|btn-secondary|btn-ghost|btn-outline|btn-lg|btn-sm|btn-xs|btn-info|"
    "btn-success|btn-warning|btn-error|card|card-body|modal|modal-box|drawer|navbar|hero|"
    "alert|alert-info|alert-success|alert-warning|alert-error|badge|tooltip|dropdown|menu|"
    "tabs|toggle|avatar|indicator|mask|artboard|stack|divider|glass|loading|no-animation"
)


def frontend_checks(files, root):
    fe = by_ext(files, {".svelte", ".ts", ".tsx", ".js", ".jsx", ".css"})
    if not fe:
        return
    svelte = by_ext(files, {".svelte"})
    markup = by_ext(files, {".svelte", ".html"})
    scripts = by_ext(files, {".ts", ".tsx", ".js", ".jsx"})

    # Bound once, at function scope. This used to be assigned inside the `else`
    # branch of the component-library gate below and then reused further down,
    # so every path that SKIPPED that check (a declared component library, all
    # names defined locally, discovery unavailable) raised UnboundLocalError and
    # aborted the whole frontend group. The abort was announced, so it was not
    # silent, but every remaining frontend check was lost. Caught by CodeRabbit
    # in a prior run; reproduced on a repo declaring daisyui.
    class_attr = re.compile(r'class(?:Name)?\s*=\s*(["\'])(.*?)\1', re.S)

    # A3 item 22. A component-library class that nothing in this repo defines.
    # Matched inside a class attribute only, as a whole token, so `btn` does not
    # fire on `button` or on a Go identifier.
    #
    # Two discovered facts decide whether it can fire at all. If the repo
    # declares ANY component library, the check is off: the matcher only knows
    # one library's vocabulary, so it cannot tell whether the declared one
    # defines `btn`, and guessing would flag correct code. If the repo defines a
    # name in its own stylesheets, that name is excluded.
    css_fact = discover_facts().get("css")
    if css_fact is None:
        # Not "assume nothing is declared". This check is `decided`, so its
        # findings reach the fix wave without triage, and a guess here edits
        # working code. A recorded skip is visible in the report; a guess is not.
        skip("undeclared-ui-class",
             "repository discovery unavailable, so whether a component library is "
             "declared could not be determined")
    else:
        css = css_fact.get("value") or {}
        declared_libs = css.get("component_libs") or []
        local_classes = set(css.get("local_classes") or [])
        names = [n for n in UI_LIB_CLASSES.split("|")
                 if n.split("-")[0] not in local_classes and n not in local_classes]
        if declared_libs:
            skip("undeclared-ui-class",
                 "repo declares component library/libraries %s; the matcher knows one "
                 "library's vocabulary and cannot tell which names those define"
                 % ", ".join(declared_libs))
        elif not names:
            skip("undeclared-ui-class",
                 "every watched class name is defined in the repo's own stylesheets")
        else:
            lib_rx = re.compile(r"(?:^|\s)(" + "|".join(names) + r")(?=$|\s)")
            for f in markup:
                try:
                    txt = open(os.path.join(root, f), encoding="utf-8", errors="replace").read()
                except OSError:
                    continue
                for m in class_attr.finditer(txt):
                    hit = lib_rx.search(m.group(2))
                    if hit:
                        line = txt.count("\n", 0, m.start()) + 1
                        add("undeclared-ui-class", "A3-22", DECIDED, "Medium", f, line,
                            m.group(0)[:160],
                            "%r is a component-library class, but this repo declares no "
                            "component library and no stylesheet here defines it, so it "
                            "renders as nothing." % hit.group(1))

    # A3 item 23. The suffix outside the brackets makes a class Tailwind
    # silently ignores. No build error, no runtime error, unstyled element.
    for f, ln, tx in grep_lines(markup + scripts, root, r"\[var\(--[^)]*\)\]-"):
        add("malformed-tailwind-var", "A3-23", DECIDED, "Medium", f, ln, tx,
            "Suffix sits outside the var() brackets, so Tailwind ignores the class silently. "
            "Move it inside: [var(--color-x-content)], not [var(--color-x)]-content.")

    # A3 item 25. Svelte 4 reactive statements are not valid in runes mode.
    for f, ln, tx in grep_lines(svelte, root, r"^\s*\$:"):
        add("svelte4-reactive-statement", "A3-25", DECIDED, "High", f, ln, tx,
            "Svelte 4 `$:` syntax. Use $derived for values and $effect for side effects.")

    # A3 item 25. Destructuring $state breaks tracking.
    for f, ln, tx in grep_lines(svelte + scripts, root,
                                r"(let|const)\s*\{[^}]*\}\s*=\s*\$state\b"):
        add("destructured-state", "A3-25", DECIDED, "High", f, ln, tx,
            "Destructuring a $state object breaks reactivity. Access properties through the object.")

    # A3 item 24. bind: on a $derived throws at runtime on interaction. Two
    # passes: collect the $derived names in the file, then look for a bind: to
    # one of them. A single regex cannot do this.
    for f in svelte:
        try:
            txt = open(os.path.join(root, f), encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        derived = set(re.findall(r"\blet\s+(\w+)\s*=\s*\$derived\b", txt))
        if not derived:
            continue
        for i, line in enumerate(txt.splitlines(), 1):
            for m in re.finditer(r"bind:(\w+)\s*=\s*\{(\w+)\}", line):
                if m.group(2) in derived:
                    add("bind-to-derived", "A3-24", DECIDED, "High", f, i, line.strip()[:200],
                        "bind:%s to %r, which is $derived and therefore read-only. Writing to it "
                        "throws at runtime on the first interaction. Bind to the source $state."
                        % (m.group(1), m.group(2)))

    # A3 item 30. Intl and toLocale* with no locale follow the BROWSER locale,
    # not the app's selected one. Purely mechanical: the argument list is empty.
    for f, ln, tx in grep_lines(svelte + scripts, root,
                                r"new Intl\.[A-Za-z]+\(\s*\)|\.toLocale(String|DateString|TimeString)\(\s*\)"):
        add("locale-less-formatting", "A3-30", DECIDED, "Medium", f, ln, tx,
            "Formatting with no locale argument follows the browser locale, not the app locale, so "
            "a user who picked another language still sees browser-default output. Pass the app's "
            "current locale, or use the project's existing formatting helpers.")

    # A3 item 29. A <button> with no type inside a form defaults to submit.
    for f in markup:
        try:
            txt = open(os.path.join(root, f), encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        for tag, off in iter_tags(txt):
            if not tag.startswith("<button"):
                continue
            if "type=" in tag:
                continue
            if not re.search(r"\bon(click|Click)\s*=", tag):
                continue
            line = txt.count("\n", 0, off) + 1
            add("button-missing-type", "A3-29", CANDIDATE, "Medium", f, line,
                " ".join(tag.split())[:160],
                "A <button> with no explicit type defaults to submit. Inside a <form> this submits "
                "the form on click. Add type=\"button\" when it is a helper control. Confirm the "
                "button is inside a form before fixing.")

    # A8. Objective accessibility defects the skill already carves out as
    # mechanically fixable rather than product judgment.
    for f, ln, tx in grep_lines(markup, root, r'<a\s[^>]*href\s*=\s*["\']#["\']'):
        add("anchor-as-button", "A8-5", DECIDED, "Medium", f, ln, tx,
            'href="#" used as a JS action. Screen readers announce it as a link to nowhere and it '
            "moves focus to the top. Use <button>.")

    for f in markup:
        try:
            txt = open(os.path.join(root, f), encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        for m in class_attr.finditer(txt):
            v = m.group(2)
            if re.search(r"(?:^|\s)outline-none(?=$|\s)", v) and "focus-visible:" not in v:
                line = txt.count("\n", 0, m.start()) + 1
                add("outline-none-no-focus", "A8-5", DECIDED, "High", f, line, m.group(0)[:160],
                    "outline-none with no focus-visible: replacement makes keyboard focus invisible.")
        # The pointer-only reveal. The skill notes this is invisible to a
        # hover:-class grep, which is true, and equally visible to an
        # event-attribute one.
        for tag, off in iter_tags(txt):
            if re.search(r"\bon(mouseenter|mouseover|pointerenter)\s*=", tag) and \
               not re.search(r"\bon(focus|focusin)\s*=", tag):
                line = txt.count("\n", 0, off) + 1
                add("pointer-only-reveal", "A8-5", DECIDED, "Medium", f, line,
                    " ".join(tag.split())[:160],
                    "A pointer-only reveal with no onfocus counterpart never fires for keyboard "
                    "users. Add onfocus/onblur alongside onmouseenter/onmouseleave.")
        # Icon-only button with no accessible name. The opening tag comes from
        # iter_tags (brace-aware); the body is taken up to the matching close.
        for tag, off in iter_tags(txt):
            if not tag.startswith("<button"):
                continue
            if re.search(r"aria-label|aria-labelledby|title\s*=", tag):
                continue
            close = txt.find("</button>", off)
            if close < 0:
                continue
            body = txt[off + len(tag):close]
            visible = re.sub(r"<[^>]+>", "", body)
            visible = re.sub(r"\{[^}]*\}", "", visible).strip()
            if visible:
                continue
            line = txt.count("\n", 0, off) + 1
            add("icon-button-no-name", "A8-5", CANDIDATE, "High", f, line,
                " ".join(tag.split())[:160],
                "A button with no text content and no aria-label has no accessible name. Confirm "
                "the body really is icon-only (a nested component may supply text), then add "
                "aria-label.")

    for f, ln, tx in grep_lines(markup, root, r"w-\[\d+px\]"):
        if "max-w-" in tx:
            continue
        add("fixed-width-no-max", "A8-8", CANDIDATE, "Low", f, ln, tx,
            "A hardcoded pixel width with no max-w-full overflows on mobile and under longer "
            "locales (DE and FI run 30-40% longer than EN).")


# ---------------------------------------------------------------------------
# Shell snippet control flow (A2 item 41)
# ---------------------------------------------------------------------------
# The escape this exists for: a documented recipe opened `JAR=$(mktemp) || return`.
# Outside a function `return` errors, so the guard that exists to fail cleanly is
# itself what fails. Three gate rounds ran the block verbatim and missed it,
# because mktemp never fails on a working machine and the branch was never taken.
# Executing an example only covers the branch the environment took. This reads
# the control flow statically, which is the only thing that could have caught it.

FUNC_OPEN = re.compile(r"^\s*(?:function\s+)?[A-Za-z_][A-Za-z0-9_]*\s*\(\s*\)\s*\{|^\s*function\s+[A-Za-z_][A-Za-z0-9_]*\s*\{")


def scan_shell_block(lines, start_line, f, in_docs):
    """Track brace depth so `return` inside a function is fine and outside is not.

    Confidence differs by container, and deliberately so. In a real .sh file a
    top-level `return` is unambiguously broken, so it is DECIDED. In a fenced
    markdown block it is only broken if the block is a paste target; the same
    lines are perfectly correct as an EXCERPT of a function body quoted to
    illustrate something, which a static reader cannot tell apart. So docs get
    CANDIDATE. The ledger case still surfaces, it just gets triaged
    rather than auto-fixed, which is the right handling for a judgment call.
    """
    depth = 0
    set_e_lines = []
    flagged_guard = False
    heredoc_tag = None
    in_sq_string = False
    for i, line in enumerate(lines):
        ln = start_line + i

        # Skip embedded-language regions. A shell script routinely carries awk,
        # python or SQL inside a heredoc or a multi-line single-quoted string,
        # and `return` means something different in all of them. Reading those
        # as bash produced two false positives against this skill's own
        # scope.sh, where `return s` sits inside an awk function.
        if heredoc_tag is not None:
            if line.strip() == heredoc_tag:
                heredoc_tag = None
            continue
        hd = re.search(r"<<-?\s*'?\"?([A-Za-z_][A-Za-z0-9_]*)'?\"?\s*$", line)
        if hd:
            heredoc_tag = hd.group(1)
            continue
        if in_sq_string:
            if line.count("'") % 2 == 1:
                in_sq_string = False
            continue
        if re.match(r"^\s*[A-Za-z_][A-Za-z0-9_]*=\'", line) and line.count("'") % 2 == 1:
            in_sq_string = True
            continue

        code = re.sub(r"#.*$", "", line)
        # Count braces on EVERY line, including the one that opens a function.
        # Incrementing depth and skipping the count meant a single-line
        # definition (`cleanup() { rm -f "$T"; }`) never had its closing brace
        # counted, so depth stayed 1 for the rest of the file and every
        # subsequent top-level `return` went unreported. A silent false negative
        # in the one check that exists because the defect was silent.
        opens_func = bool(FUNC_OPEN.search(code))
        depth += code.count("{") - code.count("}")
        if depth < 0:
            depth = 0
        if opens_func:
            continue
        stripped = code.strip()
        if depth == 0 and re.search(r"(^|\s|\|\||&&|;)return\b", stripped):
            flagged_guard = True
            add("shell-return-toplevel", "A2-41",
                CANDIDATE if in_docs else DECIDED, "High", f, ln, line.strip()[:200],
                "`return` outside a function is an error in bash, so this guard fails instead "
                "of failing cleanly. For a paste-target snippet use a subshell "
                "( set -e; ...; exit 1 ) with cleanup on trap ... EXIT."
                + (" Not a finding if this block is an EXCERPT of a function body rather than "
                   "a recipe meant to be pasted." if in_docs else ""))
        if in_docs and depth == 0 and re.match(r"^exit\b", stripped):
            flagged_guard = True
            add("shell-exit-in-doc-snippet", "A2-41", CANDIDATE, "Medium", f, ln, line.strip()[:200],
                "A top-level `exit` in a snippet meant to be pasted closes the user's interactive "
                "shell. Wrap the block in a subshell.")
        if in_docs and depth == 0 and re.match(r"^set\s+-[a-z]*e", stripped):
            set_e_lines.append((ln, line))
    # `set -e` alone is ordinary in a fenced block meant to be saved to a file,
    # so reporting every one of them is pure noise. It only matters alongside a
    # top-level guard, which is what marks the block as a paste target.
    if in_docs and flagged_guard:
        for ln, line in set_e_lines:
            add("shell-set-e-in-doc-snippet", "A2-41", CANDIDATE, "Low", f, ln, line.strip()[:200],
                "A top-level `set -e` in a pasted snippet persists for the rest of the interactive "
                "session. Scope it to a subshell along with the guards above.")


def shell_checks(files, root):
    for f in files:
        p = os.path.join(root, f)
        ext = os.path.splitext(f)[1].lower()
        try:
            txt = open(p, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        if ext in (".sh", ".bash"):
            scan_shell_block(txt.splitlines(), 1, f, in_docs=False)
        elif ext in (".md", ".mdx"):
            # Fenced bash blocks in prose are paste targets by construction.
            for m in re.finditer(r"```(?:bash|sh|shell|console)\n(.*?)```", txt, re.S):
                start = txt.count("\n", 0, m.start(1)) + 1
                scan_shell_block(m.group(1).splitlines(), start, f, in_docs=True)


# ---------------------------------------------------------------------------
# A1 item 12: an install step for a package the manifest already declares
# ---------------------------------------------------------------------------

def dependency_checks(files, root):
    ci = [f for f in files
          if re.search(r"(^|/)(\.github/workflows/|Taskfile|Makefile|\.gitlab-ci)", f)
          or os.path.splitext(f)[1].lower() in (".yml", ".yaml")]
    ci = [f for f in ci if "node_modules" not in f]
    if not ci:
        return
    # EVERY tracked manifest, not three guessed paths. verify.sh discovers
    # package.json roots dynamically (ui/, client/, app/, packages/*), so a
    # fixed list here would miss a redundant install in any of them, and the
    # two halves of the same skill would disagree about where the project is.
    rc, out, _ = sh(["git", "ls-files", "*package.json", "**/package.json"], cwd=root)
    if rc != 0:
        sys.stderr.write("static_checks: manifest discovery failed; "
                         "redundant-dep-install cannot run\n")
        return
    manifests = [m for m in out.splitlines()
                 if m and "node_modules" not in m]
    declared = {}
    for mf in manifests:
        p = os.path.join(root, mf)
        try:
            data = json.load(open(p, encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        for key in ("dependencies", "devDependencies"):
            for name in (data.get(key) or {}):
                declared[name] = mf
    if not declared:
        return
    for f, ln, tx in grep_lines(ci, root, r"npm (install|i|add)\s"):
        for tok in re.findall(r"(@?[\w./-]+)", tx):
            if tok in declared:
                pinned = "@" in tok[1:] if tok.startswith("@") else "@" in tok
                add("redundant-dep-install", "A1-12", CANDIDATE, "Low", f, ln, tx,
                    "%r is already declared in %s, so the manifest install already covers it. "
                    "An unpinned install additionally drifts the locked version. Carve-out: a tool "
                    "deliberately kept out of the manifest%s."
                    % (tok, declared[tok], "" if pinned else " (this one is unpinned)"))
                break


# ---------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------

def main():
    global SG
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=None)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--only", default=None)
    args = ap.parse_args()

    root = repo_root()
    SG = astgrep_bin()
    files = changed_files(args.base, args.all, root)

    if not files:
        if args.json:
            print(json.dumps({"findings": [], "files_scanned": 0, "astgrep": bool(SG)}))
        else:
            print("static-checks: no changed files, nothing to scan.")
        return

    if not SG:
        # The text report has always carried this in its header, but a JSON
        # consumer could not tell these apart from checks that ran and found
        # nothing. Same three-valued contract as everything else here.
        for cid in AST_DEPENDENT_CHECKS:
            skip(cid, "ast-grep is not installed, so the Go and Rust syntactic "
                      "matchers could not run")

    aborted = []
    for fn in (go_checks, rust_checks, frontend_checks, shell_checks,
               dependency_checks):
        try:
            fn(files, root)
        except Exception as e:  # a broken check must never take the gate down
            aborted.append("%s (%s: %s)" % (fn.__name__, type(e).__name__, e))
            sys.stderr.write("static-checks: %s raised %s: %s\n" % (fn.__name__, type(e).__name__, e))

    findings = FINDINGS
    if args.only:
        keep = {s.strip() for s in args.only.split(",")}
        findings = [f for f in findings if f["check"] in keep]

    if args.json:
        print(json.dumps({
            "findings": findings,
            "files_scanned": len(files),
            "astgrep": bool(SG),
            "aborted_groups": aborted,
            "skipped_checks": SKIPPED,
        }, indent=2))
        return

    sev_rank = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3}
    findings.sort(key=lambda f: (f["confidence"] != DECIDED, sev_rank.get(f["severity"], 9), f["file"]))

    print("=" * 78)
    print("STATIC CHECKS   %d changed file(s) scanned%s" %
          (len(files), "" if SG else "   [ast-grep MISSING: Go syntactic checks skipped]"))
    print("=" * 78)
    print()

    if aborted:
        print("!" * 78)
        print("INCOMPLETE: %d check group(s) aborted and did NOT finish:" % len(aborted))
        for a in aborted:
            print("  - %s" % a)
        print("Their findings are MISSING from the list below. Treat this run as")
        print("partial, not clean; a crashed group and a quiet one look identical.")
        print("!" * 78)
        print()

    if SKIPPED:
        # Same contract verify.sh reports on: a check that did not run is not a
        # check that passed. A discovery-gated check that stays quiet has to be
        # distinguishable from one that ran and found nothing.
        print("SKIPPED (%d check(s) did not run; a skip is NOT a pass):" % len(SKIPPED))
        for s in SKIPPED:
            print("  - %s: %s" % (s["check"], s["why"]))
        print()

    if not findings:
        if aborted:
            print("No findings were produced, and %d group(s) aborted. This is NOT a"
                  % len(aborted))
            print("clean result; fix the abort above and re-run.")
        else:
            print("No deterministic findings. This is a floor, not a verdict: it means the")
            print("matchable defects are absent, never that the changeset is correct.")
        print()
        return

    for conf, title, blurb in (
        (DECIDED, "DECIDED", "The construct IS the defect. Fix these; no triage needed."),
        (CANDIDATE, "CANDIDATES", "The construct is where this defect lives when it is one. Triage each."),
    ):
        group = [f for f in findings if f["confidence"] == conf]
        if not group:
            continue
        print("-" * 78)
        print("%s (%d)" % (title, len(group)))
        print("-" * 78)
        print(blurb)
        print()
        for f in group:
            print("  [%s] %s  %s:%s  (%s)" %
                  (f["severity"], f["check"], f["file"], f["line"], f["agent_item"]))
            print("        %s" % f["snippet"])
            print("        %s" % f["message"])
            print()

    print("=" * 78)
    print("%d decided, %d candidate." %
          (sum(1 for f in findings if f["confidence"] == DECIDED),
           sum(1 for f in findings if f["confidence"] == CANDIDATE)))
    print("Hand this to the review agents as ALREADY-FOUND. They cover what a matcher")
    print("cannot: the semantic and cross-file classes this file deliberately omits.")
    print("=" * 78)


if __name__ == "__main__":
    main()
