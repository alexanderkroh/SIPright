"""What a file is: its format (Siegfried if installed, else a small built-in check of the
file's first bytes and its extension) and the properties a digitization spec cares about:
resolution and colour for images, codec and sample rate for audio (and whether a WAV is a
Broadcast WAV), codec, size and frame rate for video.

Every tool here is optional except Python. Without Siegfried, formats are recognised by their
signatures; without FFmpeg's ffprobe, audio and video properties are left blank; Pillow reads
images.
"""

import json
import shutil
import struct
import subprocess
from pathlib import Path

# (signature at offset 0, or (offset, bytes)), format name, MIME type, kind
SIGNATURES = [
    (b"II*\x00", "TIFF", "image/tiff", "image"),
    (b"MM\x00*", "TIFF", "image/tiff", "image"),
    (b"\xff\xd8\xff", "JPEG", "image/jpeg", "image"),
    (b"\x89PNG\r\n\x1a\n", "PNG", "image/png", "image"),
    (b"%PDF-", "PDF", "application/pdf", "document"),
    (b"\x1a\x45\xdf\xa3", "Matroska", "video/x-matroska", "video"),
    (b"fLaC", "FLAC", "audio/flac", "audio"),
    (b"ID3", "MP3", "audio/mpeg", "audio"),
    (b"PK\x03\x04", "ZIP", "application/zip", "other"),
]
AV_EXTENSIONS = {
    "wav": "audio",
    "bwf": "audio",
    "aif": "audio",
    "aiff": "audio",
    "mp3": "audio",
    "flac": "audio",
    "m4a": "audio",
    "mov": "video",
    "mp4": "video",
    "m4v": "video",
    "avi": "video",
    "mkv": "video",
    "mxf": "video",
    "dv": "video",
    "mpg": "video",
}
IMAGE_EXTENSIONS = {"tif", "tiff", "jpg", "jpeg", "png", "jp2", "gif", "bmp"}


def sniff(path: Path) -> dict:
    """Format from the first bytes (and the extension where bytes don't settle it)."""
    try:
        with path.open("rb") as fh:
            head = fh.read(16)
    except OSError as exc:
        return {"error": str(exc)}
    ext = path.suffix.lower().lstrip(".")
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return {"format_name": "WAVE", "mime": "audio/wav", "kind": "audio", "basis": "signature"}
    if head[:4] == b"RIFF" and head[8:12] == b"AVI ":
        return {
            "format_name": "AVI",
            "mime": "video/x-msvideo",
            "kind": "video",
            "basis": "signature",
        }
    if head[:4] == b"FORM" and head[8:12] in (b"AIFF", b"AIFC"):
        return {"format_name": "AIFF", "mime": "audio/aiff", "kind": "audio", "basis": "signature"}
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand == b"qt  ":
            return {
                "format_name": "QuickTime",
                "mime": "video/quicktime",
                "kind": "video",
                "basis": "signature",
            }
        kind = "audio" if brand in (b"M4A ", b"M4B ") else "video"
        return {"format_name": "MPEG-4", "mime": f"{kind}/mp4", "kind": kind, "basis": "signature"}
    for sig, name, mime, kind in SIGNATURES:
        if head.startswith(sig):
            return {"format_name": name, "mime": mime, "kind": kind, "basis": "signature"}
    if ext == "mov" and any(atom in head for atom in (b"moov", b"mdat", b"wide", b"free")):
        return {
            "format_name": "QuickTime",
            "mime": "video/quicktime",
            "kind": "video",
            "basis": "signature",
        }
    kind = AV_EXTENSIONS.get(ext) or ("image" if ext in IMAGE_EXTENSIONS else "other")
    return {"format_name": "", "mime": "", "kind": kind, "basis": "extension only" if ext else ""}


def siegfried(root: Path) -> dict[str, dict]:
    """Siegfried's identification of every file under root, by absolute path, or {} without
    Siegfried. One run for the whole tree, which is much faster than a run per file."""
    sf = shutil.which("sf")
    if not sf:
        return {}
    done = subprocess.run(
        [sf, "-json", "-multi", "8", str(root)],
        capture_output=True,
        text=True,
        check=False,
        timeout=24 * 3600,
    )
    try:
        data = json.loads(done.stdout)
    except json.JSONDecodeError:
        return {}
    out = {}
    for f in data.get("files", []):
        match = next((m for m in f.get("matches", []) if m.get("ns") == "pronom"), {})
        out[str(Path(f["filename"]).resolve())] = {
            "format_id": "" if match.get("id") == "UNKNOWN" else match.get("id", ""),
            "format_name": match.get("format", ""),
            "format_version": match.get("version", ""),
            "mime": match.get("mime", ""),
            "basis": match.get("basis", ""),
            "warning": match.get("warning", ""),
        }
    return out


def image(path: Path) -> dict:
    """Width, height, resolution, colour space and profile, bit depth and compression, and how
    many images the file holds: a TIFF with more than one (a pyramid, or a thumbnail saved in
    it) is one some repositories can't ingest."""
    try:
        from PIL import Image
    except ImportError:
        return {}
    try:
        with Image.open(path) as im:
            info = im.info
            dpi = info.get("dpi") or (None, None)
            icc = info.get("icc_profile")
            profile = ""
            if icc:
                try:
                    from io import BytesIO

                    from PIL import ImageCms

                    profile = ImageCms.getProfileDescription(ImageCms.ImageCmsProfile(BytesIO(icc)))
                except Exception:
                    profile = "embedded (unreadable)"
            bits = {
                "1": 1,
                "L": 8,
                "P": 8,
                "RGB": 8,
                "RGBA": 8,
                "CMYK": 8,
                "I;16": 16,
                "I;16B": 16,
                "I": 32,
                "F": 32,
            }.get(im.mode, "")
            if im.format == "TIFF":
                bps = im.tag_v2.get(258)
                if bps:
                    bits = bps[0] if isinstance(bps, tuple) else bps
            images = getattr(im, "n_frames", 1) or 1
            if im.format == "TIFF" and 330 in im.tag_v2:  # SubIFDs: reduced-size copies
                sub = im.tag_v2[330]
                images += len(sub) if isinstance(sub, (tuple, list)) else 1
            return {
                "images_in_file": images,
                "width": im.width,
                "height": im.height,
                "dpi": round(float(dpi[0])) if dpi[0] else "",
                "color_mode": im.mode,
                "icc_profile": profile.strip(),
                "bit_depth": bits,
                "compression": str(
                    info.get("compression")
                    or ("none" if im.format == "TIFF" else im.format.lower())
                ),
            }
    except Exception as exc:
        return {"error": f"image unreadable: {exc}"[:200]}


def bwf(path: Path) -> bool:
    """Whether a WAV file has a Broadcast WAV 'bext' chunk (where its description, originator
    and coding history go)."""
    try:
        with path.open("rb") as fh:
            if fh.read(12)[8:12] != b"WAVE":
                return False
            while True:
                head = fh.read(8)
                if len(head) < 8:
                    return False
                cid, size = head[:4], struct.unpack("<I", head[4:])[0]
                if cid == b"bext":
                    return True
                if cid == b"data" and size > 50_000_000:
                    return False  # past the header; bext comes before the data in practice
                fh.seek(size + (size & 1), 1)
    except OSError:
        return False


def av(path: Path) -> dict:
    """Audio and video properties from ffprobe, or {} without it."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return {}
    done = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=600,
    )
    try:
        data = json.loads(done.stdout or "{}")
    except json.JSONDecodeError:
        return {"error": "ffprobe couldn't read it"}
    streams = data.get("streams", [])
    if not streams:
        return {"error": (done.stderr or "no streams").strip()[:200]}
    v = next(
        (
            s
            for s in streams
            if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")
        ),
        None,
    )
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fmt = data.get("format", {})
    out = {"duration": round(float(fmt.get("duration") or 0), 3) or ""}
    rate = (v or {}).get("bit_rate") or fmt.get("bit_rate")  # the video stream's, else overall
    if rate:
        out["bit_rate"] = int(rate)
    if v:
        rate = v.get("avg_frame_rate") or v.get("r_frame_rate") or ""
        try:
            num, den = (int(x) for x in rate.split("/"))
            fps = round(num / den, 3) if den else ""
        except ValueError:
            fps = ""
        out.update(
            {
                "video_codec": v.get("codec_name", ""),
                "width": v.get("width", ""),
                "height": v.get("height", ""),
                "frame_rate": fps,
                "pixel_format": v.get("pix_fmt", ""),
            }
        )
    if a:
        bits = a.get("bits_per_raw_sample") or a.get("bits_per_sample") or ""
        out.update(
            {
                "audio_codec": a.get("codec_name", ""),
                "sample_rate": a.get("sample_rate", ""),
                "channels": a.get("channels", ""),
                "bit_depth": bits or out.get("bit_depth", ""),
            }
        )
    return out
