import json
import threading
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from openpyxl import load_workbook
from PIL import Image

import annotate


class FakeOllama(BaseHTTPRequestHandler):
    requests_seen: list[dict] = []
    done_reason = "stop"

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeOllama.requests_seen.append(payload)
        fields = {name: None for name in payload["format"]["required"]}
        fields["cpf"] = "012.345.678-90"
        fields["nome"] = "=1+1"
        fields["numero_registro"] = "00123456789"
        content = json.dumps({name: fields[name] for name in payload["format"]["required"]})
        body = json.dumps({"message": {"content": content}, "done_reason": FakeOllama.done_reason}).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        return


@pytest.fixture
def config(tmp_path):
    FakeOllama.requests_seen = []
    FakeOllama.done_reason = "stop"
    server = HTTPServer(("127.0.0.1", 0), FakeOllama)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    for name in ("CNH-FRONT/a.jpg", "CNH-FRONT/a.png", "CNH-FRONT/b.jpg", "RG-BACK/a.jpg", "OUTRA/a.jpg"):
        path = tmp_path / "images" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (3000, 2000)).save(path)
    base = annotate.load_config(Path(__file__).with_name("annotation.yaml"))
    yield replace(
        base,
        host=f"http://127.0.0.1:{server.server_port}",
        images_dir=tmp_path / "images",
        output_dir=tmp_path / "out",
        max_images=0,
    )
    server.shutdown()


def review_rows(config):
    sheet = load_workbook(annotate.run_directory(config) / "revisao.xlsx")["revisao"]
    return list(sheet.iter_rows(min_row=2, values_only=True))


def test_annotates_each_image_once_and_resumes(config):
    assert annotate.run(config) == 0
    assert len(FakeOllama.requests_seen) == 4
    annotate.run(config)
    assert len(FakeOllama.requests_seen) == 4


def test_review_keeps_leading_zeros_and_does_not_create_formulas(config):
    annotate.run(config)
    values = {row[2]: row[3] for row in review_rows(config) if row[0] == "CNH-FRONT/a.jpg"}
    assert values["numero_registro"] == "00123456789"
    sheet = load_workbook(annotate.run_directory(config) / "revisao.xlsx")["revisao"]
    assert all(cell.data_type != "f" for row in sheet.iter_rows() for cell in row)


def test_second_run_preserves_manual_review(config):
    annotate.run(replace(config, max_images=1))
    path = annotate.run_directory(config) / "revisao.xlsx"
    workbook = load_workbook(path)
    workbook["revisao"]["E2"] = "ok"
    workbook.save(path)
    annotate.run(config)
    rows = review_rows(config)
    assert rows[0][4] == "ok"
    assert len({(row[0], row[2]) for row in rows}) == len(rows) == 9 * 3 + 7


def test_truncated_answer_is_a_failure_and_is_not_saved(config):
    FakeOllama.done_reason = "length"
    assert annotate.run(config) == 4
    assert not (annotate.run_directory(config) / "json").exists()


def test_limit_spreads_images_across_classes(config):
    images = annotate.select_images(annotate.find_images(config), 2)
    assert {image.document_class for image in images} == {"CNH-FRONT", "RG-BACK"}


def test_null_text_becomes_empty_field():
    assert annotate.parse_fields('{"nome": "null", "cpf": " 1 "}', ["nome", "cpf"]) == {"nome": None, "cpf": "1"}
