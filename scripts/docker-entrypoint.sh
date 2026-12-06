#!/usr/bin/env sh
set -eu

python -m bondforge.cli
exec uvicorn bondforge.api:app --host 0.0.0.0 --port "${PORT:-8000}"
