#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""
Direct Linux hidraw driver for the AJAZZ AK820 (EVision 0x320F:0x505B).
Implements the 64-byte HID OUTPUT report protocol documented in docs/protocol.md.

Opens /dev/hidraw* only for the duration of a single read or write transaction
so it never holds an exclusive handle or blocks WebHID in the browser.
"""

import glob
import os
import select
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

VID_DEFAULT = 0x320F
PID_DEFAULT = 0x505B

PACKET_LENGTH = 64
REPORT_PREFIX = 0x04

CMD_BEGIN = 0x01
CMD_END = 0x02
CMD_READ_LIGHTING = 0x05
CMD_WRITE_LIGHTING = 0x06
CMD_WRITE_PERKEY = 0x0B

LIGHTING_BLOCK_LEN = 0x1D  # 29 bytes
WRITE_CHUNK = 0x38         # 56 bytes
PERKEY_OFFSET = 0x0400

MODE_STATIC = 0x06
MODE_CUSTOM = 0x14

MODES: List[Tuple[int, str]] = [
    (0x06, "Normal (Static)"),
    (0x01, "Corrugated"),
    (0x02, "Cloud"),
    (0x03, "Serpentine"),
    (0x04, "Spectrum"),
    (0x05, "Breath"),
    (0x07, "Reaction"),
    (0x08, "Ripples"),
    (0x09, "Traverse"),
    (0x0A, "Stars"),
    (0x0B, "Flowers"),
    (0x0C, "Roll"),
    (0x0D, "Wave"),
    (0x0E, "Cartoon"),
    (0x0F, "Rain"),
    (0x10, "Scan"),
    (0x11, "Surmount"),
    (0x12, "Speed"),
    (0x14, "Custom (Per-Key)"),
]

MODE_NAMES: Dict[int, str] = {mid: name for mid, name in MODES}
MODE_BY_NAME: Dict[str, int] = {name.lower(): mid for mid, name in MODES}
MODE_BY_NAME.update({
    "static": 0x06,
    "normal": 0x06,
    "solid": 0x06,
    "custom": 0x14,
})

POLLING_RATES: List[Tuple[int, str]] = [
    (0, "1000 Hz"),
    (1, "500 Hz"),
    (2, "250 Hz"),
    (3, "125 Hz"),
]

QUICK_COLORS: List[Tuple[str, str]] = [
    ("Red", "#FF0000"),
    ("Orange", "#FF7200"),
    ("Yellow", "#FFF005"),
    ("Green", "#00D70F"),
    ("Cyan", "#0099FF"),
    ("Blue", "#3153FF"),
    ("Purple", "#5E01D2"),
    ("Pink", "#FF008A"),
    ("White", "#FFFFFF"),
]


def _clamp(val: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, int(val)))


def parse_usb_id(value: Any, default: int) -> int:
    if value is None:
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        return int(value.strip(), 0)
    return default


def parse_hex_color(color: str) -> Tuple[int, int, int]:
    c = color.strip().lstrip("#")
    if len(c) != 6:
        raise ValueError(f"Invalid hex color: {color}")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def _apply_checksum(pkt: bytearray) -> bytes:
    total = sum(pkt[3:PACKET_LENGTH]) & 0xFFFF
    pkt[1] = total & 0xFF
    pkt[2] = (total >> 8) & 0xFF
    return bytes(pkt)


def build_begin_packet() -> bytes:
    pkt = bytearray(PACKET_LENGTH)
    pkt[0] = REPORT_PREFIX
    pkt[3] = CMD_BEGIN
    return _apply_checksum(pkt)


def build_end_packet() -> bytes:
    pkt = bytearray(PACKET_LENGTH)
    pkt[0] = REPORT_PREFIX
    pkt[3] = CMD_END
    return _apply_checksum(pkt)


def build_read_packet(cmd: int, length: int, offset: int = 0) -> bytes:
    pkt = bytearray(PACKET_LENGTH)
    pkt[0] = REPORT_PREFIX
    pkt[3] = cmd
    pkt[4] = length & 0xFF
    pkt[5] = offset & 0xFF
    pkt[6] = (offset >> 8) & 0xFF
    return _apply_checksum(pkt)


def build_write_packet(cmd: int, data: bytes, offset: int = 0) -> bytes:
    pkt = bytearray(PACKET_LENGTH)
    pkt[0] = REPORT_PREFIX
    pkt[3] = cmd
    pkt[4] = len(data) & 0xFF
    pkt[5] = offset & 0xFF
    pkt[6] = (offset >> 8) & 0xFF
    pkt[8 : 8 + len(data)] = data
    return _apply_checksum(pkt)


def parse_lighting_block(block: bytes) -> Dict[str, Any]:
    mode = block[1]
    r, g, b = block[6], block[7], block[8]
    return {
        "mode": mode,
        "mode_name": MODE_NAMES.get(mode, f"Mode {mode}"),
        "brightness": block[2],
        "speed": block[3],
        "direction": block[4],
        "rainbow": block[5] == 1,
        "rgb": (r, g, b),
        "color": f"#{r:02X}{g:02X}{b:02X}",
        "wasd_swap": block[19] == 1,
        "win_lock": block[21] == 1,
        "polling_rate": block[22] & 3,
    }


def resolve_mode(mode_val: Any) -> int:
    if isinstance(mode_val, int):
        return _clamp(mode_val, 0, 0xFF)
    if isinstance(mode_val, str):
        key = mode_val.strip().lower()
        if key in MODE_BY_NAME:
            return MODE_BY_NAME[key]
        for mid, name in MODES:
            if key in name.lower():
                return mid
    raise ValueError(f"Unknown mode: {mode_val}")


class AK820Device:
    def __init__(self, vid: int = VID_DEFAULT, pid: int = PID_DEFAULT):
        self.vid = vid
        self.pid = pid
        self._lock = threading.Lock()

    def set_ids(self, vid: int, pid: int) -> None:
        with self._lock:
            self.vid = vid
            self.pid = pid

    def find_hidraw_path(self) -> Optional[str]:
        """Locate the vendor control hidraw interface (Usage Page 0xFF1C or 0xFF13)."""
        vid_hex = f"{self.vid:04X}"
        pid_hex = f"{self.pid:04X}"
        fallback_path: Optional[str] = None

        for sys_dev in sorted(glob.glob("/sys/class/hidraw/hidraw*")):
            uevent_path = os.path.join(sys_dev, "device", "uevent")
            rdesc_path = os.path.join(sys_dev, "device", "report_descriptor")
            try:
                with open(uevent_path, "r", encoding="utf-8", errors="ignore") as f:
                    uevent = f.read().upper()
                if f":{vid_hex}:" not in uevent and f"0000{vid_hex}" not in uevent:
                    continue
                if self.pid and (f":{pid_hex}" not in uevent and f"0000{pid_hex}" not in uevent):
                    continue

                with open(rdesc_path, "rb") as f:
                    rdesc = f.read()

                dev_node = "/dev/" + os.path.basename(sys_dev)
                # Usage Page 0xFF1C (EVision) -> 0x06 0x1C 0xFF
                if b"\x06\x1c\xff" in rdesc:
                    return dev_node
                # Usage Page 0xFF13 (Sonix fallback) -> 0x06 0x13 0xFF
                if b"\x06\x13\xff" in rdesc:
                    fallback_path = dev_node
            except OSError:
                continue

        return fallback_path

    def _drain(self, fd: int, timeout: float = 0.02) -> None:
        while True:
            r, _, _ = select.select([fd], [], [], timeout)
            if not r:
                break
            try:
                os.read(fd, 64)
            except OSError:
                break

    def _read_lighting_block_fd(self, fd: int) -> Optional[bytearray]:
        self._drain(fd, 0.015)
        pkt = build_read_packet(CMD_READ_LIGHTING, LIGHTING_BLOCK_LEN, 0)
        os.write(fd, pkt)

        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            remaining = max(0.01, deadline - time.monotonic())
            r, _, _ = select.select([fd], [], [], remaining)
            if not r:
                break
            try:
                resp = os.read(fd, 64)
            except OSError:
                break
            if (
                len(resp) >= 8 + LIGHTING_BLOCK_LEN
                and resp[0] == REPORT_PREFIX
                and resp[3] == CMD_READ_LIGHTING
            ):
                return bytearray(resp[8 : 8 + LIGHTING_BLOCK_LEN])
        return None

    def _send_chunked_fd(self, fd: int, cmd: int, data: bytes, base_offset: int = 0) -> None:
        os.write(fd, build_begin_packet())
        time.sleep(0.015)
        for off in range(0, len(data), WRITE_CHUNK):
            chunk = data[off : off + WRITE_CHUNK]
            os.write(fd, build_write_packet(cmd, chunk, base_offset + off))
            time.sleep(0.015)
        os.write(fd, build_end_packet())
        time.sleep(0.015)
        self._drain(fd, 0.02)

    def read_state(self) -> Tuple[Optional[bytearray], Optional[Dict[str, Any]]]:
        with self._lock:
            path = self.find_hidraw_path()
            if not path:
                return None, None
            fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
            try:
                block = self._read_lighting_block_fd(fd)
                if block is None:
                    return None, None
                return block, parse_lighting_block(block)
            finally:
                os.close(fd)

    def write_raw_block(self, block: bytes) -> bool:
        if len(block) < LIGHTING_BLOCK_LEN:
            raise ValueError("Lighting block must be at least 29 bytes")
        with self._lock:
            path = self.find_hidraw_path()
            if not path:
                return False
            fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
            try:
                self._send_chunked_fd(fd, CMD_WRITE_LIGHTING, bytes(block[:LIGHTING_BLOCK_LEN]), 0)
                return True
            finally:
                os.close(fd)

    def update(
        self,
        *,
        mode: Optional[Any] = None,
        brightness: Optional[int] = None,
        speed: Optional[int] = None,
        direction: Optional[int] = None,
        rainbow: Optional[bool] = None,
        color: Optional[str] = None,
        rgb: Optional[Tuple[int, int, int]] = None,
        wasd_swap: Optional[bool] = None,
        win_lock: Optional[bool] = None,
        polling_rate: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        with self._lock:
            path = self.find_hidraw_path()
            if not path:
                return None
            fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
            try:
                block = self._read_lighting_block_fd(fd)
                if block is None:
                    # Firmware fallback defaults if read failed
                    block = bytearray(LIGHTING_BLOCK_LEN)
                    block[20] = 0xFF
                    block[25] = 0x02

                if mode is not None:
                    block[1] = resolve_mode(mode)
                if brightness is not None:
                    block[2] = _clamp(brightness, 0, 4)
                if speed is not None:
                    block[3] = _clamp(speed, 0, 4)
                if direction is not None:
                    block[4] = _clamp(direction, 0, 3)
                if rainbow is not None:
                    block[5] = 1 if rainbow else 0
                if color is not None:
                    r, g, b = parse_hex_color(color)
                    block[6], block[7], block[8] = r, g, b
                elif rgb is not None:
                    block[6] = _clamp(rgb[0], 0, 255)
                    block[7] = _clamp(rgb[1], 0, 255)
                    block[8] = _clamp(rgb[2], 0, 255)
                if wasd_swap is not None:
                    block[19] = 1 if wasd_swap else 0
                if win_lock is not None:
                    block[21] = 1 if win_lock else 0
                if polling_rate is not None:
                    block[22] = _clamp(polling_rate, 0, 3)

                self._send_chunked_fd(fd, CMD_WRITE_LIGHTING, bytes(block), 0)
                return parse_lighting_block(block)
            finally:
                os.close(fd)

    def apply_profile(self, profile: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Apply a profile dictionary (lighting, hardware options, optional per-key colors)."""
        per_key = profile.get("per_key")
        if per_key and isinstance(per_key, dict):
            buf = bytearray(128 * 3)
            for slot_str, hex_col in per_key.items():
                slot = int(slot_str)
                if 0 <= slot < 128:
                    r, g, b = parse_hex_color(hex_col)
                    buf[slot * 3 : slot * 3 + 3] = bytes((r, g, b))
            with self._lock:
                path = self.find_hidraw_path()
                if not path:
                    return None
                fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
                try:
                    self._send_chunked_fd(fd, CMD_WRITE_PERKEY, bytes(buf), PERKEY_OFFSET)
                finally:
                    os.close(fd)

        kwargs: Dict[str, Any] = {}
        for key in (
            "mode",
            "brightness",
            "speed",
            "direction",
            "rainbow",
            "color",
            "wasd_swap",
            "win_lock",
            "polling_rate",
        ):
            if key in profile and profile[key] is not None:
                kwargs[key] = profile[key]
        if per_key:
            kwargs["mode"] = MODE_CUSTOM
            kwargs["rainbow"] = False
        return self.update(**kwargs)
