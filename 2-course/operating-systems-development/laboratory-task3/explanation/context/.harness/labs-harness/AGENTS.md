# Mini Dev-Loop Harness

A drop-in `.claude/` layout that gives any Claude Code / Codex project a deterministic
development loop: **/plan → /build → /review → /debug**.

It is *files*, not a CLI. There is no `harness do "build X"`. After you copy `.claude/`
into your project, you use your normal agent CLI; the harness activates through skills
and agents.

## The loop

1. `/plan "<feature>"` — design before code. planner + skeptic read your Memory Bank,
   argue, and write a plan to `swarm-report/`.
2. `/build <slug>` — the executing agents whose file scope the feature touches implement
   the approved plan and run the tests. Multi-layer feature → several exec agents in
   parallel.
3. `/review <slug>` — the reviewer checks the diff against the plan and reports ship/rework.
4. `/debug "<error>"` — when a test fails, a build is blocked, or something breaks: the
   debugger reproduces, ladders hypotheses, isolates on evidence, applies the minimal fix.

Feature broke on test or review said `rework` → `/debug` → back to `/build`. The **Stop
test-gate hook** blocks "done" until the project's tests actually run and their output is
cited — testing after every feature is enforced, not optional.

## The design loop (when the feature comes from a design)

Building UI from a Figma file is where agents hallucinate hardest: they eyeball a frame,
write plausible CSS, and never check a single number. Two extra skills wrap the same loop.

1. `/design-cover "<path-to-.fig-or-ref-dir>"` — cover the design before touching code.
   It decodes the `.fig` offline, **commits the normalized structure to
   `design-ref/structure/`**, writes a passport per frame, extracts tokens and atoms,
   reports the **gaps the designer still owes you**, and emits a bottom-up build ladder —
   tokens → atoms → components → screens — as a normal `/plan`-shaped plan plus the rung
   list in `.claude/design-gate.json`.
2. `/build <slug>` — unchanged. The ladder is just the step order.
3. `/visual-verify` — capture the *real* render (Storybook via Playwright on web; a
   `#if DEBUG` preview gallery on an iOS simulator or Android emulator), diff it against
   the 1:1 design export, write a verdict. `visual-critic` explains the diff; it never
   decides it.

Four rules make this work, and they are the part worth stating out loud:

- **The design is a versioned artifact, not a live read.** Decode it once, normalize it,
  commit it. `git diff design-ref/structure/` is then the design changelog — and the reason
  a re-cover is cheap. A live API read cannot be diffed, reviewed, or kept.
- **Coverage is a checklist, not an opinion.** `design-ref/INVENTORY.md` decides when the
  design is covered. No agent gets to declare it complete.
- **Code transcribes, agents judge.** Numbers already sitting in the committed JSON are
  projected by code. An agent retyping them is slower, costs money, and is the one place a
  value can be silently invented and then survive review looking like evidence.
- **Bottom-up, verified rung by rung.** A screen diff says twenty things are wrong. An atom
  diff names the one. Never build the screen before its atoms pass.
- **Reader ≠ critic.** The agent that read the design does not grade the implementation.
  One agent trusting its own read is the whole failure mode.
- **The gate is a number, never a judgement.** Pass/fail is a measured pixel-diff ratio.
  The critic's findings are advisory — VLMs rank pictures reliably and score them
  unreliably, so a gate built on "looks close enough" drifts every run.

The **Stop visual-gate hook** blocks "done" when a design-owned file was edited and its rung
has no passing verdict at this commit. Inert until `.claude/design-gate.json` exists.

## Agents

### Consilium (design + review + debug — diagnose, don't bulk-edit)
| Role          | Agent                             | Used by          |
|---------------|-----------------------------------|------------------|
| planner       | `.claude/agents/planner.md`       | `/plan`          |
| skeptic       | `.claude/agents/skeptic.md`       | `/plan`          |
| reviewer      | `.claude/agents/reviewer.md`      | `/review`        |
| debugger      | `.claude/agents/debugger.md`      | `/debug`         |
| design-reader | `.claude/agents/design-reader.md` | `/design-cover`  |
| visual-critic | `.claude/agents/visual-critic.md` | `/visual-verify` |

### Executing (write code — matched by file scope)
`/build` maps each plan task's affected files to an exec agent. A feature that touches
several layers runs several exec agents in parallel.

**Match order: stack-specific first, generic fallback last.** The specific agents carry
2026 best-practice rules for their stack; the generic ones catch anything not covered.
Confirm the actual stack from the repo (`package.json`, `pubspec.yaml`, `pyproject.toml`,
`*.xcodeproj`, `build.gradle.kts`, `*.tf`) before picking.

**Stack-specific:**
| Agent                              | Scope (signal files / globs)                              |
|------------------------------------|-----------------------------------------------------------|
| `.claude/agents/react-ts.md`       | `**/*.{tsx,jsx}` + React in `package.json`                |
| `.claude/agents/node-ts.md`        | server `**/*.ts` + `package.json` (Fastify/Nest/Hono, no React) |
| `.claude/agents/python-fastapi.md` | `**/*.py`, `pyproject.toml` (FastAPI)                     |
| `.claude/agents/flutter.md`        | `pubspec.yaml`, `**/*.dart`                               |
| `.claude/agents/ios.md`            | `**/*.swift`, `*.xcodeproj`, `Package.swift`             |
| `.claude/agents/android.md`        | `**/*.kt`, `build.gradle.kts`, `libs.versions.toml`      |
| `.claude/agents/terraform-yandex.md` | `**/*.tf`, `.terraform.lock.hcl`                        |

**Generic fallback (stacks not covered above — e.g. Vue/Svelte, Go/Ruby, plain infra):**
| Agent                        | Scope                                                              |
|------------------------------|-------------------------------------------------------------------|
| `.claude/agents/frontend.md` | `frontend/**`, `web/**`, `ui/**`, `**/*.{vue,svelte,css,scss}`     |
| `.claude/agents/backend.md`  | `backend/**`, `api/**`, `server/**`, `**/*.{go,rb,java}`           |
| `.claude/agents/devops.md`   | `Dockerfile`, `docker-compose*`, `.github/**`, `k8s/**`, `Makefile` |
| `.claude/agents/mobile.md`   | other mobile not matched above                                    |

No scope matches → ask the user which exec agent should own the change. Edit these globs to
fit each project's real layout.

## Working agreement (every agent respects)

- **Accuracy > speed.** Verify before claiming done. Tests pass ≠ feature works.
- **Read the Memory Bank first.** `.memory-bank/index.md` is the source of truth for what
  the project is. Missing → say so, do not invent project facts.
- **Disagree loudly.** Request wrong, scope bloated, plan flawed → say it, offer one
  alternative. Do not play along.
- **Stay in your scope.** An exec agent touches only its layer. Cross-layer impact →
  note it in the return for the sibling agent, do not reach across.
- **Edit > Write.** Change existing files; add new ones only when the plan calls for them.
- **No comments that narrate code.** Only *why* comments for a non-obvious invariant.
- **Security by default.** No injection, no hardcoded secrets. Validate external input at
  the boundary.
- **Ask before risky actions:** deleting files/branches, force push, dropping deps,
  anything visible outside the repo.
- **Terse output.** Agents answer terse: drop filler, keep every technical fact. Code,
  commits, PRs: written normally.
