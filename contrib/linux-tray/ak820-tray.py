#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""
Linux desktop system-tray companion for the AJAZZ AK820 Web Driver.

Features:
- Direct Linux hidraw quick controls (lighting modes, colors, brightness,
  Win-Lock, WASD/Arrow swap, USB polling rate) without blocking WebHID.
- Automatic game profile switching via arRPC (ws://127.0.0.1:1337),
  Steam AppIDs, and local Linux process matching.
- On-demand management of the optional local web driver service
  (Podman Quadlet, Docker, or native static server).
- Community-translatable UI via JSON locale files (default: English,
  auto-detects system locale, live language switching from the tray).
"""

import asyncio
import glob
import json
import locale
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse

import gi

gi.require_version("Gtk", "3.0")
try:
    gi.require_version("AyatanaAppIndicator3", "0.1")
    from gi.repository import AyatanaAppIndicator3 as AppIndicator
except ValueError:
    gi.require_version("AppIndicator3", "0.1")
    from gi.repository import AppIndicator3 as AppIndicator

from gi.repository import Gio, GLib, Gtk

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)
from ak820_hid import (
    AK820Device,
    MODES,
    MODE_CUSTOM,
    MODE_NAMES,
    MODE_STATIC,
    PID_DEFAULT,
    POLLING_RATES,
    QUICK_COLORS,
    VID_DEFAULT,
    parse_usb_id,
)

ICON_THEME_PATH = os.path.expanduser("~/.local/share/icons")
ICON_ACTIVE = "ak820-active"
ICON_INACTIVE = "ak820-inactive"

CONFIG_DIR = os.path.expanduser("~/.config/ak820")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")

LOCALE_SEARCH_DIRS = [
    "/usr/share/ak820-tray/locales",
    os.path.join(SCRIPT_DIR, "locales"),
    os.path.expanduser("~/.local/share/ak820-tray/locales"),
    os.path.join(CONFIG_DIR, "locales"),
]

# Minimal built-in English fallback if locales/en.json is missing
FALLBACK_STRINGS: Dict[str, str] = {
    "_name": "English",
    "status.kb_checking": "AK820: Checking keyboard...",
    "status.kb_connected": "AK820: Connected",
    "status.kb_disconnected": "AK820: Disconnected",
    "status.kb_summary": "AK820: {mode} • {brightness}%{profile}",
    "status.auto_connecting": "Auto-Profiles: Connecting...",
    "status.auto_active": "Auto-Profile: {game} → {profile}",
    "status.arrpc_game": "arRPC: {game} ({state})",
    "status.steam_game": "Steam AppID {appid} ({state})",
    "status.arrpc_offline": "arRPC: Offline • Process scan active",
    "status.arrpc_idle": "arRPC: Connected (Idle)",
    "status.paused": "paused",
    "status.no_rule": "no rule",
    "status.web_checking": "Web Service: Checking...",
    "status.web_running": "Web Service: ● Running ({port})",
    "status.web_stopped": "Web Service: ○ Stopped",
    "status.web_starting": "Web Service: Starting...",
    "status.web_stopping": "Web Service: Stopping...",
    "status.web_restarting": "Web Service: Restarting...",
    "menu.profiles": "Profiles",
    "menu.open_config": "Open Config (config.json)",
    "menu.reload_config": "Reload Config",
    "menu.auto_profiles": "Auto Game Profiles (arRPC / Steam)",
    "menu.lighting": "Lighting",
    "menu.brightness": "Brightness",
    "menu.brightness_off": "0 — Off",
    "menu.quick_color": "Quick Color (Static)",
    "menu.toggle_rainbow": "Toggle Rainbow Mode",
    "menu.effect": "Effect",
    "menu.hardware": "Hardware Options",
    "menu.win_lock": "Windows Key Lock (Win-Lock)",
    "menu.wasd_swap": "Swap WASD ↔ Arrow Keys",
    "menu.polling_rate": "USB Polling Rate",
    "menu.refresh_kb": "Refresh Keyboard State",
    "menu.language": "Language",
    "menu.language_auto": "Auto (System)",
    "menu.open_web": "Open Web Driver",
    "menu.web_service": "Web Service",
    "menu.service_start": "Start Service",
    "menu.service_stop": "Stop Service",
    "menu.service_restart": "Restart Service",
    "menu.quit": "Quit Tray",
    "mode.static": "Normal (Static)",
    "mode.custom": "Custom (Per-Key)",
    "icon.running": "AK820 Web Service running",
    "icon.stopped": "AK820 Web Service stopped",
}

DEFAULT_CONFIG: Dict[str, Any] = {
    "language": "auto",
    "device": {
        "vid": "0x320f",
        "pid": "0x505b",
    },
    "web": {
        "url": "http://localhost:5180",
        "service_name": "ak820-webdriver.service",
        "auto_start": True,
    },
    "arrpc": {
        "enabled": True,
        "ws_url": "ws://127.0.0.1:1337",
        "return_to": "previous",
    },
    "profiles": {
        "Desktop": {
            "mode": "Roll",
            "color": "#FF0000",
            "brightness": 4,
            "speed": 3,
            "rainbow": False,
            "win_lock": False,
            "wasd_swap": False,
            "polling_rate": 0,
        },
        "Gaming (Red + WinLock)": {
            "mode": "Normal",
            "color": "#FF0000",
            "brightness": 4,
            "rainbow": False,
            "win_lock": True,
            "wasd_swap": False,
            "polling_rate": 0,
        },
        "Competitive (Cyan + WinLock)": {
            "mode": "Normal",
            "color": "#0099FF",
            "brightness": 4,
            "rainbow": False,
            "win_lock": True,
            "wasd_swap": False,
            "polling_rate": 0,
        },
        "Chill (Breath)": {
            "mode": "Breath",
            "color": "#5E01D2",
            "brightness": 2,
            "speed": 3,
            "rainbow": True,
            "win_lock": False,
            "wasd_swap": False,
        },
        "Night / Off": {
            "brightness": 0,
            "win_lock": False,
        },
    },
    "rules": [],
}


class I18n:
    """Loads JSON translation files from locales/ with automatic fallback to English."""

    def __init__(self) -> None:
        self.catalogs: Dict[str, Dict[str, str]] = {"en": dict(FALLBACK_STRINGS)}
        self.active_lang: str = "en"
        self.reload()

    def reload(self) -> None:
        self.catalogs = {"en": dict(FALLBACK_STRINGS)}
        for directory in LOCALE_SEARCH_DIRS:
            if not os.path.isdir(directory):
                continue
            for path in sorted(glob.glob(os.path.join(directory, "*.json"))):
                code = os.path.splitext(os.path.basename(path))[0].lower()
                if not code:
                    continue
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    if isinstance(data, dict):
                        base = self.catalogs.get(code, {})
                        for k, v in data.items():
                            if isinstance(k, str) and isinstance(v, str):
                                base[k] = v
                        self.catalogs[code] = base
                except Exception as exc:
                    print(f"[ak820-tray] Failed to load locale {path}: {exc}", flush=True)

    @staticmethod
    def detect_system_lang() -> str:
        for env_key in ("LC_ALL", "LC_MESSAGES", "LANG"):
            val = os.environ.get(env_key, "").strip()
            if val and val.upper() not in ("C", "POSIX"):
                return val.split(".")[0].split("_")[0].split("-")[0].lower()
        try:
            loc = locale.getlocale()[0]
            if loc:
                return loc.split("_")[0].split("-")[0].lower()
        except Exception:
            pass
        return "en"

    def set_language(self, setting: str) -> str:
        code = (setting or "auto").strip().lower()
        if code == "auto":
            detected = self.detect_system_lang()
            self.active_lang = detected if detected in self.catalogs else "en"
        elif code in self.catalogs:
            self.active_lang = code
        else:
            self.active_lang = "en"
        return self.active_lang

    def available_languages(self) -> List[Tuple[str, str]]:
        items: List[Tuple[str, str]] = []
        for code in sorted(self.catalogs.keys()):
            name = self.catalogs[code].get("_name", code.upper())
            items.append((code, name))
        # Always list English first for quick orientation
        items.sort(key=lambda pair: (0 if pair[0] == "en" else 1, pair[1].lower()))
        return items

    def t(self, key: str, default: Optional[str] = None, **kwargs: Any) -> str:
        en_cat = self.catalogs.get("en", FALLBACK_STRINGS)
        cur_cat = self.catalogs.get(self.active_lang, en_cat)
        template = cur_cat.get(key) or en_cat.get(key) or (default if default is not None else key)
        if not kwargs:
            return template
        try:
            return template.format(**kwargs)
        except Exception:
            fallback = en_cat.get(key, template)
            try:
                return fallback.format(**kwargs)
            except Exception:
                return fallback


class AK820Tray:
    def __init__(self) -> None:
        self.i18n = I18n()
        self.config: Dict[str, Any] = {}
        self.device = AK820Device()
        self.load_config()

        # Live UI & hardware state
        self._updating_ui = False
        self._last_ui_sig: Optional[Tuple[Any, ...]] = None
        self.service_active = False
        self._dbus_conn: Optional[Gio.DBusConnection] = None
        self._dbus_sub_id: Optional[int] = None
        self._systemd_unit_path: Optional[str] = None
        self.kb_path: Optional[str] = None
        self.kb_state: Optional[Dict[str, Any]] = None
        self.active_profile_name: Optional[str] = None

        # arRPC & local process state
        self.arrpc_connected = False
        self.arrpc_activities: Dict[str, Dict[str, Any]] = {}
        self.proc_cmdlines: List[str] = []
        self.proc_steam_appids: Set[int] = set()
        self.matched_profile: Optional[str] = None
        self.matched_game: Optional[str] = None
        self.pre_game_block: Optional[bytes] = None
        self._state_lock = threading.Lock()
        self._eval_lock = threading.Lock()
        self._monitor_wakeup = threading.Event()
        self._stop_event = threading.Event()

        # AppIndicator setup
        self.indicator = AppIndicator.Indicator.new(
            "ak820-tray",
            ICON_ACTIVE,
            AppIndicator.IndicatorCategory.HARDWARE,
        )
        if os.path.exists(os.path.join(ICON_THEME_PATH, "hicolor", "64x64", "apps", f"{ICON_ACTIVE}.png")):
            self.indicator.set_icon_theme_path(ICON_THEME_PATH)
        self.indicator.set_status(AppIndicator.IndicatorStatus.ACTIVE)
        self.indicator.set_title("AJAZZ AK820 Web Driver")

        self.menu = Gtk.Menu()
        self.profile_menu_items: Dict[str, Gtk.MenuItem] = {}
        self.brightness_items: Dict[int, Gtk.MenuItem] = {}
        self.mode_items: Dict[int, Gtk.MenuItem] = {}
        self.polling_items: Dict[int, Gtk.MenuItem] = {}
        self.language_items: Dict[str, Gtk.MenuItem] = {}
        self.build_menu()
        self.indicator.set_menu(self.menu)

        # Event-driven systemd D-Bus watcher (zero systemctl subprocess polling)
        self._init_systemd_dbus()

        # Single reusable background monitor thread (HID hotplug + UID-filtered /proc scan)
        self.monitor_thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self.monitor_thread.start()

        # Background arRPC listener thread
        self.arrpc_thread = threading.Thread(target=self._run_arrpc_loop, daemon=True)
        self.arrpc_thread.start()

    def t(self, key: str, default: Optional[str] = None, **kwargs: Any) -> str:
        return self.i18n.t(key, default=default, **kwargs)

    def mode_label(self, mode_id: int) -> str:
        if mode_id == MODE_STATIC:
            return self.t("mode.static")
        if mode_id == MODE_CUSTOM:
            return self.t("mode.custom")
        return MODE_NAMES.get(mode_id, f"Mode {mode_id}")

    # ------------------------------------------------------------------
    # Configuration helpers
    # ------------------------------------------------------------------
    def load_config(self) -> None:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        if not os.path.exists(CONFIG_PATH):
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(DEFAULT_CONFIG, f, indent=2)
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError("Config root must be a JSON object")
            self.config = data
        except Exception as exc:
            print(f"[ak820-tray] Failed to load {CONFIG_PATH}: {exc}", flush=True)
            if not self.config:
                self.config = json.loads(json.dumps(DEFAULT_CONFIG))

        self.i18n.reload()
        self.i18n.set_language(self.language_setting)

        dev_cfg = self.config.get("device", {})
        vid = parse_usb_id(dev_cfg.get("vid"), VID_DEFAULT)
        pid = parse_usb_id(dev_cfg.get("pid"), PID_DEFAULT)
        self.device.set_ids(vid, pid)

    def save_config(self) -> None:
        try:
            os.makedirs(CONFIG_DIR, exist_ok=True)
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(self.config, f, indent=2, ensure_ascii=False)
        except Exception as exc:
            print(f"[ak820-tray] Failed to save config: {exc}", flush=True)

    @property
    def language_setting(self) -> str:
        return str(self.config.get("language", "auto")).strip().lower() or "auto"

    @property
    def web_url(self) -> str:
        return str(self.config.get("web", {}).get("url", "http://localhost:5180"))

    @property
    def web_service_name(self) -> str:
        return str(self.config.get("web", {}).get("service_name", "ak820-webdriver.service"))

    @property
    def web_auto_start(self) -> bool:
        return bool(self.config.get("web", {}).get("auto_start", True))

    @property
    def web_host_port(self) -> Tuple[str, int]:
        parsed = urlparse(self.web_url)
        host = parsed.hostname or "127.0.0.1"
        if host == "localhost":
            host = "127.0.0.1"
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        return host, port

    @property
    def auto_profiles_enabled(self) -> bool:
        return bool(self.config.get("arrpc", {}).get("enabled", True))

    # ------------------------------------------------------------------
    # Menu construction
    # ------------------------------------------------------------------
    def build_menu(self) -> None:
        self._updating_ui = True
        self._last_ui_sig = None
        try:
            for child in self.menu.get_children():
                self.menu.remove(child)

            # Status header
            self.item_kb_status = Gtk.MenuItem(label=self.t("status.kb_checking"))
            self.item_kb_status.set_sensitive(False)
            self.menu.append(self.item_kb_status)

            self.item_arrpc_status = Gtk.MenuItem(label=self.t("status.auto_connecting"))
            self.item_arrpc_status.set_sensitive(False)
            self.menu.append(self.item_arrpc_status)

            self.item_web_status = Gtk.MenuItem(label=self.t("status.web_checking"))
            self.item_web_status.set_sensitive(False)
            self.menu.append(self.item_web_status)

            self.menu.append(Gtk.SeparatorMenuItem())

            # Profiles & auto-switching
            item_profiles = Gtk.MenuItem(label=self.t("menu.profiles"))
            self.profiles_submenu = Gtk.Menu()
            self._populate_profiles_submenu()
            item_profiles.set_submenu(self.profiles_submenu)
            self.menu.append(item_profiles)

            self.item_arrpc_toggle = Gtk.CheckMenuItem(label=self.t("menu.auto_profiles"))
            self.item_arrpc_toggle.set_active(self.auto_profiles_enabled)
            self.item_arrpc_toggle.connect("toggled", self.on_toggle_arrpc)
            self.menu.append(self.item_arrpc_toggle)

            self.menu.append(Gtk.SeparatorMenuItem())

            # Lighting quick controls
            item_lighting = Gtk.MenuItem(label=self.t("menu.lighting"))
            lighting_submenu = Gtk.Menu()

            item_bright = Gtk.MenuItem(label=self.t("menu.brightness"))
            bright_submenu = Gtk.Menu()
            self.brightness_items.clear()
            for level in range(5):
                label = self.t("menu.brightness_off") if level == 0 else f"{level} — {level * 25}%"
                mi = Gtk.MenuItem(label=label)
                mi.connect("activate", self.on_set_brightness, level)
                bright_submenu.append(mi)
                self.brightness_items[level] = mi
            item_bright.set_submenu(bright_submenu)
            lighting_submenu.append(item_bright)

            item_colors = Gtk.MenuItem(label=self.t("menu.quick_color"))
            colors_submenu = Gtk.Menu()
            for cname, chex in QUICK_COLORS:
                loc_name = self.t(f"color.{cname.lower()}", default=cname)
                mi = Gtk.MenuItem(label=f"{loc_name} ({chex})")
                mi.connect("activate", self.on_set_color, chex)
                colors_submenu.append(mi)
            colors_submenu.append(Gtk.SeparatorMenuItem())
            mi_rainbow = Gtk.MenuItem(label=self.t("menu.toggle_rainbow"))
            mi_rainbow.connect("activate", self.on_toggle_rainbow)
            colors_submenu.append(mi_rainbow)
            item_colors.set_submenu(colors_submenu)
            lighting_submenu.append(item_colors)

            item_effects = Gtk.MenuItem(label=self.t("menu.effect"))
            effects_submenu = Gtk.Menu()
            self.mode_items.clear()
            for mid, _ in MODES:
                mi = Gtk.MenuItem(label=self.mode_label(mid))
                mi.connect("activate", self.on_set_mode, mid)
                effects_submenu.append(mi)
                self.mode_items[mid] = mi
            item_effects.set_submenu(effects_submenu)
            lighting_submenu.append(item_effects)

            item_lighting.set_submenu(lighting_submenu)
            self.menu.append(item_lighting)

            # Hardware options
            item_hw = Gtk.MenuItem(label=self.t("menu.hardware"))
            hw_submenu = Gtk.Menu()

            self.item_win_lock = Gtk.CheckMenuItem(label=self.t("menu.win_lock"))
            self.item_win_lock.connect("toggled", self.on_toggle_win_lock)
            hw_submenu.append(self.item_win_lock)

            self.item_wasd_swap = Gtk.CheckMenuItem(label=self.t("menu.wasd_swap"))
            self.item_wasd_swap.connect("toggled", self.on_toggle_wasd_swap)
            hw_submenu.append(self.item_wasd_swap)

            hw_submenu.append(Gtk.SeparatorMenuItem())

            item_polling = Gtk.MenuItem(label=self.t("menu.polling_rate"))
            polling_submenu = Gtk.Menu()
            self.polling_items.clear()
            for pid, plabel in POLLING_RATES:
                mi = Gtk.MenuItem(label=plabel)
                mi.connect("activate", self.on_set_polling, pid)
                polling_submenu.append(mi)
                self.polling_items[pid] = mi
            item_polling.set_submenu(polling_submenu)
            hw_submenu.append(item_polling)

            hw_submenu.append(Gtk.SeparatorMenuItem())
            item_sync_kb = Gtk.MenuItem(label=self.t("menu.refresh_kb"))
            item_sync_kb.connect("activate", self.on_refresh_keyboard)
            hw_submenu.append(item_sync_kb)

            item_hw.set_submenu(hw_submenu)
            self.menu.append(item_hw)

            # Language selector
            item_lang = Gtk.MenuItem(label=self.t("menu.language"))
            lang_submenu = Gtk.Menu()
            self.language_items.clear()
            cur_setting = self.language_setting

            auto_prefix = "● " if cur_setting == "auto" else "   "
            mi_auto = Gtk.MenuItem(label=f"{auto_prefix}{self.t('menu.language_auto')}")
            mi_auto.connect("activate", self.on_select_language, "auto")
            lang_submenu.append(mi_auto)
            self.language_items["auto"] = mi_auto

            lang_submenu.append(Gtk.SeparatorMenuItem())
            for code, display_name in self.i18n.available_languages():
                prefix = "● " if cur_setting == code else "   "
                mi = Gtk.MenuItem(label=f"{prefix}{display_name} ({code})")
                mi.connect("activate", self.on_select_language, code)
                lang_submenu.append(mi)
                self.language_items[code] = mi

            item_lang.set_submenu(lang_submenu)
            self.menu.append(item_lang)

            self.menu.append(Gtk.SeparatorMenuItem())

            # Local Web Driver controls
            self.item_open = Gtk.MenuItem(label=self.t("menu.open_web"))
            self.item_open.connect("activate", self.on_open_web)
            self.menu.append(self.item_open)

            item_service = Gtk.MenuItem(label=self.t("menu.web_service"))
            service_submenu = Gtk.Menu()

            self.item_start = Gtk.MenuItem(label=self.t("menu.service_start"))
            self.item_start.connect("activate", self.on_start_service)
            service_submenu.append(self.item_start)

            self.item_stop = Gtk.MenuItem(label=self.t("menu.service_stop"))
            self.item_stop.connect("activate", self.on_stop_service)
            service_submenu.append(self.item_stop)

            self.item_restart = Gtk.MenuItem(label=self.t("menu.service_restart"))
            self.item_restart.connect("activate", self.on_restart_service)
            service_submenu.append(self.item_restart)

            item_service.set_submenu(service_submenu)
            self.menu.append(item_service)

            self.menu.append(Gtk.SeparatorMenuItem())

            item_quit = Gtk.MenuItem(label=self.t("menu.quit"))
            item_quit.connect("activate", self.on_quit)
            self.menu.append(item_quit)

            self.menu.show_all()
        finally:
            self._updating_ui = False

    def _populate_profiles_submenu(self) -> None:
        for child in self.profiles_submenu.get_children():
            self.profiles_submenu.remove(child)
        self.profile_menu_items.clear()

        profiles = self.config.get("profiles", {})
        for name in profiles.keys():
            prefix = "● " if name == self.active_profile_name else "   "
            mi = Gtk.MenuItem(label=f"{prefix}{name}")
            mi.connect("activate", self.on_select_profile, name)
            self.profiles_submenu.append(mi)
            self.profile_menu_items[name] = mi

        self.profiles_submenu.append(Gtk.SeparatorMenuItem())

        mi_edit = Gtk.MenuItem(label=self.t("menu.open_config"))
        mi_edit.connect("activate", self.on_open_config)
        self.profiles_submenu.append(mi_edit)

        mi_reload = Gtk.MenuItem(label=self.t("menu.reload_config"))
        mi_reload.connect("activate", self.on_reload_config)
        self.profiles_submenu.append(mi_reload)

        self.profiles_submenu.show_all()

    # ------------------------------------------------------------------
    # Event-driven systemd D-Bus monitor & low-CPU background loop
    # ------------------------------------------------------------------
    def _init_systemd_dbus(self) -> None:
        """Subscribe to systemd user unit state changes over D-Bus (zero polling)."""
        try:
            if self._dbus_conn and self._dbus_sub_id is not None:
                self._dbus_conn.signal_unsubscribe(self._dbus_sub_id)
                self._dbus_sub_id = None

            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            self._dbus_conn = bus

            # Tell systemd user manager to emit PropertiesChanged signals
            bus.call_sync(
                "org.freedesktop.systemd1",
                "/org/freedesktop/systemd1",
                "org.freedesktop.systemd1.Manager",
                "Subscribe",
                None,
                None,
                Gio.DBusCallFlags.NONE,
                2000,
                None,
            )

            res = bus.call_sync(
                "org.freedesktop.systemd1",
                "/org/freedesktop/systemd1",
                "org.freedesktop.systemd1.Manager",
                "LoadUnit",
                GLib.Variant("(s)", (self.web_service_name,)),
                None,
                Gio.DBusCallFlags.NONE,
                2000,
                None,
            )
            unit_path = res.unpack()[0]
            self._systemd_unit_path = unit_path

            # Initial state read
            state_var = bus.call_sync(
                "org.freedesktop.systemd1",
                unit_path,
                "org.freedesktop.DBus.Properties",
                "Get",
                GLib.Variant("(ss)", ("org.freedesktop.systemd1.Unit", "ActiveState")),
                None,
                Gio.DBusCallFlags.NONE,
                2000,
                None,
            )
            self.service_active = state_var.unpack()[0] == "active"

            # Subscribe to live unit state changes
            self._dbus_sub_id = bus.signal_subscribe(
                "org.freedesktop.systemd1",
                "org.freedesktop.DBus.Properties",
                "PropertiesChanged",
                unit_path,
                "org.freedesktop.systemd1.Unit",
                Gio.DBusSignalFlags.NONE,
                self._on_systemd_properties_changed,
                None,
            )
        except Exception as exc:
            print(f"[ak820-tray] systemd D-Bus init failed (using fallback): {exc}", flush=True)
            self._dbus_conn = None
            self._systemd_unit_path = None
            self.service_active = self.is_service_active()

    def _on_systemd_properties_changed(
        self,
        _conn: Any,
        _sender: str,
        _path: str,
        _iface: str,
        _signal: str,
        params: GLib.Variant,
        _user_data: Any,
    ) -> None:
        try:
            _iface_name, changed, _invalidated = params.unpack()
            if "ActiveState" in changed:
                new_active = changed["ActiveState"] == "active"
                if new_active != self.service_active:
                    self.service_active = new_active
                    self._refresh_ui()
        except Exception:
            pass

    def is_service_active(self) -> bool:
        if self._dbus_conn and self._systemd_unit_path:
            try:
                state_var = self._dbus_conn.call_sync(
                    "org.freedesktop.systemd1",
                    self._systemd_unit_path,
                    "org.freedesktop.DBus.Properties",
                    "Get",
                    GLib.Variant("(ss)", ("org.freedesktop.systemd1.Unit", "ActiveState")),
                    None,
                    Gio.DBusCallFlags.NONE,
                    2000,
                    None,
                )
                return state_var.unpack()[0] == "active"
            except Exception:
                pass
        try:
            res = subprocess.run(
                ["systemctl", "--user", "is-active", self.web_service_name],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=3,
            )
            return res.stdout.strip() == "active"
        except Exception:
            return False

    def _scan_local_processes(self) -> Tuple[List[str], Set[int]]:
        """Lightweight /proc scan filtered to current UID using C-speed byte matching."""
        matched_cmdlines: List[str] = []
        steam_appids: Set[int] = set()
        my_pid = str(os.getpid())
        my_uid = os.getuid()

        # Pre-compute lowercase UTF-8 byte needles from configured process rules
        rules = self.config.get("rules", [])
        proc_needles: List[bytes] = []
        for rule in rules:
            mp = str(rule.get("process", "")).strip().lower()
            if mp:
                proc_needles.append(mp.encode("utf-8"))

        try:
            with os.scandir("/proc") as it:
                for entry in it:
                    name = entry.name
                    if not name.isdigit() or name == my_pid:
                        continue
                    try:
                        if entry.stat(follow_symlinks=False).st_uid != my_uid:
                            continue
                        with open(f"/proc/{name}/cmdline", "rb") as f:
                            raw = f.read(4096)
                        if not raw:
                            continue
                        raw_lower = raw.lower()
                        if b"appid=" in raw_lower:
                            for tok in raw.split(b"\x00"):
                                if tok[:6].lower() == b"appid=":
                                    val = tok[6:].strip()
                                    if val.isdigit():
                                        steam_appids.add(int(val))
                        for needle in proc_needles:
                            if needle in raw_lower:
                                matched_cmdlines.append(
                                    raw_lower.replace(b"\x00", b" ").decode("utf-8", errors="ignore")
                                )
                                break
                    except OSError:
                        continue
        except OSError:
            pass
        return matched_cmdlines, steam_appids

    def _monitor_loop(self) -> None:
        """Single reusable background worker: checks keyboard hotplug and local games."""
        while not self._stop_event.is_set():
            # Fallback service check only if D-Bus subscription is unavailable
            if self._dbus_sub_id is None:
                self.service_active = self.is_service_active()

            # Cached hidraw path check: only rescan /sys/class/hidraw if missing or unplugged
            if self.kb_path and os.path.exists(self.kb_path):
                new_kb_path: Optional[str] = self.kb_path
            else:
                new_kb_path = self.device.find_hidraw_path()

            need_read = new_kb_path is not None and (
                new_kb_path != self.kb_path or self.kb_state is None
            )
            if new_kb_path is None:
                self.kb_path = None
                self.kb_state = None
            elif need_read:
                self.kb_path = new_kb_path
                try:
                    _, state = self.device.read_state()
                    if state is not None:
                        self.kb_state = state
                except Exception as exc:
                    print(f"[ak820-tray] HID read error: {exc}", flush=True)

            # Only scan /proc when auto-profiles are enabled
            if self.auto_profiles_enabled:
                cmdlines, steam_appids = self._scan_local_processes()
                with self._state_lock:
                    self.proc_cmdlines = cmdlines
                    self.proc_steam_appids = steam_appids
                self._evaluate_rules()
            else:
                with self._state_lock:
                    if self.proc_cmdlines or self.proc_steam_appids:
                        self.proc_cmdlines = []
                        self.proc_steam_appids = set()

            GLib.idle_add(self._refresh_ui)
            self._monitor_wakeup.wait(5.0)
            self._monitor_wakeup.clear()

    def _refresh_ui(self, force: bool = False) -> bool:
        _, port = self.web_host_port
        active_names = self._current_activity_labels()
        with self._state_lock:
            steam_ids = sorted(self.proc_steam_appids)

        kb_sig = None
        if self.kb_state:
            kb_sig = (
                self.kb_state["mode"],
                self.kb_state["brightness"],
                self.kb_state["win_lock"],
                self.kb_state["wasd_swap"],
                self.kb_state["polling_rate"],
            )

        sig = (
            self.i18n.active_lang,
            self.service_active,
            port,
            self.kb_path,
            kb_sig,
            self.active_profile_name,
            self.auto_profiles_enabled,
            self.arrpc_connected,
            self.matched_profile,
            self.matched_game,
            tuple(active_names),
            tuple(steam_ids),
        )
        if not force and sig == self._last_ui_sig:
            return False
        self._last_ui_sig = sig

        self._updating_ui = True
        try:
            if self.service_active:
                self.indicator.set_icon_full(ICON_ACTIVE, self.t("icon.running"))
                self.item_web_status.set_label(self.t("status.web_running", port=port))
                self.item_start.set_sensitive(False)
                self.item_stop.set_sensitive(True)
                self.item_restart.set_sensitive(True)
            else:
                self.indicator.set_icon_full(ICON_INACTIVE, self.t("icon.stopped"))
                self.item_web_status.set_label(self.t("status.web_stopped"))
                self.item_start.set_sensitive(True)
                self.item_stop.set_sensitive(False)
                self.item_restart.set_sensitive(False)

            if self.kb_path and self.kb_state:
                b_pct = self.kb_state["brightness"] * 25
                mname = self.mode_label(self.kb_state["mode"])
                prof_str = f" [{self.active_profile_name}]" if self.active_profile_name else ""
                self.item_kb_status.set_label(
                    self.t("status.kb_summary", mode=mname, brightness=b_pct, profile=prof_str)
                )

                self.item_win_lock.set_sensitive(True)
                self.item_wasd_swap.set_sensitive(True)
                self.item_win_lock.set_active(bool(self.kb_state["win_lock"]))
                self.item_wasd_swap.set_active(bool(self.kb_state["wasd_swap"]))

                cur_b = self.kb_state["brightness"]
                for level, mi in self.brightness_items.items():
                    mark = "● " if level == cur_b else "   "
                    label_base = self.t("menu.brightness_off") if level == 0 else f"{level} — {level * 25}%"
                    mi.set_label(f"{mark}{label_base}")

                cur_m = self.kb_state["mode"]
                for mid, mi in self.mode_items.items():
                    mark = "● " if mid == cur_m else "   "
                    mi.set_label(f"{mark}{self.mode_label(mid)}")

                cur_p = self.kb_state["polling_rate"]
                for pid, plabel in POLLING_RATES:
                    mi = self.polling_items.get(pid)
                    if mi:
                        mark = "● " if pid == cur_p else "   "
                        mi.set_label(f"{mark}{plabel}")
            elif self.kb_path:
                self.item_kb_status.set_label(self.t("status.kb_connected"))
            else:
                self.item_kb_status.set_label(self.t("status.kb_disconnected"))
                self.item_win_lock.set_sensitive(False)
                self.item_wasd_swap.set_sensitive(False)

            if self.auto_profiles_enabled and self.matched_profile:
                game_txt = self.matched_game or "Game"
                self.item_arrpc_status.set_label(
                    self.t("status.auto_active", game=game_txt, profile=self.matched_profile)
                )
            elif active_names:
                state_lbl = self.t("status.paused") if not self.auto_profiles_enabled else self.t("status.no_rule")
                self.item_arrpc_status.set_label(
                    self.t("status.arrpc_game", game=active_names[0], state=state_lbl)
                )
            elif steam_ids:
                state_lbl = self.t("status.paused") if not self.auto_profiles_enabled else self.t("status.no_rule")
                self.item_arrpc_status.set_label(
                    self.t("status.steam_game", appid=steam_ids[0], state=state_lbl)
                )
            elif not self.arrpc_connected:
                self.item_arrpc_status.set_label(self.t("status.arrpc_offline"))
            else:
                self.item_arrpc_status.set_label(self.t("status.arrpc_idle"))

            for name, mi in self.profile_menu_items.items():
                prefix = "● " if name == self.active_profile_name else "   "
                mi.set_label(f"{prefix}{name}")

            self.item_arrpc_toggle.set_active(self.auto_profiles_enabled)
        finally:
            self._updating_ui = False
        return False

    def _current_activity_labels(self) -> List[str]:
        labels: List[str] = []
        with self._state_lock:
            for act in self.arrpc_activities.values():
                name = (act.get("name") or "").strip()
                app_id = str(act.get("application_id") or "").strip()
                if name:
                    labels.append(name)
                elif app_id:
                    labels.append(f"App {app_id}")
        return labels

    # ------------------------------------------------------------------
    # Keyboard HID actions
    # ------------------------------------------------------------------
    def _run_kb_task(self, fn, profile_name: Optional[str] = None) -> None:
        def worker() -> None:
            try:
                new_state = fn()
                if new_state is not None:
                    self.kb_state = new_state
                    if profile_name is not None:
                        self.active_profile_name = profile_name if profile_name != "" else None
            except Exception as exc:
                print(f"[ak820-tray] Keyboard write error: {exc}", flush=True)
            GLib.idle_add(self._refresh_ui)

        threading.Thread(target=worker, daemon=True).start()

    def on_select_profile(self, _, name: str) -> None:
        profile = self.config.get("profiles", {}).get(name)
        if not profile:
            return
        self._run_kb_task(lambda: self.device.apply_profile(profile), profile_name=name)

    def on_set_brightness(self, _, level: int) -> None:
        self._run_kb_task(lambda: self.device.update(brightness=level), profile_name="")

    def on_set_color(self, _, hex_color: str) -> None:
        self._run_kb_task(
            lambda: self.device.update(mode=MODE_STATIC, color=hex_color, rainbow=False),
            profile_name="",
        )

    def on_toggle_rainbow(self, _) -> None:
        cur = bool(self.kb_state.get("rainbow", False)) if self.kb_state else False
        self._run_kb_task(lambda: self.device.update(rainbow=not cur), profile_name="")

    def on_set_mode(self, _, mode_id: int) -> None:
        self._run_kb_task(lambda: self.device.update(mode=mode_id), profile_name="")

    def on_toggle_win_lock(self, widget: Gtk.CheckMenuItem) -> None:
        if self._updating_ui:
            return
        enabled = widget.get_active()
        self._run_kb_task(lambda: self.device.update(win_lock=enabled))

    def on_toggle_wasd_swap(self, widget: Gtk.CheckMenuItem) -> None:
        if self._updating_ui:
            return
        enabled = widget.get_active()
        self._run_kb_task(lambda: self.device.update(wasd_swap=enabled))

    def on_set_polling(self, _, rate_id: int) -> None:
        self._run_kb_task(lambda: self.device.update(polling_rate=rate_id))

    def on_refresh_keyboard(self, _) -> None:
        def worker() -> None:
            try:
                path = self.device.find_hidraw_path()
                self.kb_path = path
                if path:
                    _, state = self.device.read_state()
                    self.kb_state = state
                else:
                    self.kb_state = None
            except Exception as exc:
                print(f"[ak820-tray] Refresh error: {exc}", flush=True)
            GLib.idle_add(self._refresh_ui)

        threading.Thread(target=worker, daemon=True).start()

    # ------------------------------------------------------------------
    # Config, language & auto-profile toggle
    # ------------------------------------------------------------------
    def on_select_language(self, _, lang_code: str) -> None:
        if self._updating_ui:
            return
        self.config["language"] = lang_code
        self.save_config()
        self.i18n.reload()
        self.i18n.set_language(lang_code)
        self.build_menu()
        self.indicator.set_menu(self.menu)
        self._refresh_ui(force=True)

    def on_toggle_arrpc(self, widget: Gtk.CheckMenuItem) -> None:
        if self._updating_ui:
            return
        enabled = widget.get_active()
        self.config.setdefault("arrpc", {})["enabled"] = enabled
        self.save_config()
        self._monitor_wakeup.set()
        GLib.idle_add(self._refresh_ui)

    def on_open_config(self, _) -> None:
        self.load_config()
        for editor in ("gnome-text-editor", "kate", "mousepad", "gedit", "code", "xdg-open"):
            if shutil.which(editor):
                subprocess.Popen([editor, CONFIG_PATH])
                return

    def on_reload_config(self, _) -> None:
        self.load_config()
        self._init_systemd_dbus()
        self.build_menu()
        self.indicator.set_menu(self.menu)
        self._refresh_ui(force=True)
        self._monitor_wakeup.set()

    # ------------------------------------------------------------------
    # arRPC WebSocket listener & rule engine
    # ------------------------------------------------------------------
    def _run_arrpc_loop(self) -> None:
        asyncio.run(self._arrpc_client())

    async def _arrpc_client(self) -> None:
        try:
            import websockets
        except ImportError:
            print("[ak820-tray] Python 'websockets' module not installed; arRPC listener disabled.", flush=True)
            return

        while True:
            ws_url = self.config.get("arrpc", {}).get("ws_url", "ws://127.0.0.1:1337")
            try:
                async with websockets.connect(ws_url, ping_interval=20, ping_timeout=10) as ws:
                    self.arrpc_connected = True
                    with self._state_lock:
                        self.arrpc_activities.clear()
                    GLib.idle_add(self._refresh_ui)

                    async for raw in ws:
                        try:
                            msg = json.loads(raw)
                        except Exception:
                            continue
                        sock_id = str(msg.get("socketId", "default"))
                        activity = msg.get("activity")
                        with self._state_lock:
                            if activity:
                                self.arrpc_activities[sock_id] = activity
                            else:
                                self.arrpc_activities.pop(sock_id, None)

                        self._evaluate_rules()
                        GLib.idle_add(self._refresh_ui)
            except Exception:
                was_connected = self.arrpc_connected
                self.arrpc_connected = False
                if was_connected:
                    GLib.idle_add(self._refresh_ui)
                await asyncio.sleep(3)

    def _match_rules(self, rules: List[Dict[str, Any]]) -> Tuple[Optional[str], Optional[str]]:
        with self._state_lock:
            activities = list(self.arrpc_activities.values())
            cmdlines = list(self.proc_cmdlines)
            steam_appids = set(self.proc_steam_appids)

        for rule in rules:
            profile_name = rule.get("profile")
            if not profile_name or profile_name not in self.config.get("profiles", {}):
                continue

            rule_label = str(rule.get("name") or "").strip()
            match_str = str(rule.get("match", "")).strip()
            match_app_id = str(rule.get("application_id", "")).strip()
            match_steam = rule.get("steam_appid")
            match_proc = str(rule.get("process", "")).strip().lower()

            # 1) Match via arRPC (Discord Rich Presence)
            for act in activities:
                act_name = str(act.get("name") or "").strip()
                act_id = str(act.get("application_id") or "").strip()
                act_details = str(act.get("details") or "").strip()

                if match_app_id and act_id == match_app_id:
                    return profile_name, act_name or rule_label or f"App {act_id}"

                if match_str:
                    if match_str == "*":
                        return profile_name, act_name or rule_label or f"App {act_id}"
                    haystack = f"{act_name} {act_details}".lower()
                    if match_str.lower() in haystack or (act_id and match_str == act_id):
                        return profile_name, act_name or rule_label or match_str

            # 2) Match via Steam AppID (native Linux and Proton Steam games)
            if match_steam is not None:
                try:
                    steam_id_int = int(match_steam)
                    if steam_id_int in steam_appids:
                        return profile_name, rule_label or f"Steam {steam_id_int}"
                except (ValueError, TypeError):
                    pass

            # 3) Match via Linux /proc cmdline substring
            if match_proc:
                for cmd in cmdlines:
                    if match_proc in cmd:
                        return profile_name, rule_label or match_proc

        return None, None

    def _evaluate_rules(self) -> None:
        if not self.auto_profiles_enabled:
            return

        with self._eval_lock:
            rules = self.config.get("rules", [])
            new_profile, new_game = self._match_rules(rules)

            # Deduplicate: never write to keyboard EEPROM unless the target profile changed
            if new_profile == self.matched_profile:
                self.matched_game = new_game
                return

            prev_profile = self.matched_profile
            self.matched_profile = new_profile
            self.matched_game = new_game

            try:
                if new_profile:
                    if prev_profile is None:
                        block, _ = self.device.read_state()
                        if block is not None:
                            self.pre_game_block = bytes(block)

                    profile_data = self.config.get("profiles", {}).get(new_profile)
                    if profile_data:
                        print(
                            f"[ak820-tray] Auto-Profile: '{new_game}' detected -> applying '{new_profile}'",
                            flush=True,
                        )
                        new_state = self.device.apply_profile(profile_data)
                        if new_state is not None:
                            self.kb_state = new_state
                            self.active_profile_name = new_profile
                else:
                    return_to = self.config.get("arrpc", {}).get("return_to", "previous")
                    if return_to == "previous" and self.pre_game_block is not None:
                        print("[ak820-tray] Auto-Profile: game exited -> restoring previous state", flush=True)
                        if self.device.write_raw_block(self.pre_game_block):
                            _, new_state = self.device.read_state()
                            if new_state is not None:
                                self.kb_state = new_state
                            self.active_profile_name = None
                        self.pre_game_block = None
                    elif return_to in self.config.get("profiles", {}):
                        print(f"[ak820-tray] Auto-Profile: game exited -> applying '{return_to}'", flush=True)
                        new_state = self.device.apply_profile(self.config["profiles"][return_to])
                        if new_state is not None:
                            self.kb_state = new_state
                            self.active_profile_name = return_to
                        self.pre_game_block = None
            except Exception as exc:
                print(f"[ak820-tray] Auto-profile switch error: {exc}", flush=True)

            GLib.idle_add(self._refresh_ui)

    # ------------------------------------------------------------------
    # Local Web Driver service actions
    # ------------------------------------------------------------------
    def _wait_for_port(self, host: str, port: int, timeout: float = 4.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                with socket.create_connection((host, port), timeout=0.3):
                    return True
            except OSError:
                time.sleep(0.15)
        return False

    def _systemd_action(self, action: str) -> None:
        """Execute start/stop/restart via systemd D-Bus, falling back to systemctl."""
        method_map = {
            "start": "StartUnit",
            "stop": "StopUnit",
            "restart": "RestartUnit",
        }
        method = method_map.get(action)
        if method and self._dbus_conn:
            try:
                self._dbus_conn.call_sync(
                    "org.freedesktop.systemd1",
                    "/org/freedesktop/systemd1",
                    "org.freedesktop.systemd1.Manager",
                    method,
                    GLib.Variant("(ss)", (self.web_service_name, "replace")),
                    None,
                    Gio.DBusCallFlags.NONE,
                    5000,
                    None,
                )
                return
            except Exception:
                pass
        subprocess.run(["systemctl", "--user", action, self.web_service_name])

    def on_open_web(self, _) -> None:
        def worker() -> None:
            if self.web_auto_start and not self.is_service_active():
                self._systemd_action("start")
                host, port = self.web_host_port
                self._wait_for_port(host, port, timeout=4.0)
                self.service_active = self.is_service_active()
                GLib.idle_add(self._refresh_ui)
            subprocess.Popen(["xdg-open", self.web_url])

        threading.Thread(target=worker, daemon=True).start()

    def _run_service_cmd(self, action: str) -> None:
        def worker() -> None:
            self._systemd_action(action)
            if self._dbus_sub_id is None:
                self.service_active = self.is_service_active()
                GLib.idle_add(self._refresh_ui)

        threading.Thread(target=worker, daemon=True).start()

    def on_start_service(self, _) -> None:
        self.item_web_status.set_label(self.t("status.web_starting"))
        self.item_start.set_sensitive(False)
        self._run_service_cmd("start")

    def on_stop_service(self, _) -> None:
        self.item_web_status.set_label(self.t("status.web_stopping"))
        self.item_stop.set_sensitive(False)
        self._run_service_cmd("stop")

    def on_restart_service(self, _) -> None:
        self.item_web_status.set_label(self.t("status.web_restarting"))
        self._run_service_cmd("restart")

    def on_quit(self, _) -> None:
        self._stop_event.set()
        self._monitor_wakeup.set()
        Gtk.main_quit()


if __name__ == "__main__":
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    app = AK820Tray()
    Gtk.main()
