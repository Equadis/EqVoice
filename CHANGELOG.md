# Changelog

## 1.1.0

**EqVoice starts with WoW and closes with WoW.** It no longer starts with Windows and no longer asks. If an older EqVoice set that up, this version removes it.

- **Nothing to answer when installing.** Add EqVoice in EqUpdater, or run the setup: it finds your game, installs and is done. The Start menu shortcuts are gone, because there is nothing to start.
- **A new look.** The in-game panel, the first-run setup, the app page and the installer match EqUpdater 3.1: blue with bubbles, rounded cards, yellow for what is on.
- **Fewer reasons for an antivirus to worry.** The program is installed as plain files instead of one that unpacks itself at every start, it no longer runs PowerShell to look at other programs, and every file says what it is and which version.
- **No more logs.** EqVoice writes no log files, and Export Logs is gone from the panel and the tray menu. The logs an earlier version left are deleted.
- **Less disk space.** The hidden browser that carries the voice no longer downloads or stores what EqVoice does not use, and its caches are deleted when it stops.
- Setup waits for an open game to close, then goes on by itself.
- The in-game font is now Open Sans.

EqVoice is still not code-signed, so Windows may warn once when it is installed.
