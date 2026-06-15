#!/usr/bin/env bash
set -eou pipefail

# Normalize each line before checking for duplicates:
#   1. Strip inline comments (everything from ' #' onward)
#   2. Strip trailing slashes
#   3. Strip leading/trailing whitespace
#   4. Convert to lowercase (GitHub URLs are case-insensitive)
#   5. Skip blank lines
awk '{
  sub(/ *#.*/, "")        # strip inline comments
  sub(/\/$/, "")          # strip trailing slash
  gsub(/^[ \t]+|[ \t]+$/, "") # strip leading/trailing whitespace
  line = tolower($0)
  if (line == "") next    # skip blank lines
  if (seen[line]++) {
    print "duplicate: " line > "/dev/stderr"
    exit 1
  }
}' data/repos
