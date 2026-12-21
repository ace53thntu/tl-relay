import re

SUBCOMMAND_TOOLS = ("git", "gh", "npm", "pnpm", "yarn", "docker", "kubectl", "helm", "aws", "az", "terraform", "cargo",
                    "go", "brew")
SEGMENT = r"[A-Za-z0-9_.+-]+"
PLAIN_PROGRAM = "(?:~?/)?(?:" + SEGMENT + "/)*" + SEGMENT
PLAIN_WORD = r"[A-Za-z][A-Za-z0-9_-]*"
MAX_SHAPE = 200
CUT = "…"
VARIABLE = r"\$(?:[A-Za-z_][A-Za-z0-9_]*(?![A-Za-z0-9_])|\{[A-Za-z_][A-Za-z0-9_]*\}|[0-9?#@*!$-])"
SKIP = re.compile(r"(?:[ \t]|\r(?=\n)|\\\n)+")
OPERATOR = re.compile(r"[;&|<>()]+")
TOKEN_PREFIX = re.compile(r"GH_TOKEN=\$\(gh auth token -u [A-Za-z0-9][A-Za-z0-9-]*\)(?= )")
WORD = re.compile(r"(?:[^\s;&|<>()$`\\'\"]|'[^']*'|\"(?:[^\"$`\\]|\\.|" + VARIABLE + r")*\"|\\[^\n]|" + VARIABLE + ")+",
                  re.DOTALL)
ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
OPENERS = ("if", "then", "elif", "else", "do", "while", "until", "!", "{")
STOP_WORDS = ("case", "[[")
GIT_VALUE_OPTIONS = ("-C", "-c")


def command_shape(command: str) -> str:
    parts = []
    index, size = 0, len(command)
    at_command, tool, value_next, adjacent = True, "", False, False

    def hide():
        if not parts or parts[-1] != "_":
            parts.append("_")

    while index < size:
        if sum(map(len, parts)) + len(parts) > MAX_SHAPE:
            break
        skipped = SKIP.match(command, index)
        if skipped:
            index, adjacent = skipped.end(), False
            continue
        char = command[index]
        if char == "\n":
            if not at_command:
                parts.append(";")
            index, at_command, tool, value_next, adjacent = index + 1, True, "", False, False
            continue
        if char == "#" and not adjacent:
            end = command.find("\n", index)
            index = size if end == -1 else end
            continue
        operator = OPERATOR.match(command, index)
        if operator:
            text = operator.group()
            split = text[-1] in "<(" and command.startswith("\\\n", operator.end())
            if ("<<" in text or "((" in text or ")(" in text or split
                    or text[0] == "(" and (adjacent or not at_command)):
                parts.append(CUT)
                break
            parts.append(text)
            index, adjacent = operator.end(), False
            at_command = text[-1] == "(" or text[-1] in ";&|" and not set(text) & set("<>")
            tool, value_next = "", False
            continue
        word = at_command and TOKEN_PREFIX.match(command, index) or WORD.match(command, index)
        after = command[word.end():word.end() + 1] if word else ""
        if not word or after and after in tuple("$`\\'\""):
            parts.append(CUT)
            break
        text = word.group()
        index, adjacent = word.end(), True
        if text in STOP_WORDS:
            parts += [text, CUT]
            break
        if not at_command:
            if tool == "git" and value_next:
                value_next = False
                hide()
            elif tool == "git" and text in GIT_VALUE_OPTIONS:
                value_next = True
                hide()
            else:
                if tool and re.fullmatch(PLAIN_WORD, text):
                    parts.append(text)
                else:
                    hide()
                tool = ""
        elif text in OPENERS:
            parts.append(text)
        elif ASSIGNMENT.match(text):
            hide()
        else:
            at_command = False
            if text == "}" or re.fullmatch(PLAIN_PROGRAM, text):
                name = text.rsplit("/", 1)[-1]
                parts.append(name)
                tool = name if name in SUBCOMMAND_TOOLS else ""
            else:
                hide()
    shape = " ".join(parts)
    return shape if len(shape) <= MAX_SHAPE else shape[:MAX_SHAPE - 1] + CUT
