# EqVoice

### [⬇ Download EqVoice for Windows](https://github.com/Equadis/EqVoice/releases/latest/download/EqVoice-Setup.exe)

**Proximity voice chat for OctoWoW.** Talk to the players standing near you, and hear them from the direction they are in. The further apart you are, the quieter it gets. No server to join, no channel to pick, no extra window to keep open.

## What it is

- **Natural distance.** Full volume up close, fading smoothly with distance. A raised voice carries further, a quiet one less far.
- **Directional sound.** Headphones put each voice to the left, right, front or back of you. Speakers and mono are there too.
- **Clean voice.** Noise suppression, a keyboard-click filter, and a one-minute Calibrate that sets the sensitivity to your room.
- **Open mic or push to talk.** Mute with a hotkey of up to three keys (Ctrl + Shift + M, say) or a right-click on the microphone beside your name. Deafen, and a microphone test.
- **Control of who you hear.** Volume up to 200% for everyone and for each player, mute and block. Block is a mute and a deafen at once: you do not hear them and they do not hear you.
- **See who is talking.** A small icon above each EqVoice player and beside their name: speaking, speaking quietly, yelling, muted or deafened.
- **Private.** Voice goes straight between players (a relay only steps in when a direct link cannot be made). Nothing is recorded.

## Easy install

**With [EqUpdater](https://github.com/Equadis/EqUpdater) 3.1 or later:** click the microphone beside **PLAY**, done.

**Without it:** close WoW, download **EqVoice-Setup.exe** (button above) and open it. It finds your game, installs and says when it is ready.

Then start WoW the way you always do. **EqVoice starts with the game and closes with it.** A short setup in the game picks your microphone, speakers and talk key.

**WoW: Forever:** the setup finds this client too. Start the game first, then EqVoice from the Start menu. It closes with the game. Keep the game visible, because EqVoice reads your position from a small strip of coloured squares at the top of its window. The settings are behind a double-click on EqVoice's tray icon.

Windows may warn about an unknown program, because EqVoice is not code-signed. In the blue SmartScreen window choose **More info → Run anyway**. If your antivirus holds the file, allow it there; the source is all in this repository.

Needs Windows 10 or 11 with Microsoft Edge (already there). To remove it: right-click the microphone in EqUpdater and choose **Uninstall**, or **Windows Settings → Apps → EqVoice**.

## Clean interface

One small panel in the game, with the look of EqUpdater: blue, bubbles, yellow for what is on. Open it by clicking the icon beside your name or typing `/eqvoice`. Everything is a button, a switch or a slider: no hidden menus, no walls of text.

## Consent every step of the way

- **It runs only while you play.** EqVoice does not start with Windows and leaves nothing running when WoW is closed. The game's mod loader loads `EqVoice.dll`, and that starts the program.
- **What setup adds:** the program in your user folder, and in the game folder the addon, `EqVoice.dll`, its line in `dlls.txt`, and the official ClassicAPI if you do not have one. No administrator rights unless your game folder needs them.
- **You choose your microphone, speakers and key** in the first-run setup. EqVoice only talks to players who also have it, and only the ones near you.
- **You decide who you hear.** Mute or block anyone at any time. Turn the icons over heads off with one button.
- **Nothing is recorded.** EqVoice writes no log files and saves no audio. It keeps your settings, and that is all.

## Something wrong?

Restart WoW first: EqVoice starts with it. If the game says EqVoice is not running, check that your antivirus did not remove it, and install it again from EqUpdater.

Still wrong? Join the [OctoWoW Discord](https://discord.gg/QtdNpKnU72), then in
[this channel](https://discord.com/channels/1547014756463026197/1567260437102202880) DM or message **Equadis** with:

- your character name and realm
- what you did, what you expected, and what happened
- a screenshot of the panel (`/eqvoice`)

## For developers

Architecture, protocol and test guides are in [`docs/`](docs/) (start with [`docs/developers.md`](docs/developers.md)). Third-party notices: [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).
