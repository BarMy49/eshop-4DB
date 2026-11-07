#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ ! -x .venv/bin/python ]]; then
  echo 'Virtual environment not found. Follow README.md installation steps first.' >&2
  exit 1
fi
exec .venv/bin/python -m eshop.app
