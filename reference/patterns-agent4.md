# Agent 4: i18n Translation Integrity

Validate the project's translation catalogues against its source locale. Run whenever translation
files changed, or whenever frontend code changed (new UI code introduces new keys).

**You do not need to know where the translations live.** `scripts/i18n-check.sh` discovers that and
reports it. It handles both common layouts: flat (`<dir>/en.json`, `<dir>/de.json`) and nested
(`<dir>/en/common.json`, `<dir>/de/common.json`). The source locale is whichever the project uses;
English is preferred when present, and the script states which file it chose and why.

Open your report with: the file you read and the number of checklist items you loaded. Classify each
finding **[CHANGED]** or **[PRE-EXISTING]** based on whether the key appears in this diff.

## Step 0 (deterministic): run the integrity script first

```bash
bash {SKILL_DIR}/scripts/i18n-check.sh > /tmp/gate-i18n.json
jq '.discovery, .totals, (.locales | map_values(.counts))' /tmp/gate-i18n.json
```

The script computes checks 1, 3 and 4 and the raw candidate list for check 2 by set arithmetic in
jq, so those findings are exact, complete and hallucination-free. **Do NOT re-derive them by hand.**
Read the counts, then query details with jq. The output is large (the `identical` list includes
every pre-existing sync fallback), so do not Read the JSON raw: slice it, and for check 2 prioritize
candidates whose key paths appear in this diff.

**`discovery.status` decides whether the rest of this file applies.**

| status | meaning | what to do |
|---|---|---|
| `discovered` | locale directories were found, listed in `discovery.dirs` | run every check |
| `none` | this repo has no translation catalogues | say so and stop; checks 1 to 4 have no subject |
| `explicit` | a directory was passed on the command line | run every check against it |

A `none` result is a real answer, not a failure. Report it as "no translation catalogues in this
repo" rather than as a check that could not run.

Your judgment work: filtering check-2 candidates through the allowed exceptions, check 5 (which
needs the diff), and severity plus classification.

## Checklist

1. **Missing keys (gaps)** *(script-computed)*: every key path in the source locale absent from
   another locale. Every gap is a runtime fallback or a missing UI string.
2. **Source-language placeholders** *(script emits candidates; you filter)*: locale values
   byte-identical to the source value. Untranslated source text in a translated file is never
   acceptable. Filter OUT: single characters, pure numbers, format tokens (`{0}`, `{count}`),
   language-neutral technical identifiers (protocol names, unit abbreviations like `dB`, `Hz`), and
   words genuinely spelled the same in that locale.
3. **Orphaned keys** *(script-computed)*: key paths in a locale absent from the source. Dead
   translations that inflate file size and confuse translators.
4. **Structural mismatches** *(script-computed)*: a key that is an object in one file and a scalar in
   another. Causes runtime errors in the i18n library.
5. **Stale fallback after a changed value**: for each EXISTING source key whose VALUE this diff
   CHANGES (an edit to an existing string, not a new key), verify the other locales were refreshed to
   the new value. A sync tool typically only fills MISSING keys; it does NOT propagate a changed
   value, so a value edit silently diverges across locales while validation still passes (it
   tolerates source fallbacks). Flag any locale still holding the pre-change source string.
   Escaped once: a corrected description left the old inaccurate text in all 15 locales. Do
   NOT flag newly-added keys carrying a source-language fallback; that is expected sync behaviour and
   item 2 covers it.

---

## Detail Sections

The script's output is the interface. These sections are how to read it, not how to recompute it.

## Reading the script output

```bash
# Which locale files were compared, and against which source
jq '.discovery' /tmp/gate-i18n.json

# Per-locale counts, worst first
jq -r '.locales | to_entries
       | sort_by(-(.value.counts.missing + .value.counts.structural))
       | .[] | "\(.key): \(.value.counts)"' /tmp/gate-i18n.json

# The keys themselves, one locale at a time. Keys are whatever discovery
# reported: a filename in a flat layout, `<lang>/<namespace>.json` in a nested one.
jq -r '.locales | keys[]' /tmp/gate-i18n.json
jq -r '.locales["de.json"].missing[]'    /tmp/gate-i18n.json
jq -r '.locales["de.json"].structural[]' /tmp/gate-i18n.json
jq -r '.locales["de.json"].orphaned[]'   /tmp/gate-i18n.json
```

In a nested layout, a namespace file missing entirely for a locale appears as
`<lang>/<ns>.json (file absent)` with every source key counted as missing, which is exactly what it
is.

## Check 2: filtering the `identical` candidates

The script cannot know which identical values are legitimate, so it emits candidates and you filter.
Prioritise candidates whose key path appears in this diff.

```bash
# Every candidate, as locale / key / value
jq -r '.locales | to_entries[] | .key as $l | .value.identical[]
       | "\($l)\t\(.path)\t\(.value)"' /tmp/gate-i18n.json | head -50
```

**Narrow exceptions (do NOT flag):**
- Single characters or pure numbers (`/`, `0`, `1`)
- Format tokens containing only placeholders (`{0}`, `{count}`, `{name}`)
- Universal unit abbreviations (`dB`, `Hz`, `kHz`, `ms`, `MB`, `GB`)
- Protocol or technical identifiers (`SSE`, `RTSP`, `MQTT`, `HTTP`, `API`)
- The literal string `OK`
- A word genuinely spelled identically in that locale

**Not exceptions (MUST flag):**
- Multi-word phrases, even containing a technical term (`Capture Length`, `Audio Settings`)
- A brand name used as part of a sentence (`Powered by <product>`)
- Short but real words (`Save`, `Delete`, `Loading...`, `Error`, `Retry`)
- Mixed strings with placeholders (`{count} detections found`)

The rule is simple: if a human reading the locale file would see untranslated source text, it needs
a real translation. There is no "this word is close enough" exception.

**Example finding:**

```
de.json  common.loading            Loading...
de.json  settings.audio.capture    Capture Length
```

## Check 3 and 4: what the counts mean

An orphaned key is a leftover from a deleted feature or a rename, and is Low severity cleanup. A
structural mismatch is not:

```
en.json:   "common": { "actions": { "download": "Download" } }
fi.json:   "common": { "actions": "Toiminnot" }
                        ^^^^^^^^^ scalar where the source has an object
```

That is always Critical, because the i18n library throws when it traverses into a scalar expecting
an object.

## Check 5: value edits the sync tool will not propagate

The one check the script cannot compute, because it needs the diff rather than the current state of
two files. A sync tool fills missing keys; it does not notice that an existing key's source value
CHANGED, so every locale keeps translating the old sentence and validation stays green.

```bash
# Source-locale keys whose VALUE this diff changed (not added, changed)
SRC=$(jq -r '.discovery.dirs[0] | "\(.dir)/\(.base)"' /tmp/gate-i18n.json)
git diff -- "$SRC" | grep -E '^[-+]\s+"'
```

For each key that appears as both a removed and an added line, check whether the other locales were
updated in the same diff. If they were not, every locale is now serving a translation of text that
no longer exists.

`scripts/discover.sh` reports any i18n-related npm scripts it found under
`frontend_roots[].i18n_scripts`, which is usually where the project's sync and validate commands
live. Name the actual command in your finding rather than guessing one.

## Severity Classification

| Finding | Severity |
|---------|----------|
| Structural mismatch | **Critical**, runtime error |
| Missing keys (gaps) | **High**, broken UI strings |
| Source-language placeholders | **High**, untranslated UI |
| Orphaned keys | **Low**, dead code, cleanup |

---
