import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from vk_audio import _safe_stem, download_vk_audio


class FakeResponse(io.BytesIO):
    def __init__(self, body, headers=None):
        super().__init__(body)
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()


class VkAudioTests(unittest.TestCase):
    def test_safe_stem_handles_invalid_and_reserved_windows_names(self):
        self.assertEqual(_safe_stem("Test: Track?"), "Test_ Track_")
        self.assertEqual(_safe_stem("CON"), "_CON")
        self.assertEqual(_safe_stem("LPT1.mix"), "_LPT1.mix")

    def test_downloads_mp3_from_authorized_api_result(self):
        api_body = json.dumps({
            "response": [{
                "owner_id": -123,
                "id": 456,
                "artist": "Test Artist",
                "title": "Test Track",
                "url": "https://audio.example/test.mp3",
            }]
        }).encode("utf-8")
        audio_body = b"ID3-test-mp3-bytes"
        responses = [
            FakeResponse(api_body),
            FakeResponse(audio_body, {"Content-Length": str(len(audio_body))}),
        ]
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch("vk_audio.urllib.request.urlopen", side_effect=responses) as open_url:
                saved = download_vk_audio(
                    {"kind": "track", "owner_id": -123, "audio_id": 456},
                    "test-user-token",
                    Path(temp_dir),
                )
            self.assertEqual(len(saved), 1)
            self.assertEqual(saved[0].name, "Test Artist - Test Track.mp3")
            self.assertEqual(saved[0].read_bytes(), audio_body)
            self.assertNotIn("test-user-token", open_url.call_args_list[0].args[0].full_url)
            request_body = open_url.call_args_list[0].args[0].data.decode("utf-8")
            self.assertIn("access_token=test-user-token", request_body)

    def test_downloads_playlist_tracks_as_separate_mp3_files(self):
        api_body = json.dumps({
            "response": {
                "count": 2,
                "items": [
                    {
                        "artist": "First Artist",
                        "title": "First Track",
                        "url": "https://audio.example/first.mp3",
                    },
                    {
                        "artist": "Second Artist",
                        "title": "Second Track",
                        "url": "https://audio.example/second.mp3",
                    },
                ],
            }
        }).encode("utf-8")
        first_audio = b"ID3-first-track"
        second_audio = b"ID3-second-track"
        responses = [
            FakeResponse(api_body),
            FakeResponse(first_audio, {"Content-Length": str(len(first_audio))}),
            FakeResponse(second_audio, {"Content-Length": str(len(second_audio))}),
        ]

        with tempfile.TemporaryDirectory() as temp_dir:
            with patch("vk_audio.urllib.request.urlopen", side_effect=responses) as open_url:
                saved = download_vk_audio(
                    {"kind": "playlist", "owner_id": -10, "album_id": 20},
                    "test-user-token",
                    Path(temp_dir),
                )

            self.assertEqual(
                [path.name for path in saved],
                [
                    "First Artist - First Track.mp3",
                    "Second Artist - Second Track.mp3",
                ],
            )
            self.assertEqual([path.read_bytes() for path in saved], [first_audio, second_audio])
            api_request = open_url.call_args_list[0].args[0]
            self.assertIn("/method/audio.get", api_request.full_url)
            request_body = api_request.data.decode("utf-8")
            self.assertIn("owner_id=-10", request_body)
            self.assertIn("album_id=20", request_body)
            self.assertIn("access_token=test-user-token", request_body)

    def test_rejects_bad_token_without_leaking_it(self):
        api_body = json.dumps({
            "error": {"error_code": 5, "error_msg": "User authorization failed"}
        }).encode("utf-8")
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch(
                "vk_audio.urllib.request.urlopen",
                return_value=FakeResponse(api_body),
            ):
                with self.assertRaisesRegex(RuntimeError, "invalid or expired"):
                    download_vk_audio(
                        {"kind": "track", "owner_id": 1, "audio_id": 2},
                        "secret-token",
                        Path(temp_dir),
                    )


if __name__ == "__main__":
    unittest.main()
