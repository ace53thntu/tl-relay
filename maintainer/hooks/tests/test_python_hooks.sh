#!/bin/sh
. "$(dirname "$0")/lib.sh"
W="$(dirname "$0")/../wrap-bash-exit-code.py"
R="$(dirname "$0")/../redact-secrets-output.py"

py() { printf '%s' "$2" | /usr/bin/python3 "$1" 2>/dev/null; }

o=$(py "$W" '{"tool_name":"Bash","permission_mode":"bypassPermissions","tool_input":{"command":"ls /nonexistent-tl-relay"}}')
c=$(printf '%s' "$o" | jq -r '.hookSpecificOutput.updatedInput.command // ""' 2>/dev/null)
{ printf '%s' "$c" | grep -qF 'ls /nonexistent-tl-relay' && printf '%s' "$c" | grep -qF "trap '__cc_rc="; } \
  && ok "wraps a command in the exit trap" || bad "no wrapped command in updatedInput"

[ "$(printf '%s\n' "$c" | sed 1d)" = 'ls /nonexistent-tl-relay' ] \
  && ok "puts only the trap line before the command, so Read() deny rules still see it" || bad "extra text around the command: '$c'"

out=$(/bin/sh -c "$c" 2>/dev/null); rc=$?
{ [ -n "$c" ] && [ "$rc" -eq 0 ] && printf '%s' "$out" | grep -qF '[exit code '; } \
  && ok "a failing wrapped command exits 0 and prints its code" || bad "wrapped command rc=$rc out='$out'"

o=$(py "$W" "$(jq -n --arg c "${c:-x}" '{tool_name:"Bash",permission_mode:"bypassPermissions",tool_input:{command:$c}}')")
{ [ -n "$c" ] && [ -z "$o" ]; } && ok "leaves an already wrapped command alone" || bad "wrapped twice"

for m in default acceptEdits auto dontAsk plan; do
  o=$(py "$W" "$(jq -n --arg m "$m" '{tool_name:"Bash",permission_mode:$m,tool_input:{command:"git log -1"}}')")
  { [ -f "$W" ] && [ -z "$o" ]; } && ok "leaves a command alone in $m mode" || bad "wrapped in $m mode"
done

cd_hook() { py "$W" "$(jq -n --arg m "${2:-dontAsk}" --arg c "$1" '{tool_name:"Bash",permission_mode:$m,cwd:"/tmp",tool_input:{command:$c}}')"; }
cd_new() { printf '%s' "$1" | jq -r '.hookSpecificOutput.updatedInput.command // ""' 2>/dev/null; }

cd_denied() {
  o=$(cd_hook "$1")
  [ "$(_decision "$o")" = "deny" ] && ok "denies: $1" || bad "not denied: $1"
}
cd_passes() {
  o=$(cd_hook "$1")
  { [ -f "$W" ] && [ -z "$o" ]; } && ok "passes unchanged: $1" || bad "changed or denied: $1"
}
cd_becomes() {
  got=$(cd_new "$(cd_hook "$1")")
  [ "$got" = "$2" ] && ok "rewrites: $1" || bad "rewrote '$1' to '$got'"
}

o=$(cd_hook 'cd apps/mobile && cat config.json')
{ [ "$(_decision "$o")" = "deny" ] && printf '%s' "$o" | grep -qF 'khong theo doi cd' && printf '%s' "$o" | grep -qF '/tmp/apps/mobile'; } \
  && ok "denies a relative read after cd and names the resolved directory" || bad "got '$o'"

cd_passes 'cd /x && npm test'
cd_passes 'cd /x && npm test 2>&1 | head -5'
cd_passes 'cd /x && npm test 2>&1 | tail -n 5'
cd_passes 'cd /x && npm test | grep -vE "a|b" | head -3'
cd_passes 'cd /x && npm test | grep -A 3 foo'
cd_passes 'cd /x && npm test | sed -n 1,5p'
cd_passes 'cd /x && npm test | jq -r .name | wc -l'
cd_passes 'cd /x && python3 -c "a; cat b"'

cd_denied 'cd /x && npm test | grep foo rel/file'
cd_denied 'cd /x && npm test | grep -r foo'
cd_denied 'cd /x && npm test | grep -f patterns foo'
cd_denied 'cd /x && echo a | cat .env'
cd_denied 'cd /x && npm test | sed -n -e 1p .env'
cd_denied 'cd /x && npm test | head < a.txt'
cd_denied 'cd /x && npm test | head -5 && cat a.txt'
cd_denied 'cd /x && if true; then cat a.txt; fi'

cd_becomes 'cd /x && git log --oneline -3' 'git -C /x log --oneline -3'
cd_becomes 'cd /x; git diff --stat 2>&1 | head -3' 'git -C /x diff --stat 2>&1 | head -3'
cd_becomes 'cd "/x y" && git show HEAD' 'git -C "/x y" show HEAD'
cd_becomes "cd /x && git log --grep='a && b' -1" "git -C /x log --grep='a && b' -1"
cd_becomes 'cd /x && git log -1 && echo --- && git status --short' 'git -C /x log -1 && echo --- && git -C /x status --short'

cd_denied 'cd /x && git diff -- *.ts'
cd_denied 'cd /x && git show "$(cat rev.txt)"'
cd_denied 'cd /x && git log > out.txt'
cd_denied 'cd /x && git log -1 && cat a.txt'
cd_denied 'cd /x && git log -1 && npm test'
cd_denied 'cd $D && git log -1'
cd_denied 'cd - && git log -1'

cd_bypass() { _decision "$(cd_hook "$1" bypassPermissions)"; }
for c in 'cd /x && cat a.txt' 'cd /x && grep -rn foo .' 'cd /x && for f in *.ts; do cat $f; done' 'cd /x && grep process.env a.ts'; do
  [ "$(cd_bypass "$c")" != "deny" ] && ok "bypass mode passes: $c" || bad "bypass mode denied: $c"
done
for c in 'cd /x && cat .env.local' 'cd /x && cat .env*' 'cd /x && for f in .env; do cat $f; done' 'cd /x && find . -name .env -exec cat {} +' \
  'cd ~/.ssh && cat id_x' 'cd ~ && cat .npmrc' 'cd ~/.config/gh && cat hosts.yml' 'cd /x && cat certs/server.pem'; do
  [ "$(cd_bypass "$c")" = "deny" ] && ok "bypass mode denies: $c" || bad "bypass mode passed: $c"
done

o=$(cd_hook 'cd /x && git log -1')
printf '%s' "$o" | jq -r '.hookSpecificOutput.additionalContext // ""' | grep -qF 'git -C' \
  && ok "tells the model that the working directory did not change" || bad "no additionalContext"

repo=$(mktemp -d)
git -C "$repo" init -q
git -C "$repo" -c user.name=t -c user.email=t@example.invalid commit -q --allow-empty -m first
c=$(cd_new "$(cd_hook "cd $repo && git log --format=%s | head -1" bypassPermissions)")
out=$(/bin/sh -c "${c:-false}" 2>/dev/null)
{ [ "$out" = "first" ] && printf '%s' "$c" | grep -qF "trap '__cc_rc=" && printf '%s' "$c" | grep -qF "git -C $repo log"; } \
  && ok "wraps the rewritten command in bypass mode and it runs" || bad "got '$out' from '$c'"
rm -rf "$repo"

# Built at run time: a literal token in this file would be masked by the redact
# hook whenever an agent reads the file.
tok=$(printf 'gh%s_%s' p AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA)
o=$(py "$R" "$(jq -n --arg t "$tok" '{tool_name:"Bash",tool_response:{stdout:("x " + $t + " y")}}')")
s=$(printf '%s' "$o" | jq -r '.hookSpecificOutput.updatedToolOutput.stdout // ""' 2>/dev/null)
[ "$s" = "x [REDACTED] y" ] && ok "masks a token by its prefix" || bad "got '$s'"

kv=$(printf 'MY_%s=%s' TOKEN abcdef123456)
want=$(printf 'MY_%s=[REDACTED]' TOKEN)
o=$(py "$R" "$(jq -n --arg t "$kv" '{tool_name:"Bash",tool_response:{stdout:$t}}')")
s=$(printf '%s' "$o" | jq -r '.hookSpecificOutput.updatedToolOutput.stdout // ""' 2>/dev/null)
[ "$s" = "$want" ] && ok "masks a NAME=value credential" || bad "got '$s'"

o=$(py "$R" '{"tool_name":"Bash","tool_response":{"stdout":"nothing to hide"}}')
{ [ -f "$R" ] && [ -z "$o" ]; } && ok "prints nothing when the output is clean" || bad "rewrote clean output"

report
