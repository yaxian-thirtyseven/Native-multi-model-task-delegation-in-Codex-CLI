#!/usr/bin/env bash
# Keep the hook bounded even on a slow Windows mount.
if [[ ${1:-} != --scan ]] && command -v timeout >/dev/null; then
    timeout -k 0.2s 2.5s bash "$0" --scan 2>/dev/null || :
    exit 0
fi
exec 2>/dev/null
umask 077
cache=${CODEX_HOME:-"$HOME/.codex"}/cache
tmp=
if mkdir -p "$cache" && tmp=$(mktemp "$cache/.tools.XXXXXXXX"); then
    trap 'rm -f -- "$tmp"' EXIT
    exec 3>"$tmp"
else
    exec 3>/dev/null
fi
printf '%(%FT%T%z)T\n' -1 >&3
scan_group() {
    local group=$1 tool path
    local -a found=()
    shift
    for tool in "$@"; do
        path=$(command -v "$tool") || continue
        [[ $tool == sg && $path == /usr/bin/sg && ! -L $path ]] && continue
        printf '%s\t%s\t%q\n' "$group" "$tool" "$path" >&3
        found+=("$tool")
    done
    printf '%s: %s\n' "$group" "${found[*]:-未检出}"
}
printf '可复用本地工具（仅检查 PATH）\n'
scan_group WSL/搜索 rg fd jq yq ast-grep sg ctags
scan_group WSL/构建 git python3 pytest node npm pnpm go cargo rustc gcc clang make cmake dotnet
scan_group WSL/检查 ruff mypy pyright flake8 eslint prettier tsc shellcheck golangci-lint clippy cargo-clippy rustfmt semgrep trivy bandit
scan_group WSL/诊断 gdb lldb strace curl http bwrap docker
scan_group Windows {powershell,pwsh,cmd,git,node,python,py,dotnet,code,devenv,msbuild,docker,wsl,rg,jq}.exe
[[ -n $tmp ]] && mv -fT "$tmp" "$cache/local-tools.txt"
exit 0
