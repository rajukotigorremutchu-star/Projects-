#!/usr/bin/env bash
# Creates the schema and the 20 tenants the load generator uses.
set -euo pipefail
cd "$(dirname "$0")/.."
python -m eventplane init-db
for i in $(seq -w 0 19); do python -m eventplane create-tenant "tenant$i" > /dev/null; done
python -m eventplane create-tenant acme > /dev/null
echo "seeded"
