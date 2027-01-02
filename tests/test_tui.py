from pathlib import Path

import pytest
from PIL import Image
from textual.widgets import Button, DataTable, RichLog, SelectionList

from media_renamer.tui import ApplyConfirmation, MediaRenamerApp


@pytest.mark.asyncio
async def test_tui_preview_cancel_and_confirmed_apply(tmp_path: Path) -> None:
    event_folder = tmp_path / "Trip"
    event_folder.mkdir()
    source = event_folder / "photo.jpg"
    image = Image.new("RGB", (2, 2), "green")
    exif = Image.Exif()
    exif[271] = "Canon"
    exif[272] = "Canon EOS R6"
    exif[36867] = "2024:03:14 15:30:45"
    image.save(source, exif=exif)
    destination = event_folder / "20240314_1530-Canon_EOS_R6-Trip-0001.jpg"
    app = MediaRenamerApp(tmp_path)

    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        folder_list = app.query_one("#folder-list", SelectionList)
        folder_list.select(event_folder)
        await pilot.pause()
        app.query_one("#preview", Button).press()
        for _ in range(40):
            await pilot.pause(0.025)
            if app.plan is not None:
                break

        assert app.plan is not None
        assert app.plan.can_apply
        assert app.query_one("#preview-table", DataTable).row_count == 1
        assert app.query_one("#preview-table", DataTable).region.height >= 3
        assert not app.query_one("#apply", Button).disabled

        app.query_one("#apply", Button).press()
        await pilot.pause()
        assert isinstance(app.screen, ApplyConfirmation)
        app.screen.query_one("#cancel-apply", Button).press()
        await pilot.pause()
        assert source.exists()
        assert not destination.exists()

        app.query_one("#apply", Button).press()
        await pilot.pause()
        assert isinstance(app.screen, ApplyConfirmation)
        app.screen.query_one("#confirm-apply", Button).press()
        for _ in range(40):
            await pilot.pause(0.025)
            if destination.exists() and app.plan is None:
                break

        assert destination.exists()
        assert not source.exists()
        assert app.plan is None
        assert app.query_one("#apply", Button).disabled


@pytest.mark.asyncio
async def test_tui_duplicate_scan_lists_files_and_other_locations(tmp_path: Path) -> None:
    first = tmp_path / "first.jpg"
    second = tmp_path / "nested" / "second.bin"
    second.parent.mkdir()
    first.write_bytes(b"identical")
    second.write_bytes(b"identical")
    (tmp_path / "unique.txt").write_bytes(b"unique")
    app = MediaRenamerApp(tmp_path)

    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        folder_list = app.query_one("#folder-list", SelectionList)
        folder_list.select(tmp_path)
        await pilot.pause()
        app.query_one("#find-duplicates", Button).press()
        for _ in range(80):
            await pilot.pause(0.025)
            if app.duplicate_result is not None and not app.busy:
                break

        assert app.duplicate_result is not None
        assert len(app.duplicate_result.groups) == 1
        table = app.query_one("#duplicate-files", DataTable)
        assert table.row_count == 2
        assert table.region.height >= 3
        assert app.selected_duplicate in {first, second}
        assert set(app.duplicate_details) == {first, second}
        first_selection = app.selected_duplicate
        assert first_selection is not None
        first_other = second if first_selection == first else first
        locations = app.query_one("#duplicate-locations", RichLog)
        assert locations.region.height >= 3
        for _ in range(20):
            await pilot.pause(0.025)
            rendered = "".join(strip.text for strip in locations.lines)
            if str(first_other) in rendered:
                break
        assert str(first_other) in rendered

        table.move_cursor(row=1)
        await pilot.pause()

        assert app.selected_duplicate in {first, second}
        assert app.selected_duplicate != first_selection
        assert set(app.duplicate_details) == {first, second}
        second_other = first if app.selected_duplicate == second else second
        for _ in range(20):
            await pilot.pause(0.025)
            rendered = "".join(strip.text for strip in locations.lines)
            if str(second_other) in rendered:
                break
        assert str(second_other) in rendered
        assert not app.busy
        assert app.query_one("#cancel-scan", Button).disabled
