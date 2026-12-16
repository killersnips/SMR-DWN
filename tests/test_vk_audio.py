import json
import tempfile
import unittest
from http.cookiejar import Cookie, CookieJar
from pathlib import Path
from unittest.mock import patch

from vk_audio import (
    _direct_audio_url,
    _page_track_ids,
    download_vk_audio,
)


class FakeResponse:
    def __init__(self, body, headers=None):
        self.body = body
        self.headers = headers or {}
        self.offset = 0

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, size=-1):
        if size < 0:
            size = len(self.body) - self.offset
        result = self.body[self.offset:self.offset + size]
        self.offset += len(result)
        return result


def make_cookie_jar():
    jar = CookieJar()
    jar.set_cookie(Cookie(
        version=0,
        name="remixsid",
        value="session",
        port=None,
        port_specified=False,
        domain=".vk.ru",
        domain_specified=True,
        domain_initial_dot=True,
        path="/",
        path_specified=True,
        secure=True,
        expires=None,
        discard=True,
        comment=None,
        comment_url=None,
        rest={},
        rfc2109=False,
    ))
    return jar


def track_data():
    values = [None] * 14
    values[0] = 456
    values[1] = -123
    values[13] = "hash/hash/ACTION/hash/hash/URL"
    return values


def page_html():
    encoded = json.dumps(track_data(), separators=(",", ":"))
    return f"<html><div class='audio_item' data-audio='{encoded}'></div></html>".encode()


class VkAudioGrabberTests(unittest.TestCase):
    def test_extracts_track_ids_from_vk_page(self):
        tracks = _page_track_ids(page_html().decode())
        self.assertEqual(tracks, [("-123", "456", "ACTION", "URL")])

    def test_requires_existing_browser_session(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaisesRegex(RuntimeError, "Нет сессии VK"):
                download_vk_audio(
                    {"kind": "track", "owner_id": -123, "audio_id": 456},
                    CookieJar(),
                    temp_dir,
                )

    def test_downloads_only_direct_mp3_stream(self):
        api_response = json.dumps({
            "data": [[[
                "456", "-123", "https://cdn.example/track.mp3",
                "Test &amp; Track", "Test Artist", 185,
            ]]]
        }).encode()
        audio_bytes = b"ID3" + (b"audio-data-" * 300)
        responses = [
            FakeResponse(page_html()),
            FakeResponse(api_response),
            FakeResponse(audio_bytes, {"Content-Type": "audio/mpeg"}),
        ]
        class FakeOpener:
            def __init__(self):
                self.calls = []
            def open(self, request, timeout=30):
                self.calls.append(request)
                if not responses:
                    raise AssertionError("Unexpected network request")
                return responses.pop(0)

        opener = FakeOpener()
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch("vk_audio._opener", return_value=opener):
                saved = download_vk_audio(
                    {"kind": "track", "owner_id": -123, "audio_id": 456},
                    make_cookie_jar(),
                    Path(temp_dir),
                )
            self.assertEqual(len(saved), 1)
            self.assertEqual(saved[0].name, "Test Artist - Test & Track.mp3")
            self.assertEqual(saved[0].read_bytes(), audio_bytes)
            post_body = opener.calls[1].data.decode()
            self.assertIn("act=reload_audio", post_body)
            self.assertIn("-123_456_ACTION_URL", post_body)

    def test_rejects_protected_or_hls_streams(self):
        with self.assertRaisesRegex(RuntimeError, "защищённый|потоковый"):
            _direct_audio_url("https://cdn.example/audio.m3u8")
        with self.assertRaisesRegex(RuntimeError, "защищённый"):
            _direct_audio_url("https://cdn.example/audio_api_unavailable")

    def test_rejects_non_https_stream(self):
        with self.assertRaisesRegex(RuntimeError, "небезопасную"):
            _direct_audio_url("http://cdn.example/track.mp3")


if __name__ == "__main__":
    unittest.main()
