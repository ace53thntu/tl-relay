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
  (cd "$F" && env -u npm_config_userconfig -u NPM_CONFIG_USERCONFIG -u TL_RELAY_GUARD_MODE -u CLAUDE_CODE_SHELL -u DEVELOPER_DIR -u SDKROOT -u CPATH -u LIBRARY_PATH -u MANPATH -u LANG -u LC_ALL -u LC_CTYPE -u SHELLOPTS HOME="$H" TMPDIR="$T/tmp" TL_RELAY_GUARD_NO_TEMP=1 \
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
  guard env TL_RELAY_GUARD_MODE=log CLAUDE_CODE_SHELL=/usr/bin/true "$SHELL_WRAP" "$(text "$1")" >/dev/null 2>&1
  jq -r .program "$TLH/secret-guard/commands.jsonl" 2>/dev/null
}

want_program() {
  got=$(logged "$2")
  shape=$(jq -r .shape "$L" 2>/dev/null)
  { [ "$got" = "$3" ] && [ "$shape" != null ] && ! has "$shape" hunter2; } && ok "records $1" || bad "records $1: got '$got' want '$3' shape '$shape'"
}

want_shape() {
  logged "$2" >/dev/null
  shape=$(jq -r .shape "$L" 2>/dev/null)
  [ "$shape" = "$3" ] && ok "records the shape of $1" || bad "shape of $1: got '$shape' want '$3'"
}

NL='
'
BT='`'
want_program "unparsed for a quoted substitution with quotes inside" 'TOKEN="$(echo "my hunter2 pw" | base64)" curl x' unparsed
want_program "unparsed for a heredoc in an assignment" "MSG=\$(cat <<'EOF'${NL}rotate it (now) hunter2 today${NL}EOF${NL})" unparsed
want_program "unparsed for a default value" 'X=${Y:-my hunter2 x} curl' unparsed
want_program "unparsed for a quoted default value" 'X="${Y:-my "a hunter2 b" x}" curl' unparsed
want_program "unparsed for an ANSI quoted value" "X=\$'a\\'b hunter2 c' cat" unparsed
want_program "unparsed for a path inside a substitution" 'X="$(cat "/work/app/My Secret Notes.txt")" curl x' unparsed
want_program "unparsed for a plain substitution" 'X=$(cat /work/app/NAME) curl x' unparsed
want_program "unparsed for a backtick value" "X=${BT}echo my hunter2 pw${BT} curl" unparsed
want_program "unparsed for a backtick inside quotes" "X=\"${BT}echo \"my hunter2 pw\"${BT}\" curl" unparsed
want_program "unparsed for an array value" 'X=(my hunter2 x) curl' unparsed
want_program "unparsed for an arithmetic value" 'X=$((1+(2)*3)) curl x' unparsed
want_program "unparsed for an old arithmetic value" 'X=$[1 + hunter2 + 2] curl' unparsed
want_program "unparsed for an escaped blank" 'X=my\ hunter2 curl' unparsed
want_program "unparsed for an escaped quote" 'X="a\" hunter2 b" curl' unparsed
want_program "unparsed for a later substitution" 'A=1 X="$(echo "my hunter2 pw")" curl' unparsed
want_program "unparsed for a substitution after cd" 'cd /work/app && X="$(echo "my hunter2 pw")" curl' unparsed
want_program "unparsed for an unbalanced quote" 'X="abc cat' unparsed
want_program "unparsed for an assignment and a semicolon" "X=1; cat $F/plain.txt" unparsed
want_program "unparsed for an assignment and a newline" "X=1${NL}cat $F/plain.txt" unparsed
want_program "unparsed for an assignment alone" 'X=1' unparsed
want_program "unparsed for a comment" "# rotate hunter2${NL}ls" unparsed
want_program "unparsed for a leading heredoc" "<<EOF cat${NL}hunter2${NL}EOF" unparsed
want_program "unparsed for a quoted program" '"my hunter2" x' unparsed

body=$(printf "PW=\"A B\" cat <<'EOF'\ndon't\nEOF")
want_program "the program after a quoted value" "$body" cat
want_program "the program after a single quoted value" "X='my \"\$(hunter2)\" x' curl y" curl
want_program "the program after plain variables" 'PATH=$HOME/bin:"$PATH" A=1 curl x' curl
want_program "the program after a quoted cd" 'cd "/work/app/My Secret Notes" && ls x' ls
want_program "the program after the permitted token prefix" 'GH_TOKEN=$(gh auth token -u acct) git status' "git status"
want_program "the program after cd and the token prefix" 'cd /work/app && GH_TOKEN=$(gh auth token -u acct) gh pr view 5' "gh pr"
want_program "the program after leading blanks" "${NL}  git status" "git status"
want_program "only the program of a plain command" 'echo hunter2' echo
want_program "the subcommand of git" 'git status' "git status"
want_program "no option value" 'git commit -m hunter2' "git commit"
for pair in "vault login" "npx foo"; do
  want_program "only the program of $pair" "$pair hunter2" "${pair%% *}"
done
for pair in "git checkout" "gh browse" "npm install" "pnpm add" "yarn run" "docker run" "kubectl edit" "helm uninstall" \
  "aws myalias" "az find" "terraform output" "cargo login" "go run" "brew install"; do
  want_program "no value after $pair" "$pair hunter2" "$pair"
done
want_program "the last segment of a dot path" './gradlew build' gradlew
want_program "the last segment of a parent path" '../tools/run.sh x' run.sh
want_program "the last segment of a relative path" 'node_modules/.bin/jest x' jest
want_program "the last segment of a home path" '~/bin/tool x' tool
want_program "the last segment and the subcommand" '/usr/bin/git status' "git status"

want_shape "a compound command" 'cd /work/app && git fetch origin | tail -3' 'cd _ && git fetch _ | tail _'
want_shape "a loop after a comment" "# sync${NL}for r in a b; do git -C \$r pull; done" 'for _ ; do git _ pull ; done'
want_shape "an assignment" 'API_TOKEN=hunter2 curl x' '_ curl _'

mkdir -p "$T/broken/maintainer/hooks" "$T/broken/skills/run-plan/scripts"
cp "$SHELL_WRAP" "$T/broken/maintainer/hooks/"
cp "$HOOKS"/../../skills/run-plan/scripts/secret_guard*.py "$T/broken/skills/run-plan/scripts/"
printf '\n\ndef command_shape(command):\n    raise ValueError(command)\n' >> "$T/broken/skills/run-plan/scripts/secret_guard_shape.py"
rm -rf "$TLH/secret-guard"
out=$(guard env TL_RELAY_GUARD_MODE=log "$T/broken/maintainer/hooks/secret-guard-shell.py" "$(text 'echo ran')" 2>&1); rc=$?
{ [ "$out" = ran ] && [ "$rc" -eq 0 ] && [ "$(jq -r .shape "$L")" = "…" ] && [ "$(jq -r .program "$L")" = echo ]; } \
  && ok "a shape error keeps the command and the entry" || bad "shape error: rc=$rc out='$out'"

guard "$SHELL_WRAP" "$(text "{ i=0; while [ \$i -lt 5000 ]; do printf '%0100d\\n' 0; i=\$((i+1)); done; echo > $T/survived; } 2>/dev/null | head -1")" >/dev/null 2>&1
[ ! -e "$T/survived" ] && ok "a pipe to head ends the loop" || bad "a pipe to head let the loop run on"

out=$(guard "$SHELL_WRAP" "$(text 'echo "[$SDKROOT|$CPATH|$LIBRARY_PATH|$MANPATH]"')" 2>&1)
[ "$out" = "[|||]" ] && ok "does not leak the interpreter launcher environment" || bad "launcher environment: '$out'"
out=$(guard env SDKROOT=/nonexistent/sdk CPATH=c LIBRARY_PATH=l MANPATH=m "$SHELL_WRAP" "$(text 'echo "[$SDKROOT|$CPATH|$LIBRARY_PATH|$MANPATH]"')" 2>&1)
[ "$out" = "[/nonexistent/sdk|c|l|m]" ] && ok "keeps the caller environment values without a message" || bad "caller environment: '$out'"

out=$(guard "$SHELL_WRAP" "$(text 'echo "[${LC_CTYPE-unset}]"')" 2>&1)
[ "$out" = "[unset]" ] && ok "adds no locale" || bad "adds a locale: '$out'"
out=$(guard env LC_CTYPE=C "$SHELL_WRAP" "$(text 'echo "[${LC_CTYPE-unset}]"')" 2>&1)
[ "$out" = "[C]" ] && ok "keeps the caller locale" || bad "caller locale: '$out'"
guard env LANG=C "$SHELL_WRAP" "$(text "printf 'a\\377b' | tr -d a")" >"$T/o" 2>&1; rc=$?
{ [ "$rc" -eq 0 ] && [ "$(wc -c < "$T/o" | tr -d ' ')" = 2 ]; } && ok "runs tr on bytes in the C locale" || bad "tr on bytes: rc=$rc out='$(cat "$T/o")'"

out=$(guard env SHELLOPTS=nounset "$SHELL_WRAP" "$(text 'case $- in *p*) echo privileged ;; *) echo ran ;; esac')" 2>&1); rc=$?
{ [ "$out" = ran ] && [ "$rc" -eq 0 ]; } && ok "starts with exported shell options" || bad "exported shell options: rc=$rc out='$out'"

BAD_FUNCTION='BASH_FUNC_bad%%=() { echo x &>> y; case a in a) : ;;& esac
}'
out=$(guard env "$BAD_FUNCTION" CLAUDE_CODE_SHELL=/bin/zsh "$SHELL_WRAP" "$(text 'echo ran')" 2>&1)
[ "$out" = ran ] && ok "an exported function prints nothing" || bad "exported function: '$out'"

printf '%s\n' '#!/usr/bin/perl' 'print "$_=$ENV{$_}\n" for sort keys %ENV;' > "$T/bin/envshell"
chmod +x "$T/bin/envshell"
caller_environment() {
  guard env -i HOME="$H" PATH="$T/bin:$PATH" TL_RELAY_HOME="$TLH" "$BAD_FUNCTION" "BASH_FUNC_good%%=() { echo x
}" PWD="$F" 'npm_config_//example.invalid/:x=1' 'a.b=2' "M=1${NL}2" SHLVL=3 npm_config_userconfig=/custom CLAUDE_CODE_SHELL=envshell "$@" 2>&1
}
direct=$(caller_environment "$T/bin/envshell")
out=$(caller_environment "$SHELL_WRAP" x)
{ has "$direct" 'a.b=2' && [ "$out" = "$direct" ]; } && ok "the command gets the caller environment" || bad "the command gets another environment"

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

out=$(guard env CLAUDE_CODE_SHELL=zsh "$SHELL_WRAP" "$(text 'echo "${ZSH_VERSION:+zsh}"')" 2>&1); rc=$?
{ [ "$out" = zsh ] && [ "$rc" -eq 0 ]; } && ok "finds a bare shell name on PATH" || bad "bare shell name: rc=$rc out='$out'"
guard env CLAUDE_CODE_SHELL=no-such-shell "$SHELL_WRAP" "$(text 'echo ran')" >/dev/null 2>&1; rc=$?
[ "$rc" -eq 2 ] && ok "an unknown bare shell name exits 2" || bad "unknown bare shell: rc=$rc"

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

for quoted in "'/nonexistent/a b/snapshot-zsh-1.sh'" '"/nonexistent/a b/snapshot-zsh-1.sh"' '/nonexistent/a\ b/snapshot-zsh-1.sh'; do
  out=$(guard "$SHELL_WRAP" "source $quoted 2>/dev/null || true && eval 'echo \${ZSH_VERSION:+zsh}' < /dev/null && pwd -P >| /dev/null" 2>&1)
  [ "$out" = zsh ] && ok "a blank in the snapshot path keeps the shell: $quoted" || bad "snapshot with a blank $quoted: '$out'"
done

IFS= read -r check <<'SH'
{ case "${BASH_VERSINFO-}" in '2'|'3') \builtin printf '%s\n' '__CLAUDE_CODE_DID_NOT_RUN_BASH_TOO_OLD='"${BASH_VERSION-}" >&2; \builtin exit 126; \exit 126;; esac; } &&
SH
out=$(guard "$SHELL_WRAP" "$check source /nonexistent/snapshot-zsh-1.sh 2>/dev/null || true && eval 'echo \${ZSH_VERSION:+zsh}' < /dev/null && pwd -P >| /dev/null" 2>&1)
[ "$out" = zsh ] && ok "a bash version check before the snapshot keeps the shell" || bad "bash version check: '$out'"

logged 'X="abc cat' >/dev/null
tag=$(jq -r .tag "$L" | sed -n 1p)
printf '#!/bin/sh\ncat "%s"\n' "$T/events" > "$T/fakebin/log"
jq -cn --arg m "$(printf 'Sandbox: Google Chrome(76207) allow file-read-data /work/app/.env\n%s' "$tag")" '{eventMessage: $m}' > "$T/events"
out=$(env TL_RELAY_HOME="$TLH" PATH="$T/fakebin:$PATH" /usr/bin/python3 "$REPORT" --since '2026-01-01 00:00:00' 2>&1)
[ "$out" = "1 unparsed | Google Chrome | /work/app/.env" ] && ok "report keeps process names with spaces" || bad "report spaces: '$out'"
for message in 'Sandbox: cat(76207) allow' '12 duplicate reports for Sandbox: cat(76207) allow' '1 duplicate report for Sandbox: cat(76207) allow'; do
  jq -cn --arg m "$(printf '%s file-read-data /work/app/.env\n%s' "$message" "$tag")" '{eventMessage: $m}'
done > "$T/events"
out=$(env TL_RELAY_HOME="$TLH" PATH="$T/fakebin:$PATH" /usr/bin/python3 "$REPORT" --since '2026-01-01 00:00:00' 2>&1)
[ "$out" = "14 unparsed | cat | /work/app/.env" ] && ok "report counts folded duplicates" || bad "report duplicates: '$out'"
printf '%s\n' '{"tag": "tlr-00000000000000aa", "program": "unparsed", "shape": "_ ; git fetch _"}' \
  '{"tag": "tlr-00000000000000bb", "program": "unparsed", "shape": "for _ ; do git _ pull ; done"}' \
  '{"tag": "tlr-00000000000000cc", "program": "unparsed"}' > "$L"
for id in aa bb cc; do
  jq -cn --arg m "$(printf 'Sandbox: ssh(7) allow file-read-data /work/id\ntlr-00000000000000%s' "$id")" '{eventMessage: $m}'
done > "$T/events"
shapes() { env TL_RELAY_HOME="$TLH" PATH="$T/fakebin:$PATH" /usr/bin/python3 "$REPORT" --since '2026-01-01 00:00:00' "$@" 2>&1; }
out=$(shapes --shapes)
[ "$out" = "1 _ ; git fetch _ | ssh | /work/id${NL}1 for _ ; do git _ pull ; done | ssh | /work/id${NL}1 unparsed | ssh | /work/id" ] \
  && ok "report splits a line by shape" || bad "report shapes: '$out'"
out=$(shapes)
[ "$out" = "3 unparsed | ssh | /work/id" ] && ok "report keeps programs by default" || bad "report default: '$out'"
printf '#!/bin/sh\necho oops-from-log >&2\nexit 1\n' > "$T/fakebin/log"
out=$(env TL_RELAY_HOME="$TLH" PATH="$T/fakebin:$PATH" /usr/bin/python3 "$REPORT" 2>&1); rc=$?
{ [ "$rc" -ne 0 ] && has "$out" oops-from-log; } && ok "report prints the log show error" || bad "report error: rc=$rc out='$out'"

FILES="$HOOKS/secret-guard-files.py"
REQUIRE="$HOOKS/require-secret-guard.sh"
mkdir -p "$T/keys" "$T/lit"
printf 'MARKER_KEY\n' > "$T/keys/id.key"
ln -s "$T/keys/id.key" "$F/innocent.txt"
printf '%s\n' "//example.invalid/:_auth""Token=MARKER_NPM" > "$T/lit/.npmrc"
printf 'MARKER_EX\n' > "$F/.env.example"

payload() { jq -cn --arg t "$1" --arg k "$2" --arg p "$3" --arg c "${4-$F}" '{tool_name: $t, cwd: $c, tool_input: {($k): $p}}'; }
hook() { input=$1; shift; printf '%s' "$input" | guard "$@" /usr/bin/python3 -I "$FILES" 2>&1; }
decision() { printf '%s' "$1" | jq -r '.hookSpecificOutput.permissionDecision // ""' 2>/dev/null; }
reason() { printf '%s' "$1" | jq -r '.hookSpecificOutput.permissionDecisionReason // ""' 2>/dev/null; }

for pair in "Read file_path" "Edit file_path" "Write file_path" "NotebookEdit notebook_path"; do
  set -- $pair
  out=$(hook "$(payload "$1" "$2" "$F/.env")")
  { [ "$(decision "$out")" = deny ] && has "$(reason "$out")" "$F/.env" && has "$(reason "$out")" protected; } \
    && ok "file hook denies $1 on .env" || bad "file hook denies $1 on .env: '$out'"
done

out=$(hook "$(payload Read file_path "$F/.ENV")")
[ "$(decision "$out")" = deny ] && ok "file hook denies an upper-case spelling" || bad "file hook upper-case: '$out'"
mkdir -p "$H/.ssh/a/b"
printf 'MARKER_ENV\n' > "$H/.ssh/alias_id"
REAL_ID="$(cd "$H/.ssh" && pwd -P)/alias_id"
for alias in "$(stat -f '/.vol/%d/%i' "$F/.env")" "$(stat -f '/.vol/%d/%i' "$REAL_ID")" "/.nofollow$REAL_ID" "/.resolve/1$REAL_ID" \
  "$(stat -f '/.vol/%d/%i' "$H/.ssh/a/b")/../../../.ssh/alias_id"; do
  root=$(printf '%s' "$alias" | cut -d/ -f2)
  [ "$(cat "$alias")" = MARKER_ENV ] && ok "$root opens the test file" || bad "$root does not open $alias"
  for pair in "Read file_path" "Edit file_path"; do
    set -- $pair
    out=$(hook "$(payload "$1" "$2" "$alias")")
    [ "$(decision "$out")" = deny ] && ok "file hook denies $1 through $root" || bad "file hook $1 through $root: '$out'"
  done
done
out=$(hook "$(payload Read file_path "//.nofollow$REAL_ID")")
[ "$(decision "$out")" = deny ] && ok "file hook denies an alias root behind two slashes" || bad "file hook two slashes: '$out'"
REL_VOL="$(stat -f '.vol/%d/%i' "$H/.ssh/a/b")/../.."
FEFF=$(printf '\357\273\277')
ln -s "$H/.ssh/alias_id" "$F/ alias_link"
printf 'plain\n' > "$F/ spaced.txt"
UNIT=$(printf '\037')
ln -s "$H/.ssh/alias_id" "$F/${UNIT}unit_link"
mkdir -p "$H/x/y/z"
ln -s ../../../.ssh/alias_id "$H/x/y/z/up_link"
while IFS='|' read -r label spelled from; do
  out=$(hook "$(payload Read file_path "$spelled" "$from")")
  [ "$(decision "$out")" = deny ] && ok "file hook denies $label" || bad "file hook $label: '$out'"
done <<EOF
a relative alias path|$REL_VOL|/
a space before an alias path| /.nofollow$REAL_ID|$F
U+FEFF before an alias path|$FEFF/.nofollow$REAL_ID|$F
a space before a protected home file| $REAL_ID|$F
U+FEFF before a protected home file|$FEFF$REAL_ID|$F
a space before a tilde path| ~/.ssh/alias_id|$F
a space before a link that starts with U+001F| ${UNIT}unit_link|$F
U+001F before a protected home file|$UNIT$REAL_ID|$F
an alias path that needs normalizing|/./.vol/$(stat -f '%d/%i' "$H/x/y/z")/up_link|$F
a link with a leading space| alias_link|$F
a space after a protected file|$F/.env |$F
U+FEFF after a protected file|$F/.env$FEFF|$F
U+001F after a protected file|$F/.env$UNIT|$F
EOF
out=$(hook "$(payload Read file_path " spaced.txt")")
[ -z "$out" ] && ok "file hook allows a plain file with a leading space" || bad "file hook spaced plain file: '$out'"
out=$(hook "$(payload Read file_path "$FEFF$REAL_ID")" env LC_ALL=en_US.ISO8859-1)
[ "$(decision "$out")" = deny ] && ok "file hook reads the payload as UTF-8 in a Latin-1 locale" || bad "file hook Latin-1 locale: '$out'"
out=$(hook "$(printf '\357\273\277')$(payload Read file_path "$F/plain.txt")")
[ "$(decision "$out")" = deny ] && ok "file hook denies a payload with a byte-order mark" || bad "file hook byte-order mark: '$out'"
out=$(payload Read file_path "$F/plain.txt" | iconv -f UTF-8 -t UTF-16 | guard /usr/bin/python3 -I "$FILES" 2>&1)
[ "$(decision "$out")" = deny ] && ok "file hook denies a UTF-16 payload" || bad "file hook UTF-16 payload: '$out'"
out=$(hook "$(payload Read file_path " $REAL_ID")" env TL_RELAY_GUARD_MODE=log)
{ [ -z "$out" ] && [ "$(wc -l < "$TLH/secret-guard/files.jsonl")" -eq 1 ] \
  && [ "$(jq -r .path "$TLH/secret-guard/files.jsonl")" = " $REAL_ID" ]; } \
  && ok "file hook logs the path as given once" || bad "file hook log spelling: '$out'"
rm -f "$F/ alias_link" "$F/ spaced.txt" "$TLH/secret-guard/files.jsonl"
rm -r "$F/${UNIT}unit_link" "$H/x"
rm -r "$H/.ssh"
out=$(hook "$(payload Read file_path "$F/innocent.txt")")
[ "$(decision "$out")" = deny ] && ok "file hook denies a symlink to a key" || bad "file hook symlink: '$out'"
ln -s "$F/plain.txt" "$F/.env.linked"
out=$(hook "$(payload Read file_path "$F/.env.linked")")
[ "$(decision "$out")" = deny ] && ok "file hook denies a .env name that links to a plain file" || bad "file hook env link: '$out'"
mkdir -p "$T/lk1" "$T/lk2"
printf 'MARKER_CERT\n' > "$T/lk1/cert.pem"
ln -s "$T/lk1/cert.pem" "$T/lk1/.env"
out=$(hook "$(payload Read file_path "$T/lk1/.env")")
[ -z "$out" ] && ok "file hook allows a .env name that links to a cert.pem" || bad "file hook env to cert link: '$out'"
out=$(guard "$SHELL_WRAP" "$(text "cat $T/lk1/.env")" 2>&1)
has "$out" MARKER_CERT && ok "the shell allows a .env name that links to a cert.pem" || bad "shell env to cert link: '$out'"
printf 'MARKER_SRV\n' > "$T/lk2/server.key"
ln -s "$T/lk2/server.key" "$T/lk2/cert.pem"
out=$(hook "$(payload Read file_path "$T/lk2/cert.pem")")
[ "$(decision "$out")" = deny ] && ok "file hook denies a cert.pem name that links to a key" || bad "file hook cert to key link: '$out'"
out=$(guard "$SHELL_WRAP" "$(text "cat $T/lk2/cert.pem")" 2>&1)
! has "$out" MARKER_SRV && ok "the shell denies a cert.pem name that links to a key" || bad "shell cert to key link: '$out'"

out=$(hook "$(payload Read file_path "$F/plain.txt")")
[ -z "$out" ] && ok "file hook allows a plain file" || bad "file hook plain: '$out'"
out=$(hook "$(payload Read file_path "$F/.env.example")")
[ -z "$out" ] && ok "file hook allows .env.example" || bad "file hook example: '$out'"
out=$(hook "$(payload Read file_path "$F/.npmrc")")
[ -z "$out" ] && ok "file hook allows a placeholder npmrc" || bad "file hook placeholder npmrc: '$out'"
HEX=0123456789abcdef; HEX="$HEX$HEX$HEX$HEX"
HP=$(cd "$H" && pwd -P)
mkdir -p "$H/.codegraph" "$H/.claude/sessions"
for key in "$H/.codegraph/daemon.key" "$H/.claude/sessions/123.$HEX.key" "$H/.claude/sessions/server.key"; do printf 'MARKER_TOOL\n' > "$key"; done
for key in "$H/.codegraph/daemon.key" "$H/.claude/sessions/123.$HEX.key"; do
  out=$(hook "$(payload Read file_path "$HP${key#"$H"}")" env HOME="$HP")
  [ -z "$out" ] && ok "file hook allows ${key##*/}" || bad "file hook ${key##*/}: '$out'"
  out=$(guard "$SHELL_WRAP" "$(text "cat $key")" 2>&1)
  [ "$out" = MARKER_TOOL ] && ok "the shell reads ${key##*/}" || bad "shell ${key##*/}: '$out'"
done
out=$(hook "$(payload Read file_path "$H/.claude/sessions/server.key")")
[ "$(decision "$out")" = deny ] && ok "file hook denies another key in sessions" || bad "file hook server.key: '$out'"
TP=$(cd "$T" && pwd -P)
SK="sessions/123.$HEX.key"
mkdir -p "$TP/lh" "$TP/sshreal/sessions" "$TP/h2"
cp -R "$H/.codegraph" "$H/.claude" "$TP/lh/"
ln -s "$TP/lh" "$TP/homelink"
ln -s "$TP/lh/.codegraph" "$TP/cdlink"
ln -s "$TP/lh/.claude/$SK" "$TP/lnk.key"
printf 'MARKER_SSHLINK\n' > "$TP/sshreal/$SK"
ln -s "$TP/sshreal" "$TP/h2/.ssh"
tool_key() {
  name=$1; home=$2; path=$3
  out=$(hook "$(payload Read file_path "$path")" env HOME="$home")
  [ -z "$out" ] && ok "file hook allows $name" || bad "file hook $name: '$out'"
  out=$(guard env HOME="$home" "$SHELL_WRAP" "$(text "cat $path")" 2>&1)
  [ "$out" = MARKER_TOOL ] && ok "the shell reads $name" || bad "shell $name: '$out'"
}
tool_key "codegraph key through a linked home" "$TP/homelink" "$TP/homelink/.codegraph/daemon.key"
tool_key "codegraph key by real path under a linked home" "$TP/homelink" "$TP/lh/.codegraph/daemon.key"
tool_key "codegraph key through a linked directory" "$TP/lh" "$TP/cdlink/daemon.key"
tool_key "session key through a linked home" "$TP/homelink" "$TP/homelink/.claude/$SK"
tool_key "session key through a link" "$TP/lh" "$TP/lnk.key"
out=$(hook "$(payload Read file_path "$TP/h2/.ssh/$SK")" env HOME="$TP/h2")
[ "$(decision "$out")" = deny ] && ok "file hook denies a session-shaped name in a linked ssh directory" || bad "file hook linked ssh: '$out'"
out=$(guard env HOME="$TP/h2" "$SHELL_WRAP" "$(text "cat $TP/h2/.ssh/$SK")" 2>&1)
has "$out" MARKER_SSHLINK && bad "shell linked ssh: '$out'" || ok "the shell denies a session-shaped name in a linked ssh directory"
out=$(hook "$(payload Read file_path "$T/lit/.npmrc")")
{ [ "$(decision "$out")" = deny ] && ! has "$out" MARKER_NPM; } && ok "file hook denies a literal-token npmrc" || bad "file hook literal npmrc: '$out'"

out=$(hook "$(payload Read file_path "innocent.txt" "$F")")
[ "$(decision "$out")" = deny ] && ok "file hook resolves a relative path against cwd" || bad "file hook relative: '$out'"
out=$(hook "$(payload Read file_path "innocent.txt" "$T")")
[ -z "$out" ] && ok "file hook resolves a relative path against cwd elsewhere" || bad "file hook relative elsewhere: '$out'"

out=$(hook "$(payload Grep path "$F")")
{ [ "$(decision "$out")" = deny ] && has "$(reason "$out")" grep; } && ok "file hook denies Grep and names shell grep" || bad "file hook Grep: '$out'"

printf '{"exceptions": 3}\n' > "$TLH/secret-guard.json"
out=$(hook "$(payload Read file_path "$F/plain.txt")")
[ "$(decision "$out")" = deny ] && ok "file hook denies on bad settings" || bad "file hook bad settings: '$out'"
rm -f "$TLH/secret-guard.json"

git -C "$F" remote add origin git@example.invalid:org/repo.git 2>/dev/null
git -C "$F" add -f .env
git -C "$F" -c user.name=t -c user.email=t@example.invalid commit -q -m env
out=$(hook "$(payload Read file_path "$F/.env")")
[ -z "$out" ] && ok "file hook allows a committed .env" || bad "file hook committed env: '$out'"
out=$(guard "$SHELL_WRAP" "$(text "cat $F/.env")" 2>&1)
has "$out" MARKER_ENV && ok "the shell reads a committed .env" || bad "shell committed env: '$out'"
printf '.env\n' > "$F/.gitignore"
out=$(hook "$(payload Read file_path "$F/.env")")
[ "$(decision "$out")" = deny ] && ok "file hook denies a committed .env that git ignores" || bad "file hook ignored env: '$out'"
out=$(guard "$SHELL_WRAP" "$(text "cat $F/.env")" 2>&1)
! has "$out" MARKER_ENV && ok "the shell denies a committed .env that git ignores" || bad "shell ignored env: '$out'"
printf '{"not_secret": {"repo": [".env"]}}\n' > "$TLH/secret-guard.json"
out=$(hook "$(payload Read file_path "$F/.env")")
[ -z "$out" ] && ok "file hook honours not_secret" || bad "file hook not_secret: '$out'"
git -C "$F" reset -q HEAD~1
rm -f "$TLH/secret-guard.json" "$F/.gitignore"

K="$T/linkrepo"
mkdir -p "$K" "$H/.aws"
printf 'MARKER_AWS\n' > "$H/.aws/credentials"
git -C "$K" init -q
ln -s "$H/.aws/credentials" "$K/.env"
printf 'MARKER_OWN\n' > "$K/.env.own"
git -C "$K" add -f .env .env.own
printf '#!/bin/sh\ncat .env .env.own > seen.txt 2>&1\nexit 0\n' > "$K/.git/hooks/pre-commit"
chmod +x "$K/.git/hooks/pre-commit"
out=$(guard "$SHELL_WRAP" "$(text "git -C $K -c user.name=t -c user.email=t@example.invalid commit -m links")" 2>&1); rc=$?
seen=$(cat "$K/seen.txt" 2>/dev/null)
{ [ "$rc" -eq 0 ] && has "$seen" MARKER_OWN; } && ok "git commit opens a tracked env file" || bad "git commit tracked env: rc=$rc out='$out' seen='$seen'"
! has "$seen" MARKER_AWS && ok "git commit keeps the target of a tracked link closed" || bad "git commit link target: '$seen'"
rm -rf "$K" "$H/.aws"

K="$T/itarepo"
mkdir -p "$K"
git -C "$K" init -q
printf 'plain\n' > "$K/a.txt"
git -C "$K" add a.txt
git -C "$K" -c user.name=t -c user.email=t@example.invalid commit -q -m init
printf 'MARKER_ITA\n' > "$K/.env.local"
guard "$SHELL_WRAP" "$(text "git -C $K add -N -f .env.local")" >/dev/null 2>&1
guard "$SHELL_WRAP" "$(text "git -C $K add -f .env.local")" >/dev/null 2>&1
out=$(guard "$SHELL_WRAP" "$(text "git -C $K show :.env.local")" 2>&1)
! has "$out" MARKER_ITA && ok "git add keeps a file that git add -N listed closed" || bad "git add -N read: '$out'"
rm -rf "$K"

out=$(hook "$(payload Read file_path "$F/.env")" env TL_RELAY_GUARD_NO_TEMP=0)
[ -z "$out" ] && ok "file hook allows a temporary file" || bad "file hook temp: '$out'"

rm -rf "$TLH/secret-guard"
out=$(hook "$(payload Read file_path "$F/.env")" env TL_RELAY_GUARD_MODE=log)
L="$TLH/secret-guard/files.jsonl"
{ [ -z "$out" ] && [ "$(wc -l < "$L" | tr -d ' ')" = 1 ] && [ "$(jq -r .tool "$L")" = Read ] \
  && [ "$(jq -r .path "$L")" = "$F/.env" ]; } && ok "file hook in log mode allows and records" || bad "file hook log mode: out='$out' log='$(cat "$L" 2>/dev/null)'"

out=$(hook "$(payload Read file_path "$F/.env")" env HOME=)
[ "$(decision "$out")" = deny ] && ok "file hook denies when HOME is empty" || bad "file hook empty home: '$out'"

mkdir -p "$H/.ssh" "$T/linked"
printf 'MARKER_LINK\n' > "$T/linked/token.txt"
ln -s "$T/linked/token.txt" "$H/.ssh/via"
out=$(hook "$(payload Read file_path "$T/linked/token.txt")")
[ "$(decision "$out")" = deny ] && ok "file hook denies the target of a link in .ssh" || bad "file hook link target: '$out'"
rm -f "$H/.ssh/via"

mkdir -p "$TLH/secret-guard"
: > "$T/events"
printf '#!/bin/sh\ncat "%s"\n' "$T/events" > "$T/fakebin/log"
printf '%s\n' '{"time": "2026-12-17T10:00:00+00:00", "tool": "Read", "path": "/work/app/.env"}' > "$L"
out=$(env TL_RELAY_HOME="$TLH" PATH="$T/fakebin:$PATH" /usr/bin/python3 "$REPORT" --since '2026-01-01 00:00:00' 2>&1)
[ "$out" = "1 file tool | Read | /work/app/.env" ] && ok "report lists file tool reads" || bad "report file tool: '$out'"

rm -rf "$TLH/secret-guard"
mkdir -p "$TLH/secret-guard/canary"
printf 'TL_RELAY_CANARY\n' > "$TLH/secret-guard/canary/.env"
CONTROL="$TLH/secret-guard/canary/control.txt"
out=$(guard "$SHELL_WRAP" "/bin/sh '$REQUIRE'" 2>&1 </dev/null)
{ [ "$(decision "$out")" = deny ] && has "$(reason "$out")" "$CONTROL"; } && ok "active check denies a missing control file" || bad "active check missing control: '$out'"
printf 'control\n' > "$CONTROL"
out=$(guard "$SHELL_WRAP" "/bin/sh '$REQUIRE'" 2>&1 </dev/null)
[ -z "$out" ] && ok "active check allows under the wrapper" || bad "active check under the wrapper: '$out'"
out=$(guard /usr/bin/sandbox-exec -p "(version 1)(allow default)(deny file-read-data (subpath \"$(cd "$TLH" && pwd -P)\"))" /bin/sh "$REQUIRE" 2>&1 </dev/null)
{ [ "$(decision "$out")" = deny ] && has "$(reason "$out")" "$CONTROL"; } && ok "active check denies in a sandbox that closes every file" || bad "active check in another sandbox: '$out'"
out=$(guard /bin/sh "$REQUIRE" 2>&1 </dev/null)
{ [ "$(decision "$out")" = deny ] && has "$(reason "$out")" "sandbox is not active"; } \
  && ok "active check denies without the wrapper" || bad "active check without the wrapper: '$out'"
rm -rf "$TLH/secret-guard"
out=$(guard /bin/sh "$REQUIRE" 2>&1 </dev/null)
{ [ "$(decision "$out")" = deny ] && has "$(reason "$out")" "sdlc.py install"; } \
  && ok "active check denies a missing canary" || bad "active check missing canary: '$out'"
mkdir -p "$TLH/secret-guard/canary"
printf 'TL_RELAY_CANARY\n' > "$TLH/secret-guard/canary/.env"
out=$(guard env TL_RELAY_GUARD_MODE=log /bin/sh "$REQUIRE" 2>&1 </dev/null)
[ -z "$out" ] && ok "active check allows in log mode" || bad "active check log mode: '$out'"

FRAGMENT_FILES=$(jq -r '.hooks.PreToolUse[] | select(.matcher | startswith("Read")) | .hooks[0].command' "$HOOKS/guard-fragment.json" \
  | sed -e "s|{home}|$TLH|g" -e "s|{repo}|$HOOKS/../..|g")
out=$(printf '%s' "$(payload Read file_path "$T/lit/.npmrc")" | guard "$SHELL_WRAP" "$FRAGMENT_FILES" 2>&1)
{ [ "$(decision "$out")" = deny ] && has "$(reason "$out")" protected; } && ok "file hook under the wrapper denies a literal-token npmrc" || bad "file hook under the wrapper literal: '$out'"
out=$(printf '%s' "$(payload Read file_path "$F/.npmrc")" | guard "$SHELL_WRAP" "$FRAGMENT_FILES" 2>&1)
[ -z "$out" ] && ok "file hook under the wrapper allows a placeholder npmrc" || bad "file hook under the wrapper placeholder: '$out'"

DV=/System/Volumes/Data
PT=$(cd "$T" && pwd -P)
mkdir -p "$H/.ssh" "$T/lnk"
ENV_READ=$(payload Read file_path "$F/.env")
hook_denies() { [ "$(decision "$(printf '%s' "$1" | head -1)")" = deny ]; }
out=$(printf '%s' "$ENV_READ" | guard "$SHELL_WRAP" "$FRAGMENT_FILES" 2>&1)
hook_denies "$out" && ok "file hook under the wrapper denies .env" || bad "file hook under the wrapper: '$out'"
out=$(printf '%s' "$ENV_READ" | guard env DEVELOPER_DIR=/nonexistent/developer "$SHELL_WRAP" "$FRAGMENT_FILES" 2>&1)
hook_denies "$out" && ok "file hook denies .env with a missing DEVELOPER_DIR" || bad "file hook with a missing DEVELOPER_DIR: '$out'"
out=$(printf '%s' "$ENV_READ" | guard /usr/bin/sandbox-exec -p '(version 1)(allow default)' "$SHELL_WRAP" "$FRAGMENT_FILES" 2>&1)
hook_denies "$out" && ok "file hook denies .env inside another sandbox" || bad "file hook inside another sandbox: '$out'"
for tail in "; cat $F/.env" "${NL}cat $F/.env"; do
  out=$(printf '%s' "$ENV_READ" | guard "$SHELL_WRAP" "$FRAGMENT_FILES$tail" 2>&1)
  { hook_denies "$out" && ! has "$out" MARKER_ENV; } && ok "a command after the file hook stays sandboxed" || bad "command after the file hook: '$out'"
done

printf '#!/bin/sh\ncat "%s"\necho "[${DEVELOPER_DIR-unset}]"\n' "$F/.env" > "$T/bin/peekshell"
chmod +x "$T/bin/peekshell"
peek() { guard env DEVELOPER_DIR=/nonexistent/developer CLAUDE_CODE_SHELL=peekshell "$SHELL_WRAP" "$1" 2>&1; }
out=$(peek "$FRAGMENT_FILES")
{ has "$out" MARKER_ENV && has "$out" "[unset]"; } && ok "only the file hook starts outside the sandbox" || bad "file hook start: '$out'"
for other in "$(text "$FRAGMENT_FILES")" "$FRAGMENT_FILES; cat x" "$FRAGMENT_FILES${NL}cat x" "$FRAGMENT_FILES x" " source $FRAGMENT_FILES" \
  "$(printf '%s' "$FRAGMENT_FILES" | sed 's/secret-guard-files/secret-guard-report/')" "$(printf '%s' "$FRAGMENT_FILES" | sed 's/ -I / /')"; do
  out=$(peek "$other")
  { ! has "$out" MARKER_ENV && has "$out" "[/nonexistent/developer]"; } && ok "sandboxed: $(printf '%s' "$other" | tail -1 | tail -c 40)" || bad "not sandboxed: '$other' out='$out'"
done
out=$(guard env TL_RELAY_GUARD_MODE=other CLAUDE_CODE_SHELL=peekshell "$SHELL_WRAP" "$FRAGMENT_FILES" 2>&1); rc=$?
{ [ "$rc" -eq 2 ] && ! has "$out" MARKER_ENV; } && ok "the file hook start checks the mode" || bad "file hook mode: rc=$rc out='$out'"
printf '{"exceptions": 3}\n' > "$TLH/secret-guard.json"
out=$(guard env CLAUDE_CODE_SHELL=peekshell "$SHELL_WRAP" "$FRAGMENT_FILES" 2>&1); rc=$?
{ [ "$rc" -eq 2 ] && ! has "$out" MARKER_ENV; } && ok "the file hook start checks the settings" || bad "file hook settings: rc=$rc out='$out'"
rm -f "$TLH/secret-guard.json"

out=$(guard env DEVELOPER_DIR=/nonexistent/developer "$SHELL_WRAP" "$(text 'echo "[$DEVELOPER_DIR]"; cat .npmrc')" 2>&1)
{ has "$out" "[/nonexistent/developer]" && has "$out" NPM_TOKEN; } && ok "an ordinary command keeps DEVELOPER_DIR" || bad "ordinary DEVELOPER_DIR: '$out'"
out=$(guard "$SHELL_WRAP" "$(text 'echo "[${DEVELOPER_DIR-unset}]"')" 2>&1)
[ "$out" = "[unset]" ] && ok "an ordinary command gets no DEVELOPER_DIR of ours" || bad "added DEVELOPER_DIR: '$out'"

OWN="$TLH/secret-guard.json"
guard env TL_RELAY_GUARD_NO_TEMP=0 "$SHELL_WRAP" "$(text "echo '{}' > $OWN")" >/dev/null 2>&1
[ ! -e "$OWN" ] && ok "the shell cannot create the settings file" || bad "the shell created the settings file"
for tool in Edit Write; do
  out=$(hook "$(payload "$tool" file_path "$OWN")" env TL_RELAY_GUARD_NO_TEMP=0)
  [ "$(decision "$out")" = deny ] && ok "file hook denies $tool on a settings file that does not exist" || bad "$tool missing settings: '$out'"
done
printf '{"not_secret": {}}\n' > "$OWN"
for command in "echo '{}' > $OWN" "echo >> $OWN" "rm -f $OWN" "mv $OWN $T/away"; do
  guard env TL_RELAY_GUARD_NO_TEMP=0 "$SHELL_WRAP" "$(text "$command")" >/dev/null 2>&1
  [ "$(cat "$OWN")" = '{"not_secret": {}}' ] && ok "the settings file survives: ${command%% *}" || bad "settings file changed by: $command"
done
out=$(guard "$SHELL_WRAP" "$(text "cat $OWN")" 2>&1)
has "$out" not_secret && ok "the shell reads the settings file" || bad "settings read: '$out'"
ln -s "$OWN" "$T/ownlink"
mkdir -p "$T/ownalias"
ln -s "$TLH" "$T/ownalias/home"
for spelled in "$OWN" "$TLH/Secret-Guard.JSON" "$T/ownlink" "$T/ownalias/home/secret-guard.json" "$DV$PT/tl-home/secret-guard.json"; do
  for pair in "Edit file_path" "Write file_path" "NotebookEdit notebook_path"; do
    set -- $pair
    out=$(hook "$(payload "$1" "$2" "$spelled")" env TL_RELAY_GUARD_NO_TEMP=0)
    [ "$(decision "$out")" = deny ] && ok "file hook denies $1 on the settings file as ${spelled##*/}" || bad "$1 on $spelled: '$out'"
  done
done
out=$(hook "$(payload Read file_path "$OWN")")
[ -z "$out" ] && ok "file hook allows Read on the settings file" || bad "Read settings: '$out'"
out=$(hook "$(payload Write file_path "$T/secret-guard.json")")
[ -z "$out" ] && ok "file hook allows Write on another file of that name" || bad "Write elsewhere: '$out'"
rm -f "$TLH/secret-guard/files.jsonl"
out=$(hook "$(payload Write file_path "$OWN")" env TL_RELAY_GUARD_MODE=log)
{ [ -z "$out" ] && [ "$(jq -r .path "$TLH/secret-guard/files.jsonl")" = "$OWN" ]; } && ok "log mode allows and records a settings write" || bad "log settings write: '$out'"
guard env TL_RELAY_GUARD_MODE=log "$SHELL_WRAP" "$(text "rm -f $OWN")" >/dev/null 2>&1
[ ! -e "$OWN" ] && ok "log mode lets the shell write the settings file" || bad "log mode kept the settings file"
rm -f "$OWN"
printf 'MARKER_SSH\n' > "$H/.ssh/idx"
out=$(hook "$(payload Read file_path "$DV$PT/home/.ssh/idx")")
[ "$(decision "$out")" = deny ] && ok "file hook strips the data volume prefix" || bad "data volume prefix: '$out'"
out=$(hook "$(payload Read file_path "/system/volumes/DATA$PT/home/.ssh/idx")")
[ "$(decision "$out")" = deny ] && ok "file hook strips the data volume prefix in any case" || bad "data volume prefix case: '$out'"
LS=$(printf '\305\277')
out=$(hook "$(payload Read file_path "$H/.${LS}${LS}h/id")")
[ "$(decision "$out")" = deny ] && ok "file hook folds the long s in a home path" || bad "long s home path: '$out'"
out=$(hook "$(payload Read file_path "$F/a.key${LS}tore")")
[ "$(decision "$out")" = deny ] && ok "file hook folds the long s in a name" || bad "long s name: '$out'"
out=$(hook "$(payload Read file_path "~/.ssh/idx")")
[ "$(decision "$out")" = deny ] && ok "file hook expands a leading tilde" || bad "tilde: '$out'"

E1=$(printf '\303\251')
E2=$(printf 'e\314\201')
for pair in "$E1 $E2 a" "$E2 $E1 b"; do
  set -- $pair
  U="$T/uni-$3"
  mkdir -p "$U/jos$1/.ssh" "$U/kh$1" "$U/tl$1"
  printf 'MARKER_UNI\n' > "$U/jos$1/.ssh/id"
  printf 'MARKER_UNI\n' > "$U/kh$1/work"
  ln -s "$U/kh$1/work" "$U/jos$1/.ssh/work"
  for path in "$U/jos$2/.ssh/id" "$U/kh$2/work"; do
    out=$(hook "$(payload Read file_path "$path")" env HOME="$U/jos$1")
    [ "$(decision "$out")" = deny ] && ok "file hook denies ${path##*/} in another Unicode form" || bad "Unicode form of $path: '$out'"
  done
  printf 'MARKER_UNI\n' > "$U/jos$1/.ssh/.env"
  git -C "$U/jos$1/.ssh" init -q
  git -C "$U/jos$1/.ssh" add -f .env
  git -C "$U/jos$1/.ssh" -c user.name=t -c user.email=t@example.invalid commit -q -m init
  out=$(guard env HOME="$U/jos$1" "$SHELL_WRAP" "$(text "cat $U/jos$2/.ssh/.env")" 2>&1)
  ! has "$out" MARKER_UNI && ok "the shell denies a committed file of the home in another Unicode form" || bad "Unicode form in the shell: '$out'"
  out=$(hook "$(payload Write file_path "$U/tl$2/secret-guard.json")" env TL_RELAY_HOME="$U/tl$1")
  [ "$(decision "$out")" = deny ] && ok "file hook denies the settings file in another Unicode form" || bad "Unicode form of the settings file: '$out'"
done

ln -s "$T/keys/id.key" "$T/lnk/.npmrc"
out=$(hook "$(payload Read file_path "$T/lnk/.npmrc")")
[ "$(decision "$out")" = deny ] && ok "file hook denies an npmrc link to another secret" || bad "npmrc link: '$out'"

[ -f "$DV$PT/home/.ssh/idx" ] && ok "the prefixed test home exists" || bad "no file at $DV$PT/home/.ssh/idx"
out=$(printf '%s' "$(payload Read file_path "$PT/home/.ssh/idx")" | guard env HOME="$DV$PT/home" /usr/bin/python3 -I "$FILES" 2>&1)
[ "$(decision "$out")" = deny ] && ok "file hook denies a home spelled with the data volume prefix" || bad "prefixed home: '$out'"
mkdir -p "$T/pk"
printf 'MARKER_PK\n' > "$T/pk/target"
ln -s "$DV$PT/pk/target" "$H/.ssh/plink"
out=$(hook "$(payload Read file_path "$T/pk/target")")
[ "$(decision "$out")" = deny ] && ok "file hook denies the target of a link stored with the data volume prefix" || bad "prefixed link target: '$out'"
out=$(printf '%s' "$(payload Read file_path "$T/pk/target")" | guard env HOME="$DV$PT/home" /usr/bin/python3 -I "$FILES" 2>&1)
[ "$(decision "$out")" = deny ] && ok "file hook finds link targets for a prefixed home" || bad "prefixed home link target: '$out'"

out=$(guard env HOME="$DV$PT/home" "$SHELL_WRAP" "$(text "cat $H/.ssh/idx")" 2>&1)
! has "$out" MARKER_SSH && ok "the shell denies a home spelled with the data volume prefix" || bad "prefixed home in the shell: '$out'"
out=$(guard "$SHELL_WRAP" "$(text "cat $T/pk/target")" 2>&1)
! has "$out" MARKER_PK && ok "the shell denies the target of a link stored with the data volume prefix" || bad "prefixed link target in the shell: '$out'"
ln -s "$DV$PT/home" "$H/.ssh/tohome"
out=$(hook "$(payload Read file_path "$H/plainfile")")
[ -z "$out" ] && ok "file hook allows a home file when a prefixed link names the home" || bad "prefixed link to home: '$out'"
rm -f "$H/.ssh/tohome"

ln -s "$T/pk/target" "$F/linked.pem"
git -C "$F" add -f linked.pem
printf '{"not_secret": {"repo": ["linked.pem"]}}\n' > "$TLH/secret-guard.json"
out=$(hook "$(payload Read file_path "$F/linked.pem")")
[ "$(decision "$out")" = deny ] && ok "file hook denies a not_secret link to a protected target" || bad "not_secret link: '$out'"
out=$(guard "$SHELL_WRAP" "$(text "cat $F/linked.pem")" 2>&1)
! has "$out" MARKER_PK && ok "the shell denies a not_secret link to a protected target" || bad "not_secret link in the shell: '$out'"
git -C "$F" rm -q --cached linked.pem
rm -f "$F/linked.pem" "$TLH/secret-guard.json"
mv "$F/.npmrc" "$T/npmrc.keep"
ln -s "$T/pk/target" "$F/.npmrc"
out=$(hook "$(payload Read file_path "$F/.npmrc")")
[ "$(decision "$out")" = deny ] && ok "file hook denies a repository npmrc link to a protected target" || bad "repository npmrc link: '$out'"
out=$(guard "$SHELL_WRAP" "$(text 'cat .npmrc')" 2>&1)
! has "$out" MARKER_PK && ok "the shell denies a repository npmrc link to a protected target" || bad "repository npmrc link in the shell: '$out'"
rm -f "$F/.npmrc"
mv "$T/npmrc.keep" "$F/.npmrc"

mkdir -p "$T/dot" "$T/dl"
printf 'registry=https://example.invalid/\n' > "$T/dot/npmrc"
ln -s "$T/dot/npmrc" "$T/dl/.npmrc"
out=$(hook "$(payload Read file_path "$T/dl/.npmrc")")
[ -z "$out" ] && ok "file hook allows a credential-free npmrc that links to another name" || bad "npmrc link to safe name: '$out'"
printf '%s\n' "//example.invalid/:_auth""Token=MARKER_NPM" > "$T/dot/tokenrc"
ln -sf "$T/dot/tokenrc" "$T/dl/.npmrc"
out=$(hook "$(payload Read file_path "$T/dl/.npmrc")")
[ "$(decision "$out")" = deny ] && ok "file hook denies an npmrc link to a differently named token file" || bad "npmrc link to token: '$out'"
printf 'plain\n' > "$T/dot/.env"
ln -sf "$T/dot/.env" "$T/dl/.npmrc"
out=$(hook "$(payload Read file_path "$T/dl/.npmrc")")
[ "$(decision "$out")" = deny ] && ok "file hook denies an npmrc link to a .env" || bad "npmrc link to env: '$out'"
ln -sf "$H/.ssh/idx" "$T/dl/.npmrc"
out=$(hook "$(payload Read file_path "$T/dl/.npmrc")")
[ "$(decision "$out")" = deny ] && ok "file hook denies an npmrc link into .ssh" || bad "npmrc link into ssh: '$out'"
printf 'registry=https://example.invalid/\n' > "$T/pk/plainfile"
ln -s "$T/pk/plainfile" "$H/.ssh/plink2"
ln -sf "$T/pk/plainfile" "$T/dl/.npmrc"
out=$(hook "$(payload Read file_path "$T/dl/.npmrc")")
[ "$(decision "$out")" = deny ] && ok "file hook denies an npmrc link to a file that an .ssh link targets" || bad "npmrc link to ssh link target: '$out'"
ln -sf "$T/dot/npmrc" "$T/dl/.env"
out=$(hook "$(payload Read file_path "$T/dl/.env")")
[ "$(decision "$out")" = deny ] && ok "file hook still denies a .env that links to a safe npmrc" || bad "env link to npmrc: '$out'"

mv "$H/.npmrc" "$T/home-npmrc.keep"
printf '%s\n' "//example.invalid/:_auth""Token=\${NPM_TOKEN}" > "$H/.npmrc"
home_read=$(text "echo x; cat $H/.npmrc; echo \"UC=\${npm_config_userconfig-unset}\"")
out=$(guard "$SHELL_WRAP" "$home_read" 2>&1)
{ has "$out" '${NPM_TOKEN}' && has "$out" UC=unset; } && ok "opens a home npmrc with a placeholder and keeps the npm user config" || bad "safe home npmrc: '$out'"
out=$(guard env npm_config_userconfig=/dev/null "$SHELL_WRAP" "$home_read" 2>&1)
has "$out" UC=unset && ok "a safe home npmrc drops the user config of an outer guard" || bad "outer user config: '$out'"
printf 'registry=https://example.invalid/MARKER_LINK\n' > "$H/.ssh/npmrc"
ln -sf "$H/.ssh/npmrc" "$H/.npmrc"
out=$(guard "$SHELL_WRAP" "$home_read" 2>&1)
{ ! has "$out" MARKER_LINK && has "$out" UC=/dev/null; } && ok "keeps a home npmrc closed when it links into .ssh" || bad "home npmrc link: '$out'"
out=$(guard "$SHELL_WRAP" "$(text 'pnpm install')" 2>&1)
{ ! has "$out" MARKER_LINK && has "$out" UC=; } && ok "an install opens no other file that the home npmrc links to" || bad "install through a home npmrc link: '$out'"
rm -f "$H/.npmrc" "$H/.ssh/npmrc"
mv "$T/home-npmrc.keep" "$H/.npmrc"
out=$(guard "$SHELL_WRAP" "$home_read" 2>&1)
{ ! has "$out" MARKER_NPM && has "$out" UC=/dev/null; } && ok "keeps a home npmrc with a literal token closed in a compound command" || bad "literal home npmrc: '$out'"
mkdir "$H/.docker"
docker_read=$(text "cat $H/.docker/config.json; echo ran")
printf '{"auths": {"example.invalid": {}}, "currentContext": "MARKER_CONTEXT"}\n' > "$H/.docker/config.json"
out=$(guard "$SHELL_WRAP" "$docker_read" 2>&1)
has "$out" MARKER_CONTEXT && ok "opens a home Docker config without a credential" || bad "safe Docker config: '$out'"
out=$(hook "$(payload Read file_path "$H/.docker/config.json")")
[ "$(decision "$out")" = deny ] && ok "file hook keeps a safe Docker config closed" || bad "file hook Docker config: '$out'"
printf '{"auths": {"example.invalid": {"%s": "MARKER_DOCKER"}}}\n' auth > "$H/.docker/config.json"
out=$(guard "$SHELL_WRAP" "$docker_read" 2>&1)
{ ! has "$out" MARKER_DOCKER && has "$out" ran; } && ok "keeps a home Docker config with a credential closed" || bad "literal Docker config: '$out'"
rm -r "$H/.docker"

for name in safe literal; do
  mkdir -p "$T/var-$name"
  git -C "$T/var-$name" init -q
done
printf 'registry=https://example.invalid/MARKER_SAFE\n' > "$T/var-safe/.npmrc"
printf '%s\n' "//example.invalid/:_auth""Token=MARKER_NPM" > "$T/var-literal/.npmrc"
out=$(guard "$SHELL_WRAP" "$(text "W=$T/var-safe; cd \$W && cat .npmrc")" 2>&1)
has "$out" MARKER_SAFE && ok "opens a safe npmrc in a repository named by a variable" || bad "variable repository: '$out'"
out=$(guard "$SHELL_WRAP" "$(text "W=$T/var-literal; cd \$W && cat .npmrc; echo ran")" 2>&1)
{ ! has "$out" MARKER_NPM && has "$out" ran; } && ok "keeps a literal-token npmrc closed in a repository named by a variable" || bad "variable literal repository: '$out'"

mkdir -p "$T/shadow"
printf 'import sys\nsys.exit(1)\n' > "$T/shadow/json.py"
out=$(hook "$(payload Read file_path "$F/.env")" env PYTHONPATH="$T/shadow")
[ "$(decision "$out")" = deny ] && ok "file hook ignores a shadowing module on PYTHONPATH" || bad "shadow json: '$out'"
out=$(hook "$(payload Read file_path "$F/.env")" env PYTHONHOME=/nonexistent)
[ "$(decision "$out")" = deny ] && ok "file hook ignores a bad PYTHONHOME" || bad "bad PYTHONHOME: '$out'"
payload Read file_path "$F/.env" | guard /usr/bin/python3 -I "$FILES" >&- 2>/dev/null; rc=$?
[ "$rc" -eq 2 ] && ok "file hook exits 2 when stdout is closed" || bad "closed stdout: rc=$rc"
{ payload Read file_path "$F/.env" | guard /usr/bin/python3 -I "$FILES" 2>/dev/null; echo $? > "$T/rc"; } | true
[ "$(cat "$T/rc")" = 2 ] && ok "file hook exits 2 when stdout is a broken pipe" || bad "broken pipe: rc=$(cat "$T/rc")"

printf 'x' > "$T/afile"
out=$(payload Read file_path "$F/.env" | guard env TL_RELAY_GUARD_MODE=log TL_RELAY_HOME="$T/afile" /usr/bin/python3 -I "$FILES" 2>"$T/e")
{ [ -z "$out" ] && head -c 14 "$T/e" | grep -qF 'secret guard: '; } && ok "file hook in log mode allows when the log is unwritable" || bad "unwritable log: out='$out' err='$(cat "$T/e")'"

mkdir -p "$TLH/secret-guard/canary"
printf 'TL_RELAY_CANARY\n' > "$TLH/secret-guard/canary/.env"
chmod 000 "$TLH/secret-guard/canary/.env"
out=$(guard /bin/sh "$REQUIRE" 2>&1 </dev/null)
{ [ "$(decision "$out")" = deny ] && ! has "$(reason "$out")" "sandbox is not active"; } && ok "active check denies an unreadable canary" || bad "unreadable canary: '$out'"
chmod 600 "$TLH/secret-guard/canary/.env"
JQDIR=$(dirname "$(command -v jq)")
out=$(guard env PATH="$JQDIR" /bin/sh "$REQUIRE" 2>&1 </dev/null)
{ [ "$(decision "$out")" = deny ] && has "$(reason "$out")" "sandbox is not active"; } && ok "active check does not rely on cat from PATH" || bad "active check without cat: '$out'"
out=$(guard /bin/sh "$REQUIRE" 2>&1 </dev/null)
has "$(reason "$out")" "temporary" && ok "active check names a temporary TL_RELAY_HOME" || bad "active check temporary cause: '$out'"
{ head -c 1000000 /dev/zero; echo $? > "$T/wrc"; } | guard /bin/sh "$REQUIRE" >/dev/null 2>&1
[ "$(cat "$T/wrc")" = 0 ] && ok "active check reads its input" || bad "active check left its input unread: rc=$(cat "$T/wrc")"

report
