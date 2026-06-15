#!/usr/bin/env bash
set -eou pipefail

# Parse arguments
DRY_RUN=false
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=true ;;
    *)
      echo "Unknown option: $arg" >&2
      echo "Usage: $0 [--dry-run]" >&2
      exit 1
      ;;
  esac
done

if [ "$DRY_RUN" = true ]; then
  OUTPUT=README.dry.md
  if [ ! -s index ]; then
    echo "❌ Error: --dry-run needs an existing 'index' file, but none was found." >&2
    echo "   Run a full build (./build/build.sh) once to populate it." >&2
    exit 1
  fi
  echo "🏃 Dry-run: skipping pull.sh, reusing cached index ($(wc -l < index | tr -d ' ') repos)."
  echo "   Note: repos added to data/repos since the last pull won't appear until a full build."
else
  OUTPUT=README.md
  ./build/pull.sh
fi

./build/generate.sh

cat resources/header.md > "$OUTPUT"
cat TOP.md >> "$OUTPUT"
cat resources/footer.md >> "$OUTPUT"

# Clean up intermediates. Preserve 'index' in dry-run so the cached data can be reused.
if [ "$DRY_RUN" = true ]; then
  rm -f tmp sorted ALL.md TOP.md NEW.md EXTRA.md NAV.md
else
  rm -f tmp index sorted ALL.md TOP.md NEW.md EXTRA.md NAV.md
fi

echo "✅ Wrote $OUTPUT"
