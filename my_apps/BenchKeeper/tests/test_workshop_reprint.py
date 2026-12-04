"""Reprint (Requirement 13): ``POST /api/reprints``, ``/<id>/printed`` and ``/<id>/cancel``, and the Part_Pack download
that marks a Reprint as offered, called on ``WorkshopApp.handle`` without HTTP.

The shelf and the Print_Log are real files in a temporary BenchKeeper. The build worker is a fake runner, the design
loader a stand-in and the Slicer start a recording stand-in: no check and no slicer is started.
"""

from __future__ import annotations

import re
import shutil
from datetime import date
from pathlib import Path
from typing import Any

import pytest
import workshop_printlog
from conftest import WORKSHOP_DIR, make_workshop_layout
from test_workshop_pack_routes import (
    BASE,
    PRINTER,
    SECOND,
    fake_runner,
    make_passing,
    put,
)
from test_workshop_print_routes import slicer_roots
from workshop_app import WorkshopApp
from workshop_builds import BuildManager
from workshop_paths import WorkshopPaths
from workshop_printlog import REASONS, read_log
from workshop_reprint import (
    MAX_STOCK,
    ReprintRefused,
    default_quantity,
    max_quantity,
    parse_open,
)
from workshop_server import ApiRequest, ApiResponse

STL = b"solid x\nendsolid x\n"
MATERIAL = {
    "name": "PLA",
    "density": 1.24,
    "densitySource": "the person",
    "densityRead": "the person",
    "pricePerKg": 800,
    "fill": 0.5,
}
PART = {"name": "Pump seal", "machine": "Pump 3", "keep": 6, "inStock": 2, "costToBuy": 350, "safetyCritical": False}
FAILS = "FAILS: 1 findings\nmin_wall: the wall is thin (measured 0.5 mm, required at least 0.8 mm)\n"


class Rig:
    """A WorkshopApp over a temporary BenchKeeper with one passing spare part on its shelf."""

    def __init__(
        self,
        tmp_path: Path,
        *,
        part: dict[str, Any] | None = None,
        printer: dict[str, Any] | None = None,
        with_printer: bool = True,
    ) -> None:
        workshop = make_workshop_layout(tmp_path)
        for name in ("printers.json", "materials.json"):
            shutil.copy(WORKSHOP_DIR / "Assets" / name, workshop / "Assets" / name)
        self.root = tmp_path
        self.paths = WorkshopPaths.discover(tmp_path)
        self.started: list[list[str]] = []
        self.fail_shelf_write = False
        self.app = self.new_app()
        if with_printer:
            self.app.settings.save_item("printers", [printer or PRINTER])
        self.app.settings.save_item("materials", [MATERIAL])
        self.app.settings.save_item("machine", 10)
        self.pack = self.app.shelf.add(part or PART)
        make_passing(self.folder)
        self.app.watcher.look_once()

    def new_app(self) -> WorkshopApp:
        return WorkshopApp(
            self.paths,
            builds=BuildManager(runner=fake_runner),
            loader=lambda folder: None,
            clock_ns=lambda: BASE + 100 * SECOND,
            slicer_roots=slicer_roots(self.root),
            slicer_start=self.started.append,
            reprint_writer=self.shelf_writer,
        )

    def shelf_writer(self, path: Any, data: bytes) -> None:
        if self.fail_shelf_write:
            raise OSError("the shelf cannot be written")
        path.write_bytes(data)

    @property
    def folder(self) -> Path:
        return self.paths.parts / self.pack

    def body(self, **changes: Any) -> dict[str, Any]:
        body: dict[str, Any] = {
            "pack": self.pack,
            "quantity": 3,
            "reason": "restock",
            "printer": "p1",
            "material": "m1",
            "slicer": "prusaslicer",
        }
        body.update(changes)
        return body

    def post(self, *segments: str, body: dict[str, Any] | None = None, app: WorkshopApp | None = None) -> ApiResponse:
        request = ApiRequest("POST", ("api", "reprints", *segments), {}, body, None, None, None)  # type: ignore[arg-type]
        return (app or self.app).handle(request)

    def open(self, **changes: Any) -> ApiResponse:
        return self.post(body=self.body(**changes))

    def download(self, reprint_id: str, pack: str | None = None) -> ApiResponse:
        name = pack or self.pack
        request = ApiRequest(
            "GET", ("api", "packs", name, "part.stl"), {"reprint": [reprint_id]}, None, name, self.paths.parts / name, None  # type: ignore[arg-type]
        )
        return self.app.handle(request)

    def view(self) -> dict[str, Any]:
        request = ApiRequest("GET", ("api", "packs", self.pack), {}, None, self.pack, self.folder, None)  # type: ignore[arg-type]
        body: dict[str, Any] = self.app.handle(request).body
        return body

    def stock(self) -> int:
        entry = self.app.shelf.entry(self.pack)
        assert entry is not None
        return entry.in_stock

    def files(self) -> tuple[bytes, bytes | None]:
        log = self.paths.print_log.read_bytes() if self.paths.print_log.exists() else None
        return self.paths.shelf_file.read_bytes(), log


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return Rig(tmp_path)


def refused(response: ApiResponse, status: int, code: str) -> str:
    assert response.status == status, response.body
    assert not isinstance(response.body, bytes)
    assert response.body["error"]["code"] == code
    message: str = response.body["error"]["message"]
    return message


def opened(rig: Rig, **changes: Any) -> str:
    response = rig.open(**changes)
    assert response.status == 200, response.body
    reprint_id: str = response.body["id"]
    return reprint_id


# --- Open: a Slicer start or a download link ---------------------------------------------------------------------------


def test_open_starts_the_slicer_with_the_stl_and_records_nothing(rig: Rig) -> None:
    before = rig.files()
    response = rig.open()
    assert response.status == 200
    body = response.body
    assert re.fullmatch(r"[0-9a-f]{32}", body["id"])  # 128 bits
    assert body["offered"] is True and body["opening"] == "PrusaSlicer" and "download" not in body
    assert len(rig.started) == 1 and rig.started[0][1] == str((rig.folder / "part.stl").resolve())
    assert rig.files() == before and rig.stock() == 2


def test_open_without_a_slicer_answers_a_download_link_for_this_reprint(rig: Rig) -> None:
    body = rig.open(slicer=None).body
    assert body["offered"] is False and "opening" not in body
    assert body["download"] == f"/api/packs/{rig.pack}/part.stl?reprint={body['id']}"
    assert rig.started == [] and rig.files()[1] is None


def test_open_with_a_slicer_that_is_not_found_answers_the_message_and_the_link(rig: Rig, tmp_path: Path) -> None:
    rig.app._slicer_roots = slicer_roots(tmp_path / "empty", present=False)
    body = rig.open().body
    assert body["offered"] is False and "Download STL" in body["message"] and body["download"]
    assert rig.started == [] and rig.files()[1] is None


def test_a_failed_start_changes_nothing_and_printed_is_not_possible(rig: Rig) -> None:
    def failing(args: list[str]) -> None:
        raise OSError("boom")

    rig.app._slicer_start = failing
    before = rig.files()
    body = rig.open().body
    assert body["offered"] is False and body["download"]
    assert body["message"] == "PrusaSlicer could not be started. Use Download STL and open the file in your slicer."
    assert "boom" not in str(body)
    message = refused(rig.post(body["id"], "printed", body={}), 409, "not_offered")
    assert message == "Open the part in your slicer or download it first."
    assert rig.files() == before and rig.stock() == 2


def test_two_reprints_have_two_ids(rig: Rig) -> None:
    assert opened(rig) != opened(rig)


# --- The download marks the Reprint as offered ---------------------------------------------------------------------------


def test_printed_needs_the_download_and_then_records(rig: Rig) -> None:
    reprint_id = opened(rig, slicer=None)
    refused(rig.post(reprint_id, "printed", body={}), 409, "not_offered")
    served = rig.download(reprint_id)
    assert served.status == 200 and served.body == STL
    assert served.headers["Content-Disposition"] == f'attachment; filename="{rig.pack}.stl"'
    done = rig.post(reprint_id, "printed", body={})
    assert done.status == 200 and done.body == {"recorded": True, "inStock": 5}
    assert len(read_log(rig.paths.print_log)) == 1


def test_a_download_for_another_part_or_an_unknown_id_is_refused(rig: Rig) -> None:
    reprint_id = opened(rig, slicer=None)
    other = rig.app.shelf.add({**PART, "name": "Other"})
    make_passing(rig.paths.parts / other)
    rig.app.watcher.look_once()
    refused(rig.download(reprint_id, other), 409, "use_reprint")
    refused(rig.download("f" * 32), 409, "use_reprint")
    refused(rig.post(reprint_id, "printed", body={}), 409, "not_offered")  # still not offered


# --- Printed: one line and the quantity, every Reason --------------------------------------------------------------------------


@pytest.mark.parametrize("reason", REASONS)
def test_printed_appends_one_line_and_adds_the_quantity_for_every_reason(rig: Rig, reason: str) -> None:
    reprint_id = opened(rig, reason=reason, quantity=3)
    response = rig.post(reprint_id, "printed", body={})
    assert response.status == 200 and response.body == {"recorded": True, "inStock": 5}
    assert rig.stock() == 5
    lines = read_log(rig.paths.print_log)
    assert len(lines) == 1
    line = lines[0]
    # The fake build is 1.5 cm3: 0.93 g a piece at 12 g/h and 10 a hour; 3 pieces.
    assert line.values() == (
        date.today().isoformat(),
        rig.pack,
        "Pump seal",
        "3",
        reason,
        "Ender",
        "PLA",
        "2.79",
        "4.5570",
        "350.0000",
        "\u20b9",
    )
    raw = rig.paths.print_log.read_bytes()
    assert raw.startswith(workshop_printlog.HEADER_BYTES) and raw.count(b"\r\n") == 2
    # The pending Reprint is gone: a second Printed or a Cancel finds nothing and records nothing.
    refused(rig.post(reprint_id, "printed", body={}), 404, "no_such_reprint")
    refused(rig.post(reprint_id, "cancel", body={}), 404, "no_such_reprint")
    assert rig.stock() == 5 and len(read_log(rig.paths.print_log)) == 1


def test_two_reprints_add_up(rig: Rig) -> None:
    first, second = opened(rig, quantity=1), opened(rig, quantity=4, reason="broke")
    assert rig.post(first, "printed", body={}).body["inStock"] == 3
    assert rig.post(second, "printed", body={}).body["inStock"] == 7
    assert [line.quantity for line in read_log(rig.paths.print_log)] == ["1", "4"]


def test_a_part_with_no_cost_to_buy_or_price_leaves_those_fields_empty(tmp_path: Path) -> None:
    rig = Rig(tmp_path, part={**PART, "costToBuy": None})
    rig.app.settings.save_item("materials", [{**MATERIAL, "pricePerKg": None}])
    line = read_log_after_printed(rig)
    assert (line.grams, line.cost_to_print, line.cost_to_buy_each) == ("2.79", "", "")


def read_log_after_printed(rig: Rig) -> workshop_printlog.LogLine:
    reprint_id = opened(rig)
    assert rig.post(reprint_id, "printed", body={}).status == 200
    return read_log(rig.paths.print_log)[0]


# --- Cancel ---------------------------------------------------------------------------------------------------------------------


def test_cancel_changes_nothing(rig: Rig) -> None:
    reprint_id = opened(rig)
    before = rig.files()
    assert rig.post(reprint_id, "cancel", body={}).body == {"cancelled": True}
    assert rig.files() == before and rig.stock() == 2 and len(rig.app.reprints) == 0
    refused(rig.post(reprint_id, "printed", body={}), 404, "no_such_reprint")


def test_an_unknown_reprint_is_not_found(rig: Rig) -> None:
    for reprint_id in ("0" * 32, "abc", "F" * 32):
        refused(rig.post(reprint_id, "printed", body={}), 404, "no_such_reprint")
        refused(rig.post(reprint_id, "cancel", body={}), 404, "no_such_reprint")
    assert rig.files()[1] is None


# --- A failing write ------------------------------------------------------------------------------------------------------------


def test_a_failing_shelf_write_leaves_both_files_as_they_were_and_printed_can_be_retried(rig: Rig) -> None:
    reprint_id = opened(rig)
    before = rig.files()
    rig.fail_shelf_write = True
    message = refused(rig.post(reprint_id, "printed", body={}), 500, "write_failed")
    assert message == "The reprint was not recorded because the Parts shelf could not be saved. Try Printed again."
    assert rig.files() == before  # the log line was taken out again (a new log file is removed)
    assert len(rig.app.reprints) == 1  # still pending
    rig.fail_shelf_write = False
    assert rig.post(reprint_id, "printed", body={}).status == 200
    assert rig.stock() == 5 and len(read_log(rig.paths.print_log)) == 1


def test_a_failing_shelf_write_keeps_the_lines_that_were_already_in_the_log(rig: Rig) -> None:
    assert rig.post(opened(rig, quantity=1), "printed", body={}).status == 200
    reprint_id = opened(rig, quantity=2)
    before = rig.files()
    rig.fail_shelf_write = True
    refused(rig.post(reprint_id, "printed", body={}), 500, "write_failed")
    assert rig.files() == before


def test_a_failing_log_append_changes_neither_file(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    reprint_id = opened(rig)
    before = rig.files()

    def failing(path: Any, line: Any) -> int:
        raise OSError("the log cannot be written")

    monkeypatch.setattr(workshop_printlog, "append_line", failing)
    refused(rig.post(reprint_id, "printed", body={}), 500, "write_failed")
    assert rig.files() == before


def test_a_rollback_that_fails_says_so(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    reprint_id = opened(rig)
    rig.fail_shelf_write = True
    monkeypatch.setattr(workshop_printlog, "rollback", lambda path, size: False)
    message = refused(rig.post(reprint_id, "printed", body={}), 500, "rollback_failed")
    assert message.startswith("The print log may hold a line for a reprint that was not added to the stock.")
    assert rig.stock() == 2


@pytest.mark.parametrize("content", [b"date,part\r\n", b"\xff\xfe not a log\r\n"])
def test_an_unreadable_print_log_refuses_open_and_printed_and_is_not_touched(rig: Rig, content: bytes) -> None:
    reprint_id = opened(rig)  # the log was fine when the Reprint was opened
    rig.paths.print_log.write_bytes(content)
    before = rig.files()
    message = refused(rig.post(reprint_id, "printed", body={}), 409, "log_unreadable")
    assert "can't be read" in message and "print_log.csv" in message
    assert rig.files() == before and rig.stock() == 2
    refused(rig.open(), 409, "log_unreadable")
    assert rig.files() == before and len(rig.app.reprints) == 1


# --- 10,000 -------------------------------------------------------------------------------------------------------------------------


def test_a_reprint_that_would_pass_10000_is_refused_before_the_slicer_starts(tmp_path: Path) -> None:
    rig = Rig(tmp_path, part={**PART, "inStock": 9_999})
    before = rig.files()
    message = refused(rig.open(quantity=2), 409, "too_much_stock")
    assert message == "The shelf can hold at most 10,000 of a part; print fewer."
    assert rig.started == [] and len(rig.app.reprints) == 0 and rig.files() == before
    assert rig.open(quantity=1).status == 200  # exactly 10,000 is allowed
    assert rig.started


def test_stock_that_grew_since_open_is_refused_at_printed(tmp_path: Path) -> None:
    rig = Rig(tmp_path, part={**PART, "inStock": 9_990})
    reprint_id = opened(rig, quantity=5)
    rig.app.shelf.edit(rig.pack, {"inStock": 9_999})
    before = rig.files()
    refused(rig.post(reprint_id, "printed", body={}), 409, "too_much_stock")
    assert rig.files() == before and rig.stock() == 9_999


# --- The Print_Block is decided again --------------------------------------------------------------------------------------------


def test_printed_decides_the_print_block_again_from_disk(rig: Rig) -> None:
    reprint_id = opened(rig)
    rig.app.shelf.set_safety(rig.pack, True)
    before = rig.files()
    assert refused(rig.post(reprint_id, "printed", body={}), 409, "safety_critical") == "Use the official replacement part"
    assert rig.files() == before and rig.stock() == 2
    rig.app.shelf.set_safety(rig.pack, False, "pump SEAL")
    assert rig.post(reprint_id, "printed", body={}).status == 200


def test_printed_refuses_a_part_whose_check_no_longer_passes(rig: Rig) -> None:
    reprint_id = opened(rig)
    put(rig.folder / "report.txt", FAILS, BASE + 3 * SECOND)
    before = rig.files()
    refused(rig.post(reprint_id, "printed", body={}), 409, "not_ready")
    assert rig.files() == before


@pytest.mark.parametrize(
    ("setup", "code"),
    [("safety", "safety_critical"), ("failing", "not_ready"), ("no_entry", "not_on_shelf")],
)
def test_open_refuses_a_part_that_cannot_be_printed(rig: Rig, setup: str, code: str) -> None:
    if setup == "safety":
        rig.app.shelf.set_safety(rig.pack, True)
    elif setup == "failing":
        put(rig.folder / "report.txt", FAILS, BASE + 3 * SECOND)
        rig.app.watcher.look_once()
    else:
        rig.app.shelf.delete(rig.pack, True)  # the shelf reads, but this part is not on it (N1)
    before = rig.files()
    refused(rig.open(), 409, code)
    assert rig.started == [] and len(rig.app.reprints) == 0 and rig.files() == before


def test_an_unreadable_shelf_blocks_open(rig: Rig) -> None:
    rig.paths.shelf_file.write_bytes(b"{not json")
    refused(rig.open(), 409, "safety_critical")
    assert rig.started == [] and len(rig.app.reprints) == 0


def test_a_tool_pack_an_example_and_an_unknown_pack_are_not_reprinted(rig: Rig) -> None:
    (rig.paths.tools / "TL1_guide").mkdir()
    (rig.paths.example_parts / "PT9_example").mkdir()
    refused(rig.open(pack="TL1_guide"), 400, "not_a_part")
    assert "example" in refused(rig.open(pack="PT9_example"), 409, "example_read_only")
    refused(rig.open(pack="PT7_none"), 404, "no_such_pack")
    refused(rig.open(pack="../x"), 400, "bad_body")
    assert rig.started == [] and len(rig.app.reprints) == 0


def test_no_printer_means_no_reprint(tmp_path: Path) -> None:
    rig = Rig(tmp_path, with_printer=False)  # no printer was ever saved
    refused(rig.open(), 409, "no_printer")
    assert len(rig.app.reprints) == 0


@pytest.mark.parametrize(
    ("changes", "status", "code"),
    [
        ({"quantity": 0}, 400, "bad_quantity"),
        ({"quantity": 501}, 400, "bad_quantity"),
        ({"quantity": "3"}, 400, "bad_quantity"),
        ({"quantity": 2.0}, 400, "bad_quantity"),
        ({"quantity": True}, 400, "bad_quantity"),
        ({"reason": "because"}, 400, "bad_reason"),
        ({"reason": 4}, 400, "bad_reason"),
        ({"printer": "p9"}, 400, "bad_body"),
        ({"material": "m9"}, 400, "bad_body"),
        ({"printer": 1}, 400, "bad_body"),
        ({"slicer": 5}, 400, "bad_body"),
        ({"extra": 1}, 400, "bad_body"),
    ],
)
def test_a_bad_request_is_refused_and_nothing_is_kept(rig: Rig, changes: dict[str, Any], status: int, code: str) -> None:
    refused(rig.open(**changes), status, code)
    assert rig.started == [] and len(rig.app.reprints) == 0 and rig.files()[1] is None


def test_a_missing_key_or_body_is_refused(rig: Rig) -> None:
    body = rig.body()
    del body["reason"]
    refused(rig.post(body=body), 400, "bad_body")
    refused(rig.post(body=None), 400, "bad_body")
    assert rig.app.handle(ApiRequest("GET", ("api", "reprints"), {}, None, None, None, None)).status == 405  # type: ignore[arg-type]


# --- The server stops before Printed ----------------------------------------------------------------------------------------------


def test_a_pending_reprint_lost_when_the_server_stops_records_nothing(rig: Rig) -> None:
    reprint_id = opened(rig)
    before = rig.files()
    rig.app.close()
    restarted = rig.new_app()
    refused(rig.post(reprint_id, "printed", body={}, app=restarted), 404, "no_such_reprint")
    assert rig.files() == before and rig.stock() == 2 and rig.files()[1] is None
    assert len(restarted.reprints) == 0
    restarted.close()


# --- Formula-like and quote-leading values ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["=SUM(A1)", "+1", "-2", "@cmd", "'quoted", "''two", "plain, \"comma\""])
def test_formula_like_and_quote_leading_values_round_trip(tmp_path: Path, name: str) -> None:
    rig = Rig(tmp_path, part={**PART, "name": name}, printer={**PRINTER, "name": "=Ender"})
    rig.app.settings.save_item("materials", [{**MATERIAL, "name": "'PLA"}])
    line = read_log_after_printed(rig)
    assert (line.name, line.printer, line.material) == (name, "=Ender", "'PLA")
    raw = rig.paths.print_log.read_bytes().decode("utf-8").split("\r\n")[1]
    if name[0] in "=+-@'":
        assert '"\'' + name.replace('"', '""') + '"' in raw  # one ' added, the whole field quoted
    else:
        assert '"plain, ""comma"""' in raw  # quoted only because the csv rules need it
    assert "\"'=Ender\"" in raw and "\"''PLA\"" in raw


# --- The Reprint dialog's numbers ---------------------------------------------------------------------------------------------------


def test_the_part_view_carries_the_dialog_defaults(rig: Rig) -> None:
    assert rig.view()["reprint"] == {"defaultQuantity": 4, "maxQuantity": 500, "inStock": 2, "reasons": list(REASONS)}


@pytest.mark.parametrize(
    ("keep", "stock", "default", "largest"),
    [(6, 2, 4, 500), (2, 5, 1, 500), (5, 5, 1, 500), (10_000, 0, 500, 500), (3, 9_900, 1, 100), (3, 10_000, 1, 0)],
)
def test_the_default_and_largest_quantity(tmp_path: Path, keep: int, stock: int, default: int, largest: int) -> None:
    rig = Rig(tmp_path, part={**PART, "keep": keep, "inStock": stock})
    dialog = rig.view()["reprint"]
    assert (dialog["defaultQuantity"], dialog["maxQuantity"]) == (default, largest)


def test_a_tool_view_has_no_reprint_dialog(rig: Rig) -> None:
    make_passing(rig.paths.tools / "TL1_guide")
    rig.app.watcher.look_once()
    request = ApiRequest("GET", ("api", "packs", "TL1_guide"), {}, None, "TL1_guide", rig.paths.tools / "TL1_guide", None)  # type: ignore[arg-type]
    assert rig.app.handle(request).body["reprint"] is None


def test_the_quantity_rules() -> None:
    assert [default_quantity(6, 2), default_quantity(2, 5), default_quantity(0, 0)] == [4, 1, 1]
    assert [max_quantity(0), max_quantity(9_700), max_quantity(MAX_STOCK)] == [500, 300, 0]
    ok = parse_open({"pack": "PT1_a", "quantity": 500, "reason": "broke", "printer": "p1", "material": "m1"})
    assert ok.slicer is None and ok.quantity == 500
    with pytest.raises(ReprintRefused):
        parse_open({"pack": "PT1_a", "quantity": 501, "reason": "broke", "printer": "p1", "material": "m1"})

