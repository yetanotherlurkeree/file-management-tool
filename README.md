# Camera Media Renamer

A local-first Python TUI for bulk renaming photos and videos with camera metadata. Every change is previewed and confirmed before any file is moved.

## Name format

```text
<YYYYMMDD_HHMM>-<camera_type>-<EVENT>-<part>.<extension>
```

Example:

```text
20240314_1530-Canon_EOS_R6-Summer_Trip-0001.jpg
20240314_1532-Apple_iPhone_15_Pro-Summer_Trip-0002.mov
```

- **Date and time:** camera metadata is preferred. ExifTool is used when available; Pillow handles image EXIF data and ffprobe handles video tags as fallbacks. Timezone-aware values are converted to local time, while camera-local EXIF times are retained.
- **Camera:** the camera make and model, separated from other name components with underscores. Missing camera metadata produces `UNKNOWN_CAMERA`.
- **Event:** the immediate parent folder name. With recursive scanning, each parent folder is a separate event. A manual event overrides folder names and treats the whole batch as one numbering sequence.
- **Part:** a four-digit sequence ordered by capture time and then original filename. It restarts for each event folder, or for the whole batch when a manual event is supplied.
- **Extension:** preserved and normalized to lowercase.

Spaces and unsafe filename characters in camera and event values are replaced with underscores.

## Install

Python 3.10 or newer is required.

```bash
python -m pip install .
```

For isolated installation, `pipx install .` also works. ExifTool is strongly recommended for HEIC, RAW, and video files because it supports the widest range of camera metadata. FFmpeg/ffprobe is an optional video metadata fallback. Both programs must be on `PATH`; the application itself only requires Python, Pillow, and Textual.

On Ubuntu/Debian, the optional metadata tools can be installed with:

```bash
sudo apt install libimage-exiftool-perl ffmpeg
```

On macOS with Homebrew:

```bash
brew install exiftool ffmpeg
```

## Use

```bash
media-renamer /path/to/media-parent
```

If no path is supplied, the current directory is used.

1. Edit the parent folder if needed and choose **Load folders**.
2. Select **[This folder]** or one or more subfolders. Use Space to toggle a selection.
3. Optionally enable **Include subfolders**, enter a manual event, or disable file-timestamp fallback.
4. Choose **Preview renames** or press `Ctrl+P`. Check the old name, new name, capture date, camera, event, part, and date source.
5. Resolve any blocking conflicts, then choose **Apply renames** and confirm. Press `Ctrl+Q` to quit.

The file-timestamp fallback is enabled by default so files without camera dates can still be organized. The preview marks these files as `File modification time (fallback)`; disable the fallback to exclude them instead.

The preview also warns about exact duplicate files. Files are grouped by size, hashed with SHA-256, and compared byte-for-byte before a duplicate is reported. Duplicate warnings do not block renaming, and the tool never deletes files automatically.

Common photo formats (JPEG, PNG, TIFF, HEIC/HEIF, DNG, CR2/CR3, NEF, ARW, ORF, RW2, and others) and video formats (MP4, MOV, M4V, AVI, MKV, MPEG, 3GP, MTS, and M2TS) are recognized. Metadata support for a particular camera or container depends on the installed reader.

## Safety behavior

- Nothing is renamed or deleted during scanning or preview.
- Existing destinations are never intentionally overwritten; conflicts block the whole apply operation.
- Changing any selection or option invalidates the current preview.
- Apply requires a separate confirmation.
- If an apply operation fails partway through, completed renames are rolled back where possible and any rollback errors are reported.

Back up irreplaceable media before using any bulk-renaming tool.

## Development

```bash
python -m pip install -e '.[dev]'
pytest
```

The metadata reader and rename planner are independent of the TUI and can be tested without a terminal. The test suite also exercises the Textual workflow headlessly.
