"""Makes sure a video plays in a normal browser: H.264 + AAC in an MP4 with the index at the front (faststart)."""
import json
import os
import subprocess

WEB_AUDIO = {"aac", "mp3"}


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", path],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def plan(info):
    """'copy' = just re-wrap (fast), 'transcode' = re-encode, 'reject' = no video stream."""
    v = next((s for s in info.get("streams", []) if s.get("codec_type") == "video" and s.get("disposition", {}).get("attached_pic") != 1), None)
    if not v:
        return "reject"
    a = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), None)
    ok_video = v.get("codec_name") == "h264" and v.get("pix_fmt") in ("yuv420p", "yuvj420p")
    ok_audio = a is None or a.get("codec_name") in WEB_AUDIO
    return "copy" if ok_video and ok_audio else "transcode"


def prepare(src, out_dir, mode="auto", timeout=5 * 3600):
    if mode == "never":
        return src
    p = plan(probe(src))
    if p == "reject":
        raise ValueError("file has no video stream")
    out = os.path.join(out_dir, os.path.splitext(os.path.basename(src))[0] + ".web.mp4")
    base = ["ffmpeg", "-y", "-loglevel", "error", "-i", src, "-map", "0:v:0", "-map", "0:a:0?"]
    if p == "copy":
        cmd = base + ["-c", "copy", "-movflags", "+faststart", out]
    else:
        cmd = base + ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", "-vf", "scale='min(1280,iw)':-2",
                      "-c:a", "aac", "-b:a", "128k", "-ac", "2", "-movflags", "+faststart", out]
    subprocess.run(cmd, check=True, timeout=timeout)
    return out


def quality_label(path):
    """720p / 1080p ... from the real picture size (wide cinema crops are measured by width)."""
    try:
        v = next(s for s in probe(path)["streams"] if s.get("codec_type") == "video")
    except Exception:
        return ""
    eff = max(v.get("height") or 0, (v.get("width") or 0) * 9 / 16)
    for std in (2160, 1440, 1080, 720, 576, 480, 360, 240):
        if eff >= std * 0.95:
            return f"{std}p"
    return ""
