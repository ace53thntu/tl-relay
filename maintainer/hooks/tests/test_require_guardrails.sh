#!/bin/sh
. "$(dirname "$0")/lib.sh"
H="$(dirname "$0")/../require-guardrails.sh"

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
printf '#!/bin/sh\nexit 0\n' > "$TMP/a.sh"; printf '#!/bin/sh\nexit 0\n' > "$TMP/b.sh"
mkdir "$TMP/dir.sh"

frag() { printf '{"hooks":{"%s":[{"matcher":"%s","hooks":[{"type":"command","command":"/bin/sh %s%s%s"}]}]}}\n' "$1" "$2" "'" "$3" "'"; }
frag PreToolUse   '*'  "$TMP/a.sh"    > "$TMP/ufrag.json";  cp "$TMP/ufrag.json" "$TMP/usettings.json"
frag SessionStart '*'  "$TMP/b.sh"    > "$TMP/pfrag.json";  cp "$TMP/pfrag.json" "$TMP/psettings.json"
frag PostToolUse  '*'  "$TMP/a.sh"    > "$TMP/moved.json"
frag PreToolUse   Bash "$TMP/a.sh"    > "$TMP/narrow.json"
frag PreToolUse   '*'  "$TMP/gone.sh" > "$TMP/ghost.json"
frag PreToolUse   '*'  "$TMP/dir.sh"  > "$TMP/dir.json"
printf '{"hooks":{"PreToolUse":[{"matcher":"*","hooks":[{"type":"command","command":"/usr/bin/python3 %s"}]}]}}\n' "$TMP/a.sh" > "$TMP/bare.json"
jq '.hooks.Stop = [{"hooks":[{"type":"prompt","prompt":"check"}]}]' "$TMP/usettings.json" > "$TMP/withprompt.json"
jq '.hooks.Stop = [{"matcher":"Bash"}]' "$TMP/usettings.json" > "$TMP/nohooks.json"
printf '{"hooks":{}}\n' > "$TMP/empty.json"
printf 'not json\n'     > "$TMP/corrupt.json"

SHELLDIR="$TMP/guard/maintainer/hooks"
mkdir -p "$SHELLDIR"
printf '#!/bin/sh\nexit 0\n' > "$SHELLDIR/secret-guard-shell.py"; printf '#!/bin/sh\nexit 0\n' > "$TMP/g.sh"; printf '#!/bin/sh\nexit 0\n' > "$TMP/gf.py"
printf '{"hooks":{"PreToolUse":[{"matcher":"Bash","hooks":[{"type":"command","command":"TL_RELAY_HOME=%s/home-dir%s /bin/sh %s%s%s"}]},{"matcher":"Read|Edit","hooks":[{"type":"command","command":"/usr/bin/python3 -I %s%s%s"}]}]}}\n' "'" "'" "'" "$TMP/g.sh" "'" "'" "$TMP/gf.py" "'" > "$TMP/gfrag.json"
jq --arg p "$SHELLDIR/secret-guard-shell.py" '. + {env:{CLAUDE_CODE_SHELL_PREFIX:$p,TL_RELAY_GUARD_MODE:"deny"}}' "$TMP/gfrag.json" > "$TMP/gsettings.json"
jq 'del(.hooks.PreToolUse[0])' "$TMP/gsettings.json" > "$TMP/glost.json"
jq 'del(.env)' "$TMP/gsettings.json" > "$TMP/gnoprefix.json"
jq '.env.CLAUDE_CODE_SHELL_PREFIX = "WRONG_PREFIX_VALUE/other.py"' "$TMP/gsettings.json" > "$TMP/gwrongprefix.json"
jq --arg p "$TMP/guard/gone/secret-guard-shell.py" '.env.CLAUDE_CODE_SHELL_PREFIX = $p' "$TMP/gsettings.json" > "$TMP/gghostprefix.json"
sed 's/python3 -I /python3 /' "$TMP/gsettings.json" > "$TMP/gnoi.json"
jq -s '{hooks: {PreToolUse: (.[0].hooks.PreToolUse + .[1].hooks.PreToolUse)}, env: .[1].env}' "$TMP/usettings.json" "$TMP/gsettings.json" > "$TMP/both.json"
ln -s "$TMP/both.json" "$TMP/bothlink.json"

ROOT=$(cd "$TMP" && pwd -P)/root
mkdir "$ROOT"
# CLAUDE_PROJECT_DIR is cleared so the payload's cwd decides, as in a session
# that does not export it.
call() { # tool, cwd, user-settings-list, user-fragment, project-settings
  printf '{"tool_name":"%s","cwd":"%s","tool_input":{"command":"ls"}}' "$1" "$2" \
  | CLAUDE_PROJECT_DIR="${PROJECT_DIR:-}" \
    TL_RELAY_ROOT="$ROOT" TL_RELAY_COMPARE="$(dirname "$0")/../compare.jq" \
    TL_RELAY_USER_FRAGMENT="${4:-$TMP/ufrag.json}" TL_RELAY_FRAGMENT="$TMP/pfrag.json" \
    TL_RELAY_USER_SETTINGS="$3" TL_RELAY_SETTINGS="${5:-$TMP/psettings.json}" \
    TL_RELAY_GUARD_FRAGMENT="${GF:-$TMP/gfrag.json}" TL_RELAY_GUARD_SETTINGS="${GS:-}" sh "$H" 2>/dev/null
  echo $? > "$TMP/rc"
}
allows() { [ "$(dec "$1")" != "deny" ] && [ "$(cat "$TMP/rc")" = 0 ]; }
dec() { printf '%s' "$1" | jq -r '.hookSpecificOutput.permissionDecision // ""' 2>/dev/null; }
rsn() { printf '%s' "$1" | jq -r '.hookSpecificOutput.permissionDecisionReason // ""' 2>/dev/null; }

o=$(call Bash "$ROOT" "$TMP/usettings.json")
allows "$o" && ok "allows Bash when everything is registered" || bad "denied: $(rsn "$o")"

o=$(call Bash "$ROOT" "$TMP/empty.json")
{ [ "$(dec "$o")" = "deny" ] && printf '%s' "$(rsn "$o")" | grep -qF "a.sh"; } && ok "denies and names the missing user hook" || bad "expected deny naming a.sh"

o=$(call Bash "$ROOT" "$TMP/moved.json")
[ "$(dec "$o")" = "deny" ] && ok "denies when a hook moved to another event" || bad "event drift must not pass"

o=$(call Bash "$ROOT" "$TMP/narrow.json")
[ "$(dec "$o")" = "deny" ] && ok "denies when a matcher was narrowed" || bad "matcher drift must not pass"

o=$(call Bash "$ROOT" "$TMP/ghost.json" "$TMP/ghost.json")
{ [ "$(dec "$o")" = "deny" ] && printf '%s' "$(rsn "$o")" | grep -qF "gone.sh"; } && ok "denies when a registered script does not exist" || bad "a registration pointing at nothing must fail closed"

o=$(call Bash "$ROOT" "$TMP/dir.json" "$TMP/dir.json")
{ [ "$(dec "$o")" = "deny" ] && printf '%s' "$(rsn "$o")" | grep -qF "dir.sh"; } && ok "denies when the script path is a directory" || bad "a directory is not a script"

o=$(call Bash "$ROOT" "$TMP/bare.json" "$TMP/bare.json")
{ [ "$(dec "$o")" = "deny" ] && printf '%s' "$(rsn "$o")" | grep -qF "no quoted script path"; } && ok "denies a fragment entry whose script path cannot be checked" || bad "an unquoted command skips the existence check"

o=$(call Bash "$ROOT" "$TMP/usettings.json" "$TMP/empty.json")
{ [ "$(dec "$o")" = "deny" ] && printf '%s' "$(rsn "$o")" | grep -qF "lists no hooks"; } && ok "denies on a fragment that requires nothing" || bad "an empty fragment must not switch the check off"

o=$(call Bash "$ROOT" "$TMP/usettings.json" "$TMP/corrupt.json")
[ "$(dec "$o")" = "deny" ] && ok "denies on a corrupt fragment" || bad "corrupt fragment must fail closed"

o=$(call Bash "$ROOT" "$TMP/usettings.json" "$TMP/nope.json")
[ "$(dec "$o")" = "deny" ] && ok "denies on an absent fragment" || bad "absent fragment must fail closed"

o=$(call Bash "$ROOT" "$TMP/withprompt.json")
allows "$o" && ok "allows when the live file also holds a prompt hook" || bad "denied: $(rsn "$o")"

o=$(call Bash "$ROOT" "$TMP/nohooks.json")
allows "$o" && ok "allows when a live matcher object has no hooks array" || bad "denied: $(rsn "$o")"

o=$(call Bash "$ROOT" "$TMP/usettings.json:$TMP/usettings.json")
allows "$o" && ok "allows when every config directory is registered" || bad "denied: $(rsn "$o")"

o=$(call Bash "$ROOT" "$TMP/usettings.json:$TMP/empty.json")
{ [ "$(dec "$o")" = "deny" ] && printf '%s' "$(rsn "$o")" | grep -qF "empty.json"; } && ok "denies and names the config directory that lost the hook" || bad "a second config directory must not go unguarded"

o=$(call Bash "$ROOT" "$TMP/usettings.json:$TMP/nope.json")
[ "$(dec "$o")" = "deny" ] && ok "denies when a listed settings file is absent" || bad "absent settings must fail closed"

o=$(call Bash "$ROOT" "$TMP/usettings.json" "" "$TMP/empty.json")
{ [ "$(dec "$o")" = "deny" ] && printf '%s' "$(rsn "$o")" | grep -qF "b.sh"; } && ok "denies and names the missing project hook at the root" || bad "expected deny naming b.sh"

o=$(call Bash "$TMP" "$TMP/usettings.json" "" "$TMP/empty.json")
allows "$o" && ok "ignores the project pair outside the root" || bad "must not require project hooks in a sub-repo session"

o=$(PROJECT_DIR="$ROOT" call Bash "$TMP" "$TMP/usettings.json" "" "$TMP/empty.json")
[ "$(dec "$o")" = "deny" ] && ok "keeps the project pair after a cd out of the root" || bad "a cd must not drop the project hooks"

o=$(PROJECT_DIR="$ROOT/" call Bash "$TMP" "$TMP/usettings.json" "" "$TMP/empty.json")
[ "$(dec "$o")" = "deny" ] && ok "keeps the project pair when the root is spelled with a trailing slash" || bad "a trailing slash must not skip the project hooks"

for t in Read Edit Write; do
  o=$(call "$t" "$ROOT" "$TMP/empty.json")
  allows "$o" && ok "always allows $t so the operator can repair" || bad "$t must never be denied"
done

o=$(call Bash "$ROOT" "$TMP/empty.json")
printf '%s' "$o" | jq -e . >/dev/null 2>&1 && ok "deny output is valid JSON" || bad "invalid JSON lets the tool proceed"

o=$(call Bash "$ROOT" "$TMP/usettings.json")
allows "$o" && ok "allows when no profile is guarded" || bad "denied: $(rsn "$o")"

o=$(GF="$TMP/nope.json" call Bash "$ROOT" "$TMP/usettings.json")
allows "$o" && ok "never reads the guard fragment when no profile is guarded" || bad "denied: $(rsn "$o")"

o=$(GS="$TMP/gsettings.json" call Bash "$ROOT" "$TMP/usettings.json")
allows "$o" && ok "allows when every guarded profile is registered" || bad "denied: $(rsn "$o")"

o=$(GS="$TMP/gsettings.json:$TMP/gsettings.json" call Bash "$ROOT" "$TMP/usettings.json")
allows "$o" && ok "allows two guarded profiles that are both registered" || bad "denied: $(rsn "$o")"

o=$(GS="$TMP/glost.json" call Bash "$ROOT" "$TMP/usettings.json")
{ [ "$(dec "$o")" = "deny" ] && printf '%s' "$(rsn "$o")" | grep -qF "glost.json" && printf '%s' "$(rsn "$o")" | grep -qF "g.sh"; } && ok "denies and names the guarded profile that lost a guard hook" || bad "lost guard hook passed: $(rsn "$o")"

o=$(GS="$TMP/gnoi.json" call Bash "$ROOT" "$TMP/usettings.json")
{ [ "$(dec "$o")" = "deny" ] && printf '%s' "$(rsn "$o")" | grep -qF "gnoi.json"; } && ok "denies a file-hook command that lost the -I flag" || bad "command without -I passed: $(rsn "$o")"

o=$(GS="$TMP/gnoprefix.json" call Bash "$ROOT" "$TMP/usettings.json")
{ [ "$(dec "$o")" = "deny" ] && printf '%s' "$(rsn "$o")" | grep -qF "gnoprefix.json" && printf '%s' "$(rsn "$o")" | grep -qF "CLAUDE_CODE_SHELL_PREFIX"; } && ok "denies and names the guarded profile without the shell prefix" || bad "missing prefix passed: $(rsn "$o")"

o=$(GS="$TMP/gwrongprefix.json" call Bash "$ROOT" "$TMP/usettings.json")
{ [ "$(dec "$o")" = "deny" ] && printf '%s' "$(rsn "$o")" | grep -qF "gwrongprefix.json" && ! printf '%s' "$(rsn "$o")" | grep -qF "WRONG_PREFIX_VALUE"; } && ok "denies a wrong shell prefix without printing it" || bad "wrong prefix: $(rsn "$o")"

o=$(GS="$TMP/gghostprefix.json" call Bash "$ROOT" "$TMP/usettings.json")
{ [ "$(dec "$o")" = "deny" ] && printf '%s' "$(rsn "$o")" | grep -qF "gghostprefix.json" && ! printf '%s' "$(rsn "$o")" | grep -qF "$TMP/guard/gone"; } && ok "denies a shell prefix whose script is missing without printing it" || bad "ghost prefix: $(rsn "$o")"

o=$(GS="$TMP/gsettings.json" GF="$TMP/nope.json" call Bash "$ROOT" "$TMP/usettings.json")
{ [ "$(dec "$o")" = "deny" ] && printf '%s' "$(rsn "$o")" | grep -qF "nope.json"; } && ok "denies when the guard fragment is missing" || bad "missing guard fragment passed: $(rsn "$o")"

o=$(GS="$TMP/gsettings.json" GF="$TMP" call Bash "$ROOT" "$TMP/usettings.json")
[ "$(dec "$o")" = "deny" ] && ok "denies when the guard fragment is unreadable" || bad "unreadable guard fragment passed"

o=$(GS="$TMP/nope.json" call Bash "$ROOT" "$TMP/usettings.json")
{ [ "$(dec "$o")" = "deny" ] && printf '%s' "$(rsn "$o")" | grep -qF "nope.json"; } && ok "denies when a guarded settings file is absent" || bad "absent guarded settings passed"

o=$(GS="$TMP/bothlink.json" call Bash "$ROOT" "$TMP/both.json")
allows "$o" && ok "allows a profile in both lists under two spellings" || bad "denied: $(rsn "$o")"

o=$(GS="$TMP/gsettings.json" call Bash "$ROOT" "$TMP/both.json")
allows "$o" && ok "allows user hooks next to guard hooks in one file" || bad "denied: $(rsn "$o")"

o=$(GS="$TMP/both.json" call Bash "$ROOT" "$TMP/usettings.json")
allows "$o" && ok "allows guard comparison against a file that also holds user hooks" || bad "denied: $(rsn "$o")"

for t in Read Edit Write; do
  o=$(GS="$TMP/glost.json" call "$t" "$ROOT" "$TMP/usettings.json")
  allows "$o" && ok "always allows $t when a guarded profile lost a hook" || bad "$t must never be denied"
done

bare() {
  printf '{"tool_name":"Bash","cwd":"%s","tool_input":{"command":"ls"}}' "$ROOT" \
  | env -u TL_RELAY_HOME -u TL_RELAY_ROOT -u TL_RELAY_USER_FRAGMENT -u TL_RELAY_FRAGMENT \
      -u TL_RELAY_USER_SETTINGS -u TL_RELAY_SETTINGS -u TL_RELAY_GUARD_FRAGMENT -u TL_RELAY_GUARD_SETTINGS CLAUDE_PROJECT_DIR= \
      TL_RELAY_COMPARE="$(dirname "$0")/../compare.jq" "$@" sh "$H" 2>/dev/null
  echo $? > "$TMP/rc"
}
o=$(bare)
{ [ "$(dec "$o")" = "deny" ] && printf '%s' "$(rsn "$o")" | grep -qF "TL_RELAY_ROOT is unset" && printf '%s' "$(rsn "$o")" | grep -qF "sdlc.py install"; } && ok "names an unset variable and sdlc.py install" || bad "unset variables not reported: $(rsn "$o")"

mkdir "$TMP/ahome"
printf 'TL_RELAY_ROOT=%s\nTL_RELAY_USER_FRAGMENT=%s\nTL_RELAY_FRAGMENT=%s\nTL_RELAY_USER_SETTINGS=%s\nTL_RELAY_SETTINGS=%s\n' \
  "$ROOT" "$TMP/ufrag.json" "$TMP/pfrag.json" "$TMP/usettings.json" "$TMP/psettings.json" > "$TMP/ahome/env.sh"
o=$(bare TL_RELAY_HOME="$TMP/ahome")
allows "$o" && ok "reads the five variables from env.sh under the home" || bad "env.sh ignored: $(rsn "$o")"

printf 'TL_RELAY_ROOT=%s\nTL_RELAY_USER_FRAGMENT=%s\nTL_RELAY_FRAGMENT=%s\nTL_RELAY_USER_SETTINGS=%s\nTL_RELAY_SETTINGS=%s\nTL_RELAY_GUARD_FRAGMENT=%s\nTL_RELAY_GUARD_SETTINGS=%s\n' \
  "$ROOT" "$TMP/ufrag.json" "$TMP/pfrag.json" "$TMP/usettings.json" "$TMP/psettings.json" "$TMP/gfrag.json" "$TMP/gsettings.json" > "$TMP/ahome/env.sh"
o=$(bare TL_RELAY_HOME="$TMP/ahome")
allows "$o" && ok "reads the guard variables from env.sh" || bad "guard variables ignored: $(rsn "$o")"
o=$(bare TL_RELAY_HOME="$TMP/ahome" TL_RELAY_GUARD_SETTINGS="$TMP/glost.json")
{ [ "$(dec "$o")" = "deny" ] && printf '%s' "$(rsn "$o")" | grep -qF "glost.json"; } && ok "a guard variable set in the environment wins over env.sh" || bad "env.sh overrode the guard variable"
o=$(bare TL_RELAY_HOME="$TMP/ahome" TL_RELAY_GUARD_SETTINGS=)
allows "$o" && ok "an empty guard list from the environment is not replaced from env.sh" || bad "denied: $(rsn "$o")"
printf 'TL_RELAY_ROOT=%s\nTL_RELAY_USER_FRAGMENT=%s\nTL_RELAY_FRAGMENT=%s\nTL_RELAY_USER_SETTINGS=%s\nTL_RELAY_SETTINGS=%s\n' \
  "$ROOT" "$TMP/ufrag.json" "$TMP/pfrag.json" "$TMP/usettings.json" "$TMP/psettings.json" > "$TMP/ahome/env.sh"
o=$(bare TL_RELAY_HOME="$TMP/ahome")
allows "$o" && ok "an env.sh without guard variables is not reported as unset" || bad "denied: $(rsn "$o")"

o=$(bare TL_RELAY_HOME="$TMP/ahome" TL_RELAY_USER_SETTINGS="$TMP/empty.json")
{ [ "$(dec "$o")" = "deny" ] && printf '%s' "$(rsn "$o")" | grep -qF "empty.json"; } && ok "a variable set in the environment wins over env.sh" || bad "env.sh overrode the environment"

o=$(bare TL_RELAY_HOME="$TMP/ahome" TL_RELAY_USER_SETTINGS=)
{ [ "$(dec "$o")" = "deny" ] && printf '%s' "$(rsn "$o")" | grep -qF "TL_RELAY_USER_SETTINGS is unset"; } && ok "a variable exported empty is not replaced from env.sh" || bad "empty variable was overridden by env.sh"

mkdir "$TMP/badhome"
printf 'TL_RELAY_ROOT=%s\nif then\n' "$ROOT" > "$TMP/badhome/env.sh"
o=$(bare TL_RELAY_HOME="$TMP/badhome")
{ [ "$(dec "$o")" = "deny" ] && printf '%s' "$(rsn "$o")" | grep -qF "$TMP/badhome/env.sh failed to load"; } && ok "names env.sh when it fails to load" || bad "env.sh failure not reported: $(rsn "$o")"
printf '%s' "$(rsn "$o")" | grep -qF "is unset" && bad "a failed env.sh still lists unset variables: $(rsn "$o")" || ok "a failed env.sh is the only reason given"

o=$(bare TL_RELAY_HOME="$TMP/badhome" TL_RELAY_ROOT="$ROOT" TL_RELAY_USER_FRAGMENT="$TMP/ufrag.json" TL_RELAY_FRAGMENT="$TMP/pfrag.json" \
  TL_RELAY_USER_SETTINGS="$TMP/usettings.json" TL_RELAY_SETTINGS="$TMP/psettings.json")
allows "$o" && ok "a failed env.sh does not matter when the environment sets all five" || bad "denied although the environment sets all five: $(rsn "$o")"

NL="$TMP/nl
dir"
mkdir "$NL" "$TMP/nlhome"
cp "$TMP/usettings.json" "$NL/usettings.json"
printf "TL_RELAY_ROOT='%s'\nTL_RELAY_USER_FRAGMENT='%s'\nTL_RELAY_FRAGMENT='%s'\nTL_RELAY_USER_SETTINGS='%s'\nTL_RELAY_SETTINGS='%s'\n" \
  "$ROOT" "$TMP/ufrag.json" "$TMP/pfrag.json" "$NL/usettings.json" "$TMP/psettings.json" > "$TMP/nlhome/env.sh"
o=$(bare TL_RELAY_HOME="$TMP/nlhome")
allows "$o" && ok "keeps an env.sh value that spans lines" || bad "multi-line env.sh value cut short: $(rsn "$o")"

for extra in 'IFS=:' 'printf() { :; }' 'set -- ROOT'; do
  rm -rf "$TMP/xhome"; mkdir "$TMP/xhome"
  cp "$TMP/ahome/env.sh" "$TMP/xhome/env.sh"
  printf '%s\n' "$extra" >> "$TMP/xhome/env.sh"
  o=$(bare TL_RELAY_HOME="$TMP/xhome")
  allows "$o" && ok "env.sh with $extra still passes its values back" || bad "env.sh with $extra lost its values: $(rsn "$o")"
done

rm -rf "$TMP/xhome"; mkdir "$TMP/xhome"
cp "$TMP/ahome/env.sh" "$TMP/xhome/env.sh"
printf '_lg_vars=ROOT\n' >> "$TMP/xhome/env.sh"
o=$(bare TL_RELAY_HOME="$TMP/xhome")
{ [ "$(dec "$o")" = "deny" ] && printf '%s' "$(rsn "$o")" | grep -qF "$TMP/xhome/env.sh failed to load"; } && ok "env.sh cannot change the variable list" || bad "env.sh changed the variable list: $(rsn "$o")"

mkdir "$TMP/lhome"
printf 'AI_SDLC_ROOT=%s\nAI_SDLC_USER_FRAGMENT=%s\nAI_SDLC_FRAGMENT=%s\nAI_SDLC_USER_SETTINGS=%s\nAI_SDLC_SETTINGS=%s\n' \
  "$ROOT" "$TMP/ufrag.json" "$TMP/pfrag.json" "$TMP/usettings.json" "$TMP/psettings.json" > "$TMP/lhome/env.sh"
o=$(bare AI_SDLC_HOME="$TMP/lhome")
{ [ "$(dec "$o")" = "deny" ] && printf '%s' "$(rsn "$o")" | grep -qF "TL_RELAY_ROOT is unset"; } && ok "the old home variable is ignored" || bad "AI_SDLC_HOME was honoured: $(rsn "$o")"

mkdir "$TMP/nohome"
o=$(bare TL_RELAY_HOME="$TMP/nohome" AI_SDLC_ROOT="$ROOT" AI_SDLC_USER_FRAGMENT="$TMP/ufrag.json" AI_SDLC_FRAGMENT="$TMP/pfrag.json" \
  AI_SDLC_USER_SETTINGS="$TMP/usettings.json" AI_SDLC_SETTINGS="$TMP/psettings.json")
{ [ "$(dec "$o")" = "deny" ] && printf '%s' "$(rsn "$o")" | grep -qF "TL_RELAY_ROOT is unset"; } && ok "the five old names are ignored" || bad "the old names were honoured: $(rsn "$o")"

# A PATH holding everything the hook needs except jq. An empty PATH would also
# remove cat, and the test would pass for the wrong reason.
mkdir "$TMP/bin"
for b in dirname cat tr; do ln -s "$(command -v "$b")" "$TMP/bin/$b"; done
err=$(printf '{"tool_name":"Bash","cwd":"%s","tool_input":{"command":"ls"}}' "$ROOT" \
  | CLAUDE_PROJECT_DIR= TL_RELAY_ROOT="$ROOT" TL_RELAY_COMPARE="$(dirname "$0")/../compare.jq" \
    TL_RELAY_USER_FRAGMENT="$TMP/ufrag.json" TL_RELAY_FRAGMENT="$TMP/pfrag.json" \
    TL_RELAY_USER_SETTINGS="$TMP/empty.json" TL_RELAY_SETTINGS="$TMP/psettings.json" \
    PATH="$TMP/bin" /bin/sh "$H" 2>&1 >/dev/null)
rc=$?
{ [ $rc -eq 2 ] && printf '%s' "$err" | grep -qF "jq not found"; } && ok "blocks with exit 2 and a reason when jq is unavailable" || bad "rc=$rc err='$err'"

report
