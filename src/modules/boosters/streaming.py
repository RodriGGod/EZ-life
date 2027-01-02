"""
Streaming booster: the apps and web pages the user opens to stream, chosen once
and opened together.

Stored in config.json under "boosters" > "streaming":
    {"apps": [{"nombre", "ruta", "args", "activo"}]}
`ruta` is a program (.exe), a shortcut (.lnk), a script (.bat, .cmd) or a web address.
"""
import os
import re
import struct

import psutil

from core.config import get_config
from core.logger import get_logger
from modules.detector import find_app
from utils.elevation import ElevationCancelled, launch

_log = get_logger('boosters')

_PF = "%PROGRAMFILES%"
_PF86 = "%PROGRAMFILES(X86)%"
# (name, [exe names in "App Paths"], [path patterns], arguments). Best effort:
# anything else is added by hand.
KNOWN_APPS = [
    ("OBS Studio", ["obs64.exe"], [_PF + r"\obs-studio\bin\64bit\obs64.exe"], ""),
    ("Streamlabs Desktop", [], [_PF + r"\Streamlabs OBS\Streamlabs OBS.exe"], ""),
    ("Elgato Stream Deck", ["StreamDeck.exe"], [_PF + r"\Elgato\StreamDeck\StreamDeck.exe"], ""),
    ("Elgato Wave Link", [], [_PF + r"\Elgato\WaveLink\WaveLink.exe"], ""),
    ("Voicemeeter", [], [
        _PF86 + r"\VB\Voicemeeter\voicemeeter8x64.exe",
        _PF86 + r"\VB\Voicemeeter\voicemeeterpro.exe",
        _PF86 + r"\VB\Voicemeeter\voicemeeter.exe",
    ], ""),
    # Discord's program folder changes with each update; its updater starts the current one
    ("Discord", [], [r"%LOCALAPPDATA%\Discord\Update.exe"], "--processStart Discord.exe"),
    ("Spotify", ["Spotify.exe"], [r"%APPDATA%\Spotify\Spotify.exe"], ""),
]

FILE_TYPES = (".exe", ".lnk", ".bat", ".cmd")
_SCRIPTS = (".bat", ".cmd")
_URL = re.compile(r"^https?://\S+$", re.IGNORECASE)


def is_url(ruta):
    return bool(_URL.match(ruta))


def _id(ruta):
    return ruta.lower()


def clean(app):
    """A stored or new entry made safe to use, or None if it is not valid."""
    if not isinstance(app, dict) or not isinstance(app.get("ruta"), str):
        return None
    ruta = app["ruta"].strip().strip('"')
    if not is_url(ruta) and not (os.path.isabs(ruta) and ruta.lower().endswith(FILE_TYPES)):
        return None
    nombre = app.get("nombre")
    if not isinstance(nombre, str) or not nombre.strip():
        nombre = re.sub(r"^https?://(www\.)?", "", ruta).rstrip("/") if is_url(ruta) \
            else os.path.splitext(os.path.basename(ruta.replace("\\", "/")))[0]
    args = app.get("args")
    return {
        "nombre": nombre.strip()[:80],
        "ruta": ruta,
        "args": args if isinstance(args, str) and not is_url(ruta) else "",
        "activo": app.get("activo") is not False,
    }


def _load(config):
    config.load()   # another EZLife process may have saved since
    stored = config.get_booster("streaming").get("apps", [])
    apps, seen = [], set()
    for app in stored if isinstance(stored, list) else []:
        app = clean(app)
        if app and _id(app["ruta"]) not in seen:
            seen.add(_id(app["ruta"]))
            apps.append(app)
    return apps


def _save(config, apps):
    return config.update_booster("streaming", {"apps": apps})


def _state(config, error=""):
    apps = _load(config)
    chosen = {_id(a["ruta"]) for a in apps} | {_target(a) for a in apps}
    shortcuts = desktop_shortcuts()
    suggested = []
    for nombre, exes, patterns, args in KNOWN_APPS:
        ruta = find_app(exes, patterns)
        if not ruta or _id(ruta) in chosen:
            continue
        # The user's own shortcut wins: it may carry arguments the program needs
        link = shortcuts.get(_id(ruta))
        if link and _id(link) in chosen:
            continue
        suggested.append({"nombre": nombre, "ruta": link or ruta, "args": "" if link else args})
    return {
        "ok": not error,
        "error": error,
        "apps": [{**a, "id": _id(a["ruta"]), "url": is_url(a["ruta"]),
                  "missing": not is_url(a["ruta"]) and not os.path.isfile(a["ruta"])} for a in apps],
        "suggested": suggested,
    }


def get(config=None):
    """
    Returns:
        dict: {"ok", "error", "apps": the set-up in opening order,
               "suggested": streaming apps found on this PC and not in it}
    """
    return _state(config or get_config())


def add(ruta, nombre="", args="", config=None):
    """Add a program, shortcut or web page to the set-up."""
    config = config or get_config()
    app = clean({"ruta": ruta, "nombre": nombre, "args": args})
    if app is None:
        return _state(config, "Write a web address (https://...) or the full path of an .exe, .lnk or .bat file")
    if not is_url(app["ruta"]) and not os.path.isfile(app["ruta"]):
        return _state(config, "That file does not exist")
    apps = _load(config)
    if any(_id(a["ruta"]) == _id(app["ruta"]) for a in apps):
        return _state(config, "It is already in your set-up")
    if not _save(config, apps + [app]):
        return _state(config, "Could not write the config file")
    return _state(config)


def remove(app_id, config=None):
    """Take an entry out of the set-up. Nothing is uninstalled or closed."""
    config = config or get_config()
    apps = _load(config)
    left = [a for a in apps if _id(a["ruta"]) != app_id]
    if len(left) != len(apps) and not _save(config, left):
        return _state(config, "Could not write the config file")
    return _state(config)


def set_active(app_id, active, config=None):
    """Switch an entry on or off without taking it out."""
    config = config or get_config()
    apps = _load(config)
    for app in apps:
        if _id(app["ruta"]) == app_id:
            app["activo"] = bool(active)
    if not _save(config, apps):
        return _state(config, "Could not write the config file")
    return _state(config)


def shortcut_target(path):
    """
    The program a .lnk shortcut opens, read from the file ([MS-SHLLINK]), or None
    when it does not say (a shortcut to a Store app, a broken file).
    """
    try:
        with open(path, "rb") as f:
            data = f.read(1024 * 1024)
        if struct.unpack_from("<I", data, 0)[0] != 0x4C:
            return None
        flags = struct.unpack_from("<I", data, 20)[0]
        at = 76
        if flags & 0x1:     # a list of shell ids comes first
            at += 2 + struct.unpack_from("<H", data, at)[0]
        if not flags & 0x2:
            return None
        header, info_flags, _, base = struct.unpack_from("<IIII", data, at + 4)
        if not info_flags & 0x1:    # not a file on a local drive
            return None
        suffix = struct.unpack_from("<I", data, at + 24)[0]
        if header >= 0x24:
            base, suffix = struct.unpack_from("<II", data, at + 28)

            def text(offset):
                end = at + offset
                while data[end:end + 2] not in (b"\0\0", b""):
                    end += 2
                return data[at + offset:end].decode("utf-16-le")
        else:
            def text(offset):
                raw = data[at + offset:data.index(b"\0", at + offset)]
                try:
                    return raw.decode("mbcs")
                except LookupError:     # not on Windows
                    return raw.decode("cp1252")
        return (text(base) + text(suffix)) or None
    except (OSError, ValueError, struct.error, UnicodeDecodeError):
        return None


def desktop_folders():
    """The user's desktop and the one shared by all users: Windows shows both as one."""
    places = [("USERPROFILE", "Desktop"), ("OneDrive", "Desktop"), ("OneDriveConsumer", "Desktop"),
              ("PUBLIC", "Desktop")]
    return [os.path.join(os.environ[name], folder) for name, folder in places if os.environ.get(name)]


def desktop_shortcuts():
    """{program path, lower case: its shortcut on the desktop}. The user's own desktop first."""
    found = {}
    for folder in desktop_folders():
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            continue
        for name in names:
            if name.lower().endswith(".lnk"):
                target = shortcut_target(os.path.join(folder, name))
                if target:
                    found.setdefault(target.lower(), os.path.join(folder, name))
    return found


def _target(app):
    """What stays open once the entry is started, lower case: a path, or a program name."""
    ruta = app["ruta"]
    started = re.search(r"--processStart\s+\"?([^\"\s]+)", app["args"])
    if started:                                 # an updater that starts the real program
        return started.group(1).lower()
    if ruta.lower().endswith(".lnk"):
        return (shortcut_target(ruta) or ruta).lower()
    return ruta.lower()


def running_programs():
    """
    What is open now, lower case: the path and the name of every program, and for
    command windows the scripts they run.
    """
    found = set()
    for proc in psutil.process_iter(["exe", "name"]):
        if not proc.info["exe"]:
            continue
        found.add(proc.info["exe"].lower())
        found.add((proc.info["name"] or "").lower())
        if (proc.info["name"] or "").lower() == "cmd.exe":
            try:
                line = " ".join(proc.cmdline()).lower()
            except psutil.Error:
                continue
            found.update(script for script in re.findall(r"[a-z]:\\[^\"]*?\.(?:bat|cmd)", line))
    return found


def _open(app):
    ruta = app["ruta"]
    if is_url(ruta):
        os.startfile(ruta)          # the default browser
    elif ruta.lower().endswith(".lnk"):
        launch(ruta, None)          # the shortcut brings its own arguments and folder
    else:
        # From its own folder: OBS and scripts do not find their files otherwise.
        # A script opens its own command window, which stays while it runs.
        launch(ruta, app["args"] or None, os.path.dirname(ruta))


def start(config=None):
    """
    Open every entry that is switched on, in order. What is already open is left
    as it is, also when two entries open the same program.

    Returns:
        dict: {"results": [{"nombre", "status": "opened" | "already" | "failed", "reason"}]}
    """
    config = config or get_config()
    running = running_programs()
    results = []
    for app in _load(config):
        if not app["activo"]:
            continue
        ruta, target = app["ruta"], _target(app)
        result = {"nombre": app["nombre"], "status": "opened", "reason": ""}
        if not is_url(ruta) and target in running:
            result["status"] = "already"
        elif not is_url(ruta) and not os.path.isfile(ruta):
            result.update(status="failed", reason="The file is no longer there")
        else:
            try:
                _open(app)
                running.add(target)
            except (ElevationCancelled, OSError) as e:
                result.update(status="failed", reason=str(e))
        results.append(result)
    _log.info(f"Streaming booster: {[(r['nombre'], r['status']) for r in results]}")
    return {"results": results}
