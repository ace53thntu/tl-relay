#!/usr/bin/env python3
import os
import pathlib
import re
import subprocess
from typing import Mapping, Sequence

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent

SECRET_PATTERNS = ("**/.env", "**/.env.*", "**/*.pem", "**/*.key", "**/.npmrc",
                   ".env", ".env.*", "*.pem", "*.key", ".npmrc")
DENIED_BASH = ("curl *", "wget *", "ssh *", "scp *", "nc *", "git push*", "gh *", "env*", "printenv*",
               "cat *.env*", "source *.env*")
GLOB_CHARS = "*?[]{}"
ENV_KEEP = ("PATH", "HOME", "TMPDIR")
ENV_FLAGS = {
    "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
    "OPENCODE_DISABLE_FREE_MODELS": "1",
    "OPENCODE_DISABLE_CLAUDE_CODE": "1",
    "OPENCODE_DISABLE_AUTOUPDATE": "1",
    "OPENCODE_DISABLE_MODELS_FETCH": "1",
}


def parse_model(spec: str) -> tuple[str, str, str]:
    if spec.count("#") != 1 or any(ch.isspace() for ch in spec):
        raise ValueError(f"model must look like provider/model#variant, got {spec!r}")
    head, hash_sep, variant = spec.partition("#")
    provider, slash_sep, model = head.partition("/")
    if not (hash_sep and slash_sep and provider and model and variant):
        raise ValueError(f"model must look like provider/model#variant, got {spec!r}")
    return provider, model, variant


def _forms(path: pathlib.Path) -> list[str]:
    return list(dict.fromkeys((os.path.abspath(path), os.path.realpath(path))))


def _check_path(path: pathlib.Path) -> None:
    if not path.is_absolute():
        raise ValueError(f"path must be absolute, got {str(path)!r}")
    for text in (str(path), *_forms(path)):
        if any(ch in text for ch in GLOB_CHARS):
            raise ValueError(f"path must be free of {GLOB_CHARS!r}, got {text!r}")


def build_config(spec: str, brief: pathlib.Path, report: pathlib.Path) -> dict:
    """Inside the brief/report directory, only the brief (read) and the report (read, edit) are reachable."""
    provider, model, _ = parse_model(spec)
    _check_path(brief)
    _check_path(report)
    dir_forms = list(dict.fromkeys(f for p in (brief, report) for f in _forms(p.parent)))
    secrets = {pattern: "deny" for pattern in SECRET_PATTERNS}
    run_dir_denies = {f"{form}/*": "deny" for form in dir_forms}

    def only(*allowed: pathlib.Path) -> dict:
        return {**secrets, **run_dir_denies, **{form: "allow" for p in allowed for form in _forms(p)}}

    return {
        "$schema": "https://opencode.ai/config.json",
        "model": spec,
        "small_model": f"{provider}/{model}",
        "enabled_providers": [provider],
        "share": "disabled",
        "websearch": False,
        "shell": "/bin/bash",
        "permission": {
            "read": only(brief, report),
            "edit": only(report),
            "glob": dict(secrets),
            "grep": dict(secrets),
            "webfetch": "deny",
            "task": "deny",
            "skill": "deny",
            "question": "deny",
            "external_directory": {"*": "deny", **{f"{form}/*": "allow" for form in dir_forms}},
            "bash": {"*": "allow", **{cmd: "deny" for cmd in DENIED_BASH}},
        },
    }


def build_env(base: Mapping[str, str], config_dir: pathlib.Path) -> dict[str, str]:
    env = {key: base[key] for key in ENV_KEEP if key in base}
    env["OPENCODE_CONFIG_DIR"] = str(config_dir)
    env.update(ENV_FLAGS)
    return env


def repo_name(worktree: pathlib.Path) -> str:
    result = subprocess.run(["git", "-C", str(worktree), "remote", "get-url", "origin"],
                            capture_output=True, text=True)
    url = result.stdout.strip()
    if result.returncode != 0 or not url:
        raise ValueError(f"no origin remote in {worktree}")
    name = re.split(r"[/:]", url.rstrip("/"))[-1].removesuffix(".git")
    if not name:
        raise ValueError(f"cannot read a repo name from {url!r}")
    return name


def repo_allowed(name: str, allowed: Sequence[str], affects: Sequence[str]) -> bool:
    return name in allowed and name in affects
