#!/bin/sh
. "$(dirname "$0")/lib.sh"
H="$(dirname "$0")/../nudge-codegraph.py"

TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
TMP=$(CDPATH= cd "$TMP" && pwd -P)
I="$TMP/indexed"; N="$TMP/plain"
mkdir -p "$I/.codegraph" "$I/repo/src" "$I/repo/node_modules/x" "$I/_knowledge" "$I/.claude/worktrees/w/src" "$N/src"

hook() { jq -n --arg c "$1" --arg d "${2:-$N}" '{tool_name:"Bash",cwd:$d,tool_input:{command:$c}}' | /usr/bin/python3 "$H" 2>/dev/null; }
context() { printf '%s' "$1" | jq -r '.hookSpecificOutput.additionalContext // ""' 2>/dev/null; }

nudges() { # label, command, cwd
  o=$(hook "$2" "${3:-}"); c=$(context "$o")
  if printf '%s' "$c" | grep -qF 'codegraph_explore' && printf '%s' "$c" | grep -qF 'orderTotal'; then
    ok "nudges: $1"
  else
    bad "no nudge for $1: '$o'"
  fi
}
silent() { # label, command, cwd
  o=$(hook "$2" "${3:-}")
  { [ -f "$H" ] && [ -z "$o" ]; } && ok "silent: $1" || bad "expected no output for $1, got '$o'"
}

nudges "a recursive grep by absolute path"   "grep -rn 'orderTotal' $I/repo/src"
nudges "rg"                                  "rg -n orderTotal $I/repo/src"
nudges "git grep with -C"                    "git -C $I/repo grep -n orderTotal"
nudges "git grep limited to a path"          "git -C $I/repo grep -n orderTotal -- src"
nudges "a search of the cwd"                 "rg orderTotal" "$I/repo"
nudges "a single code file"                  "grep -n 'orderTotal(' $I/repo/src/a.ts"
nudges "a path behind a variable"            "R=$I/repo; grep -rn orderTotal \$R/src"
nudges "a quoted alternation"                "grep -rnE 'orderTotal|lineTotal' $I/repo/src | head -5"
nudges "a pattern given with -e"             "grep -rn -A 3 -e orderTotal $I/repo/src"
nudges "a second statement"                  "ls $N; grep -rn orderTotal $I/repo/src"
nudges "a search inside a loop"              "for d in a b; do nice -n 19 grep -rn orderTotal $I/repo/src; done"
nudges "an include glob for code"            "grep -rn orderTotal $I/repo --include='*.{ts,tsx}'"
nudges "a globbed code path"                 "grep -n orderTotal $I/repo/src/*.ts"

silent "a repository with no index"          "grep -rn orderTotal $N/src"
silent "a pattern with no symbol"            "grep -rn 'todo' $I/repo/src"
silent "git grep at another revision"        "git -C $I/repo grep -n orderTotal origin/main -- src"
silent "git grep at a commit"                "git -C $I/repo grep -n orderTotal 3c13093654"
silent "a keyword sweep with one symbol"     "grep -rnE 'history|audit|orderTotal|purge' $I/repo/src"
silent "a grep that filters a pipe"          "git log --oneline | grep orderTotal" "$I/repo"
silent "a file that holds no symbols"        "grep -n orderTotal $I/repo/README.md"
silent "an include glob for text files"      "grep -rn orderTotal $I/repo --include='*.md'"
silent "node_modules"                        "grep -rn orderTotal $I/repo/node_modules/x"
silent "a knowledge folder"                  "grep -rn orderTotal $I/_knowledge"
silent "a worktree under a hidden folder"    "grep -rn orderTotal $I/.claude/worktrees/w/src"
silent "a path behind an unknown variable"   "grep -rn orderTotal \$UNSET/src" "$I/repo"
silent "grep text inside a heredoc"          "cat > $N/x.sh <<'E'
grep -rn orderTotal $I/repo/src
E"
silent "a command with no search"            "ls $I/repo/src"
silent "unbalanced quotes"                   "grep -rn 'orderTotal $I/repo/src"

d=$(_decision "$(hook "grep -rn orderTotal $I/repo/src")")
{ [ -f "$H" ] && [ -z "$d" ]; } && ok "leaves the permission decision alone" || bad "decision='$d'"

printf 'not json' | /usr/bin/python3 "$H" >"$TMP/out" 2>&1; rc=$?
{ [ "$rc" -eq 0 ] && [ ! -s "$TMP/out" ]; } && ok "bad input exits 0 with no output" || bad "rc=$rc out='$(cat "$TMP/out")'"

grep -qF "/maintainer/hooks/nudge-codegraph.py'" "$(dirname "$0")/../user-fragment.json" \
  && ok "the user fragment registers the hook" || bad "user-fragment.json does not register the hook"

report
