PI Bitcoin Miner — Raspberry Pi Install Package
================================================
Created by: Pilisi Vilmos

This folder is everything needed to build a bootable Raspberry Pi image for
PI Bitcoin Miner. Copy this whole "PI Install" folder to a Linux machine (or
WSL2 on Windows) and you're ready to build.

Works on: Raspberry Pi 4 AND Raspberry Pi 5 (one image, auto-detects the
board at runtime and labels the dashboard accordingly).


REQUIREMENTS
------------
- Linux, or WSL2 on Windows (Ubuntu recommended)
- sudo / root access (the build mounts a disk image)
- qemu-utils (qemu-img, qemu-nbd) — the script installs this if missing
- Internet connection (downloads the Raspberry Pi OS base image, ~500 MB,
  cached after the first run)
- ~3 GB free disk space


HOW TO BUILD
============
1. Open a terminal in this folder (the one containing build-rpi4.sh).
2. Run:
       bash build-rpi4.sh
3. Wait for "Image ready: output/pi-btc-miner.img" (first run downloads the
   base OS image; later runs reuse the cached copy and are faster).


HOW TO FLASH
============
1. Download Balena Etcher: https://etcher.balena.io
2. Open Etcher, select output/pi-btc-miner.img as the source.
3. Select your microSD card (16GB or larger). This erases the card.
4. Click Flash.


HOW TO INSTALL / BOOT
======================
1. Insert the flashed microSD card into the Raspberry Pi 4 or 5.
2. Connect Ethernet (recommended) and power:
     - Pi 4: 5V / 3A USB-C power supply
     - Pi 5: 5V / 5A (27W) USB-C PD power supply — an underpowered supply
       will cause throttling under mining load
3. Power on. First boot takes about 10 minutes — it finishes installing
   packages and building the miner, then reboots automatically.
4. From any device on the same network, open a browser to:
       http://<pi-ip-address>:5000
   (find the IP in your router's connected-devices list — hostname is
   "pi-btc-miner")
5. Log in with admin / admin, then change the password under Settings.
6. Go to Pools, pick a preset (or enter your own Stratum URL), enter your
   Bitcoin Payout Address + worker name, click Save Pool, then Start Mining.

Full step-by-step instructions with screenshots are in:
   "PI Bitcoin Miner - Build and Setup Guide.pdf"  (included in this folder)


SHARING THIS PACKAGE
=====================
This whole "PI Install" folder is self-contained and safe to zip up and
share — it contains the build script, the web dashboard source, the
first-boot installer, and the PDF guide. Anyone with a Linux/WSL2 machine
can build their own image from it; no part of it depends on your machine
specifically.


CPU USAGE
=========
Mining is hard-capped at 50% CPU usage — this is built into the thread
calculation and cannot be raised above 50%, even from the Settings page.
Thread count = ceil(total_cores x 50 / 100).
