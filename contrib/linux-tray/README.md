# AJAZZ AK820 Linux Tray Companion & Local Container

Optional, self-contained Linux desktop companion for the [AJAZZ AK820 Web Driver](../../README.md).
Runs completely isolated from the browser app without modifying any web application code.

> **License:** AGPL-3.0-only (same as the main repository).

## Features

- **System-tray quick controls** via Linux `hidraw` (no browser required, never holds an exclusive lock so WebHID continues to work):
  - Lighting profiles, brightness (`0–4`), static quick colors, rainbow toggle, and all 19 hardware effects
  - Hardware toggles: **Windows Key Lock (Win-Lock)**, **WASD ↔ Arrow swap**, and **USB polling rate** (`1000 / 500 / 250 / 125 Hz`)
  - Preserves firmware-owned bytes via read-modify-write (`CMD 0x05` → `CMD 0x06`)
- **Automatic game profile switching** (toggleable in the tray):
  - **arRPC** (`ws://127.0.0.1:1337`) for Discord Rich Presence / Vesktop users
  - **Steam AppIDs** (detects `SteamLaunch AppId=<id>` for both native Linux and Proton Steam games)
  - **Linux process matching** (`/proc/<pid>/cmdline` substring match)
  - Automatically saves the pre-game keyboard state (`"return_to": "previous"`) and restores it when the game closes
- **Self-hosted rootless Podman container (Quadlet)**:
  - Multi-stage `node:22-alpine` → `nginx:alpine` build served locally on `http://localhost:5180`
  - Managed via `systemd --user` (`ak820-webdriver.service`) and started on demand from the tray

## Dependencies

### Fedora (tested on Fedora 45 Workstation / GNOME)
```bash
sudo dnf install podman python3-gobject gtk3 libayatana-appindicator-gtk3 \
  gnome-shell-extension-appindicator python3-websockets python3-pillow
```
*(Enable the **AppIndicator and KStatusNotifierItem Support** GNOME extension if not already active.)*

### Ubuntu / Debian
```bash
sudo apt install podman python3-gi gir1.2-gtk-3.0 \
  gir1.2-ayatanaappindicator3-0.1 python3-websockets python3-pil
```

### Arch Linux
```bash
sudo pacman -S podman python-gobject gtk3 libayatana-appindicator \
  python-websockets python-pillow
```

## Installation

From the repository root:

```bash
chmod +x contrib/linux-tray/install.sh contrib/linux-tray/uninstall.sh
./contrib/linux-tray/install.sh
```

### Useful flags
- `./contrib/linux-tray/install.sh --tray-only` — install only the tray companion (no Podman container)
- `./contrib/linux-tray/install.sh --container-only` — install only the local Podman Quadlet web driver
- `./contrib/linux-tray/install.sh --port 5180 --url http://localhost:5180` — customize port / URL
- `./contrib/linux-tray/install.sh --install-udev` — also install `99-ajazz-ak820.rules` to `/etc/udev/rules.d/`

### Permissions (udev)
Most modern systemd distributions (including Fedora) automatically grant the active session user access to keyboard `hidraw` nodes via `uaccess`. If your distro does not, pass `--install-udev` or install [99-ajazz-ak820.rules](99-ajazz-ak820.rules) manually:

```bash
sudo cp contrib/linux-tray/99-ajazz-ak820.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules && sudo udevadm trigger --subsystem-match=hidraw
```

## Configuration

User configuration lives at `~/.config/ak820/config.json` (created from [config.example.json](config.example.json) on first run, never overwritten on reinstall).
You can open and live-reload it directly from the tray under **Profiles → Open Config / Reload Config**.

### Auto-profile rules

Each entry in `"rules"` matches a running game using any combination of:

| Field | Matches against | Example |
|---|---|---|
| `match` | arRPC activity `name`/`details` (case-insensitive substring, or `"*"` for any game) | `"Minecraft"` |
| `application_id` | Discord / arRPC `application_id` | `"1158877933042143272"` |
| `steam_appid` | Running Steam game AppID (native Linux & Proton) | `730` |
| `process` | Substring of any running process in `/proc/*/cmdline` | `"linuxsteamrt64/cs2"` |

Example:
```json
{
  "name": "Counter-Strike 2",
  "match": "Counter-Strike",
  "application_id": "1158877933042143272",
  "steam_appid": 730,
  "process": "linuxsteamrt64/cs2",
  "profile": "Competitive (Cyan + WinLock)"
}
```

When an unmatched game is running, the tray status line shows the detected arRPC name or Steam AppID so you can copy it straight into `config.json`.

> **Tip for arRPC + native Linux games (e.g. CS2):** Discord's `detectable.json` shipped with arRPC often lists only Windows `.exe` binaries (e.g. `win64/cs2.exe`). The tray's `steam_appid` and `process` rules work regardless of arRPC's database.

## Service Management

```bash
systemctl --user status ak820-tray.service
systemctl --user status ak820-webdriver.service
journalctl --user -u ak820-tray.service -f
```

## Uninstall

```bash
./contrib/linux-tray/uninstall.sh
# Optional: also delete config and local container image
./contrib/linux-tray/uninstall.sh --purge-config --remove-image
```
