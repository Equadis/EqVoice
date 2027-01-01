# Changelog

## Unreleased

- **Battlegrounds: everyone in yours hears each other at full volume, across the whole map, both factions.** No distance, no direction.
- **Dungeons and raids: everyone in your group hears each other at full volume**, wherever they stand. No distance, no direction.
- **EqVoice on WoW: Forever.** The setup finds that client and adds a small addon to it. Start the game, then EqVoice from the Start menu. It closes with the game. Distance and direction work as in the other game.
  - The addon draws a small strip of coloured squares at the top of the screen, and EqVoice reads it from there. The game has to stay visible: covered or minimised, voice goes off after a few seconds.
  - The settings are in EqVoice's own window: double-click its tray icon.
  - Players of the two games do not hear each other.
- Each player's own volume, mute and block still apply, and so does push to talk. The open world is as it was.

## 1.1.0

**EqVoice starts with WoW and closes with WoW.** It no longer starts with Windows and no longer asks. If an older EqVoice set that up, this version removes it.

- **Nothing to answer when installing.** Click the microphone in EqUpdater 3.1, or run the setup: it finds your game, installs and is done. The Start menu shortcuts are gone, because there is nothing to start.
- **A new look.** The in-game panel, the first-run setup, the app page and the installer match EqUpdater 3.1: blue with bubbles, rounded cards, yellow for what is on.
- **Fewer reasons for an antivirus to worry.** The program is installed as plain files instead of one that unpacks itself at every start, it no longer runs PowerShell to look at other programs, and every file says what it is and which version.
- **No more logs.** EqVoice writes no log files, and Export Logs is gone from the panel and the tray menu. The logs an earlier version left are deleted.
- **Less disk space.** The hidden browser that carries the voice no longer downloads or stores what EqVoice does not use, and its caches are deleted when it stops.
- **A hotkey of up to three keys.** Click the hotkey button, hold the keys together (Ctrl + Shift + M, say) and let go. Esc leaves you with no hotkey.
- **Everyone else up to 200%.** The output volume, "Other players" in the setup and `/eqvc vol` go as far as your own microphone does.
- **Right-click the microphone beside your name** to mute or unmute, and the headphones to undeafen. A left click still opens the panel.
- The blip for mute and deafen is back. It stayed silent until you had heard another player.
- Setup waits for an open game to close, then goes on by itself.
- The in-game font is now Open Sans.

EqVoice is still not code-signed, so Windows may warn once when it is installed.
