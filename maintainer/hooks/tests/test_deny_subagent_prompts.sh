#!/bin/sh
. "$(dirname "$0")/lib.sh"
H="$(dirname "$0")/../deny-subagent-prompts.sh"

prompt() { # permission mode, agent id
  jq -n --arg m "$1" --arg a "${2:-}" '{hook_event_name:"PermissionRequest",tool_name:"Bash",permission_mode:$m,
    tool_input:{command:"echo hi"}} + (if $a == "" then {} else {agent_id:$a,agent_type:"general-purpose"} end)' | sh "$H" 2>&1
}

out=$(prompt bypassPermissions agent-1)
printf '%s' "$out" | jq -e '.hookSpecificOutput | .hookEventName == "PermissionRequest" and .decision.behavior == "deny" and (.decision.message | length > 0)' >/dev/null 2>&1 \
  && ok "denies a subagent's prompt with a message" || bad "denies a subagent's prompt with a message: '$out'"

out=$(prompt bypassPermissions)
[ -z "$out" ] && ok "leaves the main session's prompt to the user" || bad "leaves the main session's prompt to the user: '$out'"

for mode in default acceptEdits plan; do
  out=$(prompt "$mode" agent-1)
  [ -z "$out" ] && ok "leaves a subagent's prompt to the user in $mode mode" || bad "leaves a subagent's prompt to the user in $mode mode: '$out'"
done

report
