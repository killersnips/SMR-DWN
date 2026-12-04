import os
import queue
import threading
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog

try:
    import yt_dlp
    import imageio_ffmpeg
except ImportError as exc:
    raise SystemExit("Missing dependencies. Run start.bat first.\n" + str(exc))

APP = "SMR-DWN"
DEFAULT_DIR = Path.home() / "Videos" / APP
FORMATS = {
    "BEST AVAILABLE": "bv*+ba/b",
    "2160p / 4K": "bv*[height<=2160]+ba/b[height<=2160]",
    "1440p": "bv*[height<=1440]+ba/b[height<=1440]",
    "1080p": "bv*[height<=1080]+ba/b[height<=1080]",
    "720p": "bv*[height<=720]+ba/b[height<=720]",
}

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
        root.title("SMR-DWN | Terminal Downloader")
        root.geometry("900x690")
        root.minsize(720, 560)
        root.configure(bg=self.BG)
        self.events = queue.Queue()
        self.busy = False
        self.output_dir = DEFAULT_DIR
        self.audio_only = tk.BooleanVar(value=False)
        self.playlist = tk.BooleanVar(value=False)
        self.quality_value = tk.StringVar(value="BEST AVAILABLE")
        self._build()
        self._log("SMR-DWN TERMINAL DOWNLOADER", "title")
        self._log("SYSTEM  : ONLINE", "success")
        self._log("ENGINE  : yt-dlp / FFmpeg", "info")
        self._log("TARGETS : YouTube / VK / supported public sources", "info")
        self._log(f"OUTPUT  : {self.output_dir}", "dim")
        self._log("READY   : Paste a video URL after the prompt and press ENTER.", "success")
        self._log("COMMANDS: help | folder | clear", "dim")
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
        tk.Frame(self.root, bg="#1c9d4d", height=1).pack(fill="x", padx=18, pady=(0, 12))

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
        # Explicit Windows clipboard shortcuts for reliable paste/copy/cut.
        self.url_entry.bind("<Control-KeyPress>", self._handle_control_key)
        self.url_entry.bind("<Control-v>", self._paste_clipboard)
        self.url_entry.bind("<Control-V>", self._paste_clipboard)
        self.url_entry.bind("<Shift-Insert>", self._paste_clipboard)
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

        folder = tk.Frame(self.root, bg=self.BG)
        folder.pack(fill="x", padx=18, pady=(0, 8))
        tk.Label(folder, text="SAVE TO:", bg=self.BG, fg=self.DIM,
                 font=("Consolas", 9, "bold")).pack(side="left")
        self.folder_label = tk.Label(folder, text=str(self.output_dir),
            bg=self.BG, fg=self.WHITE, font=("Consolas", 9), anchor="w")
        self.folder_label.pack(side="left", padx=9, fill="x", expand=True)
        self._button(folder, "CHANGE PATH", self.choose_folder).pack(side="right")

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
            self._log("COMMANDS: paste URL | help | folder | clear", "info")
            self._log("OPTIONS : select quality below; AUDIO ONLY exports MP3.", "dim")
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

    def _handle_control_key(self, event):
        key = event.keysym.lower()
        if key == "v":
            return self._paste_clipboard(event)
        if key == "c":
            return self._copy_selection(event)
        if key == "x":
            return self._cut_selection(event)
        return None

    def _paste_clipboard(self, _event=None):
        try:
            pasted = self.root.clipboard_get()
            if self.url_entry.selection_present():
                self.url_entry.delete("sel.first", "sel.last")
            self.url_entry.insert(tk.INSERT, pasted)
        except tk.TclError:
            # Empty or unavailable clipboard: do nothing, don't interrupt typing.
            pass
        self.url_entry.focus_set()
        return "break"

    def _copy_selection(self, _event=None):
        try:
            if self.url_entry.selection_present():
                selected = self.url_entry.selection_get()
                self.root.clipboard_clear()
                self.root.clipboard_append(selected)
        except tk.TclError:
            pass
        return "break"

    def _cut_selection(self, event=None):
        self._copy_selection(event)
        try:
            if self.url_entry.selection_present():
                self.url_entry.delete("sel.first", "sel.last")
        except tk.TclError:
            pass
        return "break"

    def _toggle_quality(self):
        self.quality.configure(state="disabled" if self.audio_only.get() else "readonly")

    def choose_folder(self):
        chosen = filedialog.askdirectory(title="Select download directory",
            initialdir=str(self.output_dir if self.output_dir.exists() else Path.home()))
        if chosen:
            self.output_dir = Path(chosen)
            self.folder_label.configure(text=str(self.output_dir))
            self._log(f"OUTPUT DIRECTORY SET: {self.output_dir}", "success")

    def open_folder(self):
        self.output_dir.mkdir(parents=True, exist_ok=True)
        os.startfile(str(self.output_dir))
        self._log(f"OPENED DIRECTORY: {self.output_dir}", "info")

    def start_download(self):
        if self.busy:
            self._log("BUSY: another download is already running.", "warning")
            return
        url = self.url_entry.get().strip()
        if not url.startswith(("https://", "http://")):
            self._log("ERROR: enter a full http:// or https:// URL.", "error")
            return
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.busy = True
        self.download_btn.configure(state="disabled")
        audio, playlist, quality, folder = (self.audio_only.get(),
            self.playlist.get(), self.quality_value.get(), self.output_dir)
        self._log(f"REQUEST : {url}", "info")
        self._log(f"QUALITY : {'AUDIO / MP3 320K' if audio else quality}", "info")
        self._log("STATUS  : resolving media and preparing download...", "warning")
        threading.Thread(target=self._download_worker,
            args=(url, audio, playlist, quality, folder), daemon=True).start()

    def _download_worker(self, url, audio, playlist, quality, folder):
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
                    self.events.put(("progress", f"DOWNLOADING {pct:5.1f}% | {speed} | ETA {eta}"))
                elif status == "finished":
                    self.events.put(("progress", "TRANSFER COMPLETE | merging media streams..."))
            opts = {
                "format": "bestaudio/best" if audio else FORMATS[quality],
                "outtmpl": str(folder / "%(title).180B [%(id)s].%(ext)s"),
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
                info = downloader.extract_info(url, download=True)
            self.events.put(("done", True, info.get("title", "Media")))
        except Exception as exc:
            self.events.put(("done", False, str(exc)))

    def _process_events(self):
        try:
            while True:
                event = self.events.get_nowait()
                if event[0] == "progress":
                    self._log(event[1], "info")
                elif event[0] == "done":
                    self.busy = False
                    self.download_btn.configure(state="normal")
                    if event[1]:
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
