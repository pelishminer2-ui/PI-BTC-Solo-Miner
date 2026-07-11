#!/bin/bash
# PI Bitcoin Miner — Raspberry Pi 4 image builder
# Run this on Linux or WSL. Produces: output/pi-btc-miner.img
# Flash with Balena Etcher to a microSD card.
# Created by: Pilisi Vilmos
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
OUT_DIR="$SCRIPT_DIR/output"
IMG_NAME="pi-btc-miner.img"
MOUNT=/tmp/pibtc-rpi-mount

log() { echo "[pibtc-rpi4] $*"; }

# Print exactly which command/line failed instead of dying silently.
on_err() {
    local code=$?
    echo "[pibtc-rpi4] ============================================" >&2
    echo "[pibtc-rpi4] ERROR: command failed (exit code $code)" >&2
    echo "[pibtc-rpi4]   at line $1: $2" >&2
    echo "[pibtc-rpi4] ============================================" >&2
    sudo umount "$MOUNT/boot" 2>/dev/null || true
    sudo umount "$MOUNT" 2>/dev/null || true
    sudo qemu-nbd -d /dev/nbd0 2>/dev/null || true
    exit "$code"
}
trap 'on_err $LINENO "$BASH_COMMAND"' ERR

mkdir -p "$OUT_DIR"

# ── Check dependencies ────────────────────────────────────────────────────────
NEED_APT_UPDATE=0
for dep in qemu-img qemu-nbd; do
    if ! command -v "$dep" &>/dev/null; then
        [ "$NEED_APT_UPDATE" -eq 0 ] && sudo apt-get update -y && NEED_APT_UPDATE=1
        log "Installing $dep..."
        sudo apt-get install -y qemu-utils
    fi
done
if ! command -v partprobe &>/dev/null; then
    [ "$NEED_APT_UPDATE" -eq 0 ] && sudo apt-get update -y && NEED_APT_UPDATE=1
    log "Installing partprobe (parted package)..."
    sudo apt-get install -y parted
fi

# ── Download Raspberry Pi OS Lite (ARM64) ────────────────────────────────────
BASE_IMG_URL="https://downloads.raspberrypi.org/raspios_lite_arm64/images/raspios_lite_arm64-2024-03-15/2024-03-15-raspios-bookworm-arm64-lite.img.xz"
BASE_XZ="$OUT_DIR/rpios-base.img.xz"
BASE_IMG="$OUT_DIR/rpios-base.img"

if [ ! -f "$BASE_IMG" ]; then
    if [ ! -f "$BASE_XZ" ]; then
        log "Downloading Raspberry Pi OS Lite ARM64 (~500 MB, cached after first run)..."
        wget -q --show-progress -O "$BASE_XZ" "$BASE_IMG_URL"
    fi
    log "Extracting image..."
    xz -d -k "$BASE_XZ" -c > "$BASE_IMG"
fi

# ── Copy base image and expand ────────────────────────────────────────────────
IMG="$OUT_DIR/$IMG_NAME"
log "Creating working copy..."
cp "$BASE_IMG" "$IMG"

# Expand image by 1GB for our files
log "Expanding image..."
dd if=/dev/zero bs=1M count=1024 >> "$IMG" 2>/dev/null

# ── Clean up any leftover mount/connection from a previous failed run ─────────
sudo umount "$MOUNT/boot" 2>/dev/null || true
sudo umount "$MOUNT" 2>/dev/null || true
sudo qemu-nbd -d /dev/nbd0 2>/dev/null || true
sleep 1

# ── Mount and customize ───────────────────────────────────────────────────────
log "Mounting image via qemu-nbd..."
sudo modprobe nbd max_part=8 2>/dev/null || true
sudo qemu-nbd -f raw -c /dev/nbd0 "$IMG"
sleep 2
sudo partprobe /dev/nbd0 2>/dev/null || true
sleep 2
sudo blockdev --rereadpt /dev/nbd0 2>/dev/null || true
sleep 1

log "Partition devices present:"
ls -la /dev/nbd0* 2>&1 | sed 's/^/[pibtc-rpi4]   /'

if [ ! -e /dev/nbd0p1 ] || [ ! -e /dev/nbd0p2 ]; then
    log "ERROR: /dev/nbd0p1 and/or /dev/nbd0p2 did not appear after mounting."
    log "The kernel did not register the partitions from the nbd device."
    sudo qemu-nbd -d /dev/nbd0 2>/dev/null || true
    exit 1
fi

# e2fsck exit codes 0/1/2 are all normal ("clean" or "fixed minor issues").
# Only 4+ means real, uncorrected filesystem errors.
set +e
sudo e2fsck -f -y /dev/nbd0p2
EFSCK_RC=$?
set -e
log "e2fsck exit code: $EFSCK_RC (0/1/2 = OK, 4+ = real problem)"
if [ "$EFSCK_RC" -ge 4 ]; then
    log "ERROR: e2fsck reported uncorrectable errors on /dev/nbd0p2"
    sudo qemu-nbd -d /dev/nbd0 2>/dev/null || true
    exit 1
fi

log "Running resize2fs..."
sudo resize2fs /dev/nbd0p2

mkdir -p "$MOUNT"
sudo mount /dev/nbd0p2 "$MOUNT"
sudo mount /dev/nbd0p1 "$MOUNT/boot"
log "Mounted successfully."

log "Injecting PI Bitcoin Miner files..."

# Copy web portal
sudo mkdir -p "$MOUNT/opt/pibtc/web/templates" "$MOUNT/opt/pibtc/web/static/img" "$MOUNT/opt/pibtc/scripts"
sudo cp -r "$SCRIPT_DIR/web/"* "$MOUNT/opt/pibtc/web/"
sudo cp -r "$SCRIPT_DIR/scripts/"* "$MOUNT/opt/pibtc/scripts/"
sudo chmod +x "$MOUNT/opt/pibtc/scripts/"*.sh

# Install setup script to run on first boot
sudo tee "$MOUNT/opt/pibtc/firstboot.sh" > /dev/null << 'FIRSTBOOT'
#!/bin/bash
# First-boot setup: installs packages and cpuminer-multi
set -euo pipefail
LOG=/var/log/pibtc-firstboot.log

log() { echo "[pibtc-firstboot] $*" | tee -a "$LOG"; }

log "Starting first-boot setup..."

apt-get update
apt-get install -y \
    python3-flask python3-psutil \
    chromium-browser openbox xorg unclutter \
    build-essential autoconf automake \
    libssl-dev libcurl4-openssl-dev libjansson-dev git \
    2>&1 | tee -a "$LOG"

# Build cpuminer-multi for ARM64
log "Building cpuminer-multi for ARM64 (CPU only)..."
git clone --depth=1 https://github.com/tpruvot/cpuminer-multi /tmp/cpuminer-multi
cd /tmp/cpuminer-multi
./build.sh
cp cpuminer /usr/local/bin/minerd
chmod +x /usr/local/bin/minerd
rm -rf /tmp/cpuminer-multi

# Create pibtc user
useradd -r -m -s /bin/bash -d /home/pibtc pibtc 2>/dev/null || true

# Configure LightDM auto-login
cat > /etc/lightdm/lightdm.conf << 'CFG'
[Seat:*]
autologin-user=pibtc
autologin-user-timeout=0
user-session=openbox
CFG

# Openbox autostart
mkdir -p /home/pibtc/.config/openbox
cat > /home/pibtc/.config/openbox/autostart << 'OB'
/opt/pibtc/scripts/pibtc-start.sh &
OB
chown -R pibtc:pibtc /home/pibtc/.config

mkdir -p /var/lib/pibtc /var/log/pibtc

# Remove firstboot script and service after running
systemctl disable pibtc-firstboot 2>/dev/null || true
rm -f /etc/systemd/system/pibtc-firstboot.service

log "First-boot setup complete. Rebooting..."
reboot
FIRSTBOOT
sudo chmod +x "$MOUNT/opt/pibtc/firstboot.sh"

# Register first-boot service
sudo tee "$MOUNT/etc/systemd/system/pibtc-firstboot.service" > /dev/null << 'SVC'
[Unit]
Description=PI Bitcoin Miner first-boot setup
After=network-online.target
Wants=network-online.target
ConditionPathExists=/opt/pibtc/firstboot.sh

[Service]
Type=oneshot
ExecStart=/bin/bash /opt/pibtc/firstboot.sh
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
SVC

# Enable the service
sudo ln -sf /etc/systemd/system/pibtc-firstboot.service \
    "$MOUNT/etc/systemd/system/multi-user.target.wants/pibtc-firstboot.service" 2>/dev/null || true

# Boot config for RPi4/RPi5 HDMI
# gpu_mem/hdmi_force_hotplug/disable_overscan apply to any board.
# arm_freq is wrapped in a [pi4] filter section so it only ever applies on a
# Raspberry Pi 4 — this same image boots fine on a Pi 5, and applying a Pi4
# overclock value globally would be wrong/unsafe on Pi5 hardware.
sudo tee -a "$MOUNT/boot/config.txt" > /dev/null << 'BOOTCFG'

# PI Bitcoin Miner — HDMI and GPU settings (all boards)
gpu_mem=128
hdmi_force_hotplug=1
disable_overscan=1

# Pi 4-only overclock
[pi4]
arm_freq=1800

[all]
BOOTCFG

# ── Unmount ───────────────────────────────────────────────────────────────────
log "Unmounting..."
sudo umount "$MOUNT/boot" 2>/dev/null || true
sudo umount "$MOUNT" 2>/dev/null || true
sudo qemu-nbd -d /dev/nbd0

log "======================================"
log "  Image ready: output/$IMG_NAME"
log "  Works on Raspberry Pi 4 AND Pi 5 (Bookworm arm64 base, Pi4-only"
log "  overclock settings are isolated under a [pi4] config.txt section)"
log "  Flash with Balena Etcher to a 16GB+ microSD card"
log "  Insert into the Pi, connect ethernet, power on"
log "  First boot: installs packages (~10 min), then auto-reboots"
log "  After reboot: open http://<pi-ip>:5000 in a browser"
log "  The dashboard sidebar auto-labels itself Pi 4 or Pi 5 at runtime"
log "======================================"
