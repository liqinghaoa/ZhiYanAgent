"""Project-owned upload, parsing, and AG03 mapping tests."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from openpyxl import Workbook
from pypdf import PdfWriter

from app.core.config import Settings
from app.main import create_app
from app.persistence.database import create_database_engine, create_session_factory
from app.services.demo_agents import build_direct_agent_request, get_demo_agent_spec
from app.services.project_files import parse_upload


ROOT = Path(__file__).resolve().parents[2]


def client_for_files(tmp_path: Path) -> tuple[TestClient, object]:
    database_url = f"sqlite:///{(tmp_path / 'project_files.db').as_posix()}"
    config = Config(str(ROOT / "alembic.ini"))
    config.attributes["settings"] = Settings(DATABASE_URL=database_url, _env_file=None)
    command.upgrade(config, "head")
    engine = create_database_engine(database_url)
    factory = create_session_factory(engine)
    settings = Settings(
        APP_ENV="dev",
        DATABASE_URL=database_url,
        FILE_STORAGE_ROOT=tmp_path / "uploads",
        _env_file=None,
    )
    return TestClient(create_app(settings, factory)), engine


def test_csv_upload_persists_preview_and_maps_ag03_rows(tmp_path: Path) -> None:
    client, engine = client_for_files(tmp_path)
    try:
        project = client.post("/api/projects/", json={"project_name": "文件项目"}).json()["project_context"]
        uploaded = client.post(
            f"/api/projects/{project['project_id']}/files",
            files={"file": ("results.csv", "experiment,metric,value,case,demo\nbaseline,Dice,0.81,C-01,true\nenhanced,Dice,0.89,C-01,true\n", "text/csv")},
            data={"purpose": "experiment_results"},
        )
        assert uploaded.status_code == 200
        file_payload = uploaded.json()["file"]
        assert file_payload["file_id"].startswith("FILE-")
        assert file_payload["parse_status"] == "parsed"
        assert file_payload["parsed"]["tables"][0]["columns"] == ["experiment", "metric", "value", "case", "demo"]
        assert (tmp_path / "uploads" / project["project_id"]).exists()

        listed = client.get(f"/api/projects/{project['project_id']}/files")
        assert listed.status_code == 200
        assert listed.json()["files"][0]["sha256"] == file_payload["sha256"]

        mapped = client.post(
            f"/api/projects/{project['project_id']}/files/{file_payload['file_id']}/result-mapping",
            json={
                "experiment_id_column": "experiment",
                "metric_name_column": "metric",
                "value_column": "value",
                "case_id_column": "case",
                "method_id_column": "experiment",
                "demo_only_column": "demo",
            },
        )
        assert mapped.status_code == 200
        assert mapped.json()["structured_results"] == [
            {"experiment_id": "baseline", "metric_name": "Dice", "value": 0.81, "case_id": "C-01", "method_id": "baseline", "demo_only": True, "source_row": 1},
            {"experiment_id": "enhanced", "metric_name": "Dice", "value": 0.89, "case_id": "C-01", "method_id": "enhanced", "demo_only": True, "source_row": 2},
        ]
    finally:
        engine.dispose()


def test_rejects_unsupported_upload_without_storage(tmp_path: Path) -> None:
    client, engine = client_for_files(tmp_path)
    try:
        project = client.post("/api/projects/", json={"project_name": "文件项目"}).json()["project_context"]
        response = client.post(
            f"/api/projects/{project['project_id']}/files",
            files={"file": ("unsafe.exe", b"not-an-upload", "application/octet-stream")},
        )
        assert response.status_code == 422
        assert client.get(f"/api/projects/{project['project_id']}/files").json()["files"] == []
    finally:
        engine.dispose()


def test_xlsx_and_pdf_parsers_return_bounded_file_metadata() -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Results"
    sheet.append(["experiment", "metric", "value"])
    sheet.append(["baseline", "Dice", 0.8])
    xlsx = BytesIO()
    workbook.save(xlsx)
    status, parsed_xlsx, error = parse_upload(".xlsx", xlsx.getvalue())
    assert (status, error) == ("parsed", None)
    assert parsed_xlsx["tables"][0]["sheet_name"] == "Results"
    assert parsed_xlsx["tables"][0]["row_count"] == 1

    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    pdf = BytesIO()
    writer.write(pdf)
    status, parsed_pdf, error = parse_upload(".pdf", pdf.getvalue())
    assert (status, error) == ("parsed", None)
    assert parsed_pdf["page_count"] == 1


def test_persisted_file_is_referenced_in_direct_agent_request(tmp_path: Path) -> None:
    client, engine = client_for_files(tmp_path)
    try:
        project = client.post("/api/projects/", json={"project_name": "文件引用项目"}).json()["project_context"]
        uploaded = client.post(
            f"/api/projects/{project['project_id']}/files",
            files={"file": ("results.csv", "experiment,metric,value\nbaseline,Dice,0.81\n", "text/csv")},
        ).json()["file"]
        spec = get_demo_agent_spec("ag03")
        assert spec is not None
        agent_request = build_direct_agent_request(
            spec,
            user_query="请验证结果表。",
            session_id="file-contract-test",
            prepared_inputs={
                "analysis_mode": "descriptive",
                "metrics": ["Dice"],
                "structured_results": [
                    {"experiment_id": "baseline", "metric_name": "Dice", "value": 0.81}
                ],
            },
            attachments=[
                {
                    "file_id": uploaded["file_id"],
                    "name": uploaded["file_name"],
                    "mime_type": uploaded["mime_type"],
                    "parse_status": uploaded["parse_status"],
                    "parsed": uploaded["parsed"],
                }
            ],
        )
        assert agent_request.input_files[0].file_id == uploaded["file_id"]
        assert agent_request.input_files[0].file_url == f"project-file:{uploaded['file_id']}"
        assert agent_request.payload["result_file_refs"] == [uploaded["file_id"]]
        assert agent_request.payload["uploaded_file_context"][0]["parsed"]["tables"][0]["row_count"] == 1
    finally:
        engine.dispose()
