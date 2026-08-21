#!/usr/bin/env python3
"""Classify changed files into review areas by what they CONTAIN.

Why this replaced a path vocabulary
-----------------------------------
scope.sh used to decide a Go file's area from its path: `/api/` meant api,
`migrat` meant db, `/conf|config/` meant config, `model` meant db. That is a
description of one repository's directory names, and it fails silently
everywhere else. Measured by running the old rules over three real layouts:

    layout                                          api    db
    the one the rules were written for              290    52
    HTTP in internal/handlers, storage in           0      13
      internal/database
    storage in internal/storage/sqlite              29     1

Nothing errors. The bundles simply stop splitting by area, so each Tier A shard
gets the union of every area's checklist instead of its own, and `routing`
comes back empty for areas the repo plainly has.

Content is the portable signal. A file that constructs HTTP responses is an api
file whether it lives in `internal/api`, `internal/handlers` or `pkg/rest`.

Contract
--------
Area NEVER decides whether a file is reviewed. scope.sh's `reviewable()` is a
separate function and this cannot narrow it: the worst a misclassification can
do is put a file in a less useful bundle. That asymmetry is why content
signals are safe to use here at all.

Usage: paths on stdin, one per line. Emits "path<TAB>area" per line.
"""

import argparse
import os
import re
import sys

# The canonical area vocabulary. scope.sh, ledger-match.sh and SKILL.md each
# carry their own copy, so adding an area means editing all four; this one is
# the definition the others are copies OF, and scope.sh's test asserts they
# agree. (It had no reader at all until that test existed, which is how it
# stayed silently editable.)
AREAS = ("go", "rust", "frontend", "i18n", "config", "db", "api", "other")

FRONTEND_EXT = {".svelte", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".vue",
                ".css", ".scss", ".sass", ".less", ".html", ".htm"}

# --- content signals --------------------------------------------------------
# Two tiers, and the split is load-bearing. A STRONG signal names the thing
# itself: `http.ResponseWriter` is only ever an HTTP handler. A WEAK signal is
# consistent with the area but also with plenty else: the word `migration` in a
# string constant, an unused `sqlite3` import in a handler.
#
# Scored strong=2, weak=1, with a threshold of 2 to overrule the path
# vocabulary. Without the split, one weak hit decided the whole area: during
# testing `\bmigrat(e|ion)` filed a constants file under db, and `\bsqlite3?\b`
# filed an HTTP handler under db. Both had exactly one match.
#
# Score counts DISTINCT signals, not occurrences: a file with fifty SELECTs
# should not outrank a file that is unambiguously a router.

# Each area's signals hold every language's dialect, for the same reason the
# trigger table does: a Rust HTTP handler is an api file, and scoring it only
# against Go vocabulary files it under `rust` where nothing splits by area.
API_STRONG = [
    r"http\.ResponseWriter", r"\*http\.Request", r"http\.HandleFunc",
    r"\b(echo|gin|fiber|chi|mux|gorilla)\.(Context|Ctx|Router|NewRouter)",
    r"\bw\.Header\(\)", r"\.WriteHeader\(", r"\bRegister\w*Server\(",
    r"\bgrpc\.Server\b", r"\brouter\.(Group|Handle|Use)\(",
    # Rust
    r"\baxum::", r"\bactix_web::", r"\bwarp::", r"\brocket::", r"\btonic::",
    r"\bRouter::new\b", r"\bHttpResponse\b", r"\bHttpRequest\b",
    r"#\[(get|post|put|patch|delete)\(", r"\bhyper::Server\b",
    r"\bResponse::builder\b",
]
API_WEAK = [
    r"\.(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\(\s*[\"`]",
    r"\bhttp\.Handler\b", r"\bhttp\.Status[A-Z]", r"\bmiddleware\.",
    # Rust
    r"\bStatusCode::", r"\bHeaderMap\b", r"\baxum::extract\b",
]

DB_STRONG = [
    r"\bdatabase/sql\b", r"\bsqlx\b", r"\bgorm\.io\b", r"\bgorm\.(DB|Model)\b",
    r"\bpgx\b", r"\bent\.Client\b",
    r"\bSELECT\b[\s\S]{0,120}?\bFROM\b", r"\bINSERT\s+INTO\b",
    r"\bDELETE\s+FROM\b", r"\bCREATE\s+(TABLE|INDEX)\b", r"\bALTER\s+TABLE\b",
    r"\.(Query|QueryRow|QueryContext|QueryRowContext|ExecContext)\(",
    r"\bAutoMigrate\b", r"\bsql\.(DB|Tx|Null|Rows)\b", r"\bBeginTx\b",
    r"\brows\.(Scan|Next|Err)\(",
    # Rust
    r"\bsqlx::", r"\bdiesel::", r"\brusqlite\b", r"\bsea_orm\b",
    r"\b(Pg|Sqlite|MySql|Any)Pool\b", r"\bquery_as!?\b",
    r"\.fetch_(one|all|optional)\(",
]
DB_WEAK = [
    r"\bsqlite3?\b", r"\bmigrat(e|ion)", r"\bUPDATE\b[\s\S]{0,80}?\bSET\b",
    # Rust
    r"\bConnection::open\b", r"\bNullable\b",
]

CONFIG_STRONG = [
    r'\byaml:"', r'\btoml:"', r'\bkoanf:"', r'\bmapstructure:"', r'\bjsonschema:"',
    r"\bviper\.", r"\benvconfig\b", r"\bcobra\.Command\b", r"\bpflag\b",
    r"\bcaarlos0/env\b", r"\bflag\.(String|Int|Bool|Duration|Float64)Var\(",
    r"\bfs\.(String|Int|Bool|Duration)Var\(",
    # Rust. Deliberately NOT a bare `#[derive(Deserialize)]`: a serde-derived
    # struct is the normal way to spell any wire type, so it would file every
    # API DTO and every stored row under config.
    r"\bclap::", r"#\[derive\([^)]*\bParser\b", r"#\[command\(", r"#\[arg\(",
    r"\bfigment\b", r"\bconfig::Config\b", r"\benvy::", r"\bconfy\b",
]
CONFIG_WEAK = [
    r"\bos\.Getenv\(", r"\bos\.LookupEnv\(",
    # Rust
    r"\bstd::env\b", r"\benv::var\(",
]

# Unambiguous server endpoints in the TS/JS world. A SvelteKit or Next route
# handler is an api file, not a UI file, and putting it in routing.frontend
# sends it to the accessibility agent instead of the contract agent.
TS_SERVER_NAMES = ("+server.ts", "+server.js", "route.ts", "route.js",
                   "+page.server.ts", "+layout.server.ts")
TS_SERVER_SIGNALS = [
    r"export\s+(async\s+)?function\s+(GET|POST|PUT|PATCH|DELETE)\b",
    r"export\s+const\s+(GET|POST|PUT|PATCH|DELETE)\s*[:=]",
    r"\bRequestHandler\b", r"\bNextRequest\b", r"\bNextApiRequest\b",
]

STRONG, WEAK = 2, 1
CONTENT_THRESHOLD = 2

# Tie-break order when two areas score equally. A handler that runs one query is
# still a handler: HTTP is the outermost layer and it is what a reviewer would
# expect the file to be bundled with.
AREA_PRIORITY = ("api", "db", "config")

_COMPILED = {
    "api": ([re.compile(p) for p in API_STRONG], [re.compile(p) for p in API_WEAK]),
    "db": ([re.compile(p, re.I) for p in DB_STRONG],
           [re.compile(p, re.I) for p in DB_WEAK]),
    "config": ([re.compile(p) for p in CONFIG_STRONG],
               [re.compile(p) for p in CONFIG_WEAK]),
}
_TS_SERVER = [re.compile(p) for p in TS_SERVER_SIGNALS]

# Path vocabulary, used when content is silent. Widened well past the original
# four terms, but still only a tiebreaker: the point of this module is that a
# dictionary of directory names is not a classification strategy.
#
# Two tiers, and the split is load-bearing.
#
# A DIRECTORY named `handlers/` or `store/` is a deliberate statement about what
# lives there. A FILE named `store.go` or `options.go` is not: in idiomatic Go
# those are a mutex-guarded cache and the functional-options pattern, with no
# storage or configuration in them at all. Matching stems with the full
# vocabulary reclassified 50 of 73 probe paths, every one of them Go, and the
# damage was not mis-bundling: `ledger-match.sh` derives its ledger vocabulary
# from the non-empty routing areas, so emptying `routing.go` silently swapped
# the Go lenses (goroutine, mutex, context) for config and SQL ones on a pure-Go
# changeset. Twelve applicable ledger entries were lost, including the two most
# relevant to the diff being reviewed.
#
# So stems match only where the word cannot plausibly name anything else, and
# every ambiguous term stays directory-only. `config.rs` and `settings.go`, the
# cases that motivated the widening, are fully served by the narrow set.
PATH_HINTS = [
    ("api", r"(^|/)(api|apis|rest|http|handler|handlers|controller|controllers|"
            r"route|routes|router|routers|endpoint|endpoints|transport|rpc|grpc|web|server)(/|$)"),
    ("db", r"(^|/)(db|sql|store|stores|storage|repo|repos|repository|repositories|"
           r"dao|persistence|datastore|database|migrations?|entity|entities|schema)(/|$)"),
    ("db", r"migrat"),
    ("db", r"(^|/)(database|datastore|migrations?)(\.|$)"),
    ("config", r"(^|/)(conf|config|configs|configuration|settings|options)(/|$)"),
    ("config", r"(^|/)(conf|config|configuration|settings)(\.|$)"),
]
_PATH_HINTS = [(a, re.compile(p, re.I)) for a, p in PATH_HINTS]

MAX_READ = 512000


def read(root, rel):
    try:
        p = os.path.join(root, rel)
        if os.path.getsize(p) > MAX_READ:
            return None
        with open(p, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return None


def locale_dirs(root):
    """Locale directories, from discover.py. A translation file is an i18n file
    because of where the project keeps its translations, not because its path
    happens to contain the substring `locales`."""
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import discover
        facts = discover.load(root)
        entry = (facts.get("locale_dirs") or {}).get("value") or []
        return [e["dir"] for e in entry if isinstance(e, dict) and e.get("dir")]
    except Exception:
        return []


def classify(rel, root, ldirs):
    ext = os.path.splitext(rel)[1].lower()
    base = os.path.basename(rel)

    # i18n first: a message catalogue is a message catalogue whatever else it
    # looks like. Discovered directories, plus the conventional names so a
    # brand-new locale directory with one file still lands correctly.
    for d in ldirs:
        if rel == d or rel.startswith(d.rstrip("/") + "/"):
            return "i18n"
    if re.search(r"(messages|locales?|i18n|translations?|lang)/[^/]*\.(json|ts|yaml|yml)$", rel):
        return "i18n"

    if ext == ".sql":
        return "db"
    if ext in (".yaml", ".yml", ".toml", ".ini", ".env"):
        return "config"

    text = read(root, rel)

    if ext in FRONTEND_EXT:
        if ext in (".ts", ".js"):
            # The FILENAME check runs whether or not the file could be read. An
            # empty or unreadable `+server.ts` is still a server endpoint, and
            # calling it frontend sends it to the accessibility agent.
            if base in TS_SERVER_NAMES:
                return "api"
            if text and any(r.search(text) for r in _TS_SERVER):
                return "api"
        return "frontend"

    # Rust's build script is build tooling, not application code, and it is the
    # one .rs filename that means the same thing in every crate.
    if base == "build.rs":
        return "config"

    if ext not in (".go", ".rs"):
        return "other"

    # Score the content signals, fall back to the path vocabulary.
    if text:
        scores = {}
        for area, (strong, weak) in _COMPILED.items():
            scores[area] = (STRONG * sum(1 for r in strong if r.search(text))
                            + WEAK * sum(1 for r in weak if r.search(text)))
        best = max(scores, key=lambda a: (scores[a], -AREA_PRIORITY.index(a)))
        if scores[best] >= CONTENT_THRESHOLD:
            return best
    # Match the FULL relative path, not just the directory. The `migrat` hint in
    # particular lives in filenames at least as often as in directory names, so
    # `pkg/foo/migrations.go` and `app/schema_migrate.go` both fell through to
    # plain `go`. This is the fallback for when content said nothing, so it is
    # the last chance to classify at all.
    for area, rx in _PATH_HINTS:
        if rx.search(rel):
            return area
    return "go" if ext == ".go" else "rust"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    args = ap.parse_args()
    ldirs = locale_dirs(args.root)
    for line in sys.stdin:
        rel = line.rstrip("\n")
        if not rel:
            continue
        try:
            area = classify(rel, args.root, ldirs)
        except Exception:
            area = "other"   # never drop a path: scope.sh needs one row per file
        sys.stdout.write("%s\t%s\n" % (rel, area))
    return 0


if __name__ == "__main__":
    sys.exit(main())
