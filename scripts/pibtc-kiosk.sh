#!/bin/bash
# PI Bitcoin Miner — Chromium kiosk launcher
# Runs as the 'pibtc' user under Openbox/X11

export DISPLAY=${DISPLAY:-:0}

# Disable screen blanking and power saving
xset s off s noblank dpms off 2>/dev/null || true

# Hide the mouse cursor after 1 second of inactivity
unclutter -idle 1 -root &

# Open Chromium in fullscreen kiosk mode pointing at local portal
# Binary is 'chromium' on Debian bookworm (not 'chromium-browser')
LIBGL_ALWAYS_SOFTWARE=1 chromium \
    --kiosk \
    --no-sandbox \
    --disable-gpu \
    --disable-dev-shm-usage \
    --disable-infobars \
    --disable-session-crashed-bubble \
    --disable-restore-session-state \
    --disable-translate \
    --noerrdialogs \
    --check-for-update-interval=31536000 \
    --app=http://127.0.0.1:5000/kiosk \
    2>/dev/null
