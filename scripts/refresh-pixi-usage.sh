#!/usr/bin/env bash
# Copy only Pixi usage records, then run the existing ingester once.
set -euo pipefail
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
cd "$repo"
destination=${LOGS_SOURCE:-}
if [[ -z $destination ]]; then
    destination=$(python3 - <<'PY'
from pathlib import Path
for line in Path('.env').read_text().splitlines():
    key, sep, value = line.partition('=')
    if sep and key.strip() == 'LOGS_SOURCE':
        print(value.strip().strip('\"\''))
        break
PY
)
fi
[[ -n $destination && -d $destination ]] || { echo 'Set LOGS_SOURCE to the existing log mirror directory' >&2; exit 1; }
rsync -rlt --prune-empty-dirs \
    -e "${PIXI_USAGE_SSH_COMMAND:-ssh -x -o BatchMode=yes}" \
    --include='/are-pixi-*/' --include='/are-pixi-*/*/' \
    --include='/are-pixi-*/*/imports.jsonl' --exclude='*' \
    "${PIXI_USAGE_SSH_HOST:-gadi.nci.org.au}:/g/data/xp65/.logs/" "$destination/"
docker compose up -d postgres grafana
# Unlike restarting a sleeping ingester container, this waits for ingestion,
# returns its status and does not expose the database URL in startup logs.
docker compose run --rm --no-deps --entrypoint bash ingester -c '
    set -euo pipefail
    temp=$(mktemp -d)
    trap '\''rm -rf "$temp"'\'' EXIT
    mkdir "$temp/logs"
    for directory in "$LOGS_DIR"/are-pixi-*; do
        [[ -d $directory ]] || continue
        ln -s "$directory" "$temp/logs/${directory##*/}"
    done
    dump="$temp/events.ndjson"
    python /app/dump_conda_telemetry.py --source-dir "$temp/logs" --output-file "$dump"
    database_url=${DATABASE_URL:-}
    if [[ -z $database_url ]]; then
        database_url="postgresql://${DB_USER}:${DB_PASSWORD}@${DB_HOST}:${DB_PORT}/${DB_NAME}"
    fi
    python /app/upload_conda_telemetry.py \
      --db "$database_url" \
      --schema-file /schema.sql --tracked-packages-file /app/tracked_packages.txt "$dump"
'
