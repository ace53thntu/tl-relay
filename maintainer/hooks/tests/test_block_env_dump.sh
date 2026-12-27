#!/bin/sh
. "$(dirname "$0")/lib.sh"
H="$(dirname "$0")/../block-env-dump.sh"

assert_deny "$H" '{"tool_input":{"command":"export"},"cwd":"/tmp"}' "TOAN BO bien moi truong"
assert_deny "$H" '{"tool_input":{"command":"printenv"},"cwd":"/tmp"}' "TOAN BO bien moi truong"
assert_deny "$H" '{"tool_input":{"command":"export $(grep -v ^# .env | xargs)"},"cwd":"/tmp"}' "phan thay the rong"
assert_allow "$H" '{"tool_input":{"command":"echo hello"},"cwd":"/tmp"}'
assert_allow "$H" '{"tool_input":{"command":"cd /x && npm test 2>&1 | head -5"},"cwd":"/tmp"}'
assert_allow "$H" '{"tool_input":{"command":"grep -rn foo /absolute/path"},"cwd":"/tmp"}'

home_read() { printf '{"tool_input":{"command":"%s"},"cwd":"/tmp"}' "$1" | HOME=/Users/someone sh "$H" 2>/dev/null; }
o=$(home_read 'cat /Users/someone/.zshrc')
[ "$(_decision "$o")" = "deny" ] && ok "denies an absolute home path to a shell rc file" || bad "absolute home path was allowed"
o=$(home_read 'cat /Users/other/.zshrc')
[ "$(_decision "$o")" != "deny" ] && ok "allows a path outside HOME" || bad "denied a path outside HOME"
o=$(home_read 'cat ~/.zshrc')
[ "$(_decision "$o")" = "deny" ] && ok "still denies the ~ form" || bad "~ form allowed"
o=$(home_read 'cat $HOME/.zshrc')
[ "$(_decision "$o")" = "deny" ] && ok "still denies the HOME variable form" || bad "HOME form allowed"
o=$(home_read 'cat ${HOME}/.zshrc')
[ "$(_decision "$o")" = "deny" ] && ok "denies the braced HOME form" || bad "braced HOME form allowed"
o=$(printf '{"tool_input":{"command":"cat /Users/someone/.zshrc"},"cwd":"/tmp"}' | HOME=/Users/someone/ sh "$H" 2>/dev/null)
[ "$(_decision "$o")" = "deny" ] && ok "denies the absolute form when HOME has a trailing slash" || bad "trailing-slash HOME allowed the absolute form"
o=$(printf '{"tool_input":{"command":"cat ~/.zshrc"},"cwd":"/tmp"}' | HOME=/ sh "$H" 2>/dev/null)
[ "$(_decision "$o")" = "deny" ] && ok "denies the ~ form when HOME is /" || bad "HOME=/ allowed the ~ form"

payload() { jq -n --arg c "$1" '{tool_input:{command:$c},cwd:"/tmp"}'; }

while IFS= read -r c; do
  assert_deny "$H" "$(payload "$c")" "in token hoac mat khau keychain"
done <<'EOF'
gh auth token
gh auth token -u example
gh auth token -u example | wc -c
gh auth token > /tmp/t
cd /work && gh auth token
ls; gh auth token
ls | gh auth token
(cd /work && gh auth token)
{ gh auth token; }
! gh auth token
/opt/homebrew/bin/gh auth token
GH_CONFIG_DIR=/work/empty gh auth token -u example
echo $(gh auth token)
echo "t: $(GH_CONFIG_DIR=/work/empty gh auth token -u example)"
printf '%s' "$(gh auth token -u example)"
echo $(security find-generic-password -s example -w)
gh auth status -t
gh auth status --show-token
gh auth status --show-token=true
gh auth status -at
gh auth status --hostname github.com -t
GH_TOKEN=$(gh auth token -u example) gh auth status -t
gh auth git-credential get
security find-generic-password -s example -w
security find-internet-password -s example -g
security find-internet-password -s example -w
/usr/bin/security find-generic-password -ws example
security dump-keychain -d
security find-generic-password -a "$(whoami)" -s example -w
X=$(dirname $(pwd)) gh auth token
echo $(GH_CONFIG_DIR=$(mktemp -d) gh auth token)
echo "$(printf '%s %s' "$(date)" "$(gh auth token)")"
echo "$(echo "$(whoami)": "$(security find-generic-password -s example -w)")"
echo $(git grep foo$) $(gh auth token)
X=$(echo $) gh auth token
security find-generic-password -a "$(basename $(pwd))" -s example -w
echo "token=$(gh auth token)"
echo "GH_TOKEN=$(gh auth token -u example)"
echo $(GH_TOKEN=$(gh auth token -u example) gh auth token)
echo "$(date | cut -c1-4)" "$(security find-generic-password -s example -w)"
printf '%s %s\n' "$(ls | wc -l)" "$(gh auth token)"
echo "$(date 2>&1): $(gh auth token)"
EOF
assert_deny "$H" "$(payload "$(printf 'cd /work\ngh auth token')")" "in token hoac mat khau keychain"

while IFS= read -r c; do
  assert_allow "$H" "$(payload "$c")"
done <<'EOF'
GH_TOKEN=$(gh auth token -u example) gh pr list
GH_TOKEN=$(gh auth token -u example) gh auth status
echo "$(GH_TOKEN=$(gh auth token -u example) gh pr view 5 --json title)"
printf '%s\n' "$(GH_TOKEN=$(gh auth token -u example) gh api user --jq .login)"
GH_CONFIG_DIR=/work/empty GH_TOKEN=$(gh auth token -u example) python3 /work/s.py
T=$(gh auth token -u example)
export GH_TOKEN=$(gh auth token -u example); git push
git -c credential.helper= -c 'credential.helper=!gh auth git-credential' push origin main
gh auth status
gh auth status --hostname github.com
grep -n 'gh auth token' README.md
security find-generic-password -s example
X=$(security find-generic-password -s example -w)
security find-certificate -a
security dump-keychain
echo "$(GH_CONFIG_DIR=$(mktemp -d) GH_TOKEN=$(gh auth token -u example) python3 /work/s.py)"
printf '%s\n' "$(GH_CONFIG_DIR=$(mktemp -d) GH_TOKEN=$(gh auth token -u example) gh pr view 5)"
echo "$(GH_TOKEN=$(GH_CONFIG_DIR=$(mktemp -d) gh auth token -u example) gh pr view 5)"
echo "$(X=$(a $(b)) GH_TOKEN=$(gh auth token -u example) gh pr list)"
X=$(security find-generic-password -a "$(whoami)" -s example -w)
echo "$(date | cut -c1-4)" "$(GH_TOKEN=$(gh auth token -u example) gh pr view 5)"
echo "$(ls | wc -l)"; GH_TOKEN=$(gh auth token -u example) gh pr list
EOF

report
