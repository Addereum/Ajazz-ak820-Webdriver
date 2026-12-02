#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# Uninstaller for the AJAZZ AK820 Linux Tray Companion & local Web Driver service.

set -euo pipefail

PURGE_CONFIG=0
REMOVE_IMAGE=0

usage() {
  cat <<EOF
Usage: $(basename "$0") [OPTIONS]

Remove the AJAZZ AK820 Linux tray companion and local web driver service
(Podman Quadlet, Docker service, or native static server).

Options:
  --purge-config  Also delete ~/.config/ak820/config.json
  --remove-image  Also remove local Podman/Docker image ak820-webdriver:latest
  -h, --help      Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --purge-config) PURGE_CONFIG=1; shift ;;
    --remove-image) REMOVE_IMAGE=1; shift ;;
    -h|--help)      usage; exit 0 ;;
    *)              echo "Unknown option: $1" >&2; usage; exit 1 ;;
  esac
done

echo "==> Stopping systemd user services..."
systemctl --user disable --now ak820-tray.service 2>/dev/null || true
systemctl --user disable --now ak820-webdriver.service 2>/dev/null || true
systemctl --user stop ak820-webdriver.service 2>/dev/null || true

echo "==> Removing installed files..."
rm -f "${HOME}/.config/systemd/user/ak820-tray.service"
rm -f "${HOME}/.config/systemd/user/ak820-webdriver.service"
rm -f "${HOME}/.config/autostart/ak820-tray.desktop"
rm -f "${HOME}/.config/containers/systemd/ak820-webdriver.container"
rm -rf "${HOME}/.local/share/ak820-webdriver"
rm -rf "${HOME}/.local/share/ak820-tray"
rm -f "${HOME}/.local/bin/ak820-tray.py"
rm -f "${HOME}/.local/bin/ak820_hid.py"
rm -f "${HOME}/.local/share/applications/ak820-webdriver.desktop"
rm -f "${HOME}/.local/share/icons/ak820.png"
rm -f "${HOME}/.local/share/icons/hicolor/64x64/apps/ak820-active.png"
rm -f "${HOME}/.local/share/icons/hicolor/64x64/apps/ak820-inactive.png"
rm -f "${HOME}/.local/share/icons/hicolor/scalable/apps/ak820.svg"

systemctl --user daemon-reload
command -v update-desktop-database >/dev/null 2>&1 && \
  update-desktop-database "${HOME}/.local/share/applications" || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && \
  gtk-update-icon-cache -f "${HOME}/.local/share/icons/hicolor" || true

if [[ "${PURGE_CONFIG}" -eq 1 ]]; then
  echo "==> Removing ~/.config/ak820..."
  rm -rf "${HOME}/.config/ak820"
else
  echo "    Kept ~/.config/ak820/config.json (pass --purge-config to delete)"
fi

if [[ "${REMOVE_IMAGE}" -eq 1 ]]; then
  if command -v podman >/dev/null 2>&1; then
    echo "==> Removing Podman image (if present)..."
    podman rmi localhost/ak820-webdriver:latest 2>/dev/null || true
  fi
  if command -v docker >/dev/null 2>&1; then
    echo "==> Removing Docker image (if present)..."
    docker rm -f ak820-webdriver 2>/dev/null || true
    docker rmi ak820-webdriver:latest 2>/dev/null || true
  fi
fi

echo "==> Uninstall complete."
