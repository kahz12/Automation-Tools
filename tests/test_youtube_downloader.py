import os

import pytest

from automation_tools.tools import youtube_downloader as yt


def test_is_playlist():
    assert yt._is_playlist("https://www.youtube.com/playlist?list=PLxyz") is True
    assert yt._is_playlist("https://youtu.be/abc") is False
    assert yt._is_playlist("https://[x") is False


@pytest.mark.parametrize("url", [
    "https://youtube.com/watch?v=abc&list=PLxyz",
    "https://www.youtube.com/watch?v=abc&list=RDabc&start_radio=1",
    "https://youtu.be/abc?list=PLxyz",
])
def test_a_video_playing_inside_a_playlist_is_just_the_video(url):
    """A link to a video playing in a Mix (list=RD...) gets that video, not the endless Mix."""
    assert yt._is_playlist(url) is False
    assert yt._in_a_playlist(url) is True


def test_the_playlist_flag_still_downloads_the_whole_list(monkeypatch, tmp_path):
    captured = _capture(monkeypatch, tmp_path)
    yt.run_youtube_downloader("https://youtube.com/watch?v=abc&list=PLxyz",
                              playlist=True, resume=False)
    assert "--yes-playlist" in captured["cmd"]


def _archive(cmd):
    return os.path.basename(cmd[cmd.index("--download-archive") + 1])


def test_video_and_audio_keep_separate_download_archives(monkeypatch, tmp_path):
    """With one shared archive the MP3 of an already downloaded video would be a no-op."""
    captured = _capture(monkeypatch, tmp_path)
    yt.run_youtube_downloader("https://youtu.be/abc", mode="video")
    video = _archive(captured["cmd"])
    yt.run_youtube_downloader("https://youtu.be/abc", mode="audio")
    audio = _archive(captured["cmd"])

    assert video == ".yt_archive.txt", "existing archives must keep working"
    assert audio != video


def _capture(monkeypatch, tmp_path):
    captured = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        return None

    monkeypatch.setattr(yt, "get_downloads_folder", lambda: str(tmp_path))
    monkeypatch.setattr(yt.subprocess, "run", fake_run)
    return captured


def test_audio_command(monkeypatch, tmp_path):
    captured = _capture(monkeypatch, tmp_path)
    yt.run_youtube_downloader("https://youtu.be/abc", mode="audio", resume=False)
    cmd = captured["cmd"]
    assert "-x" in cmd
    assert "mp3" in cmd
    assert cmd[-1] == "https://youtu.be/abc"


def test_video_command_uses_no_playlist(monkeypatch, tmp_path):
    captured = _capture(monkeypatch, tmp_path)
    yt.run_youtube_downloader("https://youtu.be/abc", mode="video", resume=False)
    cmd = captured["cmd"]
    assert "--no-playlist" in cmd
    assert "-f" in cmd


def test_a_malformed_host_is_invalid_rather_than_a_crash():
    """urlparse raises on these, and an uncaught raise would take the whole TUI down."""
    assert yt.normalize_youtube_url("https://[x") is None
    assert yt.normalize_youtube_url("[/x] ' {}") is None
