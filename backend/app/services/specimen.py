"""标本制作领域服务：凭保管授权联使用来源样本，受理时对照实际资格。

标本登记和标本确认都要带「保管授权联」「经办组」「经办人」。受理时先核对授权联
是不是来源样本当前有效的那个，再核对经办组确实是该样本的现保管组；两项都通过才
把当时的保管组、授权联和操作序号写进标本记录和领用回执。回执落在标本制作记录里
（字段「领用回执」），样本交接台账读取的就是这份回执，因此归属切换后迟到的提交
会被拒绝，已经完成的标本仍能追溯当时的来源和领用组。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.sample import (
    LEDGER,
    RECEIPTS,
    effective_custody,
    stamp,
)
from app.store import store


class StaleCustody(Exception):
    """提交时携带的授权联/经办组已经不是该样本当前的有效保管归属。"""

    def __init__(self, message: str, current: dict[str, Any] | None):
        super().__init__(message)
        self.current = current


def _text(values: dict[str, Any], *names: str) -> str:
    for name in names:
        value = values.get(name)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def _authorize(source: str, link: str, group: str) -> dict[str, Any] | None:
    """授权联必须属于来源样本，经办组必须就是当前保管组；返回当前归属记录。"""
    ledger = store.rows(LEDGER)
    current = effective_custody(ledger, source)
    if current is None:
        raise StaleCustody(f"样本 {source} 还没有登记保管归属，不能制作标本", None)
    if _text(current, "授权联") != link:
        raise StaleCustody(
            f"保管授权联 {link} 与样本 {source} 当前有效的授权联不一致，"
            "请重新领取授权联后再提交",
            current,
        )
    if _text(current, "保管组") != group:
        raise StaleCustody(
            f"样本 {source} 的保管权已由 {_text(current, '保管组')} 办理，"
            f"{group} 失去资格，不能再用这份授权联",
            current,
        )
    return current


def _with_source(values: dict[str, Any], entry: dict[str, Any]) -> dict[str, Any]:
    """没有单独传入来源样本时，沿用标本登记时的来源样本，保证按同一份样本核验。"""
    if _text(values, "来源样本"):
        return values
    return {**values, "来源样本": entry.get("来源样本") or ""}


def _receipt(entry: dict[str, Any], current: dict[str, Any], *, operator: str,
             link: str, accepted: bool, source: str) -> dict[str, Any]:
    return {
        "回执号": f"RC-{entry.get('标本编号')}-{entry.get('id')}-{int(entry.get('操作序号') or 0)}",
        "标本编号": entry.get("标本编号"),
        "来源样本": source,
        "领用组": _text(current, "保管组"),
        "保管授权联": link,
        "经办人": operator,
        "操作序号": int(entry.get("操作序号") or 0),
        "受理结果": "已受理" if accepted else "已拒绝",
        "受理时间": stamp(),
        "标本状态": entry.get("status"),
        "保管记录": current.get("id"),
        "标本记录": entry.get("id"),
    }


def _sync_to_custody(receipt: dict[str, Any]) -> None:
    """把受理成功的领用结果写进样本交接台账（动作：标本领用）。"""
    ledger = store.rows(LEDGER)
    ledger.append({
        "id": max((int(row.get("id", 0)) for row in ledger), default=0) + 1,
        "样本编号": receipt.get("来源样本"),
        "保管组": receipt.get("领用组"),
        "原保管组": "",
        "经办人": receipt.get("经办人"),
        "动作": "标本领用",
        "授权联": receipt.get("保管授权联"),
        "标本编号": receipt.get("标本编号"),
        "回执号": receipt.get("回执号"),
        "accept_time": receipt.get("受理时间"),
        "备注": "",
        "status": "已记录",
        "pending": False,
        "abnormal": False,
        "voided": False,
    })


class SpecimenService(BaseModuleService):
    MODULE = "specimen"
    # 受理要读保管台账；把它一起锁住，签收和受理才不会在读写之间穿插。
    EDIT_MODULES = (RECEIPTS, LEDGER)
    ENTITY = "标本制作"
    OPERATION_TERM = "标本确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["标本编号", "来源样本", "制作方法", "保存位置", "负责人", "附注"]
    REQUIRED_FIELDS = ["标本编号", "来源样本", "制作方法"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"标本确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _create_entry(self, values, *, group=None, operator=None):
        missing = self._missing(values)
        if missing:
            return None, missing
        source = _text(values, "来源样本")
        link = _text(values, "保管授权联", "授权联", "custody_link")
        caller = (group or _text(values, "经办组", "保管组")).strip()
        if not link or not caller:
            return None, ["标本制作需要保管授权联和经办组，才能以实际有权办理的样本受理"]
        try:
            current = _authorize(source, link, caller)
        except StaleCustody as error:
            self._refuse(values, error, source=source, link=link,
                         operator=operator or caller, caller=caller)
            return None, [str(error)]
        entry = self._append(values, store.rows(self.MODULE))
        entry["领用组"] = caller
        entry["保管授权联"] = link
        entry["来源保管组"] = _text(current, "保管组")
        entry["操作序号"] = 1
        entry["受理凭证"] = ""
        receipt = _receipt(entry, current, operator=operator or caller, link=link,
                           accepted=True, source=source)
        entry["受理凭证"] = receipt["回执号"]
        entry["领用回执"] = receipt
        store.rows(RECEIPTS).append(receipt)
        # 领用结果同步到样本交接台账，原保管组和接收组都能看到这笔标本是
        # 按哪个组的资格领出来的。
        _sync_to_custody(receipt)
        self.after_create(entry)
        return entry, []

    def _run_action(self, entry_id, action, *, group=None, operator=None, values=None):
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        if action in self.NEGATIVE_ACTIONS:
            # 撤回不改归属，也不需要重新核验授权联。
            entry["status"] = target
            entry["pending"] = True
            entry["abnormal"] = True
            self.after_action(entry, action)
            return entry, f"{self.ENTITY}已{action}"
        values = _with_source(values or {}, entry)
        source = _text(values, "来源样本")
        link = _text(values, "保管授权联", "授权联", "custody_link")
        caller = (group or _text(values, "经办组", "保管组")).strip()
        if not link or not caller:
            return None, (
                "提交须带保管授权联和经办组，受理时要对照样本当前的有效保管归属核验资格"
            )
        try:
            current = _authorize(source, link, caller)
        except StaleCustody as error:
            self._refuse(entry, error, source=source, link=link,
                         operator=operator or caller, caller=caller)
            return None, str(error)
        if entry.get("status") != self.STATUS_ORDER[0]:
            return None, (
                f"{self.ENTITY} {entry_id} 当前是「{entry.get('status')}」，"
                "只有草稿状态的标本可以提交受理，已完成的标本只能查看和追溯"
            )
        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        entry["来源样本"] = source
        entry["领用组"] = caller
        entry["保管授权联"] = link
        entry["来源保管组"] = _text(current, "保管组")
        entry["操作序号"] = int(entry.get("操作序号") or 0) + 1
        receipt = _receipt(entry, current, operator=operator or caller, link=link,
                           accepted=True, source=source)
        entry["受理凭证"] = receipt["回执号"]
        entry["领用回执"] = receipt
        store.rows(RECEIPTS).append(receipt)
        _sync_to_custody(receipt)
        self.after_action(entry, action)
        return entry, f"{self.ENTITY}已{action}，领用回执 {receipt['回执号']}"

    def _refuse(self, entry_or_values: dict[str, Any], error: StaleCustody, *,
                source: str, link: str, operator: str, caller: str) -> None:
        """被拒的提交也留一份回执，证明当时实际受理的资格，方便事后追溯。

        「领用组」记的是提交方（实际来办理的组），「实际保管组」记的是核验当时
        真正有权办理的组，两者不一致正是被拒的原因。
        """
        current = error.current or {}
        receipt = {
            "回执号": "", "标本编号": entry_or_values.get("标本编号") or "",
            "来源样本": source, "领用组": caller,
            "实际保管组": _text(current, "保管组") or "",
            "保管授权联": link, "经办人": operator, "操作序号": 0,
            "标本草稿": {
                "标本编号": entry_or_values.get("标本编号"),
                "来源样本": source, "制作方法": entry_or_values.get("制作方法"),
                "保存位置": entry_or_values.get("保存位置"),
                "负责人": entry_or_values.get("负责人"),
            } if entry_or_values.get("id") is None else None,
            "受理结果": "已拒绝", "受理时间": stamp(),
            "标本状态": entry_or_values.get("status") or "",
            "保管记录": current.get("id"), "拒绝原因": str(error),
            "标本记录": entry_or_values.get("id"),
        }
        store.rows(RECEIPTS).append(receipt)

    def receipts(
        self,
        *,
        sample_no: str | None = None,
        specimen_no: str | None = None,
        page: int = 1,
        size: int = 50,
    ) -> dict[str, Any]:
        rows = list(store.rows(RECEIPTS))
        if sample_no:
            rows = [row for row in rows if str(row.get("来源样本")) == str(sample_no)]
        if specimen_no:
            rows = [row for row in rows if str(row.get("标本编号")) == str(specimen_no)]
        for row in rows:
            row["可追溯"] = bool(
                row.get("领用组")
                and row.get("保管授权联")
                and row.get("受理结果") == "已受理"
            )
            # 界面据此禁用「确认受理」：只有草稿、且来源样本现属本组才可提交。
            if row.get("标本记录"):
                record = store.find(self.MODULE, int(row["标本记录"]))
                row["标本链接"] = record.get("id") if record else None
        total = len(rows)
        start = (page - 1) * size
        return {"items": rows[start:start + size], "total": total, "page": page, "size": size}

    def domain_snapshot(self) -> dict[str, Any]:
        snap = super().domain_snapshot()
        snap["领用回执"] = len(store.rows(RECEIPTS))
        return snap
