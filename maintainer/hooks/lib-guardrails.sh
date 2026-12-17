# Sourced, never executed. No `set -e`: callers decide what a problem means.
# `sdlc.py install` writes $TL_RELAY_HOME/env.sh. A variable already set in the
# environment wins, even when empty. env.sh is read once, in a subshell.
# TL_RELAY_USER_SETTINGS is colon-separated, one entry per Claude Code config directory.
# TL_RELAY_GUARD_SETTINGS is colon-separated too. Both guard variables may be unset.
_lg_vars="ROOT USER_FRAGMENT FRAGMENT USER_SETTINGS SETTINGS"
_lg_opt="GUARD_FRAGMENT GUARD_SETTINGS"
readonly _lg_vars _lg_opt
_lg_env=
_lg_env_failed=
for _lg_v in $_lg_vars $_lg_opt; do eval "_lg_n_$_lg_v="; done
if [ -n "${TL_RELAY_HOME:-}" ] && [ -f "$TL_RELAY_HOME/env.sh" ]; then
  _lg_env=$(. "$TL_RELAY_HOME/env.sh" >/dev/null 2>&1 || exit 1
    trap - EXIT
    unset IFS
    unset -f printf
    _lg_quote() {
      _lq_s=$1 _lq_r=
      while :; do
        case $_lq_s in
          (*\'*) _lq_r="$_lq_r${_lq_s%%\'*}'\\''"; _lq_s=${_lq_s#*\'} ;;
          (*) break ;;
        esac
      done
      printf "'%s%s'" "$_lq_r" "$_lq_s"
    }
    for _lg_v in $_lg_vars $_lg_opt; do
      eval "printf '_lg_n_%s=%s\\n' \$_lg_v \"\$(_lg_quote \"\${TL_RELAY_$_lg_v:-}\")\""
    done) || { _lg_env= _lg_env_failed=$TL_RELAY_HOME/env.sh; }
  eval "$_lg_env"
fi
for _lg_v in $_lg_vars $_lg_opt; do
  eval "[ \"\${TL_RELAY_$_lg_v+x}\" = x ]" && continue
  eval "TL_RELAY_$_lg_v=\$_lg_n_$_lg_v"
done
: "${TL_RELAY_COMPARE:=$(dirname "$0")/compare.jq}"

# fragment, live-settings -> problem lines on stdout. 0 clean, 1 otherwise.
_compare_pair() {
  _cp_raw=$(jq -n --slurpfile f "$1" --slurpfile l "$2" -r -f "$TL_RELAY_COMPARE" 2>/dev/null) || {
    printf 'cannot compare %s against %s\n' "$1" "$2"
    return 1
  }

  _cp_found=$(printf '%s\n' "$_cp_raw" | while IFS="$(printf '\t')" read -r _kind _rest; do
    case "$_kind" in
      (EMPTY)    printf 'fragment %s lists no hooks\n' "$1" ;;
      (MISSING)  printf 'not registered in %s: %s\n' "$2" "$_rest" ;;
      (SCRIPT)   [ -f "$_rest" ] || printf 'script missing: %s\n' "$_rest" ;;
      (NOSCRIPT) printf 'no quoted script path in %s: %s\n' "$1" "$_rest" ;;
    esac
  done)

  [ -z "$_cp_found" ] && return 0
  printf '%s\n' "$_cp_found"
  return 1
}

# guarded settings file -> problem lines on stdout. Names the file, never a value in it.
_check_shell_prefix() {
  _sp_v=$(jq -r '(.env // {}) | if type == "object" then (.CLAUDE_CODE_SHELL_PREFIX // "") else "" end | if type == "string" then . else "" end' "$1" 2>/dev/null) || return 0
  case "$_sp_v" in
    ("") printf 'env.CLAUDE_CODE_SHELL_PREFIX is not set in %s\n' "$1"; return 1 ;;
  esac
  case "${_sp_v##*/}" in
    (secret-guard-shell.py) ;;
    (*) printf 'env.CLAUDE_CODE_SHELL_PREFIX in %s is not the secret guard shell\n' "$1"; return 1 ;;
  esac
  [ -f "$_sp_v" ] || { printf 'env.CLAUDE_CODE_SHELL_PREFIX in %s names a script that does not exist\n' "$1"; return 1; }
  return 0
}

# project dir -> problem lines on stdout. 0 clean, 1 otherwise.
guardrail_problems() {
  _gp_cwd=${1:-}
  _gp_rc=0
  _gp_n=0

  _gp_unset=
  for _gp_v in $_lg_vars; do
    eval "[ -z \"\${TL_RELAY_$_gp_v:-}\" ]" && _gp_unset="$_gp_unset $_gp_v"
  done
  if [ -n "$_gp_unset" ]; then
    if [ -n "$_lg_env_failed" ]; then
      printf '%s failed to load; fix it or run sdlc.py install\n' "$_lg_env_failed"
    else
      for _gp_v in $_gp_unset; do printf 'TL_RELAY_%s is unset; run sdlc.py install\n' "$_gp_v"; done
    fi
    return 1
  fi

  # The hook cannot tell which config directory its session loaded, so every
  # listed user settings file must carry the whole user fragment.
  _gp_ifs=$IFS
  IFS=:
  for _gp_f in $TL_RELAY_USER_SETTINGS; do
    IFS=$_gp_ifs
    _gp_n=$((_gp_n+1))
    _compare_pair "$TL_RELAY_USER_FRAGMENT" "$_gp_f" || _gp_rc=1
  done
  IFS=$_gp_ifs
  [ "$_gp_n" -gt 0 ] || { printf 'no user settings file to compare\n'; _gp_rc=1; }

  if [ -n "$TL_RELAY_GUARD_SETTINGS" ]; then
    if [ -z "$TL_RELAY_GUARD_FRAGMENT" ]; then
      printf 'TL_RELAY_GUARD_FRAGMENT is unset; run sdlc.py install\n'
      _gp_rc=1
    elif [ ! -r "$TL_RELAY_GUARD_FRAGMENT" ] || [ ! -f "$TL_RELAY_GUARD_FRAGMENT" ]; then
      printf 'guard fragment %s is missing or unreadable; run sdlc.py install\n' "$TL_RELAY_GUARD_FRAGMENT"
      _gp_rc=1
    else
      IFS=:
      for _gp_f in $TL_RELAY_GUARD_SETTINGS; do
        IFS=$_gp_ifs
        _compare_pair "$TL_RELAY_GUARD_FRAGMENT" "$_gp_f" || _gp_rc=1
        _check_shell_prefix "$_gp_f" || _gp_rc=1
      done
      IFS=$_gp_ifs
    fi
  fi

  # Project hooks are only supposed to be registered at the root. Claude Code
  # reads project settings from the session's own working directory and does not
  # search upward, so requiring them in a sub-repository session would deny every
  # tool call in 65 repositories.
  if [ "$_gp_cwd" = "$TL_RELAY_ROOT" ]; then
    _compare_pair "$TL_RELAY_FRAGMENT" "$TL_RELAY_SETTINGS" || _gp_rc=1
  fi

  return $_gp_rc
}
