import unittest

from main import (
    is_vk_music_url,
    is_yandex_collection_url,
    is_yandex_music_url,
    parse_vk_audio_url,
)


class SourceSupportTests(unittest.TestCase):
    def test_yandex_music_hosts(self):
        self.assertTrue(is_yandex_music_url("https://music.yandex.ru/album/123/track/456"))
        self.assertTrue(is_yandex_music_url("https://music.yandex.com/playlists/abc"))
        self.assertTrue(is_yandex_music_url("https://music.yandex.ua/album/123"))
        self.assertFalse(is_yandex_music_url("https://yandex.ru/music/album/123"))
        self.assertFalse(is_yandex_music_url("https://music.yandex.ru.attacker.example/album/123"))
        self.assertFalse(is_yandex_music_url("https://music.yandex.xyz/album/123"))
        self.assertFalse(is_yandex_music_url("https://example.com/album/123"))

    def test_yandex_collections(self):
        self.assertTrue(is_yandex_collection_url("https://music.yandex.ru/album/123"))
        self.assertTrue(is_yandex_collection_url("https://music.yandex.ru/playlists/abc"))
        self.assertTrue(is_yandex_collection_url("https://music.yandex.ru/artist/123"))
        self.assertFalse(is_yandex_collection_url("https://music.yandex.ru/album/123/track/456"))

    def test_vk_audio_catalog_detection(self):
        self.assertTrue(is_vk_music_url("https://vk.com/audio"))
        self.assertTrue(is_vk_music_url("https://vk.com/music/playlist/-1_2"))
        self.assertTrue(is_vk_music_url("https://vk.com/audio?z=audio_playlist-1_2"))
        self.assertFalse(is_vk_music_url("https://vk.com/video-1_2"))
        self.assertFalse(is_vk_music_url("https://youtube.com/watch?v=abc"))


    def test_vk_audio_link_parsing(self):
        self.assertEqual(
            parse_vk_audio_url("https://vk.com/audio-123_456"),
            {"kind": "track", "owner_id": -123, "audio_id": 456},
        )
        self.assertEqual(
            parse_vk_audio_url("https://vk.com/music/playlist/-10_20"),
            {"kind": "playlist", "owner_id": -10, "album_id": 20},
        )
        self.assertEqual(
            parse_vk_audio_url("https://vk.com/audio?z=audio_playlist-10_20"),
            {"kind": "playlist", "owner_id": -10, "album_id": 20},
        )
        self.assertEqual(
            parse_vk_audio_url("https://vk.com/audio"),
            {"kind": "library", "owner_id": None},
        )
        self.assertEqual(
            parse_vk_audio_url("https://vk.com/audios-123"),
            {"kind": "library", "owner_id": -123},
        )
        self.assertIsNone(parse_vk_audio_url("https://vk.com/audio_search"))

if __name__ == "__main__":
    unittest.main()
