#!/usr/bin/env python3
"""PI Bitcoin Miner — Web Portal (Flask backend)
   CPU-only, SHA256d, 50% CPU cap via thread count.
   Created by: Pilisi Vilmos
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import platform
import re
import subprocess
import threading
import time
import urllib.request
from collections import deque
from functools import wraps
from pathlib import Path

try:
    import psutil
    HAS_PSUTIL = True
except ImportError:
    HAS_PSUTIL = False

from flask import (
    Flask, jsonify, redirect, render_template,
    request, session, url_for
)

# ── Paths ─────────────────────────────────────────────────────────────────────
APP_DIR   = Path(__file__).resolve().parent
STATE_DIR = Path(os.environ.get("PIBTC_STATE", "/var/lib/pibtc"))
CFG_FILE  = STATE_DIR / "config.json"
LOG_FILE  = STATE_DIR / "miner.log"
METRICS   = STATE_DIR / "metrics.jsonl"
MINERD    = Path(os.environ.get("PIBTC_MINERD", "/usr/local/bin/minerd"))

APP_NAME         = "PI Bitcoin Miner"
PRICE_REFRESH_S  = int(os.environ.get("PIBTC_PRICE_REFRESH", "45"))
CPU_CAP_PERCENT  = 50       # hard cap — never exceed 50% CPU
SECRET_KEY       = os.environ.get("PIBTC_SECRET", "pibtc-secret-change-me")

POOL_PRESETS = [
    {"name": "Public Pool (solo, no fee)",        "url": "stratum+tcp://public-pool.io:21496"},
    {"name": "Braiins Solo Pool",                  "url": "stratum+tcp://solo.stratum.braiins.com:3333"},
    {"name": "CKPool Solo (0.9% fee)",            "url": "stratum+tcp://solo.ckpool.org:3333"},
    {"name": "Solo CK (backup)",                   "url": "stratum+tcp://solo.ckpool.org:3334"},
    {"name": "P2Pool (decentralised, no fee)",     "url": "stratum+tcp://p2pool.io:9332"},
]

DISPLAY_PRESETS = {
    "auto":    {"label": "Auto-detect"},
    "1080p":   {"label": "1920×1080 (Full HD)"},
    "720p":    {"label": "1280×720 (HD)"},
    "4k":      {"label": "3840×2160 (4K)"},
    "480p":    {"label": "640×480 (legacy)"},
}

DEFAULT_CFG: dict = {
    "pool":    {"url": "stratum+tcp://public-pool.io:21496", "user": ""},
    "cpu_limit_percent": CPU_CAP_PERCENT,
    "threads": 0,
    "hostname": "pi-btc-miner",
    "display": {
        "kiosk_enabled":       True,
        "resolution_preset":   "auto",
        "rotation":            0,
        "gpu_mem":             128,
        "hdmi_force_hotplug":  True,
        "disable_overscan":    True,
    },
    "portal": {
        "username":      "admin",
        "password_hash": hashlib.sha256(b"admin").hexdigest(),
    },
}

# ── State ─────────────────────────────────────────────────────────────────────
_cfg_lock   = threading.Lock()
_miner_lock = threading.Lock()
_miner_proc: subprocess.Popen | None = None

# Rolling hashrate samples for chart (kH/s, unix timestamp)
_hr_samples: deque[dict] = deque(maxlen=2880)   # 24 h at 30-s intervals

# Live stats updated by log-tail thread
_stats: dict = {
    "mining":         False,
    "hashrate_khs":   0.0,
    "accepted":       0,
    "rejected":       0,
    "best_diff":      0.0,
    "best_diff_boot": 0.0,
    "uptime_s":       0,
    "start_ts":       0,
    "threads":        0,
}

# BTC price cache
_price_cache: dict = {"ok": False, "price": 0.0, "change_24h_percent": None, "ts": 0}

# Install state (for installsplash.html flow)
_install: dict = {"installed": False, "installing": False, "failed": False}


# ── Config helpers ─────────────────────────────────────────────────────────────
def load_cfg() -> dict:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    if CFG_FILE.is_file():
        try:
            return json.loads(CFG_FILE.read_text())
        except Exception:
            pass
    return dict(DEFAULT_CFG)


def save_cfg(cfg: dict) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    CFG_FILE.write_text(json.dumps(cfg, indent=2))


def get_cfg() -> dict:
    with _cfg_lock:
        return load_cfg()


# ── Thread count (50% CPU cap, hard-limited) ──────────────────────────────────
def _calc_threads(cfg: dict) -> int:
    """Return thread count capped to CPU_CAP_PERCENT of available cores."""
    total = os.cpu_count() or 2
    cap   = min(int(cfg.get("cpu_limit_percent", CPU_CAP_PERCENT)), CPU_CAP_PERCENT)
    auto  = max(1, math.ceil(total * cap / 100))
    manual = int(cfg.get("threads", 0))
    if manual and manual > 0:
        return min(manual, auto)   # never exceed auto cap even if manually set higher
    return auto


# ── Miner control ─────────────────────────────────────────────────────────────
def _miner_cmd(cfg: dict) -> list[str]:
    pool = cfg.get("pool", {})
    url  = pool.get("url",  "stratum+tcp://public-pool.io:21496")
    user = pool.get("user", "bc1qplaceholderaddress") or "bc1qplaceholderaddress"
    t    = _calc_threads(cfg)
    return [
        str(MINERD),
        "--algo",    "sha256d",
        "--url",     url,
        "--user",    user,
        "--pass",    "x",
        "--threads", str(t),
        "--retry-pause", "10",
    ]


def start_miner() -> str:
    global _miner_proc
    with _miner_lock:
        if _miner_proc and _miner_proc.poll() is None:
            return "already running"
        if not MINERD.is_file():
            return f"minerd not found at {MINERD}"
        cfg = get_cfg()
        cmd = _miner_cmd(cfg)
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        log_fh = open(LOG_FILE, "a")
        _miner_proc = subprocess.Popen(
            cmd,
            stdout=log_fh,
            stderr=subprocess.STDOUT,
            text=True,
        )
        _stats["mining"]   = True
        _stats["start_ts"] = int(time.time())
        _stats["threads"]  = _calc_threads(cfg)
        return "started"


def stop_miner() -> str:
    global _miner_proc
    with _miner_lock:
        if _miner_proc and _miner_proc.poll() is None:
            _miner_proc.terminate()
            try:
                _miner_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                _miner_proc.kill()
            _miner_proc = None
        _stats["mining"]       = False
        _stats["hashrate_khs"] = 0.0
        return "stopped"


def restart_miner() -> str:
    stop_miner()
    time.sleep(0.5)
    return start_miner()


# ── Log-tail thread (parses cpuminer-multi output) ────────────────────────────
_HR_RE   = re.compile(r"(\d+(?:\.\d+)?)\s*kh?ash/s", re.IGNORECASE)
_ACC_RE  = re.compile(r"accepted:\s*(\d+)/(\d+)", re.IGNORECASE)
_DIFF_RE = re.compile(r"diff\s+([\d.]+)", re.IGNORECASE)


def _tail_log() -> None:
    """Background thread: tail miner log, parse hashrate/shares."""
    last_pos = 0
    while True:
        try:
            if LOG_FILE.is_file():
                with open(LOG_FILE, "r", errors="replace") as fh:
                    fh.seek(last_pos)
                    for line in fh:
                        m = _HR_RE.search(line)
                        if m:
                            khs = float(m.group(1))
                            _stats["hashrate_khs"] = khs
                            _hr_samples.append({"t": int(time.time()), "v": khs})
                        m = _ACC_RE.search(line)
                        if m:
                            _stats["accepted"] = int(m.group(1))
                            _stats["rejected"] = int(m.group(2)) - int(m.group(1))
                        m = _DIFF_RE.search(line)
                        if m:
                            d = float(m.group(1))
                            _stats["best_diff"]      = max(_stats["best_diff"], d)
                            _stats["best_diff_boot"] = max(_stats["best_diff_boot"], d)
                    last_pos = fh.tell()
            if _stats["start_ts"]:
                _stats["uptime_s"] = int(time.time()) - _stats["start_ts"]
            # Check if miner process died
            with _miner_lock:
                if _miner_proc and _miner_proc.poll() is not None:
                    _stats["mining"]       = False
                    _stats["hashrate_khs"] = 0.0
        except Exception:
            pass
        time.sleep(2)


# ── BTC price (CoinGecko, cached) ─────────────────────────────────────────────
def _fetch_price() -> None:
    while True:
        try:
            url = (
                "https://api.coingecko.com/api/v3/simple/price"
                "?ids=bitcoin&vs_currencies=usd&include_24hr_change=true"
            )
            req  = urllib.request.Request(url, headers={"User-Agent": "PI-BTC-Miner/1.0"})
            with urllib.request.urlopen(req, timeout=10) as r:
                d = json.loads(r.read())
            btc  = d["bitcoin"]
            _price_cache.update({
                "ok":                True,
                "price":             btc["usd"],
                "change_24h_percent": btc.get("usd_24h_change"),
                "currency":          "USD",
                "ts":                int(time.time()),
            })
        except Exception:
            pass
        time.sleep(PRICE_REFRESH_S)


def get_btc_price() -> dict:
    return dict(_price_cache)


# ── Helpers ────────────────────────────────────────────────────────────────────
def _fmt_diff(v: float) -> str:
    if v >= 1e12: return f"{v/1e12:.2f}T"
    if v >= 1e9:  return f"{v/1e9:.2f}G"
    if v >= 1e6:  return f"{v/1e6:.2f}M"
    if v >= 1e3:  return f"{v/1e3:.2f}K"
    return f"{v:.2f}"


def _lan_ip() -> str:
    if HAS_PSUTIL:
        for name, addrs in psutil.net_if_addrs().items():
            if name.startswith("lo"):
                continue
            for addr in addrs:
                if addr.family == 2 and not addr.address.startswith("127."):  # AF_INET
                    return addr.address
    return "127.0.0.1"


def _detect_platform_label() -> str:
    """Best-effort label for the sidebar subtitle under the brand name.

    Same ISO/image boots on Raspberry Pi 4, Raspberry Pi 5, and x86_64
    Intel/AMD mini PCs / VirtualBox, so this can't be a hardcoded string —
    read the actual board model (ARM) or fall back to a generic x86 label.
    """
    machine = platform.machine().lower()
    if machine.startswith(("arm", "aarch64")):
        try:
            model = Path("/proc/device-tree/model").read_text(errors="ignore").strip("\x00").strip()
        except Exception:
            model = ""
        if "Raspberry Pi 5" in model:
            return "Raspberry Pi 5"
        if "Raspberry Pi 4" in model:
            return "Raspberry Pi 4"
        return model or "Raspberry Pi"
    return "Mini PC (AMD/Intel)"


def _cpu_temp() -> float | None:
    if HAS_PSUTIL:
        try:
            temps = psutil.sensors_temperatures()
            for key in ("coretemp", "cpu_thermal", "acpitz", "k10temp"):
                if key in temps and temps[key]:
                    return round(temps[key][0].current, 1)
        except Exception:
            pass
    try:
        p = Path("/sys/class/thermal/thermal_zone0/temp")
        if p.is_file():
            return round(int(p.read_text()) / 1000, 1)
    except Exception:
        pass
    return None


# ── Flask app ─────────────────────────────────────────────────────────────────
app = Flask(__name__, template_folder="templates", static_folder="static")
app.secret_key = SECRET_KEY


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated


# ── Page routes ───────────────────────────────────────────────────────────────
@app.route("/")
def index():
    if "user" not in session:
        if _install["installed"]:
            return redirect(url_for("login"))
        return redirect(url_for("install_splash"))
    cfg = get_cfg()
    return render_template(
        "index.html",
        app_name=APP_NAME,
        status={"lan_ip": _lan_ip(), "pool_host": _pool_host(cfg), "hostname": cfg.get("hostname", "pi-btc-miner")},
        btc_price=get_btc_price(),
        price_refresh_seconds=PRICE_REFRESH_S,
        config=cfg,
        presets=POOL_PRESETS,
        display_presets=DISPLAY_PRESETS,
        platform_label=_detect_platform_label(),
    )


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        cfg  = get_cfg()
        user = request.form.get("username", "")
        pw   = request.form.get("password", "")
        ph   = hashlib.sha256(pw.encode()).hexdigest()
        portal = cfg.get("portal", {})
        if user == portal.get("username", "admin") and ph == portal.get("password_hash", hashlib.sha256(b"admin").hexdigest()):
            session["user"] = user
            return redirect(url_for("index"))
        error = "Invalid credentials."
    return render_template("login.html", app_name=APP_NAME, error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/kiosk")
def kiosk():
    cfg = get_cfg()
    # Show install splash on first boot if pool / wallet not yet configured
    pool_url = cfg.get("pool", {}).get("url", "")
    wallet   = cfg.get("pool", {}).get("wallet", "")
    if not pool_url or not wallet:
        return redirect(url_for("install_splash"))
    return render_template(
        "kiosk.html",
        app_name=APP_NAME,
        status={"lan_ip": _lan_ip()},
        btc_price=get_btc_price(),
        price_refresh_seconds=PRICE_REFRESH_S,
    )


@app.route("/install")
def install_splash():
    cfg = get_cfg()
    # If pool is now configured, bounce the kiosk to the live dashboard
    pool_url = cfg.get("pool", {}).get("url", "")
    wallet   = cfg.get("pool", {}).get("wallet", "")
    if pool_url and wallet:
        return redirect(url_for("kiosk"))
    return render_template(
        "installsplash.html",
        app_name=APP_NAME,
        status={"lan_ip": _lan_ip()},
    )


# ── API routes ────────────────────────────────────────────────────────────────
def _pool_host(cfg: dict) -> str:
    url = cfg.get("pool", {}).get("url", "")
    m = re.search(r"://([^:/]+)", url)
    return m.group(1) if m else "no pool"


@app.route("/api/status")
@login_required
def api_status():
    cfg = get_cfg()
    s   = dict(_stats)
    t   = _calc_threads(cfg)
    temp = _cpu_temp()
    cpu  = psutil.cpu_percent(interval=None) if HAS_PSUTIL else None
    mem  = psutil.virtual_memory().percent if HAS_PSUTIL else None

    total = max(s["accepted"] + s["rejected"], 1)
    rej_pct = round(s["rejected"] * 100 / total, 1)

    return jsonify({
        "mining":              s["mining"],
        "hashrate_khs":        round(s["hashrate_khs"], 2),
        "hashrate_mhs":        round(s["hashrate_khs"] / 1000, 4),
        "expected_hashrate_mhs": None,
        "accepted":            s["accepted"],
        "rejected":            s["rejected"],
        "rejected_percent":    rej_pct,
        "best_difficulty_all_fmt":  _fmt_diff(s["best_diff"]),
        "best_difficulty_boot_fmt": _fmt_diff(s["best_diff_boot"]),
        "uptime_s":            s["uptime_s"],
        "threads":             t,
        "temperature_c":       temp,
        "cpu_percent":         cpu,
        "memory_percent":      mem,
        "cpu_limit_percent":   cfg.get("cpu_limit_percent", CPU_CAP_PERCENT),
        "pool_host":           _pool_host(cfg),
        "lan_ip":              _lan_ip(),
        "hostname":            cfg.get("hostname", "pi-btc-miner"),
        "power_w":             None,
        "input_voltage_v":     None,
        "efficiency_j_per_mh": None,
        "btc_price":           get_btc_price(),
    })


@app.route("/api/chart")
@login_required
def api_chart():
    now = time.time()
    samples = list(_hr_samples)

    def window(secs):
        cutoff = now - secs
        return [{"t": s["t"], "v": s["v"]} for s in samples if s["t"] >= cutoff]

    return jsonify({
        "hashrate_10m": window(600),
        "hashrate_1h":  window(3600),
        "hashrate_1d":  window(86400),
    })


@app.route("/api/metrics")
@login_required
def api_metrics():
    rows = []
    if METRICS.is_file():
        try:
            for line in METRICS.read_text().splitlines():
                rows.append(json.loads(line))
        except Exception:
            pass
    best_all  = max((r.get("hr_khs", 0) for r in rows), default=0)
    best_boot = max((r.get("hr_khs", 0) for r in list(_hr_samples)), default=0)
    return jsonify({
        "samples":               rows[-2880:],
        "best_difficulty_all":   _fmt_diff(_stats["best_diff"]),
        "best_difficulty_boot":  _fmt_diff(_stats["best_diff_boot"]),
    })


@app.route("/api/system")
@login_required
def api_system():
    if HAS_PSUTIL:
        du = psutil.disk_usage("/")
        la = os.getloadavg()
        return jsonify({
            "disk_used":    f"{du.used / 1e9:.1f} GB",
            "disk_avail":   f"{du.free / 1e9:.1f} GB",
            "disk_percent": f"{du.percent:.0f}%",
            "load_1m":      f"{la[0]:.2f}",
            "load_5m":      f"{la[1]:.2f}",
        })
    return jsonify({"disk_used": "—", "disk_avail": "—", "disk_percent": "—", "load_1m": "—", "load_5m": "—"})


@app.route("/api/logs")
@login_required
def api_logs():
    lines_n = int(request.args.get("lines", 100))
    if LOG_FILE.is_file():
        all_lines = LOG_FILE.read_text(errors="replace").splitlines()
        return jsonify({"lines": all_lines[-lines_n:]})
    return jsonify({"lines": []})


@app.route("/api/btc-price")
def api_btc_price():
    return jsonify(get_btc_price())


# ── Miner control ─────────────────────────────────────────────────────────────
@app.route("/api/miner/<action>", methods=["POST"])
@login_required
def api_miner(action: str):
    if action == "start":
        msg = start_miner()
    elif action == "stop":
        msg = stop_miner()
    elif action == "restart":
        msg = restart_miner()
    else:
        return jsonify({"ok": False, "error": "Unknown action"}), 400
    return jsonify({"ok": True, "message": msg})


# ── Config ────────────────────────────────────────────────────────────────────
@app.route("/api/config", methods=["POST"])
@login_required
def api_config():
    data = request.get_json(force=True, silent=True) or {}
    with _cfg_lock:
        cfg = load_cfg()
        if "pool_url" in data:
            cfg.setdefault("pool", {})["url"]  = data["pool_url"]
        if "btc_address" in data:
            cfg.setdefault("pool", {})["user"] = data["btc_address"]
        if "cpu_limit_percent" in data:
            cfg["cpu_limit_percent"] = min(int(data["cpu_limit_percent"]), CPU_CAP_PERCENT)
        if "threads" in data:
            cfg["threads"] = int(data["threads"])
        if "hostname" in data:
            cfg["hostname"] = str(data["hostname"])
        if "display" in data:
            cfg.setdefault("display", {}).update(data["display"])
        if "portal_password" in data and data["portal_password"]:
            cfg.setdefault("portal", {})["password_hash"] = hashlib.sha256(
                data["portal_password"].encode()
            ).hexdigest()
        if "portal_username" in data and data["portal_username"]:
            cfg.setdefault("portal", {})["username"] = data["portal_username"]
            session["user"] = data["portal_username"]
        save_cfg(cfg)
    return jsonify({"ok": True})


# ── Install flow (installsplash.html) ────────────────────────────────────────
@app.route("/api/install-status")
def api_install_status():
    return jsonify(dict(_install))


@app.route("/api/install/start", methods=["POST"])
def api_install_start():
    if _install["installed"]:
        return jsonify({"ok": True, "installed": True})
    if _install["installing"]:
        return jsonify({"ok": True, "installing": True})

    def _do_install():
        _install["installing"] = True
        try:
            script = Path("/opt/pibtc/install.sh")
            if script.is_file():
                subprocess.run(["bash", str(script)], timeout=900)
            _install["installed"] = True
            _install["installing"] = False
        except Exception:
            _install["failed"]    = True
            _install["installing"] = False

    threading.Thread(target=_do_install, daemon=True).start()
    return jsonify({"ok": True, "installing": True})


# ── Metrics recorder ──────────────────────────────────────────────────────────
def _record_metrics() -> None:
    while True:
        time.sleep(30)
        if _stats["mining"] and _stats["hashrate_khs"] > 0:
            row = {"t": int(time.time()), "hr_khs": round(_stats["hashrate_khs"], 2)}
            try:
                STATE_DIR.mkdir(parents=True, exist_ok=True)
                with open(METRICS, "a") as f:
                    f.write(json.dumps(row) + "\n")
            except Exception:
                pass


# ── Startup ───────────────────────────────────────────────────────────────────
def _start_background_threads() -> None:
    for fn in (_tail_log, _fetch_price, _record_metrics):
        t = threading.Thread(target=fn, daemon=True)
        t.start()


_start_background_threads()

# Auto-start miner if a BTC address is configured
_cfg0 = get_cfg()
if _cfg0.get("pool", {}).get("user", "").strip():
    _install["installed"] = True
    start_miner()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
