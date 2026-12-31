#!/usr/bin/env bash
# Privileged schema/seed bootstrap and object-scoped runtime grants.
# Requires local Python dependencies, ODBC Driver 18, az login as SQL Entra admin,
# and the developer /32 SQL firewall rule. No Azure resources are modified.
set -euo pipefail
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
exec "${PYTHON:-python3}" "$ROOT/scripts/runtime.py" bootstrap "$@"
