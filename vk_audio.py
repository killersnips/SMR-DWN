"""VK audio downloads through the official API and user-provided token."""

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


API_VERSION = "5.199"
USER_AGENT = "SMR-DWN/1.2.0"


def _api_call(method, params, access_token):
    payload = {**params, "access_token": access_token, "v": API_VERSION}
    request = urllib.request.Request(
        f"https://api.vk.com/method/{method}",
        data=urllib.parse.urlencode(payload).encode("utf-8"),
        headers={
            "User-Agent": USER_AGENT,
            "Content-Type": "application/x-www-form-urlencoded",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"VK API HTTP error: {exc.code}") from None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"VK API request failed: {exc}") from None

    if data.get("error"):
        error = data["error"]
        code = error.get("error_code", "unknown")
        message = error.get("error_msg", "Unknown VK API error")
        if code == 5:
            raise RuntimeError("VK access token is invalid or expired. Create a new user token.")
        if code in {15, 20, 27, 30}:
            raise RuntimeError(
                "VK denied access to audio.get. The token must have the audio permission "
                "and belong to an application approved by VK for audio access."
            )
        if code in {3, 10}:
            raise RuntimeError(
                f"VK audio API method is unavailable for this application (error {code}). "
                "Use a VK-approved application with audio access."
            )
        raise RuntimeError(f"VK API error {code}: {message}")

    if "response" not in data:
        raise RuntimeError("VK API returned an unexpected response.")
    return data["response"]


def _safe_stem(value):
    value = re.sub(r'[<>:"/\\|?*]', "_", str(value))
    value = "".join(character for character in value if ord(character) >= 32).strip(" .")
    reserved = {"CON", "PRN", "AUX", "NUL"}
    base = value.split(".", 1)[0].upper()
    if base in reserved or re.fullmatch(r"(?:COM|LPT)[1-9]", base):
        value = f"_{value}"
    return value[:150] or "VK audio"


def _available_path(folder, stem):
    candidate = folder / f"{_safe_stem(stem)}.mp3"
    suffix = 2
    while candidate.exists():
        candidate = folder / f"{_safe_stem(stem)} ({suffix}).mp3"
        suffix += 1
    return candidate


def _download_track(track, target, progress_base, progress_span, progress_callback):
    source_url = track.get("url")
    if not isinstance(source_url, str) or not source_url.startswith("https://"):
        raise RuntimeError(
            "VK did not provide a direct HTTPS audio stream. "
            "Protected or unofficial stream endpoints are not used."
        )

    temporary = target.with_name(f".{target.name}.part")
    request = urllib.request.Request(source_url, headers={"User-Agent": USER_AGENT})
    downloaded = 0
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            total = int(response.headers.get("Content-Length") or 0)
            with temporary.open("wb") as output:
                while True:
                    chunk = response.read(256 * 1024)
                    if not chunk:
                        break
                    output.write(chunk)
                    downloaded += len(chunk)
                    if total and progress_callback:
                        pct = progress_base + progress_span * min(1, downloaded / total)
                        progress_callback(pct, f"VK MP3 | {target.name} | {downloaded // 1024} KB")
        if downloaded == 0:
            raise RuntimeError("VK returned an empty audio stream.")
        temporary.replace(target)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def download_vk_audio(source, access_token, folder, filename="", progress_callback=None):
    """Download one track, a playlist, or the signed-in user's audio library."""
    folder = Path(folder)
    if source["kind"] == "track":
        tracks = _api_call(
            "audio.getById",
            {"audios": f'{source["owner_id"]}_{source["audio_id"]}'},
            access_token,
        )
        if not isinstance(tracks, list):
            tracks = []
    elif source["kind"] in {"playlist", "library"}:
        tracks = []
        offset = 0
        total = None
        while offset < 5000:
            params = {"count": 100, "offset": offset}
            if source.get("owner_id") is not None:
                params["owner_id"] = source["owner_id"]
            if source["kind"] == "playlist":
                params["album_id"] = source["album_id"]
            response = _api_call("audio.get", params, access_token)
            page = response.get("items") or []
            total = response.get("count", total)
            if not page:
                break
            tracks.extend(page)
            offset += len(page)
            if total is not None and offset >= int(total):
                break
        if offset >= 5000 and total and int(total) > 5000:
            raise RuntimeError("VK playlist exceeds the 5000-track safety limit.")
    else:
        raise RuntimeError("Unsupported VK audio link type.")

    if not tracks:
        raise RuntimeError(
            "VK returned no audio. Check the URL, token's audio permission, "
            "and whether the application is approved for the VK audio API."
        )

    total_tracks = len(tracks)
    saved = []
    for index, track in enumerate(tracks, start=1):
        artist = str(track.get("artist") or "Unknown artist")
        title = str(track.get("title") or f"Track {index}")
        if filename and total_tracks == 1:
            base_name = filename
        elif filename:
            base_name = f"{filename} - {index:03d} - {artist} - {title}"
        else:
            base_name = f"{artist} - {title}"
        target = _available_path(folder, base_name)
        progress_base = (index - 1) * 100 / total_tracks
        progress_span = 100 / total_tracks
        if progress_callback:
            progress_callback(progress_base, f"VK AUDIO {index}/{total_tracks}: {artist} - {title}")
        _download_track(track, target, progress_base, progress_span, progress_callback)
        saved.append(target)
        if progress_callback:
            progress_callback(index * 100 / total_tracks, f"SAVED MP3: {target.name}")
    return saved
