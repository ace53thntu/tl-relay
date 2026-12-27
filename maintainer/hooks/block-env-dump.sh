#!/bin/sh
# PreToolUse/Bash guard — chặn lệnh đổ toàn bộ môi trường hoặc in thẳng biến
# chứa credential.
#
# Viết sau một lần rò thật (2026-08-01): lệnh
#     cd apps/mobile && export $(grep -v '^#' .env | xargs) && eas build ...
# chạy ở thư mục không có .env, nên phần thay thế rỗng và `export` còn lại trần,
# mà `export` không tham số thì in MỌI biến môi trường ra stdout — toàn bộ token
# của máy rơi vào transcript.
#
# Deny rule tĩnh không bắt được ca đó: chuỗi lệnh lúc kiểm tra vẫn còn
# `export $(...)`, chỉ tới lúc shell chạy nó mới sập thành `export`. Vì vậy phải
# chặn ở mức mẫu lệnh, không phải mức chuỗi khớp chính xác.
set -u

payload=$(cat)
cmd=$(printf '%s' "$payload" | jq -r '.tool_input.command // ""' 2>/dev/null) || exit 0

[ -n "$cmd" ] || exit 0

deny() {
  # permissionDecision "deny" khiến Claude Code bỏ hẳn lệnh và đưa lý do lại cho model.
  printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"%s"}}\n' "$1"
  exit 0
}

# 1. Dump môi trường dạng không tham số.
#    `export FOO=bar`, `set -e`, `env FOO=x cmd`, `printenv PATH` vẫn chạy được —
#    chỉ dạng trần (không đối số) mới khớp.
if printf '%s\n' "$cmd" | grep -qE '(^|[;&|]|&&|\|\|)[[:space:]]*(export|printenv|env|set)[[:space:]]*($|[;&|])'; then
  deny "Lenh nay in TOAN BO bien moi truong (env/printenv/export/set khong tham so), gom ca token. Neu can mot bien cu the thi goi ten no."
fi

# 2. Command substitution nap vao export — sap thanh `export` tran khi phan
#    thay the rong. Day dung la ca da gay ro.
if printf '%s\n' "$cmd" | grep -qE 'export[[:space:]]+\$\('; then
  deny "export \$(...) se in ca moi truong khi phan thay the rong. Dung: set -a && . ./.env && set +a"
fi

# 3. In thang bien credential da biet tren may nay.
if printf '%s\n' "$cmd" | grep -qE '\$\{?(GH_TOKEN|GITHUB_OAUTH_PERSONAL_TOKEN|ABC_GITHUB_READ_PACKAGES_TOKEN|ABC_GITHUB_WRITE_PACKAGES_TOKEN|NPM_TOKEN|NPM_AUTH_TOKEN|DIGITALOCEAN_TOKEN|GEMINI_API_KEY|DEEPSEEK_AUTH_TOKEN|KIMI_ANTHROPIC_AUTH_TOKEN|Z_AI_AUTH_TOKEN)\b'; then
  deny "Lenh tham chieu thang mot bien credential. Cong cu tu doc bien tu moi truong — dung noi gia tri vao chuoi lenh."
fi

# 4. Doc nguyen file chua credential qua Bash. Deny rule `Read(...)` chi phu
#    cong cu Read; qua Bash thi cat/head/less/awk/python deu doc duoc, nen chan
#    o day theo TEN FILE thay vi theo ten lenh.
#    `grep KEY .zshrc` van cho qua — no loc mot dong cu the, khac voi do ca file.
home_re=$(printf '%s' "${HOME:-/nonexistent}" | sed 's|/*$||' | sed 's/[][\\.^$*+?(){}|\/]/\\&/g')
[ -n "$home_re" ] || home_re='/'
if printf '%s\n' "$cmd" | grep -qE '(cat|head|tail|less|more|bat|nl|od|xxd|strings|awk|sed|python3?|node|ruby|perl)[^;&|]*(~|\$HOME|\$\{HOME\}|'"$home_re"')/\.(zshrc|zshenv|zprofile|bashrc|bash_profile|profile|netrc|npmrc)([^A-Za-z0-9_.-]|$)'; then
  deny "File do chua credential cua may. Can biet mot muc cu the thi grep dung dong do, dung do ca file."
fi

group='\([^()]*\)'
group="\\(([^()]|$group)*\\)"
group="\\(([^()]|$group)*\\)"
name='[A-Za-z_][A-Za-z0-9_]*'
value="(\\\$$group|[^[:space:];&|()])*"
at="(^|[;&|]|(^|[[:space:];&|])[({!])[[:space:]]*($name=${value}[[:space:]]+)*"
end='([[:space:];&|>)]|$)'
in_password="security[[:space:]]+find-(generic|internet)-password[[:space:]](([^;&|()]|$group)*[[:space:]])?-[a-z]*[wg]"
without_assigned_token=$(printf '%s\n' "$cmd" | sed -E "s/\\\$\\(($name=${value}[[:space:]]+)*$name=\\\$$group/\$(/g")
if printf '%s\n' "$cmd" | grep -qE "${at}([^[:space:];&|()]*/)?gh[[:space:]]+auth[[:space:]]+((token|git-credential)${end}|status[[:space:]]([^;&|]*[[:space:]])?(-[a-z]*t|--show-token(=[a-z]+)?)${end})" ||
   printf '%s\n' "$without_assigned_token" | grep -qE "${at}(echo|printf)[[:space:]]([^;&|]|$group)*\\\$\\([^;&|]*(gh[[:space:]]+auth[[:space:]]+token|${in_password})" ||
   printf '%s\n' "$cmd" | grep -qE "${at}(/usr/bin/)?(${in_password}[a-z]*|security[[:space:]]+dump-keychain[[:space:]]([^;&|]*[[:space:]])?-[a-z]*d[a-z]*)${end}"; then
  deny 'Lenh nay in token hoac mat khau keychain ra output. Dung: GH_TOKEN=$(gh auth token -u <account>) <lenh>. Script can gh thi dat GH_CONFIG_DIR=<thu muc trong> dung truoc GH_TOKEN. Kiem tra dang nhap: gh auth status.'
fi

exit 0
