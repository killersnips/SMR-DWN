"""Local browser-session bridge for SMR-DWN.

The app launches an isolated Edge/Chrome profile with CDP enabled. Users sign in
on the service's own website; credentials are never read by this module. Cookies
are read from the local DevTools protocol into memory and are never exported.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from http.cookiejar import Cookie, CookieJar
from pathlib import Path
from typing import Any

try:
    import websocket
except ImportError as exc:  # pragma: no cover - verified by startup dependency check
    raise RuntimeError("Missing websocket-client dependency. Reinstall SMR-DWN.") from exc


SERVICE_URLS = ("https://vk.ru/audio", "https://music.yandex.ru/")
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0"
)


def _browser_executable() -> Path:
    candidates = []
    for env_key in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        base = os.environ.get(env_key)
        if not base:
            continue
        candidates.extend(
            (
                Path(base) / "Microsoft/Edge/Application/msedge.exe",
                Path(base) / "Google/Chrome/Application/chrome.exe",
            )
        )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise RuntimeError(
        "РќРµ РЅР°Р№РґРµРЅ Microsoft Edge РёР»Рё Google Chrome. РЈСЃС‚Р°РЅРѕРІРё РѕРґРёРЅ РёР· СЌС‚РёС… Р±СЂР°СѓР·РµСЂРѕРІ."
    )


class BrowserSession:
    """Owns an isolated browser profile used only for VK and Yandex sign-in."""

    def __init__(self, profile_dir: Path | None = None) -> None:
        local_app_data = Path(
            os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")
        )
        self.profile_dir = Path(profile_dir or local_app_data / "SMR-DWN" / "BrowserProfile")
        self.profile_dir.mkdir(parents=True, exist_ok=True)

    def _port_file(self) -> Path:
        return self.profile_dir / "DevToolsActivePort"

    def _read_port(self) -> int | None:
        try:
            lines = self._port_file().read_text(encoding="ascii").splitlines()
            port = int(lines[0])
        except (OSError, ValueError, IndexError):
            return None
        try:
            self._get_json(port, "/json/version")
        except (OSError, RuntimeError, urllib.error.URLError, TimeoutError):
            return None
        return port

    @staticmethod
    def _get_json(port: int, endpoint: str) -> Any:
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}{endpoint}",
            headers={"Cache-Control": "no-cache"},
        )
        try:
            with urllib.request.urlopen(request, timeout=3) as response:
                return json.loads(response.read().decode("utf-8"))
        except (OSError, ValueError, urllib.error.URLError) as exc:
            raise RuntimeError("РќРµ СѓРґР°Р»РѕСЃСЊ СЃРІСЏР·Р°С‚СЊСЃСЏ СЃ Р»РѕРєР°Р»СЊРЅС‹Рј Р±СЂР°СѓР·РµСЂРѕРј.") from exc

    @staticmethod
    def _cdp_command(ws_url: str, method: str, params: dict | None = None) -> dict:
        connection = websocket.create_connection(
            ws_url,
            timeout=8,
            suppress_origin=True,
            enable_multithread=False,
        )
        try:
            command_id = 1
            connection.send(
                json.dumps(
                    {"id": command_id, "method": method, "params": params or {}},
                    separators=(",", ":"),
                )
            )
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                message = json.loads(connection.recv())
                if message.get("id") != command_id:
                    continue
                if "error" in message:
                    raise RuntimeError(message["error"].get("message", "CDP request failed"))
                return message.get("result") or {}
            raise RuntimeError(f"Р‘СЂР°СѓР·РµСЂ РЅРµ РѕС‚РІРµС‚РёР» РЅР° РєРѕРјР°РЅРґСѓ {method}.")
        finally:
            connection.close()

    def _open_target(self, port: int, url: str) -> None:
        version = self._get_json(port, "/json/version")
        ws_url = version.get("webSocketDebuggerUrl")
        if not ws_url:
            raise RuntimeError("Р‘СЂР°СѓР·РµСЂ РЅРµ РїСЂРµРґРѕСЃС‚Р°РІРёР» Р»РѕРєР°Р»СЊРЅС‹Р№ DevTools endpoint.")
        self._cdp_command(ws_url, "Target.createTarget", {"url": url})

    def open(self) -> str:
        """Open the dedicated browser profile and its two sign-in pages."""
        port = self._read_port()
        if port is not None:
            targets = self._get_json(port, "/json/list")
            open_urls = {str(item.get("url", "")) for item in targets}
            for url in SERVICE_URLS:
                if not any(url.split("//", 1)[-1].split("/", 1)[0] in item for item in open_urls):
                    self._open_target(port, url)
            return "Р‘СЂР°СѓР·РµСЂ СѓР¶Рµ РѕС‚РєСЂС‹С‚. Р’РѕР№РґРё РІ VK Рё РЇРЅРґРµРєСЃ РњСѓР·С‹РєСѓ РІ РµРіРѕ РІРєР»Р°РґРєР°С…."

        executable = _browser_executable()
        command = [
            str(executable),
            "--remote-debugging-port=0",
            "--remote-allow-origins=*",
            f"--user-data-dir={self.profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            *SERVICE_URLS,
        ]
        flags = getattr(subprocess, "DETACHED_PROCESS", 0x00000008) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200
        )
        subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
            close_fds=True,
        )

        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            port = self._read_port()
            if port is not None:
                return (
                    "РћС‚РєСЂС‹Р»СЃСЏ РѕС‚РґРµР»СЊРЅС‹Р№ Р±СЂР°СѓР·РµСЂ SMR-DWN. Р’РѕР№РґРё С‚Р°Рј РІ VK Рё РЇРЅРґРµРєСЃ РњСѓР·С‹РєСѓ; "
                    "РїРѕРІС‚РѕСЂРЅРѕ РІРІРѕРґРёС‚СЊ РїР°СЂРѕР»Рё РІ РїСЂРѕРіСЂР°РјРјСѓ РЅРµ РЅСѓР¶РЅРѕ."
                )
            time.sleep(0.25)
        raise RuntimeError(
            "Р‘СЂР°СѓР·РµСЂ РЅРµ Р·Р°РїСѓСЃС‚РёР» Р»РѕРєР°Р»СЊРЅС‹Р№ РёРЅС‚РµСЂС„РµР№СЃ. Р—Р°РєСЂРѕР№ РѕС‚РґРµР»СЊРЅС‹Р№ РїСЂРѕС„РёР»СЊ SMR-DWN "
            "Рё РЅР°Р¶РјРё OPEN BROWSER РµС‰С‘ СЂР°Р·."
        )

    @staticmethod
    def _cookie_from_cdp(item: dict) -> Cookie:
        domain = str(item.get("domain") or "")
        path = str(item.get("path") or "/")
        expires_value = item.get("expires", -1)
        try:
            expires = int(expires_value) if float(expires_value) > 0 else None
        except (TypeError, ValueError):
            expires = None
        secure = bool(item.get("secure"))
        rest = {}
        if item.get("httpOnly"):
            rest["HttpOnly"] = None
        if item.get("sameSite"):
            rest["SameSite"] = item["sameSite"]
        return Cookie(
            version=0,
            name=str(item["name"]),
            value=str(item.get("value", "")),
            port=None,
            port_specified=False,
            domain=domain,
            domain_specified=bool(domain),
            domain_initial_dot=domain.startswith("."),
            path=path,
            path_specified=True,
            secure=secure,
            expires=expires,
            discard=expires is None,
            comment=None,
            comment_url=None,
            rest=rest,
            rfc2109=False,
        )

    def get_cookie_jar(self) -> CookieJar:
        """Read cookies through CDP; values exist only in process memory."""
        port = self._read_port()
        if port is None:
            raise RuntimeError(
                "РЎРЅР°С‡Р°Р»Р° РЅР°Р¶РјРё OPEN BROWSER Рё РІРѕР№РґРё РІ VK/РЇРЅРґРµРєСЃ РІ РѕС‚РєСЂС‹РІС€РµРјСЃСЏ Р±СЂР°СѓР·РµСЂРµ."
            )
        targets = self._get_json(port, "/json/list")
        cookie_jar = CookieJar()
        seen: set[tuple[str, str, str]] = set()
        errors = []

        for target in targets:
            if target.get("type") != "page" or not target.get("webSocketDebuggerUrl"):
                continue
            try:
                self._cdp_command(target["webSocketDebuggerUrl"], "Network.enable")
                result = self._cdp_command(
                    target["webSocketDebuggerUrl"], "Network.getAllCookies"
                )
            except Exception as exc:
                errors.append(str(exc))
                continue
            for item in result.get("cookies", []):
                domain = str(item.get("domain") or "").lower().lstrip(".")
                if not (
                    domain == "vk.ru"
                    or domain.endswith(".vk.ru")
                    or domain == "vk.com"
                    or domain.endswith(".vk.com")
                    or domain == "yandex.ru"
                    or domain.endswith(".yandex.ru")
                    or domain == "yandex.com"
                    or domain.endswith(".yandex.com")
                    or domain == "yandex.by"
                    or domain.endswith(".yandex.by")
                    or domain == "yandex.kz"
                    or domain.endswith(".yandex.kz")
                ):
                    continue
                key = (domain, str(item.get("path") or "/"), str(item.get("name") or ""))
                if key in seen:
                    continue
                seen.add(key)
                try:
                    cookie_jar.set_cookie(self._cookie_from_cdp(item))
                except (KeyError, TypeError, ValueError):
                    continue

        if not seen and errors:
            raise RuntimeError(
                "РќРµ СѓРґР°Р»РѕСЃСЊ РїСЂРѕС‡РёС‚Р°С‚СЊ СЃРµСЃСЃРёСЋ Р±СЂР°СѓР·РµСЂР°. РџРµСЂРµР·Р°РїСѓСЃС‚Рё OPEN BROWSER. "
                + errors[0]
            )
        return cookie_jar


def has_service_session(cookie_jar: CookieJar, service: str) -> bool:
    """Check only the presence of expected session-cookie names, never values."""
    cookies = list(cookie_jar)
    if service == "vk":
        return any(
            cookie.name.lower() in {"remixsid", "remixsid6", "remixsid2", "remixsid3"}
            and ("vk.ru" in cookie.domain or "vk.com" in cookie.domain)
            for cookie in cookies
        )
    if service == "yandex":
        return any(
            cookie.name.lower() in {"session_id", "session_id2", "sessionid"}
            and "yandex." in cookie.domain
            for cookie in cookies
        )
    return False


__all__ = ["BrowserSession", "has_service_session", "USER_AGENT"]

