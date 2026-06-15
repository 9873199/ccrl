#!/usr/bin/env bash
set -eou pipefail

DRY_RUN=false
if [ "${1:-}" = "--dry-run" ]; then
  DRY_RUN=true
  echo "🏃 Dry-run mode: skipping pull.sh, using existing index file"
fi

if [ "$DRY_RUN" = true ]; then
  if [ ! -f index ]; then
    echo "❌ Error: 'index' file not found. Run a full build first to generate it." >&2
    exit 1
  fi
else
  ./build/pull.sh
fi

./build/generate.sh

if [ "$DRY_RUN" = true ]; then
  OUTPUT="README.dry.md"
else
  OUTPUT="README.md"
fi

cat resources/header.md > "$OUTPUT"
cat TOP.md >> "$OUTPUT"
cat resources/footer.md >> "$OUTPUT"

if [ "$DRY_RUN" = true ]; then
  echo "✅ Dry-run complete: $OUTPUT generated (intermediate files preserved)"
else
  rm -f tmp index sorted ALL.md TOP.md NEW.md EXTRA.md NAV.md
fi
