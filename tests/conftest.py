"""A small, deliberately untidy batch to test against, made fresh for each test (and by
`python tests/conftest.py FOLDER`, to try the tools on). It's shaped like a MEAP batch folder.

delivery/
  meap1234_ph_0001.tif          good: 400 dpi, sRGB, uncompressed, 8-bit RGB
  Copy of meap1234_ph_0001.tif  a duplicate, with spaces and capitals in its name
  MEAP1234_ph_0004.TIF          capitals
  meap1234_ph_0005.tif          a pyramid TIFF (a second, smaller image inside)
  photo.jpg                     a JPEG where TIFFs belong
  .DS_Store                     clutter
  meap1234_bk_001_001.tif       a book with pages 1, 2 and 4: page 3 is missing
  meap1234_bk_001_002.tif         (and the sheet says 4 files)
  meap1234_bk_001_004.tif
  meap1234_bk_002/              a book in its own folder, numbered _1, _2 (no leading 0)
    meap1234_bk_002_1.tif
    meap1234_bk_002_2.tif
    meap1234_ph_0010.tif        a photo filed in the book's folder
  pages/                        a book in its own folder, but the folder isn't named for it
    meap1234_bk_003_001.tif
    meap1234_bk_003_002.tif
  Old Scans/
    meap1234_ph_0002.tif        300 dpi, no colour profile, in a folder with a space
  box1/folder2/
    meap1234_ph_0009.tif        two folders deep
  audio/
    meap1234_tasc_001_a.wav     Broadcast WAV (bext chunk), 96 kHz 24-bit PCM
    meap1234_tasc_001_b.wav     plain WAV, no bext, 48 kHz
  video/
    meap1234_reel_001.mov       uncompressed 10-bit 4:2:2 (v210), 48 kHz 24-bit sound
    meap1234_reel_001.mp4       its access copy: H.264 and AAC
    meap1234_reel_002.mov       FFV1 in a .mov (accepted only in .mkv), and no access copy
    meap1234_reel_003.mkv       FFV1 10-bit 4:2:2 in .mkv, silent
    meap1234_reel_003.mp4       its access copy
"""

import shutil
import struct
import subprocess
import zlib
from pathlib import Path

import pytest

DATA = Path(__file__).parent / "data"


def _wav(path: Path, bext: bool, rate: int) -> None:
    bits, channels, frames = 24, 1, 4800
    data = b"\x00" * (frames * channels * bits // 8)
    fmt = struct.pack("<HHIIHH", 1, channels, rate, rate * channels * bits // 8,
                      channels * bits // 8, bits)  # fmt: skip
    chunks = b"fmt " + struct.pack("<I", len(fmt)) + fmt
    if bext:
        body = b"Reel-to-reel transfer".ljust(256, b"\x00") + b"\x00" * (602 - 256)
        chunks += b"bext" + struct.pack("<I", len(body)) + body
    chunks += b"data" + struct.pack("<I", len(data)) + data
    path.write_bytes(b"RIFF" + struct.pack("<I", 4 + len(chunks)) + b"WAVE" + chunks)


def _video(path: Path, args: list[str], sound: list[str] | None = None) -> None:
    inputs = ["-f", "lavfi", "-i", "testsrc=size=96x48:rate=10"]
    if sound:
        inputs += ["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000"]
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", *inputs, "-t", "1", *args, *(sound or []), str(path)],
        check=True,
    )


@pytest.fixture(autouse=True)
def own_profiles(tmp_path, monkeypatch):
    """Profiles made in a test go in its own folder, never the real ~/backlog-kit."""
    where = tmp_path / "my-profiles"
    monkeypatch.setenv("BACKLOG_KIT_PROFILES", str(where))
    return where


@pytest.fixture
def delivery(tmp_path) -> Path:
    return make_delivery(tmp_path / "delivery")


def _tif(path: Path, dpi=400, profile=True, mode="RGB", extra=False) -> None:
    from PIL import Image, ImageCms

    path.parent.mkdir(parents=True, exist_ok=True)
    srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    c = zlib.crc32(path.name.encode())  # a colour of its own, so no two are duplicates
    im = Image.new(mode, (300, 200), (c & 255, (c >> 8) & 255, (c >> 16) & 255))
    kw = {"dpi": (dpi, dpi)}
    if profile:
        kw["icc_profile"] = srgb
    if extra:
        kw.update(save_all=True, append_images=[im.resize((75, 50))])
    im.save(path, **kw)


def make_delivery(root: Path) -> Path:
    from PIL import Image

    root.mkdir(parents=True)
    _tif(root / "meap1234_ph_0001.tif")
    shutil.copy(root / "meap1234_ph_0001.tif", root / "Copy of meap1234_ph_0001.tif")
    _tif(root / "MEAP1234_ph_0004.TIF")
    _tif(root / "meap1234_ph_0005.tif", extra=True)
    Image.new("RGB", (300, 200), (0, 0, 0)).save(root / "photo.jpg", dpi=(400, 400))
    (root / ".DS_Store").write_bytes(b"\x00\x00\x00\x01Bud1")
    for n in ("001", "002", "004"):
        _tif(root / f"meap1234_bk_001_{n}.tif")
    for n in ("1", "2"):
        _tif(root / f"meap1234_bk_002/meap1234_bk_002_{n}.tif")
    _tif(root / "meap1234_bk_002/meap1234_ph_0010.tif")
    for n in ("001", "002"):
        _tif(root / f"pages/meap1234_bk_003_{n}.tif")
    _tif(root / "Old Scans/meap1234_ph_0002.tif", dpi=300, profile=False)
    _tif(root / "box1/folder2/meap1234_ph_0009.tif")
    (root / "audio").mkdir()
    _wav(root / "audio/meap1234_tasc_001_a.wav", bext=True, rate=96000)
    _wav(root / "audio/meap1234_tasc_001_b.wav", bext=False, rate=48000)
    if shutil.which("ffmpeg"):
        (root / "video").mkdir()
        pcm = ["-c:a", "pcm_s24le"]
        _video(root / "video/meap1234_reel_001.mov", ["-c:v", "v210"], pcm)
        _video(root / "video/meap1234_reel_001.mp4", ["-c:v", "libx264", "-pix_fmt", "yuv420p"],
               ["-c:a", "aac"])  # fmt: skip
        _video(root / "video/meap1234_reel_002.mov", ["-c:v", "ffv1"])
        _video(root / "video/meap1234_reel_003.mkv",
               ["-c:v", "ffv1", "-level", "3", "-pix_fmt", "yuv422p10le"])  # fmt: skip
        _video(root / "video/meap1234_reel_003.mp4", ["-c:v", "libx264", "-pix_fmt", "yuv420p"])
    return root


# The MEAP template's layout: a row of section labels, then the headers (required ones marked
# with "*", one with a trailing space), then a row of "-" placeholders.
SECTIONS = ["IDENTIFIERS | NOT PUBLISHED", "", "", "ITEM OVERVIEW"]
HEADERS = [
    "* File Name", "* Number of files ", "Local identifier", "* Title", "Translated Title",
    "Name.author", "Name.role2", "Place of Origin", "* Date Created (human readable)",
    "* Standardized Date (YYYY-MM-DD)", "Date Range (YYYY-MM-DD/YYYY-MM-DD)", "* Language Code",
    "* Description | English", "* Extent", "* Resource Type", "* Genre", "* Subject.topic",
    "* Institution/Repository", "* Rights.copyrightStatus", "* Rights.publicationStatus",
    "* Rights.servicesContact",
]  # fmt: skip
ROWS = [
    ["meap1234_ph_0001.tif", "1", "PH-1", "Marché du samedi", "Saturday market",
     "Studio Lumière", "", "Dakar (Senegal)", "samedi 4 juillet 1964", "1964-07-04", "", "fre",
     "Stalls in the old town.", "1 print", "Still image", "photographs",
     "Markets | Street life", "Archive of the Coast", "copyrighted", "unpublished",
     "archive@example.org"],
    ["meap1234_bk_001", "4", "BK-1", "Livre de comptes", "Account book", "", "", "", "1950s",
     "", "1950/1959", "fre", "A ledger.", "4 pp.", "Text", "account books", "Commerce",
     "Archive of the Coast", "unknown", "unpublished", "archive@example.org"],
    ["meap1234_bk_002", "2", "BK-2", "Carnet", "Notebook", "", "", "", "1961", "1961", "",
     "fre", "A notebook.", "2 pp.", "Text", "notebooks", "Diaries", "Archive of the Coast",
     "unknown", "unpublished", "archive@example.org"],
    ["meap1234_bk_003", "2", "BK-3", "Lettre", "Letter", "", "", "", "1962", "1962", "",
     "fre", "A letter.", "2 pp.", "Text", "correspondence", "Letters", "Archive of the Coast",
     "unknown", "unpublished", "archive@example.org"],
    ["meap1234_tasc_001_a.wav", "1", "TASC-1A", "Entretien avec un peintre d'enseignes",
     "Interview with a sign painter, side A", "", "", "", "1971", "1971", "", "wol | fre",
     "An interview.", "1 audiocassette", "Sound recording-nonmusical", "oral histories",
     "Signs and signboards", "Archive of the Coast", "unknown", "unpublished",
     "archive@example.org"],
    ["meap1234_reel_001.mp4", "1", "REEL-1", "Fête du port", "Harbour festival", "", "", "",
     "1968", "1968", "", "zxx", "A festival.", "1 film reel", "Moving image", "amateur films",
     "Festivals", "Archive of the Coast", "unknown", "unpublished", "archive@example.org"],
    ["meap1234_ph_0099.tif", "1", "PH-99", "Never scanned", "", "", "", "", "1965", "1965",
     "", "zxx", "A photograph.", "1 print", "Still image", "photographs", "Harbours",
     "Archive of the Coast", "unknown", "unpublished", "archive@example.org"],
]  # fmt: skip


@pytest.fixture
def sheet(tmp_path) -> Path:
    return make_sheet(tmp_path / "metadata.csv")


def make_sheet(path: Path) -> Path:
    """Metadata, one row per object, laid out like the MEAP template: as CSV, or as an Excel
    workbook (with a Template tab and an Instructions tab) if the path ends .xlsx."""
    table = [SECTIONS, HEADERS, ["-", "-"], *ROWS]
    if path.suffix == ".xlsx":
        import openpyxl

        wb = openpyxl.Workbook()
        wb.active.title = "Instructions"
        wb.active.append(["Directions:"])
        ws = wb.create_sheet("Template")
        for r in table:
            ws.append([int(c) if c.isdigit() else c for c in r])
        wb.save(path)
        return path
    import csv

    with path.open("w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerows(table)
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
