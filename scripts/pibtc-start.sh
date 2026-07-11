#!/bin/bash
# PI Bitcoin Miner — kiosk display startup
# Runs as pibtc user via Openbox autostart
# Flask web portal is handled by pibtc-web.service (systemd) — not started here

LOG=/var/log/pibtc

mkdir -p "$LOG" 2>/dev/null || true

# Wait for Flask to be ready (started by systemd pibtc-web.service)
for i in $(seq 1 15); do
    if curl -s http://127.0.0.1:5000/ >/dev/null 2>&1; then
        break
    fi
    sleep 1
done

# Launch Chromium kiosk
/opt/pibtc/scripts/pibtc-kiosk.sh >> "$LOG/kiosk.log" 2>&1 &

echo "[pibtc] Kiosk started at $(date)" >> "$LOG/startup.log" 2>/dev/null || true
