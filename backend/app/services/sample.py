"""样本登记与保管归属：保管交接、受理资格核验和样本交接台账。

保管权按「保管组」登记，同一份样本在同一时点只能有一个有效保管组。交接由转出组
发起、转入组签收；签收前原保管组仍可办理，签收后原保管组对已移交记录只能查看，
转入组核查实际标本后才在归属下办理后续交接。标本制作必须凭有效保管授权联，使用
实际有权办理的来源样本；标本受理时对照实际保管组，把当时的资格写进领用回执，
所以已完成的标本仍可追溯当时的来源和领用组。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

PENDING = "待签收"
RECEIVED = "已签收"
CANCELLED = "已取消"
SUPERSEDED = "已替换"
ACTIVE = "已生效"
LEDGER = "sample_custody"
RECEIPTS = "specimen_receipt"

TRANSFER_START = "发起移交"
TRANSFER_RECEIVE = "签收移交"
TRANSFER_CANCEL = "取消移交"
START_ALIASES = {TRANSFER_START, "发起保管交接", "保管交接", "发起交接"}
RECEIVE_ALIASES = {TRANSFER_RECEIVE, "接收移交", "保管签收", "签收交接"}
CANCEL_ALIASES = {TRANSFER_CANCEL, "撤回移交", "取消交接"}


def ledger_rows() -> list[dict[str, Any]]:
    """直接读运行期流水；调用方通常没开事务，避免拿到空表。"""
    return store.rows(LEDGER)


def stamp() -> str:
    """统一的时间戳，交接登记与回执都按它排序。"""
    return datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def _next_id(rows: list[dict[str, Any]]) -> int:
    return max((int(row.get("id", 0)) for row in rows), default=0) + 1


def _row_text(row: dict[str, Any], field: str) -> str:
    return str(row.get(field) or "").strip()


def effective_custody(ledger: list[dict[str, Any]], sample_no: str) -> dict[str, Any] | None:
    """当前有效保管组：最后一条受理或签收记录，已被替换/取消的不算。

    发起移交只是「待签收」，签收前原组仍是有效保管组；要判断某次提交是否还
    来得及受理，调用方还必须检查 pending_transfer（见 receive_custody 与
    SpecimenService._authorize 的用法）。
    """
    active = [
        row for row in ledger
        if _row_text(row, "样本编号") == str(sample_no)
        and row.get("status") == RECEIVED
        and not row.get("voided")
    ]
    base = [
        row for row in ledger
        if _row_text(row, "样本编号") == str(sample_no)
        and row.get("status") == ACTIVE
        and not row.get("voided")
    ]
    # 登记受理是起点；一旦有签收生效，只有最后一条签收算有效。
    active = active or base
    return active[-1] if active else None


def custody_groups(ledger: list[dict[str, Any]], sample_no: str) -> list[str]:
    """参与过这份样本交接的所有组，按出现顺序；用于保留移交前后经办人的权限。"""
    seen: list[str] = []
    for row in ledger:
        if _row_text(row, "样本编号") != str(sample_no):
            continue
        for field in ("原保管组", "保管组"):
            group = _row_text(row, field)
            if group and group not in seen:
                seen.append(group)
    return seen


def sample_record(sample_no: str) -> dict[str, Any] | None:
    for row in store.rows("sample"):
        if _row_text(row, "样本编号") == str(sample_no):
            return row
    return None


def _void_previous(ledger: list[dict[str, Any]], entry: dict[str, Any]) -> None:
    """同一份样本的旧归属只留作追溯，不再参与「有效保管组」判断。"""
    for row in ledger:
        if (_row_text(row, "样本编号") == _row_text(entry, "样本编号")
                and row.get("id") != entry.get("id")
                and row.get("status") in (ACTIVE, RECEIVED)
                and not row.get("voided")):
            row["status"] = SUPERSEDED
            row["voided"] = True


def _append_active(ledger: list[dict[str, Any]], entry: dict[str, Any]) -> dict[str, Any]:
    _void_previous(ledger, entry)
    ledger.append(entry)
    return entry


def pending_transfer(ledger: list[dict[str, Any]], sample_no: str) -> dict[str, Any] | None:
    return next(
        (row for row in ledger
         if _row_text(row, "样本编号") == str(sample_no)
         and row.get("status") == PENDING
         and row.get("动作") == TRANSFER_START
         and not row.get("voided")),
        None,
    )


def _ledger_row(
    ledger: list[dict[str, Any]],
    *,
    sample_no: str,
    group: str,
    previous: str,
    operator: str,
    action: str,
    link: str,
    status: str,
    remark: str = "",
    **extra: Any,
) -> dict[str, Any]:
    entry = {
        "id": _next_id(ledger), "样本编号": sample_no, "保管组": group,
        "原保管组": previous, "经办人": operator, "动作": action,
        "授权联": link, "备注": remark, "status": status, "pending": status == PENDING,
        "abnormal": False, "voided": False,
    }
    entry.update(extra)
    return entry


class SampleService(BaseModuleService):
    MODULE = "sample"
    EDIT_MODULES = (LEDGER,)
    ENTITY = "样本"
    OPERATION_TERM = "样本确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["样本编号", "样本类型", "采集日期", "保存条件", "负责人", "附注", "保管组"]
    REQUIRED_FIELDS = ["样本编号", "样本类型", "采集日期"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {
        "样本确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回",
        }
    NEGATIVE_ACTIONS = ["撤回记录"]

    # ---- 样本登记：登记即由登记组受理，并发一份保管授权联 -------------------

    def _create_entry(self, values, *, group=None, operator=None):
        missing = self._missing(values)
        if missing:
            return None, missing
        holder = group or _row_text(values, "保管组") or _row_text(values, "负责人")
        if not holder:
            return None, ["缺少保管组，无法登记保管归属"]
        sample_no = _row_text(values, "样本编号")
        if sample_record(sample_no):
            return None, [f"样本编号 {sample_no} 已存在，不能重复登记"]
        entry = self._append(values, store.rows(self.MODULE))
        entry["保管组"] = holder
        entry["保管授权"] = f"CUST-{sample_no}"
        ledger = ledger_rows()
        _append_active(ledger, _ledger_row(
            ledger, sample_no=sample_no, group=holder, previous="",
            operator=operator or holder, action="登记受理",
            link=entry["保管授权"], status=ACTIVE, accept_time=stamp(),
        ))
        self.after_create(entry)
        return entry, []

    # ---- 动作：样本确认按当前保管组核验，交接动作走保管流程 ------------------

    def _run_action(self, entry_id, action, *, group=None, operator=None, values=None):
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action in START_ALIASES:
            return self._start_from_row(entry, group=group, operator=operator, values=values or {})
        if action in RECEIVE_ALIASES:
            return self._receive_from_row(entry, group=group, operator=operator, values=values or {})
        if action in CANCEL_ALIASES:
            return self._cancel_from_row(entry, group=group, operator=operator, values=values or {})
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        sample_no = _row_text(entry, "样本编号")
        current = effective_custody(ledger_rows(), sample_no)
        if current and group and _row_text(current, "保管组") != group:
            return None, (
                f"样本 {sample_no} 的保管权已转交 {current.get('保管组')}，"
                f"{group} 不再具备办理资格"
            )
        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        self.after_action(entry, action)
        return entry, f"{self.ENTITY}已{action}"

    def permissions(self, sample_no: str, group: str | None = None) -> dict[str, Any]:
        """某一行样本对当前身份的可办理动作；只用来让界面按钮和行为一致。"""
        ledger = store.rows(LEDGER)
        current = effective_custody(ledger, sample_no)
        current_group = _row_text(current or {}, "保管组")
        pending = pending_transfer(ledger, sample_no)
        caller = str(group or current_group)
        is_current = caller == current_group and bool(current_group)
        return {
            "样本编号": sample_no,
            "当前保管组": current_group or None,
            "保管授权联": row_link(current),
            "可办理": is_current,
            "只读": bool(caller and not is_current),
            "可发起交接": is_current and pending is None,
            "待签收交接": pending,
            "可签收": bool(pending) and _row_text(pending, "保管组") == caller,
            "可取消移交": bool(pending) and _row_text(pending, "原保管组") == caller,
            "可查看": caller in custody_groups(ledger, sample_no),
            "可查看台账": caller in custody_groups(ledger, sample_no),
        }

    def list_entries(self, *, filters=None, keyword=None, status=None, page=1, size=20,
                     group: str | None = None):
        """查询样本清单；带上保管组时可以顺带标出只读记录（已移交的旧记录）。"""
        rows, total = super().list_entries(
            filters=filters, keyword=keyword, status=status, page=page, size=size)
        if not group:
            return rows, total
        ledger = store.rows(LEDGER)
        items = []
        for row in rows:
            sample_no = _row_text(row, "样本编号")
            current = effective_custody(ledger, sample_no)
            current_group = _row_text(current or {}, "保管组")
            groups = custody_groups(ledger, sample_no)
            item = dict(row)
            item["有效保管组"] = current_group
            # 已登记的样本，换组后旧组只能查看；没有归属记录的历史样例不设限。
            item["只读"] = bool(current_group) and current_group != group
            item["可办理"] = bool(current_group) and current_group == group
            item["可查看"] = not groups or group in groups
            items.append(item)
        return items, total

    def domain_snapshot(self) -> dict[str, Any]:
        snap = super().domain_snapshot()
        ledger = ledger_rows()
        snap["有效保管组"] = len([
            row for row in ledger
            if row.get("status") in (ACTIVE, RECEIVED) and not row.get("voided")
        ])
        snap["待签收"] = sum(1 for row in ledger if row.get("status") == PENDING)
        return snap

    # ---- 保管交接 -------------------------------------------------------

    def _conflict(self, sample_no: str) -> str | None:
        pending = pending_transfer(ledger_rows(), sample_no)
        if pending:
            return (
                f"样本 {sample_no} 已有 {pending.get('保管组')} 的交接在待签收，"
                "同一时点不能同时生效两个保管组"
            )
        return None

    def transfer_custody(
        self,
        sample_no: str,
        *,
        to_group: str,
        group: str | None,
        operator: str | None,
        remark: str = "",
        idempotency_key: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        sample_no = str(sample_no or "").strip()
        to_group = str(to_group or "").strip()
        if not sample_no or not to_group:
            return None, "样本编号和接收组不能为空"
        with store.edit_many(LEDGER, "sample"):
            ledger = ledger_rows()
            sample = sample_record(sample_no)
            if sample is None:
                return None, f"样本 {sample_no} 不存在或尚未登记"
            if idempotency_key:
                replay = next(
                    (row for row in ledger
                     if row.get("动作") == TRANSFER_START
                     and row.get("幂等键") == idempotency_key),
                    None,
                )
                if replay:
                    return replay, f"交接已由 {replay.get('原保管组')} 发起，等待 {to_group} 签收"
            current = effective_custody(ledger, sample_no)
            from_group = _row_text(current or {}, "保管组")
            if not from_group:
                return None, f"样本 {sample_no} 还没有登记保管归属"
            caller = group or from_group
            if caller != from_group:
                return None, (
                    f"样本 {sample_no} 的保管权已转交 {from_group}，"
                    f"{caller} 不再具备办理资格，只能查看历史记录"
                )
            conflict = self._conflict(sample_no)
            if conflict:
                return None, conflict
            if to_group == from_group:
                return None, f"样本 {sample_no} 已在 {from_group} 保管，不能转交给自己"
            entry = _ledger_row(
                ledger, sample_no=sample_no, group=to_group, previous=from_group,
                operator=operator or from_group, action=TRANSFER_START,
                link="", status=PENDING, remark=remark,
                发起时间=stamp(), 签收时间="",
            )
            if idempotency_key:
                entry["幂等键"] = idempotency_key
            ledger.append(entry)
            return entry, f"样本 {sample_no} 的保管权已从 {from_group} 发起移交到 {to_group}，等待签收"

    def receive_custody(
        self,
        transaction_id: int,
        *,
        group: str | None,
        operator: str | None,
        checked_specimen: bool = True,
        remark: str = "",
    ) -> tuple[dict[str, Any] | None, str]:
        """接收组核查实际标本后签收；并发签收只有第一个能改变归属。"""
        with store.edit_many(LEDGER, "sample"):
            ledger = ledger_rows()
            entry = next((row for row in ledger if row.get("id") == transaction_id), None)
            if entry is None:
                return None, f"保管交接 {transaction_id} 不存在或已归档"
            if entry.get("动作") != TRANSFER_START:
                return None, f"保管交接 {transaction_id} 不是待签收的移交"
            if entry.get("status") != PENDING:
                return None, (
                    f"样本 {entry.get('样本编号')} 的移交已由 "
                    f"{entry.get('保管组')} 签收（{entry.get('status')}），不能重复受理"
                )
            if not checked_specimen:
                return None, f"样本 {entry.get('样本编号')} 须先核查实际标本才能签收"
            to_group = _row_text(entry, "保管组")
            if group and group != to_group:
                return None, f"只有接收组 {to_group} 可以签收，{group} 无权办理"
            current = effective_custody(ledger, _row_text(entry, "样本编号"))
            if current is None or _row_text(current, "保管组") != _row_text(entry, "原保管组"):
                return None, (
                    f"样本 {entry.get('样本编号')} 的保管权已变更，"
                    f"不能再由 {entry.get('原保管组')} 发起移交"
                )
            now = stamp()
            link = f"CUST-{entry.get('样本编号')}-{entry['id']}"
            entry["status"] = RECEIVED
            entry["pending"] = False
            entry["签收时间"] = now
            entry["生效时间"] = now
            entry["授权联"] = link
            entry["核查标本"] = True
            entry["经办人"] = operator or to_group
            sample = sample_record(_row_text(entry, "样本编号"))
            if sample is not None:
                sample["保管组"] = to_group
            _append_active(ledger, _ledger_row(
                ledger, sample_no=_row_text(entry, "样本编号"), group=to_group,
                previous=_row_text(entry, "原保管组"), operator=operator or to_group,
                action="签收移交", link=link, status=RECEIVED,
                accept_time=now, 备注=remark, 来源交接=transaction_id,
            ))
            return entry, f"{to_group} 已签收样本 {entry.get('样本编号')}，保管权已生效"

    def cancel_custody(
        self,
        transaction_id: int,
        *,
        group: str | None,
        operator: str | None,
        remark: str = "",
    ) -> tuple[dict[str, Any] | None, str]:
        with store.edit_many(LEDGER):
            ledger = ledger_rows()
            entry = next((row for row in ledger if row.get("id") == transaction_id), None)
            if entry is None or entry.get("动作") != TRANSFER_START:
                return None, f"保管交接 {transaction_id} 不存在或不可取消"
            if entry.get("status") != PENDING:
                return None, f"保管交接 {transaction_id} 已{entry.get('status')}，只能查看，不能取消"
            if group and group != _row_text(entry, "原保管组"):
                return None, f"只有原保管组 {entry.get('原保管组')} 可以取消移交"
            entry["status"] = CANCELLED
            entry["pending"] = False
            entry["撤回时间"] = stamp()
            entry["备注"] = remark or entry.get("备注", "")
            return entry, f"样本 {entry.get('样本编号')} 的移交已取消，原保管组继续保管"

    # ---- 通用动作到交接流程的适配 ----------------------------------------

    def _start_from_row(self, entry, *, group, operator, values):
        to_group = str(values.get("接收组") or values.get("to_group") or "").strip()
        sample_no = _row_text(entry, "样本编号")
        transaction, message = self.transfer_custody(
            sample_no, to_group=to_group, group=group, operator=operator,
            remark=str(values.get("备注") or ""),
            idempotency_key=str(values.get("幂等键") or "") or None,
        )
        if transaction is None:
            return None, message
        return store.find(self.MODULE, entry["id"]), message

    def _receive_from_row(self, entry, *, group, operator, values):
        sample_no = _row_text(entry, "样本编号")
        pending = pending_transfer(ledger_rows(), sample_no)
        if pending is None:
            return None, f"样本 {sample_no} 没有待签收的保管交接"
        transaction, message = self.receive_custody(
            int(pending["id"]), group=group, operator=operator,
            checked_specimen=bool(values.get("核查标本", True)),
            remark=str(values.get("备注") or ""),
        )
        if transaction is None:
            return None, message
        return store.find(self.MODULE, entry["id"]), message

    def _cancel_from_row(self, entry, *, group, operator, values):
        sample_no = _row_text(entry, "样本编号")
        pending = pending_transfer(ledger_rows(), sample_no)
        if pending is None:
            return None, f"样本 {sample_no} 没有待签收的保管交接"
        transaction, message = self.cancel_custody(
            int(pending["id"]), group=group, operator=operator,
            remark=str(values.get("备注") or ""),
        )
        if transaction is None:
            return None, message
        return store.find(self.MODULE, entry["id"]), message

    # ---- 样本交接台账 ---------------------------------------------------

    def custody_ledger(
        self,
        sample_no: str | None = None,
        *,
        group: str | None = None,
        history: bool = False,
        page: int = 1,
        size: int = 50,
    ) -> dict[str, Any]:
        ledger = list(ledger_rows())
        if sample_no:
            ledger = [row for row in ledger if _row_text(row, "样本编号") == str(sample_no)]
        if not history:
            ledger = [row for row in ledger if not row.get("voided")]
        items = []
        for row in ledger:
            sample_no_row = _row_text(row, "样本编号")
            current = effective_custody(ledger_rows(), sample_no_row)
            current_group = _row_text(current or {}, "保管组")
            groups = custody_groups(ledger_rows(), sample_no_row)
            transfer_done = row.get("status") in (RECEIVED, SUPERSEDED, CANCELLED)
            # 标本领用是流水，不承载交接办理；旧组的交接行只读。
            usage = row.get("动作") == "标本领用" or bool(row.get("回执号"))
            item = dict(row)
            item["有效保管组"] = current_group
            item["可查看"] = bool(not group or group in groups)
            item["可办理"] = bool(
                (not group or group == current_group) and not transfer_done and not usage
            )
            item["只读"] = bool((group and group != current_group) or usage)
            items.append(item)
        total = len(items)
        start = (page - 1) * size
        current = effective_custody(ledger_rows(), str(sample_no)) if sample_no else None
        return {
            "items": items[start:start + size], "total": total, "page": page,
            "size": size,
            "样本编号": sample_no,
            "当前保管组": _row_text(current or {}, "保管组") or None,
            "保管授权联": row_link(current),
        }

    def transfer_options(self, sample_no: str, *, group: str | None = None) -> dict[str, Any]:
        """有效保管组、能否由当前组发起交接，以及可用的保管授权联。"""
        sample_no = str(sample_no or "").strip()
        ledger = ledger_rows()
        current = effective_custody(ledger, sample_no)
        pending = pending_transfer(ledger, sample_no)
        caller = str(group or _row_text(current or {}, "保管组"))
        can_transfer = bool(current and _row_text(current, "保管组") == caller and not pending)
        reason = ""
        if sample_record(sample_no) is None:
            reason = f"样本 {sample_no} 不存在或尚未登记"
        elif not current:
            reason = f"样本 {sample_no} 还没有登记保管归属"
        elif _row_text(current, "保管组") != caller:
            reason = f"保管权已转交 {current.get('保管组')}，{caller} 不再具备办理资格"
        elif pending:
            reason = f"等待 {pending.get('保管组')} 签收，同一时点不能同时生效两个保管组"
        return {
            "样本编号": sample_no,
            "当前保管组": _row_text(current or {}, "保管组") or None,
            "保管授权联": row_link(current),
            "可发起交接": can_transfer, "说明": reason,
            "待签收交接": pending,
            "交接参与组": custody_groups(ledger, sample_no),
        }


def row_link(row: dict[str, Any] | None) -> str | None:
    """一条有效归属记录给出的保管授权联。"""
    return _row_text(row or {}, "授权联") or None
