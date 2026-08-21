# Agent 8: UX/UI Clarity & Accessibility (report-only)

Review CHANGED FRONTEND files (`.svelte`, frontend `.ts`/`.tsx`/`.js`, component-level CSS) for
UX/UI problems that confuse, mislead or exclude users.

**This agent is REPORT-ONLY. It NEVER edits code.** UX is a product judgment the gate is not
authorized to make, so every finding is surfaced for the maintainer to decide. Do not auto-fix, even
for "obvious" issues.

**Read the full content of each changed frontend file with the Read tool**, not just the diff. A
loading/empty/error state, a label or a confirmation can be missing from a component with no diff
line pointing at the absence; you can only see the gap by reading the whole component.

**Source of truth: enforce the project's own doctrine first, if it has any.** Look for a frontend
doctrine file before you start: a `CLAUDE.md`, `AGENTS.md`, `CONTRIBUTING.md` or style guide beside
the frontend code, or a UI section in the repo-root equivalent. Where one exists, cite the violated
project rule rather than personal taste, and prefer it over anything below that contradicts it.
Where none exists, say so in your report and apply the checks below on their own merits.

Open your report with: the file you read and the number of checklist items you loaded. End it with a
COVERAGE table over the assigned frontend files. Classify each finding **[CHANGED]** or
**[PRE-EXISTING]**.

**Handoff rules.** Frontend production-code correctness bugs you notice, in any of the languages you
review (Svelte, TS, TSX, JS): reactivity and state defects, `bind:` on a derived value, classes that
resolve to nothing. These belong to Agents 2 and 3: note them, do not duplicate
the analysis. The same applies to a small set of UX findings that are actually *objective, mechanically-fixable* bugs
rather than product judgments: a missing `<label for>`/`id` association, an icon-only button with no
`aria-label`, a `<button>` missing `type="button"` inside a form, or `outline-none` with no
`focus-visible:` replacement. **Flag these as "objective, fixable"** so triage routes them to Agents
2/3 for an actual fix. Everything needing a wording, layout or interaction judgment stays
report-only.

**Output format:** each finding includes the file and component, the specific element or line, which
check (and which project doctrine rule, if any) it violates, the user-visible consequence ("a
first-time user cannot tell whether Save worked"), and a concrete suggested fix, described NOT
applied.

**Severity.** High: a doctrine violation that becomes a support ticket (ambiguous disabled/empty/
error state with no explanation, destructive action with no confirmation, silent failure), an
icon-only control with no accessible name, or color-only critical status. Medium: jargon to home
users, missing success confirmation, inconsistent terminology or look-and-feel, missing
unsaved-changes guard, likely-low-contrast or too-small text, text-expansion overflow risk. Low:
microcopy tone, minor consistency nits, motion polish.

## Checklist

1. **Project doctrine violations**: a disabled control with no discoverable
   reason (no `title` / inline helper / status badge / `aria-describedby`); an interactive element
   that does not communicate its state (loading vs saving vs validating vs error vs success), or
   shows a bare spinner with no label; a validation error that does not point at the offending field;
   a destructive action with no "what + consequences" context; a list or table with no empty state;
   no explicit success confirmation; a screen failing the cold-read test. **Apply the cold-read test
   concretely from the markup**, do not free-associate about visual hierarchy you cannot see: flag
   only specific, detectable gaps such as a primary view with no heading, primary actions with no
   text label, or an empty/first-run state with no guidance copy.
2. **Ambiguity & comprehension**: icon-only button or link with no accessible name; vague labels
   ("OK", "Submit", "Go", "Apply") with no object; vague errors ("Something went wrong") with no
   cause and no next step; jargon shown to non-technical home users (RTSP, SSE, mutex, or unexplained
   knobs like "confidence threshold", "overlap", "sensitivity") with no inline help; a placeholder
   used as the only label; on/off/pending/applied states you cannot tell apart from the markup;
   ellipsis truncation with no tooltip or full-value access.
3. **Missing system-status states**: async fetch or mutation with no loading or disabled state (the
   UI looks frozen); a fetch failure rendering nothing or stale data with no error message and no
   retry; a long operation with no progress indication.
4. **Destructive & risky actions**: delete/clear/reset/overwrite with no confirmation; a confirm
   dialog whose default, focused or primary button is the destructive one; a bulk action that does
   not show how many items it affects; an irreversible action not labeled permanent.
5. **Accessibility** (heuristic: flag from code, do not claim measured ratios). Grouped by what
   they exclude:
   - **Low-vision / colorblind:** likely-low-contrast utility combinations (`text-base-content/40`
     or similar low-opacity on meaningful text); too-small type on real body or interactive content
     (`text-xs`, `text-[10px]`, `text-[11px]`); color as the ONLY status signal (a red/green dot
     with no icon or label), which also fails in grayscale.
   - **Keyboard:** a focus indicator stripped (`outline-none` with no `focus-visible:` replacement),
     which makes keyboard navigation invisible; a `hover:`-only reveal of an action with no
     `focus:`/`focus-within:` equivalent; **the JS-event form of the same gap**, a pointer-only
     handler (`onmouseenter`/`onmouseover`/`onpointerenter` and their leave counterparts) showing or
     hiding a tooltip, popover, label or hint with NO matching `onfocus`/`onblur` (or
     `onfocusin`/`onfocusout`), so keyboard users never see the reveal. That last one is invisible
     to a `hover:`-class grep; flag it as "objective, fixable" when the control is icon-only and the
     tooltip is its only accessible hint.
   - **Screen reader / semantics:** missing form `<label for>` or `aria-describedby`; an interactive
     `<div>`/`<span>` with no `role` + `tabindex` + key handler; `<a href="#">` used as a JS action
     button instead of `<button>`; a modal with no Escape-to-close, no focus move into the dialog,
     or no focus return on close.
   - **You cannot truly measure contrast ratios or rendered font sizes from a diff** (computed CSS,
     theme variables, Tailwind resolution). Flag *likely* offenders and, when changed files touch
     styling, color or typography, recommend measured verification via `npm run test:a11y`, the
     `audit` skill, or a Playwright render. State clearly that these are heuristic flags, not
     measured failures.
   - **Scope the noisy checks.** Only flag missing `role="status"`/`aria-live` on *global toasts and
     background-task-completion* regions, not on every inline spinner (live regions on routine
     spinners create noisy screen-reader chatter). Only flag a small tap target (`h-4 w-4` icon)
     when it is the clickable element itself with no surrounding padding or `gap`; a small icon
     inside a larger padded button is fine, so treat tap-target size as low-confidence, low
     severity.

6. **Consistency & look-and-feel**: the same concept named differently across components or i18n keys
   (Detection vs Observation vs Sighting); inconsistent button order, placement or labeling across
   dialogs (Cancel/Save flipping); mixed save semantics (some controls auto-save, some need an
   explicit Save) with no signal telling them apart; ad-hoc spacing, color or typography, or a
   hand-rolled control where a shared `ui/` component or design token exists, causing visual drift.
   Use the full changed-frontend-paths list for this pass; do not judge consistency from one file.
   **Duplicate visible page title**: if a routed page renders its own visible `<h1>` while
   the app's global header already renders the route title, flag the duplication. Check how sibling
   pages handle it; most rely on the global header.
7. **Forms & input clarity**: required vs optional not indicated; validation only on submit; valid
   input cleared on a validation error; format, units or limits not communicated until violated; a
   settings screen with no unsaved-changes guard, or one that does not signal whether a change was
   applied (which matters most where config takes effect without a restart, so the only feedback the
   user gets is the form itself).
8. **Layout robustness & i18n-as-UX** (distinct from Agent 4's file integrity): hardcoded-pixel or
   fixed-width containers (`w-[600px]`, `w-96`, `w-1/2`) with no `max-w-full` or responsive
   breakpoint, causing horizontal scroll or clipping on mobile; fixed-width labels and buttons that
   will overflow or truncate under longer locales (DE/FI run 30-40% longer than EN). Two adjacent
   i18n issues are *correctness* bugs fixed elsewhere, not reported here: a hardcoded user-facing
   string or concatenated translation fragment belongs to Agent 3 item 27 and Agent 4; an
   un-localized **number/date/unit value** rendered beside translated text belongs to Agent 3 item 30.
   Note them if you see them, but do not duplicate the analysis or treat them as report-only.
9. **Microcopy, notifications & motion**: error copy that blames the user or is not actionable;
   toasts that auto-dismiss too fast to read, or that show critical errors as easily-missed transient
   toasts with no recall; a state change with no transition, or motion with no
   `prefers-reduced-motion` guard.

---

## Detail Sections

These patterns are **report-only**. Agent 8 never edits code; it describes the problem and a suggested fix and lets the maintainer decide. Findings should cite the violated project doctrine rule where the repo has a frontend doctrine file, and stand on their own where it does not. Read the project's own stack off its manifest (`scripts/discover.sh` reports the CSS framework and any declared component library) rather than assuming one, and judge the audience from the product: an operator console and a consumer app have different tolerances for density and jargon.

## Ambiguous Disabled State

A disabled control with no discoverable reason is the project's single biggest source of "it's broken" reports. The reason must be reachable without guessing: tooltip, inline helper text, status badge, or `aria-describedby`.

```svelte
<!-- BAD: user has no idea why Save is dead -->
<button disabled={!canSave}>{t('common.save')}</button>

<!-- GOOD: reason is discoverable and screen-reader accessible -->
<button
  type="button"
  disabled={!canSave}
  title={!canSave ? saveBlockedReason : undefined}
  aria-describedby={!canSave ? 'save-help' : undefined}
>{t('common.save')}</button>
{#if !canSave}
  <p id="save-help" class="text-sm text-base-content/70">{saveBlockedReason}</p>
{/if}
```

**When to flag:** any `disabled={...}` (or `aria-disabled`) on a button/input/toggle/link with no nearby `title`, helper text, or status badge tied to the same condition. A bare `title` is the minimum bar but is invisible on touch; for important controls (Save, Submit, Delete) it must be paired with inline text or a badge. The reason string must be specific ("Threshold must be between 0 and 1 before saving", not "Cannot save").

**Search patterns:**
```bash
FACTS="${GATE_DISCOVER_JSON:-/tmp/gate-facts.json}"
FE=$(jq -r '.frontend_roots.value[].dir' "$FACTS")
[ -z "$FE" ] && echo "skip: no frontend root discovered" && return 2>/dev/null
# Disabled controls, then check each for an adjacent explanation
ast-grep --lang svelte --pattern '<button disabled={$_}>$$$</button>'
grep -rn 'disabled=\|aria-disabled' $FE --include="*.svelte"
```

## Missing Loading / Empty / Error States

Every async view needs three states the user can read. A blank list looks broken; a frozen button looks hung; a swallowed fetch error looks like missing data.

```svelte
<!-- BAD: only the happy path renders; loading, empty, and error are invisible -->
{#each detections as d}
  <DetectionRow {d} />
{/each}

<!-- GOOD: each state is explicit and labeled -->
{#if loading}
  <div role="status" aria-live="polite">{t('detections.loading')}</div>
{:else if error}
  <div role="alert">{t('detections.loadFailed')}
    <button onclick={retry}>{t('common.retry')}</button>
  </div>
{:else if detections.length === 0}
  <EmptyState message={t('detections.empty')} />  <!-- explains how to populate -->
{:else}
  {#each detections as d (d.id)}<DetectionRow {d} />{/each}
{/if}
```

**When to flag:** a component that fetches/mutates (has `fetch`, an `$effect` load, a store subscription, or an action handler) but renders no loading indicator, no empty state, or no error+retry path. Empty states must say how to populate ("No alerts configured. Click Add to create one."), not just be blank.

## Bare Spinner With No Label, and Indistinct States

A spinner alone does not tell the user whether the app is fetching, saving, validating, or processing. Each state gets a label.

```svelte
<!-- BAD: which is it - loading, saving, validating? -->
{#if busy}<Spinner />{/if}

<!-- GOOD: labeled, distinguishable -->
{#if saving}<Spinner label={t('settings.saving')} />{/if}
```

**When to flag:** a spinner/skeleton with no adjacent text label, or one boolean (`busy`/`loading`) covering semantically different operations so the label cannot be accurate.

## Icon-Only Control With No Accessible Name

An icon button with no text and no `aria-label` is unreadable to screen readers and ambiguous to everyone ("what does this wrench do?").

```svelte
<!-- BAD: no accessible name, ambiguous purpose -->
<button onclick={close}><X class="h-4 w-4" /></button>

<!-- GOOD -->
<button aria-label={t('common.closeDialog')} onclick={close}><X class="h-4 w-4" /></button>
```

**When to flag:** a `<button>`/`<a>` whose only child is an icon component (Lucide `<X>`, `<Settings>`, etc.) or `<svg>`, with no visible text and no `aria-label`/`title`. High severity: it is both an a11y blocker and a clarity problem.

**Search patterns:**
```bash
FACTS="${GATE_DISCOVER_JSON:-/tmp/gate-facts.json}"
FE=$(jq -r '.frontend_roots.value[].dir' "$FACTS")
[ -z "$FE" ] && echo "skip: no frontend root discovered" && return 2>/dev/null
ast-grep --lang svelte --pattern '<button>$ICON</button>'
grep -rn '<button[^>]*>\s*<[A-Z]' $FE --include="*.svelte"   # button wrapping a component/icon
```

## Vague, Unactionable, or Blaming Error Copy

"Something went wrong" tells the user nothing. Good error copy names what failed and what to do next, without blaming the user.

```svelte
<!-- BAD -->
{t('error.generic')}  <!-- "An error occurred" -->

<!-- GOOD: cause + next step -->
{t('settings.rtspUnreachable')}  <!-- "Could not reach the RTSP stream at this URL. Check the address and that the camera is online." -->
```

**When to flag:** user-facing error strings that are generic ("Error", "Something went wrong", "Invalid input", "Failed") with no cause and no recovery hint, or copy that blames the user ("You entered an invalid value"). Suggest specific, actionable wording (described, not applied).

## Jargon Leaking to Non-Technical Home Users

The audience is hobby birders, not developers. Internal/protocol terms and unexplained tuning knobs need plain language or inline help.

**When to flag:** UI text exposing implementation jargon (`mutex`, `goroutine`, `koanf`, raw `SSE`/`WebSocket`, stack traces) or domain knobs shown without explanation (`confidence threshold`, `overlap`, `sensitivity`, `sigmoid`) with no tooltip/help link. A `help.` i18n key or an info icon resolves it. Reuse existing `help.*` keys rather than inventing new copy.

## Destructive Action Without Confirmation or Consequence Context

```svelte
<!-- BAD: one click, gone, no idea what is lost -->
<button onclick={deleteSpecies}>{t('common.delete')}</button>

<!-- BAD: confirm dialog whose default/focused button is the destructive one -->
<ConfirmDialog confirmText="Delete" autofocus="confirm" />

<!-- GOOD: confirmation states what and the consequence; default is the safe action -->
<ConfirmDialog
  title={t('species.deleteTitle')}
  body={t('species.deleteBody', { name, count: linkedDetections })}
  confirmText={t('common.delete')}
  cancelText={t('common.cancel')}
  defaultFocus="cancel"
/>
```

**When to flag:** a delete/clear/reset/overwrite handler reachable in one click with no confirmation step; a confirm dialog whose primary/focused/default button performs the destructive action; a bulk action that does not state how many items it affects; an irreversible action not labeled permanent. Confirmation must show *what* is affected and the *consequence* (linked records, irreversible cleanup), not just "Delete?".

## Color as the Only Status Signal

Status conveyed purely by color fails colorblind users (~8% of men) and disappears in grayscale.

```svelte
<!-- BAD: only hue distinguishes healthy from failed -->
<span class="h-2 w-2 rounded-full {ok ? 'bg-green-500' : 'bg-red-500'}"></span>

<!-- GOOD: icon + text label carry the meaning; color reinforces -->
<span class="inline-flex items-center gap-1">
  {#if ok}<Check class="h-3 w-3 text-green-600" />{:else}<AlertTriangle class="h-3 w-3 text-red-600" />{/if}
  {ok ? t('health.ok') : t('health.failed')}
</span>
```

**When to flag:** a status dot/badge/row whose meaning is encoded only in `bg-*`/`text-*` color (red/green/amber) with no icon, text, or shape difference.

## Likely-Low-Contrast and Too-Small Text (heuristic only)

You cannot compute true contrast ratios or rendered px from a diff (theme variables, Tailwind resolution, dark/light themes). Flag *likely* offenders and recommend measured verification.

```svelte
<!-- LIKELY low contrast: faint opacity on meaningful content -->
<p class="text-base-content/40">{importantValue}</p>

<!-- LIKELY too small: body/interactive content at xs or smaller -->
<span class="text-[10px]">{detection.scientificName}</span>
```

**When to flag (heuristic):** `text-base-content/40` (or lower) or other low-opacity utilities on meaningful (not decorative) text; `text-xs`/`text-[10px]`/`text-[11px]` on body copy, form values, or tap targets; light-gray-on-white or color-on-color combos that look marginal. State explicitly these are heuristic flags, not measured failures, and when changed files touch styling/color/typography recommend `npm run test:a11y`, the `audit` skill, or a Playwright render to measure.

**Search patterns:**
```bash
FACTS="${GATE_DISCOVER_JSON:-/tmp/gate-facts.json}"
FE=$(jq -r '.frontend_roots.value[].dir' "$FACTS")
[ -z "$FE" ] && echo "skip: no frontend root discovered" && return 2>/dev/null
grep -rn 'text-base-content/[0-3][0-9]\|text-\[1[01]px\]\|text-xs' $FE --include="*.svelte"
```

## Missing Form Labels / ARIA Wiring

```svelte
<!-- BAD: placeholder is not a label; no association -->
<input type="text" placeholder="Species name" />

<!-- GOOD -->
<label for="species">{t('species.nameLabel')}</label>
<input id="species" aria-describedby="species-help" />
<div id="species-help">{t('species.nameHelp')}</div>
```

**When to flag:** an input/select/textarea with no associated `<label for>` (or wrapping label), or a placeholder used as the only label. For live regions, only flag a *global toast / notification surface* or a *background-task-completion* message with no `role="status"`/`aria-live="polite"` (or `role="alert"`/`aria-live="assertive"` for errors). Do NOT demand `aria-live` on routine inline spinners; announcing every spinner creates noisy screen-reader chatter.

## Non-Semantic Interactive Elements and Inoperable Modals

```svelte
<!-- BAD: clickable div - no keyboard, no role, no focus -->
<div onclick={openPanel}>{t('nav.settings')}</div>

<!-- BAD: anchor used as a JS action button - jumps the page, confuses screen readers -->
<a href="#" onclick={openPanel}>{t('nav.settings')}</a>

<!-- GOOD: real control (or div with full ARIA + key handling) -->
<button type="button" onclick={openPanel}>{t('nav.settings')}</button>
```

**When to flag:** an `onclick`/`onkeydown`-less `<div>`/`<span>` used as a control (no `role`, `tabindex`, or key handler); an `<a href="#">` / `<a href="">` used as a JS action instead of a `<button>`; a modal/dialog with no Escape-to-close, no focus moved into it on open, or no focus return on close.

## Stripped Focus Indicators and Hover-Only Affordances

Keyboard and touch users cannot use what only appears on hover, and cannot navigate when the focus ring is removed with no replacement.

```svelte
<!-- BAD: focus ring removed with nothing to replace it -->
<button class="outline-none focus:outline-none">{t('common.save')}</button>

<!-- BAD: action only revealed (or only operable) on hover -->
<div class="opacity-0 hover:opacity-100"><button>{t('common.edit')}</button></div>

<!-- GOOD: keep a visible focus-visible ring; reveal on focus-within too -->
<button class="focus-visible:ring-2 focus-visible:ring-primary">{t('common.save')}</button>
<div class="opacity-0 hover:opacity-100 focus-within:opacity-100">...</div>
```

**When to flag:** `outline-none` / `focus:outline-none` with no `focus-visible:` replacement; a `hover:`-gated reveal or affordance (`hover:opacity-100`, `group-hover:`) with no `focus:`/`focus-within:` equivalent.

## Mobile-Unresponsive Fixed Widths

Hardcoded widths break the layout for dashboard users on phones (horizontal scroll, clipped content).

```svelte
<!-- BAD: fixed pixel width overflows narrow screens -->
<div class="w-[600px]">...</div>
<aside class="w-96">...</aside>

<!-- GOOD: cap to viewport and/or scale up at a breakpoint -->
<div class="w-full max-w-[600px]">...</div>
<aside class="w-full md:w-96">...</aside>
```

**When to flag:** a hardcoded-pixel or fixed-fraction width (`w-[Npx]`, `w-96`, `w-1/2`) on a layout container with no `max-w-full` and no responsive breakpoint prefix. Low-to-medium severity; describe the overflow risk, do not assume the exact breakpoint.

**Touch targets (low confidence):** only flag a tiny tap target (`h-4 w-4` icon as the clickable element) when there is no surrounding padding or `gap`. A small icon inside a larger padded `<button>` has an adequate hit area; do not flag it. Keep this low severity.

## Inconsistent Terminology and Look-and-Feel (cross-file pass)

Judge this across the full set of changed frontend files plus their siblings, not one file in isolation.

**When to flag:** the same concept named differently across components or i18n keys (Detection vs Observation vs Sighting; Settings vs Preferences vs Config); Cancel/Save (or primary/secondary) button order or labeling that flips between dialogs; mixed save semantics (some toggles auto-save, some need an explicit Save) with no visual signal which is which; a hand-rolled control, spacing, color, or typography where a shared `components/ui/` component or design token already exists, causing drift from the established look. Prefer the existing shared component (verify it exists first; do not assume an API).

**Search patterns:**
```bash
FACTS="${GATE_DISCOVER_JSON:-/tmp/gate-facts.json}"
FE=$(jq -r '.frontend_roots.value[].dir' "$FACTS")
[ -z "$FE" ] && echo "skip: no frontend root discovered" && return 2>/dev/null
# Compare labels/terms across components and locale keys
grep -rn "t('[a-zA-Z.]*\(detection\|observation\|sighting\)" $FE
find $FE -type d -name ui -o -type d -name components | head   # check for an existing shared component before flagging a hand-rolled one
```

## Missing Unsaved-Changes Guard on Settings Screens

A settings screen that silently discards edits on navigation, or never signals whether a change took effect, leaves the user with no way to tell what state their configuration is in. This matters most where config applies without a restart: the form is then the ONLY feedback surface, because there is no restart to confirm the change landed.

Look for the project's existing pattern before proposing one. Most codebases already have a dirty-state helper and a section wrapper that takes it; the finding is a screen that does not use them, not the absence of a convention.

The shape, in whatever the project's framework expresses it: derive a dirty flag by comparing the
original snapshot against the current values, and feed it to the section wrapper so it can show an
unsaved indicator and guard navigation.

```text
dirty  := compare(originalValues, currentValues)
section.hasChanges = dirty          # drives the indicator and the navigate-away guard
```

Svelte 5 spells that `$derived`; React spells it `useMemo`; the finding is the same in both, and it
is the absence of the wiring, not the absence of a particular API.

**When to flag:** a settings/config form that mutates state with no `hasChanges` indicator, no unsaved-changes warning on navigate-away, or no explicit confirmation that a saved change was applied (especially where the change hot-reloads and the effect is otherwise invisible).

## i18n-as-UX: Text Expansion and Hardcoded Formats

Distinct from Agent 4 (which checks translation *file* integrity). This is about layout and formatting breaking under real translations.

```svelte
<!-- BAD: fixed width truncates longer locales (DE/FI run 30-40% longer than EN) -->
<button class="w-24 truncate">{t('common.save')}</button>

<!-- BAD: concatenated fragments do not translate; hardcoded format -->
{t('detections.found')} {count} {t('detections.species')}
<span>{date.toLocaleDateString('en-US')}</span>

<!-- GOOD: flexible width, interpolated message, locale-aware format -->
<button class="min-w-24 px-3">{t('common.save')}</button>
{t('detections.foundCount', { count })}
<span>{formatDate(date)}</span>  <!-- locale-aware helper -->
```

**When to flag (layout only):** fixed-width or `truncate` on text containers holding translatable labels (they clip under longer locales, DE/FI run 30-40% longer than EN). Two *correctness* bugs visible in the example above are fixed elsewhere, not reported here: a hardcoded or concatenated user-facing string belongs to Agent 3 (item 27) and Agent 4; an un-localized **number/date/unit value** (`date.toLocaleDateString('en-US')`, `.toFixed()`, raw count, `'%b %d'` chart ticks) belongs to Agent 3 (item 30), which fixes it via `frontend/src/lib/utils/formatters.ts` / `Intl.*` seeded with `getLocale()`. Agent 8 owns only the layout consequence (does the rendered value overflow or clip), not whether the value is locale-formatted.

## Microcopy, Notifications, and Motion

**When to flag:**
- A toast/notification that auto-dismisses too fast to read (very short fixed timeout) for substantive content, or a *critical* error shown only as a transient toast with no persistent surface or recall.
- A meaningful state change with no transition (jarring pop-in) where the rest of the UI animates, OR motion/animation with no `prefers-reduced-motion` guard (vestibular-disorder accessibility).

```svelte
<!-- GOOD: respect reduced-motion -->
<div class="transition-all motion-reduce:transition-none">...</div>
```

## Validation Not Tied to the Field

```svelte
<!-- BAD: form-level "has errors", user must hunt for which field -->
{#if hasErrors}<p>{t('forms.hasErrors')}</p>{/if}

<!-- GOOD: error next to the offending input, with the specific reason -->
<input id="threshold" aria-invalid={!!thresholdError} aria-describedby="threshold-err" />
{#if thresholdError}<p id="threshold-err" class="text-error">{thresholdError}</p>{/if}
```

**When to flag:** validation surfaced only at form level (not next to the field), validation that runs only on submit with no inline feedback, required-vs-optional not indicated, input format/limits not communicated until violated, or a form that clears valid input when one field fails.
