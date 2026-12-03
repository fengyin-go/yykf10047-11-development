"""统一资源接口：查询、导出、登记和动作按模块 key 分派到领域服务。

经办身份（`X-Workbench-Group` / `X-Workbench-Operator` 请求头，或请求体里的同名字段）
既用于写操作，也用于样本交接台账、保管归属和领用回执的查看权限。
"""
from __future__ import annotations

import csv
import io
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.schemas import ActionPayload, ActionResult, EntryPayload, PageResult
from app.services import service_for
from app.services.sample import SampleService
from app.store import store

router = APIRouter(prefix="/api", tags=["业务资源"])

GROUP_HEADER = "x-workbench-group"
OPERATOR_HEADER = "x-workbench-operator"


def require_service(module: str):
    service = service_for(module)
    if service is None:
        raise HTTPException(status_code=404, detail=f"未知业务模块：{module}")
    return service


def require_sample_service():
    return require_service("sample")


def _header_text(value: str | None) -> str | None:
    """HTTP 头按 Latin-1 解码；客户端用 UTF-8 写中文组名时把它还原回来。"""
    if value is None:
        return None
    try:
        return value.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return value


def request_identity(request: Request, payload: Any = None) -> dict[str, str]:
    """请求体优先（UTF-8 可靠），请求头兜底；缺省时留空，由领域服务决定是否拒绝。"""
    if isinstance(payload, dict):
        body = payload
    else:
        body = getattr(payload, "values", None)
    if not isinstance(body, dict):
        body = {}
    group = getattr(payload, "保管组", None)
    operator = getattr(payload, "经办人", None)
    if not group:
        group = body.get("保管组") or body.get("group") or body.get("原保管组")
    if not operator:
        operator = body.get("经办人") or body.get("operator")
    if not group:
        group = _header_text(request.headers.get(GROUP_HEADER)) or (
            request.query_params.get("保管组") or request.query_params.get("sample_group")
        )
    if not operator:
        operator = _header_text(request.headers.get(OPERATOR_HEADER)) or (
            request.query_params.get("经办人") or request.query_params.get("sample_operator")
        )
    return {"group": str(group or "").strip(), "operator": str(operator or "").strip()}


@router.get("/{module}", response_model=PageResult[dict])
def list_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> PageResult[dict]:
    service = require_service(module)
    filters = {
        key: value.strip()
        for key, value in request.query_params.items()
        if key in service.LIST_FIELDS and value.strip()
    }
    identity = request_identity(request)
    if isinstance(service, SampleService):
        # 样本清单里的「保管组」是调用方身份，不是筛选条件：这样旧组也能看到
        # 已移交的记录并标成只读，而不是被筛掉。
        caller = filters.pop("保管组", "")
        identity["group"] = identity["group"] or caller
    if isinstance(service, SampleService):
        # 身份字段不参与筛选，也不应因出现在查询串里就被当作过滤条件。
        filters.pop("经办人", None)
    if isinstance(service, SampleService) and identity["group"]:
        items, total = service.list_entries(
            filters=filters, keyword=keyword, status=status, page=page, size=size,
            group=identity["group"])
    else:
        items, total = service.list_entries(
            filters=filters, keyword=keyword, status=status, page=page, size=size)
    return PageResult(items=items, total=total, page=page, size=size)


# ---- 标本领用回执与样本交接台账（固定路径须排在 /{module}/{entry_id} 之前） ----


@router.post("/specimen/{entry_id}/mark")
def mark_specimen_kind(
    request: Request, entry_id: int, payload: EntryPayload
) -> ActionResult:
    """登记标本的追溯信息（例如实际标本核查结果），不改状态流转。"""
    service = require_service("specimen")
    entry = service.get_entry(entry_id)
    if entry is None:
        return ActionResult(ok=False, message=f"标本制作 {entry_id} 不存在或已归档")
    allowed = {"实际标本", "核查结果", "核查说明", "来源保管组", "领用组"}
    marker = {
        key: str(value).strip() for key, value in payload.values.items()
        if key in allowed and str(value).strip()
    }
    if not marker:
        return ActionResult(ok=False, message="没有可登记的追溯字段")
    with store.edit_many(service.write_modules()):
        current = service.get_entry(entry_id)
        current.update(marker)
        current["pending"] = current.get("pending", False)
    return ActionResult(ok=True, message="标本追溯信息已登记", entry=current)


@router.get("/specimen/receipts")
def specimen_receipts(
    request: Request,
    sample_no: str | None = Query(default=None, alias="样本编号"),
    specimen_no: str | None = Query(default=None, alias="标本编号"),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    service = require_service("specimen")
    result = service.receipts(
        sample_no=sample_no, specimen_no=specimen_no, page=page, size=size)
    identity = request_identity(request)
    return {**result, "查看组": identity["group"]} if identity["group"] else result


@router.get("/sample/custody")
def sample_custody_ledger(
    request: Request,
    sample_no: str | None = Query(default=None, alias="样本编号"),
    history: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    service = require_sample_service()
    identity = request_identity(request)
    return service.custody_ledger(
        sample_no, group=identity["group"], history=history, page=page, size=size)


@router.get("/sample/{sample_no}/custody/options")
def sample_transfer_options(request: Request, sample_no: str) -> dict[str, Any]:
    service = require_sample_service()
    identity = request_identity(request)
    if not identity["group"]:
        identity["group"] = str(service.transfer_options(sample_no)["当前保管组"] or "")
    options = service.transfer_options(sample_no, group=identity["group"])
    return {**options, "权限": service.permissions(sample_no, group=identity["group"])}


@router.post("/sample/{sample_no}/custody/transfers")
def start_custody_transfer(
    request: Request, sample_no: str, payload: dict[str, Any] = Body(default={})
) -> ActionResult:
    service = require_sample_service()
    identity = request_identity(request, payload)
    to_group = str(payload.get("接收组") or payload.get("to_group") or "").strip()
    if not identity["group"]:
        identity["group"] = str(payload.get("原保管组") or "").strip()
    entry, message = service.transfer_custody(
        sample_no, to_group=to_group, group=identity["group"],
        operator=identity["operator"],
        remark=str(payload.get("备注") or ""),
        idempotency_key=str(payload.get("幂等键") or "") or None,
    )
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.post("/sample/custody/{transaction_id}/receive")
def receive_custody(
    request: Request, transaction_id: int, payload: dict[str, Any] = Body(default={})
) -> ActionResult:
    service = require_sample_service()
    identity = request_identity(request, payload)
    entry, message = service.receive_custody(
        transaction_id, group=identity["group"], operator=identity["operator"],
        checked_specimen=bool(payload.get("核查标本", payload.get("checked_specimen", True))),
        remark=str(payload.get("备注") or ""),
    )
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.post("/sample/custody/{transaction_id}/cancel")
def cancel_custody(
    request: Request, transaction_id: int, payload: dict[str, Any] = Body(default={})
) -> ActionResult:
    service = require_sample_service()
    identity = request_identity(request, payload)
    if not identity["group"]:
        identity["group"] = str(payload.get("原保管组") or "").strip()
    entry, message = service.cancel_custody(
        transaction_id, group=identity["group"], operator=identity["operator"],
        remark=str(payload.get("备注") or ""),
    )
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.get("/{module}/export")
def export_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> StreamingResponse:
    service = require_service(module)
    filters = {
        key: value.strip()
        for key, value in request.query_params.items()
        if key in service.LIST_FIELDS and value.strip()
    }
    items, _ = service.list_entries(
        filters=filters, keyword=keyword, status=status, page=1, size=1_000_000)
    output = io.StringIO()
    output.write("﻿")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["id", *service.LIST_FIELDS, "status"])
    for item in items:
        values = [item.get("id"), *(item.get(field, "") for field in service.LIST_FIELDS),
                  item.get("status", "")]
        writer.writerow([
            "'" + str(value) if str(value or "").startswith(("=", "+", "-", "@")) else value
            for value in values
        ])
    return StreamingResponse(
        iter([output.getvalue()]), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{module}.csv"'},
    )


@router.get("/{module}/{entry_id}", response_model=dict)
def get_entry(module: str, entry_id: int) -> dict[str, Any]:
    service = require_service(module)
    entry = service.get_entry(entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"{service.ENTITY} {entry_id} 不存在或已归档")
    return entry


@router.post("/{module}", response_model=ActionResult)
def create_entry(module: str, payload: EntryPayload, request: Request) -> ActionResult:
    service = require_service(module)
    identity = request_identity(request, payload)
    entry, missing = service.create_entry(
        payload.values, group=identity["group"] or None,
        operator=identity["operator"] or None)
    if missing:
        return ActionResult(ok=False, message="；".join(missing))
    return ActionResult(
        ok=True, message=f"{service.ENTITY}已登记", entry=entry,
        receipt=entry.get("领用回执") if isinstance(entry, dict) else None)


@router.post("/{module}/{entry_id}/actions", response_model=ActionResult)
def run_action(
    module: str, entry_id: int, payload: ActionPayload, request: Request
) -> ActionResult:
    service = require_service(module)
    identity = request_identity(request, payload)
    entry, message = service.run_action(
        entry_id, payload.action.strip(), group=identity["group"] or None,
        operator=identity["operator"] or None, values=payload.values)
    return ActionResult(
        ok=entry is not None, message=message, entry=entry,
        receipt=entry.get("领用回执") if isinstance(entry, dict) else None)

__all__ = ["router", "require_service", "require_sample_service", "request_identity"]
