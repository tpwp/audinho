import os
import re
import shutil
import subprocess
import tempfile

import imageio_ffmpeg
import streamlit as st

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


def clean_name(name):
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", name).strip(" .")
    return name or "edited_audio"


st.set_page_config(page_title="Audinho", page_icon="🎧")
st.title("🎧 Audinho")
st.caption("Change your audio's speed and volume")

file = st.file_uploader(
    "Upload audio",
    type=["mp3", "wav", "m4a", "aac", "ogg", "opus", "flac", "wma",
          "aiff", "amr", "webm", "mp4"],
)

if file is None:
    st.info("Upload a file to start.")
    st.stop()

speed = st.slider("Speed", 0.25, 10.0, 1.0, 0.05, format="%.2fx")
volume = st.slider("Volume", 0, 1000, 100, 5, format="%d%%")

col1, col2 = st.columns([3, 1])
default_name = os.path.splitext(file.name)[0] + "_edited"
name = col1.text_input("File name", default_name, key=f"name_{file.file_id}")
fmt = col2.selectbox("Format", list(FORMATS))

try:
    with st.spinner("Processing..."):
        output = process(file.getvalue(), speed, volume, fmt)
except RuntimeError as err:
    st.error("This file couldn't be processed. Check that it contains audio.")
    st.code(str(err))
    st.stop()

st.audio(output, format=FORMATS[fmt][0])

final_name = f"{clean_name(name)}.{fmt}"
st.download_button(
    f"Download {final_name}",
    data=output,
    file_name=final_name,
    mime=FORMATS[fmt][0],
    type="primary",
)
