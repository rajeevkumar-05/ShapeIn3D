"""``GET /api/printlog``: the Print log view's lines, newest first (design.md "Print log").

The app is called without HTTP; one test goes through a real server on 127.0.0.1. Everything is offline.
"""

from __future__ import annotations

import datetime
import http.client
import json
import shutil
import threading
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import workshop_dashboard as dash
from conftest import WORKSHOP_DIR, make_workshop_layout
from workshop_app import WorkshopApp
from workshop_paths import WorkshopPaths
from workshop_printlog import (
    HEADER_BYTES,
    MSG_UNREADABLE,
    LogLine,
    encode_line,
    make_line,
)
from workshop_server import TOKEN_HEADER, ApiRequest, create_server

TODAY = datetime.date(2025, 6, 15)
SERVER = SimpleNamespace(instance="instance-1", system="windows")


def line(number: int = 1, *, name: str = "Seal", day: datetime.date = TODAY) -> LogLine:
    return make_line(
        day=day,
        part="PT1_seal",
        name=name,
        quantity=number,
        reason="restock",
        printer="Ender",
        material="PLA",
        grams=20,
        cost_to_print=4,
        cost_to_buy_each=10,
        currency="$",
    )


def write_log(app: WorkshopApp, lines: list[LogLine]) -> None:
    app.paths.print_log.write_bytes(HEADER_BYTES + b"".join(encode_line(item) for item in lines))


def ask(app: WorkshopApp, method: str = "GET") -> Any:
    return app.handle(ApiRequest(method, ("api", "printlog"), {}, None, None, None, SERVER))  # type: ignore[arg-type]


@pytest.fixture
def app(tmp_path: Path) -> Iterator[WorkshopApp]:
    workshop = make_workshop_layout(tmp_path)
    for name in ("printers.json", "materials.json"):
        shutil.copy(WORKSHOP_DIR / "Assets" / name, workshop / "Assets" / name)
    made = WorkshopApp(WorkshopPaths.discover(tmp_path), loader=lambda folder: None, today=lambda: TODAY)
    yield made
    made.close()


def test_a_missing_log_is_an_empty_readable_list(app: WorkshopApp) -> None:
    response = ask(app)
    assert response.status == 200
    assert response.body == {"readable": True, "message": None, "total": 0, "shown": 0, "note": None, "lines": []}
    assert not app.paths.print_log.exists()


def test_the_lines_come_newest_first_with_every_field_the_view_shows(app: WorkshopApp) -> None:
    write_log(app, [line(1, name="First"), line(2, name="Second"), line(3, name="Third")])
    body = ask(app).body
    assert body["readable"] is True and (body["total"], body["shown"], body["note"]) == (3, 3, None)
    assert [item["name"] for item in body["lines"]] == ["Third", "Second", "First"]
    newest = body["lines"][0]
    assert newest["date"] == "2025-06-15" and newest["part"] == "PT1_seal" and newest["quantity"] == 3
    assert newest["reason"] == "restock" and newest["printer"] == "Ender" and newest["material"] == "PLA"
    assert newest["grams"] == "20.00" and newest["costToPrint"] == "4.0000" and newest["costToBuyEach"] == "10.0000"
    assert newest["currency"] == "$" and newest["costText"]


def test_a_value_the_writer_guarded_is_read_back_as_written(app: WorkshopApp) -> None:
    write_log(app, [line(1, name="=SUM(A1)")])
    assert ask(app).body["lines"][0]["name"] == "=SUM(A1)"


def test_a_log_of_1000_lines_has_no_note_and_one_more_line_cuts_the_oldest_with_a_note(app: WorkshopApp) -> None:
    assert dash.PRINT_LOG_LIMIT == 1000
    lines = [line(number) for number in range(1, 1001)]
    write_log(app, lines)
    body = ask(app).body
    assert (body["total"], body["shown"], body["note"]) == (1000, 1000, None)
    write_log(app, [line(1001, name="Oldest"), *lines])
    body = ask(app).body
    assert (body["total"], body["shown"]) == (1001, 1000)
    assert body["note"] == "Showing the newest 1000 of 1001 lines."
    assert body["lines"][0]["quantity"] == 1000 and body["lines"][-1]["quantity"] == 1
    assert "Oldest" not in {item["name"] for item in body["lines"]}


@pytest.mark.parametrize(
    "content",
    [
        b"date,part\r\n1,2\r\n",
        HEADER_BYTES + b"2025-13-45,PT1_seal,Seal,1,restock,E,P,,,,$\r\n",
        HEADER_BYTES + b"2025-06-15,PT1_seal,Seal,0,restock,E,P,,,,$\r\n",
        HEADER_BYTES + b"2025-06-15,PT1_seal,Seal,1,wear,E,P,,,,$\r\n",
        HEADER_BYTES + b"\xff\xfe\r\n",
    ],
)
def test_an_unreadable_log_gives_its_message_and_no_lines_and_is_left_as_it_was(app: WorkshopApp, content: bytes) -> None:
    app.paths.print_log.write_bytes(content)
    response = ask(app)
    assert response.status == 200
    assert response.body == {
        "readable": False,
        "message": MSG_UNREADABLE,
        "total": 0,
        "shown": 0,
        "note": None,
        "lines": [],
    }
    assert app.paths.print_log.read_bytes() == content


def test_a_log_that_is_a_folder_is_unreadable(app: WorkshopApp) -> None:
    app.paths.print_log.mkdir()
    body = ask(app).body
    assert body["readable"] is False and body["message"] == MSG_UNREADABLE and body["lines"] == []


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE"])
def test_the_route_answers_get_only(app: WorkshopApp, method: str) -> None:
    response = ask(app, method)
    assert response.status == 405 and response.body["error"]["code"] == "method_not_allowed"


def test_a_longer_path_is_not_a_page(app: WorkshopApp) -> None:
    response = app.handle(ApiRequest("GET", ("api", "printlog", "x"), {}, None, None, None, SERVER))  # type: ignore[arg-type]
    assert response.status == 404 and response.body["error"]["code"] == "no_such_page"


def test_the_route_goes_through_a_real_server_and_refuses_a_change_method(app: WorkshopApp) -> None:
    write_log(app, [line(1), line(2)])
    server = create_server(app, app.paths, port=0, page_path=WORKSHOP_DIR / "workshop.html")
    thread = threading.Thread(target=lambda: server.serve_forever(0.01), daemon=True)
    thread.start()
    headers = {"Host": f"127.0.0.1:{server.port}", "Origin": f"http://127.0.0.1:{server.port}", TOKEN_HEADER: server.token}

    def ask_server(method: str) -> tuple[int, bytes]:
        connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=10)
        connection.request(method, "/api/printlog", body=b"{}" if method == "POST" else None, headers={**headers, "Content-Type": "application/json"})
        response = connection.getresponse()
        data = response.read()
        connection.close()
        return response.status, data

    try:
        status, data = ask_server("GET")
        assert status == 200 and [item["quantity"] for item in json.loads(data)["lines"]] == [2, 1]
        status, data = ask_server("POST")
        assert status == 405 and json.loads(data)["error"]["code"] == "method_not_allowed"
        assert ask_server("DELETE")[0] == 405
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)
