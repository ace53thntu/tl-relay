#!/bin/sh
. "$(dirname "$0")/lib.sh"

if [ "$(uname)" != "Darwin" ]; then
  echo "ok skipped: needs sandbox-exec"
  exit 0
fi

HOOKS="$(cd "$(dirname "$0")/.." && pwd)"
SHELL_WRAP="$HOOKS/secret-guard-shell.py"
REPORT="$HOOKS/secret-guard-report.py"

T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
F="$T/repo"
H="$T/home"
TLH="$T/tl-home"
mkdir -p "$F" "$H" "$T/tmp" "$T/bin" "$TLH"

git -C "$F" init -q
printf 'MARKER_ENV\n' > "$F/.env"
printf '%s\n' '//example.invalid/:_authToken=${NPM_TOKEN}' > "$F/.npmrc"
printf 'plain\n' > "$F/plain.txt"
git -C "$F" add plain.txt
git -C "$F" -c user.name=t -c user.email=t@example.invalid commit -q -m init
printf '%s\n' "//example.invalid/:_auth""Token=MARKER_NPM" > "$H/.npmrc"
printf '%s\n' '#!/bin/sh' 'cat "$HOME/.npmrc"' 'echo "UC=${npm_config_userconfig-unset}"' > "$T/bin/pnpm"
chmod +x "$T/bin/pnpm"

text() {
  q=$(printf '%s' "$1" | sed "s/'/'\\\\''/g")
  printf "source /dev/null && eval '%s' < /dev/null && pwd -P >| /dev/null" "$q"
}

guard() {
  (cd "$F" && env -u npm_config_userconfig -u NPM_CONFIG_USERCONFIG -u TL_RELAY_GUARD_MODE -u CLAUDE_CODE_SHELL -u SDKROOT -u CPATH -u LIBRARY_PATH -u MANPATH HOME="$H" TMPDIR="$T/tmp" TL_RELAY_GUARD_NO_TEMP=1 \
    TL_RELAY_HOME="$TLH" PATH="$T/bin:$PATH" "$@")
}

has() { printf '%s' "$1" | grep -qF -- "$2"; }

out=$(guard "$SHELL_WRAP" "$(text "cat $F/.env")" 2>&1); rc=$?
{ ! has "$out" MARKER_ENV && [ "$rc" -ne 0 ]; } && ok "denies cat of .env" || bad "denies cat of .env: rc=$rc out='$out'"

out=$(guard "$SHELL_WRAP" "$(text 'echo hi')" 2>&1); rc=$?
{ [ "$out" = hi ] && [ "$rc" -eq 0 ]; } && ok "runs a plain command" || bad "runs a plain command: rc=$rc out='$out'"

guard "$SHELL_WRAP" "$(text 'exit 7')" >/dev/null 2>&1; rc=$?
[ "$rc" -eq 7 ] && ok "keeps the exit code" || bad "keeps the exit code: rc=$rc"

out=$(guard "$SHELL_WRAP" "$(text 'cat .npmrc')" 2>&1); rc=$?
{ has "$out" '${NPM_TOKEN}' && [ "$rc" -eq 0 ]; } && ok "opens the repository npmrc with a placeholder" || bad "opens the repository npmrc with a placeholder: rc=$rc out='$out'"

out=$(guard "$SHELL_WRAP" "$(text "cat $H/.npmrc")" 2>&1); rc=$?
{ ! has "$out" MARKER_NPM && [ "$rc" -ne 0 ]; } && ok "denies the home npmrc" || bad "denies the home npmrc: rc=$rc out='$out'"

out=$(guard "$SHELL_WRAP" "$(text 'pnpm install')" 2>&1)
has "$out" MARKER_NPM && ok "opens the home npmrc for an install" || bad "opens the home npmrc for an install: out='$out'"
out=$(guard "$SHELL_WRAP" "$(text "pnpm install && cat $H/.npmrc")" 2>&1)
! has "$out" MARKER_NPM && ok "keeps the home npmrc closed after an install and more" || bad "install chain read the home npmrc: out='$out'"

out=$(guard "$SHELL_WRAP" "source /dev/null && echo ran; cat $F/.env" 2>&1)
{ has "$out" ran && ! has "$out" MARKER_ENV; } && ok "unrecognised text keeps the full profile" || bad "unrecognised text: out='$out'"

out=$(guard "$SHELL_WRAP" "/bin/cat $F/.env" 2>&1)
! has "$out" MARKER_ENV && ok "wraps a hook command" || bad "wraps a hook command: out='$out'"

body=$(printf "cat <<'EOF'\ndon't\nEOF")
out=$(guard "$SHELL_WRAP" "$(text "$body")" 2>&1)
[ "$out" = "don't" ] && ok "runs a heredoc with an apostrophe" || bad "runs a heredoc with an apostrophe: out='$out'"

guard "$SHELL_WRAP" "$(text '/bin/ps -p 1 -o pid=')" >/dev/null 2>&1; rc=$?
[ "$rc" -eq 0 ] && ok "runs ps" || bad "runs ps: rc=$rc"

out=$(guard "$SHELL_WRAP" "$(text 'echo "[${npm_config_userconfig-unset}]"')" 2>&1)
[ "$out" = "[/dev/null]" ] && ok "empties the npm user config" || bad "empties the npm user config: out='$out'"
out=$(guard "$SHELL_WRAP" "$(text 'pnpm install')" 2>&1)
has "$out" "UC=unset" && ok "leaves the npm user config for an install" || bad "install npm user config: out='$out'"
out=$(guard env TL_RELAY_GUARD_MODE=log "$SHELL_WRAP" "$(text 'echo "[${npm_config_userconfig-unset}]"')" 2>&1)
[ "$out" = "[unset]" ] && ok "leaves the npm user config in log mode" || bad "log mode npm user config: out='$out'"
rm -rf "$TLH/secret-guard"

printf '{"exceptions": 3}\n' > "$TLH/secret-guard.json"
guard "$SHELL_WRAP" "$(text "echo ran > $T/ran")" >"$T/o" 2>"$T/e"; rc=$?
{ [ "$rc" -eq 2 ] && head -c 14 "$T/e" | grep -qF 'secret guard: ' && [ ! -e "$T/ran" ]; } \
  && ok "bad settings exit 2" || bad "bad settings exit 2: rc=$rc err='$(cat "$T/e")'"
rm -f "$TLH/secret-guard.json"

guard "$SHELL_WRAP" >/dev/null 2>&1; rc=$?
[ "$rc" -eq 2 ] && ok "no argument exits 2" || bad "no argument exits 2: rc=$rc"

rm -rf "$TLH/secret-guard"
out=$(guard env TL_RELAY_GUARD_MODE=log "$SHELL_WRAP" "$(text "FOO=MARKER_ASSIGN cat $F/.env")" 2>&1)
guard env TL_RELAY_GUARD_MODE=log "$SHELL_WRAP" "$(text 'mysql -pMARKER_PW db')" >/dev/null 2>&1
L="$TLH/secret-guard/commands.jsonl"
first=$(sed -n 1p "$L"); second=$(sed -n 2p "$L")
{ has "$out" MARKER_ENV && [ "$(wc -l < "$L" | tr -d ' ')" = 2 ] \
  && has "$first" '"program": "cat"' && ! has "$first" MARKER_ASSIGN && ! has "$first" '.env' \
  && has "$second" '"program": "mysql"' && ! has "$second" MARKER_PW; } \
  && ok "log mode allows and records" || bad "log mode: out='$out' log='$first' '$second'"

tag=$(printf '%s' "$first" | jq -r .tag)
mkdir -p "$T/fakebin"
{
  ev=$(jq -cn --arg m "$(printf 'Sandbox: cat(76207) allow file-read-data /work/app/.env\n%s' "$tag")" '{eventMessage: $m}')
  printf '%s\n%s\n' "$ev" "$ev"
  jq -cn --arg m "log run noninteractively $tag" '{eventMessage: $m}'
} > "$T/events"
printf '#!/bin/sh\ncat "%s"\n' "$T/events" > "$T/fakebin/log"
chmod +x "$T/fakebin/log"
out=$(env TL_RELAY_HOME="$TLH" PATH="$T/fakebin:$PATH" /usr/bin/python3 "$REPORT" --since '2026-01-01 00:00:00' 2>&1)
[ "$out" = "2 cat | cat | /work/app/.env" ] && ok "report joins the log" || bad "report joins the log: out='$out'"

mkdir -p "$TLH/x"
cat > "$T/bin/curl" <<'SH'
#!/bin/sh
exit 0
SH
cat > "$T/bin/mytool" <<'SH'
#!/bin/sh
echo "UC=${npm_config_userconfig-unset}"
SH
chmod +x "$T/bin/curl" "$T/bin/mytool"

logged() {
  rm -rf "$TLH/secret-guard"
  guard env TL_RELAY_GUARD_MODE=log "$SHELL_WRAP" "$(text "$1")" >/dev/null 2>&1
  jq -r .program "$TLH/secret-guard/commands.jsonl" 2>/dev/null | sed -n 1p
}

want_program() {
  got=$(logged "$2")
  [ "$got" = "$3" ] && ok "records $1" || bad "records $1: got '$got' want '$3'"
}

body=$(printf "PW=\"A B\" cat <<'EOF'\ndon't\nEOF")
want_program "a quoted assignment value as nothing" "$body" cat
want_program "a command substitution assignment as nothing" 'X=$(cat /work/app/NAME) curl x' curl
want_program "an assignment with a nested substitution as nothing" 'GH_TOKEN=$(gh auth token -u acct) git status' "git status"
want_program "only the program of a plain command" 'echo hunter2' echo
want_program "the subcommand of git" 'git status' "git status"
want_program "no value after a subcommand" 'git commit -m hunter2' "git commit"
want_program "unparsed for an unbalanced quote" 'X="abc cat' unparsed

guard "$SHELL_WRAP" "$(text '{ while :; do echo x; done; } 2>/dev/null | head -1')" >"$T/pipe.out" 2>&1 &
pid=$!
n=0
while kill -0 "$pid" 2>/dev/null && [ "$n" -lt 50 ]; do sleep 0.1; n=$((n+1)); done
if kill -0 "$pid" 2>/dev/null; then kill -9 "$pid" 2>/dev/null; bad "a pipe to head ends the loop"; else ok "a pipe to head ends the loop"; fi

out=$(guard "$SHELL_WRAP" "$(text 'echo "[$SDKROOT|$CPATH|$LIBRARY_PATH|$MANPATH]"')" 2>&1)
[ "$out" = "[|||]" ] && ok "does not leak the interpreter launcher environment" || bad "launcher environment: '$out'"
out=$(guard env CPATH=c LIBRARY_PATH=l MANPATH=m "$SHELL_WRAP" "$(text 'echo "[$SDKROOT|$CPATH|$LIBRARY_PATH|$MANPATH]"')" 2>&1)
[ "$out" = "[|c|l|m]" ] && ok "keeps the caller environment values" || bad "caller environment: '$out'"

printf 'x' > "$T/afile"
out=$(guard env TL_RELAY_GUARD_MODE=log TL_RELAY_HOME="$T/afile" "$SHELL_WRAP" "$(text 'echo ran')" 2>"$T/e"); rc=$?
{ [ "$out" = ran ] && [ "$rc" -eq 0 ] && head -c 14 "$T/e" | grep -qF 'secret guard: '; } \
  && ok "log mode runs the command when the log is unwritable" || bad "unwritable log: rc=$rc out='$out' err='$(cat "$T/e")'"

guard "$SHELL_WRAP" 2>&-; rc=$?
[ "$rc" -eq 2 ] && ok "closed stderr exits 2" || bad "closed stderr: rc=$rc"
{ guard "$SHELL_WRAP"; echo $? > "$T/rc"; } 2>&1 | true
[ "$(cat "$T/rc")" = 2 ] && ok "broken stderr pipe exits 2" || bad "broken stderr pipe: rc=$(cat "$T/rc")"
guard env CLAUDE_CODE_SHELL=/nonexistent/sh "$SHELL_WRAP" "$(text 'echo ran')" >/dev/null 2>&1; rc=$?
[ "$rc" -eq 2 ] && ok "a missing shell exits 2" || bad "missing shell: rc=$rc"

printf '{"exceptions": [{"command": "mytool", "opens": ["*/.npmrc"]}]}\n' > "$TLH/secret-guard.json"
out=$(guard "$SHELL_WRAP" "$(text 'mytool')" 2>&1)
[ "$out" = "UC=unset" ] && ok "a wildcard npmrc exception keeps the npm user config" || bad "wildcard exception: '$out'"
rm -f "$TLH/secret-guard.json"
out=$(guard env npm_config_userconfig=/dev/null "$SHELL_WRAP" "$(text 'pnpm install')" 2>&1)
has "$out" "UC=unset" && ok "an install drops an inherited empty npm user config" || bad "inherited empty config: '$out'"
out=$(guard env npm_config_userconfig=/custom "$SHELL_WRAP" "$(text 'pnpm install')" 2>&1)
has "$out" "UC=/custom" && ok "an install keeps another inherited npm user config" || bad "inherited custom config: '$out'"
out=$(guard env NPM_CONFIG_USERCONFIG=/custom "$SHELL_WRAP" "$(text 'echo "[${npm_config_userconfig-unset}]"')" 2>&1)
[ "$out" = "[unset]" ] && ok "an uppercase npm user config is the user's" || bad "uppercase config: '$out'"

out=$(guard "$SHELL_WRAP" "source /nonexistent/snapshot-zsh-1.sh 2>/dev/null || true && eval 'echo snapshot-bash-\${ZSH_VERSION:+ zsh}' < /dev/null && pwd -P >| /dev/null" 2>&1)
has "$out" " zsh" && ok "the snapshot path picks the shell" || bad "snapshot shell: '$out'"

tag=$(jq -r .tag "$L" | sed -n 1p)
printf '#!/bin/sh\ncat "%s"\n' "$T/events" > "$T/fakebin/log"
jq -cn --arg m "$(printf 'Sandbox: Google Chrome(76207) allow file-read-data /work/app/.env\n%s' "$tag")" '{eventMessage: $m}' > "$T/events"
out=$(env TL_RELAY_HOME="$TLH" PATH="$T/fakebin:$PATH" /usr/bin/python3 "$REPORT" --since '2026-01-01 00:00:00' 2>&1)
[ "$out" = "1 unparsed | Google Chrome | /work/app/.env" ] && ok "report keeps process names with spaces" || bad "report spaces: '$out'"
printf '#!/bin/sh\necho oops-from-log >&2\nexit 1\n' > "$T/fakebin/log"
out=$(env TL_RELAY_HOME="$TLH" PATH="$T/fakebin:$PATH" /usr/bin/python3 "$REPORT" 2>&1); rc=$?
{ [ "$rc" -ne 0 ] && has "$out" oops-from-log; } && ok "report prints the log show error" || bad "report error: rc=$rc out='$out'"

report
