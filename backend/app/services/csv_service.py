"""CSV export (all entities) and all-or-nothing CSV import (vessels, vessel visits).

Import rules:
* Every row is validated with the same Pydantic schemas and integrity checks as the API.
* If any row is invalid, nothing is inserted and every row error is reported (max 100).
* Unknown columns (e.g. ``id``, ``created_at`` or derived values from an export) are
  ignored and listed in the response, so an exported file can be re-imported.
* Visits reference vessels by ``vessel_code`` (portable across datasets).
"""

from __future__ import annotations

import csv
import io
from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import UnprocessableError
from app.models import Dataset, Vessel, VesselVisit
from app.schemas.terminal import (
    BerthAssignmentRead,
    BerthRead,
    CraneAssignmentRead,
    CraneRead,
    MaintenanceEventRead,
    VesselCreate,
    VesselRead,
    VesselVisitCreate,
    VesselVisitRead,
    YardEventRead,
    YardZoneRead,
)
from app.services import dataset_service

MAX_CSV_BYTES = 5 * 1024 * 1024
MAX_REPORTED_ERRORS = 100

EXPORTABLE: dict[str, tuple[type, type[BaseModel]]] = {
    "berths": (dataset_service.ENTITY_MODELS["berths"], BerthRead),
    "cranes": (dataset_service.ENTITY_MODELS["cranes"], CraneRead),
    "yard-zones": (dataset_service.ENTITY_MODELS["yard_zones"], YardZoneRead),
    "vessels": (Vessel, VesselRead),
    "vessel-visits": (VesselVisit, VesselVisitRead),
    "berth-assignments": (dataset_service.ENTITY_MODELS["berth_assignments"], BerthAssignmentRead),
    "crane-assignments": (dataset_service.ENTITY_MODELS["crane_assignments"], CraneAssignmentRead),
    "maintenance-events": (
        dataset_service.ENTITY_MODELS["maintenance_events"],
        MaintenanceEventRead,
    ),
    "yard-events": (dataset_service.ENTITY_MODELS["yard_events"], YardEventRead),
}
IMPORTABLE = ("vessels", "vessel-visits")


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, Enum):
        return str(value.value)
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def export_csv(db: Session, dataset: Dataset, entity: str) -> str:
    if entity not in EXPORTABLE:
        raise UnprocessableError(
            f"unknown entity {entity!r}", details=[{"exportable": sorted(EXPORTABLE)}]
        )
    model, schema = EXPORTABLE[entity]
    rows = db.scalars(select(model).where(model.dataset_id == dataset.id).order_by(model.id)).all()
    columns = list(schema.model_fields) + list(schema.model_computed_fields)
    vessel_codes: dict[int, str] = {}
    if entity == "vessel-visits":
        columns.insert(columns.index("vessel_id") + 1, "vessel_code")
        vessel_codes = dict(
            db.execute(select(Vessel.id, Vessel.code).where(Vessel.dataset_id == dataset.id)).all()
        )
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        data = schema.model_validate(row).model_dump()
        if entity == "vessel-visits":
            data["vessel_code"] = vessel_codes.get(row.vessel_id)
        writer.writerow([_cell(data.get(c)) for c in columns])
    return buffer.getvalue()


def _parse(content: bytes) -> tuple[list[str], list[dict[str, str]]]:
    if len(content) > MAX_CSV_BYTES:
        raise UnprocessableError(f"CSV larger than {MAX_CSV_BYTES // (1024 * 1024)} MB")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise UnprocessableError("CSV must be UTF-8 encoded") from exc
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise UnprocessableError("CSV has no header row")
    return list(reader.fieldnames), list(reader)


def import_csv(db: Session, dataset: Dataset, entity: str, content: bytes) -> dict[str, Any]:
    if entity not in IMPORTABLE:
        raise UnprocessableError(
            f"import is supported for {list(IMPORTABLE)} only", details=[{"entity": entity}]
        )
    dataset_service.ensure_mutable(dataset)
    header, rows = _parse(content)
    schema = VesselCreate if entity == "vessels" else VesselVisitCreate
    accepted = set(schema.model_fields) - {"dataset_id", "vessel_id"}
    if entity == "vessel-visits":
        accepted.add("vessel_code")
    ignored = sorted(set(header) - accepted)

    errors: list[dict[str, Any]] = []
    objects: list[Any] = []
    if entity == "vessels":
        known = set(db.scalars(select(Vessel.code).where(Vessel.dataset_id == dataset.id)))
        key_field = "code"
    else:
        known = set(
            db.scalars(select(VesselVisit.visit_code).where(VesselVisit.dataset_id == dataset.id))
        )
        key_field = "visit_code"
        vessel_ids = dict(
            db.execute(select(Vessel.code, Vessel.id).where(Vessel.dataset_id == dataset.id)).all()
        )
    seen: set[str] = set()

    for line_no, raw in enumerate(rows, start=2):  # header is line 1
        data: dict[str, Any] = {
            k: (v if v != "" else None) for k, v in raw.items() if k in accepted and k is not None
        }
        data = {k: v for k, v in data.items() if v is not None}
        data["dataset_id"] = dataset.id
        if entity == "vessel-visits":
            code = data.pop("vessel_code", None)
            if code is None or code not in vessel_ids:
                errors.append({"line": line_no, "msg": f"unknown vessel_code {code!r}"})
                continue
            data["vessel_id"] = vessel_ids[code]
        try:
            obj = schema.model_validate(data)
        except ValidationError as exc:
            for e in exc.errors():
                errors.append(
                    {"line": line_no, "loc": list(e.get("loc", [])), "msg": e.get("msg", "")}
                )
            continue
        key = getattr(obj, key_field)
        if key in known or key in seen:
            errors.append({"line": line_no, "msg": f"duplicate {key_field} {key!r}"})
            continue
        seen.add(key)
        objects.append(obj)

    if errors:
        raise UnprocessableError(
            f"CSV import rejected: {len(errors)} error(s); no row was inserted",
            details=errors[:MAX_REPORTED_ERRORS],
        )
    model = Vessel if entity == "vessels" else VesselVisit
    db.add_all([model(**o.model_dump()) for o in objects])
    dataset_service.mark_modified(dataset)
    db.commit()
    return {"entity": entity, "inserted": len(objects), "ignored_columns": ignored}
