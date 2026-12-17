#!/bin/sh
trap 'printf "tl-relay: require-secret-guard.sh stopped before reaching a decision. Run it by hand to see why.\n" >&2; exit 2' EXIT
set -u

deny() {
  jq -n --arg r "tl-relay: $1" \
    '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:$r}}' || exit 2
  trap - EXIT
  exit 0
}

if [ "${TL_RELAY_GUARD_MODE-deny}" = log ]; then
  trap - EXIT
  exit 0
fi

[ -n "${TL_RELAY_HOME-}" ] || deny "TL_RELAY_HOME is not set, so the secret guard cannot be checked."
canary="$TL_RELAY_HOME/secret-guard/canary/.env"
[ -f "$canary" ] || deny "$canary: canary missing. Run sdlc.py install to create it."
if cat "$canary" >/dev/null 2>&1; then
  deny "$canary: sandbox is not active, a protected file was readable. Check the secret guard wrapper in the Claude settings."
fi
trap - EXIT
exit 0
