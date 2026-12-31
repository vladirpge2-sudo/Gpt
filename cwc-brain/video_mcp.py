"""Bounded video execution for the existing authenticated CWC MCP endpoint."""
import os
from pathlib import Path
import re
import secrets
import shutil
import ssl
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

MAX_INPUT = 20 * 1024 * 1024
MAX_OUTPUT = 12 * 1024 * 1024
DOWNLOAD_TTL = 900
MAX_RESULTS = 8
RENDER_SLOT = threading.BoundedSemaphore(1)
OUTPUTS = tempfile.TemporaryDirectory(prefix="cwc-video-")
OUTPUT_LOCK = threading.Lock()
OUTPUT_PATH = "/v1/video/download"
FORMATS = {"mp4": "mov", "mov": "mov", "jpg": "image2", "jpeg": "image2",
           "png": "image2", "webp": "image2", "wav": "wav", "mp3": "mp3",
           "m4a": "mov"}
SIZES = {"9:16": (720, 1280), "16:9": (1280, 720), "1:1": (720, 720)}
TRUSTED_MEDIA_HOST = re.compile(
    r"(?:[a-z0-9-]+\.)+oaiusercontent\.com|"
    r"oais(?:dmntpr|dsorpr)[a-z0-9-]*\.blob\.core\.windows\.net|"
    r"oaisdmntpr[a-z0-9-]*\.s3\.[a-z0-9-]+\.amazonaws\.com"
)


class VideoError(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise VideoError("redirect_not_allowed")


HTTP = urllib.request.build_opener(
    urllib.request.ProxyHandler({}),
    urllib.request.HTTPSHandler(context=ssl.create_default_context()),
    NoRedirect(),
)


def ffmpeg():
    if binary := shutil.which("ffmpeg"):
        return binary
    try:
        from imageio_ffmpeg import get_ffmpeg_exe

        return get_ffmpeg_exe()
    except (ImportError, RuntimeError):
        return None


def tools():
    return [
        {"name": "video_capabilities", "description": "Check free video rendering on CWC.",
         "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
         "annotations": {"readOnlyHint": True, "openWorldHint": False}},
        {"name": "render_video",
         "description": "Render and return a real MP4 using existing media, with optional replacement narration. "
                        "Use sample=true to render a diagnostic with no personal media. "
                        "CPU editing only. Use authorized temporary file download URLs and never send credentials. "
                        "No paid calls. Download promptly.",
         "inputSchema": {"type": "object", "properties": {
             "sample": {"type": "boolean", "default": False},
             "source_url": {"type": "string", "maxLength": 6000},
             "source_format": {"type": "string", "enum": ["mp4", "mov", "jpg", "jpeg", "png", "webp"]},
             "narration_url": {"type": "string", "maxLength": 6000},
             "narration_format": {"type": "string", "enum": ["wav", "mp3", "m4a"]},
             "authorized_media": {"type": "boolean", "default": False},
             "start": {"type": "number", "minimum": 0, "maximum": 3600, "default": 0},
             "duration": {"type": "number", "minimum": 1, "maximum": 30, "default": 10},
             "aspect_ratio": {"type": "string", "enum": list(SIZES), "default": "9:16"}},
             "additionalProperties": False},
         "annotations": {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": True}},
    ]


def capabilities():
    return {"cpu_editing": bool(ffmpeg()), "gpu_avatar": False, "voice_clone": False,
            "delivery": "temporary_mp4", "max_seconds": 30, "paid_calls": 0}


def read_media(url, path):
    if not isinstance(url, str) or len(url) > 6000 or any(ord(char) < 33 for char in url):
        raise VideoError("invalid_media_url")
    try:
        parsed = urllib.parse.urlsplit(url)
        if (parsed.scheme != "https" or parsed.username or parsed.password or parsed.fragment
                or parsed.port not in (None, 443)
                or not TRUSTED_MEDIA_HOST.fullmatch(parsed.hostname or "")):
            raise VideoError("media_host_not_allowed")
    except ValueError:
        raise VideoError("invalid_media_url") from None
    deadline = time.monotonic() + 8
    try:
        with HTTP.open(url, timeout=5) as response, path.open("xb") as target:
            written = 0
            while chunk := response.read1(65536):
                written += len(chunk)
                if written > MAX_INPUT:
                    raise VideoError("media_too_large")
                if time.monotonic() > deadline:
                    raise VideoError("media_download_timed_out")
                target.write(chunk)
            if not written:
                raise VideoError("empty_media")
    except (OSError, urllib.error.URLError, ValueError):
        raise VideoError("media_download_failed") from None


def number(value, minimum, maximum):
    if type(value) not in (int, float) or not minimum <= value <= maximum:
        raise VideoError("invalid_timing")
    return str(value)


def inputs(args, work):
    start = number(args.get("start", 0), 0, 3600)
    duration = number(args.get("duration", 10), 1, 30)
    if args.get("sample") is True:
        if "source_url" in args or "narration_url" in args:
            raise VideoError("sample_requires_no_media")
        return ["-f", "lavfi", "-i", "testsrc2=size=320x240:rate=24:duration=2",
                "-f", "lavfi", "-i", "anullsrc=channel_layout=mono:sample_rate=48000",
                "-map", "0:v:0", "-map", "1:a:0"], "2", True
    if args.get("authorized_media") is not True:
        raise VideoError("media_authorization_required")
    fmt = args.get("source_format")
    audio = args.get("narration_format")
    if fmt not in ("mp4", "mov", "jpg", "jpeg", "png", "webp"):
        raise VideoError("unsupported_source_format")
    if "narration_url" in args and audio not in ("wav", "mp3", "m4a"):
        raise VideoError("unsupported_narration_format")
    if audio and "narration_url" not in args:
        raise VideoError("narration_url_required")
    source = work / ("source." + fmt)
    read_media(args.get("source_url"), source)
    image = FORMATS[fmt] == "image2"
    command = ["-protocol_whitelist", "file,pipe", "-threads", "1", "-max_pixels", "9216000"]
    if image:
        command += ["-loop", "1", "-framerate", "24"]
    else:
        command += ["-ss", start]
    command += ["-f", FORMATS[fmt], "-i", str(source)]
    if audio:
        narration = work / ("narration." + audio)
        read_media(args["narration_url"], narration)
        command += ["-protocol_whitelist", "file,pipe", "-threads", "1", "-f",
                    FORMATS[audio], "-i", str(narration)]
    command += ["-map", "0:v:0", "-map", "1:a:0" if audio else "0:a:0?"]
    return command, duration, bool(audio)


def execute(args, path):
    width, height = SIZES[args.get("aspect_ratio", "9:16")]
    executable = ffmpeg()
    if not executable:
        raise VideoError("ffmpeg_unavailable")
    with tempfile.TemporaryDirectory(prefix="cwc-video-input-") as directory:
        media, duration, with_narration = inputs(args, Path(directory))
        framing = (f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
                   f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=24")
        cmd = [executable, "-nostdin", "-v", "error", "-xerror", "-max_alloc", "100663296",
               "-filter_threads", "1", *media, "-t", duration, "-vf", framing,
               "-threads", "2", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "25",
               "-maxrate", "1600k", "-bufsize", "3200k", "-pix_fmt", "yuv420p",
               "-c:a", "aac", "-b:a", "128k"]
        if with_narration:
            cmd += ["-shortest"]
        cmd += ["-movflags", "+faststart", "-f", "mp4", str(path)]
        try:
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                           check=True, timeout=40)
            subprocess.run([executable, "-nostdin", "-v", "error", "-xerror",
                            "-threads", "1", "-i", str(path), "-f", "null", "-"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True, timeout=12)
        except (subprocess.SubprocessError, OSError):
            raise VideoError("video_render_failed") from None
    if not 1024 <= path.stat().st_size <= MAX_OUTPUT:
        raise VideoError("unexpected_output_size")
    return width, height


def clean_results():
    old = sorted(Path(OUTPUTS.name).glob("*.mp4"), key=lambda p: p.stat().st_mtime)
    for index, path in enumerate(old):
        if index < len(old) - MAX_RESULTS or time.time() - path.stat().st_mtime > DOWNLOAD_TTL:
            path.unlink(missing_ok=True)


def call(name, args, base_url, seal):
    if name == "video_capabilities":
        return capabilities()
    if not isinstance(args, dict) or set(args) - set(tools()[1]["inputSchema"]["properties"]):
        return {"error": "invalid_video_arguments"}
    if args.get("aspect_ratio", "9:16") not in SIZES:
        return {"error": "invalid_aspect_ratio"}
    if not RENDER_SLOT.acquire(blocking=False):
        return {"error": "video_worker_busy"}
    job = secrets.token_hex(16)
    staged = Path(OUTPUTS.name, job + ".partial")
    try:
        width, height = execute(args, staged)
        ticket = seal({"kind": "video_download", "job": job, "exp": int(time.time()) + DOWNLOAD_TTL})
        with OUTPUT_LOCK:
            final = staged.with_suffix(".mp4")
            staged.replace(final)
            clean_results()
        return {"status": "rendered", "type": "sample" if args.get("sample") is True else "edit",
                "url": f"{base_url}{OUTPUT_PATH}?{urllib.parse.urlencode({'ticket': ticket})}",
                "expires_in_seconds": DOWNLOAD_TTL, "width": width, "height": height,
                "paid_calls": 0}
    except VideoError as exc:
        return {"error": str(exc)}
    except (ValueError, OSError, TypeError):
        return {"error": "invalid_video_request"}
    finally:
        staged.unlink(missing_ok=True)
        RENDER_SLOT.release()


def serve_download(handler, query, unseal):
    try:
        values = urllib.parse.parse_qs(query, max_num_fields=4)
    except ValueError:
        return handler.send_json(404, {"error": "video_not_found"})
    data = unseal(values.get("ticket", [""])[0], "video_download")
    job = data.get("job", "") if data else ""
    if not re.fullmatch("[a-f0-9]{32}", job):
        return handler.send_json(404, {"error": "video_not_found"})
    try:
        with OUTPUT_LOCK:
            clean_results()
            video = Path(OUTPUTS.name, job + ".mp4").open("rb")
    except FileNotFoundError:
        return handler.send_json(404, {"error": "video_not_found"})
    with video:
        handler.send_response(200)
        handler.send_header("Content-Type", "video/mp4")
        handler.send_header("Content-Disposition", 'attachment; filename="cwc-video.mp4"')
        handler.send_header("Cache-Control", "private, no-store")
        handler.send_header("Referrer-Policy", "no-referrer")
        handler.send_header("Content-Length", str(os.fstat(video.fileno()).st_size))
        handler.end_headers()
        shutil.copyfileobj(video, handler.wfile)
