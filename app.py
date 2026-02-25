import os
import sys
import json
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from transcriber import list_audio_files, is_audio_file, transcribe_file, SUPPORTED_AUDIO_EXTENSIONS

CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")


def load_config() -> dict:
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, "r") as f:
            return json.load(f)
    return {}


def save_config(cfg: dict):
    with open(CONFIG_FILE, "w") as f:
        json.dump(cfg, f, indent=2)


class TranscriptApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Transcript Generator — Qwen3 ASR")
        self.geometry("920x780")
        self.minsize(750, 700)
        self.configure(bg="#f5f5f5")

        self.cfg = load_config()
        self.file_vars: dict[str, tk.BooleanVar] = {}
        self.current_folder = self.cfg.get("last_folder", "")
        self.processing = False

        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("TFrame", background="#f5f5f5")
        style.configure("TLabel", background="#f5f5f5", font=("Segoe UI", 10))
        style.configure("TButton", font=("Segoe UI", 10), padding=6)
        style.configure("Header.TLabel", font=("Segoe UI", 14, "bold"), background="#f5f5f5")
        style.configure("Accent.TButton", font=("Segoe UI", 11, "bold"), padding=10)
        style.configure("TCheckbutton", background="#ffffff", font=("Segoe UI", 10))
        style.configure("TLabelframe", background="#f5f5f5")
        style.configure("TLabelframe.Label", background="#f5f5f5", font=("Segoe UI", 10, "bold"))

        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ── UI Construction ──────────────────────────────────────────────

    def _build_ui(self):
        # Header
        header = ttk.Label(self, text="Transcript Generator", style="Header.TLabel")
        header.pack(pady=(14, 4))

        # API key row
        api_frame = ttk.Frame(self)
        api_frame.pack(fill="x", padx=18, pady=(4, 6))
        ttk.Label(api_frame, text="API Key:").pack(side="left")
        self.api_key_var = tk.StringVar(value=os.environ.get("DASHSCOPE_API_KEY", ""))
        api_entry = ttk.Entry(api_frame, textvariable=self.api_key_var, show="*", width=40)
        api_entry.pack(side="left", padx=(8, 4))
        self.show_key_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            api_frame, text="Show", variable=self.show_key_var,
            command=lambda: api_entry.configure(show="" if self.show_key_var.get() else "*"),
        ).pack(side="left")
        ttk.Button(api_frame, text="Save Key", command=self._save_api_key).pack(side="left", padx=(4, 12))

        ttk.Label(api_frame, text="Server:").pack(side="left")
        self.server_var = tk.StringVar(value=self.cfg.get("server", "International (Singapore)"))
        server_combo = ttk.Combobox(
            api_frame, textvariable=self.server_var, width=22, state="readonly",
            values=["International (Singapore)", "China Mainland"],
        )
        server_combo.pack(side="left", padx=(4, 0))

        # Settings row
        settings_frame = ttk.Frame(self)
        settings_frame.pack(fill="x", padx=18, pady=(0, 6))

        ttk.Label(settings_frame, text="Threads:").pack(side="left")
        self.threads_var = tk.IntVar(value=self.cfg.get("threads", 4))
        threads_spin = ttk.Spinbox(settings_frame, from_=1, to=16, textvariable=self.threads_var, width=4)
        threads_spin.pack(side="left", padx=(4, 16))

        ttk.Label(settings_frame, text="VAD chunk (s):").pack(side="left")
        self.vad_var = tk.IntVar(value=self.cfg.get("vad_threshold", 120))
        vad_spin = ttk.Spinbox(settings_frame, from_=30, to=170, textvariable=self.vad_var, width=5)
        vad_spin.pack(side="left", padx=(4, 16))

        ttk.Label(settings_frame, text="Context:").pack(side="left")
        self.context_var = tk.StringVar(value=self.cfg.get("context", ""))
        ttk.Entry(settings_frame, textvariable=self.context_var, width=30).pack(side="left", padx=(4, 0))

        # Folder selection
        folder_frame = ttk.Frame(self)
        folder_frame.pack(fill="x", padx=18, pady=(0, 4))
        ttk.Button(folder_frame, text="Open Folder", command=self._select_folder).pack(side="left")
        ttk.Button(folder_frame, text="Add Files", command=self._add_files).pack(side="left", padx=(8, 0))
        self.folder_label = ttk.Label(folder_frame, text=self.current_folder or "No folder selected", foreground="#555")
        self.folder_label.pack(side="left", padx=(12, 0))

        # File list
        list_frame = ttk.LabelFrame(self, text="Audio Files")
        list_frame.pack(fill="both", expand=True, padx=18, pady=(0, 6))

        btn_row = ttk.Frame(list_frame)
        btn_row.pack(fill="x", padx=6, pady=(6, 0))
        ttk.Button(btn_row, text="Select All", command=self._select_all).pack(side="left")
        ttk.Button(btn_row, text="Deselect All", command=self._deselect_all).pack(side="left", padx=(6, 0))
        self.file_count_label = ttk.Label(btn_row, text="0 files")
        self.file_count_label.pack(side="right")

        canvas = tk.Canvas(list_frame, bg="#ffffff", highlightthickness=0)
        scrollbar = ttk.Scrollbar(list_frame, orient="vertical", command=canvas.yview)
        self.file_list_frame = ttk.Frame(canvas, style="TFrame")
        self.file_list_frame.configure(style="TFrame")

        self.file_list_frame.bind(
            "<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all"))
        )
        canvas.create_window((0, 0), window=self.file_list_frame, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)

        canvas.pack(side="left", fill="both", expand=True, padx=(6, 0), pady=6)
        scrollbar.pack(side="right", fill="y", pady=6)

        # Enable mouse wheel scrolling
        def _on_mousewheel(event):
            canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
        canvas.bind_all("<MouseWheel>", _on_mousewheel)

        # Progress
        progress_frame = ttk.Frame(self)
        progress_frame.pack(fill="x", padx=18, pady=(0, 4))
        self.progress_var = tk.DoubleVar(value=0)
        self.progress_bar = ttk.Progressbar(progress_frame, variable=self.progress_var, maximum=100)
        self.progress_bar.pack(fill="x")
        self.status_label = ttk.Label(progress_frame, text="Ready", foreground="#333")
        self.status_label.pack(anchor="w", pady=(2, 0))

        # Log area
        log_frame = ttk.LabelFrame(self, text="Log")
        log_frame.pack(fill="x", padx=18, pady=(0, 6))
        self.log_text = tk.Text(log_frame, height=7, wrap="word", font=("Consolas", 9), state="disabled", bg="#fafafa")
        log_scroll = ttk.Scrollbar(log_frame, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=log_scroll.set)
        self.log_text.pack(side="left", fill="both", expand=True, padx=(6, 0), pady=6)
        log_scroll.pack(side="right", fill="y", pady=6)

        # Bottom buttons
        bottom = ttk.Frame(self)
        bottom.pack(fill="x", padx=18, pady=(0, 14))
        self.process_btn = ttk.Button(
            bottom, text="Process Selected Files", style="Accent.TButton", command=self._start_processing
        )
        self.process_btn.pack(side="right")

        if self.current_folder:
            self._load_folder(self.current_folder)

    # ── Folder / File Operations ─────────────────────────────────────

    def _select_folder(self):
        folder = filedialog.askdirectory(title="Select Audio Folder", initialdir=self.current_folder or ".")
        if folder:
            self._load_folder(folder)

    def _add_files(self):
        ext_list = " ".join(f"*{e}" for e in sorted(SUPPORTED_AUDIO_EXTENSIONS))
        files = filedialog.askopenfilenames(
            title="Select Audio Files",
            filetypes=[("Audio/Video files", ext_list), ("All files", "*.*")],
        )
        if files:
            for f in files:
                if f not in self.file_vars and is_audio_file(f):
                    var = tk.BooleanVar(value=True)
                    self.file_vars[f] = var
            self.current_folder = ""
            self.folder_label.configure(text=f"{len(files)} file(s) added individually")
            self._render_file_list()

    def _load_folder(self, folder: str):
        self.current_folder = folder
        self.folder_label.configure(text=folder)
        audio_files = list_audio_files(folder)
        self.file_vars.clear()
        for f in audio_files:
            self.file_vars[f] = tk.BooleanVar(value=True)
        self._render_file_list()

    def _render_file_list(self):
        for widget in self.file_list_frame.winfo_children():
            widget.destroy()

        for filepath, var in self.file_vars.items():
            display = os.path.basename(filepath)
            ext = os.path.splitext(filepath)[1].lower()
            label_text = display
            if ext != ".mp3":
                label_text += f"  (will convert from {ext})"

            cb = ttk.Checkbutton(self.file_list_frame, text=label_text, variable=var)
            cb.configure(style="TCheckbutton")
            cb.pack(anchor="w", padx=8, pady=1)

        count = len(self.file_vars)
        self.file_count_label.configure(text=f"{count} file(s)")

    def _select_all(self):
        for var in self.file_vars.values():
            var.set(True)

    def _deselect_all(self):
        for var in self.file_vars.values():
            var.set(False)

    # ── Processing ───────────────────────────────────────────────────

    def _get_selected_files(self) -> list[str]:
        return [fp for fp, var in self.file_vars.items() if var.get()]

    def _log(self, msg: str):
        self.log_text.configure(state="normal")
        self.log_text.insert("end", msg + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _thread_safe_log(self, msg: str):
        self.after(0, self._log, msg)

    def _start_processing(self):
        if self.processing:
            return

        api_key = self.api_key_var.get().strip()
        if not api_key:
            messagebox.showwarning("API Key Required", "Please enter your API key and click 'Save Key', or set the DASHSCOPE_API_KEY environment variable.")
            return

        selected = self._get_selected_files()
        if not selected:
            messagebox.showinfo("No Files", "Please select at least one audio file to process.")
            return

        # Determine output directories (relative to source file location)
        if self.current_folder:
            base_dir = self.current_folder
        else:
            base_dir = os.path.dirname(selected[0])
        output_dir = os.path.join(base_dir, "transcripts")
        mp3_dir = os.path.join(base_dir, "mp3")

        server = self.server_var.get()

        self.processing = True
        self.process_btn.configure(state="disabled")
        self.progress_var.set(0)

        self._save_settings()

        thread = threading.Thread(
            target=self._process_files,
            args=(selected, api_key, output_dir, mp3_dir, server),
            daemon=True,
        )
        thread.start()

    def _process_files(self, files: list[str], api_key: str, output_dir: str, mp3_dir: str, server: str):
        total = len(files)
        succeeded = 0
        failed = 0

        for i, filepath in enumerate(files):
            name = os.path.basename(filepath)
            self.after(0, self.status_label.configure, {"text": f"Processing {i + 1}/{total}: {name}"})
            self._thread_safe_log(f"\n{'─' * 50}")
            self._thread_safe_log(f"[{i + 1}/{total}] {name}")

            def chunk_progress(current, total_chunks):
                if total_chunks == 0:
                    return
                file_base = i / total
                file_portion = 1 / total
                chunk_frac = current / total_chunks
                overall = (file_base + file_portion * chunk_frac) * 100
                self.after(0, self.progress_var.set, overall)

            try:
                transcribe_file(
                    filepath=filepath,
                    api_key=api_key,
                    server=server,
                    output_dir=output_dir,
                    mp3_dir=mp3_dir,
                    num_threads=self.threads_var.get(),
                    vad_segment_threshold=self.vad_var.get(),
                    context=self.context_var.get(),
                    progress_callback=chunk_progress,
                    log_callback=self._thread_safe_log,
                )
                succeeded += 1
            except Exception as e:
                failed += 1
                self._thread_safe_log(f"ERROR processing {name}: {e}")

        self.after(0, self.progress_var.set, 100)
        summary = f"Done! {succeeded} succeeded, {failed} failed. Transcripts saved to: {output_dir}"
        self.after(0, self.status_label.configure, {"text": summary})
        self._thread_safe_log(f"\n{summary}")
        self.after(0, lambda: self.process_btn.configure(state="normal"))
        self.processing = False

    # ── Persistence ──────────────────────────────────────────────────

    def _save_api_key(self):
        key = self.api_key_var.get().strip()
        if not key:
            messagebox.showwarning("Empty Key", "Please enter an API key first.")
            return
        os.environ["DASHSCOPE_API_KEY"] = key
        try:
            import subprocess
            subprocess.run(
                ["setx", "DASHSCOPE_API_KEY", key],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                check=True,
            )
            messagebox.showinfo("Saved", "API key saved to DASHSCOPE_API_KEY environment variable.")
        except Exception as e:
            messagebox.showerror("Error", f"Failed to save environment variable: {e}")

    def _save_settings(self):
        self.cfg.pop("api_key", None)
        self.cfg["server"] = self.server_var.get()
        self.cfg["last_folder"] = self.current_folder
        self.cfg["threads"] = self.threads_var.get()
        self.cfg["vad_threshold"] = self.vad_var.get()
        self.cfg["context"] = self.context_var.get()
        save_config(self.cfg)

    def _on_close(self):
        self._save_settings()
        self.destroy()


def main():
    app = TranscriptApp()
    app.mainloop()


if __name__ == "__main__":
    main()
