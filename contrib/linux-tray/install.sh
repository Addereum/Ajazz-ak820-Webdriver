#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
# Installer for the AJAZZ AK820 Linux Tray Companion & optional local Web Driver
# (supports Podman Quadlet, Docker, or a native static build without containers).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

INSTALL_TRAY=1
INSTALL_WEB=1
INSTALL_UDEV=0
RUNTIME="auto"
PORT=5180
WEB_URL=""

usage() {
  cat <<EOF
Usage: $(basename "$0") [OPTIONS]

Install the AJAZZ AK820 Linux tray companion and/or local web driver service.

Options:
  --runtime MODE    Web driver runtime: auto, podman, docker, or native (default: auto)
                    auto picks: podman -> docker -> native (Node build + Python server)
  --tray-only       Install only the system-tray companion (skip local web driver)
  --web-only        Install only the local web driver service (alias: --container-only)
  --port PORT       Local port for the web driver (default: 5180)
  --url URL         URL opened by the tray/launcher (default: http://localhost:PORT)
  --install-udev    Install udev hidraw permissions to /etc/udev/rules.d/ (uses sudo)
  -h, --help        Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --runtime)                    RUNTIME="$2"; shift 2 ;;
    --tray-only)                  INSTALL_WEB=0; shift ;;
    --web-only|--container-only)  INSTALL_TRAY=0; shift ;;
    --port)                       PORT="$2"; shift 2 ;;
    --url)                        WEB_URL="$2"; shift 2 ;;
    --install-udev)               INSTALL_UDEV=1; shift ;;
    -h|--help)                    usage; exit 0 ;;
    *)                            echo "Unknown option: $1" >&2; usage; exit 1 ;;
  esac
done

case "${RUNTIME}" in
  auto|podman|docker|native) ;;
  *) echo "Error: Invalid --runtime '${RUNTIME}'. Expected: auto, podman, docker, or native." >&2; exit 1 ;;
esac

if [[ -z "${WEB_URL}" ]]; then
  WEB_URL="http://localhost:${PORT}"
fi

resolve_runtime() {
  if [[ "${RUNTIME}" != "auto" ]]; then
    echo "${RUNTIME}"
    return
  fi
  if command -v podman >/dev/null 2>&1; then
    echo "podman"
  elif command -v docker >/dev/null 2>&1; then
    echo "docker"
  elif command -v npm >/dev/null 2>&1 && command -v python3 >/dev/null 2>&1; then
    echo "native"
  else
    echo "none"
  fi
}

echo "==> AJAZZ AK820 Linux Companion Installer"

if [[ "${INSTALL_UDEV}" -eq 1 ]]; then
  echo "==> Installing udev rule to /etc/udev/rules.d/99-ajazz-ak820.rules..."
  sudo install -m 0644 "${SCRIPT_DIR}/99-ajazz-ak820.rules" /etc/udev/rules.d/99-ajazz-ak820.rules
  sudo udevadm control --reload-rules
  sudo udevadm trigger --subsystem-match=hidraw
fi

if [[ "${INSTALL_WEB}" -eq 1 ]]; then
  SELECTED_RUNTIME="$(resolve_runtime)"
  echo "==> Selected web driver runtime: ${SELECTED_RUNTIME}"

  # Clean up conflicting unit definitions from a previous runtime
  systemctl --user stop ak820-webdriver.service 2>/dev/null || true

  case "${SELECTED_RUNTIME}" in
    podman)
      if ! command -v podman >/dev/null 2>&1; then
        echo "Error: podman not found. Try --runtime docker, --runtime native, or --tray-only." >&2
        exit 1
      fi

      rm -f "${HOME}/.config/systemd/user/ak820-webdriver.service"

      echo "==> Building rootless Podman image (localhost/ak820-webdriver:latest)..."
      podman build \
        -t localhost/ak820-webdriver:latest \
        -f "${SCRIPT_DIR}/container/Containerfile" \
        "${REPO_ROOT}"

      echo "==> Installing Podman Quadlet unit (~/.config/containers/systemd/ak820-webdriver.container)..."
      mkdir -p "${HOME}/.config/containers/systemd"
      cat <<EOF > "${HOME}/.config/containers/systemd/ak820-webdriver.container"
[Unit]
Description=AJAZZ AK820 Web Driver Container (Podman)
After=network-online.target

[Container]
Image=localhost/ak820-webdriver:latest
ContainerName=ak820-webdriver
PublishPort=127.0.0.1:${PORT}:80

[Install]
WantedBy=default.target
EOF
      systemctl --user daemon-reload
      systemctl --user restart ak820-webdriver.service
      ;;

    docker)
      if ! command -v docker >/dev/null 2>&1; then
        echo "Error: docker not found. Try --runtime podman, --runtime native, or --tray-only." >&2
        exit 1
      fi
      if ! docker info >/dev/null 2>&1; then
        echo "Error: Cannot talk to the Docker daemon as $(whoami)." >&2
        echo "       Make sure Docker is running and your user is in the 'docker' group:" >&2
        echo "         sudo usermod -aG docker \$USER   (then log out and back in)" >&2
        exit 1
      fi

      DOCKER_BIN="$(command -v docker)"
      rm -f "${HOME}/.config/containers/systemd/ak820-webdriver.container"

      echo "==> Building Docker image (ak820-webdriver:latest)..."
      "${DOCKER_BIN}" build \
        -t ak820-webdriver:latest \
        -f "${SCRIPT_DIR}/container/Containerfile" \
        "${REPO_ROOT}"

      echo "==> Installing systemd user service (~/.config/systemd/user/ak820-webdriver.service)..."
      mkdir -p "${HOME}/.config/systemd/user"
      cat <<EOF > "${HOME}/.config/systemd/user/ak820-webdriver.service"
[Unit]
Description=AJAZZ AK820 Web Driver Container (Docker)
After=network-online.target

[Service]
ExecStartPre=-${DOCKER_BIN} rm -f ak820-webdriver
ExecStart=${DOCKER_BIN} run --rm --name ak820-webdriver -p 127.0.0.1:${PORT}:80 ak820-webdriver:latest
ExecStop=-${DOCKER_BIN} stop ak820-webdriver
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
EOF
      systemctl --user daemon-reload
      systemctl --user enable --now ak820-webdriver.service
      systemctl --user restart ak820-webdriver.service
      ;;

    native)
      if ! command -v npm >/dev/null 2>&1 || ! command -v python3 >/dev/null 2>&1; then
        echo "Error: Native runtime requires Node.js (npm) and python3." >&2
        exit 1
      fi

      PYTHON_BIN="$(command -v python3)"
      DIST_DEST="${HOME}/.local/share/ak820-webdriver/dist"
      rm -f "${HOME}/.config/containers/systemd/ak820-webdriver.container"

      echo "==> Building static production bundle with npm..."
      (cd "${REPO_ROOT}" && npm ci && npm run build)

      rm -rf "${DIST_DEST}"
      mkdir -p "$(dirname "${DIST_DEST}")"
      cp -r "${REPO_ROOT}/dist" "${DIST_DEST}"

      echo "==> Installing native systemd user service (~/.config/systemd/user/ak820-webdriver.service)..."
      mkdir -p "${HOME}/.config/systemd/user"
      cat <<EOF > "${HOME}/.config/systemd/user/ak820-webdriver.service"
[Unit]
Description=AJAZZ AK820 Web Driver (Local Static Server)
After=network-online.target

[Service]
ExecStart=${PYTHON_BIN} -m http.server ${PORT} --bind 127.0.0.1 --directory ${DIST_DEST}
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
EOF
      systemctl --user daemon-reload
      systemctl --user enable --now ak820-webdriver.service
      systemctl --user restart ak820-webdriver.service
      ;;

    none)
      echo "Error: Neither podman, docker, nor npm+python3 found." >&2
      echo "       Install one of them or re-run with --tray-only." >&2
      exit 1
      ;;
  esac

  echo "==> Creating desktop launcher (~/.local/share/applications/ak820-webdriver.desktop)..."
  mkdir -p "${HOME}/.local/share/icons" "${HOME}/.local/share/applications"
  cp "${REPO_ROOT}/public/icon-512.png" "${HOME}/.local/share/icons/ak820.png"
  cat <<EOF > "${HOME}/.local/share/applications/ak820-webdriver.desktop"
[Desktop Entry]
Version=1.0
Type=Application
Name=AJAZZ AK820 Web Driver
Comment=WebHID Driver for AJAZZ AK820 Mechanical Keyboard
Exec=xdg-open ${WEB_URL}
Icon=${HOME}/.local/share/icons/ak820.png
Terminal=false
Categories=Utility;Settings;HardwareSettings;
EOF
  command -v update-desktop-database >/dev/null 2>&1 && \
    update-desktop-database "${HOME}/.local/share/applications" || true

  echo "    Web driver running at ${WEB_URL} (runtime: ${SELECTED_RUNTIME})"
fi

if [[ "${INSTALL_TRAY}" -eq 1 ]]; then
  echo "==> Checking Python / GTK / AppIndicator dependencies..."
  python3 -c "
import gi
gi.require_version('Gtk', '3.0')
try:
    gi.require_version('AyatanaAppIndicator3', '0.1')
    from gi.repository import AyatanaAppIndicator3
except ValueError:
    gi.require_version('AppIndicator3', '0.1')
    from gi.repository import AppIndicator3
" || {
    echo "Error: Missing Python GTK3 / AppIndicator3 bindings." >&2
    echo "  Fedora:        sudo dnf install python3-gobject gtk3 libayatana-appindicator-gtk3 gnome-shell-extension-appindicator python3-websockets python3-pillow" >&2
    echo "  Ubuntu/Debian: sudo apt install python3-gi gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1 python3-websockets python3-pil" >&2
    echo "  Arch Linux:    sudo pacman -S python-gobject gtk3 libayatana-appindicator python-websockets python-pillow" >&2
    exit 1
  }

  echo "==> Installing tray scripts and locale files..."
  mkdir -p "${HOME}/.local/bin" "${HOME}/.local/share/ak820-tray/locales"
  install -m 0755 "${SCRIPT_DIR}/ak820_hid.py" "${HOME}/.local/bin/ak820_hid.py"
  install -m 0755 "${SCRIPT_DIR}/ak820-tray.py" "${HOME}/.local/bin/ak820-tray.py"
  cp -f "${SCRIPT_DIR}"/locales/*.json "${HOME}/.local/share/ak820-tray/locales/"

  echo "==> Installing hicolor tray icons..."
  ICON_DIR="${HOME}/.local/share/icons/hicolor/64x64/apps"
  SCALABLE_DIR="${HOME}/.local/share/icons/hicolor/scalable/apps"
  mkdir -p "${ICON_DIR}" "${SCALABLE_DIR}"
  cp "${REPO_ROOT}/public/icon.svg" "${SCALABLE_DIR}/ak820.svg"

  python3 - "${REPO_ROOT}/public/icon-512.png" "${ICON_DIR}" <<'PYEOF'
import shutil, sys
src, out_dir = sys.argv[1], sys.argv[2]
try:
    from PIL import Image, ImageDraw, ImageOps
    img = Image.open(src).convert("RGBA")
    w, h = img.size

    active = img.copy()
    ImageDraw.Draw(active).ellipse(
        [w - 140, h - 140, w - 20, h - 20],
        fill=(46, 204, 113, 255),
        outline=(255, 255, 255, 255),
        width=16,
    )
    active.resize((64, 64), Image.Resampling.LANCZOS).save(f"{out_dir}/ak820-active.png")

    gray = ImageOps.grayscale(img.convert("RGB"))
    alpha = img.split()[3].point(lambda p: int(p * 0.45))
    inactive = Image.merge("RGBA", (gray, gray, gray, alpha))
    ImageDraw.Draw(inactive).ellipse(
        [w - 140, h - 140, w - 20, h - 20],
        fill=(231, 76, 60, 255),
        outline=(255, 255, 255, 255),
        width=16,
    )
    inactive.resize((64, 64), Image.Resampling.LANCZOS).save(f"{out_dir}/ak820-inactive.png")
except ImportError:
    shutil.copyfile(src, f"{out_dir}/ak820-active.png")
    shutil.copyfile(src, f"{out_dir}/ak820-inactive.png")
PYEOF

  command -v gtk-update-icon-cache >/dev/null 2>&1 && \
    gtk-update-icon-cache -f "${HOME}/.local/share/icons/hicolor" || true

  echo "==> Ensuring configuration exists (~/.config/ak820/config.json)..."
  mkdir -p "${HOME}/.config/ak820"
  if [[ ! -f "${HOME}/.config/ak820/config.json" ]]; then
    python3 - "${SCRIPT_DIR}/config.example.json" "${HOME}/.config/ak820/config.json" "${WEB_URL}" <<'PYEOF'
import json, sys
src, dst, url = sys.argv[1], sys.argv[2], sys.argv[3]
with open(src, "r", encoding="utf-8") as f:
    cfg = json.load(f)
cfg.setdefault("web", {})["url"] = url
with open(dst, "w", encoding="utf-8") as f:
    json.dump(cfg, f, indent=2)
PYEOF
  else
    echo "    Keeping existing ~/.config/ak820/config.json"
  fi

  echo "==> Installing systemd user service (~/.config/systemd/user/ak820-tray.service)..."
  mkdir -p "${HOME}/.config/systemd/user"
  rm -f "${HOME}/.config/autostart/ak820-tray.desktop"
  cat <<EOF > "${HOME}/.config/systemd/user/ak820-tray.service"
[Unit]
Description=AJAZZ AK820 Tray Indicator
PartOf=graphical-session.target
After=graphical-session.target

[Service]
ExecStart=/usr/bin/python3 ${HOME}/.local/bin/ak820-tray.py
Restart=on-failure
RestartSec=3

[Install]
WantedBy=graphical-session.target
EOF

  systemctl --user daemon-reload
  systemctl --user enable --now ak820-tray.service
  systemctl --user restart ak820-tray.service
fi

echo "==> Done!"
