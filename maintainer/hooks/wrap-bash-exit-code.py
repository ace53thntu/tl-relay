#!/usr/bin/env python3
# PreToolUse/Bash: boc lenh de shell luon thoat 0 va in "[exit code N]" khi lenh loi.
# Lenh loi di qua PostToolUseFailure: su kien do thay output o truong `error` nhung
# khong sua duoc, nen redact-secrets-output.py chi che duoc output cua lenh thoat 0.
# Lenh tu dat trap EXIT rieng thi van lot.
# Chi them dong trap: boc lenh trong { } hay them lenh phia sau lam Claude Code bo qua
# Read() deny rule voi cat, grep, sed (do tren 2.1.358).
# Chi boc o bypass mode: lenh da boc khong qua duoc kiem tra permission o cac mode khac.
#
# Hook nay cung xu ly `cd <dir>` di kem lenh doc file, vi Claude Code khong dam bao ban
# viet lai nao duoc chay khi nhieu hook cung tra updatedInput.
import json
import os
import re
import sys

MARK = "__cc_rc=$?;"
TRAP = "trap '__cc_rc=$?; [ \"$__cc_rc\" -eq 0 ] || printf \"\\n[exit code %s]\\n\" \"$__cc_rc\"; exit 0' EXIT\n"

READER = (r"(?:grep|rg|cat|head|tail|sed|awk|nl|wc|diff|less|more|bat|find|ls|jq|fd|sort|comm"
          r"|git\s+(?:diff|log|show|grep|blame|ls-files))\s")
CD = re.compile(r"^\s*cd\s+(.*?)\s*(?:2>\s*\S+\s*)?(?:&&|;|$)", re.M)
SUSPECT = re.compile(r"(?:^|[;&|]|\b(?:then|do|else)\b)[ \t]*" + READER, re.M)
STDIN_ONLY = re.compile(
    r"(?:cat|head|tail|wc|sort|nl|less|more|bat)(?:\s+-\S+|\s+\+?\d+)*"
    r"|(?:grep|rg)(?:\s+-[abchilnoqsvwxyzEFGHLPSU]+|\s+-[ABCm]\s*\d+|\s+--color\S*)*\s+[^\s-]\S*"
    r"|sed(?:\s+-[nEr]+)*\s+[^\s-]\S*"
    r"|awk(?:\s+-F\s*\S+)*\s+[^\s-]\S*"
    r"|jq(?:\s+-[rcesSnMj]+)*\s+[^\s-]\S*")
SENSITIVE = re.compile(r"(?<![\w)\]])\.(?:env|npmrc|netrc|ssh|aws|docker|zshrc|zshenv|zprofile|bashrc|bash_profile|profile)\b"
                       r"|\bhosts\.yml\b|\.(?:pem|key|p8|p12|jks|keystore)\b")
QUIET = re.compile(r"\s*(?:2>&1|[12]?>\s*/dev/null)")
QUOTED = re.compile(r"'[^']*'|\"(?:[^\"\\]|\\.)*\"|\\.", re.S)
OPERATOR = re.compile(r"&&|\|\||\|&|[;|\n]|(?<!>)&(?!>)")


def split_commands(cmd):
    """Return [operator, raw text, text with each quoted part as Q] per command, or None when unsure."""
    parts, i = [["", "", ""]], 0
    while i < len(cmd):
        quoted, op = QUOTED.match(cmd, i), OPERATOR.match(cmd, i)
        if op:
            parts.append([op.group(), "", ""])
            i = op.end()
            continue
        if not quoted and cmd[i] in "'\"`<()#":
            return None
        raw = quoted.group() if quoted else cmd[i]
        parts[-1][1] += raw
        parts[-1][2] += "Q" if quoted else raw
        i += len(raw)
    return parts


def reads_stdin_only(op, bare):
    return op in ("|", "|&") and bool(STDIN_ONLY.fullmatch(QUIET.sub("", bare).strip()))


def as_git_c(parts):
    """Return the command with `cd <dir>` folded into `git -C <dir>`, or None when the result could differ."""
    first = re.fullmatch(r"\s*cd\s+([^\s$-][^\s$]*|\"[^\"$`\\]+\"|'[^']+')\s*", parts[0][1])
    if not first or len(parts) < 2 or parts[1][0] not in ("&&", ";"):
        return None
    out = ""
    for n, (op, raw, bare) in enumerate(parts[1:]):
        if re.search(r"[*?\[]", bare) or re.search(r"\$\(|`|PWD", raw) or ">" in QUIET.sub("", bare):
            return None
        git = re.match(r"(\s*)git\s+", raw)
        if git:
            raw = "%sgit -C %s %s" % (git.group(1), first.group(1), raw[git.end():])
        elif not reads_stdin_only(op, bare) and not re.match(r"\s*echo\b", bare):
            return None
        out += (op if n else "") + raw
    return out.strip()


def check_cd(cmd, cwd):
    """Return (rewritten command, deny reason); both None when the command may run as written."""
    cd = CD.search(cmd)
    if not cd or not SUSPECT.search(cmd):
        return None, None
    parts = split_commands(cmd.strip())
    rewritten = None
    if parts:
        readers = [op for op, _, bare in parts
                   if re.match(r"\s*(?:(?:then|do|else)\s+)?" + READER, bare + " ") and not reads_stdin_only(op, bare)]
        if not readers:
            return None, None
        rewritten = as_git_c(parts)
    if rewritten:
        return rewritten, None
    return None, ("Claude Code khong theo doi cd, nen path tuong doi sau cd khong kiem tra duoc voi Read() deny rule "
                  "va no phai dung lai hoi nguoi dung. Bo cd, dung absolute path. Thu muc do la: "
                  + os.path.join(cwd, cd.group(1).strip("\"'")))


def main():
    payload = json.load(sys.stdin)
    tool_input = payload.get("tool_input") or {}
    cmd = tool_input.get("command")
    if not isinstance(cmd, str) or not cmd.strip() or MARK in cmd:
        return
    bypass = payload.get("permission_mode") == "bypassPermissions"
    rewritten, reason = check_cd(cmd, payload.get("cwd") or "")
    # Bypass mode khong dung lai hoi khi gap cd, nhung vong lap, glob va find -exec van doc
    # duoc file ma Read() deny rule cam.
    if bypass and not SENSITIVE.search(cmd):
        reason = None
    out = {"hookEventName": "PreToolUse"}
    if reason:
        out.update(permissionDecision="deny", permissionDecisionReason=reason)
    else:
        if rewritten:
            cmd = rewritten
            out["additionalContext"] = "Hook da doi `cd <dir> && git` thanh `git -C <dir>`; thu muc lam viec khong doi."
        if bypass:
            cmd = TRAP + cmd
        if cmd == tool_input["command"]:
            return
        out["updatedInput"] = dict(tool_input, command=cmd)
    json.dump({"hookSpecificOutput": out}, sys.stdout)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
