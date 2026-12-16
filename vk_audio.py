"""VK audio page grabber using the user's own browser session.

Only direct HTTPS audio streams returned for pages the signed-in user can
access are downloaded. HLS playlists, obfuscated URLs and protected streams
are deliberately rejected; this module does not decode or bypass them.
"""
from __future__ import annotations

import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path
from typing import Callable

from bs4 import BeautifulSoup


USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0"
)
MAX_TRACKS = 500


def _opener(cookie_jar: CookieJar):
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookie_jar))


def _request(opener, url: str, *, data: bytes | None = None, referer: str | None = None):
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/json,audio/*,*/*;q=0.8",
    }
    if referer:
        headers["Referer"] = referer
    if data is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8"
        headers["X-Requested-With"] = "XMLHttpRequest"
    request = urllib.request.Request(url, data=data, headers=headers)
    try:
        return opener.open(request, timeout=30)
    except urllib.error.HTTPError as exc:
        if exc.code in {401, 403, 404}:
            raise RuntimeError(
                "VK не отдал аудио. Проверь вход в отдельном браузере и доступность записи."
            ) from None
        raise RuntimeError(f"VK вернул HTTP {exc.code}.") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"Не удалось получить данные VK: {exc}") from None


def _page_url(source: dict) -> str:
    kind = source.get("kind")
    if kind == "track":
        return f"https://m.vk.ru/audio{int(source['owner_id'])}_{int(source['audio_id'])}"
    if kind == "playlist":
        return (
            f"https://m.vk.ru/music/playlist/"
            f"{int(source['owner_id'])}_{int(source['album_id'])}"
        )
    if kind == "library":
        return "https://m.vk.ru/audio"
    raise RuntimeError("Неподдерживаемый тип ссылки VK Audio.")


def _track_id_tuple(value) -> tuple[str, str, str, str] | None:
    try:
        if isinstance(value, list) and len(value) > 13:
            hashes = str(value[13]).split("/")
            parts = (str(value[1]), str(value[0]), hashes[2], hashes[5])
        elif isinstance(value, dict):
            parts = (
                str(value["owner_id"]),
                str(value["id"]),
                str(value["actionHash"]),
                str(value["urlHash"]),
            )
        else:
            return None
    except (KeyError, IndexError, TypeError):
        return None
    return parts if all(parts) else None


def _page_track_ids(page: str) -> list[tuple[str, str, str, str]]:
    soup = BeautifulSoup(page, "html.parser")
    result = []
    seen = set()
    for node in soup.select("[data-audio]"):
        raw = html.unescape(node.get("data-audio", ""))
        try:
            value = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            continue
        track = _track_id_tuple(value)
        if track and track not in seen:
            seen.add(track)
            result.append(track)
    return result[:MAX_TRACKS]


def _fetch_page_tracks(opener, page_url: str):
    with _request(opener, page_url) as response:
        page = response.read().decode("utf-8", "replace")
    ids = _page_track_ids(page)
    if not ids:
        raise RuntimeError(
            "VK не показал доступные записи на этой странице. "
            "Проверь, что вошёл в аккаунт и ссылка открывается в браузере."
        )
    return ids


def _reload_tracks(opener, ids, referer: str) -> list[dict]:
    payload = urllib.parse.urlencode(
        {"act": "reload_audio", "ids": ",".join("_".join(item) for item in ids)}
    ).encode("utf-8")
    with _request(
        opener, "https://m.vk.ru/audio", data=payload, referer=referer
    ) as response:
        raw = response.read().decode("utf-8", "replace").strip()
    if raw.startswith("<!--"):
        raw = raw[4:].split("-->", 1)[0].strip()
    try:
        result = json.loads(raw)
        rows = (result.get("data") or [[]])[0] or []
    except (json.JSONDecodeError, AttributeError, IndexError, TypeError):
        raise RuntimeError("VK вернул неизвестный формат каталога аудио.") from None

    tracks = []
    for row in rows:
        try:
            url = str(row[2] or "")
            title = BeautifulSoup(str(row[3] or ""), "html.parser").get_text(" ", strip=True)
            artist = BeautifulSoup(str(row[4] or ""), "html.parser").get_text(" ", strip=True)
            duration = int(row[5] or 0)
        except (IndexError, TypeError, ValueError):
            continue
        tracks.append(
            {"url": url, "title": title or "Без названия",
             "artist": artist or "Неизвестный исполнитель", "duration": duration}
        )
    return tracks


def _direct_audio_url(value: str) -> str:
    parsed = urllib.parse.urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname:
        raise RuntimeError("VK вернул небезопасную или недоступную ссылку аудио.")
    if parsed.hostname.lower() in {"vk.ru", "vk.com", "m.vk.ru", "m.vk.com"}:
        raise RuntimeError("VK не предоставил прямой аудиопоток для этой записи.")
    lower = value.lower()
    if any(marker in lower for marker in ("audio_api_unavailable", ".m3u8", "m3u8?")):
        raise RuntimeError(
            "VK вернул защищённый или потоковый формат, который SMR-DWN не обрабатывает."
        )
    return value


def _safe_filename(value: str) -> str:
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", value).strip(" .")
    value = re.sub(r"\s+", " ", value)
    return (value[:170] or "VK Audio")


def _available_path(folder: Path, stem: str) -> Path:
    base = _safe_filename(stem)
    target = folder / f"{base}.mp3"
    number = 2
    while target.exists():
        target = folder / f"{base} ({number}).mp3"
        number += 1
    return target


def _download_direct(opener, url: str, target: Path, progress_callback, label: str):
    temporary = target.with_suffix(target.suffix + ".part")
    downloaded = 0
    try:
        with _request(opener, url, referer="https://m.vk.ru/") as response:
            content_type = str(response.headers.get("Content-Type", "")).lower()
            first = response.read(16)
            if "mpegurl" in content_type or first.lstrip().startswith(b"#EXTM3U"):
                raise RuntimeError("VK отдал потоковый плейлист вместо MP3; пропускаю запись.")
            with temporary.open("wb") as output:
                output.write(first)
                downloaded += len(first)
                while True:
                    chunk = response.read(256 * 1024)
                    if not chunk:
                        break
                    output.write(chunk)
                    downloaded += len(chunk)
                    if progress_callback:
                        progress_callback(
                            None, f"VK MP3 | {label} | {downloaded // 1024} KB"
                        )
        if downloaded < 1024:
            raise RuntimeError("VK вернул пустой или неполный аудиофайл.")
        with temporary.open("rb") as source:
            signature = source.read(3)
        if not (signature == b"ID3" or signature[:2] in {b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"}):
            raise RuntimeError("Поток VK не похож на MP3 — файл не сохранён.")
        temporary.replace(target)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def download_vk_audio(
    source: dict,
    cookie_jar: CookieJar,
    folder: str | Path,
    filename: str = "",
    progress_callback: Callable | None = None,
):
    """Fetch and save available direct MP3 streams for a VK page."""
    if not list(cookie_jar):
        raise RuntimeError("Нет сессии VK. Открой браузер SMR-DWN и войди в VK.")
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    opener = _opener(cookie_jar)
    page_url = _page_url(source)
    ids = _fetch_page_tracks(opener, page_url)
    tracks = []
    for offset in range(0, len(ids), 10):
        tracks.extend(_reload_tracks(opener, ids[offset:offset + 10], page_url))
        if offset + 10 < len(ids):
            time.sleep(1.0)
    if not tracks:
        raise RuntimeError("VK не предоставил аудиозаписи для этой страницы.")
    if source.get("kind") == "track":
        tracks = tracks[:1]

    saved = []
    total = len(tracks)
    for index, track in enumerate(tracks, 1):
        direct_url = _direct_audio_url(track["url"])
        if filename and total == 1:
            stem = filename
        elif filename:
            stem = f"{filename} - {index:03d} - {track['artist']} - {track['title']}"
        else:
            stem = f"{track['artist']} - {track['title']}"
        target = _available_path(folder, stem)
        label = f"{track['artist']} - {track['title']}"
        if progress_callback:
            progress_callback(
                (index - 1) * 100 / total,
                f"VK AUDIO {index}/{total}: {label}",
            )
        _download_direct(opener, direct_url, target, progress_callback, label)
        saved.append(target)
        if progress_callback:
            progress_callback(index * 100 / total, f"SAVED MP3: {target.name}")
    return saved
