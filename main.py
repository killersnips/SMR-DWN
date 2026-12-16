import os
import re
import queue
import sys
import threading
import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
import tkinter as tk
from tkinter import ttk, filedialog
from browser_session import BrowserSession, has_service_session
from vk_audio import download_vk_audio

try:
    import yt_dlp
    import imageio_ffmpeg
except ImportError as exc:
    raise SystemExit("Missing dependencies. Run start.bat first.\n" + str(exc))

APP = "SMR-DWN"
APP_VERSION = "1.3.0"

def read_build_number():
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    try:
        return int((base / "build_number.txt").read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return 1

BUILD_NUMBER = read_build_number()
BUILD_LABEL = f"v{APP_VERSION} | BUILD {BUILD_NUMBER:04d}"
DEFAULT_DIR = Path.home() / "Videos" / APP
FORMATS = {
    "BEST AVAILABLE": "bv*+ba/b",
    "2160p / 4K": "bv*[height<=2160]+ba/b[height<=2160]",
    "1440p": "bv*[height<=1440]+ba/b[height<=1440]",
    "1080p": "bv*[height<=1080]+ba/b[height<=1080]",
    "720p": "bv*[height<=720]+ba/b[height<=720]",
}


def is_yandex_music_url(url):
    """Return True only for Yandex Music web URLs."""
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    allowed_hosts = {
        "music.yandex.ru",
        "music.yandex.com",
        "music.yandex.by",
        "music.yandex.kz",
        "music.yandex.ua",
    }
    return parsed.scheme in {"http", "https"} and host in allowed_hosts


def is_yandex_collection_url(url):
    """Identify Yandex Music pages that contain a track collection."""
    try:
        path = urlsplit(url).path.rstrip("/")
    except ValueError:
        return False
    return bool(
        re.fullmatch(r"/playlists/[^/]+", path)
        or re.fullmatch(r"/album/\d+", path)
        or re.fullmatch(r"/artist/\d+(?:/tracks|/albums)?", path)
        or re.fullmatch(r"/users/[^/]+/playlists/[^/]+", path)
    )


def is_vk_music_url(url):
    """Recognize VK audio-catalog links, which yt-dlp does not extract."""
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    if host not in {"vk.com", "www.vk.com", "m.vk.com", "vk.ru", "www.vk.ru"}:
        return False
    z_value = parse_qs(parsed.query).get("z", [""])[0]
    path = parsed.path.lower()
    return (
        path.startswith(("/audio", "/audios", "/music/playlist"))
        or "audio_playlist" in z_value
    )


def parse_vk_audio_url(url):
    """Parse VK official audio links into an API request description."""
    try:
        parsed = urlsplit(url)
        path = parsed.path.lower().rstrip("/")
        query = parse_qs(parsed.query)
    except ValueError:
        return None

    match = re.fullmatch(r"/audio(-?\d+)_(\d+)", path)
    if match:
        return {"kind": "track", "owner_id": int(match.group(1)), "audio_id": int(match.group(2))}

    match = re.fullmatch(r"/music/playlist/(-?\d+)_(\d+)", path)
    if match:
        return {"kind": "playlist", "owner_id": int(match.group(1)), "album_id": int(match.group(2))}

    z_value = query.get("z", [""])[0]
    match = re.search(r"audio_playlist(-?\d+)_(\d+)", z_value)
    if match:
        return {"kind": "playlist", "owner_id": int(match.group(1)), "album_id": int(match.group(2))}

    match = re.search(r"(?:^|[/?])audio(-?\d+)_(\d+)(?:$|[/?&])", z_value)
    if match:
        return {"kind": "track", "owner_id": int(match.group(1)), "audio_id": int(match.group(2))}

    match = re.fullmatch(r"/audios(-?\d+)", path)
    if match:
        return {"kind": "library", "owner_id": int(match.group(1))}

    if path == "/audio":
        return {"kind": "library", "owner_id": None}

    return None


def _validate_yandex_full_streams(info):
    """Reject short previews and streams we cannot verify as full MP3/audio."""
    entries = info.get("entries") if isinstance(info, dict) else None
    if entries is None:
        entries = [info]
    else:
        entries = [entry for entry in entries if isinstance(entry, dict)]
    if not entries:
        raise RuntimeError("Яндекс Музыка не вернула доступных аудиозаписей.")

    for entry in entries:
        formats = entry.get("formats") or [entry]
        audio_formats = [
            item for item in formats
            if item.get("acodec") not in (None, "none") and item.get("url")
        ]
        if not audio_formats:
            raise RuntimeError(
                "Яндекс не предоставил прямой аудиопоток для одной из записей."
            )
        best = max(
            audio_formats,
            key=lambda item: (
                item.get("abr") or 0,
                item.get("tbr") or 0,
                item.get("filesize") or 0,
            ),
        )
        marker = f"{best.get('url', '')} {best.get('format_id', '')}".lower()
        if "preview" in marker or "sample" in marker:
            raise RuntimeError(
                "Яндекс отдал только короткий preview, а не полный трек. "
                "Проверь действующую сессию и права аккаунта; preview не будет сохранён как песня."
            )
        if ".m3u8" in marker or "audio_api_unavailable" in marker:
            raise RuntimeError(
                "Яндекс вернул защищённый поток, который SMR-DWN не обрабатывает."
            )


class SMRDWN:
    BG = "#080d0a"
    PANEL = "#0d1510"
    GREEN = "#ffffff"
    DIM = "#ffffff"
    WHITE = "#ffffff"
    CYAN = "#ffffff"
    RED = "#ffffff"
    YELLOW = "#ffffff"

    def __init__(self, root):
        self.root = root
        root.title(f"SMR-DWN | Terminal Downloader | {BUILD_LABEL}")
        root.geometry("900x730")
        root.minsize(720, 590)
        root.configure(bg=self.BG)
        self.events = queue.Queue()
        self.busy = False
        self.output_dir = DEFAULT_DIR
        self.output_dir_var = tk.StringVar(value=str(self.output_dir))
        self.audio_only = tk.BooleanVar(value=False)
        self.playlist = tk.BooleanVar(value=False)
        self.quality_value = tk.StringVar(value="BEST AVAILABLE")
        self.browser_session = BrowserSession()
        self.session_status = None
        self._build()
        self._log("SMR-DWN TERMINAL DOWNLOADER", "title")
        self._log("SYSTEM  : ONLINE", "success")
        self._log("ENGINE  : yt-dlp / FFmpeg", "info")
        self._log(f"VERSION : {BUILD_LABEL}", "info")
        self._log("TARGETS : YouTube / VK video + audio / Yandex Music MP3 / yt-dlp", "info")
        self._log(f"OUTPUT  : {self.output_dir}", "dim")
        self._log("AUDIO   : browser session for VK / Yandex; no token or cookie export.", "success")
        self._log("COMMANDS: help | folder | clear | open browser", "dim")
        self._log("-" * 78, "dim")
        root.after(100, self._process_events)
        root.protocol("WM_DELETE_WINDOW", self._close)

    def _build(self):
        header = tk.Frame(self.root, bg=self.BG)
        header.pack(fill="x", padx=18, pady=(16, 8))
        tk.Label(header, text="SMR-DWN", bg=self.BG, fg=self.GREEN,
                 font=("Consolas", 25, "bold")).pack(side="left")
        tk.Label(header, text=" // TERMINAL DOWNLOADER", bg=self.BG,
                 fg=self.DIM, font=("Consolas", 11)).pack(side="left", pady=(10, 0))
        tk.Label(header, text=f"  {BUILD_LABEL}", bg=self.BG,
                 fg=self.WHITE, font=("Consolas", 9)).pack(side="right", pady=(12, 0))
        tk.Frame(self.root, bg="#1c9d4d", height=1).pack(fill="x", padx=18, pady=(0, 7))

        # Slim illuminated progress strip at the top of the terminal.
        progress_row = tk.Frame(self.root, bg=self.BG)
        progress_row.pack(fill="x", padx=18, pady=(0, 10))
        self.progress_canvas = tk.Canvas(
            progress_row, height=7, bg="#102016", highlightthickness=1,
            highlightbackground="#285b37", bd=0
        )
        self.progress_canvas.pack(side="left", fill="x", expand=True)
        self.progress_text = tk.Label(
            progress_row, text="0%", bg=self.BG, fg=self.WHITE,
            font=("Consolas", 9), width=6, anchor="e"
        )
        self.progress_text.pack(side="right", padx=(9, 0))
        self.root.update_idletasks()
        self._set_progress(0)

        pane = tk.Frame(self.root, bg=self.PANEL, highlightbackground="#1d4b2b",
                        highlightthickness=1)
        pane.pack(fill="both", expand=True, padx=18, pady=(0, 10))
        self.console = tk.Text(pane, bg=self.PANEL, fg=self.WHITE,
            insertbackground=self.GREEN, selectbackground="#214a30",
            font=("Consolas", 10), wrap="word", relief="flat", padx=14, pady=12,
            state="disabled", highlightthickness=0, spacing1=2, spacing3=3)
        scroll = tk.Scrollbar(pane, command=self.console.yview, bg=self.PANEL,
                              troughcolor=self.BG, activebackground="#39ff78")
        self.console.configure(yscrollcommand=scroll.set)
        self.console.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.console.tag_configure("title", foreground=self.GREEN,
                                   font=("Consolas", 11, "bold"))
        self.console.tag_configure("success", foreground=self.GREEN)
        self.console.tag_configure("info", foreground=self.CYAN)
        self.console.tag_configure("dim", foreground=self.DIM)
        self.console.tag_configure("error", foreground=self.RED)
        self.console.tag_configure("warning", foreground=self.YELLOW)

        prompt = tk.Frame(self.root, bg=self.BG)
        prompt.pack(fill="x", padx=18, pady=(0, 10))
        tk.Label(prompt, text="SMR-DWN>", bg=self.BG, fg=self.GREEN,
                 font=("Consolas", 12, "bold")).pack(side="left", padx=(0, 9))
        self.url_entry = tk.Entry(prompt, bg="#111b14", fg=self.WHITE,
            insertbackground=self.GREEN, selectbackground="#214a30",
            relief="flat", font=("Consolas", 11), highlightthickness=1,
            highlightbackground="#285b37", highlightcolor=self.GREEN)
        self.url_entry.pack(side="left", fill="x", expand=True, ipady=9)
        self.url_entry.bind("<Return>", lambda _e: self._handle_prompt())
        self._bind_clipboard_shortcuts(self.url_entry)
        self.url_entry.focus_set()

        controls = tk.Frame(self.root, bg=self.BG)
        controls.pack(fill="x", padx=18, pady=(0, 10))
        qbox = tk.Frame(controls, bg=self.BG)
        qbox.pack(side="left", fill="x", expand=True)
        tk.Label(qbox, text="QUALITY", bg=self.BG, fg=self.DIM,
                 font=("Consolas", 9, "bold")).pack(anchor="w")
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Term.TCombobox", fieldbackground="#111b14",
            background="#15251a", foreground=self.GREEN, arrowcolor=self.GREEN,
            bordercolor="#285b37", lightcolor="#285b37", darkcolor="#285b37",
            padding=5, font=("Consolas", 10))
        style.map("Term.TCombobox", fieldbackground=[("readonly", "#111b14")],
            foreground=[("readonly", self.GREEN)],
            selectbackground=[("readonly", "#111b14")],
            selectforeground=[("readonly", self.GREEN)])
        self.quality = ttk.Combobox(qbox, textvariable=self.quality_value,
            values=list(FORMATS), state="readonly", style="Term.TCombobox", width=22)
        self.quality.pack(anchor="w", pady=(4, 0))
        toggles = tk.Frame(controls, bg=self.BG)
        toggles.pack(side="left", padx=(18, 0), pady=(16, 0))
        common = dict(bg=self.BG, fg=self.WHITE, activebackground=self.BG,
            activeforeground=self.GREEN, selectcolor="#111b14",
            font=("Consolas", 9), highlightthickness=0, bd=0)
        tk.Checkbutton(toggles, text="AUDIO ONLY", variable=self.audio_only,
            command=self._toggle_quality, **common).pack(anchor="w")
        tk.Checkbutton(toggles, text="PLAYLIST", variable=self.playlist,
            **common).pack(anchor="w")

        session_row = tk.Frame(self.root, bg=self.BG)
        session_row.pack(fill="x", padx=18, pady=(0, 8))
        tk.Label(session_row, text="AUDIO SESSION:", bg=self.BG, fg=self.DIM,
                 font=("Consolas", 9, "bold")).pack(side="left")
        self._button(
            session_row, "OPEN BROWSER", self.open_browser_session
        ).pack(side="left", padx=(9, 12))
        self.session_status = tk.Label(
            session_row, text="VK / YANDEX · NO MANUAL TOKENS",
            bg=self.BG, fg=self.DIM, font=("Consolas", 8)
        )
        self.session_status.pack(side="left")

        folder = tk.Frame(self.root, bg=self.BG)
        folder.pack(fill="x", padx=18, pady=(0, 8))
        tk.Label(folder, text="SAVE TO:", bg=self.BG, fg=self.DIM,
                 font=("Consolas", 9, "bold")).pack(side="left")
        self.folder_entry = tk.Entry(
            folder, textvariable=self.output_dir_var, bg="#111b14", fg=self.WHITE,
            insertbackground=self.GREEN, selectbackground="#214a30",
            relief="flat", font=("Consolas", 9), highlightthickness=1,
            highlightbackground="#285b37", highlightcolor=self.GREEN
        )
        self.folder_entry.pack(side="left", padx=9, fill="x", expand=True, ipady=6)
        self._bind_clipboard_shortcuts(self.folder_entry)
        self._button(folder, "CHANGE PATH", self.choose_folder).pack(side="right")

        filename_row = tk.Frame(self.root, bg=self.BG)
        filename_row.pack(fill="x", padx=18, pady=(0, 10))
        tk.Label(
            filename_row, text="FILE NAME:", bg=self.BG, fg=self.DIM,
            font=("Consolas", 9, "bold")
        ).pack(side="left")
        self.filename_entry = tk.Entry(
            filename_row, bg="#111b14", fg=self.WHITE,
            insertbackground=self.GREEN, selectbackground="#214a30",
            relief="flat", font=("Consolas", 10), highlightthickness=1,
            highlightbackground="#285b37", highlightcolor=self.GREEN
        )
        self.filename_entry.pack(side="left", fill="x", expand=True, padx=(9, 8), ipady=6)
        self._button(filename_row, "SAVE AS...", self.save_as).pack(side="right")

        bottom = tk.Frame(self.root, bg=self.BG)
        bottom.pack(fill="x", padx=18, pady=(0, 16))
        self.download_btn = self._button(bottom, "[ ENTER ] START DOWNLOAD",
                                          self.start_download, True)
        self.download_btn.pack(side="left")
        self._button(bottom, "OPEN FOLDER", self.open_folder).pack(side="left", padx=8)
        tk.Label(bottom, text="SMR-DWN // READY", bg=self.BG, fg=self.WHITE,
                 font=("Consolas", 9)).pack(side="right", pady=8)

    def _button(self, parent, text, command, primary=False):
        return tk.Button(parent, text=text, command=command,
            bg="#153d22" if primary else "#111b14",
            fg=self.GREEN if primary else self.WHITE,
            activebackground="#245c34", activeforeground="#ffffff",
            disabledforeground="#4a6752", relief="flat", bd=0,
            padx=12, pady=8, font=("Consolas", 9, "bold"),
            cursor="hand2", highlightthickness=1, highlightbackground="#285b37")

    def _set_progress(self, percent):
        """Redraw a slim illuminated progress strip."""
        if percent is None:
            return
        percent = max(0.0, min(100.0, float(percent)))
        self.progress_text.configure(text=f"{percent:3.0f}%")
        canvas = self.progress_canvas
        canvas.delete("all")
        width = max(1, canvas.winfo_width())
        height = max(5, canvas.winfo_height())
        canvas.create_rectangle(0, 0, width, height, fill="#102016", outline="")
        fill_width = int(width * percent / 100.0)
        if fill_width > 0:
            canvas.create_rectangle(0, 0, fill_width, height, fill="#176b34", outline="")
            canvas.create_rectangle(0, 1, fill_width, max(2, height - 1),
                                    fill="#39d96b", outline="")
            canvas.create_rectangle(0, 2, fill_width, max(3, height - 2),
                                    fill="#8dffad", outline="")
            canvas.create_rectangle(max(0, fill_width - 3), 0, fill_width, height,
                                    fill="#ffffff", outline="")

    def _sanitize_filename(self, value):
        name = value.strip()
        if not name:
            return ""
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
        if Path(name).suffix.lower() in {".mp4", ".mkv", ".webm", ".mp3", ".m4a", ".mov"}:
            name = Path(name).stem
        if name.upper() in {"CON", "PRN", "AUX", "NUL"} or re.fullmatch(r"(COM|LPT)[1-9]", name.upper()):
            name = "_" + name
        return name[:150]

    def save_as(self):
        """Choose both the output directory and a custom base filename."""
        initial_name = self.filename_entry.get().strip() or "video"
        chosen = filedialog.asksaveasfilename(
            title="Choose save location and file name",
            initialdir=str(self.output_dir if self.output_dir.exists() else Path.home()),
            initialfile=initial_name,
            filetypes=[("Video and audio files", "*.mp4 *.mkv *.webm *.mp3 *.m4a"),
                       ("All files", "*.*")]
        )
        if chosen:
            target = Path(chosen)
            self.output_dir = target.parent
            self.output_dir_var.set(str(self.output_dir))
            base_name = target.name
            if Path(base_name).suffix.lower() in {".mp4", ".mkv", ".webm", ".mp3", ".m4a", ".mov"}:
                base_name = Path(base_name).stem
            self.filename_entry.delete(0, "end")
            self.filename_entry.insert(0, base_name)
            self.folder_label.configure(text=str(self.output_dir))
            self._log(f"SAVE TARGET SET: {target}", "success")

    def _log(self, message, tag="info"):
        stamp = datetime.now().strftime("%H:%M:%S")
        self.console.configure(state="normal")
        self.console.insert("end", f"[{stamp}] ", "dim")
        self.console.insert("end", message + "\n", tag)
        self.console.see("end")
        self.console.configure(state="disabled")

    def _handle_prompt(self):
        text = self.url_entry.get().strip()
        self.url_entry.delete(0, "end")
        if not text:
            return
        cmd = text.lower()
        if cmd in ("help", "/help"):
            self._log("COMMANDS: paste URL | help | folder | clear | open browser", "info")
            self._log("OPTIONS : AUDIO ONLY exports MP3. VK and Yandex use the dedicated browser profile.", "dim")
        elif cmd in ("open browser", "browser", "/browser"):
            self.open_browser_session()
        elif cmd in ("folder", "/folder"):
            self.open_folder()
        elif cmd in ("clear", "/clear"):
            self.console.configure(state="normal")
            self.console.delete("1.0", "end")
            self.console.configure(state="disabled")
            self._log("CONSOLE CLEARED. SYSTEM READY.", "success")
        elif text.startswith(("https://", "http://")):
            self.url_entry.insert(0, text)
            self.start_download()
        else:
            self._log(f"UNKNOWN COMMAND: {text}. Type help.", "warning")

    def _bind_clipboard_shortcuts(self, widget):
        """Bind Windows clipboard shortcuts to any editable text field."""
        widget.bind("<Control-KeyPress>", self._handle_control_key)
        widget.bind("<Control-v>", self._paste_clipboard)
        widget.bind("<Control-V>", self._paste_clipboard)
        widget.bind("<Shift-Insert>", self._paste_clipboard)

    def _event_entry(self, event=None):
        widget = getattr(event, "widget", None)
        return widget if isinstance(widget, tk.Entry) else self.url_entry

    def _handle_control_key(self, event):
        key = event.keysym.lower()
        if key == "v":
            return self._paste_clipboard(event)
        if key == "c":
            return self._copy_selection(event)
        if key == "x":
            return self._cut_selection(event)
        return None

    def _paste_clipboard(self, event=None):
        widget = self._event_entry(event)
        try:
            pasted = self.root.clipboard_get()
            if widget.selection_present():
                widget.delete("sel.first", "sel.last")
            widget.insert(tk.INSERT, pasted)
        except tk.TclError:
            pass
        widget.focus_set()
        return "break"

    def _copy_selection(self, event=None):
        widget = self._event_entry(event)
        try:
            if widget.selection_present():
                self.root.clipboard_clear()
                self.root.clipboard_append(widget.selection_get())
        except tk.TclError:
            pass
        return "break"

    def _cut_selection(self, event=None):
        widget = self._event_entry(event)
        self._copy_selection(event)
        try:
            if widget.selection_present():
                widget.delete("sel.first", "sel.last")
        except tk.TclError:
            pass
        return "break"

    def _toggle_quality(self):
        self.quality.configure(state="disabled" if self.audio_only.get() else "readonly")

    def _sync_output_dir(self, create=False):
        raw_path = self.output_dir_var.get().strip().strip('"')
        if not raw_path:
            raise ValueError("Specify a download folder in SAVE TO.")
        path = Path(os.path.expandvars(os.path.expanduser(raw_path)))
        if not path.is_absolute():
            path = Path.cwd() / path
        path = path.resolve()
        if path.exists() and not path.is_dir():
            raise NotADirectoryError(f"Download path is a file, not a folder: {path}")
        if create:
            path.mkdir(parents=True, exist_ok=True)
        self.output_dir = path
        self.output_dir_var.set(str(path))
        return path

    def open_browser_session(self):
        try:
            message = self.browser_session.open()
            self.session_status.configure(text="BROWSER PROFILE · SIGN IN THERE", fg=self.GREEN)
            self._log(message, "success")
            self._log("SESSION: stored by the browser profile; never exported to a cookie file.", "dim")
        except Exception as exc:
            self._log(f"BROWSER SESSION: {exc}", "error")

    def choose_folder(self):
        try:
            initial = self._sync_output_dir(create=False)
            if not initial.exists():
                initial = Path.home()
        except (OSError, ValueError):
            initial = Path.home()
        chosen = filedialog.askdirectory(
            title="Select download directory",
            initialdir=str(initial),
            mustexist=False
        )
        if chosen:
            self.output_dir = Path(chosen).resolve()
            self.output_dir_var.set(str(self.output_dir))
            self._log(f"OUTPUT DIRECTORY SET: {self.output_dir}", "success")

    def open_folder(self):
        try:
            folder = self._sync_output_dir(create=True)
            os.startfile(str(folder))
            self._log(f"OPENED DIRECTORY: {folder}", "info")
        except (OSError, ValueError) as exc:
            self._log(f"ERROR: invalid output folder: {exc}", "error")

    def start_download(self):
        if self.busy:
            self._log("BUSY: another download is already running.", "warning")
            return
        url = self.url_entry.get().strip()
        if not url.startswith(("https://", "http://")):
            self._log("ERROR: enter a full http:// or https:// URL.", "error")
            return

        is_yandex = is_yandex_music_url(url)
        is_vk_audio = is_vk_music_url(url)
        vk_source = parse_vk_audio_url(url) if is_vk_audio else None
        if is_vk_audio and not vk_source:
            self._log("VK AUDIO: unsupported link. Use a track, playlist, or your /audio page.", "error")
            return

        cookie_jar = None
        if is_yandex or is_vk_audio:
            try:
                cookie_jar = self.browser_session.get_cookie_jar()
            except Exception as exc:
                self._log(f"AUDIO SESSION: {exc}", "error")
                self._log("Use OPEN BROWSER, sign in to the service, then retry.", "warning")
                return

            service = "yandex" if is_yandex else "vk"
            if not has_service_session(cookie_jar, service):
                self._log(f"{service.upper()}: session not found in the SMR-DWN browser profile.", "error")
                self._log("Press OPEN BROWSER and sign in to the service in that window.", "warning")
                return

        try:
            folder = self._sync_output_dir(create=True)
        except (OSError, ValueError) as exc:
            self._log(f"ERROR: cannot use download folder: {exc}", "error")
            return
        typed_name = self.filename_entry.get()
        filename = self._sanitize_filename(typed_name)
        if typed_name.strip() and not filename:
            self._log("ERROR: file name is empty or invalid.", "error")
            return

        if vk_source:
            self.busy = True
            self.download_btn.configure(state="disabled")
            self._set_progress(0)
            self._log("SOURCE  : VK AUDIO PAGE GRABBER", "info")
            self._log("SESSION : local browser session detected; no API token.", "success")
            self._log("FORMAT  : direct MP3 stream only; protected streams are skipped.", "info")
            threading.Thread(
                target=self._download_vk_music_worker,
                args=(vk_source, cookie_jar, folder, filename),
                daemon=True,
            ).start()
            return

        self.busy = True
        self.download_btn.configure(state="disabled")
        self._set_progress(0)
        audio = self.audio_only.get() or is_yandex
        playlist = self.playlist.get() or (is_yandex and is_yandex_collection_url(url))
        quality = self.quality_value.get()
        self._log(f"REQUEST : {url}", "info")
        self._log(f"QUALITY : {'AUDIO / MP3' if audio else quality}", "info")
        if is_yandex:
            self._log("SOURCE  : YANDEX MUSIC PAGE GRABBER", "info")
            self._log("SESSION : local browser session detected; no cookies export.", "success")
            if playlist:
                self._log("MODE    : collection detected; downloading available full tracks.", "info")
        self._log(f"FILE    : {filename if filename else 'original media title'}", "info")
        self._log("STATUS  : resolving media and checking stream availability...", "warning")
        threading.Thread(
            target=self._download_worker,
            args=(url, audio, playlist, quality, folder, filename, cookie_jar),
            daemon=True,
        ).start()

    def _download_vk_music_worker(self, source, cookie_jar, folder, filename):
        def progress(percent, message):
            self.events.put(("progress", percent, message))

        try:
            saved = download_vk_audio(
                source, cookie_jar, folder, filename, progress_callback=progress
            )
            self.events.put((
                "done", True, f"VK AUDIO: {len(saved)} MP3 file(s) saved"
            ))
        except Exception as exc:
            self.events.put(("done", False, str(exc)))

    def _download_worker(self, url, audio, playlist, quality, folder, filename, cookie_jar=None):
        try:
            ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
            def hook(data):
                status = data.get("status")
                if status == "downloading":
                    total = data.get("total_bytes") or data.get("total_bytes_estimate") or 0
                    done = data.get("downloaded_bytes", 0)
                    pct = done / total * 100 if total else 0
                    speed = data.get("_speed_str", "calculating").strip()
                    eta = data.get("_eta_str", "unknown").strip()
                    self.events.put(("progress", pct, f"DOWNLOADING {pct:5.1f}% | {speed} | ETA {eta}"))
                elif status == "finished":
                    self.events.put(("progress", 98, "TRANSFER COMPLETE | merging media streams..."))
            if filename and playlist:
                output_template = str(folder / f"{filename} - %(playlist_index)03d - %(title).100B [%(id)s].%(ext)s")
            elif filename:
                output_template = str(folder / f"{filename}.%(ext)s")
            else:
                output_template = str(folder / "%(title).180B [%(id)s].%(ext)s")
            opts = {
                "format": "bestaudio/best" if audio else FORMATS[quality],
                "outtmpl": output_template,
                "noplaylist": not playlist, "windowsfilenames": True,
                "quiet": True, "no_warnings": True, "progress_hooks": [hook],
                "ffmpeg_location": ffmpeg_exe, "overwrites": False,
                "continuedl": True, "retries": 3, "fragment_retries": 3,
            }
            if audio:
                opts["postprocessors"] = [{
                    "key": "FFmpegExtractAudio", "preferredcodec": "mp3",
                    "preferredquality": "320",
                }]
            else:
                opts["merge_output_format"] = "mp4"
            with yt_dlp.YoutubeDL(opts) as downloader:
                if cookie_jar is not None:
                    for cookie in cookie_jar:
                        downloader.cookiejar.set_cookie(cookie)
                if is_yandex_music_url(url):
                    info = downloader.extract_info(url, download=False)
                    _validate_yandex_full_streams(info)
                    info = downloader.process_ie_result(info, download=True)
                else:
                    info = downloader.extract_info(url, download=True)
            self.events.put(("done", True, info.get("title", "Media")))
        except Exception as exc:
            self.events.put(("done", False, str(exc)))

    def _process_events(self):
        try:
            while True:
                event = self.events.get_nowait()
                if event[0] == "progress":
                    self._set_progress(event[1])
                    self._log(event[2], "info")
                elif event[0] == "done":
                    self.busy = False
                    self.download_btn.configure(state="normal")
                    if event[1]:
                        self._set_progress(100)
                        self._log(f"SUCCESS: {event[2]}", "success")
                        self._log(f"SAVED TO: {self.output_dir}", "success")
                    else:
                        self._log(f"DOWNLOAD FAILED: {event[2]}", "error")
                        self._log("Check URL, permissions, network, or update yt-dlp.", "warning")
                    self._log("-" * 78, "dim")
        except queue.Empty:
            pass
        self.root.after(100, self._process_events)

    def _close(self):
        if self.busy:
            self._log("Window closed while download was running.", "warning")
        self.root.destroy()


def main():
    root = tk.Tk()
    SMRDWN(root)
    root.mainloop()


if __name__ == "__main__":
    main()
