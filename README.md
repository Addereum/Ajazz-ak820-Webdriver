<div align="center">

<img src="public/icon.svg" alt="AJAZZ AK820 Vector Icon" width="150" />

# AJAZZ AK820 Web Driver + Linux Tray Companion

**Fork of [`jaeef/Ajazz-ak820-Webdriver`](https://github.com/jaeef/Ajazz-ak820-Webdriver) adding an optional Linux system-tray companion, automatic game profile switching, and native Linux packages (`.rpm`, `.deb`, Arch).**

### [Download Linux Releases (.rpm / .deb / Arch)](https://github.com/Addereum/Ajazz-ak820-Webdriver/releases)

<a href="LICENSE"><img alt="license: AGPL v3" src="https://img.shields.io/badge/license-AGPL--3.0-e3b419"></a>
<a href="package.json"><img alt="web driver version 0.4.4" src="https://img.shields.io/badge/web%20driver-0.4.4-5c5f63"></a>
<a href="https://developer.mozilla.org/docs/Web/API/WebHID_API"><img alt="WebHID API" src="https://img.shields.io/badge/WebHID-API-10b981?logo=googlechrome&logoColor=white"></a>
<a href="https://react.dev"><img alt="React 18" src="https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black"></a>
<a href="https://www.typescriptlang.org"><img alt="TypeScript 5.6" src="https://img.shields.io/badge/TypeScript-5.6-3178C6?logo=typescript&logoColor=white"></a>
<a href="https://vite.dev"><img alt="Vite 5" src="https://img.shields.io/badge/Vite-5-646CFF?logo=vite&logoColor=white"></a>

<p align="center">
  <a href="#linux-companion--packages">Linux Companion</a> •
  <a href="#features">Features</a> •
  <a href="#quickstart">Quickstart</a> •
  <a href="#protocol">Protocol</a> •
  <a href="#development">Development</a> •
  <a href="#troubleshooting">Troubleshooting</a>
</p>

</div>

---

This repository is an independent fork of **[Abu Saleh Mohammad Jaeef's](https://github.com/jaeef)** [AJAZZ AK820 Web Driver](https://github.com/jaeef/Ajazz-ak820-Webdriver) (live upstream web app: [ak820-web.vercel.app](https://ak820-web.vercel.app)).

- **Browser WebHID Driver:** Works on **Windows**, **macOS**, and **Linux** in Google Chrome, Microsoft Edge, Opera, Brave, and other modern Chromium browsers using the [WebHID API](https://developer.mozilla.org/docs/Web/API/WebHID_API). When used purely in the browser, no installation or background service is required.
- **Linux Tray Companion & Local Packages (added in this fork):** Adds an optional `systemd --user` system-tray companion (`ak820-tray`) that talks directly to the keyboard over Linux `hidraw`, switches profiles automatically when games launch, and manages a local on-demand instance of the web driver. Installing system packages (`.rpm`, `.deb`, `.pkg.tar.zst`) or `udev` rules requires administrator privileges (`sudo`).

> **Disclaimer:** Independent open-source fork of [`jaeef/Ajazz-ak820-Webdriver`](https://github.com/jaeef/Ajazz-ak820-Webdriver). Neither this fork nor the upstream project is affiliated with or endorsed by AJAZZ.

---

## Linux Companion & Packages

Tested daily on **Fedora 45 Workstation (GNOME)** with a wired EVision AK820 (`0x320F:0x505B`).

### Pre-built Packages (GitHub Releases)

Download the latest package from [Releases](https://github.com/Addereum/Ajazz-ak820-Webdriver/releases). Each package bundles the tray companion, direct `hidraw` driver, translations (`EN`, `DE`, `ES`, `FR`), `udev` rules, `systemd --user` units, and the pre-built static web driver (no Podman, Docker, or Node.js required):

**Fedora / openSUSE / RHEL (`.rpm`):**
```bash
sudo dnf install ./ak820-tray-*.noarch.rpm
```

**Ubuntu / Debian / Mint (`.deb`):**
```bash
sudo apt install ./ak820-tray_*_all.deb
```

**Arch Linux / CachyOS / EndeavourOS (`.pkg.tar.zst`):**
```bash
sudo pacman -U ./ak820-tray-*.pkg.tar.zst
```

Enable and start the tray for your user:
```bash
systemctl --user daemon-reload
systemctl --user enable --now ak820-tray.service
```

### Install from Source (Podman / Docker / Native)

If you prefer installing directly from this repository (with rootless Podman Quadlet, Docker, or a native Node + Python server):

```bash
./contrib/linux-tray/install.sh
```

See [`contrib/linux-tray/README.md`](contrib/linux-tray/README.md) for all installer flags, configuration options, auto game profile rules (arRPC, Steam AppID, Linux processes), and how to contribute new translations.

---

## Features

| Capability | Highlights |
|---|---|
| **Lighting & Effects** | Static colors plus **17 built-in hardware animations** (Wave, Cloud, Breath, Ripple, Spectrum, etc.). Adjustable brightness (0–4), speed (0–4), direction, and random color mode. |
| **Per-Key RGB Canvas** | Click individual keycaps on the interactive 75% on-screen keyboard to paint custom colors into the 128 LED matrix memory slots (`0x400`). |
| **Key Remapping** | Remap any key slot to any standard HID keycode, or restore defaults with one click. Real-time visual keycap badge previews. |
| **Macro Engine** | Assign a hardware text sequence (alphanumeric + space, up to 20 characters) with customizable keystroke delays to any key. |
| **Hardware Options** | Toggle Windows Key Lock, WASD ↔ Arrow Key Swap, and USB Report Polling Rate (1000 Hz, 500 Hz, 250 Hz, 125 Hz). |
| **Profiles** | Save, load, export, and import lighting profiles in your browser (`localStorage`), plus JSON profiles in `~/.config/ak820/config.json` for the Linux tray. |
| **Linux System Tray (Fork)** | Event-driven `systemd` D-Bus tray with direct `hidraw` quick controls, automatic game profile switching (arRPC, Steam AppIDs, `/proc`), pre-game state restore, and live language switching (`EN`, `DE`, `ES`, `FR`). |
| **Demo Mode** | Test the full web interface without hardware connected. Keyboard keypresses simulate audio switch feedback and physical key travel. |

> All keyboard changes are written directly to EEPROM and persist across reboots and unplugging.

## Requirements

| | |
|---|---|
| Browser (Web Driver) | Chrome, Edge 89+, Opera, Brave, or another Chromium browser. Firefox and Safari do not support WebHID. |
| Connection | USB-C cable, keyboard switched to **wired** mode |
| Page origin | HTTPS or `http://localhost` (WebHID requires a secure context) |
| Keyboard | AK820, EVision family (VID `0x320F`, PID `0x505B`), verified. The Sonix family (AK820 Pro) is best-effort. |
| Linux Tray (optional) | Python 3, GTK 3 / Ayatana AppIndicator bindings, `python3-websockets` (for arRPC), and an AppIndicator tray host (e.g. GNOME AppIndicator extension or KDE Plasma). |

## Quickstart

1. Plug in the keyboard and set it to **wired** mode.
2. Open the web app (`http://localhost:5180` if self-hosted, or via **Open Web Driver** in the Linux tray) and click **Connect keyboard**, then select the AK820 in the browser's device chooser.
3. Choose an effect and color, then click **Apply to keyboard** (or press `Ctrl` + `Enter`).

Nothing is sent from the web app until you click Apply. The status bar beside the button highlights pending changes.

## Development

Requires Node.js 18 or newer.

```bash
npm install
npm run dev       # dev server at http://localhost:5180
npm run build     # type-check + production build into dist/
npm run preview   # serve the production build
npm run lint      # type-check only
npm run check     # protocol self-check against vendor captures
```

`npm run check` uses Node's built-in TypeScript type stripping, so it needs Node 22.6+ (or 23+).

Release notes for the upstream web driver live in [`CHANGELOG.md`](CHANGELOG.md).

## Project structure

```
├── index.html                   Vite HTML entry
├── public/                      Static assets (AK820 vector icon, wired keyboard photo)
├── src/                         React + TypeScript WebHID driver
│   ├── main.tsx                 Application entry point
│   ├── App.tsx                  Root state orchestration, navigation and apply pipeline
│   ├── styles.css               Design tokens and component styling
│   ├── components/              UI components
│   └── lib/
│       ├── protocol.ts          64-byte HID packet builders, checksum and bitmask encodings
│       ├── device.ts            WebHIDController and MockController
│       ├── keymap.ts            AK820 75% key matrix geometry and scancode definitions
│       ├── store.ts             Defensive localStorage state persistence & validation
│       ├── hooks.ts             Device hooks and I/O coordination
│       └── types.ts             TypeScript domain interfaces
├── contrib/linux-tray/          Optional Linux tray companion, hidraw driver, i18n, installer & container
├── packaging/                   nFPM definitions and systemd units for .rpm, .deb, and Arch releases
├── scripts/check-protocol.ts    Hardware packet capture verification suite
├── docs/
│   ├── protocol.md              Reverse-engineered AK820 protocol specification
│   ├── legacy-protocol-notes.md Historical research notes on Sonix/Microdia
│   └── RE-HANDOFF.md            Reverse-engineering analysis handoff
└── vercel.json                  Static deployment configuration and security headers
```

## Protocol

Every write is a 64-byte HID output report:

- **Byte 0:** `0x04`.
- **Bytes 1–2:** a 16-bit little-endian checksum over bytes 3–63.
- **Byte 3:** the command.
- **Byte 4:** the length.
- **Bytes 5–6:** the offset.
- **Byte 8 onwards:** the data.

Writes are framed by begin (`01`) and end (`02`) packets. The commands are:

| Command | Purpose |
|---|---|
| `06` | lighting / options block (29 bytes) |
| `0B` | per-key colours |
| `09` | keymap |
| `15` | macro |
| `05`, `07`, `1B`, `03` | reads |

The full spec is in [`docs/protocol.md`](docs/protocol.md).

## Limitations

- One macro slot. The multi-macro layout hasn't been captured yet.
- Remap targets are standard keys only, with no media, mouse or Fn targets yet.
- The TFT screen, clock and image upload belong to the AK820 Pro/Max and aren't supported. For those, see [Beattrey/ajazz-ak820-config](https://github.com/Beattrey/ajazz-ak820-config).

## Troubleshooting

| Symptom | Fix |
|---|---|
| "This browser doesn't support WebHID" | Use Chrome, Edge, Opera, or Brave. |
| The device chooser is empty | Check the cable and wired mode, or try another port. On Linux, install the udev rule in `contrib/linux-tray/99-ajazz-ak820.rules` (included automatically in the `.rpm`/`.deb`/Arch packages). |
| `SecurityError` on connect | The page isn't a secure context. Use HTTPS or `http://localhost` / `http://*.localhost`. |
| Your unit has a different VID/PID | Turn on *Show all HID devices* in Settings and pick it by hand. |

## Credits & Authors

- **Original Web Driver & Protocol Reverse-Engineering:** **[Abu Saleh Mohammad Jaeef](https://github.com/jaeef)** ([`jaeef/Ajazz-ak820-Webdriver`](https://github.com/jaeef/Ajazz-ak820-Webdriver) • [jaeef-portfolio.vercel.app](https://jaeef-portfolio.vercel.app/))
- **Linux Tray Companion, Auto-Profiles & Packaging (this fork):** **[Addereum](https://github.com/Addereum)**

Earlier reverse-engineering work that helped the upstream project:

- [OpenRGB](https://gitlab.com/CalcProgrammer1/OpenRGB): the `EVisionKeyboardController`
- [gohv/EPOMAKER-Ajazz-AK820-Pro](https://github.com/gohv/EPOMAKER-Ajazz-AK820-Pro)
- [TaxMachine/ajazz-keyboard-software-linux](https://github.com/TaxMachine/ajazz-keyboard-software-linux)
- [fpb/ajazz-ak820-pro](https://github.com/fpb/ajazz-ak820-pro)
- [Beattrey/ajazz-ak820-config](https://github.com/Beattrey/ajazz-ak820-config)
- [aar-rafi/aks075-linux](https://github.com/aar-rafi/aks075-linux)

## License

[AGPL-3.0-only](LICENSE) — Original work © Abu Saleh Mohammad Jaeef; fork additions © Addereum.
