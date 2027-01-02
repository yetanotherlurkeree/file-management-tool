# Media File Organizer

A local-first Python TUI for finding duplicates across a drive and bulk renaming photos and videos with camera metadata. Scanning is read-only, and every rename is previewed and confirmed before any file is moved.

## Duplicate finder

The duplicate finder scans **all regular files**, not only photos and videos. It groups files by size, hashes same-size candidates with SHA-256, and compares matching hashes byte-for-byte before reporting a duplicate group.

The results table lists every file in every duplicate group. Highlight a file or press Enter on it to see:

- The selected file's full path.
- The file size and number of copies.
- The full path of every other duplicate location.

The summary includes the number of scanned files, duplicate groups, duplicate files, scan warnings, and the space occupied by extra copies. Unreadable paths are reported as warnings without stopping the rest of the scan.

Symlinked files and directories are skipped, and the scanner does not cross into other mounted filesystems beneath the selected folder. Nested folder selections are deduplicated. Large drives can take time to hash; live progress and a **Cancel scan** button are provided.

## Media name format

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

For isolated installation, `pipx install .` also works. ExifTool is strongly recommended for HEIC, RAW, and video renaming because it supports the widest range of camera metadata. FFmpeg/ffprobe is an optional video metadata fallback. Neither program is needed for duplicate finding. Both must be on `PATH` when used; the application itself only requires Python, Pillow, and Textual.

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

If no path is supplied, the current directory is used. Press `Ctrl+Q` to quit.

### Find duplicates on a mounted drive

1. Enter the mounted drive's path, such as `/mnt/usb` or `D:\`, and choose **Load folders**.
2. Select **[This folder]**, or select one or more subfolders. Use Space to toggle a selection.
3. Choose **Find duplicates**. This scan is always recursive and includes every regular file type; the renamer's **Include subfolders** checkbox does not limit it.
4. Open **3. Duplicates** to review all duplicate files. Select any row to see its other matching locations in the details pane.
5. Use **Cancel scan** if a large scan needs to be stopped. No files are changed or deleted.

### Rename photos and videos

1. Select the folders containing the media.
2. Optionally enable **Include subfolders**, enter a manual event, or disable file-timestamp fallback.
3. Choose **Preview renames** or press `Ctrl+P`. Check the old name, new name, capture date, camera, event, part, and date source.
4. Resolve any blocking conflicts, then choose **Apply renames** and confirm.

The file-timestamp fallback is enabled by default so files without camera dates can still be organized. The preview marks these files as `File modification time (fallback)`; disable the fallback to exclude them instead. The rename preview also warns about exact duplicates within the media being renamed.

Common photo formats (JPEG, PNG, TIFF, HEIC/HEIF, DNG, CR2/CR3, NEF, ARW, ORF, RW2, and others) and video formats (MP4, MOV, M4V, AVI, MKV, MPEG, 3GP, MTS, and M2TS) are recognized for renaming. Metadata support for a particular camera or container depends on the installed reader.

## Safety behavior

- Duplicate scans are read-only; nothing is renamed or deleted.
- Nothing is renamed during media scanning or preview.
- Existing rename destinations are never intentionally overwritten; conflicts block the whole apply operation.
- Changing any rename selection or option invalidates the current rename preview.
- Apply requires a separate confirmation.
- If an apply operation fails partway through, completed renames are rolled back where possible and any rollback errors are reported.

Back up irreplaceable data before using any bulk file-management tool.

## Development

```bash
python -m pip install -e '.[dev]'
pytest
```

The duplicate scanner, metadata reader, and rename planner are independent of the TUI and can be tested without a terminal. The test suite also exercises the renaming and duplicate-location Textual workflows headlessly.
