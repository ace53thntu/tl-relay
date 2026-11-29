#!/usr/bin/env python3
import os
import pathlib
from typing import Mapping

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent

SECRET_PATTERNS = ("**/.env", "**/.env.*", "**/*.pem", "**/*.key", "**/.npmrc",
                   ".env", ".env.*", "*.pem", "*.key", ".npmrc")
DENIED_BASH = ("curl *", "wget *", "ssh *", "scp *", "nc *", "git push*", "gh *", "env*", "printenv*",
               "cat *.env*", "source *.env*")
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


def build_config(spec: str, brief: pathlib.Path, report: pathlib.Path) -> dict:
    provider, model, _ = parse_model(spec)
    secrets = {pattern: "deny" for pattern in SECRET_PATTERNS}
    return {
        "$schema": "https://opencode.ai/config.json",
        "model": spec,
        "small_model": f"{provider}/{model}",
        "enabled_providers": [provider],
        "share": "disabled",
        "websearch": False,
        "shell": "/bin/bash",
        "permission": {
            "read": dict(secrets),
            "edit": dict(secrets),
            "glob": dict(secrets),
            "grep": dict(secrets),
            "webfetch": "deny",
            "task": "deny",
            "skill": "deny",
            "question": "deny",
            "external_directory": {"*": "deny", **{f"{os.path.realpath(d)}/*": "allow" for d in (brief.parent, report.parent)}},
            "bash": {"*": "allow", **{cmd: "deny" for cmd in DENIED_BASH}},
        },
    }


def build_env(base: Mapping[str, str], config_dir: pathlib.Path) -> dict[str, str]:
    env = {key: base[key] for key in ENV_KEEP if key in base}
    env["OPENCODE_CONFIG_DIR"] = str(config_dir)
    env.update(ENV_FLAGS)
    return env
