#!/bin/bash
# PI Bitcoin Miner — standalone miner launcher
# Called by the Flask backend via subprocess; also runnable directly.
# CPU cap: hard limit of 50% — never exceeds half the available cores.

MINERD=${PIBTC_MINERD:-/usr/local/bin/minerd}
STATE=${PIBTC_STATE:-/var/lib/pibtc}
CFG="$STATE/config.json"

# ── Read pool config ─────────────────────────────────────────────────────────
if [ -f "$CFG" ]; then
    POOL_URL=$(python3 -c "import json,sys; d=json.load(open('$CFG')); print(d['pool']['url'])" 2>/dev/null || echo "stratum+tcp://public-pool.io:21496")
    BTC_ADDR=$(python3 -c "import json,sys; d=json.load(open('$CFG')); print(d['pool']['user'])" 2>/dev/null || echo "")
    CPU_CAP=$(python3  -c "import json,sys; d=json.load(open('$CFG')); print(d.get('cpu_limit_percent',50))" 2>/dev/null || echo "50")
else
    POOL_URL="stratum+tcp://public-pool.io:21496"
    BTC_ADDR=""
    CPU_CAP=50
fi

# ── Calculate thread count (never > 50% of cores) ───────────────────────────
TOTAL_CORES=$(nproc 2>/dev/null || echo 2)
# cap = ceil(total * cpu_cap / 100), but never exceed 50% hard limit
MAX_THREADS=$(( (TOTAL_CORES * 50 + 99) / 100 ))
WANTED=$(( (TOTAL_CORES * CPU_CAP + 99) / 100 ))
THREADS=$(( WANTED < MAX_THREADS ? WANTED : MAX_THREADS ))
[ "$THREADS" -lt 1 ] && THREADS=1

if [ -z "$BTC_ADDR" ]; then
    echo "[pibtc-miner] ERROR: No BTC address configured. Set one in the web portal."
    exit 1
fi

echo "[pibtc-miner] Starting: $POOL_URL | $THREADS threads (${CPU_CAP}% cap, hard-limited to 50%)"

exec "$MINERD" \
    --algo sha256d \
    --url "$POOL_URL" \
    --user "${BTC_ADDR}.pi-miner" \
    --pass x \
    --threads "$THREADS" \
    --retry-pause 10
