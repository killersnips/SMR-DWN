import unittest
from http.cookiejar import Cookie, CookieJar

from browser_session import BrowserSession, has_service_session
from main import _validate_yandex_full_streams


def cookie(name, domain, value="secret"):
    return Cookie(
        version=0,
        name=name,
        value=value,
        port=None,
        port_specified=False,
        domain=domain,
        domain_specified=True,
        domain_initial_dot=domain.startswith("."),
        path="/",
        path_specified=True,
        secure=True,
        expires=None,
        discard=True,
        comment=None,
        comment_url=None,
        rest={},
        rfc2109=False,
    )


class BrowserSessionTests(unittest.TestCase):
    def test_reads_only_supported_service_session_markers(self):
        jar = CookieJar()
        jar.set_cookie(cookie("remixsid", ".vk.ru"))
        self.assertTrue(has_service_session(jar, "vk"))
        self.assertFalse(has_service_session(jar, "yandex"))

    def test_yandex_session_marker(self):
        jar = CookieJar()
        jar.set_cookie(cookie("Session_id", ".yandex.ru"))
        self.assertTrue(has_service_session(jar, "yandex"))
        self.assertFalse(has_service_session(jar, "vk"))

    def test_converts_browser_cookie_to_memory_cookie(self):
        result = BrowserSession._cookie_from_cdp({
            "name": "Session_id",
            "value": "do-not-log-this",
            "domain": ".yandex.ru",
            "path": "/",
            "expires": -1,
            "secure": True,
            "httpOnly": True,
            "sameSite": "Lax",
        })
        self.assertEqual(result.name, "Session_id")
        self.assertEqual(result.domain, ".yandex.ru")
        self.assertTrue(result.has_nonstandard_attr("HttpOnly"))
        self.assertEqual(result.value, "do-not-log-this")


class YandexStreamGuardTests(unittest.TestCase):
    def test_accepts_direct_full_audio_stream(self):
        _validate_yandex_full_streams({
            "title": "Track",
            "formats": [{
                "url": "https://cdn.example/track.mp3",
                "format_id": "mp3-192k",
                "acodec": "mp3",
                "abr": 192,
            }],
        })

    def test_rejects_preview_stream(self):
        with self.assertRaisesRegex(RuntimeError, "preview"):
            _validate_yandex_full_streams({
                "title": "Track",
                "formats": [{
                    "url": "https://cdn.example/music/preview192",
                    "format_id": "mp3-192k",
                    "acodec": "mp3",
                    "abr": 192,
                }],
            })

    def test_rejects_any_preview_in_collection(self):
        with self.assertRaisesRegex(RuntimeError, "preview"):
            _validate_yandex_full_streams({
                "_type": "playlist",
                "entries": [
                    {"formats": [{
                        "url": "https://cdn.example/full.mp3",
                        "format_id": "mp3-320k",
                        "acodec": "mp3",
                        "abr": 320,
                    }]},
                    {"formats": [{
                        "url": "https://cdn.example/preview192",
                        "format_id": "mp3-192k",
                        "acodec": "mp3",
                        "abr": 192,
                    }]},
                ],
            })

    def test_rejects_protected_stream(self):
        with self.assertRaisesRegex(RuntimeError, "защищённый"):
            _validate_yandex_full_streams({
                "formats": [{
                    "url": "https://cdn.example/master.m3u8",
                    "format_id": "hls-audio",
                    "acodec": "aac",
                    "abr": 128,
                }],
            })


if __name__ == "__main__":
    unittest.main()
