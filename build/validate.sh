#!/usr/bin/env bash
set -eou pipefail

# Detect duplicate repository entries in data/repos.
#
# Entries are compared by their canonical URL, so the following are treated as
# the SAME repo (and therefore a duplicate):
#   - trailing/leading whitespace differences
#   - a trailing "# ..." annotation (e.g. "# 💀 Archived")
#   - a trailing slash on the URL
#
# All duplicates are reported to stderr and the script exits non-zero so CI
# blocks the change.
awk '
{
  key = $0
  sub(/#.*/, "", key)                 # drop trailing "# ..." annotation
  gsub(/^[[:space:]]+|[[:space:]]+$/, "", key)  # trim surrounding whitespace
  sub(/\/+$/, "", key)                # drop trailing slash(es)
  if (key == "") next                 # ignore blank lines

  if (key in seen) {
    printf("Duplicate repository: %s (lines %d and %d)\n", key, seen[key], NR) > "/dev/stderr"
    rc = 1
    next
  }
  seen[key] = NR
}
END { exit rc }
' data/repos
