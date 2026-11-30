#!/usr/bin/env python3
"""Parse a write-plan Markdown file into blocks for the HTML companion."""
from __future__ import annotations

import hashlib
import html
import re
from dataclasses import dataclass

FENCE = re.compile(r"^(`{3,}|~{3,})\s*(.*)$")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
RULE = re.compile(r"^---+\s*$")
ITEM = re.compile(r"^(?:(?:[-*]|\d+\.)\s+(.*)|[-*])$")
CODE_SPAN = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)", re.DOTALL)
BOLD = re.compile(r"(?<![A-Za-z0-9])\*\*(?=\S)(.+?)(?<=\S)\*\*", re.DOTALL)
DELIMITER = re.compile(r"^:?-+:?$")
CELL_TOKEN = re.compile(r"\\\||`[^`]*`|\||[^\\|`]+|.")
LINK = re.compile(r"\[([^\]]+)\]\(([^()\s]*(?:\([^()\s]*\)[^()\s]*)*)\)")


@dataclass(frozen=True)
class Block:
    kind: str
    text: str
    level: int = 0
    lang: str = ""
    items: tuple[str, ...] = ()
    rows: tuple[tuple[str, ...], ...] = ()
    line: int = 0


def split_frontmatter(markdown: str) -> tuple[dict[str, object], str, int]:
    lines = markdown.split("\n")
    if not lines or lines[0].strip() != "---":
        return {}, markdown, 1
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        return {}, markdown, 1
    meta: dict[str, object] = {}
    key = None
    for raw in lines[1:end]:
        stripped = raw.strip()
        if stripped.startswith("- ") and key is not None and isinstance(meta.get(key), list):
            meta[key].append(stripped[2:].strip())
        elif ":" in raw and not raw.startswith(" "):
            key, _, value = raw.partition(":")
            key, value = key.strip(), value.strip()
            meta[key] = value if value else []
    return meta, "\n".join(lines[end + 1:]), end + 2


def _is_starter(line: str) -> bool:
    return bool(
        FENCE.match(line) or HEADING.match(line) or RULE.match(line)
        or (ITEM.match(line) and len(line) > 1) or line.startswith(("|", ">"))
    )


def _cells(line: str) -> tuple[str, ...]:
    text = line.strip()
    if text.startswith("|"):
        text = text[1:]
    if text.endswith("|") and not text.endswith("\\|"):
        text = text[:-1]
    cells: list[str] = []
    current: list[str] = []
    for token in CELL_TOKEN.findall(text):
        if token == "|":
            cells.append("".join(current).strip())
            current = []
        else:
            current.append(token.replace("\\|", "|"))
    cells.append("".join(current).strip())
    return tuple(cells)


def _parse_list(lines: list[str], i: int) -> tuple[list[str], int]:
    items: list[str] = []
    while i < len(lines):
        cur = lines[i]
        match = ITEM.match(cur)
        if match:
            items.append(match.group(1) or "")
            i += 1
            continue
        nxt = i + 1
        while nxt < len(lines) and not lines[nxt].strip():
            nxt += 1
        indented = cur.startswith((" ", "\t")) and cur.strip()
        gap_then_indented = (
            not cur.strip() and nxt < len(lines) and lines[nxt].startswith((" ", "\t"))
        )
        if indented or gap_then_indented:
            items[-1] += "\n" + cur
        elif not gap_then_indented:
            break
        i += 1
    return items, i


def parse_blocks(body: str, first_line: int = 1) -> list[Block]:
    lines = body.split("\n")
    blocks: list[Block] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        at = first_line + i
        if not line.strip():
            i += 1
            continue
        fence = FENCE.match(line)
        if fence:
            marker, lang = fence.group(1), fence.group(2).strip()
            close = re.compile("^" + re.escape(marker[0]) + "{" + str(len(marker)) + r",}\s*$")
            end = next((j for j in range(i + 1, len(lines)) if close.match(lines[j])), None)
            if end is None:
                raise ValueError(f"code fence opened at line {at} never closes")
            blocks.append(Block("code", "\n".join(lines[i + 1:end]), lang=lang, line=at))
            i = end + 1
            continue
        heading = HEADING.match(line)
        if heading:
            blocks.append(Block("heading", heading.group(2), level=len(heading.group(1)), line=at))
            i += 1
            continue
        if RULE.match(line):
            blocks.append(Block("rule", line.strip(), line=at))
            i += 1
            continue
        if line.startswith("|"):
            start = i
            while i < len(lines) and lines[i].startswith("|"):
                i += 1
            raw = lines[start:i]
            parsed = [_cells(r) for r in raw]
            if len(parsed) > 1 and all(DELIMITER.match(c) for c in parsed[1]):
                del parsed[1]
            rows = tuple(parsed)
            blocks.append(Block("table", "\n".join(raw), rows=rows, line=at))
            continue
        if line.startswith(">"):
            start = i
            while i < len(lines) and lines[i].startswith(">"):
                i += 1
            text = "\n".join(re.sub(r"^>\s?", "", r) for r in lines[start:i])
            blocks.append(Block("quote", text, line=at))
            continue
        if ITEM.match(line):
            start = i
            items, i = _parse_list(lines, i)
            blocks.append(
                Block("list", "\n".join(lines[start:i]), items=tuple(items), line=at)
            )
            continue
        start = i
        i += 1
        while i < len(lines) and lines[i].strip() and not _is_starter(lines[i]):
            i += 1
        blocks.append(Block("paragraph", "\n".join(lines[start:i]), line=at))
    return blocks


SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:")
NETWORK_PATH = re.compile(r"[/\\]{2}")


def _safe_url(url: str) -> bool:
    if not url or NETWORK_PATH.match(url):
        return False
    if any(ord(c) <= 0x20 or ord(c) == 0x7F for c in url):
        return False
    found = SCHEME.match(url)
    return found is None or found.group(0)[:-1].lower() in ("http", "https")


def render_inline(text: str) -> str:
    spans: list[str] = []

    def stash(match: re.Match) -> str:
        code = match.group(2)
        if len(code) > 2 and code[0] == code[-1] == " " and code.strip():
            code = code[1:-1]
        spans.append(f"<code>{code}</code>")
        return f"\x00{len(spans) - 1}\x00"

    def link(match: re.Match) -> str:
        url = html.unescape(match.group(2)).replace("&amp;", "&")
        if "\x00" in url or not _safe_url(url):
            spans.append(re.sub("\x00(\\d+)\x00", lambda m: spans[int(m.group(1))], match.group(0)))
            return f"\x00{len(spans) - 1}\x00"
        label = BOLD.sub(r"<strong>\1</strong>", match.group(1))
        anchor = f'<a href="{html.escape(url, quote=True)}">{label}</a>'
        spans.append(re.sub("\x00(\\d+)\x00", lambda m: spans[int(m.group(1))], anchor))
        return f"\x00{len(spans) - 1}\x00"

    out = CODE_SPAN.sub(stash, html.escape(text.replace("\x00", "\ufffd"), quote=False))
    out = BOLD.sub(r"<strong>\1</strong>", LINK.sub(link, out))
    return re.sub("\x00(\\d+)\x00", lambda m: spans[int(m.group(1))], out)


def prose_hash(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()[:12]
