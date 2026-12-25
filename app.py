import os
import re
import shutil
import subprocess
import tempfile
from urllib.parse import urlparse

import imageio_ffmpeg
import streamlit as st
import yt_dlp

FFMPEG = shutil.which("ffmpeg") or imageio_ffmpeg.get_ffmpeg_exe()

FORMATS = {
    "mp3": ("audio/mpeg", ["-c:a", "libmp3lame", "-b:a", "192k"]),
    "wav": ("audio/wav", ["-c:a", "pcm_s16le"]),
    "m4a": ("audio/mp4", ["-c:a", "aac", "-b:a", "192k"]),
    "flac": ("audio/flac", ["-c:a", "flac"]),
}


def atempo_chain(speed):
    """Change speed without changing pitch. Each atempo step stays in 0.5-2.0."""
    steps = []
    while speed > 2.0:
        steps.append(2.0)
        speed /= 2.0
    while speed < 0.5:
        steps.append(0.5)
        speed /= 0.5
    steps.append(speed)
    return ",".join(f"atempo={s:.4f}" for s in steps)


SITES = ("instagram.com",)
YOUTUBE = ("youtube.com", "youtu.be")


def is_supported(url, sites=SITES):
    parts = urlparse(url)
    host = (parts.hostname or "").lower()
    return parts.scheme in ("http", "https") and any(
        host == site or host.endswith("." + site) for site in sites
    )


def fetch_audio(url):
    """Download the audio of one video. Returns (bytes, title)."""
    with tempfile.TemporaryDirectory() as tmp:
        options = {
            "format": "bestaudio/best",
            "outtmpl": os.path.join(tmp, "audio.%(ext)s"),
            "noplaylist": True,
            "max_filesize": 100 * 1024 * 1024,
            "quiet": True,
        }
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=True)
        files = [f for f in os.listdir(tmp) if not f.endswith(".part")]
        if not files:
            raise RuntimeError("No audio was downloaded (limit is 100 MB).")
        with open(os.path.join(tmp, files[0]), "rb") as f:
            return f.read(), info.get("title") or "audio"


@st.cache_data(show_spinner=False, max_entries=5)
def process(data, speed, volume, fmt):
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "input")
        out = os.path.join(tmp, f"output.{fmt}")
        with open(src, "wb") as f:
            f.write(data)

        filters = f"{atempo_chain(speed)},volume={volume / 100:.2f}"
        if volume > 100:
            filters += ",alimiter=limit=0.95:level=false"  # reduces harsh clipping

        cmd = [FFMPEG, "-y", "-i", src, "-vn", "-filter:a", filters,
               *FORMATS[fmt][1], out]
        result = subprocess.run(cmd, capture_output=True)
        if result.returncode != 0:
            raise RuntimeError(result.stderr.decode(errors="ignore")[-600:])

        with open(out, "rb") as f:
            return f.read()



def get_duration(data):
    """Return media duration in seconds using FFmpeg's input probe output."""
    with tempfile.NamedTemporaryFile(suffix=".media", delete=False) as temp:
        temp.write(data)
        temp_path = temp.name
    try:
        result = subprocess.run(
            [FFMPEG, "-i", temp_path, "-f", "null", "-"],
            capture_output=True,
            text=True,
        )
        match = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", result.stderr)
        if not match:
            raise RuntimeError("Couldn't detect the audio duration.")
        hours, minutes, seconds = match.groups()
        return int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    finally:
        os.remove(temp_path)


@st.cache_data(show_spinner=False, max_entries=5)
def trim_audio(data, start, end, fmt):
    """Trim an already-processed audio file using final-output timestamps."""
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "processed_input")
        out = os.path.join(tmp, f"trimmed.{fmt}")
        with open(src, "wb") as f:
            f.write(data)

        filters = f"atrim=start={start:.3f}:end={end:.3f},asetpts=PTS-STARTPTS"
        cmd = [
            FFMPEG, "-y", "-i", src, "-vn", "-filter:a", filters,
            *FORMATS[fmt][1], out
        ]
        result = subprocess.run(cmd, capture_output=True)
        if result.returncode != 0:
            raise RuntimeError(result.stderr.decode(errors="ignore")[-600:])

        with open(out, "rb") as f:
            return f.read()

def copy_value(source_key, target_key):
    st.session_state[target_key] = st.session_state[source_key]


def slider_with_input(label, key, low, high, default, step, fmt):
    """A slider and a number box that always show the same value."""
    slider_key, input_key = f"{key}_slider", f"{key}_input"
    st.session_state.setdefault(slider_key, default)
    st.session_state.setdefault(input_key, default)

    left, right = st.columns([3, 1], vertical_alignment="bottom")
    left.slider(label, low, high, step=step, format=fmt, key=slider_key,
                on_change=copy_value, args=(slider_key, input_key))
    right.number_input(f"Type {label.lower()}", low, high, step=step,
                       format=fmt.replace("x", "").replace("%%", ""),
                       key=input_key,
                       on_change=copy_value, args=(input_key, slider_key))
    return st.session_state[slider_key]


def clean_name(name):
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", name).strip(" .")
    return name or "edited_audio"


st.set_page_config(page_title="Audinho", page_icon="🎧")
st.title("🎧 Audinho")
st.caption("Change your audio's speed and volume")

source = st.radio("Source", ["Upload a file", "Paste a link"], horizontal=True)

if source == "Upload a file":
    file = st.file_uploader(
        "Upload audio or video",
        type=["mp3", "wav", "m4a", "aac", "ogg", "opus", "flac", "wma",
              "aiff", "amr", "webm", "mp4", "mov"],
    )
    if file is None:
        st.info("Upload a file to start.")
        st.stop()
    data, title, source_id = file.getvalue(), os.path.splitext(file.name)[0], file.file_id
else:
    url = st.text_input("Instagram link").strip()
    if st.button("Get audio"):
        st.session_state.pop("link", None)
        if is_supported(url, YOUTUBE):
            st.warning("YouTube links aren't supported. Please upload the file instead.")
        elif not is_supported(url):
            st.error("Paste a full Instagram link, starting with https://")
        else:
            try:
                with st.spinner("Getting audio..."):
                    st.session_state.link = (*fetch_audio(url), url)
            except Exception as err:
                st.error("Couldn't get this video. It may be private, need a login, "
                         "or the site blocked the request.")
                st.code(str(err))
    if "link" not in st.session_state:
        st.stop()
    data, title, source_id = st.session_state.link
    st.success(f"Loaded: {title}")

speed = slider_with_input("Speed", "speed", 0.1, 10.0, 1.0, 0.05, "%.2fx")
volume = slider_with_input("Volume (%)", "volume", 0, 500, 100, 5, "%d%%")

col1, col2 = st.columns([3, 1])
default_name = title + "_edited"
name = col1.text_input("File name", default_name, key=f"name_{source_id}")
fmt = col2.selectbox("Format", list(FORMATS))

try:
    with st.spinner("Processing..."):
        output = process(data, speed, volume, fmt)
except RuntimeError as err:
    st.error("This file couldn't be processed. Check that it contains audio.")
    st.code(str(err))
    st.stop()

st.subheader("✂️ Trim Audio")
try:
    output_duration = get_duration(output)
    st.caption(
        f"Processed audio length: {int(output_duration // 60):02d}:"
        f"{output_duration % 60:05.2f}"
    )

    trim_col1, trim_col2 = st.columns(2)
    start_time = trim_col1.number_input(
        "Start time (seconds)",
        min_value=0.0,
        max_value=max(0.0, output_duration - 0.1),
        value=0.0,
        step=0.1,
        format="%.2f",
    )
    end_time = trim_col2.number_input(
        "End time (seconds)",
        min_value=0.1,
        max_value=max(0.1, output_duration),
        value=float(output_duration),
        step=0.1,
        format="%.2f",
    )

    if start_time >= end_time:
        st.warning("End time must be greater than start time.")
        st.stop()

    with st.spinner("Applying trim..."):
        final_output = trim_audio(output, start_time, end_time, fmt)

    st.caption("Preview of your final trimmed audio")
    st.audio(final_output, format=FORMATS[fmt][0])

    final_name = f"{clean_name(name)}.{fmt}"
    st.download_button(
        f"Download {final_name}",
        data=final_output,
        file_name=final_name,
        mime=FORMATS[fmt][0],
        type="primary",
    )
except RuntimeError as err:
    st.error("This audio couldn't be trimmed.")
    st.code(str(err))
