"""Safe persistence and bounded previews for project source files."""

from __future__ import annotations

import csv
from hashlib import sha256
from io import BytesIO, StringIO
from pathlib import Path
import re
from typing import Any

from openpyxl import load_workbook
from pypdf import PdfReader


ALLOWED_EXTENSIONS = {".pdf", ".csv", ".xlsx"}
MIME_BY_EXTENSION = {
    ".pdf": "application/pdf",
    ".csv": "text/csv",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
MAX_PREVIEW_ROWS = 50
MAX_PREVIEW_COLUMNS = 40
MAX_PDF_PAGES = 100
MAX_EXTRACTED_CHARS = 120_000


class ProjectFileValidationError(ValueError):
    """Raised before any file is persisted when material is unsupported."""


def validate_upload(name: str, content: bytes, max_bytes: int) -> tuple[str, str]:
    clean_name = Path(name).name.strip()
    suffix = Path(clean_name).suffix.lower()
    if not clean_name or clean_name in {".", ".."}:
        raise ProjectFileValidationError("文件名不能为空。")
    if suffix not in ALLOWED_EXTENSIONS:
        raise ProjectFileValidationError("仅支持 PDF、CSV、XLSX 文件。")
    if not content:
        raise ProjectFileValidationError("上传文件不能为空。")
    if len(content) > max_bytes:
        raise ProjectFileValidationError(f"文件超过 {max_bytes // (1024 * 1024)} MB 限制。")
    if suffix == ".pdf" and not content.startswith(b"%PDF-"):
        raise ProjectFileValidationError("PDF 文件头无效。")
    if suffix == ".xlsx" and not content.startswith(b"PK"):
        raise ProjectFileValidationError("XLSX 文件格式无效。")
    return clean_name, suffix


def store_upload(storage_root: Path, project_id: str, file_id: str, suffix: str, content: bytes) -> tuple[str, str]:
    """Write bytes once to a project-contained path and return name/hash."""
    digest = sha256(content).hexdigest()
    directory = (storage_root / project_id).resolve()
    root = storage_root.resolve()
    if root not in directory.parents and directory != root:
        raise ProjectFileValidationError("文件存储路径无效。")
    directory.mkdir(parents=True, exist_ok=True)
    storage_name = f"{file_id}{suffix}"
    target = (directory / storage_name).resolve()
    if directory not in target.parents:
        raise ProjectFileValidationError("文件存储路径无效。")
    target.write_bytes(content)
    return storage_name, digest


def remove_upload(storage_root: Path, project_id: str, storage_name: str) -> None:
    target = (storage_root / project_id / storage_name).resolve()
    directory = (storage_root / project_id).resolve()
    if directory in target.parents and target.is_file():
        target.unlink()


def parse_upload(suffix: str, content: bytes) -> tuple[str, dict[str, Any], str | None]:
    """Return bounded parser output. Parsing failures retain the original file."""
    try:
        if suffix == ".pdf":
            return "parsed", _parse_pdf(content), None
        if suffix == ".csv":
            return "parsed", _parse_csv(content), None
        if suffix == ".xlsx":
            return "parsed", _parse_xlsx(content), None
    except Exception as exc:
        return "failed", {}, f"{type(exc).__name__}: {str(exc)[:500]}"
    return "failed", {}, "不支持的文件类型。"


def map_result_rows(parsed: dict[str, Any], mapping: dict[str, str], sheet_name: str | None = None) -> list[dict[str, Any]]:
    """Map parsed table rows to the explicit AG03 structured-result shape."""
    tables = parsed.get("tables") if isinstance(parsed, dict) else None
    if not isinstance(tables, list):
        raise ProjectFileValidationError("该文件不包含可映射的表格。")
    table = next((item for item in tables if sheet_name is None or item.get("sheet_name") == sheet_name), None)
    if not isinstance(table, dict):
        raise ProjectFileValidationError("未找到指定工作表。")
    rows = table.get("rows")
    if not isinstance(rows, list):
        raise ProjectFileValidationError("该文件不包含可映射的数据行。")
    required = ("experiment_id_column", "metric_name_column", "value_column")
    if any(not mapping.get(key) for key in required):
        raise ProjectFileValidationError("请映射实验 ID、指标名称和数值列。")
    result: list[dict[str, Any]] = []
    for index, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            continue
        try:
            value = float(row[mapping["value_column"]])
        except (KeyError, TypeError, ValueError):
            continue
        experiment_id = str(row.get(mapping["experiment_id_column"], "")).strip()
        metric_name = str(row.get(mapping["metric_name_column"], "")).strip()
        if not experiment_id or not metric_name:
            continue
        case_column = mapping.get("case_id_column")
        case_id = str(row.get(case_column, "")).strip() if case_column else ""
        method_column = mapping.get("method_id_column")
        method_id = str(row.get(method_column, "")).strip() if method_column else ""
        demo_only_column = mapping.get("demo_only_column")
        demo_only = _parse_optional_bool(row.get(demo_only_column), index) if demo_only_column else None
        result.append({
            "experiment_id": experiment_id,
            "metric_name": metric_name,
            "value": value,
            **({"case_id": case_id} if case_id else {}),
            **({"method_id": method_id} if method_id else {}),
            **({"demo_only": demo_only} if demo_only is not None else {}),
            "source_row": index,
        })
    if not result:
        raise ProjectFileValidationError("映射后没有有效数值行。")
    return result


def _parse_optional_bool(value: Any, source_row: int) -> bool:
    if isinstance(value, bool):
        return value
    normalized = str(value or "").strip().casefold()
    if normalized in {"true", "1", "yes", "y", "是"}:
        return True
    if normalized in {"false", "0", "no", "n", "否"}:
        return False
    raise ProjectFileValidationError(f"第 {source_row} 行的 demo_only 值必须是 true 或 false。")


def _parse_pdf(content: bytes) -> dict[str, Any]:
    reader = PdfReader(BytesIO(content))
    excerpts: list[dict[str, Any]] = []
    remaining = MAX_EXTRACTED_CHARS
    for page_number, page in enumerate(reader.pages[:MAX_PDF_PAGES], start=1):
        text = (page.extract_text() or "").strip()
        if text:
            excerpt = text[:remaining]
            excerpts.append({"page": page_number, "text": excerpt})
            remaining -= len(excerpt)
        if remaining <= 0:
            break
    return {"kind": "pdf", "page_count": len(reader.pages), "excerpts": excerpts, "truncated": len(reader.pages) > MAX_PDF_PAGES or remaining <= 0}


def _decode_csv(content: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("CSV 编码不受支持，请使用 UTF-8 或 GB18030。")


def _parse_csv(content: bytes) -> dict[str, Any]:
    text = _decode_csv(content)
    dialect = csv.Sniffer().sniff(text[:4096], delimiters=",\t;") if text.strip() else csv.excel
    reader = csv.DictReader(StringIO(text), dialect=dialect)
    return {"kind": "table", "tables": [_table_preview("CSV", reader.fieldnames or [], list(reader))]}


def _parse_xlsx(content: bytes) -> dict[str, Any]:
    workbook = load_workbook(BytesIO(content), read_only=True, data_only=True)
    tables: list[dict[str, Any]] = []
    for sheet in workbook.worksheets[:20]:
        values = sheet.iter_rows(values_only=True)
        header = next(values, None)
        if header is None:
            tables.append(_table_preview(sheet.title, [], []))
            continue
        headers = [_column_name(value, index) for index, value in enumerate(header)]
        rows = [dict(zip(headers, row)) for row in values]
        tables.append(_table_preview(sheet.title, headers, rows))
    return {"kind": "table", "tables": tables}


def _column_name(value: Any, index: int) -> str:
    text = re.sub(r"\s+", " ", str(value or "").strip())
    return text or f"column_{index + 1}"


def _table_preview(sheet_name: str, headers: list[str], rows: list[dict[str, Any]]) -> dict[str, Any]:
    unique_headers: list[str] = []
    for index, value in enumerate(headers[:MAX_PREVIEW_COLUMNS]):
        candidate = value
        while candidate in unique_headers:
            candidate = f"{value}_{index + 1}"
        unique_headers.append(candidate)
    preview = [{key: row.get(key) for key in unique_headers} for row in rows[:MAX_PREVIEW_ROWS]]
    return {"sheet_name": sheet_name, "columns": unique_headers, "row_count": len(rows), "rows": preview, "truncated": len(rows) > MAX_PREVIEW_ROWS}
