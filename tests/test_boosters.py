import struct

import pytest

from modules.boosters import game, rules, streaming

ME = r"PC\me"
WINDOWS = r"C:\Windows"


# --- Game booster: what is never listed ---

@pytest.mark.parametrize("exe, user, company, protected", [
    (r"C:\Windows\explorer.exe", ME, "Microsoft Corporation", True),
    (r"C:\WINDOWS\System32\svchost.exe", ME, "Microsoft Corporation", True),
    (r"C:\Program Files\Thing\service.exe", r"NT AUTHORITY\SYSTEM", "Thing", True),
    (None, ME, None, True),                                    # Windows did not let us look
    (r"C:\Program Files\Thing\thing.exe", None, "Thing", True),
    (r"C:\Program Files\Avast Software\Avast\AvastUI.exe", ME, "AVAST Software", True),
    (r"C:\Program Files\NVIDIA Corporation\NVIDIA app\CEF\NVIDIA Overlay.exe", ME, "NVIDIA Corporation", True),
    (r"C:\Program Files\Realtek\Audio\RtkAudUService64.exe", ME, "Realtek Semiconductor", True),
    (r"C:\Program Files\EZLife\controlador.exe", ME, None, True),
    (r"C:\Program Files\Google\Chrome\Application\chrome.exe", ME, "Google LLC", False),
    (r"C:\WindowsApps2\app.exe", ME, None, False),            # only looks like the Windows folder
    (r"C:\Apps\Intelligent Notes\notes.exe", ME, "Intelligent Notes Ltd", False),
])
def test_is_protected(exe, user, company, protected):
    assert rules.is_protected(exe, user, lambda _: company, ME, WINDOWS) is protected


def test_company_is_not_read_for_windows_programs():
    def fail(_):
        raise AssertionError("not needed")
    assert rules.is_protected(r"C:\Windows\System32\cmd.exe", ME, fail, ME, WINDOWS)


BIG = 500 * 1024 ** 2


@pytest.mark.parametrize("exe, company, kind", [
    (r"C:\Program Files\Google\Chrome\Application\chrome.exe", "Google LLC", "close"),
    (r"C:\Program Files\Microsoft OneDrive\OneDrive.exe", "Microsoft Corporation", "close"),   # known extra
    (r"C:\Users\me\AppData\Local\Medal\Medal.exe", "Medal B.V.", "close"),
    (r"C:\Program Files (x86)\Steam\steam.exe", "Valve Corporation", "optional"),
    (r"C:\Users\me\AppData\Local\Discord\app-1.0\Discord.exe", "Discord Inc.", "optional"),
    (r"D:\SteamLibrary\steamapps\common\Game\game.exe", "Studio", "optional"),              # a game
    (r"C:\Program Files\WindowsApps\Microsoft.Thing\Thing.exe", "Microsoft Corporation", "keep"),   # maybe Windows
    (r"C:\Program Files\ASUS\ARMOURY CRATE Service\NoiseCancelingEngine.exe", "ASUS", "keep"),
    (r"C:\Program Files\ASUS\ArmourySocketServer\ArmourySocketServer.exe", "ASUSTeK COMPUTER INC.", "keep"),
    (r"C:\Program Files\LGHUB\lghub.exe", "Logitech, Inc.", "keep"),
    (r"C:\Program Files (x86)\ASUS\ArmouryDevice\asus_framework.exe", "Node.js", "keep"),      # by folder
    (r"C:\Program Files\Maker\AacHal.exe", "ASUSTeK Computer Inc.", "keep"),
    (r"C:\Program Files\Microsoft GameInput\x64\GameInput.exe", "Microsoft Corporation", "keep"),
    (r"C:\Program Files\nodejs\node.exe", "Node.js", "optional"),                            # maybe his work
    (r"C:\Users\me\AppData\Local\Programs\Python\Python312\python.exe", "Python Software Foundation", "optional"),
    (r"C:\Program Files\WindowsApps\Microsoft.WindowsTerminal\OpenConsole.exe", "Microsoft Corporation", "optional"),
    (r"C:\Program Files\Riot Vanguard\vgtray.exe", "Riot Games, Inc.", "keep"),
    (r"C:\Apps\Unknown\unknown.exe", "Maker Inc", "close"),                                   # the booster decides
    (r"C:\Apps\Unknown\unknown.exe", None, "close"),
])
def test_classify(exe, company, kind):
    found, category, why = rules.classify(exe, company, memory=BIG)
    assert found == kind and why
    assert bool(category) is (kind != "keep")


def test_unknown_program_says_what_is_known_about_it():
    why = rules.classify(r"C:\Apps\x\x.exe", "Maker Inc", "Photo Tool", memory=BIG)[2]
    assert "Photo Tool" in why and "Maker Inc" in why
    assert "not stated" in rules.classify(r"C:\Apps\x\x.exe", None, memory=BIG)[2]


@pytest.mark.parametrize("memory, cpu, window, kind", [
    (4 * 1024 ** 2, 0, False, "keep"),      # small and idle in the background: not worth closing
    (4 * 1024 ** 2, 0, True, "close"),      # an app the user has open
    (4 * 1024 ** 2, 3, False, "close"),     # busy
    (BIG, 0, False, "close"),               # big
])
def test_unknown_program_is_offered_only_when_closing_it_helps(memory, cpu, window, kind):
    assert rules.classify(r"C:\Apps\x\x.exe", "Maker Inc", None, memory, cpu, window)[0] == kind


# --- Game booster: grouping ---

def _proc(pid, ppid, exe, created=None):
    return {"pid": pid, "ppid": ppid, "exe": exe, "created": created if created is not None else pid,
            "name": exe.rpartition("\\")[2] if exe else ""}


def test_group_puts_helpers_with_their_app_and_leaves_started_programs_apart():
    steam = r"C:\Program Files (x86)\Steam"
    processes = [
        _proc(1, 0, r"C:\Windows\explorer.exe"),
        _proc(10, 1, steam + r"\steam.exe"),
        _proc(11, 10, steam + r"\bin\cef\steamwebhelper.exe"),
        _proc(12, 11, steam + r"\bin\cef\steamwebhelper.exe"),
        _proc(20, 1, r"C:\Apps\Code\Code.exe"),
        _proc(21, 20, r"C:\Windows\System32\cmd.exe"),
        _proc(22, 21, r"C:\Apps\Code\resources\node.exe"),      # through a Windows program
        _proc(23, 20, r"C:\Program Files\Git\bin\git.exe"),     # started by Code, not part of it
        _proc(30, 1, r"C:\Apps\Code\Code.exe"),                 # a second window of the same app
    ]
    listable = {10, 11, 12, 20, 22, 23, 30}
    groups = game.group(processes, listable)
    assert {key: [p["pid"] for p in members] for key, members in groups.items()} == {
        steam.lower() + r"\steam.exe": [10, 11, 12],
        r"c:\apps\code\code.exe": [20, 30, 22],      # the app's own processes first
        r"c:\program files\git\bin\git.exe": [23],
    }


def test_group_ignores_a_parent_number_reused_by_a_newer_process():
    processes = [
        _proc(50, 0, r"C:\Apps\New\new.exe", created=900),
        _proc(60, 50, r"C:\Apps\New\helper.exe", created=100),   # its real parent is gone
    ]
    assert set(game.group(processes, {50, 60})) == {r"c:\apps\new\new.exe", r"c:\apps\new\helper.exe"}


# --- Game booster: closing ---

class FakeProc:
    def __init__(self, pid, on_ask="exit", deny=False):
        self.pid, self.on_ask, self.deny, self.alive, self.terminated = pid, on_ask, deny, True, False

    def is_running(self):
        return self.alive

    def terminate(self):
        if self.deny:
            raise game.psutil.AccessDenied(self.pid)
        self.terminated = True
        self.alive = False


@pytest.fixture
def desktop(monkeypatch, config):
    """Fake apps: {id: (item, [FakeProc])} with their windows {pid: [handle]}."""
    state = {"apps": {}, "windows": {}}

    def add(app_id, *procs, window=True):
        item = {"id": app_id, "name": app_id.title(), "memory": 100, "kind": "keep" if app_id == "game" else "close"}
        state["apps"][app_id] = (item, list(procs))
        if window:
            state["windows"][procs[0].pid] = [procs[0].pid * 10]
        return procs

    def ask(handles):
        for handle in handles:
            pid = handle // 10
            proc = next(p for _, procs in state["apps"].values() for p in procs if p.pid == pid)
            if proc.on_ask == "exit":
                proc.alive = False
                del state["windows"][pid]
            elif proc.on_ask == "tray":
                del state["windows"][pid]
            # "prompt": it asks whether to save, and its window stays

    monkeypatch.setattr(game, "get_config", lambda: config)
    monkeypatch.setattr(game, "_collect", lambda sample=0, config=None: [
        (item, procs) for item, procs in state["apps"].values() if any(p.alive for p in procs)])
    monkeypatch.setattr(game.windows, "visible_windows", lambda: dict(state["windows"]))
    monkeypatch.setattr(game.windows, "ask_to_close", ask)
    monkeypatch.setattr(game, "scan", lambda config=None: {"memory": {}, "items": []})
    monkeypatch.setattr(game, "ASK_WAIT", 0)
    monkeypatch.setattr(game, "END_WAIT", 0)
    return add


def test_close_asks_windows_and_ends_what_is_left_without_one(desktop):
    editor, = desktop("editor", FakeProc(1))
    tray, tray_helper = desktop("chat", FakeProc(2, on_ask="tray"), FakeProc(3))
    background, = desktop("sync", FakeProc(4), window=False)
    untouched, = desktop("game", FakeProc(5))

    answer = game.close(["editor", "chat", "sync", "not-listed"])

    assert answer["closed"] == ["Editor", "Chat", "Sync"] and answer["freed"] == 300 and not answer["failed"]
    assert not editor.terminated            # it closed by itself when asked
    assert tray.terminated and tray_helper.terminated and background.terminated
    assert untouched.alive


def test_close_leaves_an_app_that_asks_something(desktop):
    doc, = desktop("document", FakeProc(1, on_ask="prompt"))
    answer = game.close(["document"])
    assert doc.alive and not doc.terminated
    assert answer["closed"] == [] and answer["failed"][0]["label"] == "Document"


def test_close_reports_what_windows_does_not_allow(desktop):
    desktop("admin", FakeProc(1, deny=True), window=False)
    answer = game.close(["admin"])
    assert answer["closed"] == [] and "administrator" in answer["failed"][0]["reason"]


def test_close_never_touches_what_has_to_stay_open(desktop):
    needed, = desktop("game", FakeProc(1))          # kind "keep" in this fixture
    answer = game.close(["game"])
    assert needed.alive and answer["closed"] == [] and answer["failed"] == []


def test_app_that_starts_again_by_itself_is_not_offered_again(desktop, config, monkeypatch):
    desktop("widget", FakeProc(1), window=False)
    desktop("editor", FakeProc(2))
    # After closing, Windows has started the widget again
    monkeypatch.setattr(game, "scan", lambda config=None: {"memory": {}, "items": [{"id": "widget"}]})
    game.close(["widget", "editor"])
    assert game._reopened(config) == {"widget"}
    game.set_choice("editor", False, config=config)     # saving a choice keeps the list
    assert game._reopened(config) == {"widget"}


def test_choices_are_remembered_after_reopening_ezlife(tmp_path):
    from core.config import Config
    path = str(tmp_path / "config.json")
    first = Config(path)
    game.set_choice("clips", False, config=first)       # unticked something EZLife would close
    game.set_choice("voice", True, config=first)        # ticked something optional
    game.set_choice("clips", False, config=first)
    first.update_category("video", atajo="alt gr+v")    # saving something else keeps them
    assert game._choices(Config(path)) == {"clips": False, "voice": True}


def test_stored_choice_wins_over_the_default_tick(monkeypatch, config):
    exes = {1: r"C:\Apps\Clips\clips.exe", 2: r"C:\Apps\Notes\notes.exe", 3: r"C:\Apps\Discord\Discord.exe",
            4: r"C:\Program Files\ASUS\lights.exe"}
    companies = {4: "ASUS"}
    monkeypatch.setattr(game, "read_processes", lambda: [
        {"proc": FakeProc(pid), "pid": pid, "ppid": 0, "name": exe.rpartition("\\")[2], "exe": exe,
         "user": "me", "created": pid} for pid, exe in exes.items()])
    monkeypatch.setattr(game, "_own_pids", lambda: set())
    monkeypatch.setattr(game.psutil, "Process", lambda: type("P", (), {"username": lambda self: "me"})())
    monkeypatch.setattr(game, "describe", lambda exe: (companies.get(next(p for p, e in exes.items() if e == exe)), None))
    monkeypatch.setattr(game, "_memory", lambda proc: 500 * 1024 ** 2)
    monkeypatch.setattr(game.windows, "visible_windows", lambda: {})
    game.set_choice(exes[1].lower(), False, config=config)
    game.set_choice(exes[3].lower(), True, config=config)
    game.set_choice(exes[4].lower(), True, config=config)      # cannot make a needed app closable

    items = {item["name"]: item for item, _ in game._collect(sample=0, config=config)}
    assert {name: (i["kind"], i["ticked"]) for name, i in items.items()} == {
        "clips": ("close", False), "notes": ("close", True), "Discord": ("optional", True), "lights": ("keep", False)}


# --- Streaming booster ---

@pytest.fixture
def setup(config, exe, monkeypatch):
    """A config file, no known apps installed, and a record of what gets opened."""
    opened = []
    monkeypatch.setattr(streaming, "find_app", lambda exes, patterns: None)
    monkeypatch.setattr(streaming, "launch", lambda *args: opened.append(args))
    monkeypatch.setattr(streaming.os, "startfile", lambda url: opened.append((url,)), raising=False)
    monkeypatch.setattr(streaming, "running_programs", lambda: set())
    monkeypatch.setattr(streaming, "desktop_folders", lambda: [])
    return config, exe, opened


def test_add_program_and_page_then_start_in_order(setup):
    config, exe, opened = setup
    obs = exe("obs64.exe")
    assert streaming.add(obs, "OBS", config=config)["ok"]
    state = streaming.add("https://dashboard.twitch.tv/", config=config)
    assert [a["nombre"] for a in state["apps"]] == ["OBS", "dashboard.twitch.tv"]

    results = streaming.start(config=config)["results"]
    assert [r["status"] for r in results] == ["opened", "opened"]
    # A program starts from its own folder; a page goes to the default browser
    assert opened == [(obs, None, streaming.os.path.dirname(obs)), ("https://dashboard.twitch.tv/",)]


def test_set_up_survives_saving_categories(setup):
    config, exe, _ = setup
    streaming.add(exe("obs64.exe"), config=config)
    config.load()
    config.update_category("video", atajo="alt gr+v")
    assert len(streaming.get(config=config)["apps"]) == 1
    assert config.get_category("video")["atajo"] == "alt gr+v"


@pytest.mark.parametrize("ruta", ["", "obs64.exe", "javascript:alert(1)", "file:///C:/x.exe",
                                  "ftp://example.com", "https://exa mple.com"])
def test_add_refuses_what_is_not_a_page_or_a_program(setup, ruta):
    config, _, _ = setup
    state = streaming.add(ruta, config=config)
    assert not state["ok"] and state["error"] and state["apps"] == []


def test_add_refuses_other_files_missing_files_and_repeats(setup, tmp_path):
    config, exe, _ = setup
    notes = tmp_path / "notes.txt"
    notes.write_text("x")
    assert not streaming.add(str(notes), config=config)["ok"]
    assert "does not exist" in streaming.add(str(tmp_path / "gone.exe"), config=config)["error"]
    obs = exe("obs64.exe")
    assert streaming.add(obs, config=config)["ok"]
    assert "already" in streaming.add(obs.upper() if obs[1:2] == ":" else obs, config=config)["error"]


def test_switch_off_remove_and_already_open(setup, monkeypatch):
    config, exe, opened = setup
    obs, chat, music = exe("obs64.exe"), exe("chat.exe"), exe("music.exe")
    for path in (obs, chat, music):
        streaming.add(path, config=config)
    state = streaming.set_active(chat.lower(), False, config=config)
    assert [a["activo"] for a in state["apps"]] == [True, False, True]
    state = streaming.remove(music.lower(), config=config)
    assert [a["nombre"] for a in state["apps"]] == ["obs64", "chat"]

    monkeypatch.setattr(streaming, "running_programs", lambda: {obs.lower()})
    results = streaming.start(config=config)["results"]
    assert results == [{"nombre": "obs64", "status": "already", "reason": ""}] and opened == []


def test_start_reports_a_file_that_is_gone_and_one_that_fails(setup, monkeypatch):
    config, exe, _ = setup
    gone, broken = exe("gone.exe"), exe("broken.exe")
    streaming.add(gone, config=config)
    streaming.add(broken, config=config)
    streaming.os.remove(gone)

    def fail(*args):
        raise OSError("Access is denied")
    monkeypatch.setattr(streaming, "launch", fail)
    results = streaming.start(config=config)["results"]
    assert [(r["status"], r["reason"]) for r in results] == [
        ("failed", "The file is no longer there"), ("failed", "Access is denied")]


def test_known_app_with_arguments_is_suggested_and_started_with_them(setup, monkeypatch):
    config, exe, opened = setup
    updater = exe("Update.exe")
    monkeypatch.setattr(streaming, "KNOWN_APPS", [("Discord", [], ["x"], "--processStart Discord.exe")])
    monkeypatch.setattr(streaming, "find_app", lambda exes, patterns: updater)
    suggestion = streaming.get(config=config)["suggested"][0]
    state = streaming.add(suggestion["ruta"], suggestion["nombre"], suggestion["args"], config=config)
    assert state["suggested"] == []          # once added, no longer suggested
    streaming.start(config=config)
    assert opened == [(updater, "--processStart Discord.exe", streaming.os.path.dirname(updater))]


def test_broken_stored_entries_are_dropped(setup):
    config, exe, _ = setup
    obs = exe("obs64.exe")
    config.update_booster("streaming", {"apps": [
        {"ruta": obs}, "nonsense", {"ruta": 5}, {"ruta": "cmd /c del"}, {"nombre": "x"}, {"ruta": obs},
    ]})
    apps = streaming.get(config=config)["apps"]
    assert [(a["nombre"], a["activo"], a["args"]) for a in apps] == [("obs64", True, "")]


def _shortcut(path, target, unicode=False, id_list=b"", arguments=False):
    """Write a minimal .lnk file that points to `target`."""
    flags = 0x2 | (0x1 if id_list else 0) | (0x20 if arguments else 0)
    header = struct.pack("<I", 0x4C) + b"\0" * 16 + struct.pack("<I", flags) + b"\0" * 52
    ids = struct.pack("<H", len(id_list)) + id_list if id_list else b""
    if unicode:
        base = target.encode("utf-16-le") + b"\0\0"
        info = struct.pack("<IIIIIIIII", 0, 0x24, 1, 0, 0, 0, 0, 0x24, 0x24 + len(base)) + base + b"\0\0"
    else:
        base = target.encode("cp1252") + b"\0"
        info = struct.pack("<IIIIIII", 0, 0x1C, 1, 0, 0x1C, 0, 0x1C + len(base)) + base + b"\0"
    path.write_bytes(header + ids + info)
    return str(path)


@pytest.mark.parametrize("unicode, id_list", [(False, b""), (True, b""), (False, b"\x05\x00abc\x00\x00")])
def test_shortcut_target(tmp_path, unicode, id_list):
    link = _shortcut(tmp_path / "OBS.lnk", r"C:\Program Files\obs-studio\bin\64bit\obs64.exe", unicode, id_list)
    assert streaming.shortcut_target(link) == r"C:\Program Files\obs-studio\bin\64bit\obs64.exe"


def test_shortcut_target_of_a_file_that_is_not_a_shortcut(tmp_path):
    other = tmp_path / "x.lnk"
    other.write_bytes(b"not a shortcut")
    assert streaming.shortcut_target(str(other)) is None
    assert streaming.shortcut_target(str(tmp_path / "gone.lnk")) is None


def test_shortcut_keeps_its_own_arguments_and_is_not_opened_twice(setup, tmp_path, monkeypatch):
    config, exe, opened = setup
    obs = exe("obs64.exe")
    link = _shortcut(tmp_path / "OBS camera.lnk", obs)
    assert streaming.add(link, config=config)["ok"]

    # The program it opens is no longer suggested, and adding it too does not open it twice
    monkeypatch.setattr(streaming, "KNOWN_APPS", [("OBS Studio", [], ["x"], "")])
    monkeypatch.setattr(streaming, "find_app", lambda exes, patterns: obs)
    assert streaming.get(config=config)["suggested"] == []
    streaming.add(obs, config=config)
    results = streaming.start(config=config)["results"]
    assert [r["status"] for r in results] == ["opened", "already"]
    assert opened == [(link, None)]         # the shortcut itself: Windows applies its arguments and folder

    monkeypatch.setattr(streaming, "running_programs", lambda: {obs.lower()})
    assert [r["status"] for r in streaming.start(config=config)["results"]] == ["already", "already"]


def test_script_runs_from_its_own_folder_and_only_once(setup, tmp_path, monkeypatch):
    config, _, opened = setup
    script = tmp_path / "deck_servidor.bat"
    script.write_text("python server.py")
    assert streaming.add(str(script), config=config)["ok"]
    streaming.start(config=config)
    assert opened == [(str(script), None, str(tmp_path))]

    monkeypatch.setattr(streaming, "running_programs", lambda: {str(script).lower()})
    assert streaming.start(config=config)["results"][0]["status"] == "already"


def test_program_started_by_an_updater_is_not_opened_twice(setup, monkeypatch):
    config, exe, opened = setup
    streaming.add(exe("Update.exe"), "Discord", "--processStart Discord.exe", config=config)
    monkeypatch.setattr(streaming, "running_programs", lambda: {"discord.exe"})
    assert streaming.start(config=config)["results"][0]["status"] == "already" and opened == []


def test_desktop_shortcut_is_suggested_instead_of_the_program(setup, tmp_path, monkeypatch):
    config, exe, opened = setup
    obs = exe("obs64.exe")
    public = tmp_path / "Public" / "Desktop"
    public.mkdir(parents=True)
    link = _shortcut(public / "OBS Studio.lnk", obs)
    (public / "notes.txt").write_text("x")
    monkeypatch.setattr(streaming, "desktop_folders", lambda: [str(tmp_path / "missing"), str(public)])
    monkeypatch.setattr(streaming, "KNOWN_APPS", [("OBS Studio", [], ["x"], "")])
    monkeypatch.setattr(streaming, "find_app", lambda exes, patterns: obs)

    suggestion = streaming.get(config=config)["suggested"][0]
    assert suggestion == {"nombre": "OBS Studio", "ruta": link, "args": ""}
    state = streaming.add(suggestion["ruta"], suggestion["nombre"], config=config)
    assert state["ok"] and state["suggested"] == []
    streaming.start(config=config)
    assert opened == [(link, None)]


def test_add_takes_a_path_copied_with_quotes(setup):
    config, exe, _ = setup
    obs = exe("obs64.exe")
    state = streaming.add(' "' + obs + '" ', config=config)
    assert state["ok"] and state["apps"][0]["ruta"] == obs


# --- Streaming booster: closing ---

class StreamProc:
    """A fake process: closes when asked unless it `asks` something first."""
    def __init__(self, pid, command="", folder="", asks=False):
        self.pid, self.command, self.folder, self.asks = pid, command, folder, asks
        self.alive, self.terminated = True, False

    def is_running(self):
        return self.alive

    def cmdline(self):
        return self.command.split(" ")

    def cwd(self):
        return self.folder

    def terminate(self):
        self.terminated, self.alive = True, False


def _running(monkeypatch, *rows):
    """rows: (pid, ppid, exe, StreamProc). Windows are numbered pid * 10."""
    processes = [{"proc": proc, "pid": pid, "ppid": ppid, "exe": exe.lower(), "created": pid,
                  "name": exe.replace("/", "\\").rpartition("\\")[2].lower()} for pid, ppid, exe, proc in rows]
    asked = []

    def ask(handles):
        for handle in handles:
            asked.append(handle)
            proc = next(p["proc"] for p in processes if p["pid"] == handle // 10)
            if not proc.asks:
                proc.alive = False

    monkeypatch.setattr(streaming, "read_processes", lambda: processes)
    monkeypatch.setattr(streaming.windows, "visible_windows", lambda hidden_too=False: {p["pid"]: [p["pid"] * 10] for p in processes})
    monkeypatch.setattr(streaming.windows, "ask_to_close", ask)
    monkeypatch.setattr(streaming, "CLOSE_WAIT", 0)
    return asked


def test_discord_and_spotify_stay_open_unless_the_user_says_otherwise(setup):
    config, exe, _ = setup
    streaming.add(exe("obs64.exe"), config=config)
    streaming.add(exe("Spotify.exe"), config=config)
    streaming.add(exe("Update.exe"), "Discord", "--processStart Discord.exe", config=config)
    state = streaming.add("https://dashboard.twitch.tv/", config=config)
    assert [a["cerrar"] for a in state["apps"]] == [True, False, False, False]

    state = streaming.set_closes(state["apps"][1]["id"], True, config=config)
    state = streaming.set_closes(state["apps"][0]["id"], False, config=config)
    assert [a["cerrar"] for a in streaming.get(config=config)["apps"]] == [False, True, False, False]


def test_stop_asks_programs_and_never_forces_them(setup, monkeypatch):
    config, exe, _ = setup
    obs, bot, spotify, off = exe("obs64.exe"), exe("Streamer.bot.exe"), exe("Spotify.exe"), exe("off.exe")
    for path in (obs, bot, spotify, off, exe("closed.exe")):
        streaming.add(path, config=config)
    streaming.set_active(off.lower(), False, config=config)
    live = StreamProc(1, asks=True)             # OBS is live: it asks before closing
    others = [StreamProc(pid) for pid in (2, 3, 4, 5)]
    asked = _running(monkeypatch, (1, 0, obs, live), (2, 0, bot, others[0]), (3, 0, spotify, others[1]),
                     (4, 0, off, others[2]), (5, 0, "C:/other/python.exe", others[3]))

    results = streaming.stop(config=config)["results"]

    assert [(r["nombre"], r["status"]) for r in results] == [
        ("obs64", "still_open"), ("Streamer.bot", "closed"), ("closed", "not_open")]
    assert sorted(asked) == [10, 20]
    assert live.alive and not any(p.terminated for p in [live] + others)
    assert [p.alive for p in others] == [False, True, True, True]    # Spotify, the entry switched off and the rest stay


def test_stop_ends_a_script_with_what_it_started_and_nothing_else(setup, tmp_path, monkeypatch):
    config, _, _ = setup
    script = tmp_path / "deck_servidor.bat"
    script.write_text("x")
    streaming.add(str(script), config=config)
    folder = str(tmp_path)
    window = StreamProc(10, command='cmd.exe /c "' + str(script) + '"')
    server = StreamProc(11)                                   # started by the window
    music = StreamProc(12)                                    # started by the server, in another window
    orphan = StreamProc(13, folder=folder)                    # its starter is gone; works in the script's folder
    other_python = StreamProc(14, folder="C:/my project")     # the user's own
    other_cmd = StreamProc(15, command="cmd.exe /k")
    asked = _running(monkeypatch,
                     (10, 1, "C:/Windows/System32/cmd.exe", window), (11, 10, "C:/py/python.exe", server),
                     (12, 11, "C:/py/python.exe", music), (13, 999, "C:/py/python.exe", orphan),
                     (14, 998, "C:/py/python.exe", other_python), (15, 1, "C:/Windows/System32/cmd.exe", other_cmd))

    results = streaming.stop(config=config)["results"]

    assert results == [{"nombre": "deck_servidor", "status": "closed", "reason": ""}] and asked == []
    assert [p.terminated for p in (window, server, music, orphan)] == [True] * 4
    assert other_python.alive and other_cmd.alive


def test_shortcut_with_options_is_offered_for_a_program_already_added(setup, tmp_path, monkeypatch):
    config, exe, opened = setup
    obs, bot = exe("obs64.exe"), exe("Streamer.bot.exe")
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    link = _shortcut(desktop / "OBS Studio.lnk", obs, arguments=True)
    _shortcut(desktop / "Streamer.bot.lnk", bot)            # no options: nothing to gain
    monkeypatch.setattr(streaming, "desktop_folders", lambda: [str(desktop)])
    streaming.add(obs, "Obs64", config=config)
    state = streaming.add(bot, config=config)
    assert [a["shortcut"] for a in state["apps"]] == [link, ""]

    state = streaming.use_shortcut(obs.lower(), config=config)
    assert [(a["nombre"], a["ruta"], a["shortcut"]) for a in state["apps"]][0] == ("Obs64", link, "")
    streaming.start(config=config)
    assert opened[0] == (link, None)
