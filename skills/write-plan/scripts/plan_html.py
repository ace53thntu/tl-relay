#!/usr/bin/env python3
"""Render a write-plan Markdown file as one offline HTML page."""
from __future__ import annotations

import html
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

from plan_md import FENCE, HEADING, ITEM, RULE, Block, parse_blocks, prose_hash, render_inline, split_frontmatter

ASSETS = pathlib.Path(__file__).parent / "assets"
TASK_HEADING = re.compile(r"^Task[ \t]+([A-Za-z0-9]+(?:\.[A-Za-z0-9]+)*)")
STEP_ITEM = re.compile(r"^\[[ xX]\] \*\*Step")
CHECKBOX = re.compile(r"^\[[ xX]\] ")
TASK_BRIEF = ASSETS.parent.parent.parent / "run-plan" / "scripts" / "task-brief"
PREAMBLE = (
    "You are implementing one task of an implementation plan. Work only in the files the task "
    "lists. Follow its steps in order. Run the commands it names and report what they print."
)

HOW_TO_RUN = (
    '<section id="how-to-run" lang="en"><h2>How to run this plan</h2>'
    "<p>Run the plan with <code>run-plan</code>, or paste one task's prompt into any "
    "coding agent, one task at a time, in order. Each task's steps hold its tests "
    "and commands.</p></section>"
)


ANCHOR_TAG = re.compile(r"</?a\b[^>]*>")
LANG_CODE = re.compile(r"^[A-Za-z][A-Za-z0-9-]{0,15}$")


class _Prose:
    def __init__(self, lang: str = "", translations: dict | None = None) -> None:
        self.lang = lang
        self.translations = translations or {}
        self.units: list[tuple[str, str]] = []


_ctx = _Prose()


def _wrap(en: str, other: str | None) -> str:
    if other is None:
        return f'<span class="untranslated" data-lang="{html.escape(_ctx.lang)}" lang="en">{en}</span>'
    other = other.replace("<code>", '<code lang="en">')
    return f'<span data-lang="{html.escape(_ctx.lang)}">{other}</span>'


def _prose(text: str) -> str:
    en = render_inline(text)
    if not text.strip():
        return en
    key = prose_hash(text)
    _ctx.units.append((key, text))
    if not _ctx.lang:
        return en
    translated = _ctx.translations.get(key)
    return f'<span data-lang="en">{en}</span>' + _wrap(
        en, render_inline(translated) if isinstance(translated, str) else None
    )


def task_id(heading: str) -> str | None:
    m = TASK_HEADING.match(heading)
    return m.group(1) if m and any(c.isdigit() for c in m.group(1)) else None


def _is_sub_id(tid: str, parent: str) -> bool:
    return tid.startswith(parent) and re.match(r"[A-Za-z.]", tid[len(parent):]) is not None


def _card_heads(blocks: list[Block]) -> dict[int, str]:
    heads: dict[int, str] = {}
    card_level: int | None = None
    card_id = ""
    for b in blocks:
        if b.kind != "heading":
            continue
        tid = task_id(b.text)
        if card_level is not None and b.level > card_level:
            if tid is None or _is_sub_id(tid, card_id):
                continue
        card_level = b.level if tid is not None else None
        if tid is not None:
            card_id = tid
            heads[b.line] = tid
    return heads


def _plain(text: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", render_inline(text)))


def _slug(text: str, used: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "section"
    slug, n = base, 2
    while slug in used or slug in ("toc", "how-to-run"):
        slug, n = f"{base}-{n}", n + 1
    used.add(slug)
    return slug


def _code(block: Block) -> str:
    lang = re.sub(r"[^A-Za-z0-9_+-]", "", block.lang.split(" ")[0])
    cls = f' class="language-{html.escape(lang, quote=True)}"' if lang else ""
    return (
        '<div class="code" lang="en"><button class="copy" type="button">Copy</button>'
        f"<pre><code{cls}>{html.escape(block.text, quote=False)}</code></pre></div>"
    )


def _is_wrap_line(line: str) -> bool:
    text = line.strip()
    return bool(
        line.startswith((" ", "\t")) and text and not text.startswith(("|", ">"))
        and not (FENCE.match(text) or HEADING.match(text) or RULE.match(text) or ITEM.match(line.lstrip()))
    )


def _split_item(item: str) -> tuple[str, str]:
    first, _, rest = item.partition("\n")
    if not rest.strip():
        return first, ""
    rest_lines = rest.split("\n")
    while rest_lines and _is_wrap_line(rest_lines[0]):
        first += " " + rest_lines.pop(0).strip()
    lines = [ln for ln in rest_lines if ln.strip()]
    if not lines:
        return first, ""
    indent = min(len(ln) - len(ln.lstrip()) for ln in lines)
    return first, "\n".join(ln[indent:] if ln.strip() else "" for ln in rest_lines)


def _item_body(item: str) -> str:
    first, rest = _split_item(item)
    return _prose(first) + _blocks(parse_blocks(rest)) if rest else _prose(first)


def _item_numbers(block: Block) -> list[int | None]:
    numbers: list[int | None] = []
    for line in block.text.split("\n"):
        if ITEM.match(line):
            m = re.match(r"(\d+)\.", line)
            numbers.append(int(m.group(1)) if m else None)
    return numbers


def _list_html(items: tuple[str, ...], number: int | None) -> str:
    tag = "ul" if number is None else "ol"
    start = f' start="{int(number)}"' if number not in (None, 1) else ""
    inner = "".join(f"<li>{_item_body(i)}</li>" for i in items)
    return f"<{tag}{start}>{inner}</{tag}>"


def _list(block: Block) -> str:
    return _list_html(block.items, _item_numbers(block)[0])


def _table(block: Block) -> str:
    head, *rows = block.rows
    th = "".join(f"<th>{render_inline(c)}</th>" for c in head)
    body = "".join(
        "<tr>" + "".join(f"<td>{render_inline(c)}</td>" for c in r) + "</tr>" for r in rows
    )
    return (
        f'<div class="table-wrap" lang="en"><table><thead><tr>{th}</tr></thead>'
        f"<tbody>{body}</tbody></table></div>"
    )


def _block(block: Block) -> str:
    if block.kind == "code":
        return _code(block)
    if block.kind == "list":
        return _list(block)
    if block.kind == "table":
        return _table(block)
    if block.kind == "rule":
        return "<hr>"
    if block.kind == "quote":
        return f"<blockquote>{_blocks(parse_blocks(block.text))}</blockquote>"
    if block.kind == "heading":
        n = min(max(block.level, 1), 6)
        return f"<h{n}>{_prose(block.text)}</h{n}>"
    return f"<p>{_prose(block.text)}</p>"


def _blocks(blocks: list[Block]) -> str:
    return "".join(_block(b) for b in blocks)


def _is_step(block: Block) -> bool:
    return block.kind == "list" and any(STEP_ITEM.match(i) for i in block.items)


def _body(
    blocks: list[Block], used: set[str], prompts: dict[str, str]
) -> tuple[str, list[tuple[str, str, bool]]]:
    out: list[str] = []
    toc: list[tuple[str, str, bool]] = []
    heads = _card_heads(blocks)
    in_task = in_step = False
    card_level = 0

    def close(step_only: bool = False) -> None:
        nonlocal in_task, in_step
        if in_step:
            out.append("</div>")
            in_step = False
        if in_task and not step_only:
            out.append("</section>")
            in_task = False

    for b in blocks:
        tid = heads.get(b.line)
        is_task = tid is not None
        if b.kind == "heading" and (b.level <= 4 or is_task or in_task):
            if is_task:
                close()
                card_level = b.level
            elif in_task and b.level > card_level:
                if b.level <= 4:
                    close(step_only=True)
            else:
                close()
            ident = _slug(_plain(b.text), used) if b.level in (2, 3) or is_task else None
            if b.level == 2 or is_task:
                toc.append((ident, b.text, is_task))
            if is_task:
                out.append('<section class="task-card">')
                in_task = True
            id_attr = f' id="{ident}"' if ident else ""
            out.append(f"<h{b.level}{id_attr}>{_prose(b.text)}</h{b.level}>")
            if is_task and tid in prompts:
                out.append(
                    '<button class="copy-prompt" type="button" lang="en">Copy prompt</button>'
                    f'<template class="prompt">{html.escape(prompts[tid])}</template>'
                )
        elif in_task and _is_step(b):
            numbers = _item_numbers(b)
            plain: list[int] = []

            def flush() -> None:
                if plain:
                    out.append(
                        _list_html(tuple(b.items[k] for k in plain), numbers[plain[0]])
                    )
                    plain.clear()

            for k, item in enumerate(b.items):
                if not STEP_ITEM.match(item):
                    plain.append(k)
                    continue
                flush()
                close(step_only=True)
                first, rest = _split_item(item)
                first = CHECKBOX.sub("", first)
                out.append(
                    f'<div class="step-card"><p class="step-title">{_prose(first)}</p>'
                    + (_blocks(parse_blocks(rest)) if rest else "")
                )
                in_step = True
            flush()
        elif in_task and b.kind == "rule":
            close(step_only=True)
            out.append(_block(b))
        else:
            out.append(_block(b))
    close()
    return "".join(out), toc


def _toc(entries: list[tuple[str, str, bool]]) -> str:
    items = "".join(
        f'<li class="{"task" if t else "sec"}"><a href="#{i}">{ANCHOR_TAG.sub("", _prose(text))}</a></li>'
        for i, text, t in entries
    )
    return f'<nav id="toc"><h2 lang="en">Contents</h2><ul>{items}</ul></nav>'


def hidden_tasks(markdown: str) -> list[tuple[str, int, int]]:
    _, body, first = split_frontmatter(markdown)
    blocks = parse_blocks(body, first)
    lines = markdown.split("\n")
    visible = {task_id(b.text) for b in blocks if b.kind == "heading"}
    found = []
    for b in blocks:
        if b.kind != "code":
            continue
        mark = FENCE.match(lines[b.line - 1]).group(1)
        text = b.text.split("\n")
        if len(mark) != 3 and not any(t.startswith(mark) for t in text):
            continue
        for n, t in enumerate(text, b.line + 1):
            m = HEADING.match(t)
            tid = task_id(m.group(2)) if m else None
            if tid is not None and tid not in visible:
                found.append((tid, n, b.line))
    return found


def task_prompts(plan_path: pathlib.Path) -> dict[str, str]:
    markdown = plan_path.read_text(encoding="utf-8").replace("\x00", "�")
    _, body, first = split_frontmatter(markdown)
    blocks = parse_blocks(body, first)
    lines = markdown.split("\n")
    constraints = ""
    for i, b in enumerate(blocks):
        if b.kind == "heading" and b.text.strip().lower() == "global constraints":
            heads = _card_heads(blocks)
            end = next(
                (
                    n.line
                    for n in blocks[i + 1:]
                    if n.kind == "heading" and (n.level <= b.level or n.line in heads)
                ),
                len(lines) + 1,
            )
            constraints = "\n".join(lines[b.line:end - 1]).strip("\n")
            break
    ids = list(_card_heads(blocks).values())
    prompts: dict[str, str] = {}
    with tempfile.TemporaryDirectory() as tmp:
        for tid in dict.fromkeys(ids):
            out = pathlib.Path(tmp) / "brief.md"
            run = subprocess.run(
                ["bash", str(TASK_BRIEF), str(plan_path), tid, str(out)],
                capture_output=True, text=True,
            )
            if run.returncode != 0:
                raise ValueError(f"task-brief failed for task {tid}: {run.stderr.strip()}")
            for line in run.stderr.splitlines():
                if line.startswith("task-brief: warning:"):
                    print(f"plan_html: task {tid}: {line}", file=sys.stderr)
            prompts[tid] = (
                PREAMBLE + "\n\n## Global Constraints\n\n" + constraints + "\n\n"
                + out.read_text(encoding="utf-8")
            )
    return prompts


def _flow(steps: list) -> str:
    boxes = []
    for step in steps:
        if not isinstance(step, dict) or not isinstance(step.get("en"), str):
            raise ValueError("extras flow entries need an 'en' label")
        en = render_inline(step["en"])
        if _ctx.lang:
            other = step.get(_ctx.lang)
            en = f'<span data-lang="en">{en}</span>' + _wrap(
                en, render_inline(other) if isinstance(other, str) else None
            )
        boxes.append(f'<div class="flow-item"><div class="flow-step">{en}</div></div>')
    return f'<div class="flow">{"".join(boxes)}</div>' if boxes else ""


def _toggle() -> str:
    lang = html.escape(_ctx.lang)
    return (
        '<div class="lang-toggle"><button type="button" data-set-lang="en" lang="en">en</button>'
        f'<button type="button" data-set-lang="{lang}" lang="{lang}">{lang}</button></div>'
    )


def render_page(
    markdown: str,
    prompts: dict[str, str] | None = None,
    extras: dict | None = None,
) -> str:
    global _ctx
    extras = {} if extras is None else extras
    if not isinstance(extras, dict):
        raise ValueError("extras must be a JSON object")
    lang = extras.get("lang") or ""
    if lang and (
        not isinstance(lang, str) or not LANG_CODE.match(lang) or lang.lower() == "en"
    ):
        raise ValueError(f"extras lang {lang!r} is not a non-English language code")
    translations = extras.get("translations", {})
    if not isinstance(translations, dict) or not all(
        isinstance(v, str) for v in translations.values()
    ):
        raise ValueError("extras translations must be an object of strings")
    _ctx = _Prose(lang, translations)
    flow = extras.get("flow") or []
    if not isinstance(flow, list):
        raise ValueError("extras flow must be a list")
    _, body, first = split_frontmatter(markdown)
    blocks = parse_blocks(body, first)
    title = next((b.text for b in blocks if b.kind == "heading" and b.level == 1), "Plan")
    title_text = html.escape(_plain(title), quote=False)
    h1 = next((i for i, b in enumerate(blocks) if b.kind == "heading" and b.level == 1), None)
    first_h2 = next(
        (i for i, b in enumerate(blocks) if b.kind == "heading" and b.level == 2), len(blocks)
    )
    if h1 is not None and h1 > first_h2:
        h1 = None
    start = 0 if h1 is None else h1 + 1
    intro = blocks[start:first_h2]
    used: set[str] = set()
    main, toc = _body(blocks[first_h2:], used, prompts or {})
    head = _blocks(blocks[:h1]) + f"<h1>{_prose(title)}</h1>" if h1 is not None else ""
    goal = next((i for i, b in enumerate(intro) if b.text.lstrip().startswith("**Goal")), None)
    cut = len(intro) if goal is None else goal + 1
    intro_html = _blocks(intro[:cut]) + _flow(flow) + _blocks(intro[cut:])
    lang_css = ""
    html_attr = ""
    toggle = ""
    if lang:
        lang_css = f'html[data-lang="{lang}"] span[data-lang="{lang}"]{{display:inline}}'
        html_attr = ' data-lang="en"'
        toggle = _toggle()
    css = (ASSETS / "page.css").read_text(encoding="utf-8")
    js = (ASSETS / "page.js").read_text(encoding="utf-8")
    return (
        f'<!doctype html>\n<html lang="en"{html_attr}><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{title_text}</title><style>{css}{lang_css}</style></head><body><main>"
        f"{toggle}{head}{intro_html}{_toc(toc)}{HOW_TO_RUN}{main}"
        f"</main><script>{js}</script></body></html>\n"
    ).replace("\x00", "\ufffd")


def prose_units(markdown: str) -> list[tuple[str, str]]:
    render_page(markdown)
    return list(dict.fromkeys(_ctx.units))


def main(argv: list[str]) -> int:
    plan = out = extras_path = None
    list_prose = False
    args = list(argv)
    while args:
        arg = args.pop(0)
        if arg == "--list-prose":
            list_prose = True
        elif arg in ("-o", "--extras") and args:
            if arg == "-o":
                out = pathlib.Path(args.pop(0))
            else:
                extras_path = pathlib.Path(args.pop(0))
        elif plan is None and not arg.startswith("-"):
            plan = pathlib.Path(arg)
        else:
            print("usage: plan_html.py PLAN.md [-o OUT.html] [--extras EXTRAS.json] [--list-prose]", file=sys.stderr)
            return 2
    if plan is None:
        print("usage: plan_html.py PLAN.md [-o OUT.html] [--extras EXTRAS.json] [--list-prose]", file=sys.stderr)
        return 2
    if list_prose:
        try:
            units = prose_units(plan.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"plan_html: {exc}", file=sys.stderr)
            return 2
        print(json.dumps([{"hash": h, "text": t} for h, t in units], ensure_ascii=False, indent=1))
        return 0
    out = out or plan.with_suffix(".html")
    if extras_path is None:
        default = plan.with_name(plan.stem + ".extras.json")
        extras_path = default if default.exists() else None
    can_prompt = TASK_BRIEF.is_file() and shutil.which("bash") is not None
    if not can_prompt:
        print("plan_html: task-brief or bash not found; rendering without copy-prompt buttons",
              file=sys.stderr)
    try:
        extras = json.loads(extras_path.read_text(encoding="utf-8")) if extras_path else None
        markdown = plan.read_text(encoding="utf-8")
        page = render_page(markdown, prompts=task_prompts(plan) if can_prompt else None, extras=extras)
    except (OSError, ValueError) as exc:
        print(f"plan_html: {exc}", file=sys.stderr)
        return 2
    for tid, line, opened in hidden_tasks(markdown):
        print(
            f"plan_html: warning: the Task {tid} heading at line {line} of {plan} is inside the code "
            f"fence opened at line {opened}, so the page shows no task for it; close that fence "
            "before the heading unless the heading is sample text",
            file=sys.stderr,
        )
    out.write_text(page, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
