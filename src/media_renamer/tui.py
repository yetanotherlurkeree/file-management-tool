import asyncio
import threading
from pathlib import Path

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    Checkbox,
    DataTable,
    Footer,
    Header,
    Input,
    Label,
    RichLog,
    SelectionList,
    Static,
    TabbedContent,
    TabPane,
)
from textual.widgets.selection_list import Selection

from .duplicates import (
    DuplicateGroup,
    DuplicateProgress,
    DuplicateScanCancelled,
    DuplicateScanResult,
    scan_duplicates,
)
from .models import RenamePlan
from .planner import apply_renames, create_rename_plan


def _format_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{int(value)} B" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


class ApplyConfirmation(ModalScreen[bool]):
    CSS = """
    ApplyConfirmation {
        align: center middle;
    }
    #confirmation-dialog {
        width: 72;
        height: auto;
        padding: 2;
        border: thick $warning;
        background: $surface;
    }
    #confirmation-buttons {
        height: auto;
        margin-top: 1;
    }
    #confirmation-buttons Button {
        margin-right: 2;
    }
    """

    def __init__(self, rename_count: int) -> None:
        super().__init__()
        self.rename_count = rename_count

    def compose(self) -> ComposeResult:
        with Vertical(id="confirmation-dialog"):
            yield Label(f"Rename {self.rename_count} files? Existing files will not be overwritten.")
            with Horizontal(id="confirmation-buttons"):
                yield Button("Cancel", id="cancel-apply", variant="primary")
                yield Button("Rename files", id="confirm-apply", variant="warning")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "confirm-apply":
            self.dismiss(True)
        elif event.button.id == "cancel-apply":
            self.dismiss(False)


class MediaRenamerApp(App[None]):
    TITLE = "Media File Organizer"
    SUB_TITLE = "Rename media or explore drive-wide duplicates"
    CSS = """
    #workspace {
        height: 1fr;
    }
    #setup {
        height: 1fr;
        padding: 1 2;
    }
    #root-controls {
        height: auto;
    }
    #root-input {
        width: 1fr;
    }
    #folder-list {
        height: 8;
        min-height: 5;
        margin: 1 0;
        border: round $primary;
    }
    #options {
        height: auto;
    }
    #options Checkbox {
        width: 1fr;
    }
    #event-input {
        margin: 1 0;
    }
    #media-buttons {
        height: auto;
        margin-top: 1;
    }
    #media-buttons Button {
        margin-right: 1;
    }
    #status {
        height: auto;
        max-height: 3;
        padding: 0 2;
        color: $text-muted;
    }
    #results {
        height: 1fr;
        padding: 1 2;
    }
    #preview-table {
        height: 1fr;
        min-height: 5;
    }
    #issues {
        height: 6;
        margin: 1 0;
        border: round $warning;
    }
    #apply-bar {
        height: auto;
    }
    #duplicates-view {
        height: 1fr;
        padding: 1 2;
    }
    #duplicate-actions {
        height: auto;
        min-height: 3;
    }
    #duplicate-summary {
        width: 1fr;
        height: auto;
        max-height: 3;
        padding: 1;
    }
    #duplicate-panels {
        height: 1fr;
        min-height: 8;
    }
    #duplicate-list-panel {
        width: 3fr;
        height: 1fr;
    }
    #duplicate-detail-panel {
        width: 2fr;
        height: 1fr;
        border-left: round $primary;
        padding-left: 1;
    }
    #duplicate-files,
    #duplicate-locations {
        height: 1fr;
    }
    #duplicate-issues {
        height: 4;
        margin-top: 1;
        border: round $warning;
    }
    """
    BINDINGS = [
        Binding("ctrl+q", "quit", "Quit"),
        Binding("ctrl+p", "preview", "Preview"),
    ]

    def __init__(self, initial_root: Path) -> None:
        super().__init__()
        self.initial_root = initial_root.expanduser().absolute()
        self.plan: RenamePlan | None = None
        self.plan_signature: tuple | None = None
        self.busy = False
        self.duplicate_result: DuplicateScanResult | None = None
        self.duplicate_rows: dict[str, tuple[DuplicateGroup, Path]] = {}
        self.selected_duplicate: Path | None = None
        self.duplicate_details: tuple[Path, ...] = ()
        self.scan_cancel: threading.Event | None = None

    def compose(self) -> ComposeResult:
        yield Header()
        with TabbedContent(initial="setup-tab", id="workspace"):
            with TabPane("1. Select folders", id="setup-tab"):
                with VerticalScroll(id="setup"):
                    yield Label("Parent folder (select this folder or any of its subfolders)")
                    with Horizontal(id="root-controls"):
                        yield Input(value=str(self.initial_root), id="root-input")
                        yield Button("Load folders", id="load-folders")
                    yield SelectionList(id="folder-list")
                    with Horizontal(id="options"):
                        yield Checkbox("Include subfolders", id="recursive")
                        yield Checkbox("Use file timestamp if camera date is missing", id="mtime-fallback", value=True)
                    yield Input(placeholder="Manual event for the whole batch (optional)", id="event-input")
                    with Horizontal(id="media-buttons"):
                        yield Button("Preview renames", id="preview", variant="primary")
                        yield Button("Find duplicates", id="find-duplicates", variant="success")
            with TabPane("2. Preview & apply", id="preview-tab"):
                with Vertical(id="results"):
                    yield DataTable(id="preview-table", cursor_type="row", zebra_stripes=True)
                    yield RichLog(id="issues", wrap=True)
                    with Horizontal(id="apply-bar"):
                        yield Button("Apply renames", id="apply", variant="warning", disabled=True)
            with TabPane("3. Duplicates", id="duplicates-tab"):
                with Vertical(id="duplicates-view"):
                    with Horizontal(id="duplicate-actions"):
                        yield Static(
                            "Select a drive or folders in tab 1, then choose Find duplicates.",
                            id="duplicate-summary",
                        )
                        yield Button("Cancel scan", id="cancel-scan", variant="error", disabled=True)
                    with Horizontal(id="duplicate-panels"):
                        with Vertical(id="duplicate-list-panel"):
                            yield DataTable(id="duplicate-files", cursor_type="row", zebra_stripes=True)
                        with Vertical(id="duplicate-detail-panel"):
                            yield RichLog(id="duplicate-locations", wrap=True)
                    yield RichLog(id="duplicate-issues", wrap=True)
        yield Static("Loading folders…", id="status")
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#preview-table", DataTable)
        table.add_columns("Folder", "Current name", "New name", "Captured", "Camera", "Event", "Part", "Date source")
        duplicate_table = self.query_one("#duplicate-files", DataTable)
        duplicate_table.add_columns("Group", "File", "Location", "Size each", "Copies")
        self._load_folders()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "load-folders":
            self._load_folders()
        elif event.button.id == "preview" and not self.busy:
            self.run_worker(self._preview(), group="preview")
        elif event.button.id == "apply" and not self.busy:
            self.run_worker(self._confirm_and_apply(), group="apply")
        elif event.button.id == "find-duplicates" and not self.busy:
            self.run_worker(self._scan_duplicates(), group="duplicates")
        elif event.button.id == "cancel-scan" and self.scan_cancel is not None:
            self.scan_cancel.set()
            self.query_one("#duplicate-summary", Static).update("Cancelling after the current file operation…")

    def action_preview(self) -> None:
        if not self.busy:
            self.run_worker(self._preview(), group="preview")

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "root-input":
            self.plan = None
            self.plan_signature = None
            self.query_one("#apply", Button).disabled = True
            self._clear_duplicate_results()
        else:
            self._mark_plan_stale()

    def on_checkbox_changed(self, event: Checkbox.Changed) -> None:
        self._mark_plan_stale()

    def on_selection_list_selected_changed(self, event: SelectionList.SelectedChanged) -> None:
        self._mark_plan_stale()
        if not self.busy:
            self._clear_duplicate_results()

    def _mark_plan_stale(self) -> None:
        if self.plan is not None and self.plan_signature != self._settings_signature():
            self.plan = None
            self.plan_signature = None
            self.query_one("#apply", Button).disabled = True
            self._set_status("Settings changed; create a new preview before applying")

    def _load_folders(self) -> None:
        root = Path(self.query_one("#root-input", Input).value).expanduser()
        folder_list = self.query_one("#folder-list", SelectionList)
        folder_list.clear_options()
        self.plan = None
        self.plan_signature = None
        self.query_one("#apply", Button).disabled = True
        self._clear_results()
        self._clear_duplicate_results()
        if not root.exists() or not root.is_dir():
            self._set_status(f"Not a valid folder: {root}")
            return
        root = root.resolve()
        self.query_one("#root-input", Input).value = str(root)
        try:
            children = sorted(
                (path for path in root.iterdir() if path.is_dir() and not path.is_symlink()),
                key=lambda path: path.name.casefold(),
            )
        except OSError as error:
            self._set_status(f"Could not list folder: {error}")
            return
        folder_list.add_options([Selection(f"[This folder] {root.name or root}", root)])
        folder_list.add_options(Selection(f"{path.name}/", path) for path in children)
        self._set_status(f"Found {len(children)} subfolders; select at least one folder")

    def _settings_signature(self) -> tuple:
        selected = tuple(sorted(str(path) for path in self.query_one("#folder-list", SelectionList).selected))
        return (
            self.query_one("#root-input", Input).value,
            selected,
            self.query_one("#recursive", Checkbox).value,
            self.query_one("#event-input", Input).value,
            self.query_one("#mtime-fallback", Checkbox).value,
        )

    async def _preview(self) -> None:
        selected = [Path(path) for path in self.query_one("#folder-list", SelectionList).selected]
        if not selected:
            self._set_status("Select at least one folder first")
            return
        self.plan = None
        self.plan_signature = None
        self.query_one("#apply", Button).disabled = True
        self._clear_results()
        signature = self._settings_signature()
        recursive = self.query_one("#recursive", Checkbox).value
        event_override = self.query_one("#event-input", Input).value
        allow_fallback = self.query_one("#mtime-fallback", Checkbox).value
        self._set_busy(True, "Reading media metadata and building preview…")
        try:
            plan = await asyncio.to_thread(
                create_rename_plan,
                selected,
                recursive,
                event_override,
                allow_fallback,
            )
        except Exception as error:
            self._set_status(f"Could not create preview: {error}")
            return
        finally:
            self._set_busy(False)
        if signature != self._settings_signature():
            self._set_status("Settings changed during the scan; create a new preview")
            return
        self.plan = plan
        self.plan_signature = signature
        self._show_plan(plan)

    def _show_plan(self, plan: RenamePlan) -> None:
        self._clear_results()
        table = self.query_one("#preview-table", DataTable)
        for entry in plan.entries:
            table.add_row(
                entry.source.parent.name,
                entry.source.name,
                entry.destination.name,
                entry.captured_at.strftime("%Y-%m-%d %H:%M"),
                entry.camera,
                entry.event,
                f"{entry.part:04d}",
                entry.date_source,
            )
        issues = self.query_one("#issues", RichLog)
        for issue in plan.issues:
            level = "ERROR" if issue.blocking else "WARNING"
            issues.write(f"[{level}] {issue.path}: {issue.message}")
        fallback_count = sum(entry.used_mtime_fallback for entry in plan.entries)
        blocking_count = len(plan.blocking_issues)
        warning_count = len(plan.issues) - blocking_count
        apply_button = self.query_one("#apply", Button)
        apply_button.disabled = not plan.can_apply
        self.query_one("#workspace", TabbedContent).active = "preview-tab"
        status = (
            f"Scanned {plan.scanned} media files: {len(plan.entries)} to rename, "
            f"{plan.unchanged} already correctly named, {fallback_count} using timestamp fallback, "
            f"{warning_count} warnings, {blocking_count} blocking conflicts"
        )
        if not plan.entries and not blocking_count:
            status += "; nothing to change"
        self._set_status(status)

    async def _confirm_and_apply(self) -> None:
        if self.plan is None or self.plan_signature != self._settings_signature():
            self._set_status("Create a current preview before applying")
            self.query_one("#apply", Button).disabled = True
            return
        if not self.plan.can_apply:
            self._set_status("Resolve all blocking conflicts before applying")
            return
        confirmed = await self.push_screen_wait(ApplyConfirmation(len(self.plan.entries)))
        if not confirmed:
            return
        if self.plan is None or self.plan_signature != self._settings_signature():
            self._set_status("Settings changed; create a new preview before applying")
            return
        plan = self.plan
        self._set_busy(True, "Renaming files…")
        try:
            completed = await asyncio.to_thread(apply_renames, plan)
        except Exception as error:
            self.plan = None
            self.plan_signature = None
            self._clear_results()
            self._set_status(str(error))
            return
        finally:
            self._set_busy(False)
        self.plan = None
        self.plan_signature = None
        self.query_one("#apply", Button).disabled = True
        self._clear_results()
        self._set_status(f"Successfully renamed {len(completed)} files")

    async def _scan_duplicates(self) -> None:
        selected = [Path(path) for path in self.query_one("#folder-list", SelectionList).selected]
        if not selected:
            self._set_status("Select a drive or at least one folder first")
            return
        self._clear_duplicate_results()
        cancel_event = threading.Event()
        self.scan_cancel = cancel_event
        self._set_busy(True, "Scanning selected folders for duplicates…")
        self.query_one("#workspace", TabbedContent).active = "duplicates-tab"
        cancel_button = self.query_one("#cancel-scan", Button)
        cancel_button.disabled = False

        def report(progress: DuplicateProgress) -> None:
            try:
                self.call_from_thread(self._update_duplicate_progress, progress)
            except RuntimeError:
                pass

        try:
            result = await asyncio.to_thread(scan_duplicates, selected, True, cancel_event, report)
        except DuplicateScanCancelled:
            message = "Duplicate scan cancelled"
            self.query_one("#duplicate-summary", Static).update(message)
            self._set_status(message)
        except Exception as error:
            message = f"Duplicate scan failed: {error}"
            self.query_one("#duplicate-summary", Static).update(message)
            self._set_status(message)
        else:
            self.duplicate_result = result
            self._show_duplicate_result(result)
        finally:
            self.scan_cancel = None
            self._set_busy(False)
            cancel_button.disabled = True

    def _update_duplicate_progress(self, progress: DuplicateProgress) -> None:
        if not self.busy or self.scan_cancel is None:
            return
        if progress.phase == "walking":
            message = f"Walking folders: {progress.scanned_files} files found…"
        elif progress.phase == "hashing":
            message = (
                f"Hashing same-size files: {progress.hashed_files}/{progress.candidate_files} "
                f"({progress.scanned_files} files scanned)…"
            )
        elif progress.phase == "comparing":
            message = "Confirming duplicate contents byte-for-byte…"
        else:
            message = "Finishing duplicate scan…"
        if progress.current_path is not None:
            message += f"\n{progress.current_path}"
        self.query_one("#duplicate-summary", Static).update(message)

    def _show_duplicate_result(self, result: DuplicateScanResult) -> None:
        table = self.query_one("#duplicate-files", DataTable)
        locations = self.query_one("#duplicate-locations", RichLog)
        issues = self.query_one("#duplicate-issues", RichLog)
        table.clear()
        locations.clear()
        issues.clear()
        self.duplicate_rows = {}
        self.selected_duplicate = None
        self.duplicate_details = ()

        for group_number, group in enumerate(result.groups, start=1):
            for file_number, path in enumerate(group.files, start=1):
                key = f"{group_number}:{file_number}"
                self.duplicate_rows[key] = (group, path)
                table.add_row(
                    str(group_number),
                    path.name,
                    str(path.parent),
                    _format_size(group.size),
                    str(len(group.files)),
                    key=key,
                )
        for issue in result.issues[:100]:
            issues.write(f"{issue.path}: {issue.message}")
        if len(result.issues) > 100:
            issues.write(f"… and {len(result.issues) - 100} more scan warnings")

        summary = (
            f"{result.scanned_files} files scanned | {len(result.groups)} duplicate groups | "
            f"{result.duplicate_file_count} duplicate files | "
            f"{_format_size(result.redundant_bytes)} in extra copies | "
            f"{len(result.issues)} scan warnings"
        )
        self.query_one("#duplicate-summary", Static).update(summary)
        self._set_status(summary)
        if self.duplicate_rows:
            table.move_cursor(row=0)
            self._show_duplicate_locations(next(iter(self.duplicate_rows)))
        else:
            locations.write("No exact duplicates found in the selected folders.")

    def _show_duplicate_locations(self, key: str) -> None:
        row = self.duplicate_rows.get(key)
        if row is None:
            return
        group, selected = row
        self.selected_duplicate = selected
        self.duplicate_details = group.files
        locations = self.query_one("#duplicate-locations", RichLog)
        locations.clear()
        locations.write(f"Selected file:\n{selected}")
        locations.write(f"Size each: {_format_size(group.size)} | Copies: {len(group.files)}")
        other_paths = [path for path in group.files if path != selected]
        if other_paths:
            locations.write("Other duplicate locations:")
            for path in other_paths:
                locations.write(str(path))
        else:
            locations.write("No other locations found.")

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if event.data_table.id == "duplicate-files":
            self._show_duplicate_locations(str(event.row_key.value))

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        if event.data_table.id == "duplicate-files":
            self._show_duplicate_locations(str(event.row_key.value))

    def _clear_duplicate_results(self) -> None:
        self.duplicate_result = None
        self.duplicate_rows = {}
        self.selected_duplicate = None
        self.duplicate_details = ()
        self.query_one("#duplicate-files", DataTable).clear()
        self.query_one("#duplicate-locations", RichLog).clear()
        self.query_one("#duplicate-issues", RichLog).clear()
        self.query_one("#duplicate-summary", Static).update(
            "Select a drive or folders in tab 1, then choose Find duplicates."
        )

    def _set_busy(self, busy: bool, message: str | None = None) -> None:
        self.busy = busy
        for selector in (
            "#load-folders",
            "#preview",
            "#find-duplicates",
            "#root-input",
            "#folder-list",
            "#recursive",
            "#mtime-fallback",
            "#event-input",
        ):
            self.query_one(selector).disabled = busy
        apply_button = self.query_one("#apply", Button)
        if not busy:
            self.query_one("#cancel-scan", Button).disabled = True
        if busy:
            apply_button.disabled = True
            if message:
                self._set_status(message)
        else:
            apply_button.disabled = not (
                self.plan
                and self.plan.can_apply
                and self.plan_signature == self._settings_signature()
            )

    def _clear_results(self) -> None:
        self.query_one("#preview-table", DataTable).clear()
        self.query_one("#issues", RichLog).clear()

    def _set_status(self, message: str) -> None:
        self.query_one("#status", Static).update(message)
