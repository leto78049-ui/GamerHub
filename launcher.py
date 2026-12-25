#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GamerHub — личный лаунчер для Geometry Dash, Roblox и Minecraft.

Запуск: python launcher.py  (или GamerHub.bat)
Зависимостей нет — только стандартная библиотека Python + tkinter.
"""

import ctypes
import json
import math
import os
import queue
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox

APP_NAME = "GamerHub"
APP_VERSION = "1.0"
CONFIG_DIR = Path(os.environ.get("APPDATA", str(Path.home()))) / "GamerHub"
CONFIG_FILE = CONFIG_DIR / "config.json"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LAUNCH_GRACE = 25.0  # сек: сколько ждём появления процесса после запуска

# ── палитра ──────────────────────────────────────────────────────────────────
BG = "#0a0e1c"
CARD = "#151b33"
CARD_BORDER = "#283158"
PANEL = "#111731"
TEXT = "#f2f5ff"
TEXT_DIM = "#95a0c7"
TEXT_FAINT = "#6e79a3"
BTN_BG = "#222b4d"
BTN_HOVER = "#2f3a66"
BTN_FG = "#e2e7ff"
BTN_DISABLED_BG = "#1a2140"
BTN_DISABLED_FG = "#59638a"
SUCCESS = "#5fe39a"
SUCCESS_BG = "#143224"
WARN = "#ffb35c"
WARN_BG = "#3a2a16"
INFO = "#82b4ff"
INFO_BG = "#182a4c"

SCALE = 1.0


def S(value):
    """Масштабирование пикселей под DPI."""
    return max(1, int(round(value * SCALE)))


def tint(hex_color, base_hex, amount):
    """Смешать hex_color с base_hex: amount — доля первого цвета."""
    a = hex_color.lstrip("#")
    b = base_hex.lstrip("#")
    ca = tuple(int(a[i:i + 2], 16) for i in (0, 2, 4))
    cb = tuple(int(b[i:i + 2], 16) for i in (0, 2, 4))
    mixed = tuple(int(round(ca[i] * amount + cb[i] * (1 - amount))) for i in range(3))
    return "#{:02x}{:02x}{:02x}".format(*mixed)


# ── описание игр ─────────────────────────────────────────────────────────────
GAMES = [
    {
        "id": "geometry_dash",
        "name": "Geometry Dash",
        "tagline": "Ритм-платформер · RobTop",
        "accent": "#ffd23f",
        "accent_hover": "#ffe066",
        "accent_fg": "#171a2b",
        "icon": "geometry_dash",
        "proc_names": ["geometrydash.exe"],
    },
    {
        "id": "roblox",
        "name": "Roblox",
        "tagline": "Игровая платформа",
        "accent": "#ff5450",
        "accent_hover": "#ff6f6b",
        "accent_fg": "#ffffff",
        "icon": "roblox",
        "proc_names": ["robloxplayerbeta.exe", "robloxplayerlauncher.exe"],
    },
    {
        "id": "minecraft",
        "name": "Minecraft",
        "tagline": "Песочница · Mojang",
        "accent": "#62c554",
        "accent_hover": "#7ada6c",
        "accent_fg": "#0c1f09",
        "icon": "minecraft",
        "proc_names": ["minecraftlauncher.exe", "minecraft.exe", "javaw.exe"],
    },
]
GAMES_BY_ID = {g["id"]: g for g in GAMES}


# ── конфигурация ─────────────────────────────────────────────────────────────
class Config:
    def __init__(self):
        self.lock = threading.RLock()
        self.paths = {}
        self.playtime = {}
        self.load()

    def load(self):
        try:
            if CONFIG_FILE.is_file():
                data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
                self.paths = {str(k): str(v) for k, v in dict(data.get("paths", {})).items()}
                self.playtime = {str(k): int(v) for k, v in dict(data.get("playtime", {})).items()}
        except Exception:
            self.paths = {}
            self.playtime = {}

    def save(self):
        with self.lock:
            try:
                CONFIG_DIR.mkdir(parents=True, exist_ok=True)
                payload = {"paths": self.paths, "playtime": self.playtime}
                CONFIG_FILE.write_text(
                    json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
                )
            except Exception as exc:
                print("GamerHub: не удалось сохранить конфиг:", exc, file=sys.stderr)


# ── поиск установленных игр ──────────────────────────────────────────────────
def _steam_roots():
    roots = []
    try:
        import winreg
        reg_paths = [
            (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam"),
        ]
        for hive, key_path in reg_paths:
            try:
                with winreg.OpenKey(hive, key_path) as key:
                    for value_name in ("SteamPath", "InstallPath"):
                        try:
                            value, _ = winreg.QueryValueEx(key, value_name)
                            if value:
                                roots.append(Path(value))
                        except OSError:
                            pass
            except OSError:
                pass
    except Exception:
        pass
    for base in (
        os.environ.get("ProgramFiles(x86)"),
        os.environ.get("ProgramFiles"),
        os.environ.get("ProgramW6432"),
    ):
        if base:
            roots.append(Path(base) / "Steam")
    for letter in "CDEFGH":
        roots.append(Path(f"{letter}:\\SteamLibrary"))
        roots.append(Path(f"{letter}:\\Steam"))
        roots.append(Path(f"{letter}:\\Games\\SteamLibrary"))

    result, seen = [], set()
    for root in roots:
        try:
            key = str(root).lower()
            if key not in seen and root.is_dir():
                seen.add(key)
                result.append(root)
        except OSError:
            pass
    return result


def _steam_libraries(steam_root):
    libs = [steam_root]
    vdf = steam_root / "steamapps" / "libraryfolders.vdf"
    if vdf.is_file():
        try:
            text = vdf.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            text = ""
        for pattern in (r'"path"\s+"([^"]+)"', r'"\d+"\s+"([^"]+)"'):
            for match in re.finditer(pattern, text):
                raw = match.group(1).replace("\\\\", "\\")
                libs.append(Path(raw))
    result, seen = [], set()
    for lib in libs:
        key = str(lib).lower()
        if key not in seen:
            seen.add(key)
            result.append(lib)
    return result


def detect_geometry_dash():
    for root in _steam_roots():
        for lib in _steam_libraries(root):
            exe = lib / "steamapps" / "common" / "Geometry Dash" / "GeometryDash.exe"
            try:
                if exe.is_file():
                    return exe
            except OSError:
                pass
    # Копии не из Steam: рядом с лаунчером и в типичных папках на дисках
    app_dir = Path(__file__).resolve().parent
    candidates = [
        app_dir.parent / "Geometry Dash" / "GeometryDash.exe",
        app_dir / "Geometry Dash" / "GeometryDash.exe",
    ]
    for letter in "CDEFGH":
        candidates.append(Path(f"{letter}:\\XboxGames\\Geometry Dash\\GeometryDash.exe"))
        candidates.append(Path(f"{letter}:\\Games\\Geometry Dash\\GeometryDash.exe"))
        candidates.append(Path(f"{letter}:\\Geometry Dash\\GeometryDash.exe"))
    for exe in candidates:
        try:
            if exe.is_file():
                return exe
        except OSError:
            pass
    return None


def detect_roblox():
    local = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
    found = []
    versions = local / "Roblox" / "Versions"
    try:
        if versions.is_dir():
            for folder in versions.iterdir():
                exe = folder / "RobloxPlayerBeta.exe"
                if exe.is_file():
                    found.append(exe)
    except OSError:
        pass
    found.sort(key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)
    extras = [
        local / "Roblox" / "Player" / "RobloxPlayerBeta.exe",
        local / "Roblox" / "RobloxPlayerLauncher.exe",
        local / "Roblox" / "Player" / "RobloxPlayerLauncher.exe",
    ]
    for extra in extras:
        try:
            if extra.is_file():
                found.append(extra)
        except OSError:
            pass
    return found[0] if found else None


def detect_minecraft():
    pf86 = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
    pf = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
    local = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
    appdata = Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming")))
    mc_dir = appdata / ".minecraft"
    candidates = [
        pf86 / "Minecraft Launcher" / "MinecraftLauncher.exe",
        local / "Programs" / "Minecraft Launcher" / "MinecraftLauncher.exe",
        pf / "Minecraft Launcher" / "MinecraftLauncher.exe",
        Path(r"C:\XboxGames\Minecraft Launcher\Content\MinecraftLauncher.exe"),
        local / "Programs" / "PrismLauncher" / "prismlauncher.exe",
        pf / "PrismLauncher" / "prismlauncher.exe",
        local / "Programs" / "MultiMC" / "MultiMC.exe",
        mc_dir / "TLauncher.exe",
        mc_dir / "LegacyLauncher.exe",
        local / "Programs" / "TL Legacy" / "tlauncher.exe",
    ]
    try:
        if mc_dir.is_dir():
            for item in mc_dir.iterdir():
                if item.is_file() and item.suffix.lower() == ".exe" and "launcher" in item.name.lower():
                    candidates.append(item)
    except OSError:
        pass
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            pass
    return None


DETECTORS = {
    "geometry_dash": detect_geometry_dash,
    "roblox": detect_roblox,
    "minecraft": detect_minecraft,
}


def protocol_available(name):
    try:
        import winreg
        checks = [
            (winreg.HKEY_CURRENT_USER, rf"Software\Classes\{name}"),
            (winreg.HKEY_CLASSES_ROOT, name),
        ]
        for hive, key_path in checks:
            try:
                with winreg.OpenKey(hive, key_path):
                    return True
            except OSError:
                pass
    except Exception:
        pass
    return False


def running_process_images():
    """Множество имён запущенных процессов в нижнем регистре."""
    try:
        out = subprocess.check_output(
            ["tasklist", "/FO", "CSV", "/NH"],
            creationflags=CREATE_NO_WINDOW,
            text=True,
            errors="ignore",
            timeout=6,
        )
    except Exception:
        return set()
    names = set()
    for line in out.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith('"'):
            first = line.split('","', 1)[0].lstrip('"').strip().lower()
            if first:
                names.add(first)
        else:
            names.add(line.split()[0].lower())
    return names


# ── форматирование ───────────────────────────────────────────────────────────
def fmt_duration(seconds):
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds} с"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} мин"
    hours, minutes = divmod(minutes, 60)
    if hours < 24:
        return f"{hours} ч {minutes} мин" if minutes else f"{hours} ч"
    days, hours = divmod(hours, 24)
    return f"{days} д {hours} ч" if hours else f"{days} д"


def fmt_clock(seconds):
    seconds = max(0, int(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def shorten_path(path, max_len=46):
    text = str(path)
    if len(text) <= max_len:
        return text
    parts = Path(text).parts
    tail = ""
    for part in reversed(parts[1:]):
        candidate = part + ("\\" + tail if tail else "")
        if len(candidate) + 3 > max_len:
            break
        tail = candidate
    if tail:
        return "…\\" + tail
    return "…" + text[-(max_len - 1):]


def format_path_two_lines(path, max_len=38):
    """Короткий путь для карточки: каталог (с «…») и имя файла с новой строки."""
    text = str(path)
    p = Path(text)
    name = p.name or text
    if len(text) <= max_len:
        return text
    tail = ""
    for part in reversed(p.parts[:-1][1:]):
        candidate = part + ("\\" + tail if tail else "")
        if len(candidate) + 2 > max_len:
            break
        tail = candidate
    if not tail:
        return "…" + name[-(max_len - 1):]
    if len(name) > max_len:
        name = name[:max_len - 1] + "…"
    return f"…\\{tail}\n{name}"


def valid_exe(path_str):
    if not path_str:
        return None
    try:
        p = Path(path_str)
        return p if p.is_file() else None
    except OSError:
        return None


# ── рисование и кастомные виджеты ────────────────────────────────────────────
def round_rect(canvas, x1, y1, x2, y2, radius, **kwargs):
    r = max(0.0, min(float(radius), (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    if r <= 0.5:
        return canvas.create_rectangle(x1, y1, x2, y2, **kwargs)
    pts = [
        x1 + r, y1, x1 + r, y1, x2 - r, y1, x2 - r, y1,
        x2, y1, x2, y1 + r, x2, y1 + r, x2, y2 - r, x2, y2 - r,
        x2, y2, x2 - r, y2, x2 - r, y2, x1 + r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y2 - r, x1, y1 + r, x1, y1 + r, x1, y1,
    ]
    return canvas.create_polygon(pts, smooth=True, splinesteps=24, **kwargs)


class RoundedPanel(tk.Canvas):
    """Панель со скруглённым фоном; содержимое кладётся в .content."""

    def __init__(self, parent, *, bg, border, radius, padding,
                 parent_bg=None, width=300, height=300):
        super().__init__(parent, width=width, height=height,
                         bg=parent_bg or parent["bg"], highlightthickness=0, bd=0)
        self._bg = bg
        self._border = border
        self._radius = radius
        self._padding = padding
        self.content = tk.Frame(self, bg=bg)
        self._win = self.create_window(padding, padding, anchor="nw", window=self.content)
        self.bind("<Configure>", self._on_configure)

    def _on_configure(self, event):
        w, h = event.width, event.height
        if w < 4 or h < 4:
            return
        self.delete("panel_bg")
        round_rect(self, 0.75, 0.75, w - 0.75, h - 0.75, self._radius,
                   fill=self._bg, outline=self._border, width=1.5, tags="panel_bg")
        self.tag_lower("panel_bg")
        pad = self._padding
        self.coords(self._win, pad, pad)
        self.itemconfigure(self._win, width=max(1, w - 2 * pad), height=max(1, h - 2 * pad))


class RButton(tk.Canvas):
    """Кнопка со скруглёнными углами на Canvas."""

    def __init__(self, parent, text, command, *, bg, fg, hover_bg=None,
                 font=("Segoe UI", 11, "bold"), height=42, radius=12, padx=16,
                 parent_bg=None, disabled_bg=BTN_DISABLED_BG, disabled_fg=BTN_DISABLED_FG):
        super().__init__(parent, bg=parent_bg or parent["bg"], highlightthickness=0, bd=0,
                         height=height, width=40, cursor="hand2")
        self._text = text
        self._command = command
        self._bg = bg
        self._fg = fg
        self._hover_bg = hover_bg or tint(bg, "#ffffff", 0.5)
        self._disabled_bg = disabled_bg
        self._disabled_fg = disabled_fg
        self._font = font
        self._radius = radius
        self._padx = padx
        self._enabled = True
        self._hover = False
        self._update_natural_width()
        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonRelease-1>", self._on_release)

    def _update_natural_width(self):
        try:
            nat = tkfont.Font(font=self._font).measure(self._text) + 2 * self._padx
        except Exception:
            nat = 80
        self.configure(width=max(nat, 16))

    def _redraw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w <= 1 or h <= 1:
            w, h = int(float(self["width"])), int(float(self["height"]))
        if self._enabled:
            fill = self._hover_bg if self._hover else self._bg
            fg = self._fg
        else:
            fill, fg = self._disabled_bg, self._disabled_fg
        rr = min(self._radius, h / 2.0)
        round_rect(self, 1, 1, w - 1, h - 1, rr, fill=fill, outline="")
        self.create_text(w / 2.0, h / 2.0 + 0.5, text=self._text, fill=fg,
                         font=self._font, anchor="center")

    def set_state(self, text=None, enabled=None, *, bg=None, fg=None,
                  hover_bg=None, disabled_bg=None, disabled_fg=None):
        if text is not None and text != self._text:
            self._text = text
            self._update_natural_width()
        if bg is not None:
            self._bg = bg
        if fg is not None:
            self._fg = fg
        if hover_bg is not None:
            self._hover_bg = hover_bg
        if disabled_bg is not None:
            self._disabled_bg = disabled_bg
        if disabled_fg is not None:
            self._disabled_fg = disabled_fg
        if enabled is not None and enabled != self._enabled:
            self._enabled = enabled
            self.configure(cursor="hand2" if enabled else "arrow")
            if not enabled:
                self._hover = False
        self._redraw()

    def _on_enter(self, _e):
        if self._enabled:
            self._hover = True
            self._redraw()

    def _on_leave(self, _e):
        if self._hover:
            self._hover = False
            self._redraw()

    def _on_release(self, event):
        if (self._enabled and self._command
                and 0 <= event.x <= self.winfo_width()
                and 0 <= event.y <= self.winfo_height()):
            self._command()


class StatusPill(tk.Canvas):
    """Маленькая капсула-статус: точка + текст."""

    def __init__(self, parent, *, parent_bg, height=26, font=("Segoe UI", 9, "bold")):
        super().__init__(parent, bg=parent_bg, highlightthickness=0, bd=0,
                         height=height, width=60)
        self._font = font
        self._height = height

    def set(self, text, fg, bg):
        self.delete("all")
        f = tkfont.Font(font=self._font)
        tw = f.measure(text)
        dot, gap, pad = S(7), S(6), S(11)
        h = self._height
        w = pad + dot + gap + tw + pad
        self.configure(width=w)
        round_rect(self, 0.5, 0.5, w - 0.5, h - 0.5, h / 2.0, fill=bg, outline="")
        cy = h / 2.0
        self.create_oval(pad, cy - dot / 2.0, pad + dot, cy + dot / 2.0, fill=fg, outline="")
        self.create_text(pad + dot + gap, cy, text=text, fill=fg, font=self._font, anchor="w")


# ── иконки (рисуются на Canvas, без внешних файлов) ──────────────────────────
def _icon_geometry_dash(c):
    c.create_oval(8, 8, 104, 104, fill="#0f152e", outline="#3d361c", width=2)
    round_rect(c, 33, 31, 79, 77, 10, fill="#ffd23f", outline="#0f1322", width=3.5)
    for ex in (42, 61):
        round_rect(c, ex, 42, ex + 9, 56, 3, fill="#ffffff", outline="#0f1322", width=2.4)
        round_rect(c, ex + 4.5, 45, ex + 8.5, 53, 2, fill="#0f1322", outline="")
    c.create_arc(46, 55, 66, 71, start=200, extent=140, style="arc",
                 outline="#0f1322", width=3.2)


def _icon_roblox(c):
    c.create_oval(8, 8, 104, 104, fill="#0f152e", outline=tint("#ff5450", "#0f152e", 0.38), width=2)

    def tilted_square(cx, cy, half, angle):
        pts = []
        a = math.radians(angle)
        for dx, dy in ((-half, -half), (half, -half), (half, half), (-half, half)):
            pts.extend((cx + dx * math.cos(a) - dy * math.sin(a),
                        cy + dx * math.sin(a) + dy * math.cos(a)))
        return pts

    c.create_polygon(tilted_square(59, 60, 26, 14), fill="#6e2327", outline="")
    c.create_polygon(tilted_square(56, 56, 26, 14), fill="#ff5450", outline="")
    c.create_polygon(tilted_square(56, 56, 8.5, 14), fill="#0f152e", outline="")


def _icon_minecraft(c):
    c.create_oval(8, 8, 104, 104, fill="#0d1626", outline=tint("#62c554", "#0d1626", 0.38), width=2)
    # боковые грани
    c.create_polygon(26, 37, 56, 54, 56, 88, 26, 71, fill="#8b5a2b", outline="")
    c.create_polygon(56, 54, 86, 37, 86, 71, 56, 88, fill="#6d4521", outline="")
    # травяные полосы
    c.create_polygon(26, 37, 56, 54, 56, 63, 26, 46, fill="#68b23e", outline="")
    c.create_polygon(56, 54, 86, 37, 86, 46, 56, 63, fill="#569f34", outline="")
    # верхняя грань
    c.create_polygon(56, 20, 86, 37, 56, 54, 26, 37, fill="#7cc64b", outline="")
    # «пиксели» земли
    c.create_polygon(33, 58, 40, 62, 40, 69, 33, 65, fill="#7a4e25", outline="")
    c.create_polygon(45, 70, 52, 74, 52, 80, 45, 76, fill="#7a4e25", outline="")
    c.create_polygon(64, 68, 71, 64, 71, 71, 64, 75, fill="#5e3b1b", outline="")
    c.create_polygon(76, 55, 82, 51, 82, 58, 76, 62, fill="#5e3b1b", outline="")
    # контуры
    dark = "#0c1220"
    c.create_polygon(56, 20, 86, 37, 86, 71, 56, 88, 26, 71, 26, 37,
                     fill="", outline=dark, width=3)
    c.create_line(26, 37, 56, 54, 86, 37, fill=dark, width=2.4, joinstyle="round")
    c.create_line(56, 54, 56, 88, fill=dark, width=2.4)


ICON_DRAWERS = {
    "geometry_dash": _icon_geometry_dash,
    "roblox": _icon_roblox,
    "minecraft": _icon_minecraft,
}


def draw_icon(canvas, icon_name):
    ICON_DRAWERS[icon_name](canvas)
    if SCALE != 1.0:
        canvas.scale("all", 0, 0, SCALE, SCALE)


def make_app_icon(root):
    size = 32
    img = tk.PhotoImage(master=root, width=size, height=size)
    c1 = (91, 108, 255)
    c2 = (176, 92, 255)
    transparent = []
    rows = []
    for y in range(size):
        row = []
        for x in range(size):
            r = 7
            dx = max(r - x, x - (size - 1 - r), 0)
            dy = max(r - y, y - (size - 1 - r), 0)
            if dx * dx + dy * dy > r * r:
                row.append("#0a0e1c")
                transparent.append((x, y))
                continue
            t = (x + y) / (2.0 * (size - 1))
            col = [int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3)]
            if 11 <= x <= 23 and abs(y - 15.5) <= (23 - x) * 0.58:
                col = [255, 255, 255]
            row.append("#{:02x}{:02x}{:02x}".format(*col))
        rows.append("{" + " ".join(row) + "}")
    img.put(" ".join(rows))
    try:
        for x, y in transparent:
            img.transparency_set(x, y, True)
    except Exception:
        pass
    return img


# ── карточка игры ────────────────────────────────────────────────────────────
class GameCard:
    def __init__(self, parent, app, game, column):
        self.app = app
        self.game = game
        self.gid = game["id"]
        self.panel = RoundedPanel(parent, bg=CARD, border=CARD_BORDER, radius=S(20),
                                  padding=S(8), parent_bg=BG, width=S(310), height=S(430))
        self.panel.grid(row=0, column=column, sticky="nsew", padx=S(8))
        body = self.panel.content

        self.icon = tk.Canvas(body, width=S(112), height=S(112), bg=CARD, highlightthickness=0)
        self.icon.pack(pady=(S(14), S(2)))
        draw_icon(self.icon, game["icon"])

        tk.Label(body, text=game["name"], bg=CARD, fg=TEXT,
                 font=("Segoe UI", 16, "bold")).pack()
        tk.Label(body, text=game["tagline"], bg=CARD, fg=TEXT_DIM,
                 font=("Segoe UI", 9)).pack(pady=(S(1), 0))

        self.pill = StatusPill(body, parent_bg=CARD, height=S(26))
        self.pill.pack(anchor="center", pady=(S(10), S(2)))
        self.pill.set("Проверка…", TEXT_DIM, "#1b2242")

        self.path_lbl = tk.Label(body, text="", bg=CARD, fg=TEXT_FAINT,
                                 font=("Segoe UI", 9), justify="center", height=2,
                                 wraplength=S(240))
        self.path_lbl.pack(fill="x", padx=S(8), pady=(S(4), 0))

        self.time_lbl = tk.Label(body, text="Ещё не запускалась", bg=CARD, fg=TEXT_DIM,
                                 font=("Segoe UI", 9))
        self.time_lbl.pack(pady=(S(2), 0))

        tk.Frame(body, bg=CARD).pack(expand=True, fill="both")

        self.play_btn = RButton(
            body, "▶  Играть", lambda: app.on_play(self.gid),
            bg=game["accent"], fg=game["accent_fg"], hover_bg=game["accent_hover"],
            font=("Segoe UI", 12, "bold"), height=S(46), radius=S(13),
            padx=S(18), parent_bg=CARD,
        )
        self.play_btn.pack(fill="x", padx=S(10), pady=(S(6), S(8)))

        bottom = tk.Frame(body, bg=CARD)
        bottom.pack(fill="x", padx=S(10), pady=(0, S(8)))
        self.path_btn = RButton(
            bottom, "Указать путь", lambda: app.choose_path(self.gid),
            bg=BTN_BG, fg=BTN_FG, hover_bg=BTN_HOVER,
            font=("Segoe UI", 9, "bold"), height=S(36), radius=S(11),
            padx=S(12), parent_bg=CARD,
        )
        self.path_btn.pack(side="left", fill="x", expand=True)
        self.folder_btn = RButton(
            bottom, "Папка", lambda: app.open_folder(self.gid),
            bg=BTN_BG, fg=BTN_FG, hover_bg=BTN_HOVER,
            font=("Segoe UI", 9, "bold"), height=S(36), radius=S(11),
            padx=S(16), parent_bg=CARD,
        )
        self.folder_btn.pack(side="left", padx=(S(8), 0))

        self.panel.bind("<Configure>", self._on_resize, add="+")

    def _on_resize(self, event):
        wrap = max(S(140), event.width - S(56))
        if int(float(self.path_lbl.cget("wraplength"))) != wrap:
            self.path_lbl.configure(wraplength=wrap)

    def set_running_time(self, elapsed):
        self.play_btn.set_state(text=f"●  В игре  {fmt_clock(elapsed)}")


# ── сессия запущенной игры ───────────────────────────────────────────────────
@dataclass
class Session:
    game_id: str
    started: float
    names: set
    proc: object = None
    seen: bool = False
    missed: int = 0
    grace: float = LAUNCH_GRACE


WEEKDAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
MONTHS = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"]


# ── приложение ───────────────────────────────────────────────────────────────
class GamerHubApp:
    def __init__(self, root):
        self.root = root
        self.cfg = Config()
        self.events = queue.Queue()
        self.sessions = {}
        self.sessions_lock = threading.Lock()
        self.cards = {}
        self._stop_evt = threading.Event()
        self.protocols = {
            "steam": protocol_available("steam"),
            "roblox": protocol_available("roblox"),
        }

        self._build_ui()
        self.auto_detect()
        self.update_footer()
        self._tick_clock()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(200, self._drain_events)
        self._monitor_thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self._monitor_thread.start()

    # ── интерфейс ──
    def _build_ui(self):
        root = self.root
        root.configure(bg=BG)
        root.grid_columnconfigure(0, weight=1)
        root.grid_rowconfigure(1, weight=1)

        self._icon = make_app_icon(root)
        try:
            root.iconphoto(True, self._icon)
        except Exception:
            pass

        # Шапка
        header = tk.Frame(root, bg=BG)
        header.grid(row=0, column=0, sticky="ew", padx=S(30), pady=(S(20), S(4)))
        header.grid_columnconfigure(1, weight=1)

        tk.Label(header, image=self._icon, bg=BG, bd=0).grid(
            row=0, column=0, rowspan=2, sticky="w", padx=(0, S(10)))
        tk.Label(header, text="GamerHub", bg=BG, fg=TEXT,
                 font=("Segoe UI", 20, "bold")).grid(row=0, column=1, sticky="sw")
        tk.Label(header, text="твой личный игровой лаунчер", bg=BG, fg=TEXT_DIM,
                 font=("Segoe UI", 9)).grid(row=1, column=1, sticky="nw")

        right = tk.Frame(header, bg=BG)
        right.grid(row=0, column=2, rowspan=2, sticky="e")
        self.clock_lbl = tk.Label(right, text="", bg=BG, fg=TEXT_DIM, font=("Segoe UI", 9))
        self.clock_lbl.pack(side="left", padx=(0, S(14)))
        self.refresh_btn = RButton(
            right, "Найти игры", self.on_redetect,
            bg=BTN_BG, fg=BTN_FG, hover_bg=BTN_HOVER,
            font=("Segoe UI", 9, "bold"), height=S(36), radius=S(18),
            padx=S(16), parent_bg=BG,
        )
        self.refresh_btn.pack(side="left")

        # Карточки игр
        cards_wrap = tk.Frame(root, bg=BG)
        cards_wrap.grid(row=1, column=0, sticky="nsew", padx=S(22), pady=(S(10), S(6)))
        cards_wrap.grid_rowconfigure(0, weight=1)
        for i in range(len(GAMES)):
            cards_wrap.grid_columnconfigure(i, weight=1, uniform="cards")
        for i, game in enumerate(GAMES):
            self.cards[game["id"]] = GameCard(cards_wrap, self, game, i)

        # Журнал
        journal = RoundedPanel(root, bg=PANEL, border=CARD_BORDER, radius=S(16),
                               padding=S(8), parent_bg=BG, width=S(500), height=S(128))
        journal.grid(row=2, column=0, sticky="ew", padx=S(30), pady=(S(8), S(4)))
        jb = journal.content
        jhead = tk.Frame(jb, bg=PANEL)
        jhead.pack(fill="x", padx=S(8), pady=(S(2), 0))
        tk.Label(jhead, text="ЖУРНАЛ", bg=PANEL, fg=TEXT_FAINT,
                 font=("Segoe UI", 8, "bold")).pack(side="left")
        self.log_text = tk.Text(
            jb, bg=PANEL, fg="#aab4d8", font=("Consolas", 9), bd=0,
            highlightthickness=0, height=5, wrap="word", state="disabled",
            cursor="arrow", selectbackground="#2b3760", selectforeground="#ffffff",
            padx=S(4), pady=S(2),
        )
        self.log_text.pack(fill="both", expand=True, padx=S(6), pady=(S(2), S(2)))
        self.log_text.tag_configure("time", foreground="#55608a")
        self.log_text.tag_configure("info", foreground="#aab4d8")
        self.log_text.tag_configure("ok", foreground="#7fe0a0")
        self.log_text.tag_configure("warn", foreground="#ffc07a")
        self.log_text.tag_configure("error", foreground="#ff8585")

        # Подвал
        footer = tk.Frame(root, bg=BG)
        footer.grid(row=3, column=0, sticky="ew", padx=S(34), pady=(S(2), S(12)))
        tk.Label(footer, text=f"{APP_NAME} {APP_VERSION}", bg=BG, fg="#4d577c",
                 font=("Segoe UI", 8)).pack(side="left")
        self.footer_right = tk.Label(footer, text="", bg=BG, fg="#4d577c",
                                     font=("Segoe UI", 8))
        self.footer_right.pack(side="right")

    def _tick_clock(self):
        now = datetime.now()
        self.clock_lbl.configure(
            text=f"{WEEKDAYS[now.weekday()]}, {now.day} {MONTHS[now.month - 1]}  ·  {now.strftime('%H:%M')}")
        self.root.after(1000, self._tick_clock)

    def log(self, message, level="info"):
        stamp = datetime.now().strftime("%H:%M:%S")
        box = self.log_text
        box.configure(state="normal")
        box.insert("end", f"[{stamp}]  ", "time")
        box.insert("end", message + "\n", level)
        lines = int(box.index("end-1c").split(".")[0])
        if lines > 200:
            box.delete("1.0", f"{lines - 200}.0")
        box.see("end")
        box.configure(state="disabled")

    # ── состояние игр ──
    def valid_path(self, gid):
        return valid_exe(self.cfg.paths.get(gid, ""))

    def fallback(self, gid):
        if gid == "geometry_dash" and self.protocols.get("steam"):
            return "steam://rungameid/322170", "Steam"
        if gid == "roblox" and self.protocols.get("roblox"):
            return "roblox://", "Roblox"
        return None

    def auto_detect(self):
        found = 0
        for game in GAMES:
            gid = game["id"]
            if self.valid_path(gid):
                self.refresh_card(gid)
                continue
            try:
                detected = DETECTORS[gid]()
            except Exception as exc:
                detected = None
                self.log(f"{game['name']}: ошибка поиска — {exc}", "warn")
            if detected:
                self.cfg.paths[gid] = str(detected)
                found += 1
                self.log(f"{game['name']}: найдено — {shorten_path(detected, 64)}", "ok")
            else:
                fb = self.fallback(gid)
                if fb:
                    self.log(f"{game['name']}: не найдено локально, запуск через {fb[1]}", "info")
                else:
                    self.log(f"{game['name']}: не найдено — укажи путь вручную", "warn")
            self.refresh_card(gid)
        if found:
            self.cfg.save()

    def on_redetect(self):
        self.log("Повторный поиск игр…", "info")
        self.auto_detect()
        self.update_footer()

    def refresh_card(self, gid):
        card = self.cards[gid]
        game = GAMES_BY_ID[gid]
        accent = game["accent"]
        path = self.valid_path(gid)
        fb = self.fallback(gid)
        with self.sessions_lock:
            session = self.sessions.get(gid)
        running = session is not None

        playtime = self.cfg.playtime.get(gid, 0)
        card.time_lbl.configure(
            text=f"Наиграно: {fmt_duration(playtime)}" if playtime > 0 else "Ещё не запускалась")

        if running:
            elapsed = time.time() - session.started
            card.pill.set("В игре", accent, tint(accent, CARD, 0.16))
            card.play_btn.set_state(
                text=f"●  В игре  {fmt_clock(elapsed)}", enabled=False,
                disabled_bg=tint(accent, CARD, 0.14), disabled_fg=accent)
            card.path_btn.set_state(text="Изменить путь", enabled=False)
            card.folder_btn.set_state(enabled=bool(path))
        elif path:
            card.pill.set("Установлено", SUCCESS, SUCCESS_BG)
            card.play_btn.set_state(
                text="▶  Играть", enabled=True, bg=accent, fg=game["accent_fg"],
                hover_bg=game["accent_hover"], disabled_bg=BTN_DISABLED_BG,
                disabled_fg=BTN_DISABLED_FG)
            card.path_btn.set_state(text="Изменить путь", enabled=True)
            card.folder_btn.set_state(enabled=True)
        elif fb:
            card.pill.set(f"Через {fb[1]}", INFO, INFO_BG)
            card.play_btn.set_state(
                text="▶  Запустить", enabled=True, bg=accent, fg=game["accent_fg"],
                hover_bg=game["accent_hover"], disabled_bg=BTN_DISABLED_BG,
                disabled_fg=BTN_DISABLED_FG)
            card.path_btn.set_state(text="Указать путь", enabled=True)
            card.folder_btn.set_state(enabled=False)
        else:
            card.pill.set("Не найдено", WARN, WARN_BG)
            card.play_btn.set_state(
                text="Игра не найдена", enabled=False,
                disabled_bg=BTN_DISABLED_BG, disabled_fg=BTN_DISABLED_FG)
            card.path_btn.set_state(text="Указать путь", enabled=True)
            card.folder_btn.set_state(enabled=False)

        if path:
            card.path_lbl.configure(text=format_path_two_lines(path))
        elif fb:
            card.path_lbl.configure(text="Локально не найдена — запуск через приложение")
        else:
            card.path_lbl.configure(text="Нажми «Указать путь» и выбери .exe")

    def update_footer(self):
        available = 0
        for game in GAMES:
            gid = game["id"]
            if self.valid_path(gid) or self.fallback(gid):
                available += 1
        self.footer_right.configure(text=f"Доступно игр: {available} из {len(GAMES)}")

    # ── действия ──
    def on_play(self, gid):
        with self.sessions_lock:
            if gid in self.sessions:
                return
        path = self.valid_path(gid)
        if path:
            self.launch_exe(gid, path)
            return
        fb = self.fallback(gid)
        if fb:
            self.launch_uri(gid, fb[0], fb[1])
            return
        self.choose_path(gid)

    def _start_session(self, gid, proc, names, grace=LAUNCH_GRACE):
        session = Session(game_id=gid, started=time.time(), names=names, proc=proc, grace=grace)
        with self.sessions_lock:
            self.sessions[gid] = session
        self.refresh_card(gid)
        self.update_footer()

    def launch_exe(self, gid, path):
        game = GAMES_BY_ID[gid]
        try:
            proc = subprocess.Popen([str(path)], cwd=str(path.parent))
        except Exception as exc:
            self.log(f"{game['name']}: не удалось запустить — {exc}", "error")
            fb = self.fallback(gid)
            if fb:
                self.launch_uri(gid, fb[0], fb[1])
            else:
                messagebox.showerror("Ошибка запуска", f"Не удалось запустить {game['name']}:\n{exc}")
            return
        names = set(game["proc_names"])
        names.add(path.name.lower())
        self._start_session(gid, proc, names)
        self.log(f"Запуск: {game['name']} ({path.name})", "ok")

    def launch_uri(self, gid, uri, label):
        game = GAMES_BY_ID[gid]
        try:
            os.startfile(uri)
        except Exception as exc:
            self.log(f"{game['name']}: не удалось открыть {uri} — {exc}", "error")
            messagebox.showerror("Ошибка запуска", f"Не удалось запустить через {label}:\n{exc}")
            return
        names = set(game["proc_names"])
        self._start_session(gid, None, names, grace=75.0)
        self.log(f"Запуск {game['name']} через {label}…", "ok")

    def choose_path(self, gid, launch_after=False):
        game = GAMES_BY_ID[gid]
        current = self.valid_path(gid)
        initial = str(current.parent) if current else str(Path.home())
        filename = filedialog.askopenfilename(
            parent=self.root,
            title=f"Выберите исполняемый файл · {game['name']}",
            initialdir=initial,
            filetypes=[("Исполняемые файлы", "*.exe"), ("Все файлы", "*.*")],
        )
        if not filename:
            return
        p = Path(filename)
        if not p.is_file():
            messagebox.showwarning("Файл не найден", f"Файл не существует:\n{p}")
            return
        self.cfg.paths[gid] = str(p)
        self.cfg.save()
        self.log(f"{game['name']}: указан путь — {shorten_path(p, 64)}", "ok")
        self.refresh_card(gid)
        self.update_footer()
        if launch_after:
            self.on_play(gid)

    def open_folder(self, gid):
        path = self.valid_path(gid)
        if not path:
            return
        try:
            subprocess.Popen(["explorer", f"/select,{path}"])
        except Exception:
            try:
                os.startfile(str(path.parent))
            except Exception as exc:
                self.log(f"Не удалось открыть папку: {exc}", "error")

    # ── мониторинг процессов ──
    def _monitor_loop(self):
        while not self._stop_evt.is_set():
            with self.sessions_lock:
                has_sessions = bool(self.sessions)
            if has_sessions:
                images = running_process_images()
                now = time.time()
                snap = {}
                ended = []
                with self.sessions_lock:
                    for gid, s in list(self.sessions.items()):
                        elapsed = now - s.started
                        alive = False
                        if s.proc is not None and s.proc.poll() is None:
                            alive = True
                            s.seen = True
                        if not alive and (s.names & images):
                            alive = True
                            s.seen = True
                        if alive:
                            s.missed = 0
                            snap[gid] = elapsed
                        elif not s.seen:
                            if elapsed > s.grace:
                                ended.append((gid, 0, "не удалось отследить процесс игры"))
                                self.sessions.pop(gid, None)
                        else:
                            s.missed += 1
                            if s.missed >= 2:
                                ended.append((gid, elapsed, None))
                                self.sessions.pop(gid, None)
                for gid, elapsed, note in ended:
                    if elapsed > 0:
                        with self.cfg.lock:
                            self.cfg.playtime[gid] = self.cfg.playtime.get(gid, 0) + int(elapsed)
                        self.cfg.save()
                    self.events.put(("ended", gid, elapsed, note))
                self.events.put(("tick", snap))
            self._stop_evt.wait(2.0)

    def _drain_events(self):
        try:
            while True:
                ev = self.events.get_nowait()
                kind = ev[0]
                if kind == "tick":
                    snap = ev[1]
                    for gid, elapsed in snap.items():
                        with self.sessions_lock:
                            active = gid in self.sessions
                        if active and gid in self.cards:
                            self.cards[gid].set_running_time(elapsed)
                elif kind == "ended":
                    _, gid, elapsed, note = ev
                    game = GAMES_BY_ID[gid]
                    if note:
                        self.log(f"{game['name']}: {note}", "warn")
                    else:
                        self.log(f"{game['name']}: сессия завершена · {fmt_duration(elapsed)}", "ok")
                    self.refresh_card(gid)
                    self.update_footer()
        except queue.Empty:
            pass
        self.root.after(200, self._drain_events)

    def on_close(self):
        self._stop_evt.set()
        now = time.time()
        with self.sessions_lock:
            active = list(self.sessions.values())
            self.sessions.clear()
        changed = False
        with self.cfg.lock:
            for s in active:
                if s.seen:
                    elapsed = int(now - s.started)
                    if elapsed > 0:
                        self.cfg.playtime[s.game_id] = self.cfg.playtime.get(s.game_id, 0) + elapsed
                        changed = True
        if changed:
            self.cfg.save()
        self.root.destroy()


def main():
    global SCALE
    if sys.platform == "win32":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass

    root = tk.Tk()
    try:
        SCALE = max(1.0, root.winfo_fpixels("1i") / 96.0)
    except Exception:
        SCALE = 1.0

    root.title("GamerHub — твой игровой лаунчер")
    w, h = S(1120), S(770)
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    x = max(0, (sw - w) // 2)
    y = max(0, (sh - h) // 2 - S(20))
    root.geometry(f"{w}x{h}+{x}+{y}")
    root.minsize(S(960), S(690))

    GamerHubApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
