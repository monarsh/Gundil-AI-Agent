#!/usr/bin/env bash
# Gundil AI Agent installer for headless Debian 12/13 with an NVIDIA GPU (e.g. Quadro P620).
# Run again to upgrade. Existing config and data are kept.
set -euo pipefail

APP_DIR=/opt/gundil
CONF_DIR=/etc/gundil
CONF_FILE=$CONF_DIR/gundil.env
DATA_DIR=/var/lib/gundil
SERVICE=gundil
SVC_USER=gundil
EMBED_MODEL=nomic-embed-text

PORT=8080
BIND=0.0.0.0
PORT_SET=0
BIND_SET=0
MINIMAX_KEY=""
MODEL=MiniMax-M4
MODEL_SET=0
WITH_DRIVER=0
WITH_OLLAMA=1

usage() {
    cat <<EOF
Usage: sudo ./scripts/install.sh [options]

Options:
  --minimax-key KEY     MiniMax API key (else you are asked, or edit $CONF_FILE later)
  --model NAME          MiniMax model (default: $MODEL)
  --port N              HTTP port (default: $PORT)
  --bind ADDR           Bind address (default: $BIND, all interfaces)
  --with-nvidia-driver  Install the Debian NVIDIA driver (needs contrib/non-free, then reboot)
  --no-ollama           Do not install Ollama (memory then uses keyword search, no GPU)
  -h, --help            Show this help
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --minimax-key) MINIMAX_KEY="${2:?}"; shift 2 ;;
        --model) MODEL="${2:?}"; MODEL_SET=1; shift 2 ;;
        --port) PORT="${2:?}"; PORT_SET=1; shift 2 ;;
        --bind) BIND="${2:?}"; BIND_SET=1; shift 2 ;;
        --with-nvidia-driver) WITH_DRIVER=1; shift ;;
        --no-ollama) WITH_OLLAMA=0; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "Unknown option: $1" >&2; usage; exit 1 ;;
    esac
done

log()  { printf '\033[1;32m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33mWARN:\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31mERROR:\033[0m %s\n' "$*" >&2; exit 1; }

[[ $EUID -eq 0 ]] || die "Run as root: sudo $0"
[[ -f /etc/debian_version ]] || die "This installer supports Debian only."
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[[ -f $SRC_DIR/gundil/server.py ]] || die "Run this script from the Gundil repository."

export DEBIAN_FRONTEND=noninteractive

log "Installing system packages"
apt-get update -qq
apt-get install -y -qq python3 python3-venv python3-pip curl ca-certificates sqlite3 pciutils zstd >/dev/null

PYV=$(python3 -c 'import sys; print("%d%02d" % sys.version_info[:2])')
[[ $PYV -ge 311 ]] || die "Python 3.11 or newer is required (found $(python3 --version))."

# ---- NVIDIA GPU ----
if lspci | grep -qi 'nvidia'; then
    log "NVIDIA GPU found: $(lspci | grep -i 'vga\|3d' | grep -i nvidia | head -1 | cut -d: -f3-)"
else
    warn "No NVIDIA GPU found with lspci. Embeddings will run on the CPU."
fi

if [[ $WITH_DRIVER -eq 1 ]] && ! command -v nvidia-smi >/dev/null; then
    log "Installing NVIDIA driver"
    if ! apt-cache policy nvidia-driver | grep -q 'Candidate: [0-9]'; then
        die "Package nvidia-driver not found. Add 'contrib non-free non-free-firmware' to your
APT sources (/etc/apt/sources.list or /etc/apt/sources.list.d/debian.sources), run
'apt-get update', then run this installer again."
    fi
    apt-get install -y -qq "linux-headers-$(uname -r)" nvidia-driver firmware-misc-nonfree
    warn "NVIDIA driver installed. REBOOT, then run this installer again."
    exit 0
fi

if command -v nvidia-smi >/dev/null && nvidia-smi >/dev/null 2>&1; then
    log "GPU driver OK: $(nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader)"
else
    warn "nvidia-smi does not work. Run with --with-nvidia-driver, or install the driver yourself."
fi

# ---- Ollama (GPU embeddings for memory) ----
if [[ $WITH_OLLAMA -eq 1 ]]; then
    if ! command -v ollama >/dev/null; then
        log "Installing Ollama"
        curl -fsSL https://ollama.com/install.sh | sh
    else
        log "Ollama already installed: $(ollama --version 2>/dev/null | tail -1)"
    fi
    systemctl enable --now ollama >/dev/null 2>&1 || true
    for _ in $(seq 1 30); do
        curl -fsS http://127.0.0.1:11434/api/version >/dev/null 2>&1 && break
        sleep 1
    done
    log "Pulling embedding model $EMBED_MODEL"
    ollama pull "$EMBED_MODEL" || warn "Could not pull $EMBED_MODEL. Memory falls back to keyword search."
fi

# ---- App ----
log "Creating user and directories"
id -u "$SVC_USER" >/dev/null 2>&1 || useradd --system --home "$DATA_DIR" --shell /usr/sbin/nologin "$SVC_USER"
install -d -m 0755 "$APP_DIR"
install -d -m 0750 -o "$SVC_USER" -g "$SVC_USER" "$DATA_DIR"
install -d -m 0750 -o root -g "$SVC_USER" "$CONF_DIR"

log "Copying application to $APP_DIR"
rm -rf "$APP_DIR/gundil"
cp -r "$SRC_DIR/gundil" "$APP_DIR/"
cp "$SRC_DIR/requirements.txt" "$SRC_DIR/VERSION" "$APP_DIR/"
cp "$SRC_DIR/scripts/uninstall.sh" "$APP_DIR/uninstall.sh"
chmod 0755 "$APP_DIR/uninstall.sh"

log "Creating Python environment"
[[ -x $APP_DIR/venv/bin/python ]] || python3 -m venv "$APP_DIR/venv"
"$APP_DIR/venv/bin/pip" install -q --upgrade pip
"$APP_DIR/venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"

if [[ -f $CONF_FILE ]]; then
    log "Keeping existing config $CONF_FILE"
    if [[ -n $MINIMAX_KEY ]]; then
        sed -i "s|^MINIMAX_API_KEY=.*|MINIMAX_API_KEY=$MINIMAX_KEY|" "$CONF_FILE"
    fi
    # Replace a model that MiniMax has retired (abab*, MiniMax-Text-01, MiniMax-M1, MiniMax-M2*).
    OLD_MODEL=$(sed -n 's/^MINIMAX_MODEL=//p' "$CONF_FILE" | tail -1)
    if [[ $MODEL_SET -eq 0 ]] && echo "$OLD_MODEL" | grep -qiE '^(abab.*|MiniMax-(Text-01|M1|M2)([.-].*)?)$'; then
        warn "Model $OLD_MODEL is retired by MiniMax. Changing it to $MODEL."
        MODEL_SET=1
    fi
    if [[ $MODEL_SET -eq 1 ]]; then
        if grep -q '^MINIMAX_MODEL=' "$CONF_FILE"; then
            sed -i "s|^MINIMAX_MODEL=.*|MINIMAX_MODEL=$MODEL|" "$CONF_FILE"
        else
            echo "MINIMAX_MODEL=$MODEL" >>"$CONF_FILE"
        fi
    fi
    if [[ $PORT_SET -eq 1 ]]; then sed -i "s|^GUNDIL_PORT=.*|GUNDIL_PORT=$PORT|" "$CONF_FILE"; fi
    if [[ $BIND_SET -eq 1 ]]; then sed -i "s|^GUNDIL_HOST=.*|GUNDIL_HOST=$BIND|" "$CONF_FILE"; fi
else
    if [[ -z $MINIMAX_KEY && -t 0 ]]; then
        read -r -s -p "MiniMax API key (Enter to skip): " MINIMAX_KEY; echo
    fi
    TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
    log "Writing config $CONF_FILE"
    umask 027
    cat >"$CONF_FILE" <<EOF
# Gundil AI Agent config. Restart after edits: systemctl restart $SERVICE
MINIMAX_API_KEY=$MINIMAX_KEY
MINIMAX_BASE_URL=https://api.minimax.io/v1
MINIMAX_MODEL=$MODEL
# low | medium | high | max (empty = model default)
MINIMAX_REASONING_EFFORT=medium
MINIMAX_MAX_TOKENS=2048
# Token for the web chat and the API (Authorization: Bearer <token>)
GUNDIL_API_TOKEN=$TOKEN
GUNDIL_HOST=$BIND
GUNDIL_PORT=$PORT
GUNDIL_DB_PATH=$DATA_DIR/gundil.db
OLLAMA_URL=http://127.0.0.1:11434
GUNDIL_EMBED_MODEL=$EMBED_MODEL
GUNDIL_HISTORY_LIMIT=20
GUNDIL_MEMORY_TOP_K=6
GUNDIL_EXTRACT_FACTS=true
EOF
    umask 022
fi
chown root:"$SVC_USER" "$CONF_FILE"
chmod 0640 "$CONF_FILE"

log "Installing systemd service"
cat >/etc/systemd/system/$SERVICE.service <<EOF
[Unit]
Description=Gundil AI Agent (MiniMax)
After=network-online.target ollama.service
Wants=network-online.target

[Service]
Type=simple
User=$SVC_USER
Group=$SVC_USER
EnvironmentFile=$CONF_FILE
WorkingDirectory=$APP_DIR
ExecStart=$APP_DIR/venv/bin/python -m gundil --host \${GUNDIL_HOST} --port \${GUNDIL_PORT}
Restart=on-failure
RestartSec=3
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
ReadWritePaths=$DATA_DIR

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable "$SERVICE" >/dev/null 2>&1
systemctl restart "$SERVICE"

# shellcheck disable=SC1090
PORT_NOW=$(. "$CONF_FILE"; echo "${GUNDIL_PORT:-8080}")
log "Waiting for the service"
for _ in $(seq 1 30); do
    curl -fsS "http://127.0.0.1:$PORT_NOW/health" >/dev/null 2>&1 && break
    sleep 1
done
if ! curl -fsS "http://127.0.0.1:$PORT_NOW/health"; then
    die "Service did not start. Check: journalctl -u $SERVICE -n 50"
fi
echo

IP=$(hostname -I 2>/dev/null | awk '{print $1}')
# shellcheck disable=SC1090
TOKEN_NOW=$(. "$CONF_FILE"; echo "$GUNDIL_API_TOKEN")
# shellcheck disable=SC1090
KEY_NOW=$(. "$CONF_FILE"; echo "$MINIMAX_API_KEY")
log "Gundil $(cat "$APP_DIR/VERSION") is running"
cat <<EOF

  Web chat : http://${IP:-<server-ip>}:$PORT_NOW/
  API      : http://${IP:-<server-ip>}:$PORT_NOW/api/chat
  OpenAI   : http://${IP:-<server-ip>}:$PORT_NOW/v1  (model: gundil)
  Token    : $TOKEN_NOW
  Config   : $CONF_FILE
  Logs     : journalctl -u $SERVICE -f
  Uninstall: sudo $APP_DIR/uninstall.sh

EOF
[[ -n $KEY_NOW ]] || warn "MINIMAX_API_KEY is empty. Set it in $CONF_FILE, then: systemctl restart $SERVICE"
