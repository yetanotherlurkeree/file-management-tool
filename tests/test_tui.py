from pathlib import Path

import pytest
from PIL import Image
from textual.widgets import Button, DataTable, SelectionList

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
            if destination.exists():
                break

        assert destination.exists()
        assert not source.exists()
        assert app.plan is None
        assert app.query_one("#apply", Button).disabled
