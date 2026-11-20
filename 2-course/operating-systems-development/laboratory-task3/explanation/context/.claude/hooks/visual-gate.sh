#!/usr/bin/env bash
# Stop hook — "verify UI against the design before claiming done".
# If files owned by a rung in .claude/design-gate.json were edited this session and
# there is no fresh passing verdict for that rung, block until /visual-verify has run.
# Deterministic only: it reads a verdict file, it never looks at a picture.
# Fail-open on any error. Loop-safe: caps at 2 blocks per git HEAD, then gives up.
set -euo pipefail
trap 'exit 0' ERR

command -v jq >/dev/null 2>&1 || exit 0

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
CONFIG="$ROOT/.claude/design-gate.json"
[ -f "$CONFIG" ] || exit 0                    # no design loop configured -> nothing to enforce

MODE="$(jq -r '.mode // "advisory"' "$CONFIG" 2>/dev/null || echo advisory)"
[ "$MODE" = "gate" ] || exit 0                # advisory mode never blocks

STDIN="$(cat)"
[ "$(printf '%s' "$STDIN" | jq -r '.stop_hook_active // false')" = "true" ] && exit 0

SESSION_ID="$(printf '%s' "$STDIN" | jq -r '.session_id // empty')"
TRANSCRIPT="$(printf '%s' "$STDIN" | jq -r '.transcript_path // empty')"
[ -n "$SESSION_ID" ] || exit 0
[ -n "$TRANSCRIPT" ] && [ -f "$TRANSCRIPT" ] || exit 0

# Which files did the agent edit this session?
EDITED="$(jq -r 'select(.type=="assistant") | .message.content[]?
  | select(.type=="tool_use")
  | select(.name=="Edit" or .name=="Write" or .name=="MultiEdit")
  | .input.file_path // empty' "$TRANSCRIPT" 2>/dev/null || echo)"
[ -n "$EDITED" ] || exit 0

# Which rungs own an edited file? Match the config's globs against the edited paths.
DIRTY=""
while IFS= read -r rung; do
  [ -n "$rung" ] || continue
  RID="${rung%%$'\t'*}"; PAT="${rung#*$'\t'}"
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    REL="${f#"$ROOT"/}"
    # shellcheck disable=SC2254
    case "$REL" in $PAT) DIRTY="$DIRTY $RID"; break ;; esac
  done <<< "$EDITED"
done <<< "$(jq -r '.rungs[]? | .files[]? as $f | "\(.id)\t\($f)"' "$CONFIG" 2>/dev/null || echo)"

DIRTY="$(printf '%s' "$DIRTY" | tr ' ' '\n' | grep -v '^$' | sort -u | tr '\n' ' ' || true)"
[ -n "${DIRTY// /}" ] || exit 0                # edits touched no design-owned file

# Is there a verdict for this commit?
HEAD="$(git -C "$ROOT" rev-parse HEAD 2>/dev/null || echo no-git)"
VERDICT="$ROOT/.claude/sessions/latest.visual-verdict.json"
UNPROVEN=""
for RID in $DIRTY; do
  if [ ! -f "$VERDICT" ]; then UNPROVEN="$UNPROVEN $RID"; continue; fi
  V_HEAD="$(jq -r '.head // empty' "$VERDICT" 2>/dev/null || echo)"
  [ "$V_HEAD" = "$HEAD" ] || { UNPROVEN="$UNPROVEN $RID"; continue; }
  PASS="$(jq -r --arg id "$RID" '.rungs[]? | select(.id==$id) | .pass' "$VERDICT" 2>/dev/null || echo)"
  case "$PASS" in
    true|null) ;;                              # passed, or skipped for want of a reference
    *) UNPROVEN="$UNPROVEN $RID" ;;
  esac
done
UNPROVEN="$(printf '%s' "$UNPROVEN" | tr ' ' '\n' | grep -v '^$' | tr '\n' ' ' || true)"
[ -n "${UNPROVEN// /}" ] || exit 0

# Loop-safe cap: <=2 blocks at the same HEAD.
SESS_DIR="$ROOT/.claude/sessions"; mkdir -p "$SESS_DIR" 2>/dev/null || exit 0
COUNTER="$SESS_DIR/${SESSION_ID}.visualcount"
PREV_HEAD=""; PREV_COUNT=0
if [ -f "$COUNTER" ]; then
  PREV_HEAD="$(cut -d' ' -f1 "$COUNTER" 2>/dev/null || echo)"
  PREV_COUNT="$(cut -d' ' -f2 "$COUNTER" 2>/dev/null || echo 0)"
fi
case "$PREV_COUNT" in ''|*[!0-9]*) PREV_COUNT=0 ;; esac
if [ "$PREV_HEAD" = "$HEAD" ]; then
  [ "$PREV_COUNT" -ge 2 ] && exit 0
  NEW_COUNT=$((PREV_COUNT + 1))
else NEW_COUNT=1; fi
printf '%s %s\n' "$HEAD" "$NEW_COUNT" > "$COUNTER" 2>/dev/null || true

MSG="You changed UI owned by these design rungs and none has a passing verdict at this commit: ${UNPROVEN%% }. Run \`/visual-verify\` and cite the measured diff ratios. A green build is not a matching design. If a rung diverges from the design on purpose, record it in the verdict as \`diverged intentionally: <reason>\` — that clears the gate, and it must be your own reason, not a guess at what the designer meant."
jq -nc --arg r "$MSG" --arg c "$MSG  (visual-gate ${NEW_COUNT}/2 at this commit)" \
  '{decision:"block", reason:$r, hookSpecificOutput:{hookEventName:"Stop", additionalContext:$c}}'
exit 0
