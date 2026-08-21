#!/usr/bin/env python3
"""Discover this repository's shape, so no gate script has to assume one.

Why this exists
---------------
Every script in this skill grew up against a single repository and encoded its
layout as a default: `frontend/static/messages` for translations,
`internal/classifier/data/**` as a blob to skip, `frontend web ui client app`
as the list of places a package.json might live. Those defaults are invisible
when they are wrong. `i18n-check.sh` exits 2 and the agent's mandated Step 0
silently never runs; `scope.sh` files every handler under `go` and the bundles
stop splitting by area. Nothing errors, which is worse than erroring.

So discovery replaces the defaults, and discovery gets an artifact. That is the
same doctrine the rest of the skill runs on: a check with no artifact silently
does not run, and a guess with no evidence is indistinguishable from a finding.

The contract
------------
Every fact carries `value` and `why`. `why` is the evidence that produced the
value, or the reason nothing was found. There is no guessed default anywhere:
a fact that cannot be determined is null (or an empty list) with the reason
stated, and every consumer treats that as "do not suppress anything".

That direction matters. A wrong `unknown` costs tokens. A wrong confident value
costs coverage, and coverage loss is the failure mode this whole skill is built
to make impossible.

Usage:
  discover.py [--json]        emit the fact set (default)
  discover.py --explain       human-readable table with the evidence
  discover.py --fact NAME     emit one fact's value as bare text, one per line

Env:
  GATE_DISCOVER_JSON  path to a precomputed fact set. Consumers read it instead
                      of re-running discovery, so a gate run discovers once.
                      Also the override hatch when discovery gets it wrong.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys

MAX_BLOB_BYTES = 262144      # a tracked text file above this is data, not prose
LOCALE_STEM_RE = re.compile(r"^[a-z]{2,3}([-_][A-Za-z]{4})?([-_]([A-Za-z]{2}|[0-9]{3}))?$")
SKIP_DIR_RE = re.compile(r"(^|/)(node_modules|vendor|\.git|dist|build|out|coverage|\.svelte-kit|__pycache__)(/|$)")

# Aggregate script names, best first. verify.sh runs the project's OWN command
# rather than a hand-picked subset, because the 2026-07-25 escape was a fix wave
# that ran prettier, svelte-check and vitest by hand and skipped eslint.
AGGREGATE_SCRIPTS = ["check:all", "check", "ci", "verify", "validate", "lint:all", "lint"]

# Declared component libraries. Used to decide whether a bare `btn` or `card`
# class resolves to anything, which is what makes that check portable instead of
# one project's house style.
COMPONENT_LIBS = [
    "daisyui", "flowbite", "flowbite-svelte", "bits-ui", "shadcn-svelte",
    "@skeletonlabs/skeleton", "carbon-components-svelte", "svelte-material-ui",
    "@sveltestrap/sveltestrap", "sveltestrap", "bootstrap", "bulma", "foundation-sites",
    "@mui/material", "antd", "react-bootstrap", "primevue", "vuetify", "primereact",
]
CSS_FRAMEWORKS = ["tailwindcss", "unocss", "@unocss/core", "windicss"]

# Classes that several component libraries define and that a project using none
# of them will render as nothing at all.
LIB_CLASS_NAMES = [
    "btn", "card", "modal", "drawer", "navbar", "alert", "badge", "tooltip",
    "dropdown", "menu", "tabs", "toggle", "avatar", "chip", "steps", "hero",
]

# Split by specificity, same reasoning as the area classifier. A STRONG signal
# names config reloading and nothing else. A WEAK one is consistent with it and
# with plenty besides: `.Watch(` also matches a k8s informer or a file watcher,
# and `func ...Reload(` also matches a cache reload.
#
# The bias still favours "present", because a false positive leaves a checklist
# item live (tokens) while a false negative suppresses it (coverage). But a
# single weak hit is not enough to ASSERT the fact: in the field this reported
# an HTTP leaf with no configuration in it as config-reload machinery, and a
# fact a reader can see is wrong is a fact they stop trusting.
CONFIG_RELOAD_STRONG = [
    r"fsnotify", r"SIGHUP", r"WatchConfig", r"OnConfigChange",
    r"hot[-_ ]?reload", r"HotReload", r"ReloadConfig", r"ReloadSettings",
]
CONFIG_RELOAD_WEAK = [
    r"\.Watch\(", r"func .*Reload\(", r"\bReload\b",
]

GENERATED_HEADER_RE = re.compile(r"^(//|#|/\*|--)\s*Code generated .*DO NOT EDIT", re.M)
# Tight, for the opposite reason: verify.sh RUNS whatever this matches. `Snapshot`
# pulled in twelve unrelated state-snapshot tests in one repo, and an unrelated
# failure reported as a drift-guard failure is worse than no drift-guard row.
# The vocabulary is empirical, not guessed: each addition here is a real guard
# name this regex failed to match in the field. `MatchesCommitted` and
# `SpecMatches` came from a repo whose OpenAPI drift guard was missed entirely,
# which would have suppressed A5 item 13 on every run there.
DRIFT_TEST_RE = re.compile(
    r"func (Test\w*(UpToDate|Drift|Golden|InSync|SchemaCoverage|CoverageComplete"
    r"|MatchesCommitted|MatchesGolden|SpecMatches|Regenerat|NoDiff|IsCurrent"
    r"|Replay|Corpus|Fixtures?UpToDate)\w*)\s*\(", re.M)

# JSON that lives next to code and is never a message catalogue. Only names
# that CANNOT also be a namespace belong here. `settings.json` and
# `manifest.json` are both perfectly ordinary i18next namespaces, and listing
# them dropped a real one during testing; the English-anchor requirement below
# is the load-bearing guard against a monorepo's subdirectories, not this list.
NON_MESSAGE_JSON = {
    "package.json", "package-lock.json", "tsconfig.json", "jsconfig.json",
    "composer.json", "deno.json", ".eslintrc.json", "components.json",
    "project.json", "nx.json",
}


def sh(args, cwd=None, timeout=120):
    try:
        p = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        return 127, "", ""


class Repo:
    """Tracked-file facts, read once. Discovery runs per gate invocation, so the
    cost of every fact re-listing the tree is real on a large repository."""

    def __init__(self, root):
        self.root = root
        self._files = None
        self._sizes = None
        self._text_cache = {}

    @property
    def files(self):
        if self._files is None:
            rc, out, _ = sh(["git", "ls-files", "-z"], cwd=self.root)
            names = out.split("\0") if rc == 0 else []
            self._files = [f for f in names if f and not SKIP_DIR_RE.search(f)]
        return self._files

    @property
    def sizes(self):
        """path -> blob size, from the index rather than stat: one git call
        instead of one syscall per file, and it works in a bare checkout."""
        if self._sizes is None:
            self._sizes = {}
            rc, out, _ = sh(["git", "ls-files", "-s", "-z"], cwd=self.root)
            if rc == 0:
                pairs = []
                for rec in out.split("\0"):
                    if not rec or "\t" not in rec:
                        continue
                    meta, path = rec.split("\t", 1)
                    parts = meta.split()
                    if len(parts) >= 2:
                        pairs.append((parts[1], path))
                if pairs:
                    stdin = "\n".join(o for o, _ in pairs)
                    try:
                        p = subprocess.run(
                            ["git", "cat-file", "--batch-check=%(objectsize)"],
                            cwd=self.root, input=stdin, capture_output=True,
                            text=True, timeout=120)
                        lines = p.stdout.splitlines()
                        for (_, path), sz in zip(pairs, lines):
                            try:
                                self._sizes[path] = int(sz.strip())
                            except ValueError:
                                continue
                    except (subprocess.TimeoutExpired, OSError):
                        pass
        return self._sizes

    def read(self, rel, limit=400000):
        if rel in self._text_cache:
            return self._text_cache[rel]
        try:
            with open(os.path.join(self.root, rel), encoding="utf-8", errors="replace") as fh:
                txt = fh.read(limit)
        except OSError:
            txt = None
        self._text_cache[rel] = txt
        return txt

    def json(self, rel):
        txt = self.read(rel)
        if not txt:
            return None
        try:
            return json.loads(txt)
        except (ValueError, TypeError):
            return None

    def grep_l(self, pattern, pathspecs):
        """git grep -lE, which is far cheaper than reading the tree in Python."""
        rc, out, _ = sh(["git", "grep", "-lIE", pattern, "--"] + list(pathspecs), cwd=self.root)
        if rc not in (0, 1):
            return []
        return [p for p in out.splitlines() if p and not SKIP_DIR_RE.search(p)]


FACTS = []

# The dotted paths a `requires` clause in reference/triggers.json may name.
# Declared rather than inferred, so `triggers.py --audit` can reject a typo in a
# NESTED key too. Validating only the first segment let `config_reload.is_present`
# through: it resolves to missing, fails open, and leaves the item permanently
# live. That is the safe direction and an invisible bug, which is exactly the
# pair the audit exists to separate.
FACT_PATHS = {
    "frontend_roots",
    "cargo_roots",
    "locale_dirs",
    "css", "css.framework", "css.component_libs", "css.local_classes",
    "generated_artifacts", "generated_artifacts.files",
    "generated_artifacts.drift_guards", "generated_artifacts.regen_commands",
    "config_reload", "config_reload.present", "config_reload.evidence",
    "issue_tracker", "issue_tracker.kind", "issue_tracker.host",
    "issue_tracker.create",
    "blob_paths",
}


def fact(name):
    def deco(fn):
        FACTS.append((name, fn))
        return fn
    return deco


# ---------------------------------------------------------------------------
# facts
# ---------------------------------------------------------------------------

@fact("frontend_roots")
def f_frontend_roots(repo):
    """Every tracked package.json, not a guessed list of directory names.

    verify.sh used to walk `frontend web ui client app packages/* .`. A repo
    whose frontend lives anywhere else got "no package.json found" and a SKIP
    that read like an absence of frontend code."""
    manifests = [f for f in repo.files if os.path.basename(f) == "package.json"]
    if not manifests:
        return [], "no tracked package.json anywhere in the repo"
    roots = []
    for m in sorted(manifests):
        d = os.path.dirname(m) or "."
        data = repo.json(m) or {}
        scripts = data.get("scripts") or {}
        agg = next((s for s in AGGREGATE_SCRIPTS if s in scripts), None)
        manager = "npm"
        for lock, name in (("pnpm-lock.yaml", "pnpm"), ("yarn.lock", "yarn"),
                           ("bun.lockb", "bun"), ("package-lock.json", "npm")):
            if (os.path.join(d, lock) if d != "." else lock) in repo.files:
                manager = name
                break
        i18n_scripts = sorted(k for k in scripts
                              if re.search(r"i18n|locale|messages|translat", k, re.I))
        roots.append({
            "dir": d, "manager": manager, "aggregate": agg,
            "i18n_scripts": i18n_scripts,
            "why": "tracked %s; %s" % (
                m, ("scripts.%s" % agg) if agg else
                "no aggregate script (looked for %s)" % ", ".join(AGGREGATE_SCRIPTS)),
        })
    return roots, "%d tracked package.json file(s)" % len(roots)


def _parse_cargo_toml(text):
    """-> (package_name, is_workspace, members, features, has_default).

    tomllib when the interpreter has it (3.11+), a narrow regex otherwise. The
    fallback reads only the four shapes below, all of which are conventionally
    written flat, so a manifest it cannot parse degrades to "no package name"
    rather than taking discovery down."""
    try:
        import tomllib
        data = tomllib.loads(text)
        pkg = ((data.get("package") or {}).get("name")
               if isinstance(data.get("package"), dict) else None)
        ws = data.get("workspace")
        feats = data.get("features") or {}
        if not isinstance(feats, dict):
            feats = {}
        return (pkg if isinstance(pkg, str) else None,
                isinstance(ws, dict),
                [m for m in ((ws or {}).get("members") or []) if isinstance(m, str)],
                sorted(k for k in feats if k != "default"),
                "default" in feats)
    except ImportError:
        pass
    except Exception:
        # A malformed manifest is the repo's problem, not discovery's. Say
        # nothing about it rather than claiming there is no Rust here.
        return None, False, [], [], False
    pkg = None
    m = re.search(r"(?ms)^\[package\]\s*$(.*?)(?=^\[|\Z)", text)
    if m:
        n = re.search(r'^\s*name\s*=\s*"([^"]+)"', m.group(1), re.M)
        pkg = n.group(1) if n else None
    ws = re.search(r"(?m)^\[workspace(\.\w+)?\]\s*$", text) is not None
    members = []
    mm = re.search(r"(?ms)^\[workspace\]\s*$(.*?)(?=^\[|\Z)", text)
    if mm:
        lm = re.search(r"members\s*=\s*\[(.*?)\]", mm.group(1), re.S)
        if lm:
            members = re.findall(r'"([^"]+)"', lm.group(1))
    feats, has_default = [], False
    fm = re.search(r"(?ms)^\[features\]\s*$(.*?)(?=^\[|\Z)", text)
    if fm:
        for k in re.findall(r'(?m)^\s*"?([A-Za-z0-9_-]+)"?\s*=', fm.group(1)):
            if k == "default":
                has_default = True
            else:
                feats.append(k)
    return pkg, ws, members, sorted(set(feats)), has_default


@fact("cargo_roots")
def f_cargo_roots(repo):
    """Every tracked Cargo.toml, with the package name and the feature names.

    The features list is the load-bearing part, and it is the Rust spelling of
    the 2026-07-18 build-tags escape recorded at the top of verify.sh. Code
    behind `#[cfg(feature = "x")]` is not compiled by a default `cargo clippy`,
    so it is not linted and not type-checked, and the run still reports a pass.
    Discovering the names here means verify.sh can say which feature sets it
    checked instead of implying that one arbitrary run stands for CI's."""
    manifests = [f for f in repo.files if os.path.basename(f) == "Cargo.toml"]
    if not manifests:
        return [], "no tracked Cargo.toml anywhere in the repo"
    roots = []
    for m in sorted(manifests):
        d = os.path.dirname(m) or "."
        text = repo.read(m) or ""
        pkg, ws, members, feats, has_default = _parse_cargo_toml(text)
        roots.append({
            "dir": d,
            "package": pkg,
            "workspace": ws,
            "members": members,
            "features": feats,
            "default_features": has_default,
            "why": "tracked %s; %s%s" % (
                m,
                ("[package] name = %s" % pkg) if pkg
                else "no [package] name (virtual manifest)",
                (", %d feature(s): %s" % (len(feats), ", ".join(feats))) if feats
                else ", no [features] table"),
        })
    nfeat = sum(len(r["features"]) for r in roots)
    return roots, "%d tracked Cargo.toml file(s), %d declared feature(s)" % (
        len(roots), nfeat)


def _locale_candidates(repo):
    by_dir = {}
    for f in repo.files:
        d = os.path.dirname(f) or "."
        stem, ext = os.path.splitext(os.path.basename(f))
        if ext.lower() not in (".json", ".ts", ".js", ".yaml", ".yml"):
            continue
        if not LOCALE_STEM_RE.match(stem):
            continue
        by_dir.setdefault(d, []).append((stem, f))
    return by_dir


def _base_of(stems):
    """Pick the source locale. English first because that is what the tooling
    ecosystem defaults to, but say so rather than assuming it silently."""
    lowered = {s.lower(): s for s in stems}
    for want in ("en", "en-us", "en_us", "en-gb", "en_gb"):
        if want in lowered:
            return lowered[want]
    for s in sorted(stems):
        if s.lower().startswith("en"):
            return s
    return None


@fact("locale_dirs")
def f_locale_dirs(repo):
    """Directories holding sibling per-language files, flat or nested.

    i18n-check.sh defaulted to one hardcoded path and exited 2 anywhere else,
    which took Agent 4's mandated Step 0 out silently."""
    found = []

    flat = _locale_candidates(repo)
    for d, entries in sorted(flat.items()):
        stems = [s for s, _ in entries]
        base = _base_of(stems)
        # Two files is enough when one of them is English. Without an English
        # file the stems could be coincidence (`is.json`, `it.json`, `no.json`
        # are all real language codes and all real English words), so require a
        # wider set before believing it.
        if len(entries) < 2:
            continue
        if not base and len(entries) < 4:
            continue
        ext = os.path.splitext(entries[0][1])[1].lower()
        if not base and ext == ".json":
            # No English anchor: confirm structurally instead. Real locale files
            # mirror each other's key structure.
            keysets = []
            for _, p in entries[:4]:
                obj = repo.json(p)
                if isinstance(obj, dict):
                    keysets.append(set(obj.keys()))
            if len(keysets) < 2:
                continue
            shared = set.intersection(*keysets)
            widest = max(len(k) for k in keysets) or 1
            if len(shared) / widest < 0.5:
                continue
        found.append({
            "dir": d, "layout": "flat", "base": (base + ext) if base else None,
            "locales": len(entries) - (1 if base else 0),
            "files": len(entries),
            "why": "%d sibling %s files with language-code names%s"
                   % (len(entries), ext, "" if base else " (confirmed by shared key structure)"),
        })

    # Nested: <dir>/<lang>/<namespace>.json, the i18next shape.
    #
    # Held to a stricter bar than the flat case, and deliberately so. A flat
    # directory of language-named FILES is already an unusual thing to build by
    # accident; a directory of language-named SUBDIRECTORIES is just a monorepo.
    # Requiring an English anchor plus a shared namespace filename is what
    # separates `locales/{en,de}/common.json` from `integrations/{eve,omo,zed}/`.
    nested = {}
    for f in repo.files:
        if not f.lower().endswith((".json", ".ts")):
            continue
        if os.path.basename(f) in NON_MESSAGE_JSON:
            continue
        parts = f.split("/")
        if len(parts) < 3:
            continue
        lang = parts[-2]
        if not LOCALE_STEM_RE.match(lang):
            continue
        parent = "/".join(parts[:-2])
        nested.setdefault(parent, {}).setdefault(lang, []).append(f)
    for d, langs in sorted(nested.items()):
        if len(langs) < 2 or any(e["dir"] == d for e in found):
            continue
        base = _base_of(list(langs))
        # A shared namespace filename across the language directories is the
        # defining property of this layout, and it is what separates
        # `locales/{en,de}/common.json` from a monorepo's `integrations/{eve,zed}/`.
        namesets = [{os.path.basename(p) for p in v} for v in langs.values()]
        shared = set.intersection(*namesets) if namesets else set()
        if not shared:
            continue
        # An English directory is the strongest confirmation, but requiring it
        # outright dropped a non-English project translating into three
        # languages, which is a real layout and a silent coverage loss. Without
        # an English anchor, demand a wider set instead.
        if not base and len(langs) < 4:
            continue
        found.append({
            "dir": d, "layout": "nested", "base": base or sorted(langs)[0],
            "locales": len(langs) - 1,
            "files": sum(len(v) for v in langs.values()),
            "why": "%d language subdirectories (base %r%s) sharing %d namespace file(s): %s"
                   % (len(langs), base or sorted(langs)[0],
                      "" if base else ", no English directory, chosen as first alphabetically",
                      len(shared), ", ".join(sorted(shared)[:3])),
        })

    if not found:
        return [], ("no directory holds two or more sibling files (or subdirectories) "
                    "named with language codes")
    return found, "%d locale directory/directories" % len(found)


@fact("css")
def f_css(repo):
    """Which CSS framework and component libraries are DECLARED.

    A checklist item banning a component library's class names is that
    project's stack choice. The portable hazard underneath it is that a class
    belonging to no declared library and no local stylesheet renders as
    nothing, and that needs to know what is declared."""
    manifests = [f for f in repo.files if os.path.basename(f) == "package.json"]
    if not manifests:
        return {"framework": None, "component_libs": [], "local_classes": []}, \
               "no package.json, so no declared frontend dependencies"
    deps, seen_in = {}, {}
    for m in manifests:
        data = repo.json(m) or {}
        for key in ("dependencies", "devDependencies", "peerDependencies"):
            for k, v in (data.get(key) or {}).items():
                deps[k] = v
                seen_in.setdefault(k, m)
    framework = next((f for f in CSS_FRAMEWORKS if f in deps), None)
    libs = sorted(lib for lib in COMPONENT_LIBS if lib in deps)

    # Class names the project defines for itself, including inside component
    # <style> blocks. Without this the check would flag a project's own
    # hand-rolled `.btn`, which is not a defect at all.
    #
    # The bias here is deliberate. The consumer marks its findings `decided`, so
    # they reach the fix wave without triage; a false positive there edits
    # working code, and the ledger already blames 23% of escaped defects on
    # fix-wave damage. Over-collecting local classes suppresses a true finding.
    # Under-collecting manufactures a false one. Over-collect.
    local = []
    style_globs = ["*.css", "*.scss", "*.sass", "*.less", "*.svelte", "*.vue"]
    if any(f.lower().endswith(tuple(g[1:] for g in style_globs)) for f in repo.files):
        for name in LIB_CLASS_NAMES:
            if repo.grep_l(r"(^|[^-\w])\.%s([^-\w]|$)" % re.escape(name), style_globs):
                local.append(name)
    why = "framework=%s from %s; %s" % (
        framework or "none",
        seen_in.get(framework, "n/a"),
        ("component libs: " + ", ".join(libs)) if libs else "no component library declared")
    if local:
        why += "; %d watched class name(s) defined in the project's own CSS" % len(local)
    return {"framework": framework, "component_libs": libs, "local_classes": sorted(local)}, why


@fact("generated_artifacts")
def f_generated_artifacts(repo):
    """Committed generated files, their drift guards, and how to regenerate.

    Feeds verify.sh's drift-guard run and the portable form of "a committed
    generated artifact was not regenerated"."""
    gen = []
    for f in repo.files:
        base = os.path.basename(f)
        if re.search(r"(\.pb\.go|_gen\.go|\.gen\.go|_templ\.go|\.generated\.[a-z]+)$", base):
            gen.append(f)
            continue
        # No size guard here. Only the first 2KB is read, so a large file costs
        # nothing, and generated clients, protobuf output and OpenAPI schemas are
        # routinely the biggest files in the tree: skipping them by size dropped
        # exactly the artifacts this fact exists to find.
        if f.lower().endswith((".go", ".rs", ".ts", ".js", ".py", ".sql", ".json",
                               ".yaml", ".yml")):
            head = repo.read(f, limit=2048)
            if head and GENERATED_HEADER_RE.search(head):
                gen.append(f)

    guards = []
    for f in repo.files:
        if not f.endswith("_test.go"):
            continue
        txt = repo.read(f, limit=200000)
        if not txt:
            continue
        for m in DRIFT_TEST_RE.finditer(txt):
            guards.append({"file": f, "test": m.group(1),
                           "pkg": "./" + (os.path.dirname(f) or ".")})

    cmds = []
    for f in repo.files:
        base = os.path.basename(f)
        if base in ("Taskfile.yml", "Taskfile.yaml", "Makefile", "makefile", "justfile"):
            txt = repo.read(f, limit=200000) or ""
            # Two shapes, because the two file families differ and one pattern
            # cannot serve both. A Taskfile nests targets under `tasks:` at 2+
            # spaces (the original 0-2 bound matched none of them, so
            # `task gen:openapi` was reported as no regeneration command at
            # all), and its target line ends at the colon. A Makefile target
            # sits at column 0 and may carry prerequisites after the colon
            # (`codegen: deps tools`), which an end-anchored pattern misses.
            NAME = (r"([A-Za-z0-9_.:-]*(?:gen|generate|schema|codegen|histories|corpus)"
                    r"[A-Za-z0-9_.:-]*)")
            if base in ("Makefile", "makefile"):
                rx = r"^" + NAME + r"\s*:(?!=)"        # not := , that is a variable
            else:
                rx = r"^\s*" + NAME + r"\s*:\s*$"
            for m in re.finditer(rx, txt, re.M | re.I):
                cmds.append({"file": f, "target": m.group(1)})
        elif base == "package.json":
            for k in (repo.json(f) or {}).get("scripts", {}):
                if re.search(r"gen(erate)?|codegen|schema", k, re.I):
                    cmds.append({"file": f, "target": k})

    if not gen and not guards:
        return {"files": [], "drift_guards": [], "regen_commands": cmds}, \
               "no generated-artifact header, generated filename, or drift-guard test found"
    return ({"files": sorted(gen), "drift_guards": guards, "regen_commands": cmds},
            "%d generated file(s), %d drift-guard test(s), %d regeneration target(s)"
            % (len(gen), len(guards), len(cmds)))


@fact("config_reload")
def f_config_reload(repo):
    """Does this repo apply configuration changes without a restart?

    Without that, a setting captured at construction is not a defect. With it,
    the captured copy goes stale and the UI silently does nothing. Same code,
    opposite verdicts, so the item has to know."""
    globs = ["*.go", "*.rs", "*.ts", "*.js", "*.svelte"]
    def notest(hs):
        return [h for h in hs
                if not re.search(r"(_test\.go|\.test\.|\.spec\.)", h)
                and not re.search(r"(^|/)(tests|benches)/[^/]+\.rs$", h)]
    strong = notest(repo.grep_l("|".join(CONFIG_RELOAD_STRONG), globs))
    weak = notest(repo.grep_l("|".join(CONFIG_RELOAD_WEAK), globs))

    # One strong hit settles it. Weak hits need corroboration: two or more
    # DISTINCT files, so a lone `.Watch(` on an unrelated leaf does not assert
    # the fact. Evidence lists the strong files first, because that is what a
    # reader checking the claim wants to open.
    if strong:
        return ({"present": True, "evidence": sorted(strong)[:8]},
                "config-reload machinery in %d file(s), e.g. %s"
                % (len(strong), sorted(strong)[0]))
    if len(weak) >= 2:
        return ({"present": True, "evidence": sorted(weak)[:8]},
                "no definitive symbol, but reload-shaped code in %d files (%s); "
                "treated as present because suppressing the item costs coverage "
                "and a false positive only costs tokens"
                % (len(weak), ", ".join(sorted(weak)[:2])))
    if weak:
        return ({"present": False, "evidence": sorted(weak)},
                "only one weak match (%s) and no definitive symbol; not enough "
                "to assert config reload" % weak[0])
    return ({"present": False, "evidence": []},
            "no config-watch, SIGHUP or reload symbol in tracked source")


@fact("issue_tracker")
def f_issue_tracker(repo):
    """Where triage category (c) files a pre-existing issue.

    SKILL.md hardcoded one forge's CLI. On a repo hosted anywhere else the
    instruction is unrunnable, and "never dismiss a pre-existing issue without
    filing it" quietly becomes a dismissal."""
    rc, out, _ = sh(["git", "remote", "get-url", "origin"], cwd=repo.root)
    if rc != 0 or not out.strip():
        return {"kind": None, "host": None, "create": None}, \
               "no origin remote, so no tracker can be determined"
    url = out.strip()
    m = re.search(r"(?:https?://|ssh://(?:[^@]+@)?|[\w.-]+@)([^/:]+)[/:](.+?)(?:\.git)?$", url)
    host = m.group(1) if m else None
    slug = m.group(2) if m else None
    if host == "github.com":
        # shutil.which, not a subprocess probe. `command` is specified as a
        # SHELL BUILTIN, so `subprocess.run(["command", "-v", ...])` depends on
        # the platform happening to ship /usr/bin/command: it does on macOS, and
        # many Linux images do not, where the probe raises and falls through to
        # `which`, which minimal containers also omit. Then `create` comes back
        # null and triage category (c) has no command to file with, on a repo
        # that has gh installed.
        have = shutil.which("gh") is not None
        return ({"kind": "github", "host": host, "slug": slug,
                 "create": 'gh issue create --title "..." --body "..." --label bug'
                           if have else None},
                "origin is github.com" + ("" if have else "; gh CLI not on PATH"))
    # For non-GitHub origins, fall back to `tea`, a common self-hosted-forge
    # issue CLI. Any custom issue-filing wrapper on PATH can be substituted here.
    have_tea = shutil.which("tea") is not None
    return ({"kind": "other" if host else None, "host": host, "slug": slug,
             "create": 'tea issue create --title "..." --body "..." --labels bug'
                       if have_tea else None},
            "origin host %s is not github.com; %s"
            % (host, "tea CLI is on PATH" if have_tea
               else "no known issue CLI on PATH"))


@fact("blob_paths")
def f_blob_paths(repo):
    """Pathspecs whose contents are data, not restatements of anything.

    fix-sweep.sh hardcoded one repo's species-data directory. The portable rule
    is that any tracked text file above a size threshold is a blob, plus the
    conventional data locations."""
    generic = [":!**/testdata/**", ":!**/test-data/**", ":!**/fixtures/**",
               ":!**/__snapshots__/**", ":!**/__fixtures__/**", ":!**/*.lock",
               ":!**/package-lock.json", ":!**/pnpm-lock.yaml", ":!**/yarn.lock",
               ":!**/go.sum", ":!**/*.min.*", ":!**/dist/**", ":!**/build/**",
               ":!**/vendor/**", ":!**/node_modules/**"]
    big = sorted(p for p, n in repo.sizes.items()
                 if n > MAX_BLOB_BYTES and not SKIP_DIR_RE.search(p))
    # Collapse to a directory when a directory is mostly blobs; a hundred
    # per-file exclusions is unreadable and slow.
    dirs = {}
    for p in big:
        dirs.setdefault(os.path.dirname(p) or ".", []).append(p)
    specs = list(generic)
    collapsed, singles = [], []
    for d, ps in sorted(dirs.items()):
        if d == ".":
            singles.extend(ps)
            continue
        total = sum(1 for f in repo.files if (os.path.dirname(f) or ".") == d)
        if total and len(ps) >= 3 and len(ps) / total >= 0.8:
            specs.append(":!%s/**" % d)
            collapsed.append(d)
        else:
            singles.extend(ps)
    specs.extend(":!%s" % p for p in singles)
    why = "%d conventional data pathspec(s)" % len(generic)
    if big:
        why += "; %d tracked file(s) over %dKB (%d directory/directories collapsed)" \
               % (len(big), MAX_BLOB_BYTES // 1024, len(collapsed))
    else:
        why += "; no tracked file exceeds %dKB" % (MAX_BLOB_BYTES // 1024)
    return specs, why


# ---------------------------------------------------------------------------
# driver
# ---------------------------------------------------------------------------

def default_base_ref(root):
    """The branch this one is presumed to be branching FROM."""
    rc, out, _ = sh(["git", "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD"], cwd=root)
    if rc == 0 and out.strip():
        return out.strip().replace("refs/remotes/", "", 1)
    for ref in ("origin/main", "origin/master", "main", "master"):
        rc, _, _ = sh(["git", "rev-parse", "--verify", "--quiet", ref], cwd=root)
        if rc == 0:
            return ref
    return None


def resolve_range(root, base=None):
    """-> (rng, why, label). `rng` is the argument list to splice into `git diff`.

    PRECEDENCE IS THE WHOLE POINT, and getting it wrong is a coverage hole that
    wears a pass. The first version resolved staged, else unstaged, else the
    branch. That looks reasonable and is catastrophic in the most ordinary
    working state there is: a committed branch plus one unrelated local edit.
    Measured in the field, same commands, the only difference being whether one
    stray compose-file edit was stashed:

        scope.sh        1 file, 2 churn lines   vs  21 files, 835 churn lines
        verify.sh       go-test SKIP            vs  go-test PASS, 98.6% coverage
        triggers agent2 18/41 live              vs  36/41 live

    One unrelated file suppressed 23 of 41 correctness checks, skipped the test
    run, and reduced the whole review to a port number, while every script
    reported PASS and the COVERAGE table would have read "1/1 reviewed".

    The fix is not to reorder the same mutually-exclusive choices, because that
    only moves which case loses. `git diff <merge-base>` ALREADY includes staged
    and unstaged changes on top of the branch's commits, so when the branch is
    ahead, the merge-base range is the UNION and nothing has to be traded off.
    Uncommitted work gets folded in instead of displacing the branch.

    A dirty tree only decides the range when there is no branch to review, which
    is exactly when "what am I about to push" has no other answer.
    """
    if base:
        return [base], "explicit base %s" % base, "explicit"

    ref = default_base_ref(root)
    if ref:
        rc, out, _ = sh(["git", "rev-parse", "--verify", "--quiet", "HEAD"], cwd=root)
        head = out.strip() if rc == 0 else ""
        rc, out, _ = sh(["git", "merge-base", ref, "HEAD"], cwd=root)
        mb = out.strip() if rc == 0 else ""
        if mb and head and mb != head:
            rc_s, _, _ = sh(["git", "diff", "--cached", "--quiet"], cwd=root)
            rc_u, _, _ = sh(["git", "diff", "--quiet"], cwd=root)
            dirty = (rc_s == 1) or (rc_u == 1)
            why = ("this branch's commits since %s (merge-base %s)"
                   % (ref, mb[:8]))
            if dirty:
                # Say so explicitly. A reviewer needs to know the range spans
                # both, and a `git diff <mb>` reader would not otherwise guess
                # that uncommitted work is included.
                why += ", PLUS uncommitted working-tree changes (both are in range)"
            return [mb], why, "branch+worktree" if dirty else "branch"

    rc, _, _ = sh(["git", "diff", "--cached", "--quiet"], cwd=root)
    if rc == 1:
        return ["HEAD"], "staged changes; no branch ahead of a base to review", "staged"
    rc, _, _ = sh(["git", "diff", "--quiet"], cwd=root)
    if rc == 1:
        return [], "unstaged working-tree changes; no branch ahead of a base", "worktree"
    if ref:
        return None, "clean tree and HEAD is already at %s; nothing to review" % ref, "none"
    return None, "clean tree and no base branch could be determined", "none"


MISSING = object()


def resolve_path(facts, path):
    """Walk a dotted FACT_PATHS entry against a fact set. Shared with the
    trigger audit so the declaration cannot drift from what discovery emits."""
    parts = path.split(".")
    node = facts.get(parts[0], MISSING)
    if node is MISSING:
        return MISSING
    node = node.get("value") if isinstance(node, dict) else None
    for p in parts[1:]:
        if not isinstance(node, dict) or p not in node:
            return MISSING
        node = node[p]
    return node


def discover(root):
    repo = Repo(root)
    out = {"root": root}
    for name, fn in FACTS:
        try:
            value, why = fn(repo)
        except Exception as exc:  # a broken fact must not take the others down
            value, why = None, "discovery failed: %s: %s" % (type(exc).__name__, exc)
        out[name] = {"value": value, "why": why}
    return out


def load(root=None):
    """Consumer entry point. Honours GATE_DISCOVER_JSON so a gate run discovers
    once, and so a wrong fact can be overridden without editing the skill.

    The cache is REFUSED when it describes a different repository. SKILL.md
    Phase 0 writes the fact set to a fixed path (`/tmp/gate-facts.json`) and
    exports it, so a second gate run in a second repo inherits the first repo's
    answers unless something checks. Nothing did, and the failure is silent in
    the worst way: `cargo_roots` from a repo with no Rust carries the reason
    "no tracked Cargo.toml anywhere in the repo", which verify.sh prints as its
    SKIP reason. That sentence asserts a fact about the WORLD rather than about
    the lookup, so a Rust changeset can pass a gate run in which no Rust check
    ever executed, and the report reads as a clean true negative. Reproduced
    against a two-repo fixture; tests/run-tests.sh pins it.
    """
    cached = os.environ.get("GATE_DISCOVER_JSON")
    if cached and os.path.exists(cached) and not os.path.islink(cached):
        try:
            with open(cached, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            data = None
        if isinstance(data, dict) and _cache_describes(data, root):
            return data
    if root is None:
        rc, out, _ = sh(["git", "rev-parse", "--show-toplevel"])
        if rc != 0:
            return {}
        root = out.strip()
    return discover(root)


def _cache_describes(data, root=None):
    """True when a cached fact set describes the repo we are asking about.

    An unstamped cache is accepted, because a hand-written override file is a
    documented use of this variable and predates the stamp. A stamped one must
    match, compared by resolved path so a symlinked or relative checkout of the
    same tree still hits.
    """
    stamped = data.get("root")
    if not stamped:
        return True
    if root is None:
        rc, out, _ = sh(["git", "rev-parse", "--show-toplevel"])
        if rc != 0:
            return True  # cannot tell; the caller has no better answer either
        root = out.strip()
    try:
        return os.path.realpath(stamped) == os.path.realpath(root)
    except OSError:
        return stamped == root


def render_explain(data):
    lines = ["=" * 78, "DISCOVERED REPOSITORY FACTS", "=" * 78, "",
             "Every fact carries the evidence that produced it. A null value with a",
             "reason is a real answer: it means no consumer may suppress anything.", ""]
    for name, _ in FACTS:
        entry = data.get(name) or {}
        val = entry.get("value")
        if isinstance(val, list):
            shown = "%d found" % len(val) if val else "none"
        elif isinstance(val, dict):
            shown = json.dumps(val, sort_keys=True)[:100]
        else:
            shown = str(val)
        lines.append("%-20s %s" % (name, shown))
        lines.append("%-20s   why: %s" % ("", entry.get("why", "")))
        lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true", help="emit JSON (default)")
    ap.add_argument("--explain", action="store_true", help="human-readable table")
    ap.add_argument("--fact", default=None, help="emit one fact's value as bare text")
    ap.add_argument("--root", default=None)
    ap.add_argument("--no-cache", action="store_true",
                    help="ignore GATE_DISCOVER_JSON and re-scan from scratch")
    ap.add_argument("--range", action="store_true",
                    help="print the resolved review range and why, for shell callers")
    ap.add_argument("--base", default=None, help="explicit base ref for --range")
    args = ap.parse_args()

    root = args.root
    if root is None:
        rc, out, _ = sh(["git", "rev-parse", "--show-toplevel"])
        if rc != 0:
            sys.stderr.write("discover: not a git repo\n")
            return 2
        root = out.strip()
    # load(), not discover(): the documented contract is that a gate run
    # discovers ONCE and every consumer reads the cached fact set. main() called
    # discover() directly, so the `--fact` interface the shell scripts use
    # re-walked the tree, re-ran `git ls-files -s` + `cat-file --batch-check`
    # and re-ran every `git grep` on every call. fix-sweep.sh alone called it
    # twice back to back.
    data = discover(root) if args.no_cache else load(root)

    if args.range:
        # Two lines: the git-diff args (possibly empty), then the reason. A
        # caller that ignores the reason still works; one that prints it makes
        # the choice auditable, which is the whole contract here.
        rng, why, label = resolve_range(root, args.base)
        print("NONE" if rng is None else " ".join(rng))
        print(why)
        print(label)
        return 0
    if args.fact:
        entry = data.get(args.fact)
        if entry is None:
            sys.stderr.write("discover: no such fact %r\n" % args.fact)
            return 2
        val = entry["value"]
        if isinstance(val, list):
            for v in val:
                print(v if isinstance(v, str) else json.dumps(v, sort_keys=True))
        elif isinstance(val, dict):
            print(json.dumps(val, sort_keys=True))
        elif val is not None:
            print(val)
        return 0
    if args.explain:
        print(render_explain(data))
        return 0
    print(json.dumps(data, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
