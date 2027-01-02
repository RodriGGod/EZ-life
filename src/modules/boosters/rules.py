"""
What each running program is to the game booster: never listed, closed to play,
or left open. The booster decides; the user only unticks what they want to keep.
Pure tables and functions, no Windows calls.
"""
import os
import re

# Never listed, by the company in the program's version data (lower case, substring).
SECURITY_COMPANIES = (
    "avast", "avg technologies", "avira", "bitdefender", "eset", "kaspersky", "malwarebytes",
    "mcafee", "nortonlifelock", "gen digital", "symantec", "panda security", "sophos",
    "trend micro", "f-secure", "withsecure", "g data", "emsisoft", "webroot", "crowdstrike",
    "sentinelone", "comodo",
)
DRIVER_COMPANIES = (
    "nvidia", "advanced micro devices", "amd", "intel", "realtek", "qualcomm", "mediatek",
    "synaptics", "elan microelectronic", "conexant", "nahimic", "dolby", "waves audio",
)
# EZLife's own programs
OWN_NAMES = ("controlador.exe", "ezlife_config.exe", "ezlife_browser.exe", "ezlife_open.exe")

# Never offered: software of the makers of the PC, its board and its devices
# (fans, lights, microphone, mouse...). By company, whole words, lower case.
DEVICE_COMPANIES = (
    "asus", "asustek", "micro-star", "msi", "gigabyte", "giga-byte", "asrock", "logitech", "logi",
    "razer", "corsair", "steelseries", "hyperx", "hp", "hewlett-packard", "dell", "alienware",
    "lenovo", "acer", "creative technology", "sennheiser", "epos", "roccat", "turtle beach",
    "wacom", "huion", "xp-pen", "cooler master", "nzxt", "thermaltake", "evga", "elgato",
    "focusrite", "a-volute", "tobii", "samsung electronics", "western digital", "seagate",
    "kingston", "glorious", "wooting", "benq", "lg electronics", "rode", "shure", "yamaha",
    "steinberg", "voicemod", "krisp",
)

# The same, by folder: some of their helpers carry another company's name
DEVICE_FOLDERS = ("\\asus\\", "\\armoury", "\\rog ", "\\lghub\\", "\\logitech\\", "\\razer\\",
                  "\\corsair\\", "\\steelseries\\", "\\msi\\", "\\gigabyte\\", "\\asrock\\",
                  "\\hyperx\\", "\\nzxt", "\\elgato\\")

# An unknown program in the background that uses less than this is not worth closing
SMALL_MEMORY = 50 * 1024 ** 2
SMALL_CPU = 1


# What a program is, by exe name in lower case: (kind, category, what it is).
#   "close": not needed to play, ticked beforehand.
#   "optional": can be closed, not ticked beforehand.
#   "keep": needed for something to work. Shown with the reason, never offered.
def _rows(kind, category, what, *names):
    return dict.fromkeys(names, (kind, category, what))


KNOWN = {
    **_rows("close", "Browsers", "Web browser. Its tabs keep using memory and processor in the background.",
            "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "opera_gx.exe",
            "vivaldi.exe", "arc.exe", "zen.exe", "librewolf.exe"),
    **_rows("close", "Cloud sync", "Cloud file sync. It uses disk and network while you play. Untick it to keep syncing.",
            "onedrive.exe", "dropbox.exe", "googledrivefs.exe", "megasync.exe", "icloudservices.exe",
            "iclouddrive.exe", "nextcloud.exe", "pcloud.exe"),
    **_rows("close", "Work and chat", "Work, mail or chat app. Not needed to play.",
            "teams.exe", "ms-teams.exe", "slack.exe", "zoom.exe", "outlook.exe", "olk.exe",
            "winword.exe", "excel.exe", "powerpnt.exe", "onenote.exe", "skype.exe", "telegram.exe",
            "whatsapp.exe", "thunderbird.exe", "notion.exe", "hxoutlook.exe", "hxtsr.exe"),
    **_rows("close", "Background helpers", "Background helper of another program (updates, quick start). It starts again when needed.",
            "creative cloud.exe", "ccxprocess.exe", "adobeipcbroker.exe", "coresync.exe",
            "adobe desktop service.exe", "acrotray.exe", "jusched.exe", "itunes helper.exe",
            "ituneshelper.exe", "browser_assistant.exe", "opera_autoupdate.exe", "googleupdate.exe", "googlecrashhandler.exe", "googlecrashhandler64.exe",
            "microsoftedgeupdate.exe", "officeclicktorun.exe", "update.exe", "squirrel.exe"),
    **_rows("close", "Music and video", "Music or video player. Untick it to keep listening.",
            "spotify.exe", "vlc.exe", "itunes.exe", "applemusic.exe", "foobar2000.exe", "aimp.exe"),
    **_rows("close", "Recording and streaming", "Recording, clips or streaming. It uses processor and graphics. Untick it if you record or stream.",
            "obs64.exe", "obs32.exe", "streamlabs obs.exe", "streamlabs desktop.exe", "xsplit.core.exe",
            "medal.exe", "medalencoder.exe", "streamer.bot.exe", "vtube studio.exe", "outplayed.exe",
            "overwolf.exe", "overwolfbrowser.exe"),
    **_rows("close", "Recording and streaming", "Button panel for streaming. Untick it if you use it while playing.",
            "streamdeck.exe"),
    **_rows("close", "Windows extras", "Extra of Windows made by Microsoft (phone link, widgets, assistant, store). Windows works without it.",
            "phoneexperiencehost.exe", "yourphone.exe", "widgets.exe", "widgetservice.exe", "copilot.exe",
            "cortana.exe", "winstore.app.exe", "microsoft.photos.exe", "photos.exe", "msteams.exe",
            "microsoft.media.player.exe", "crossdeviceservice.exe", "crossdeviceresume.exe",
            "gamebar.exe", "gamebarftserver.exe", "xboxpcapp.exe", "xboxpcappft.exe", "msn.exe"),
    **_rows("close", "Developer tools", "Code editor or developer tool. Not needed to play.",
            "code.exe", "cursor.exe", "devenv.exe", "idea64.exe", "pycharm64.exe", "webstorm64.exe",
            "rider64.exe", "sublime_text.exe", "notepad++.exe", "docker desktop.exe",
            "com.docker.backend.exe", "claude.exe", "unity hub.exe", "unity.exe"),

    **_rows("optional", "Scripts and terminals",
            "Terminal or program runner. It may be running something of yours: what it is doing is lost if closed.",
            "node.exe", "python.exe", "pythonw.exe", "py.exe", "uv.exe", "uvx.exe", "openconsole.exe",
            "windowsterminal.exe", "pwsh.exe", "bash.exe", "wsl.exe", "wslhost.exe", "java.exe",
            "javaw.exe", "dotnet.exe", "deno.exe", "bun.exe", "ruby.exe", "php.exe", "git.exe",
            "cargo.exe", "go.exe", "npm.exe", "npx.exe"),

    **_rows("optional", "Game launchers", "Game launcher. Many games need it open, and games started from it can close with it.",
            "steam.exe", "steamwebhelper.exe", "epicgameslauncher.exe", "battle.net.exe",
            "riotclientservices.exe", "riotclientux.exe", "eadesktop.exe", "origin.exe", "upc.exe",
            "ubisoftconnect.exe", "galaxyclient.exe", "rockstar games launcher.exe",
            "playnite.desktopapp.exe", "playnite.fullscreenapp.exe"),
    **_rows("keep", "", "Anti-cheat. Games that use it do not start, or kick you out, without it.",
            "vgtray.exe", "easyanticheat.exe", "easyanticheat_eos.exe", "beservice.exe", "faceit.exe"),
    **_rows("optional", "Voice chat", "Voice chat. Not ticked in case you talk while playing; tick it if you play alone.",
            "discord.exe", "discordptb.exe", "discordcanary.exe", "ts3client_win64.exe", "teamspeak.exe",
            "mumble.exe", "guilded.exe"),
    **_rows("keep", "", "Software of your mouse, keyboard, headset or lights. Their settings can stop working without it.",
            "lghub.exe", "lghub_agent.exe", "lghub_system_tray.exe", "razer synapse 3.exe",
            "razerappengine.exe", "razer central.exe", "icue.exe", "steelseriesgg.exe",
            "steelseriesggclient.exe", "steelseriesengine.exe", "armourycrate.exe", "ngenuity.exe",
            "wootility.exe", "signalrgb.exe", "openrgb.exe"),
    **_rows("keep", "", "Sound mixer. Your sound can stop without it.",
            "wavelink.exe", "voicemeeter.exe", "voicemeeterpro.exe", "voicemeeter8.exe", "voicemeeter8x64.exe",
            "sonar.exe", "equalizerapo.exe"),
    **_rows("keep", "", "Fan, temperature or graphics card control. Closing it can undo your fan or overclock settings.",
            "msiafterburner.exe", "rtss.exe", "hwinfo64.exe", "fancontrol.exe"),
    **_rows("keep", "", "Game controller input, made by Microsoft. Gamepads can stop working without it.",
            "gameinputsvc.exe", "gameinputredistservice.exe", "gameinput.exe"),
    **_rows("keep", "", "Web engine that shows the windows of other apps. It closes with the app that uses it.",
            "msedgewebview2.exe"),
}

# A program inside one of these folders is taken for a game
GAME_FOLDERS = ("\\steamapps\\", "\\epic games\\", "\\riot games\\", "\\xboxgames\\", "\\ea games\\",
                "\\ubisoft game launcher\\games\\", "\\gog galaxy\\games\\", "\\gog games\\",
                "\\battle.net\\games\\", "\\games\\", "\\juegos\\")


def _matches(company, names):
    """Is one of the names in the company, as whole words?"""
    company = (company or "").lower()
    return any(re.search(r"\b" + re.escape(name) + r"\b", company) for name in names)


def is_inside(path, folder):
    """Is `path` inside `folder`? Windows paths, whatever the case."""
    path, folder = path.replace("/", "\\").lower(), folder.replace("/", "\\").lower().rstrip("\\")
    return bool(folder) and path.startswith(folder + "\\")


def is_protected(exe, user, company_of, current_user, windows_dir):
    """
    Never offered: Windows itself, services and other users' programs, security
    products, driver software, and EZLife. `company_of(exe)` is only asked last.
    """
    if not exe or not user or user.lower() != current_user.lower():
        return True
    if is_inside(exe, windows_dir):
        return True
    if os.path.basename(exe.replace("\\", "/")).lower() in OWN_NAMES:
        return True
    company = company_of(exe)
    return _matches(company, SECURITY_COMPANIES) or _matches(company, DRIVER_COMPANIES)


def classify(exe, company, description=None, memory=0, cpu=0, window=False):
    """
    Decide for the user, in this order: a program EZLife knows; a game; software
    of a PC or device maker, by company, description or folder (never offered); something from Microsoft that EZLife
    does not know (it may be a part of Windows: never offered); an unknown
    background program that uses almost nothing (not worth the risk); anything
    else is not needed to play.

    Returns:
        (kind, category, what): kind is "close", "optional" or "keep" (see KNOWN);
                                what says what the program is and why
    """
    path = exe.replace("/", "\\").lower()
    known = KNOWN.get(path.rpartition("\\")[2])
    if known:
        return known
    if any(folder in path for folder in GAME_FOLDERS):
        return "optional", "Games", "It is in a games folder, so it looks like a game or part of one."
    maker = "Made by " + company + "." if company else "Its maker is not stated."
    if (_matches(company, DEVICE_COMPANIES) or _matches(description, DEVICE_COMPANIES)
            or any(folder in path for folder in DEVICE_FOLDERS)):
        return "keep", "", maker + " Software of your PC or of a device: fans, lights, sound or buttons can depend on it."
    if _matches(company, ("microsoft",)):
        return "keep", "", "Made by Microsoft and not known to EZLife. It may be a part of Windows."
    if not window and memory < SMALL_MEMORY and cpu < SMALL_CPU:
        return "keep", "", maker + " Not known to EZLife, and it uses almost nothing: closing it would not help."
    about = (description + ". " if description and description.lower() not in exe.lower() else "") + maker
    return "close", "Not recognised", about + " Nothing known to be needed to play."
