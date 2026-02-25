import os
import io
import time
import random
import shutil
import subprocess
import concurrent.futures
from collections import Counter

import dashscope
import numpy as np
import soundfile as sf
from silero_vad import load_silero_vad

from qwen3_asr_toolkit.qwen3asr import language_code_mapping
from qwen3_asr_toolkit.audio_tools import load_audio, process_vad, WAV_SAMPLE_RATE

SUPPORTED_AUDIO_EXTENSIONS = {
    ".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aac",
    ".wma", ".opus", ".webm", ".mp4", ".mov", ".mkv",
    ".avi", ".ts", ".aiff", ".amr",
}

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
MAX_API_RETRY = 10
API_RETRY_SLEEP = (1, 3)


# ── Helpers ──────────────────────────────────────────────────────────

def _ffmpeg_available() -> bool:
    try:
        subprocess.run(
            ["ffmpeg", "-version"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=_CREATE_NO_WINDOW,
        )
        return True
    except FileNotFoundError:
        return False


def is_audio_file(filepath: str) -> bool:
    return os.path.splitext(filepath)[1].lower() in SUPPORTED_AUDIO_EXTENSIONS


def list_audio_files(folder: str) -> list[str]:
    files = []
    for name in sorted(os.listdir(folder)):
        full = os.path.join(folder, name)
        if os.path.isfile(full) and is_audio_file(full):
            files.append(full)
    return files


def convert_to_mp3(filepath: str, output_dir: str | None = None) -> str | None:
    """Convert an audio file to mp3 using ffmpeg.
    Returns the mp3 path, or None if ffmpeg is unavailable."""
    ext = os.path.splitext(filepath)[1].lower()
    if ext == ".mp3":
        return filepath

    if not _ffmpeg_available():
        return None

    if output_dir is None:
        output_dir = os.path.dirname(filepath)
    os.makedirs(output_dir, exist_ok=True)

    base = os.path.splitext(os.path.basename(filepath))[0]
    mp3_path = os.path.join(output_dir, base + ".mp3")

    subprocess.run(
        ["ffmpeg", "-y", "-i", filepath, "-ab", "192k", "-ar", "16000", "-ac", "1", mp3_path],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=_CREATE_NO_WINDOW, check=True,
    )
    return mp3_path


def _save_chunk_as_mp3(wav_data: np.ndarray, mp3_path: str):
    """Save a numpy audio array (16 kHz mono float32) as an mp3 file via ffmpeg."""
    os.makedirs(os.path.dirname(mp3_path), exist_ok=True)
    buf = io.BytesIO()
    sf.write(buf, wav_data, WAV_SAMPLE_RATE, format="WAV", subtype="PCM_16")
    subprocess.run(
        ["ffmpeg", "-y", "-i", "pipe:0", "-ab", "192k", "-ar", "16000", "-ac", "1", "-f", "mp3", mp3_path],
        input=buf.getvalue(),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=_CREATE_NO_WINDOW, check=True,
    )


def _post_text_process(text, threshold=20):
    """Remove repetitive ASR artifacts (ported from upstream QwenASR)."""
    def fix_char_repeats(s, thresh):
        res, i, n = [], 0, len(s)
        while i < n:
            count = 1
            while i + count < n and s[i + count] == s[i]:
                count += 1
            res.append(s[i] if count > thresh else s[i:i + count])
            i += count
        return "".join(res)

    def fix_pattern_repeats(s, thresh, max_len=20):
        n = len(s)
        if n < thresh * 2:
            return s
        i, result = 0, []
        while i <= n - thresh * 2:
            found = False
            for k in range(1, max_len + 1):
                if i + k * thresh > n:
                    break
                pattern = s[i:i + k]
                valid = all(s[i + rep * k:i + rep * k + k] == pattern for rep in range(1, thresh))
                if valid:
                    end_index = i + thresh * k
                    while end_index + k <= n and s[end_index:end_index + k] == pattern:
                        end_index += k
                    result.append(pattern)
                    result.append(fix_pattern_repeats(s[end_index:], thresh, max_len))
                    i = n
                    found = True
                    break
            if not found:
                result.append(s[i])
                i += 1
        if not found:
            result.append(s[i:])
        return "".join(result)

    text = fix_char_repeats(text, threshold)
    return fix_pattern_repeats(text, threshold)


# ── Single-chunk ASR call ────────────────────────────────────────────

def _to_dashscope_file_url(path: str) -> str:
    """Convert a local path to a file:// URL that DashScope SDK understands.
    DashScope strips 'file://' and uses the remainder as a local path,
    so on Windows we need file://C:/... (NOT file:///C:/...)."""
    abspath = os.path.abspath(path).replace("\\", "/")
    return f"file://{abspath}"


def _call_asr(audio_path: str, context: str, log=None):
    """Call the Qwen3-ASR API for a single audio file. Returns (language, text).
    Logs all retry details through log callback so errors are visible."""
    file_url = _to_dashscope_file_url(audio_path)

    if log:
        log(f"  API call: {os.path.basename(audio_path)} ({os.path.getsize(audio_path) / 1024:.0f} KB)")

    response = None
    last_error = None

    for attempt in range(MAX_API_RETRY):
        try:
            messages = [
                {"role": "system", "content": [{"text": context}]},
                {"role": "user", "content": [{"audio": file_url}]},
            ]
            response = dashscope.MultiModalConversation.call(
                model="qwen3-asr-flash",
                messages=messages,
                result_format="message",
                asr_options={"enable_lid": True, "enable_itn": False},
            )

            if response.status_code != 200:
                raise Exception(
                    f"API returned {response.status_code}: "
                    f"code={getattr(response, 'code', '?')}, "
                    f"message={getattr(response, 'message', '?')}"
                )

            output = response["output"]["choices"][0]
            recog_text = ""
            if len(output["message"]["content"]):
                recog_text = output["message"]["content"][0]["text"] or ""

            lang_code = None
            if "annotations" in output["message"]:
                lang_code = output["message"]["annotations"][0]["language"]
            language = language_code_mapping.get(lang_code, "Not Supported")

            return language, _post_text_process(recog_text)

        except Exception as e:
            last_error = e
            if log:
                log(f"  Retry {attempt + 1}/{MAX_API_RETRY} for {os.path.basename(audio_path)}: {e}")

            if response is not None and getattr(response, "code", None) == "DataInspectionFailed":
                break

            time.sleep(random.uniform(*API_RETRY_SLEEP))

    raise Exception(
        f"ASR failed for {os.path.basename(audio_path)} after {MAX_API_RETRY} retries. "
        f"Last error: {last_error}"
    )


# ── Main transcription pipeline ─────────────────────────────────────

DASHSCOPE_ENDPOINTS = {
    "International (Singapore)": "https://dashscope-intl.aliyuncs.com/api/v1",
    "China Mainland": "https://dashscope.aliyuncs.com/api/v1",
}


def transcribe_file(
    filepath: str,
    api_key: str,
    output_dir: str,
    server: str = "International (Singapore)",
    mp3_dir: str | None = None,
    num_threads: int = 4,
    vad_segment_threshold: int = 120,
    context: str = "",
    progress_callback=None,
    log_callback=None,
):
    """Transcribe a single audio file and save the result to output_dir.

    Pipeline:
      1. Convert to mp3 (saved to mp3_dir) if not already mp3
      2. Load audio from the mp3 file
      3. VAD segmentation if longer than 3 min
      4. Save each chunk as mp3 to a temp dir
      5. Send mp3 chunks to the Qwen ASR API
      6. Assemble and save transcript
    """
    def log(msg):
        if log_callback:
            log_callback(msg)

    dashscope.api_key = api_key
    dashscope.base_http_api_url = DASHSCOPE_ENDPOINTS.get(server, DASHSCOPE_ENDPOINTS["International (Singapore)"])
    log(f"Using server: {server}")

    basename = os.path.splitext(os.path.basename(filepath))[0]
    source_dir = os.path.dirname(os.path.abspath(filepath))
    tmp_dir = os.path.join(source_dir, "temp", basename)

    # Step 1: Convert to mp3 if needed, saving to the "mp3" folder
    ext = os.path.splitext(filepath)[1].lower()
    if ext != ".mp3":
        if mp3_dir is None:
            mp3_dir = os.path.join(source_dir, "mp3")
        log(f"Converting {os.path.basename(filepath)} to mp3...")
        mp3_result = convert_to_mp3(filepath, mp3_dir)
        if mp3_result is None:
            log("FFmpeg not found — skipping mp3 conversion, using original file directly")
            process_path = filepath
        else:
            process_path = mp3_result
            log(f"Saved mp3: {process_path}")
    else:
        process_path = filepath

    # Step 2: Load audio from the mp3 file
    log(f"Loading audio: {os.path.basename(process_path)}")
    wav = load_audio(process_path)
    duration = len(wav) / WAV_SAMPLE_RATE
    log(f"Audio duration: {duration:.1f}s")

    # Step 3: VAD segmentation if needed
    if duration >= 180:
        log("Audio is longer than 3 min, segmenting with VAD...")
        vad_model = load_silero_vad(onnx=True)
        wav_list = process_vad(wav, vad_model, segment_threshold_s=vad_segment_threshold)
        log(f"Segmented into {len(wav_list)} chunks")
    else:
        wav_list = [(0, len(wav), wav)]

    # Step 4: Save each chunk as mp3
    has_ffmpeg = _ffmpeg_available()
    chunk_path_list = []
    for idx, (_, _, wav_data) in enumerate(wav_list):
        if has_ffmpeg:
            chunk_path = os.path.join(tmp_dir, f"chunk_{idx}.mp3")
            _save_chunk_as_mp3(wav_data, chunk_path)
        else:
            chunk_path = os.path.join(tmp_dir, f"chunk_{idx}.wav")
            os.makedirs(os.path.dirname(chunk_path), exist_ok=True)
            sf.write(chunk_path, wav_data, WAV_SAMPLE_RATE)
        chunk_path_list.append(chunk_path)
    log(f"Saved {len(chunk_path_list)} chunk(s) as {'mp3' if has_ffmpeg else 'wav'}")

    total_chunks = len(chunk_path_list)
    completed = 0

    if progress_callback:
        progress_callback(0, total_chunks)

    # Step 5: Parallel API calls — errors are logged to the GUI
    log(f"Transcribing {total_chunks} chunk(s) with {num_threads} thread(s)...")
    results = []
    languages = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=num_threads) as executor:
        future_dict = {
            executor.submit(_call_asr, cp, context, log): idx
            for idx, cp in enumerate(chunk_path_list)
        }
        for future in concurrent.futures.as_completed(future_dict):
            idx = future_dict[future]
            language, recog_text = future.result()
            results.append((idx, recog_text))
            languages.append(language)
            completed += 1
            log(f"  Chunk {idx} done ({completed}/{total_chunks})")
            if progress_callback:
                progress_callback(completed, total_chunks)

    # Step 6: Assemble result
    results.sort(key=lambda x: x[0])
    full_text = " ".join(text for _, text in results)
    language = Counter(languages).most_common(1)[0][0]
    log(f"Detected language: {language}")

    # Step 7: Cleanup temp files
    if os.path.isdir(tmp_dir):
        shutil.rmtree(tmp_dir, ignore_errors=True)

    # Step 8: Save transcript
    os.makedirs(output_dir, exist_ok=True)
    txt_path = os.path.join(output_dir, basename + ".txt")
    with open(txt_path, "w", encoding="utf-8") as f:
        f.write(full_text + "\n")

    log(f"Transcript saved: {txt_path}")
    return txt_path
