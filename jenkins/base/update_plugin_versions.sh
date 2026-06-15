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
#  If you're using my code you're welcome to connect with me on LinkedIn
#  and optionally send me feedback to help steer this or other code I publish
#
#  https://www.linkedin.com/in/HariSekhon
#

# Scans a Jenkins Helm chart values.yaml for plugins and reports / updates
# their versions by querying the Jenkins Update Center API.
#
# Handles plugins with or without version suffixes:
#   - ansicolor          -> reports or appends latest version
#   - ansicolor:1.0.0    -> reports or updates to latest version
#
# Distinguishes active ("- name") from commented-out ("#- name") plugins:
#   Active:    report & optionally update version
#   Commented: report only (update too when --all is given)

set -euo pipefail
[ -n "${DEBUG:-}" ] && set -x
# shellcheck disable=SC2164
srcdir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# --------------------------------------------------------------------------- #
#  Usage
# --------------------------------------------------------------------------- #
usage() {
    local exitcode="${1:-0}"
    cat <<EOF
Usage: ${0##*/} [OPTIONS] [values.yaml]

Scans Jenkins plugins in a Helm values.yaml and reports the latest version
for each one from the Jenkins Update Center.  Optionally pins or updates
version strings in-place.

Options:
  -u, --update    Write latest versions into the file (default: dry-run)
  -d, --dry-run   Only report, do not modify the file (default)
  -a, --all       Also process commented-out plugin lines (with --update)
  -h, --help      Show this help message

If values.yaml is not given, looks for ./values.yaml then \$srcdir/values.yaml.

Requirements: curl, and either jq or python3.
EOF
    exit "$exitcode"
}

# --------------------------------------------------------------------------- #
#  Argument parsing
# --------------------------------------------------------------------------- #
dry_run=true
update_commented=false
values_yaml_file=""

while [[ $# -gt 0 ]]; do
    case "$1" in
        -u|--update)   dry_run=false;          shift ;;
        -d|--dry-run)  dry_run=true;           shift ;;
        -a|--all)      update_commented=true;  shift ;;
        -h|--help)     usage 0 ;;
        -*)
            echo "Unknown option: $1" >&2
            usage 1
            ;;
        *)
            if [[ -z "$values_yaml_file" ]]; then
                values_yaml_file="$1"
            else
                echo "ERROR: unexpected argument: $1" >&2
                usage 1
            fi
            shift
            ;;
    esac
done

if [[ -z "$values_yaml_file" ]]; then
    if [[ -f "$PWD/values.yaml" ]]; then
        values_yaml_file="$PWD/values.yaml"
    else
        values_yaml_file="$srcdir/values.yaml"
    fi
fi

if ! [[ -f "$values_yaml_file" ]]; then
    echo "ERROR: file not found: $values_yaml_file" >&2
    exit 1
fi

# --------------------------------------------------------------------------- #
#  Prerequisites
# --------------------------------------------------------------------------- #
if ! command -v curl &>/dev/null; then
    echo "ERROR: 'curl' is required but not found in \$PATH" >&2
    exit 1
fi

json_parser=""
if command -v jq &>/dev/null; then
    json_parser="jq"
elif command -v python3 &>/dev/null; then
    json_parser="python3"
else
    echo "ERROR: 'jq' or 'python3' is required but neither was found in \$PATH" >&2
    exit 1
fi

# --------------------------------------------------------------------------- #
#  Temp files
# --------------------------------------------------------------------------- #
json_tmpfile="$(mktemp)"
versions_tmpfile="$(mktemp)"
# shellcheck disable=SC2317
cleanup() { rm -f "$json_tmpfile" "$versions_tmpfile"; }
trap cleanup EXIT

# --------------------------------------------------------------------------- #
#  Fetch Jenkins Update Center
# --------------------------------------------------------------------------- #
echo "Scanning plugins in: $values_yaml_file"
echo "Fetching latest versions from Jenkins Update Center (via $json_parser)..."

if ! curl -sSL --fail \
        'https://updates.jenkins.io/current/update-center.actual.json' \
        -o "$json_tmpfile"; then
    echo "ERROR: failed to fetch Jenkins Update Center data" >&2
    exit 1
fi

if ! [[ -s "$json_tmpfile" ]]; then
    echo "ERROR: Update Center response is empty" >&2
    exit 1
fi

# Build a lookup table: "plugin_name version" per line
if [[ "$json_parser" == "jq" ]]; then
    jq -r '.plugins | to_entries[] | "\(.key) \(.value.version)"' \
        < "$json_tmpfile" > "$versions_tmpfile"
else
    python3 -c "
import json, sys
data = json.load(sys.stdin)
for name, info in data.get('plugins', {}).items():
    v = info.get('version', '')
    if v:
        print(f'{name} {v}')
" < "$json_tmpfile" > "$versions_tmpfile"
fi

lookup_version() {
    local plugin_name="$1"
    awk -v p="$plugin_name" '$1 == p { print $2; exit }' "$versions_tmpfile"
}

# --------------------------------------------------------------------------- #
#  Platform-aware sed -i  (BSD on macOS vs GNU on Linux)
# --------------------------------------------------------------------------- #
sed_inplace() {
    if [[ "$(uname -s)" == "Darwin" ]]; then
        sed -i '' "$@"
    else
        sed -i "$@"
    fi
}

# --------------------------------------------------------------------------- #
#  Process plugin lines inside the installPlugins block
# --------------------------------------------------------------------------- #

# Bash regex in a variable for bash 3.2 (macOS default) compatibility.
# Groups: 1=#?, 2=plugin_name, 3=:version, 4=version
plugin_regex='^[[:space:]]*(#?)[[:space:]]*-[[:space:]]+([a-zA-Z0-9_-]+)(:([^[:space:]]+))?'

in_install_plugins=false
count_updated=0
count_uptodate=0
count_would_update=0
count_commented=0
count_notfound=0
count_total=0

echo ""
if [[ "$dry_run" == true ]]; then
    echo "=== DRY RUN - use --update to apply changes ==="
    echo ""
fi

while IFS= read -r line; do
    # ---- track the installPlugins YAML block ----
    if [[ "$line" =~ ^[[:space:]]*installPlugins:[[:space:]]*$ ]] ||
       [[ "$line" =~ ^[[:space:]]*installPlugins:$ ]]; then
        in_install_plugins=true
        continue
    fi

    if [[ "$in_install_plugins" == true ]]; then
        # A non-blank, non-comment, non-list-item key at <=3-space indent ends the block
        if [[ "$line" =~ ^[[:space:]]{1,3}[a-zA-Z] ]] &&
           ! [[ "$line" =~ ^[[:space:]]*# ]] &&
           ! [[ "$line" =~ ^[[:space:]]*- ]]; then
            in_install_plugins=false
        fi
    fi

    [[ "$in_install_plugins" == true ]] || continue

    # ---- match plugin lines ----
    [[ "$line" =~ $plugin_regex ]] || continue

    is_commented="${BASH_REMATCH[1]}"
    plugin="${BASH_REMATCH[2]}"
    current_version="${BASH_REMATCH[4]:-}"

    count_total=$((count_total + 1))

    latest_version="$(lookup_version "$plugin")"

    if [[ -z "$latest_version" ]]; then
        printf '  %-48s WARNING: not found in Update Center\n' "$plugin"
        count_notfound=$((count_notfound + 1))
        continue
    fi

    # ---- commented-out plugins ----
    if [[ -n "$is_commented" ]]; then
        count_commented=$((count_commented + 1))
        if [[ -n "$current_version" ]]; then
            if [[ "$current_version" != "$latest_version" ]]; then
                printf '  [commented] %-38s %s -> %s (latest)\n' \
                       "$plugin" "$current_version" "$latest_version"
            else
                printf '  [commented] %-38s %s (up to date)\n' \
                       "$plugin" "$current_version"
            fi
        else
            printf '  [commented] %-38s latest: %s\n' \
                   "$plugin" "$latest_version"
        fi

        # Optionally update commented plugins too
        if [[ "$update_commented" == true && "$dry_run" == false ]]; then
            if [[ -n "$current_version" && "$current_version" != "$latest_version" ]]; then
                escaped_version="${current_version//./\\.}"
                sed_inplace \
                    "s/^\([[:space:]]*#[[:space:]]*- \)${plugin}:${escaped_version}/\1${plugin}:${latest_version}/" \
                    "$values_yaml_file"
                count_updated=$((count_updated + 1))
            elif [[ -z "$current_version" ]]; then
                sed_inplace \
                    "s/^\([[:space:]]*#[[:space:]]*- \)${plugin}\([[:space:]]\)/\1${plugin}:${latest_version}\2/" \
                    "$values_yaml_file"
                count_updated=$((count_updated + 1))
            fi
        fi
        continue
    fi

    # ---- active plugins ----
    if [[ -n "$current_version" ]]; then
        if [[ "$current_version" == "$latest_version" ]]; then
            printf '  %-50s %s (up to date)\n' "$plugin" "$current_version"
            count_uptodate=$((count_uptodate + 1))
        else
            printf '* %-50s %s -> %s\n' \
                   "$plugin" "$current_version" "$latest_version"
            if [[ "$dry_run" == false ]]; then
                escaped_version="${current_version//./\\.}"
                sed_inplace \
                    "s/^\([[:space:]]*- \)${plugin}:${escaped_version}/\1${plugin}:${latest_version}/" \
                    "$values_yaml_file"
                count_updated=$((count_updated + 1))
            else
                count_would_update=$((count_would_update + 1))
            fi
        fi
    else
        printf '* %-50s (no version pinned) latest: %s\n' \
               "$plugin" "$latest_version"
        if [[ "$dry_run" == false ]]; then
            sed_inplace \
                "s/^\([[:space:]]*- \)${plugin}\([[:space:]]\)/\1${plugin}:${latest_version}\2/" \
                "$values_yaml_file"
            count_updated=$((count_updated + 1))
        else
            count_would_update=$((count_would_update + 1))
        fi
    fi
done < "$values_yaml_file"

# --------------------------------------------------------------------------- #
#  Summary
# --------------------------------------------------------------------------- #
echo ""
echo "======================================="
printf '  Total plugins found:   %d\n' "$count_total"
printf '  Up to date:            %d\n' "$count_uptodate"
printf '  Commented out:         %d\n' "$count_commented"
printf '  Not in Update Center:  %d\n' "$count_notfound"
if [[ "$dry_run" == true ]]; then
    printf '  Would update:          %d\n' "$count_would_update"
    echo ""
    echo "  Run with --update to apply changes."
else
    printf '  Updated:               %d\n' "$count_updated"
fi
echo "======================================="
