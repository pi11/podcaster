#!/usr/bin/env bash
# Process pending files, download new episodes, then process the new files.
set -uo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${PROJECT_DIR}" || exit 1

if [[ -x .venv/bin/python ]]; then
    # The CLI runs yt-dlp by name, so the virtualenv must be on PATH
    export PATH="${PROJECT_DIR}/.venv/bin:${PATH}"
    podcast=(python -m app.cli)
else
    podcast=(poetry run podcast)
fi

# Run every step even if an earlier one fails, but report the failure
status=0
"${podcast[@]}" process-files || status=1
"${podcast[@]}" download --random_sort || status=1
"${podcast[@]}" process-files || status=1
exit "${status}"
