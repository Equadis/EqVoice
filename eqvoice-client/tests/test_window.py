"""The window (ui/index.html + ui/app.js) in a real headless browser, with a stand-in for the connection to the app: the controls show what
the app says, and what the player does with them is sent back as the commands the app understands."""
import base64
import json
import re
import sys

import pytest

import edgeharness

pytestmark = pytest.mark.skipif(not edgeharness.available(), reason="needs a Chromium-based browser")

UI = edgeharness.UI

FAKE_SOCKET = """
window.__sent = [];
window.WebSocket = class {
  constructor(url) { window.__ws = this; this.readyState = 1; setTimeout(() => this.onopen && this.onopen(), 0); }
  send(s) { window.__sent.push(JSON.parse(s)); }
  close() {}
};
"""


def window_page(script):
    """The real markup and scripts of the window, with the WebSocket replaced, followed by ``script`` (which calls done(value))."""
    html = (UI / "index.html").read_text(encoding="utf-8")
    markup = re.sub(r"<script[^>]*src=[^>]*></script>", "", html.split("<body>", 1)[1].split("</body>", 1)[0])
    base = edgeharness.page(script, scripts=())
    head, tail = base.split("<title>harness</title>\n", 1)
    scripts = "".join("<script>\n%s\n</script>\n" % (UI / f).read_text(encoding="utf-8") for f in ("voicemodel.js", "app.js"))
    css = "<style>%s</style>" % (UI / "style.css").read_text(encoding="utf-8")
    return head + "<title>harness</title>\n" + css + markup + "<script>\n" + FAKE_SOCKET + "\n</script>\n" + scripts + tail


def peer(name, vstate, **kw):
    p = {"sid": "S-" + name, "name": name, "state": "CONNECTED", "dist": 12.0, "linked": True, "ice": "connected", "path": "direct", "level": 0.0,
         "gain": 1.0, "err": "", "retry_in": 0, "capped": False, "stats": {}, "vstate": vstate, "muted_by_me": False}
    p.update(kw)
    return p


STATE = {
    "t": "state", "signalling": {"state": "registered"}, "bridge": {"status": "live"}, "identity": {"character": "Me", "realm": "R", "sid": "x"},
    "voice": {"mode": "open", "muted": False, "deafened": False, "tx": True, "ptt_label": "F9", "ptt_supported": True, "master": 1.0, "input_gain": 1.0, "calibrated": False, "cal": {"phase": "idle", "left": 0, "quality": "", "text": ""},
              "bitrate": 24, "keyboard": True, "boost": "high", "auto_level": False, "gate_mode": "manual", "gate_db": -52, "muted_players": ["bob", "carol"]},
    "mic": {"state": "ok", "label": "Test mic", "level": 0.2, "gate": True, "gopen": False, "glevel": -61.0, "gthr": -58.0},
    "devices": {"inputs": [], "outputs": []}, "audio": {}, "metrics": {}, "gate": {"open": True, "reason": ""}, "status": {"level": "ok", "text": "Ready", "more": []},
    "peers": [peer("Alice", "s"), peer("Bob", "m", muted_by_me=True), peer("Cy", "d"), peer("Di", "-", state="NEARBY_PENDING"), peer("Eve", "o")],
}


def run(script):
    return edgeharness.run(window_page("const STATE = %s;\nconst feed = (s) => window.__ws.onmessage({ data: JSON.stringify(s) });\n%s" % (json.dumps(STATE), script)),
                           timeout=60)


def test_the_window_shows_the_new_settings_and_the_players_voice_icons():
    out = run("""
      setTimeout(() => {
        feed(STATE);
        const $ = (id) => document.getElementById(id);
        const rows = Array.from(document.querySelectorAll('#peers tr'));
        done({
          boost: $('sel-boost').value, level: $('chk-level').checked, gate: $('sel-gate').value, gdb: $('rng-gate').value, gdbText: $('gate-db').textContent,
          sliderHidden: $('rng-gate').hidden, rowHidden: $('gate-row').hidden, keyLabel: $('lbl-key').textContent,
          thr: $('gate-thr').style.left, fill: $('gate-fill').style.width, open: $('gate-fill').classList.contains('open'),
          names: rows.map((r) => r.querySelector('.pname').textContent),
          icons: rows.map((r) => r.querySelectorAll('.vico').length + ':' + r.querySelector('.vico').alt),
          files: rows.map((r) => r.querySelector('.vico').getAttribute('src')),
          loaded: rows.map((r) => r.querySelector('.vico').complete),
          pm: rows.map((r) => r.querySelector('button.pm').textContent + (r.querySelector('button.pm').classList.contains('on') ? '*' : '')),
          chips: Array.from(document.querySelectorAll('#muted-list .chip')).map((c) => c.firstChild.textContent), emptyHidden: $('muted-empty').hidden,
        });
      }, 50);
    """)
    assert (out["boost"], out["level"], out["gate"], out["gdb"]) == ("high", False, "manual", "-52")
    assert out["gdbText"] == "-52 dB" and out["sliderHidden"] is False and out["rowHidden"] is False, "the manual bar is shown and can be moved"
    assert out["keyLabel"] == "Mute key", "with an open microphone the key mutes"
    assert abs(float(out["thr"].rstrip("%")) - 45.714) < 0.2, "the line is where the gate opens: %r" % out["thr"]
    assert abs(float(out["fill"].rstrip("%")) - 41.43) < 0.2 and out["open"] is False, "the bar is the voice level against the line"
    assert out["names"] == ["Alice", "Bob", "Cy", "Di", "Eve"]
    assert out["icons"] == ["1:speaking", "1:muted (or push to talk and the key is not held)", "1:deafened", "1:has EqVoice", "1:using EqVoice, not talking"], \
        "one icon beside each name: %r" % out["icons"]
    assert out["files"] == ["/static/voice-speaking.png", "/static/voice-muted.png", "/static/voice-deafened.png", "/static/voice-known.png",
                            "/static/voice-known.png"], "the same pictures as in the game"
    assert out["pm"] == ["Mute", "Muted*", "Mute", "Mute", "Mute"]
    assert out["chips"] == ["bob", "carol"] and out["emptyHidden"] is True


def test_the_icons_sit_right_of_the_name_and_are_not_redrawn_while_nothing_changes():
    out = run("""
      setTimeout(() => {
        feed(STATE);
        const cell = document.querySelector('#peers tr td');
        const order = Array.from(cell.children).map((n) => n.className.baseVal === undefined ? n.className : n.className.baseVal);
        const icon = cell.querySelector('.vico');
        feed(STATE); feed(STATE);
        const same = cell.querySelector('.vico') === icon;
        const changed = JSON.parse(JSON.stringify(STATE));
        changed.peers[0].vstate = 'm';
        feed(changed);
        const now = cell.querySelector('.vico');
        done({ order, same, redrawnOnChange: now !== icon, label: now.alt, count: cell.querySelectorAll('.vico').length });
      }, 50);
    """)
    assert out["order"] == ["dot", "pname", "vico"], "the icon comes after the name: %r" % out["order"]
    assert out["same"] is True, "no flicker: the same icon while its state is the same"
    assert out["redrawnOnChange"] is True and out["count"] == 1 and out["label"].startswith("muted")


def test_the_window_serves_the_five_icon_pictures_and_nothing_else_by_that_name():
    from eqvoice_client.app import VOICE_PICTURES
    assert sorted(set(VOICE_PICTURES) - {"eqvoice-icon.png", "ocean.webp"}) == sorted(p.name for p in UI.glob("voice-*.png")),         "every voice picture in the window folder is served, and only those (and the window's own icon, below)"
    assert all(n in VOICE_PICTURES and (UI / n).exists() for n in ("eqvoice-icon.png", "ocean.webp")), "and the window's own icon and background"


def test_the_noise_gate_rows_follow_the_mode():
    out = run("""
      setTimeout(() => {
        const $ = (id) => document.getElementById(id);
        const auto = JSON.parse(JSON.stringify(STATE)); auto.voice.gate_mode = 'auto';
        feed(auto);
        const a = { slider: $('rng-gate').hidden, row: $('gate-row').hidden, sel: $('sel-gate').value, text: $('gate-db').textContent };
        const off = JSON.parse(JSON.stringify(STATE)); off.voice.keyboard = false;
        feed(off);
        const o = { row: $('gate-row').hidden, sel: $('sel-gate').value, note: $('gate-note').textContent };
        const ptt = JSON.parse(JSON.stringify(STATE)); ptt.voice.mode = 'ptt'; ptt.mic.gopen = true;
        feed(ptt);
        done({ a, o, ptt: $('lbl-key').textContent, open: $('gate-fill').classList.contains('open') });
      }, 50);
    """)
    assert out["a"] == {"slider": True, "row": False, "sel": "auto", "text": "opens at -58 dB"}, "automatic: no slider, and it says where it opens"
    assert out["o"]["row"] is True and out["o"]["sel"] == "off" and "everything" in out["o"]["note"], out["o"]
    assert out["ptt"] == "Push-to-talk key" and out["open"] is True


def test_what_the_player_does_in_the_window_is_sent_as_commands():
    out = run("""
      setTimeout(() => {
        feed(STATE);
        const $ = (id) => document.getElementById(id);
        const fire = (el, type) => el.dispatchEvent(new Event(type, { bubbles: true }));
        $('sel-boost').value = 'low'; fire($('sel-boost'), 'change');
        $('chk-level').checked = true; fire($('chk-level'), 'change');
        $('sel-gate').value = 'auto'; fire($('sel-gate'), 'change');
        $('rng-gate').value = -40; fire($('rng-gate'), 'input');
        const rows = Array.from(document.querySelectorAll('#peers tr'));
        rows[1].querySelector('button.pm').click();      // Bob is muted: this unmutes
        rows[0].querySelector('button.pm').click();      // Alice is not: this mutes
        document.querySelector('#muted-list .chip button').click();       // the x beside "bob"
        $('inp-mute').value = '  Zed '; $('btn-mute-add').click();
        $('inp-mute').value = ''; $('btn-mute-add').click();             // nothing typed: nothing sent
        const ui = window.__sent.filter((m) => m.t === 'ui');
        done({ ui, inputCleared: $('inp-mute').value === '' });
      }, 50);
    """)
    assert out["ui"] == [
        {"t": "ui", "cmd": "boost", "value": "low"},
        {"t": "ui", "cmd": "auto_level", "value": True},
        {"t": "ui", "cmd": "gate", "value": "auto"},
        {"t": "ui", "cmd": "gate_db", "value": -40},
        {"t": "ui", "cmd": "mute_player", "name": "Bob", "value": False},
        {"t": "ui", "cmd": "mute_player", "name": "Alice", "value": True},
        {"t": "ui", "cmd": "mute_player", "name": "bob", "value": False},
        {"t": "ui", "cmd": "mute_player", "name": "Zed", "value": True},
    ], out["ui"]


def test_changing_the_key_in_the_window_still_sends_what_was_pressed():
    out = run("""
      setTimeout(() => {
        feed(STATE);
        const key = document.getElementById('btn-key');
        const keys = (type, ...list) => list.forEach(([code, k]) => window.dispatchEvent(new KeyboardEvent(type, { code, key: k, bubbles: true })));
        const mouse = (type, button) => document.body.dispatchEvent(new MouseEvent(type, { button, bubbles: true }));
        const C = ['ControlLeft', 'Control'], S = ['ShiftLeft', 'Shift'], A = ['AltLeft', 'Alt'], M = ['KeyM', 'M'], F10 = ['F10', 'F10'];
        const bound = [];
        const ask = (act) => { window.__sent.length = 0; key.click(); act(); bound.push(window.__sent.filter((m) => m.cmd === 'ptt_key').map((m) => m.keys)); };
        key.click(); feed(STATE);
        const shown = key.textContent;
        ask(() => { keys('keydown', F10, F10); });                                    // held (and repeating): nothing yet
        const sleeps = window.__sent.filter((m) => m.cmd === 'key_capture').map((m) => m.value);
        ask(() => { keys('keydown', F10); keys('keyup', F10); });
        const wakes = window.__sent.filter((m) => m.cmd === 'key_capture').map((m) => m.value);
        ask(() => { keys('keydown', C, S, M); keys('keyup', M, S, C); });
        ask(() => { keys('keydown', C, S, A, M); keys('keyup', M); });                // a fourth is not taken
        ask(() => { keys('keydown', C); mouse('mousedown', 3); mouse('mouseup', 3); });
        ask(() => { keys('keydown', ['Escape', 'Escape']); keys('keyup', ['Escape', 'Escape']); });
        const none = JSON.parse(JSON.stringify(STATE)); none.voice.ptt_label = ''; feed(none);
        done({ shown, sleeps, wakes, bound, none: key.textContent });
      }, 50);
    """)
    ctrl, shift, alt = {"code": "ControlLeft", "key": "Control"}, {"code": "ShiftLeft", "key": "Shift"}, {"code": "AltLeft", "key": "Alt"}
    assert "up to 3 keys" in out["shown"], "a status update does not take the question away: %r" % out["shown"]
    assert out["sleeps"] == [True] and out["wakes"] == [True, False], "the hotkey in force sleeps while a new one is pressed"
    assert out["bound"] == [[], [[{"code": "F10", "key": "F10"}]], [[ctrl, shift, {"code": "KeyM", "key": "M"}]], [[ctrl, shift, alt]], [[ctrl, {"button": 3}]], [[]]]
    assert out["none"] == "Not set"


# Everything the page plays is noted: what reaches the speakers from an audio context, and any <audio> element that really starts.
LISTEN = """
window.__heard = { peak: 0, elements: 0 };
const plug = AudioNode.prototype.connect;
AudioNode.prototype.connect = function (to, ...rest) {
  if (to instanceof AudioDestinationNode) {
    const an = this.context.createAnalyser(), b = new Float32Array(an.fftSize);
    plug.call(this, an);
    const t = setInterval(() => { an.getFloatTimeDomainData(b); for (const v of b) window.__heard.peak = Math.max(window.__heard.peak, Math.abs(v)); }, 10);
    setTimeout(() => clearInterval(t), 2000);
  }
  return plug.call(this, to, ...rest);
};
document.addEventListener('playing', () => { window.__heard.elements += 1; }, true);
const NewAudio = window.Audio;
window.Audio = function (...a) { const el = new NewAudio(...a); el.addEventListener('playing', () => { window.__heard.elements += 1; }); return el; };
const heard = async (what) => { window.__heard.peak = 0; window.__heard.elements = 0; await media.handle(what); await new Promise((r) => setTimeout(r, 1500)); return window.__heard.peak > 0.05 || window.__heard.elements > 0; };
"""


@pytest.mark.skipif(sys.platform != "win32", reason="needs a Windows desktop")
def test_the_mute_and_deafen_blips_sound_in_the_hidden_engine_window_before_any_voice_has():
    """The engine's window is hidden from the start, and the first thing it plays may well be the blip of the mute key."""
    out = edgeharness.run_hidden(window_page(LISTEN + """
      (async () => {
        while (document.visibilityState !== 'hidden') await new Promise((r) => setTimeout(r, 50));
        const out = {};
        for (const kind of ['mute', 'unmute', 'deafen', 'undeafen']) out[kind] = await heard({ cmd: 'cue', kind });
        media.outputId = 'speakers that were unplugged';
        out.gone = await heard({ cmd: 'cue', kind: 'mute' });
        done(out);
      })();
    """))
    assert out == {"mute": True, "unmute": True, "deafen": True, "undeafen": True, "gone": True}


def test_twice_the_volume_is_twice_as_loud_out_of_the_voice_chain(tmp_path):
    """An ordinary voice (28 dB below full) through the page's own chain, at the gain that 100% and 200% give it, and at 200% of a player at 200%."""
    import wavs
    wavs.speech_wav(tmp_path / "speech.wav", seconds=5.0, level_db=-28)
    out = run("""
      (async () => {
        const raw = Uint8Array.from(atob('%s'), (c) => c.charCodeAt(0)).buffer;
        const ctx = new AudioContext(), voice = await ctx.decodeAudioData(raw), db = {};
        for (const master of [1, 2]) {
          await media.handle({ cmd: 'master', value: master });
          const from = ctx.createMediaStreamDestination(), src = ctx.createBufferSource(), p = { stream: from.stream };
          src.buffer = voice; src.connect(from);
          media.buildFx(p, ctx); p.fx.boost.gain.value = Math.max(1, media.master);
          const rec = ctx.createScriptProcessor(4096, 2, 1); p.fx.out.connect(rec); rec.connect(ctx.destination);
          let sum = 0, n = 0;
          rec.onaudioprocess = (e) => { for (const v of e.inputBuffer.getChannelData(0)) { sum += v * v; n += 1; } };
          src.start(); await new Promise((r) => { src.onended = r; });
          db[master] = 10 * Math.log10(sum / n);
        }
        done(db);
      })();
    """ % base64.b64encode((tmp_path / "speech.wav").read_bytes()).decode())
    assert 4.5 < out["2"] - out["1"] < 6.5, "about 6 dB more: %r" % out


def test_everyone_and_each_player_can_be_turned_up_to_200_percent_in_the_window():
    out = run("""
      setTimeout(() => {
        const s = JSON.parse(JSON.stringify(STATE)); s.voice.master = 2; feed(s);
        const all = document.getElementById('master-vol'), one = document.querySelector('tr[data-sid="S-Alice"] input[type=range]');
        const shown = all.value;
        all.value = 180; all.dispatchEvent(new Event('input', { bubbles: true })); all.dispatchEvent(new Event('change', { bubbles: true }));
        one.value = 190; one.dispatchEvent(new Event('input', { bubbles: true }));
        done({ shown, sent: window.__sent.filter((m) => m.t === 'ui').map((m) => [m.cmd, m.value]) });
      }, 50);
    """)
    assert out["shown"] == "200"
    assert ["master_volume", 1.8] in out["sent"] and ["peer_volume", 1.9] in out["sent"], out["sent"]


def test_the_page_follows_distance_readings_smoothly_so_the_volume_never_steps():
    """Readings arrive a couple of times a second, and a player walking fast moves several yards between them. The volume must still
    rise continuously (the old page stepped to each new reading): sample the gain every 20 ms through a fast walk up to someone."""
    out = run("""
      setTimeout(() => {
        const media = window.__ov.media, VM = window.VoiceModel;
        const p = { sid: 's', ep: 1, audio: { volume: 0, muted: false }, fx: null, loud: new VM.Loudness(), loudT: performance.now(), dist: 40, distS: 40,
                    gate: true, slew: 0.1, step: 1, target: 0.15, gain: 0.15, userVol: 1, mute: false, refDb: null, levDb: 0, value: 1, send: true };
        media.peers.set('s', p); media.master = 1; media.autoLevel = false;
        const samples = [];
        const sampler = setInterval(() => samples.push(p.gain), 20);
        const readings = [40, 30, 20, 10, 3];                              // 20 yd a second
        readings.forEach((d, i) => setTimeout(() => media.setGain({ sid: 's', ep: 1, dist: d, gate: true, value: 1, ms: 300 }), i * 500));
        setTimeout(() => {
          clearInterval(sampler);
          let worst = 0, falls = 0;
          for (let i = 1; i < samples.length; i++) { worst = Math.max(worst, Math.abs(samples[i] - samples[i - 1])); if (samples[i] < samples[i - 1] - 1e-9) falls++; }
          done({ n: samples.length, worst, falls, first: samples[0], last: samples[samples.length - 1], want: VM.curveGain(3, media.curve, 0),
                 shouldHaveStepped: VM.curveGain(10, media.curve, 0) - VM.curveGain(20, media.curve, 0) });
        }, 3200);
      }, 50);
    """)
    assert out["n"] > 100, "the page was running its 20 ms ticks"
    assert out["falls"] == 0, "walking up to someone never makes them quieter on the way"
    assert out["shouldHaveStepped"] > 0.3 and out["worst"] < 0.04, \
        "a reading that moves the target by %.2f is followed in small steps (the biggest 20 ms change was %.3f)" % (out["shouldHaveStepped"], out["worst"])
    assert abs(out["last"] - out["want"]) < 0.03 and out["last"] > 0.95, "and it arrives: %r of %r" % (out["last"], out["want"])
