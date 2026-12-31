"""Local detection only. Never use a screenshot to classify the foreground app."""
from functools import lru_cache
import os
from pathlib import Path, PureWindowsPath
import re
import struct
import time

from games import GAMES

KNOWN = {line.casefold() for line in GAMES.splitlines() if line}
HELPER = re.compile(
    r"launcher|crashreport|crashhandler|dedicatedserver|server$|unins|updater|"
    r"anticheat|battleye|bootstrap|^start_protected_game$|^setup$|^editor$|^unrealeditor|"
    r"^(?:steam|steamwebhelper|obs64|blender|chrome|msedge|firefox|vlc|discord|"
    r"wallpaper32|wallpaper64|soundpad|unity|javaw?|pythonw?|explorer)$", re.I)
GAME_TYPES = {"game", "demo", "beta", "playtest"}


def steam_home():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            return Path(winreg.QueryValueEx(key, "SteamPath")[0])
    except (ImportError, OSError):
        return Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Steam"


def records(data):
    """Read Steam's split appinfo v42 index, shared key table and binary KV records."""
    if len(data) < 44 or data[:4] != b"*DV\x07":
        return
    count, index_size, _, key_size = struct.unpack_from("<4I", data, 16)
    keys_at = 44 + index_size
    base = keys_at + key_size
    if index_size != count * 80 or base > len(data):
        return
    keys = data[keys_at:base].lower().split(b"\0")

    def field(name):
        return b"\x01" + struct.pack("<I", keys.index(name))

    if b"type" not in keys or b"common" not in keys:
        return
    common = b"\x00" + struct.pack("<I", keys.index(b"common"))
    kind = field(b"type")
    exe = field(b"executable") if b"executable" in keys else None
    for pos in range(44, keys_at, 80):
        appid, offset, size = struct.unpack_from("<3I", data, pos)
        if size < 20 or base + offset + size > len(data):
            continue
        body = data[base + offset + 20:base + offset + size]
        if common not in body:
            continue
        info = body.partition(common)[2]
        category = info.partition(kind)[2].partition(b"\0")[0].lower()
        if not category:
            continue
        paths = set()
        if exe:
            for part in body.split(exe)[1:]:
                value = part.partition(b"\0")[0].decode("utf-8", "replace").strip('" ')
                if value.lower().endswith(".exe"):
                    paths.add(PureWindowsPath(value))
        yield appid, (category.decode("ascii", "replace"), paths)


@lru_cache(maxsize=2)
def steam_catalog(home, epoch):
    result = {}
    for shard in (home / "appcache" / "appinfo").glob("appinfo_*.vdf"):
        try:
            if shard.stat().st_size <= 16_777_216:
                result.update(records(shard.read_bytes()))
        except (OSError, ValueError, struct.error):
            continue
    return result


@lru_cache(maxsize=16)
def installations(steamapps, epoch):
    apps = {}
    for manifest in steamapps.glob("appmanifest_*.acf"):
        try:
            appid = int(manifest.stem.split("_")[-1])
            with manifest.open(encoding="utf-8", errors="replace") as f:
                match = re.search(r'"installdir"\s+"([^"]+)"', f.read(65536), re.I)
            if match:
                apps[match[1].casefold()] = appid
        except (OSError, ValueError):
            continue
    return apps


def steam_match(path, epoch):
    for parent in path.parents:
        if parent.name.lower() != "common" or parent.parent.name.lower() != "steamapps":
            continue
        relative = path.relative_to(parent)
        appid = installations(parent.parent, epoch).get(relative.parts[0].casefold())
        if not appid:
            return ""
        metadata = steam_catalog(steam_home(), epoch).get(appid)
        if not metadata:
            return ""
        category, paths = metadata
        if category not in GAME_TYPES:
            return "blocked"
        if PureWindowsPath(*relative.parts[1:]) in paths:
            return "Steam"
        return ""
    return ""


def engine(path):
    folder = path.parent
    data = folder / (path.stem + "_Data")
    if (folder / "UnityPlayer.dll").is_file() and (data / "globalgamemanagers").is_file():
        return "Unity"
    if (folder.name.lower() in ("win64", "win32") and folder.parent.name.lower() == "binaries"
            and path.stem.lower().endswith(("-win64-shipping", "-win32-shipping"))
            and (folder.parent.parent / "Content" / "Paks").is_dir()):
        return "Unreal Engine"
    pack = path.with_suffix(".pck")
    if pack.is_file():
        with pack.open("rb") as f:
            if f.read(4) == b"GDPC":
                return "Godot"
    return ""


@lru_cache(maxsize=256)
def automatic(path, epoch, use_engines):
    if HELPER.search(path.stem) or path.drive.startswith("\\\\"):
        return ""
    try:
        if not path.is_file():
            return ""
        match = steam_match(path, epoch)
        if match == "blocked":
            return ""
        return match or (engine(path) if use_engines else "")
    except OSError:
        return ""


def identify(path, config):
    p = PureWindowsPath(path)
    if not p.is_absolute() or p.suffix.lower() != ".exe":
        return ""
    for field in ("exclude", "games"):
        for item in config.get(field, "").split(";"):
            value = PureWindowsPath(item.strip().strip('"'))
            if p == value or (field == "exclude" and PureWindowsPath(p.name) == value):
                return "" if field == "exclude" else "Свой список"
    relative = str(p).casefold().partition("\\steamapps\\common\\")[2]
    if config.get("known", True) and relative in KNOWN:
        return "Встроенный список"
    if config.get("auto_detect", True):
        return automatic(Path(path), int(time.monotonic() // 300), config.get("engines", True))
    return ""

