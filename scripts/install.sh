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
PROVIDER=""
OLLAMA_MODEL=qwen3:1.7b
OLLAMA_MODEL_SET=0
OPENROUTER_KEY=""
OPENROUTER_MODEL=nvidia/nemotron-3-ultra-550b-a55b:free
OPENROUTER_MODEL_SET=0
MINIMAX_KEY=""
MODEL=MiniMax-M4
MODEL_SET=0
WITH_DRIVER=0
DEVICE=""   # cpu | gpu | "" (keep current)
CPU_DROPIN=/etc/systemd/system/ollama.service.d/gundil-cpu.conf
WITH_OLLAMA=1

usage() {
    cat <<EOF
Usage: sudo ./scripts/install.sh [options]

Options:
  --provider NAME       Chat model provider (new install default: ollama):
                          ollama     free, runs on the local GPU, no key
                          openrouter free cloud models, needs a free key from openrouter.ai
                          minimax    paid MiniMax API
  --ollama-model NAME   Local model for --provider ollama (default: $OLLAMA_MODEL)
  --openrouter-key KEY  OpenRouter API key
  --openrouter-model ID OpenRouter model (default: $OPENROUTER_MODEL, NVIDIA Nemotron 3 Ultra)
  --minimax-key KEY     MiniMax API key
  --model NAME          MiniMax model (default: $MODEL)
  --port N              HTTP port (default: $PORT)
  --bind ADDR           Bind address (default: $BIND, all interfaces)
  --with-nvidia-driver  Install the Debian NVIDIA driver (needs contrib/non-free, then reboot)
  --cpu                 Run local models on the CPU only (no GPU needed)
  --gpu                 Run local models on the NVIDIA GPU (default; undoes --cpu)
  --no-ollama           Do not install Ollama (memory then uses keyword search, no GPU)
  -h, --help            Show this help
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --provider) PROVIDER="${2:?}"; shift 2 ;;
        --ollama-model) OLLAMA_MODEL="${2:?}"; OLLAMA_MODEL_SET=1; shift 2 ;;
        --openrouter-key) OPENROUTER_KEY="${2:?}"; shift 2 ;;
        --openrouter-model) OPENROUTER_MODEL="${2:?}"; OPENROUTER_MODEL_SET=1; shift 2 ;;
        --minimax-key) MINIMAX_KEY="${2:?}"; shift 2 ;;
        --model) MODEL="${2:?}"; MODEL_SET=1; shift 2 ;;
        --port) PORT="${2:?}"; PORT_SET=1; shift 2 ;;
        --bind) BIND="${2:?}"; BIND_SET=1; shift 2 ;;
        --with-nvidia-driver) WITH_DRIVER=1; shift ;;
        --cpu) DEVICE=cpu; shift ;;
        --gpu) DEVICE=gpu; shift ;;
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

# Set KEY=VALUE in the config file (replace or append).
set_conf() {
    if grep -q "^$1=" "$CONF_FILE"; then
        sed -i "s|^$1=.*|$1=$2|" "$CONF_FILE"
    else
        echo "$1=$2" >>"$CONF_FILE"
    fi
}
get_conf() { sed -n "s/^$1=//p" "$CONF_FILE" 2>/dev/null | tail -1; }

# Provider: flag, else existing config, else ollama (free) for a new install.
PROVIDER_SET=1
if [[ -z $PROVIDER ]]; then
    PROVIDER_SET=0
    if [[ -f $CONF_FILE ]]; then
        PROVIDER=$(get_conf GUNDIL_LLM_PROVIDER)
        PROVIDER=${PROVIDER:-minimax}
        if [[ $OLLAMA_MODEL_SET -eq 0 && -n $(get_conf OLLAMA_CHAT_MODEL) ]]; then
            OLLAMA_MODEL=$(get_conf OLLAMA_CHAT_MODEL)
        fi
    else
        PROVIDER=ollama
    fi
fi
case "$PROVIDER" in
    ollama|openrouter|minimax) ;;
    *) die "Unknown provider: $PROVIDER (use ollama, openrouter or minimax)" ;;
esac
if [[ $DEVICE == cpu && $WITH_DRIVER -eq 1 ]]; then
    die "--cpu and --with-nvidia-driver do not go together."
fi
# Keep the current mode on upgrade when no flag is given.
if [[ -z $DEVICE ]]; then
    if [[ -f $CPU_DROPIN ]]; then DEVICE=cpu; else DEVICE=gpu; fi
    DEVICE_SET=0
else
    DEVICE_SET=1
fi
if [[ $PROVIDER == ollama && $WITH_OLLAMA -eq 0 ]]; then
    die "--provider ollama needs Ollama. Remove --no-ollama."
fi

export DEBIAN_FRONTEND=noninteractive

log "Installing system packages"
apt-get update -qq
apt-get install -y -qq python3 python3-venv python3-pip curl ca-certificates sqlite3 pciutils zstd >/dev/null

PYV=$(python3 -c 'import sys; print("%d%02d" % sys.version_info[:2])')
[[ $PYV -ge 311 ]] || die "Python 3.11 or newer is required (found $(python3 --version))."

# ---- NVIDIA GPU ----
# Match by PCI vendor ID 10de (NVIDIA). Device names can be missing from lspci, e.g. in a VM.
GPU_PCI=$(lspci -nn 2>/dev/null | grep -iE 'vga|3d|display' | grep -iE 'nvidia|\[10de:' | head -1 || true)
if [[ -z $GPU_PCI ]] && grep -qi '0x10de' /sys/bus/pci/devices/*/vendor 2>/dev/null; then
    GPU_PCI="NVIDIA device (vendor 10de)"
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

if [[ $DEVICE == cpu ]]; then
    log "CPU mode: local models run on the CPU. The GPU is not used."
elif command -v nvidia-smi >/dev/null && nvidia-smi >/dev/null 2>&1; then
    log "GPU driver OK: $(nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader)"
elif [[ -n $GPU_PCI ]]; then
    warn "NVIDIA GPU found ($GPU_PCI), but nvidia-smi does not work. Run with --with-nvidia-driver."
else
    warn "No NVIDIA GPU found. Models will run on the CPU."
fi

# ---- Ollama (local models on the GPU: memory embeddings and the free chat model) ----
ollama_up() { curl -fsS --max-time 3 http://127.0.0.1:11434/api/version >/dev/null 2>&1; }
ollama_embed_test() {
    curl -sS --max-time 300 http://127.0.0.1:11434/api/embed \
        -d "{\"model\":\"$EMBED_MODEL\",\"input\":\"test\"}" 2>&1 || true
}

if [[ $WITH_OLLAMA -eq 1 ]]; then
    if ! command -v ollama >/dev/null; then
        log "Installing Ollama"
        curl -fsSL https://ollama.com/install.sh | sh
    else
        log "Ollama already installed: $(ollama -v 2>&1 | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | tail -1)"
    fi

    # The Ollama binary can exist without its systemd service (manual install). Create the service.
    if ! systemctl cat ollama.service >/dev/null 2>&1; then
        log "Creating the Ollama systemd service"
        id -u ollama >/dev/null 2>&1 || useradd -r -s /bin/false -U -m -d /usr/share/ollama ollama
        usermod -aG video ollama 2>/dev/null || true
        usermod -aG render ollama 2>/dev/null || true
        cat >/etc/systemd/system/ollama.service <<EOF
[Unit]
Description=Ollama Service
After=network-online.target

[Service]
ExecStart=$(command -v ollama) serve
User=ollama
Group=ollama
Restart=always
RestartSec=3
Environment="PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

[Install]
WantedBy=default.target
EOF
        systemctl daemon-reload
    fi

    # CPU mode: hide the GPU from Ollama with a systemd drop-in. GPU mode: remove the drop-in.
    OLLAMA_RESTART=0
    if [[ $DEVICE == cpu && ! -f $CPU_DROPIN ]]; then
        log "Setting Ollama to CPU only"
        install -d -m 0755 "$(dirname "$CPU_DROPIN")"
        printf '[Service]\nEnvironment="CUDA_VISIBLE_DEVICES=-1"\n' >"$CPU_DROPIN"
        OLLAMA_RESTART=1
    elif [[ $DEVICE == gpu && -f $CPU_DROPIN ]]; then
        log "Setting Ollama to use the GPU"
        rm -f "$CPU_DROPIN"
        OLLAMA_RESTART=1
    fi
    systemctl daemon-reload
    systemctl enable ollama >/dev/null 2>&1 || true
    if [[ $OLLAMA_RESTART -eq 1 ]] || ! ollama_up; then
        log "Starting the Ollama service"
        systemctl restart ollama || true
    fi
    for _ in $(seq 1 60); do
        ollama_up && break
        sleep 1
    done

    if ollama_up; then
        log "Ollama service is running"
        log "Pulling embedding model $EMBED_MODEL"
        if ollama pull "$EMBED_MODEL"; then
            # Check that Ollama can run a model. A copied binary without its lib/ollama folder cannot.
            RUN_OUT=$(ollama_embed_test)
            if [[ $RUN_OUT != *'"embeddings"'* ]] && echo "$RUN_OUT" | grep -qiE 'llama-server|binary not found'; then
                warn "Ollama cannot run models. The install is incomplete: ${RUN_OUT:0:300}"
                log "Reinstalling Ollama with the official installer"
                curl -fsSL https://ollama.com/install.sh | sh
                systemctl daemon-reload
                systemctl restart ollama || true
                for _ in $(seq 1 60); do
                    ollama_up && break
                    sleep 1
                done
                RUN_OUT=$(ollama_embed_test)
            fi
            if [[ $RUN_OUT != *'"embeddings"'* ]]; then
                warn "Ollama cannot run $EMBED_MODEL: ${RUN_OUT:0:500}"
                if [[ $PROVIDER == ollama ]]; then
                    die "Ollama cannot run models. Check: journalctl -u ollama -n 50"
                fi
            fi
        else
            warn "Could not pull $EMBED_MODEL. Memory falls back to keyword search."
        fi
        if [[ $PROVIDER == ollama ]]; then
            log "Pulling chat model $OLLAMA_MODEL (free, runs on the ${DEVICE^^})"
            ollama pull "$OLLAMA_MODEL" || die "Could not pull $OLLAMA_MODEL."
            log "Loading $OLLAMA_MODEL to test it"
            LOAD_OUT=$(curl -sS --max-time 600 http://127.0.0.1:11434/api/generate \
                -d "{\"model\":\"$OLLAMA_MODEL\",\"keep_alive\":\"5m\"}" 2>&1 || true)
            if [[ $LOAD_OUT != *'"done":true'* ]]; then
                die "Ollama cannot load $OLLAMA_MODEL: ${LOAD_OUT:0:500}"
            fi
            log "Model memory use (PROCESSOR shows the GPU/CPU split):"
            ollama ps || true
        fi
    else
        warn "The Ollama service does not answer on 127.0.0.1:11434. Diagnostics:"
        systemctl status ollama --no-pager -l 2>&1 | tail -n 15 || true
        journalctl -u ollama -n 30 --no-pager 2>&1 || true
        ss -ltnp 2>/dev/null | grep 11434 || echo "(nothing listens on port 11434)"
        if [[ $PROVIDER == ollama ]]; then
            die "Ollama does not start. Fix it (see the log above), then run this installer again."
        fi
        warn "Memory falls back to keyword search."
    fi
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
    if [[ -n $MINIMAX_KEY ]]; then set_conf MINIMAX_API_KEY "$MINIMAX_KEY"; fi
    if [[ -n $OPENROUTER_KEY ]]; then set_conf OPENROUTER_API_KEY "$OPENROUTER_KEY"; fi
    if [[ $PROVIDER_SET -eq 1 || -z $(get_conf GUNDIL_LLM_PROVIDER) ]]; then
        set_conf GUNDIL_LLM_PROVIDER "$PROVIDER"
    fi
    if [[ $OLLAMA_MODEL_SET -eq 1 || -z $(get_conf OLLAMA_CHAT_MODEL) ]]; then
        set_conf OLLAMA_CHAT_MODEL "$OLLAMA_MODEL"
    fi
    if [[ -z $(get_conf OLLAMA_NUM_CTX) ]]; then set_conf OLLAMA_NUM_CTX 4096; fi
    # Replace the old default (openrouter/free) with NVIDIA Nemotron 3 Ultra.
    OLD_OR_MODEL=$(get_conf OPENROUTER_MODEL)
    if [[ $OPENROUTER_MODEL_SET -eq 1 || -z $OLD_OR_MODEL || $OLD_OR_MODEL == openrouter/free ]]; then
        set_conf OPENROUTER_MODEL "$OPENROUTER_MODEL"
    fi
    if ! grep -q '^OPENROUTER_REASONING_EFFORT=' "$CONF_FILE"; then set_conf OPENROUTER_REASONING_EFFORT low; fi
    if ! grep -q '^OPENROUTER_API_KEY=' "$CONF_FILE"; then set_conf OPENROUTER_API_KEY ""; fi
    # Replace a model that MiniMax has retired (abab*, MiniMax-Text-01, MiniMax-M1, MiniMax-M2*).
    OLD_MODEL=$(sed -n 's/^MINIMAX_MODEL=//p' "$CONF_FILE" | tail -1)
    if [[ $MODEL_SET -eq 0 ]] && echo "$OLD_MODEL" | grep -qiE '^(abab.*|MiniMax-(Text-01|M1|M2)([.-].*)?)$'; then
        warn "Model $OLD_MODEL is retired by MiniMax. Changing it to $MODEL."
        MODEL_SET=1
    fi
    if [[ $MODEL_SET -eq 1 ]]; then set_conf MINIMAX_MODEL "$MODEL"; fi
    if [[ $DEVICE_SET -eq 1 || -z $(get_conf GUNDIL_DEVICE) ]]; then set_conf GUNDIL_DEVICE "$DEVICE"; fi
    if [[ $PORT_SET -eq 1 ]]; then set_conf GUNDIL_PORT "$PORT"; fi
    if [[ $BIND_SET -eq 1 ]]; then set_conf GUNDIL_HOST "$BIND"; fi
else
    if [[ $PROVIDER == minimax && -z $MINIMAX_KEY && -t 0 ]]; then
        read -r -s -p "MiniMax API key (Enter to skip): " MINIMAX_KEY; echo
    fi
    if [[ $PROVIDER == openrouter && -z $OPENROUTER_KEY && -t 0 ]]; then
        read -r -s -p "OpenRouter API key (Enter to skip): " OPENROUTER_KEY; echo
    fi
    TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
    log "Writing config $CONF_FILE"
    umask 027
    cat >"$CONF_FILE" <<EOF
# Gundil AI Agent config. Restart after edits: systemctl restart $SERVICE
# Chat model provider: ollama (free, local GPU) | openrouter (free models) | minimax (paid)
GUNDIL_LLM_PROVIDER=$PROVIDER
# Where local models run: gpu | cpu (change with: install.sh --cpu or --gpu)
GUNDIL_DEVICE=$DEVICE
# Ollama: local model. Small models fit the 2 GB GPU: qwen3:1.7b, gemma3:1b, qwen3:0.6b
OLLAMA_CHAT_MODEL=$OLLAMA_MODEL
OLLAMA_NUM_CTX=4096
# OpenRouter: free key at openrouter.ai. Free models end in ":free".
# Default: NVIDIA Nemotron 3 Ultra (free, agentic, reasoning model)
OPENROUTER_API_KEY=$OPENROUTER_KEY
OPENROUTER_MODEL=$OPENROUTER_MODEL
# low | medium | high (empty = model default). Low keeps replies fast and inside max tokens.
OPENROUTER_REASONING_EFFORT=low
# MiniMax (paid)
MINIMAX_API_KEY=$MINIMAX_KEY
MINIMAX_BASE_URL=https://api.minimax.io/v1
MINIMAX_MODEL=$MODEL
# low | medium | high | max (empty = model default)
MINIMAX_REASONING_EFFORT=medium
GUNDIL_MAX_TOKENS=2048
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
Description=Gundil AI Agent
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
case "$PROVIDER" in
    ollama) MODEL_NOW="$OLLAMA_MODEL (local ${DEVICE^^}, free)"; KEY_NAME="" ;;
    openrouter) MODEL_NOW="$(get_conf OPENROUTER_MODEL) (OpenRouter)"; KEY_NAME=OPENROUTER_API_KEY ;;
    *) MODEL_NOW="$(get_conf MINIMAX_MODEL) (MiniMax, paid)"; KEY_NAME=MINIMAX_API_KEY ;;
esac
log "Gundil $(cat "$APP_DIR/VERSION") is running"
cat <<EOF

  Model    : $MODEL_NOW
  Web chat : http://${IP:-<server-ip>}:$PORT_NOW/
  API      : http://${IP:-<server-ip>}:$PORT_NOW/api/chat
  OpenAI   : http://${IP:-<server-ip>}:$PORT_NOW/v1  (model: gundil)
  Token    : $TOKEN_NOW
  Config   : $CONF_FILE
  Logs     : journalctl -u $SERVICE -f
  Uninstall: sudo $APP_DIR/uninstall.sh

EOF
if [[ -n $KEY_NAME && -z $(get_conf "$KEY_NAME") ]]; then
    warn "$KEY_NAME is empty. Set it in $CONF_FILE, then: systemctl restart $SERVICE"
fi
