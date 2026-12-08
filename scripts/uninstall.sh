#!/usr/bin/env bash
# Gundil AI Agent uninstaller. Keeps config and data unless --purge is given.
set -euo pipefail

APP_DIR=/opt/gundil
CONF_DIR=/etc/gundil
DATA_DIR=/var/lib/gundil
SERVICE=gundil
SVC_USER=gundil

PURGE=0
REMOVE_OLLAMA=0
YES=0

usage() {
    cat <<EOF
Usage: sudo ./scripts/uninstall.sh [options]

Options:
  --purge          Also delete config ($CONF_DIR) and memory database ($DATA_DIR)
  --remove-ollama  Also remove Ollama and its models
  -y, --yes        Do not ask for confirmation
  -h, --help       Show this help
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --purge) PURGE=1; shift ;;
        --remove-ollama) REMOVE_OLLAMA=1; shift ;;
        -y|--yes) YES=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "Unknown option: $1" >&2; usage; exit 1 ;;
    esac
done

log() { printf '\033[1;32m==>\033[0m %s\n' "$*"; }
[[ $EUID -eq 0 ]] || { echo "Run as root: sudo $0" >&2; exit 1; }

if [[ $YES -eq 0 ]]; then
    echo "This removes the Gundil service and $APP_DIR."
    if [[ $PURGE -eq 1 ]]; then echo "It ALSO DELETES $CONF_DIR and $DATA_DIR (all memory)."; fi
    if [[ $REMOVE_OLLAMA -eq 1 ]]; then echo "It ALSO removes Ollama and its models."; fi
    read -r -p "Continue? [y/N] " ans
    [[ $ans == [yY]* ]] || { echo "Cancelled."; exit 0; }
fi

log "Stopping service"
systemctl disable --now "$SERVICE" >/dev/null 2>&1 || true
rm -f "/etc/systemd/system/$SERVICE.service"
systemctl daemon-reload

log "Removing $APP_DIR"
rm -rf "$APP_DIR"

if [[ $PURGE -eq 1 ]]; then
    log "Deleting config and data"
    rm -rf "$CONF_DIR" "$DATA_DIR"
    userdel "$SVC_USER" 2>/dev/null || true
else
    log "Kept $CONF_DIR and $DATA_DIR. Use --purge to delete them."
fi

if [[ $REMOVE_OLLAMA -eq 1 ]]; then
    log "Removing Ollama"
    systemctl disable --now ollama >/dev/null 2>&1 || true
    rm -f /etc/systemd/system/ollama.service
    rm -rf /etc/systemd/system/ollama.service.d
    systemctl daemon-reload
    rm -f "$(command -v ollama 2>/dev/null || echo /usr/local/bin/ollama)"
    rm -rf /usr/local/lib/ollama /usr/share/ollama
    userdel ollama 2>/dev/null || true
    groupdel ollama 2>/dev/null || true
fi

log "Gundil is uninstalled."
