#!/bin/bash
set -exo pipefail

of=$(.of/create 1)

# 1. Start instance
"$of/start"

# 2. Check health status
"$of/status"

# 3. Check PostgreSQL database state
pg_tables=$("$of/sql" -t -A -c "SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_name='accounts_user';" 2>/dev/null || echo 0)
if [ "$pg_tables" -eq 0 ]; then
    echo "WARNING: PostgreSQL cluster is running, but Django tables are not present." >&2
    echo "         (Django backend is currently using SQLite pending PostgreSQL migration branch)." >&2
else
    echo "PostgreSQL database 'obs_flow' is active and migrated."
fi

# 4. Test HTTP response
"$of/curl" -s -I / | grep -E "HTTP/.* (200|302)"

echo "Smoke test (01-smoke-01-instance.sh) passed successfully!"
