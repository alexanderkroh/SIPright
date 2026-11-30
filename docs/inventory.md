# inventory

**What it does.** Lists every file under a folder in `inventory.csv`, one row per file. Nothing
is changed.

```sh
backlog-kit inventory FOLDER -o inventory.csv [--md5] [--previous old-inventory.csv] [--no-hash]
```

**Columns.**

| Column | What it holds |
| --- | --- |
| `path` | The path inside the folder |
| `size`, `modified` | Size in bytes, and the date modified (UTC) |
| `sha256`, `md5` | Checksums (MD5 only with `--md5`) |
| `kind` | image, audio, video, document or other |
| `format_id`, `format_name`, `format_version`, `mime` | The format: a PRONOM id from Siegfried, or the name recognised from the file's first bytes |
| `basis`, `warning` | How the format was recognised, and Siegfried's warnings |
| Image columns | `width`, `height`, `dpi`, `color_mode`, `icc_profile`, `bit_depth`, `compression`, and `images_in_file` (more than 1 is a pyramid TIFF, or one with a thumbnail saved in it) |
| Audio and video columns | `duration`, `bit_rate` (bits a second: the video stream's, or the whole file's), `video_codec`, `frame_rate`, `pixel_format`, `audio_codec`, `sample_rate`, `channels`, `bit_depth` (of the sound), and `bwf` (whether a WAV has a Broadcast WAV `bext` chunk) |
| `error` | Anything that couldn't be read |

**Things to know.**
- Checksumming reads every byte, so a large share takes hours. With `--previous`, a file whose
  size and date match the earlier inventory keeps its checksums without being read again.
  Keep each inventory, dated, as the record of what was there.
- `--no-hash` skips checksums for a quick look at what's there.
- Without Siegfried, formats are recognised from file signatures, which covers the formats
  digitization produces. Siegfried is still better for born-digital material.
- Links aren't followed, so a link to elsewhere doesn't pull a second share into the inventory.
- The inventory file itself is skipped if it's written inside the folder.
