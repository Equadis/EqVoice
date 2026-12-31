"""A browser left over from an earlier run must not become the voice engine of the next one (it did, on 2026-10-16)."""
import sys
import time

import pytest

from eqvoice_client import browser

pytestmark = pytest.mark.skipif(sys.platform != "win32" or browser.find_browser() is None,
                                reason="needs Windows and Edge or Chrome")


def wait_for(pred, timeout):
    end = time.time() + timeout
    while time.time() < end:
        v = pred()
        if v:
            return v
        time.sleep(0.4)
    return pred()


def test_a_leftover_browser_holding_a_profile_is_found_and_stopped(tmp_path):
    profile = tmp_path / "leftover-profile"
    browser.launch(browser.find_browser(), "about:blank", profile, headless=True, fake_media=True, mute=True)
    try:
        assert wait_for(lambda: browser.profile_pids(profile), 25), "the browser is found by its profile folder"
        assert browser.profile_pids(tmp_path / "another-profile") == [], "other profiles are not touched"
        assert browser.kill_profile(profile) >= 1
        assert wait_for(lambda: not browser.profile_pids(profile), 20), "nothing is left holding the profile"
    finally:
        browser.kill_profile(profile)


def fill(profile, names):
    for name in names:
        f = profile / name / "data"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x" * 1000)


def test_the_caches_of_a_profile_go_and_the_settings_stay(tmp_path):
    """Preferences holds the salt of the device ids: without it the microphone the player chose would not be found again."""
    for profile in (tmp_path / "browser-profile", tmp_path / "copy-2" / "browser-profile"):
        fill(profile, browser.CACHES + ("Default/Local Storage",))
        (profile / "Default" / "Preferences").write_text("{}", encoding="utf-8")
        (profile / "Local State").write_text("{}", encoding="utf-8")
    fill(tmp_path / "somebody-else", ("Default/Cache",))
    browser.trim_home(tmp_path)
    for profile in (tmp_path / "browser-profile", tmp_path / "copy-2" / "browser-profile"):
        left = sorted(f.relative_to(profile).as_posix() for f in profile.rglob("*") if f.is_file())
        assert left == ["Default/Local Storage/data", "Default/Preferences", "Local State"], left
    assert (tmp_path / "somebody-else" / "Default" / "Cache" / "data").exists(), "only EqVoice's own profiles"


def test_the_browser_is_told_to_store_and_download_nothing_it_does_not_need(tmp_path):
    args = browser.build_args(tmp_path / "msedge.exe", "http://127.0.0.1:1/", tmp_path / "p")
    assert "--disable-component-update" in args and "--disk-cache-size=1" in args
    assert "--use-fake-ui-for-media-stream" in args, "the microphone is still allowed without a question"
