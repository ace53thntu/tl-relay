#!/bin/sh
trap 'printf "tl-relay: require-secret-guard.sh stopped before reaching a decision. Run it by hand to see why.\n" >&2; exit 2' EXIT
set -u

/bin/cat >/dev/null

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

in_temporary() {
  case "$1" in /tmp/*|/private/tmp/*|/var/folders/*|/private/var/folders/*) return 0 ;; esac
  [ -n "${TMPDIR-}" ] || return 1
  case "$1" in "${TMPDIR%/}"/*) return 0 ;; esac
  return 1
}

[ -n "${TL_RELAY_HOME-}" ] || deny "TL_RELAY_HOME is not set, so the secret guard cannot be checked."
canary="$TL_RELAY_HOME/secret-guard/canary/.env"
[ -f "$canary" ] || deny "$canary: canary missing. Run sdlc.py install to create it."
if error=$(LC_ALL=C /bin/cat "$canary" 2>&1 >/dev/null); then
  cause="Check the secret guard wrapper in the Claude settings."
  if in_temporary "$canary"; then
    cause="TL_RELAY_HOME is under a temporary directory, which the sandbox leaves open; move it."
  fi
  deny "$canary: sandbox is not active, a protected file was readable. $cause"
fi
case "$error" in
  *"Operation not permitted"*) ;;
  *) deny "$canary: the canary read failed without a sandbox denial: $error" ;;
esac
control="$TL_RELAY_HOME/secret-guard/canary/control.txt"
/bin/cat "$control" >/dev/null 2>&1 ||
  deny "$control: cannot read this ordinary file, so the canary denial proves nothing. Run sdlc.py install to create it."
trap - EXIT
exit 0
