# Transcript Generator

A desktop application for batch audio transcription powered by the [Qwen3 ASR Toolkit](https://github.com/QwenLM/Qwen3-ASR-Toolkit).

## Features

- **File & folder selection** — pick individual files or load an entire folder of audio
- **Automatic format conversion** — non-mp3 files are converted to mp3 before processing
- **Batch processing** — transcribe multiple files in one run with parallel API calls
- **Transcript output** — results saved as `.txt` files in a `transcripts/` subfolder
- **Configurable settings** — thread count, VAD chunk duration, and ASR context hints
- **Settings persistence** — API key and preferences are remembered between sessions

## Prerequisites

1. **Python 3.8+**
2. **FFmpeg** — required by the ASR toolkit for media handling.
   Download from https://ffmpeg.org/download.html and add it to your system PATH.
3. **DashScope API Key** — obtain one from the [DashScope Console](https://dashscope.console.aliyun.com/apiKey).

## Installation

```bash
pip install -r requirements.txt
```

## Usage

```bash
python app.py
```

1. Enter your DashScope API key (or set the `DASHSCOPE_API_KEY` environment variable).
2. Click **Open Folder** to load all audio files from a directory, or **Add Files** to pick individual files.
3. Use the checkboxes to select which files to process. Files not in `.mp3` format will be automatically converted.
4. Adjust threads, VAD chunk duration, and context as needed.
5. Click **Process Selected Files**.
6. Transcripts are saved to a `transcripts/` folder next to the source files.

## Supported Formats

mp3, wav, flac, ogg, m4a, aac, wma, opus, webm, mp4, mov, mkv, avi, ts, aiff, amr
