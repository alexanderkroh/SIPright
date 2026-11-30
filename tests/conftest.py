"""A small, deliberately untidy delivery to test against, made fresh for each test (and by
`python tests/conftest.py FOLDER`, to try the tools on).

delivery/
  batch1/
    MEAP001_0001.tif          good: 400 dpi, sRGB, uncompressed
    MEAP001_0002.tif          300 dpi, no colour profile
    Copy of MEAP001_0001.tif  a duplicate, with a space in its name
    photo.jpg                 a JPEG where TIFFs belong
    .DS_Store                 clutter
  audio/
    MEAP001_tape1.wav         Broadcast WAV (bext chunk), 24-bit PCM
    MEAP001_tape2.wav         plain WAV, no bext
  video/
    MEAP001_reel1.mkv         uncompressed (rawvideo) preservation file
    MEAP001_reel1.mp4         its access copy
    MEAP001_reel2.mov         FFV1 (lossless, but not uncompressed) and no access copy
"""

import shutil
import struct
import subprocess
from pathlib import Path

import pytest

DATA = Path(__file__).parent / "data"


def _wav(path: Path, bext: bool) -> None:
    rate, bits, channels, frames = 48000, 24, 1, 4800
    data = b"\x00" * (frames * channels * bits // 8)
    fmt = struct.pack("<HHIIHH", 1, channels, rate, rate * channels * bits // 8,
                      channels * bits // 8, bits)  # fmt: skip
    chunks = b"fmt " + struct.pack("<I", len(fmt)) + fmt
    if bext:
        body = b"Reel-to-reel transfer".ljust(256, b"\x00") + b"\x00" * (602 - 256)
        chunks += b"bext" + struct.pack("<I", len(body)) + body
    chunks += b"data" + struct.pack("<I", len(data)) + data
    path.write_bytes(b"RIFF" + struct.pack("<I", 4 + len(chunks)) + b"WAVE" + chunks)


def _video(path: Path, codec: list[str]) -> None:
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=64x48:rate=10",
         "-t", "1", *codec, str(path)],
        check=True,
    )  # fmt: skip


@pytest.fixture
def delivery(tmp_path) -> Path:
    return make_delivery(tmp_path / "delivery")


def make_delivery(root: Path) -> Path:
    from PIL import Image, ImageCms

    (root / "batch1").mkdir(parents=True)
    (root / "audio").mkdir()
    (root / "video").mkdir()
    srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    Image.new("RGB", (300, 200), (200, 120, 40)).save(
        root / "batch1/MEAP001_0001.tif", dpi=(400, 400), icc_profile=srgb
    )
    Image.new("RGB", (300, 200), (20, 120, 200)).save(root / "batch1/MEAP001_0002.tif",
                                                      dpi=(300, 300))  # fmt: skip
    shutil.copy(root / "batch1/MEAP001_0001.tif", root / "batch1/Copy of MEAP001_0001.tif")
    Image.new("RGB", (300, 200), (0, 0, 0)).save(root / "batch1/photo.jpg", dpi=(400, 400))
    (root / "batch1/.DS_Store").write_bytes(b"\x00\x00\x00\x01Bud1")
    _wav(root / "audio/MEAP001_tape1.wav", bext=True)
    _wav(root / "audio/MEAP001_tape2.wav", bext=False)
    if shutil.which("ffmpeg"):
        _video(root / "video/MEAP001_reel1.mkv", ["-c:v", "rawvideo", "-pix_fmt", "uyvy422"])
        _video(root / "video/MEAP001_reel1.mp4", ["-c:v", "mpeg4"])
        _video(root / "video/MEAP001_reel2.mov", ["-c:v", "ffv1"])
    return root


@pytest.fixture
def sheet(tmp_path) -> Path:
    return make_sheet(tmp_path / "metadata.csv")


def make_sheet(path: Path) -> Path:
    """Metadata, one row per object, in the style of a library's digitization template."""
    path.write_text(
        "Item ARK,Local identifier,Title,Name.creator,Date.creation,Type.typeOfResource,"
        "Language,Subject topic,Rights.copyrightStatus,File Name\n"
        "ark:/13030/m5x00001,MEAP001_0001,Market day in the old town,Studio Lumière,1964,"
        "still image,French,Markets|Street life,copyrighted,MEAP001_0001.tif\n"
        "ark:/13030/m5x00002,MEAP001_tape1,Interview with a sign painter,,1971,sound recording,"
        "Wolof,Signs and signboards,unknown,MEAP001_tape1.wav\n"
        ",MEAP001_reel1,Harbour festival,,1968,moving image,,,,"
        "MEAP001_reel1.mkv|MEAP001_reel1.mp4\n"
        ",MEAP001_0003,A page that was never scanned,,1965,still image,,,,MEAP001_0003.tif\n",
        encoding="utf-8",
    )
    return path


@pytest.fixture
def needs_ffmpeg():
    if not shutil.which("ffmpeg"):
        pytest.skip("needs FFmpeg")


if __name__ == "__main__":  # python tests/conftest.py FOLDER: make a sample to try the tools on
    import sys

    target = Path(sys.argv[1] if len(sys.argv) > 1 else "sample")
    make_delivery(target / "delivery")
    make_sheet(target / "metadata.csv")
    print(f"made {target}/delivery and {target}/metadata.csv")
