#!/usr/bin/env bash
#  vim:ts=4:sts=4:sw=4:et
#
#  Author: Hari Sekhon
#  Date: 2024-07-11 16:45:32 +0200 (Thu, 11 Jul 2024)
#
#  https///github.com/HariSekhon/Kubernetes-configs
#
#  License: see accompanying Hari Sekhon LICENSE file
#
#  If you're using my code you're welcome to connect with me on LinkedIn and optionally send me feedback to help steer this or other code I publish
#
#  https://www.linkedin.com/in/HariSekhon
#

# Install Helm Chart Repos listed in adjacent helm-repos.txt file
#
# Assumes you have Helm already installed, see:
#
#   https://github.com/HariSekhon/Knowledge-Base/blob/main/helm.md#install

set -euo pipefail
[ -n "${DEBUG:-}" ] && set -x
srcdir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

cd "$srcdir"

echo "Installing Helm Repos from helm-repos.txt"
echo

# strip comments and blank lines from the repo list
strip_comments(){
    sed 's/#.*//; /^[[:space:]]*$/d' helm-repos.txt
}

while read -r label repo_url; do
    echo "Adding / updating Helm repo: $label  =>  $repo_url"
    # --force-update overwrites an existing repo of the same name when its URL
    # has changed, instead of erroring out and aborting the rest of the script
    helm repo add --force-update "$label" "$repo_url"
done < <(strip_comments)

echo
echo "Refreshing repo indexes to confirm each repo URL is reachable"
# a single momentarily-unreachable repo shouldn't abort the whole run;
# the per-repo check below decides the final exit status
helm repo update || echo "WARNING: 'helm repo update' reported errors (see above)" >&2

echo
echo "Verifying every repo in helm-repos.txt is present in 'helm repo list'"
installed_repos="$(helm repo list | awk 'NR > 1 {print $1}')"
missing=0
while read -r label _; do
    if grep -qxF "$label" <<< "$installed_repos"; then
        echo "  OK:      $label"
    else
        echo "  MISSING: $label" >&2
        missing=1
    fi
done < <(strip_comments)

if [ "$missing" -ne 0 ]; then
    echo
    echo "ERROR: one or more repos missing from 'helm repo list'" >&2
    exit 1
fi

echo
echo "All Helm repos installed and verified."
