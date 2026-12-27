"""Find the Git commands in a shell command and the folder of each."""
from typing import Dict, NamedTuple, Optional, Tuple


class GitCall(NamedTuple):
    cwd: Optional[str]
    options: Tuple[str, ...]
    env: Dict[str, str]
    args: Tuple[str, ...]


def unknown(text):
    return None


def git_calls(command, cwd, environ):
    return []
