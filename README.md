# Media Perceptual Finder

Media Perceptual Finder is a cross-platform Python desktop app for finding original or highest-quality image and video assets across folders, drives, and archives.

It indexes media into SQLite, computes perceptual hashes for image matching, supports drag-and-drop image search in the GUI, and includes CLI workflows for indexing, image search, keyword search exports, and original-finder recommendations.

## Features

- Custom scan roots for folders, drives, individual files, and archives.
- Images: png, jpg, jpeg, webp, avif, gif, bmp, tiff, tga.
- Videos: mp4, mov, mkv, webm, avi, wmv, flv, mpg, mpeg, m4v.
- Archives: zip natively; tar/gz/bz2/xz where Python tar support applies; 7z/rar and other formats through a configured 7-Zip executable.
- Image hashes: aHash, dHash, pHash through Pillow and ImageHash.
- Crop/resize image matching through OpenCV feature matching when enabled.
- Video hashes: ffprobe metadata plus ffmpeg representative frame extraction.
- SQLite index with unchanged-file skipping by path, size, modified time, and archive entry metadata.
- SHA-256 content checksums let the index recognize identical files at new paths and reuse existing perceptual hashes.
- Multi-threaded indexing uses detected CPU count by default and can be capped in Settings or with `--set-workers`.
- Recycle Bin and Trash paths are ignored by default, including `$Recycle.Bin`, `RECYCLER`, `RECYCLED`, `.Trash`, `.Trashes`, and `Trash` path components.
- Full file coverage is enabled by default; Settings can opt out of videos, archives, common cache/dev folders, small images, and hashing very large images.
- Long indexing runs can commit periodically so completed work is retained if a scan is stopped later.
- Crop/resize searches use cheap candidate ordering before OpenCV matching and can optionally cap expensive comparisons for faster results.
- Original-finder scoring using similarity, pixel count, file size, source-like extensions, filename penalties, and archive backup bonuses.
- Copy/extract actions preserve source files and write logs.

## Setup

Python 3.11 or newer is required.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev,video,archives]"
```

macOS/Linux:

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev,video,archives]'
```

Install external tools for best coverage:

- Windows: install 7-Zip and ffmpeg, or set paths in Media Perceptual Finder settings.
- macOS: `brew install p7zip ffmpeg`.
- Linux: install `p7zip-full` or equivalent and `ffmpeg` from your distro package manager.

Media Perceptual Finder auto-detects common paths for `7z`, `ffmpeg`, and `ffprobe`. You can override them in the Settings tab or with the CLI.

## Run The App

```bash
media-perceptual-finder-gui
```

From a source checkout, you can also run the root-level launcher:

```bash
python media-perceptual-finder-gui.py
```

On Windows:

```powershell
.\media-perceptual-finder-gui.bat
```

The GUI has tabs for Index, Search by Image, Keyword Search, Original Finder, and Settings.

The Index tab has Start Indexing and Stop Indexing controls. Stopping is cooperative: the current file or archive entry finishes, then the scan exits cleanly and commits completed index work.

## CLI

```bash
media-perceptual-finder config --add-root /path/to/assets
media-perceptual-finder index
media-perceptual-finder search-image path/to/query.png --limit 25 --csv results.csv
media-perceptual-finder search-image path/to/query.png --match-mode combined --limit 25 --csv results.csv
media-perceptual-finder find-originals path/to/current/screenshots --match-mode combined --csv originals.csv
media-perceptual-finder export-results keyword-results.csv --keyword screenshot
```

`--match-mode hash` is the default and fastest mode for resized or recompressed whole-image matches.
Use `--match-mode features` or `--match-mode crop` for crop/resize matching against normal indexed image files.
Use `--match-mode combined` to return the stronger of whole-image hash matching and crop/resize feature matching.

From a source checkout, the root-level CLI launcher also works:

```bash
python media-perceptual-finder.py config --show
```

Show current configuration:

```bash
media-perceptual-finder config --show
```

Set external tool paths:

```bash
media-perceptual-finder config --set-seven-zip "C:\Program Files\7-Zip\7z.exe" --set-ffmpeg C:\ffmpeg\bin\ffmpeg.exe --set-ffprobe C:\ffmpeg\bin\ffprobe.exe
```

Set indexing worker threads:

```bash
media-perceptual-finder config --set-workers 0
```

`0` uses the detected CPU count. Use a positive number to cap indexing threads manually.

## SQLite Schema

The local database defaults to the repo-local ignored `__cache/` directory:

- `__cache/media-perceptual-finder.sqlite3`

The default config file, export folder, archive extraction scratch space, and video frame scratch space also live under `__cache/`. Set `MEDIA_PERCEPTUAL_FINDER_HOME` to override this storage root, or use `--set-db` / the GUI Settings tab to choose a database path.

`media` table:

| Column | Meaning |
| --- | --- |
| `id` | Primary key. |
| `media_type` | `image` or `video`. |
| `path` | File path, or virtual `archive!entry` path. |
| `archive_path` | Archive file path for archive entries. |
| `archive_entry_path` | Entry path inside the archive. |
| `size` | File or archive entry byte size. |
| `modified_time` | Source file or archive modified timestamp. |
| `extension` | Lowercase media extension. |
| `width`, `height` | Pixel dimensions when available. |
| `duration` | Video duration when available. |
| `ahash`, `dhash`, `phash` | Perceptual image hashes. |
| `content_sha256` | SHA-256 checksum used to recognize already-indexed identical content at new paths. |
| `indexed_at` | Last index timestamp. |

Indexes are created for path lookup, archive lookup, media type filtering, and hash columns.

## Packaging

PyInstaller is the simplest starting point for desktop packages:

```bash
python -m pip install pyinstaller
pyinstaller --name media-perceptual-finder --windowed --collect-all PySide6 --collect-all PIL --collect-all imagehash media_perceptual_finder/gui/app.py
```

Build separately on each target OS:

- Windows: run PyInstaller on Windows to produce `.exe`.
- macOS: run PyInstaller on macOS to produce `.app`; codesign/notarize for distribution.
- Linux: run PyInstaller on Linux, or package the project into AppImage/Flatpak after building.

Bundle or document external `7z`, `ffmpeg`, and `ffprobe` paths according to your distribution model. Media Perceptual Finder can also use user-configured system installs.

## Safety

Media Perceptual Finder never deletes or alters indexed originals. Archive entries are extracted only into temporary folders for hashing, previewing, copying, or explicit extraction, then cleaned up. Large archive entries are skipped by default using `max_archive_entry_mb` in the config.

## Logs

Each CLI or GUI launch creates a timestamped log file in the root-level `__log/` directory, such as `__log/media-perceptual-finder-20260619-104500-gui.log`. Set `MEDIA_PERCEPTUAL_FINDER_LOG_DIR` to override the log directory.
