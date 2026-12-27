#!/bin/sh
. "$(dirname "$0")/lib.sh"
H="$(dirname "$0")/../guard-shared-checkout.py"

TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
TMP=$(CDPATH= cd "$TMP" && pwd -P)
for v in $(env | sed -n 's/^\(GIT_[A-Z_]*\)=.*/\1/p'); do unset "$v"; done
GIT_CONFIG_GLOBAL=/dev/null; GIT_CONFIG_NOSYSTEM=1; export GIT_CONFIG_GLOBAL GIT_CONFIG_NOSYSTEM
g() { git -c user.name=T -c user.email=t@example.invalid "$@"; }

HOME_DIR="$TMP/home"; UP="$TMP/up"; HUB="$TMP/hub"; WT="$TMP/tree/hub"; IN="$HUB/.trees/in"; OTHER="$TMP/other"
mkdir -p "$HOME_DIR" "$TMP/tree"
g init -q -b main "$UP"; echo one > "$UP/a.md"; mkdir "$UP/sub"; echo one > "$UP/sub/b.md"
g -C "$UP" add -A; g -C "$UP" commit -qm one
g clone -q "$UP" "$HUB"; g clone -q "$UP" "$OTHER"
g -C "$HUB" worktree add -q -b topic "$WT"; g -C "$HUB" worktree add -q -b inner "$IN"
g -C "$HUB" worktree add -q -b beside "$HUB-tree"
printf 'KH=%s\n' "$WT" > "$TMP/env.sh"
printf 'protected_checkouts:\n  - %s\n' "$HUB" > "$HOME_DIR/tl-relay.yaml"

hook() {
  jq -n --arg c "$1" --arg d "${2:-$TMP}" '{tool_name:"Bash",cwd:$d,tool_input:{command:$c}}' |
    TL_RELAY_HOME="$HOME_DIR" /usr/bin/python3 "$H" 2>/dev/null
}
denies() {
  o=$(hook "$3" "${4:-}"); r=$(_reason "$o")
  { [ "$(_decision "$o")" = deny ] && printf '%s' "$r" | grep -qF "$2"; } \
    && ok "denies: $1" || bad "expected a deny with '$2' for $1, got '$o'"
}
allows() {
  o=$(hook "$2" "${3:-}")
  { [ -f "$H" ] && [ -z "$o" ]; } && ok "allows: $1" || bad "expected no output for $1, got '$o'"
}

denies "a stash in the current folder"        'git stash push'     "git stash" "$HUB"
denies "a stash after cd"                     'git stash push'     "cd $HUB && git stash"
denies "a stash with git -C"                  'git stash pop'      "git -C $HUB stash pop"
denies "a stash behind a variable"            'git stash push'     "K=$HUB; git -C \$K stash push -- a.md"
denies "a command in a subfolder"             'git commit'         "cd $HUB/sub && git commit -am x"
denies "the second command of a line"         'git reset --hard'   "git -C $WT status; git -C $HUB reset --hard"
denies "a command on two lines"               'git stash push'     "git -C $HUB \\
  stash"
denies "a commit with an identity"            'git commit'         "git -C $HUB -c user.name=A -c user.email=a@example.invalid commit -m x"
denies "a checkout of a tracked file"         'git checkout of files' "git -C $HUB checkout a.md"
denies "a checkout of an unknown word"        'git checkout of files' "git -C $HUB checkout \$(date)"
denies "a pull that stashes first"            'git pull --autostash'  "git -C $HUB pull --rebase --autostash"
denies "a checkout named by GIT_DIR"          'git commit'         "GIT_DIR=$HUB/.git GIT_WORK_TREE=$HUB git commit -m x"
ln -s "$HUB" "$TMP/link"
denies "a path through a symlink"             'git clean'          "git -C $TMP/link clean -fd"
denies "a folder that is not clear"           'absolute path'      "K=$HUB; for d in x; do git -C \$d stash; done"
denies "a command that cannot be parsed"      'absolute path'      "git -C $HUB commit -m 'x"
denies "a command inside the exit trap"        'git stash push'     "trap 'x=\$?; exit 0' EXIT
git -C $HUB stash"
denies "the way out"                          'git pull --ff-only' "git -C $HUB stash"

allows "a commit in a worktree"               "git -C $WT commit -m x"
allows "a restore in a worktree after cd"     "cd $WT && git restore a.md"
allows "a stash in another repository"        "git -C $OTHER stash"
allows "a worktree named beside the checkout" "K=$HUB; W=$WT; git -C \$W checkout -- a.md && git -C \$K log -1"
allows "a commit in a worktree from a script" ". $TMP/env.sh; git -C $HUB log -1; git -C \"\$KH\" commit -m x" "$HUB"
allows "a worktree after an unknown cd"       "cd \"\$(date)\"; git -C $WT commit -m x; git -C $HUB pull --ff-only"
allows "a runner without git"                 "nice -n 19 true; git -C $WT commit -m x; git -C $HUB log -1"
allows "a commit in a new folder"             "T=\$(mktemp -d); git -C \$T commit -m x" "$HUB"
allows "an unclear folder beside the checkout" "for f in a b; do git -C $HUB-tree/\$f commit -m x; done"
allows "an unclear folder in an inner worktree" "cd \"\$(git rev-parse --show-toplevel)\" && git commit -m x" "$IN"
allows "a branch switch"                      "git -C $HUB checkout topic"
allows "read-only commands"                   "git -C $HUB stash list; git -C $HUB clean -n; git -C $HUB diff"
allows "a removal of a worktree"              "git -C $HUB worktree remove $WT"
allows "a folder that does not exist"         "cd $TMP/none && git stash"
allows "an unclear folder with no mention"    "git -C \$UNSET stash"
allows "the words in a message"               "git -C $WT log --grep 'git stash $HUB'"

UNKNOWN='cd "$(git rev-parse --show-toplevel)"'
denies "a checkout of files in an unclear folder" 'absolute path'  "$UNKNOWN && git checkout ." "$HUB"
denies "a loop over relative folders"         'absolute path'      'for d in hub other; do git -C "$d" stash; done'
denies "a loop over every folder"             'absolute path'      'for d in */; do git -C "$d" stash; done'
denies "a loop over folders behind a variable" 'absolute path'     "K=$TMP; for d in \$K/hub \$K/other; do git -C \"\$d\" stash; done"
denies "a loop over a symlink"                'absolute path'      "for d in $TMP/link $OTHER; do git -C \"\$d\" stash; done"
denies "a folder from xargs"                  'absolute path'      "printf '%s\n' $HUB $OTHER | xargs -I{} git -C {} reset --hard"
denies "a folder with a pattern"              'absolute path'      "cd $TMP/hu* && git stash"
denies "a cd to a folder that is gone"        'absolute path'      "cd $TMP/gone
git commit -am x" "$HUB"
denies "a new folder in the checkout"         'git commit'         "mkdir -p $HUB/fresh && cd $HUB/fresh && git commit -m x"
denies "a git command in a variable"          'git stash push'     "G=\"git -C $HUB\"; \$G stash"
REAL_HOME=$HOME; HOME=$TMP; export HOME
denies "a loop over folders in the home"      'absolute path'      'for d in ~/hub ~/other; do git -C "$d" reset --hard; done'
denies "a loop over folders with \$HOME"      'absolute path'      'for d in hub other; do git -C "$HOME/$d" reset --hard; done' "$HUB"
HOME=$REAL_HOME

allows "a branch switch in an unclear folder" "$UNKNOWN && git checkout topic" "$HUB"
allows "an unclear folder below another path" "git -C $HUB log -1; for f in a b; do git -C $TMP/tree/\$f commit -m x; done"
allows "a worktree that the command adds"     "git worktree add -q -b new $TMP/new && cd $TMP/new && git commit -m x" "$HUB"
allows "a new repository"                     "T=\$(mktemp -d); cd \$T && git init -q && git commit -m x" "$HUB"

allows "stash commands that keep every stash" "git -C $WT stash; git -C $WT stash push -m x; git -C $WT stash apply; git -C $WT stash list; git -C $WT stash show"
allows "a stash action in a variable"         "git -C $WT stash \$A"
for a in pop drop clear 'branch x'; do
  denies "stash $a in a worktree"             "git stash ${a%% *}" "git -C $WT stash $a"
  allows "stash $a in another repository"     "git -C $OTHER stash $a"
done
denies "a push and a pop in a worktree"       'git stash pop'      "git stash -q; true; git stash pop -q" "$WT"
denies "a pop in a worktree after cd"         'git stash pop'      "cd $WT/sub && git stash pop"
denies "a pop in a new folder of a worktree"  'git stash pop'      "mkdir -p $WT/fresh && cd $WT/fresh && git stash pop"
denies "a pop in a worktree from a script"    'git stash pop'      ". $TMP/env.sh; git -C \"\$KH\" stash pop"
ln -s "$WT" "$TMP/wtlink"
denies "a pop through a symlink to a worktree" 'git stash pop'     "git -C $TMP/wtlink stash pop"
denies "the shared list as the cause"         'share one stash list' "git -C $WT stash pop"
denies "the way out of a pop"                 'git stash apply'    "git -C $WT stash pop"
denies "the checkout before the shared list"  'uncommitted work'   "git -C $HUB stash pop"
g -C "$OTHER" worktree add -q -b far "$TMP/far"
allows "a pop in a worktree of another repository" "git -C $TMP/far stash pop"
denies "a pop in an unclear folder"           'absolute path'      "$UNKNOWN && git stash pop" "$WT"
denies "a pop after a cd to a folder that is gone" 'absolute path' "cd $TMP/gone
git stash pop" "$WT"
allows "a push in an unclear folder"          "$UNKNOWN && git stash push" "$WT"
allows "a pop in an unclear folder elsewhere" "$UNKNOWN && git stash pop" "$OTHER"
allows "a pop below another folder"           "for d in a b; do git -C $OTHER/\$d stash pop; done" "$WT"
printf 'protected_checkouts:\n  - %s\n' "$OTHER/sub" > "$HOME_DIR/tl-relay.yaml"
allows "a pop when the list names a subfolder" "git -C $OTHER stash pop"
printf 'protected_checkouts:\n  - %s\n' "$HUB" > "$HOME_DIR/tl-relay.yaml"
LOOP='do git -C "$d" stash; done'
denies "a loop from another repository"       'absolute path'      "for d in $HUB $OTHER; $LOOP" "$OTHER"
denies "a loop from a worktree"               'absolute path'      "for d in $HUB $OTHER; $LOOP" "$WT"
denies "a folder from a substitution"         'absolute path'      "D=\$(echo $HUB); git -C \"\$D\" stash" "$OTHER"
denies "an array of folders"                  'absolute path'      "a=($HUB $OTHER); for d in \"\${a[@]}\"; $LOOP"
denies "an array of relative folders"         'absolute path'      "a=(hub other); for d in \"\${a[@]}\"; $LOOP"
denies "folders from a heredoc"               'absolute path'      "while read -r d; $LOOP <<E
$HUB
E"
denies "folders from a here-string"           'absolute path'      "while read -r d; $LOOP <<< $HUB"
denies "a list of folders in one word"        'absolute path'      "L='hub other'; for d in \$L; $LOOP"
denies "a loop over folders in the checkout"  'absolute path'      "for d in $HUB/*/; $LOOP"
denies "a list in braces"                     'absolute path'      "for d in $TMP/{hub,other}; $LOOP" "$OTHER"
mkdir -p "$HUB/app/[id]" "$IN/app/[id]"
denies "a folder with a bracket in its name"  'git stash push'     "cd '$HUB/app/[id]' && git stash"
allows "the same folder in a worktree"        "cd '$IN/app/[id]' && git commit -m x" "$HUB"
denies "the checkout from a new folder"       'git commit'         "T=\$(mktemp -d); cd \$T && git -C $HUB commit -am x"
denies "a checkout of files after a failed cd" 'absolute path'     "cd $TMP/gone
git checkout ." "$HUB"
allows "a worktree added on two lines"        "git -C $HUB \\
  worktree add -q $HUB/.trees/n && cd $HUB/.trees/n && git commit -m x" "$HUB"
allows "a commit in a copy"                   "cp -R $OTHER $TMP/copy && cd $TMP/copy && git commit -am x" "$HUB"
rm -r "$HUB/app" "$IN/app"

ROOT_OF="for r in hub other; do git -C $TMP/\$r reset -q --hard; done"
denies "a loop below a parent folder"         'absolute path'      "$ROOT_OF" "$WT"
denies "a loop below a parent in a variable"  'absolute path'      "R=$TMP; for d in hub other; do cd \"\$R/\$d\" && git stash; done" "$WT"
allows "a loop below a parent without the checkout" "for r in other up; do git -C $TMP/\$r commit -m x; done" "$WT"
denies "relative names in an array after cd"  'absolute path'      "cd $TMP; a=(hub other); for d in \"\${a[@]}\"; $LOOP" "$OTHER"
denies "relative names in a heredoc after cd" 'absolute path'      "cd $TMP; while read -r d; $LOOP <<E
hub
E" "$OTHER"
denies "a file of an unclear subfolder"       'absolute path'      'cd "$(git rev-parse --show-toplevel)/sub" && git checkout b.md' "$HUB"
denies "a checkout of a brace list"           'git checkout of files' "git -C $HUB checkout {a,b}.md"
denies "a relative path from a new folder"    'git reset --hard'   "mkdir -p $TMP/fresh && cd $TMP/fresh && git -C ../hub reset -q --hard"
denies "another placeholder of xargs"         'absolute path'      "printf '%s\n' $HUB | xargs -I% git -C % stash" "$OTHER"
denies "a placeholder of xargs apart"         'absolute path'      "printf '%s\n' $HUB | xargs -I R git -C R stash" "$OTHER"
JSON=$(jq -nc '[range(10) | {a: 1, b: 2, c: 3}]'); START=$(date +%s)
allows "a long JSON text"                     "$UNKNOWN && echo '$JSON' > f.json && git commit -am x" "$WT"
[ $(( $(date +%s) - START )) -lt 5 ] && ok "a long JSON text takes no time" || bad "a long JSON text took 5 s or more"
JSON=$(/usr/bin/python3 -c 'print("{\"ids\":[%s],\"x\":{\"a\":1}}" % ",".join(map(str, range(20000))))'); START=$(date +%s)
allows "a long list in braces"                "$UNKNOWN && echo '$JSON' > f.json && git commit -am x" "$WT"
[ $(( $(date +%s) - START )) -lt 5 ] && ok "a long list in braces takes no time" || bad "a long list in braces took 5 s or more"
TEXT=$(/usr/bin/python3 -c 'print("cat > f.txt <<E\n" + "git log --oneline\n" * 8000 + "E")'); START=$(date +%s)
allows "many lines with git"                  "$TEXT" "$WT"
[ $(( $(date +%s) - START )) -lt 5 ] && ok "many lines with git take no time" || bad "many lines with git took 5 s or more"

echo two > "$UP/a.md"; g -C "$UP" commit -qam two
allows "a fast-forward pull"                  "git -C $HUB pull --ff-only origin main"
g -C "$HUB" pull -q --ff-only origin main && [ "$(cat "$HUB/a.md")" = two ] && ok "the pull changes the file" || bad "the pull failed"

printf 'project:\n  root: /x\n' > "$HOME_DIR/tl-relay.yaml"
allows "every command without a list"         "git -C $HUB stash"
printf 'protected_checkouts: hub\n' > "$HOME_DIR/tl-relay.yaml"
denies "a risky command when the list is wrong" 'protected_checkouts' "git -C $OTHER stash"
allows "safe commands when the list is wrong"   "git -C $OTHER stash list; git -C $OTHER checkout -b x; git log --grep commit"
rm "$HOME_DIR/tl-relay.yaml"
allows "every command without a config file"  "git -C $HUB stash"

printf 'not json' | TL_RELAY_HOME="$HOME_DIR" /usr/bin/python3 "$H" >"$TMP/out" 2>&1; rc=$?
{ [ "$rc" -eq 0 ] && [ ! -s "$TMP/out" ]; } && ok "bad input exits 0 with no output" || bad "rc=$rc out='$(cat "$TMP/out")'"

grep -qF "/maintainer/hooks/guard-shared-checkout.py'" "$(dirname "$0")/../user-fragment.json" \
  && ok "the user fragment registers the hook" || bad "user-fragment.json does not register the hook"

report
