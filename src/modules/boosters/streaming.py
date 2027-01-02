"""
Streaming booster: the apps and web pages the user opens to stream, chosen once
and opened together.

Stored in config.json under "boosters" > "streaming":
    {"apps": [{"nombre", "ruta", "args", "activo", "cerrar"}]}
`cerrar` says whether "Close set-up" closes it too.
`ruta` is a program (.exe), a shortcut (.lnk), a script (.bat, .cmd) or a web address.
"""
import os
import re
import struct
import time

import psutil

from core.config import get_config
from core.logger import get_logger
from modules.detector import find_app
from utils import windows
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
# Not closed with the set-up unless the user says so: people keep them open after a stream
STAY_OPEN = ("discord.exe", "spotify.exe")
CLOSE_WAIT = 8.0    # seconds for a program to close once asked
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
        "cerrar": app["cerrar"] if isinstance(app.get("cerrar"), bool) else None,   # None: the default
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
    with_options = {target: link for target, link in shortcuts.items() if shortcut_has_arguments(link)}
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
        "apps": [{**a, "id": _id(a["ruta"]), "url": is_url(a["ruta"]), "cerrar": _closes(a),
                  "missing": not is_url(a["ruta"]) and not os.path.isfile(a["ruta"]),
                  # A desktop shortcut that opens this program with its own options
                  "shortcut": (not a["args"] and with_options.get(_id(a["ruta"]))) or ""} for a in apps],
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


def set_closes(app_id, closes, config=None):
    """Choose whether "Close set-up" closes an entry too."""
    config = config or get_config()
    apps = _load(config)
    for app in apps:
        if _id(app["ruta"]) == app_id:
            app["cerrar"] = bool(closes)
    if not _save(config, apps):
        return _state(config, "Could not write the config file")
    return _state(config)


def use_shortcut(app_id, config=None):
    """Swap a program in the set-up for the desktop shortcut that opens it with its options."""
    config = config or get_config()
    apps = _load(config)
    link = desktop_shortcuts().get(app_id)
    if link and not any(_id(a["ruta"]) == _id(link) for a in apps):
        for app in apps:
            if _id(app["ruta"]) == app_id:
                app["ruta"] = link
        if not _save(config, apps):
            return _state(config, "Could not write the config file")
    return _state(config)


def _closes(app):
    """Does "Close set-up" close this entry? A web page is a tab of the browser: never."""
    if is_url(app["ruta"]):
        return False
    if app["cerrar"] is not None:
        return app["cerrar"]
    return os.path.basename(_target(app)) not in STAY_OPEN


def shortcut_has_arguments(path):
    """Does a .lnk shortcut pass options to its program? (HasArguments in its header)"""
    try:
        with open(path, "rb") as f:
            header = f.read(24)
        return len(header) == 24 and bool(struct.unpack_from("<I", header, 20)[0] & 0x20)
    except OSError:
        return False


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


def read_processes():
    """Every running process: {"proc", "pid", "ppid", "name", "exe", "created"}, names in lower case."""
    found = []
    for proc in psutil.process_iter(["pid", "ppid", "name", "exe", "create_time"]):
        info = proc.info
        found.append({"proc": proc, "pid": info["pid"], "ppid": info["ppid"],
                      "name": (info["name"] or "").lower(), "exe": (info["exe"] or "").lower(),
                      "created": info["create_time"] or 0})
    return found


def _command_line(proc):
    try:
        return " ".join(proc.cmdline()).lower()
    except psutil.Error:
        return ""


def _folder(proc):
    try:
        return proc.cwd().lower().rstrip("\\/")
    except psutil.Error:
        return ""


def members(app, processes):
    """
    The running processes of an entry. For a program, the ones with its path. For
    a script: the command window that runs it, everything that window started,
    and programs left behind by it (their starter is gone) that work in the
    script's folder. Nothing else: other Python or Node programs are not touched.
    """
    target = _target(app)
    if not target.endswith(_SCRIPTS):
        key = "exe" if os.path.isabs(target) else "name"
        return [p for p in processes if p[key] == target]

    by_pid = {p["pid"]: p for p in processes}
    found = {p["pid"] for p in processes if p["name"] == "cmd.exe" and target in _command_line(p["proc"])}

    def parent(p):
        candidate = by_pid.get(p["ppid"])
        # A parent created later is another process that got its number
        return candidate if candidate and candidate["created"] <= p["created"] else None

    grew = True
    while grew:
        grew = False
        for p in processes:
            up = parent(p)
            if p["pid"] not in found and up and up["pid"] in found:
                found.add(p["pid"])
                grew = True
    folder = os.path.dirname(target)
    me = os.getpid()
    for p in processes:
        if p["pid"] not in found and p["pid"] != me and p["exe"] and parent(p) is None \
                and p["name"] != "explorer.exe" and _folder(p["proc"]) == folder:
            found.add(p["pid"])
            grew = True
    while grew:     # and what those started
        grew = False
        for p in processes:
            up = parent(p)
            if p["pid"] not in found and up and up["pid"] in found:
                found.add(p["pid"])
                grew = True
    return [p for p in processes if p["pid"] in found]


def _alive(group):
    return [p for p in group if p["proc"].is_running()]


def stop(config=None):
    """
    Close the entries that are switched on and marked to close. A program is
    asked to close like its X button does, also when it sits in the tray, and is
    never ended by force: if it asks something (OBS while live or recording) it
    stays open. A script has no such button: its processes are ended.

    Returns:
        dict: {"results": [{"nombre", "status": "closed" | "not_open" | "still_open" | "failed", "reason"}]}
    """
    config = config or get_config()
    processes = read_processes()
    groups = []
    for app in _load(config):
        if app["activo"] and _closes(app):
            groups.append((app, members(app, processes), _target(app).endswith(_SCRIPTS)))

    shown = windows.visible_windows(hidden_too=True)
    for app, group, script in groups:
        if script:
            for p in reversed(group):       # what it started first
                try:
                    p["proc"].terminate()
                except psutil.Error:
                    pass
        else:
            windows.ask_to_close([handle for p in group for handle in shown.get(p["pid"], [])])

    deadline = time.time() + CLOSE_WAIT
    while any(_alive(group) for _, group, _ in groups) and time.time() < deadline:
        time.sleep(0.25)

    results = []
    for app, group, script in groups:
        result = {"nombre": app["nombre"], "status": "closed", "reason": ""}
        if not group:
            result["status"] = "not_open"
        elif _alive(group) and script:
            result.update(status="failed", reason="Windows did not allow ending it")
        elif _alive(group):
            result.update(status="still_open", reason="It may be asking you something, or it stays in the tray. Close it yourself")
        results.append(result)
    _log.info(f"Streaming booster, cerrar: {[(r['nombre'], r['status']) for r in results]}")
    return {"results": results}
