#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-only
set -e

if command -v udevadm >/dev/null 2>&1; then
  udevadm control --reload-rules >/dev/null 2>&1 || true
  udevadm trigger --subsystem-match=hidraw >/dev/null 2>&1 || true
fi

if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor >/dev/null 2>&1 || true
fi

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database -q /usr/share/applications >/dev/null 2>&1 || true
fi

cat <<'EOF'
------------------------------------------------------------------------
AJAZZ AK820 Linux Tray Companion installed.

Enable and start the tray service for your user:
  systemctl --user daemon-reload
  systemctl --user enable --now ak820-tray.service

Optional: start the local web driver at login (or let the tray start it on demand):
  systemctl --user enable --now ak820-webdriver.service

On GNOME, make sure the AppIndicator extension is enabled.
------------------------------------------------------------------------
EOF
