#!/usr/bin/env bash
#  vim:ts=4:sts=4:sw=4:et
#
#  Author: Hari Sekhon
#  Date: 2024-01-31 02:19:25 +0000 (Wed, 31 Jan 2024)
#
#  https://github.com/HariSekhon/Kubernetes-configs
#
#  License: see accompanying Hari Sekhon LICENSE file
#
#  If you're using my code you're welcome to connect with me on LinkedIn and optionally send me feedback to help steer this or other code I publish
#
#  https://www.linkedin.com/in/HariSekhon
#

# Scans the Jenkins 'installPlugins' list in a values.yaml and reports the latest
# available version for every plugin, including plugins that are NOT pinned to a
# version (the common case - see the XXX note above the plugin list in values.yaml).
#
#   - active plugins      ( "- name" )   are reported and, with --write, get ":version" appended/updated
#   - disabled plugins    ( "#- name" )  are reported for information only and never modified
#
# By default this runs as a DRY RUN (report only). Pass --write / -w to edit the file in place.
#
# Latest versions are looked up from:
#   1. jenkins_plugins_latest_versions.sh  if it is in your $PATH
#      (from https://github.com/HariSekhon/DevOps-Bash-tools)
#   2. otherwise the public Jenkins plugin site API via curl (no extra tooling required)
# If neither network nor lookup tool is available the scan still runs and reports 'unknown'.
#
# Works on both Linux and macOS (no GNU coreutils / gsed required).

set -euo pipefail
[ -n "${DEBUG:-}" ] && set -x
srcdir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

usage(){
    cat >&2 <<EOF
Scan / update Jenkins plugin versions in a Helm values.yaml

usage: ${0##*/} [options] [values.yaml]

    -w, --write       write the latest versions back into the file (append/update ':version' on active plugins)
    -n, --dry-run     report only, do not modify the file (default)
    -h, --help        show this help

If no file is given, uses ./values.yaml if present, otherwise the values.yaml next to this script.
EOF
}

write=0
values_yaml_file=""

while [ $# -gt 0 ]; do
    case "$1" in
        -w|--write)     write=1 ;;
        -n|--dry-run)   write=0 ;;
        -h|--help)      usage; exit 0 ;;
        --)             shift; [ $# -gt 0 ] && values_yaml_file="$1"; break ;;
        -*)             echo "unknown option: $1" >&2; usage; exit 3 ;;
        *)
            if [ -n "$values_yaml_file" ]; then
                echo "too many arguments" >&2
                usage
                exit 3
            fi
            values_yaml_file="$1"
            ;;
    esac
    shift
done

if [ -z "$values_yaml_file" ]; then
    if [ -f "$PWD/values.yaml" ]; then
        values_yaml_file="$PWD/values.yaml"
    else
        values_yaml_file="$srcdir/values.yaml"
    fi
fi

if ! [ -f "$values_yaml_file" ]; then
    echo "File not found: $values_yaml_file" >&2
    exit 1
fi

tmpdir="$(mktemp -d)"
trap 'rm -rf "$tmpdir"' EXIT
names_file="$tmpdir/names"
latest_file="$tmpdir/latest"
out_file="$tmpdir/out"
: > "$names_file"
: > "$latest_file"

# Classify a single line of the file.
# Sets globals: CL_KIND (start|plugin|skip|other), CL_INDENT, CL_INDENT_STR,
#               CL_HASH, CL_NAME, CL_VER, CL_TAIL
classify_line(){
    local line="$1" lead rest
    lead="${line%%[![:space:]]*}"
    CL_INDENT_STR="$lead"
    CL_INDENT="${#lead}"
    CL_HASH=""
    CL_NAME=""
    CL_VER=""
    CL_TAIL=""
    if [[ "$line" =~ ^[[:space:]]*installPlugins:[[:space:]]*(#.*)?$ ]]; then
        CL_KIND="start"
        return 0
    fi
    if [[ "$line" =~ ^[[:space:]]*(#?)-[[:space:]]+([A-Za-z0-9_-]+)(.*)$ ]]; then
        CL_KIND="plugin"
        CL_HASH="${BASH_REMATCH[1]}"
        CL_NAME="${BASH_REMATCH[2]}"
        rest="${BASH_REMATCH[3]}"
        if [[ "$rest" =~ ^:([A-Za-z0-9][A-Za-z0-9._-]*)(.*)$ ]]; then
            CL_VER="${BASH_REMATCH[1]}"
            CL_TAIL="${BASH_REMATCH[2]}"
        else
            CL_TAIL="$rest"
        fi
        return 0
    fi
    if [[ "$line" =~ ^[[:space:]]*$ ]] || [[ "$line" =~ ^[[:space:]]*# ]]; then
        CL_KIND="skip"
        return 0
    fi
    CL_KIND="other"
    return 0
}

# Look up the latest version of a single plugin from the public Jenkins plugin API.
# Prints the version to stdout, or nothing if it cannot be determined. Never fails.
get_latest_one(){
    local name="$1" json ver=""
    command -v curl >/dev/null 2>&1 || return 0
    json="$(curl -fsS --max-time 15 "https://plugins.jenkins.io/api/plugin/${name}" 2>/dev/null)" || json=""
    [ -n "$json" ] || return 0
    if command -v jq >/dev/null 2>&1; then
        ver="$(printf '%s' "$json" | jq -r '.version // empty' 2>/dev/null)" || ver=""
    else
        ver="$(printf '%s' "$json" | grep -Eo '"version"[[:space:]]*:[[:space:]]*"[^"]+"' | head -1 | sed -E 's/.*"([^"]+)"[[:space:]]*$/\1/')" || ver=""
    fi
    [ -n "$ver" ] && printf '%s\n' "$ver"
    return 0
}

# ============================================================================
# Pass 1: collect the names of every plugin in the installPlugins block
echo "* Scanning plugins in '$values_yaml_file'"

in_block=0
block_indent=0
while IFS= read -r line || [ -n "$line" ]; do
    classify_line "$line"
    if [ "$in_block" -eq 0 ]; then
        if [ "$CL_KIND" = "start" ]; then
            in_block=1
            block_indent="$CL_INDENT"
        fi
        continue
    fi
    case "$CL_KIND" in
        plugin) printf '%s\n' "$CL_NAME" >> "$names_file" ;;
        skip)   ;;
        start)  block_indent="$CL_INDENT" ;;
        other)  if [ "$CL_INDENT" -le "$block_indent" ]; then in_block=0; fi ;;
    esac
done < "$values_yaml_file"

if ! [ -s "$names_file" ]; then
    echo "No plugins found under an 'installPlugins:' list in '$values_yaml_file'" >&2
    exit 1
fi

sort -u "$names_file" -o "$names_file"

# ============================================================================
# Build the name:version lookup table
if command -v jenkins_plugins_latest_versions.sh >/dev/null 2>&1; then
    # jenkins_plugins_latest_versions.sh is in https://github.com/HariSekhon/DevOps-Bash-tools
    # which should be cloned and put in $PATH. It prints 'name:version' lines.
    xargs jenkins_plugins_latest_versions.sh < "$names_file" > "$latest_file" 2>/dev/null || true
elif command -v curl >/dev/null 2>&1; then
    while IFS= read -r name; do
        [ -n "$name" ] || continue
        ver="$(get_latest_one "$name")"
        if [ -n "$ver" ]; then
            printf '%s:%s\n' "$name" "$ver" >> "$latest_file"
        fi
    done < "$names_file"
else
    echo "WARNING: neither jenkins_plugins_latest_versions.sh nor curl found - cannot look up latest versions" >&2
fi

# ============================================================================
# Pass 2: report (and optionally rewrite the file)
scanned=0
active_count=0
disabled_count=0
change_count=0

lookup_latest(){
    local name="$1" v
    v="$(grep -m1 -E "^${name}:" "$latest_file" 2>/dev/null | cut -d: -f2-)" || v=""
    [ -n "$v" ] && printf '%s' "$v"
    return 0
}

echo
in_block=0
block_indent=0
while IFS= read -r line || [ -n "$line" ]; do
    classify_line "$line"
    out_line="$line"

    if [ "$in_block" -eq 0 ]; then
        if [ "$CL_KIND" = "start" ]; then
            in_block=1
            block_indent="$CL_INDENT"
        fi
        [ "$write" -eq 1 ] && printf '%s\n' "$out_line" >> "$out_file"
        continue
    fi

    case "$CL_KIND" in
        plugin)
            scanned=$((scanned + 1))
            latest="$(lookup_latest "$CL_NAME")"
            [ -n "$latest" ] || latest="unknown"
            curlabel="$CL_VER"
            [ -n "$curlabel" ] || curlabel="none"

            if [ -n "$CL_HASH" ]; then
                # disabled / commented-out plugin: report only, never modify
                disabled_count=$((disabled_count + 1))
                printf '  %-10s %-45s current=%-14s latest=%-14s %s\n' \
                    "[disabled]" "$CL_NAME" "$curlabel" "$latest" "(commented out - not modified)"
            else
                active_count=$((active_count + 1))
                if [ "$latest" != "unknown" ] && [ "$CL_VER" != "$latest" ]; then
                    change_count=$((change_count + 1))
                    if [ "$write" -eq 1 ]; then
                        action="-> set :$latest"
                        out_line="${CL_INDENT_STR}- ${CL_NAME}:${latest}${CL_TAIL}"
                    else
                        action="(dry-run: would set :$latest)"
                    fi
                    printf '  %-10s %-45s current=%-14s latest=%-14s %s\n' \
                        "[active]" "$CL_NAME" "$curlabel" "$latest" "$action"
                else
                    printf '  %-10s %-45s current=%-14s latest=%-14s %s\n' \
                        "[active]" "$CL_NAME" "$curlabel" "$latest" "(up to date)"
                fi
            fi
            ;;
        skip)
            ;;
        start)
            block_indent="$CL_INDENT"
            ;;
        other)
            if [ "$CL_INDENT" -le "$block_indent" ]; then
                in_block=0
            fi
            ;;
    esac

    [ "$write" -eq 1 ] && printf '%s\n' "$out_line" >> "$out_file"
done < "$values_yaml_file"

echo
echo "* Scanned $scanned plugins: $active_count active, $disabled_count disabled (commented out)"

if [ "$write" -eq 1 ]; then
    if [ "$change_count" -gt 0 ]; then
        cat "$out_file" > "$values_yaml_file"
        echo "* Updated $change_count active plugin version(s) in '$values_yaml_file'"
    else
        echo "* No changes needed"
    fi
else
    if [ "$change_count" -gt 0 ]; then
        echo "* $change_count active plugin(s) could be pinned/updated - re-run with --write to apply"
    else
        echo "* Nothing to update"
    fi
fi
