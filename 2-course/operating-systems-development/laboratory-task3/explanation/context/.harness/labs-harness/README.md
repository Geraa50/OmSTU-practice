# Mini Dev-Loop Harness

A drop-in `.claude/` layout that gives any Claude Code / Codex project a deterministic
development loop: **`/plan` → `/build` → `/review` → `/debug`**.

It is *files*, not a CLI. There is no `harness do "build X"`. After it is installed, you
use your normal agent CLI; the harness activates through skills, agents, and one hook.

## Quick start

```bash
git clone <repo-url> mini-harness
cd mini-harness
```

Open this folder in Claude Code and run:

```
/setup /absolute/path/to/your/project
```

That copies the agents, the four skills, the test-gate hook, `settings.json`, and
`AGENTS.md` into your project (it never overwrites an existing Memory Bank). Then open
your project in Claude Code and start the loop:

```
/plan "add email login"
```

## The loop

1. **`/plan "<feature>"`** — design before code. `planner` + `skeptic` read your Memory
   Bank, argue, and write a plan (with acceptance criteria) to `swarm-report/<slug>-plan.md`.
   Blockers are surfaced for you to resolve before building.
2. **`/build <slug>`** — the orchestrator reads the plan's affected files and routes each
   to the executing agent that owns its file scope (`react-ts`, `python-fastapi`, `ios`, …).
   Multi-layer features run several exec agents in parallel. Each runs the tests.
3. **`/review <slug>`** — `reviewer` checks the diff against the plan, the acceptance
   criteria, and test quality. Verdict: `ship` or `rework`.
4. **`/debug "<error>"`** — when a test fails, a build is blocked, or something breaks:
   `debugger` reproduces (writing a failing test *before* fixing), ladders hypotheses,
   isolates on evidence, and applies the minimal fix. No guessing, no symptom-patching.

Feature broke, or review said `rework` → `/debug` → back to `/build`.

**Test-gate hook (Stop):** blocks a "done" claim until the project's tests actually run and
their output is cited. Testing after every feature is enforced, not left to good faith. It
auto-detects the test command (`flutter test` / `pytest` / `npm test` / `go test` /
`./gradlew test` / `make test`). Loop-safe and fail-open.

## Building UI from a design

Tests prove the code runs. They say nothing about whether it matches the design — and that
is where an agent quietly invents: it eyeballs a Figma frame, writes plausible CSS, and
never checks one number. Two skills close that hole, around the same loop.

```
/design-cover "<figma-url-or-design-ref/>"   # cover the design, find the gaps, build the ladder
/build <slug>                                 # implement rung by rung, bottom-up
/visual-verify                                # capture the real render, diff it, verdict
```

**`/design-cover`** decodes the designer's `.fig` offline (`pip install fig-kiwi` — no
Figma seat, no quota, no network), **normalizes it into per-frame JSON under
`design-ref/structure/`, and commits it.** That one step is what makes the rest work: the
design stops being a live thing you re-read and becomes a versioned artifact you own, so
`git diff design-ref/structure/` *is* the design changelog. A re-cover then re-reads only
the frames whose JSON actually changed, and a human can review "padding 24 → 20 on three
screens" as three lines in a pull request instead of not noticing it.

Normalization is the whole job — one file per frame, sorted keys, floats rounded, binaries
out to a gitignored `assets/` behind a sha256. A raw decoder dump diffs uselessly.

It then enumerates every frame into `design-ref/INVENTORY.md` and spawns `design-reader`
per frame. The numbers come from the committed JSON by code; the agent supplies what code
cannot — which state a frame shows, what reads as one reusable component, and what the
design fails to say. From those passports it extracts the shared layer
(`DESIGN-TOKENS.md`, `ATOMS.md`) and writes `GAPS.md`: the states, breakpoints and screens
the design does not actually have. **Gaps go back to the designer — the agent never invents
the missing state.** Finally it emits the build ladder:

| rung | what it is | verified against |
|---|---|---|
| `token` | the colour ramp and type scale as one sheet | the design's own token sheet |
| `atom` | one component in **one state** | its 1:1 export |
| `component` | a composition of atoms — card, nav, form | its export |
| `screen` | a frame assembled from components | the frame export |

Bottom-up, and each rung is checked before the next is built. A screen diff tells you
twenty things are wrong at once; an atom diff names the one. (A rung is one *state*, not
one frame — "every frame becomes one story" is how you end up with fifty unmaintainable
page-shaped snapshots.)

**`/visual-verify`** captures what actually rendered and diffs it:

| platform | gallery | capture |
|---|---|---|
| Web | Storybook (`--ci`) | `npx playwright screenshot` on `iframe.html?id=<story>` |
| iOS | a `#if DEBUG` preview gallery booted by a launch arg | `xcrun simctl io … screenshot` |
| Android | a `@Preview`-backed gallery activity | `adb exec-out screencap` |

Then: a render-validity pre-gate (a blank or crashed render is *fixed*, never graded), an
`odiff` pixel diff, and a verdict JSON. Thresholds are split on purpose — **0.01 for opaque
rungs, 0.05 for anything with text** — because Figma and the browser rasterise glyphs
differently and a perfect implementation still floors around 0.03. Chasing a text rung to
zero is chasing the rasteriser, not a bug.

`visual-critic` then reads both images and names what differs, ranked by how much of the
ratio each difference explains. Its findings tell you *what to fix*; they never change the
verdict. Pass/fail stays a measured number, because VLMs rank pictures reliably and score
them unreliably — a gate built on "looks close enough" drifts every single run.

Two escape hatches, both deliberate: `--diverged <rung> "<reason>"` when the code differs
from the design on purpose, and `--accept <rung> "<reason>"` to promote a capture to
baseline — **only when you asked for it in your own words.** An agent may not accept a
baseline to clear its own block.

**Visual-gate hook (Stop):** blocks "done" when a design-owned file was edited and its rung
has no passing verdict at this commit. Inert until `.claude/design-gate.json` exists — copy
`.claude/design-gate.json.example`, or let `/design-cover` write it. Loop-safe (≤2 blocks
per commit), fail-open, and `"mode": "advisory"` turns off blocking entirely.

## What's inside

```
.claude/
  settings.json               # enables the hooks
  design-gate.json.example    # copy to design-gate.json to turn the design loop on
  hooks/
    test-gate.sh              # Stop hook: no "done" until tests ran
    visual-gate.sh            # Stop hook: no "done" until the design rung has a verdict
  skills/
    setup/SKILL.md            # /setup         — install the harness into a target project
    plan/SKILL.md             # /plan          — design a feature (planner + skeptic)
    build/SKILL.md            # /build         — implement the plan (exec agents by scope)
    review/SKILL.md           # /review        — review the diff vs the plan (reviewer)
    debug/SKILL.md            # /debug         — root-cause a bug / failing test (debugger)
    design-cover/SKILL.md     # /design-cover  — cover a design, find gaps, emit the ladder
    visual-verify/SKILL.md    # /visual-verify — capture, diff, verdict
  agents/
    planner.md           # writes the plan + acceptance criteria
    skeptic.md           # attacks the plan, finds holes
    reviewer.md          # reviews the diff, checks criteria + test quality
    debugger.md          # reproduce → hypotheses → root cause → minimal fix
    design-reader.md     # reads one design frame, writes a numeric passport
    visual-critic.md     # compares reference vs render, names what differs
    # stack-specific executors (2026 best-practice rules baked in):
    react-ts.md  node-ts.md  python-fastapi.md
    flutter.md  ios.md  android.md  terraform-yandex.md
    # generic executors (fallback for stacks not covered above):
    frontend.md  backend.md  devops.md  mobile.md
.memory-bank/
  index.md               # what the project is — agents read this first
AGENTS.md                # working agreement + agent routing table
swarm-report/            # plans, build reports, and reviews land here
```

## Exec-agent routing

`/build` matches the plan's files against the Executing table in `AGENTS.md`:
stack-specific agents first (they carry current best-practice rules — React Compiler,
Riverpod, Swift 6 concurrency, Pydantic v2, Yandex Lockbox, …), then the generic agents as
a fallback for anything not covered (Vue/Svelte, Go/Ruby, plain infra). The scopes are
default globs — edit them in `AGENTS.md` to fit your project's layout. No match → the agent
asks you which executor should own the change.

Each stack agent reads the real versions from your repo (`package.json`, `pubspec.yaml`,
`pyproject.toml`, …) before working — the 2026 rules are the default, not dogma.
