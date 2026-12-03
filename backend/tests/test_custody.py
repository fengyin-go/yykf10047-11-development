"""保管交接与标本受理的回归测试：每个用例一份独立 SQLite 快照。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import store as store_module  # noqa: E402
from app.services import SERVICES  # noqa: E402


@pytest.fixture()
def workbench(tmp_path, monkeypatch):
    """用临时库重建 Store 实例，避免用例之间互相污染。"""
    fresh = store_module.Store(tmp_path / "case.sqlite3")
    monkeypatch.setattr(store_module, "store", fresh)
    # 各服务模块在导入时已经绑定了 store 名字，测试期间重新绑定。
    import app.services.base as base
    import app.services.sample as sample_module
    import app.services.specimen as specimen_module
    monkeypatch.setattr(base, "store", fresh)
    monkeypatch.setattr(sample_module, "store", fresh)
    monkeypatch.setattr(specimen_module, "store", fresh)
    return fresh


@pytest.fixture()
def sample(workbench):
    return SERVICES["sample"]


@pytest.fixture()
def specimen(workbench):
    return SERVICES["specimen"]


def register(sample, sample_no="A-19"):
    entry, missing = sample.create_entry(
        {"样本编号": sample_no, "样本类型": "血清", "采集日期": "2026-05-01"},
        group="甲组", operator="张工")
    assert entry is not None, missing
    return entry


def handover(sample, sample_no="A-19", to_group="乙组"):
    transaction, message = sample.transfer_custody(
        sample_no, to_group=to_group, group="甲组", operator="张工")
    assert transaction is not None, message
    return transaction


def make_specimen(specimen, sample_no, specimen_no, link, group, operator="张工"):
    entry, missing = specimen.create_entry(
        {"标本编号": specimen_no, "来源样本": sample_no, "制作方法": "石蜡切片",
         "保管授权联": link},
        group=group, operator=operator)
    return entry, missing


class TestCustodyHandover:
    def test_single_effective_group_per_sample(self, sample):
        register(sample)
        transaction = handover(sample)
        assert sample.receive_custody(
            transaction["id"], group="乙组", operator="李工")[0] is not None
        ledger = sample.custody_ledger("A-19")
        active = [row for row in ledger["items"] if row["status"] == "已签收"]
        assert len(active) == 1
        assert ledger["当前保管组"] == "乙组"
        assert active[0]["授权联"] == "CUST-A-19-2"

    def test_pending_transfer_blocks_second_handover(self, sample):
        register(sample)
        handover(sample)
        again, message = sample.transfer_custody(
            "A-19", to_group="丙组", group="甲组", operator="张工")
        assert again is None
        assert "同一时点" in message

    def test_only_receiving_group_can_sign(self, sample):
        register(sample)
        transaction = handover(sample)
        result, message = sample.receive_custody(
            transaction["id"], group="甲组", operator="张工")
        assert result is None
        assert "只有接收组" in message

    def test_receiver_must_check_the_specimen(self, sample):
        register(sample)
        transaction = handover(sample)
        result, message = sample.receive_custody(
            transaction["id"], group="乙组", operator="李工", checked_specimen=False)
        assert result is None
        assert "核查实际标本" in message

    def test_concurrent_sign_off_only_one_wins(self, sample):
        register(sample)
        transaction = handover(sample)
        first = sample.receive_custody(
            transaction["id"], group="乙组", operator="李工")
        second = sample.receive_custody(
            transaction["id"], group="乙组", operator="王工")
        assert first[0] is not None
        assert second[0] is None
        assert sample.custody_ledger("A-19", history=True)["items"][-1]["status"] == "已签收"

    def test_cancelled_handover_keeps_original_group(self, sample):
        register(sample)
        transaction = handover(sample)
        cancelled, message = sample.cancel_custody(
            transaction["id"], group="甲组", operator="张工")
        assert cancelled is not None, message
        assert sample.transfer_options("A-19")["当前保管组"] == "甲组"
        assert sample.transfer_options("A-19")["可发起交接"] is True

    def test_old_group_read_only_after_receiving(self, sample):
        register(sample)
        transaction = handover(sample)
        sample.receive_custody(transaction["id"], group="乙组", operator="李工")
        old = sample.custody_ledger("A-19", group="甲组")["items"][0]
        new = sample.custody_ledger("A-19", group="乙组")["items"][0]
        assert old["只读"] is True and old["可查看"] is True
        assert new["只读"] is False

    def test_receiver_continues_handover_under_its_ownership(self, sample):
        register(sample)
        first = handover(sample)
        sample.receive_custody(first["id"], group="乙组", operator="李工")
        second, message = sample.transfer_custody(
            "A-19", to_group="丙组", group="乙组", operator="李工")
        assert second is not None, message
        stale, message = sample.transfer_custody(
            "A-19", to_group="丁组", group="甲组", operator="张工")
        assert stale is None and "不再具备办理资格" in message

    def test_idempotent_transfer_replay(self, sample):
        register(sample)
        first, message = sample.transfer_custody(
            "A-19", to_group="乙组", group="甲组", operator="张工",
            idempotency_key="transfer-a19")
        assert first is not None, message
        replay, message = sample.transfer_custody(
            "A-19", to_group="乙组", group="甲组", operator="张工",
            idempotency_key="transfer-a19")
        assert replay["id"] == first["id"]
        transfers = [
            row for row in sample.custody_ledger("A-19")["items"]
            if row["动作"] == "发起移交"
        ]
        assert len(transfers) == 1


class TestSpecimenAcceptance:
    def test_before_handover_original_group_can_make_specimen(self, sample, specimen):
        register(sample)
        entry, missing = make_specimen(specimen, "A-19", "SP-1", "CUST-A-19", "甲组")
        assert entry is not None, missing
        assert entry["领用组"] == "甲组"

    def test_late_submission_before_signoff_is_accepted_by_actual_holder(self, sample, specimen):
        # 签收前原组仍是有效保管组：迟到的提交按实际受理时的资格接收。
        register(sample)
        handover(sample)
        entry, missing = make_specimen(specimen, "A-19", "SP-2", "CUST-A-19", "甲组")
        assert entry is not None, missing
        assert entry["领用回执"]["领用组"] == "甲组"

    def test_late_submission_after_signoff_is_refused(self, sample, specimen):
        register(sample)
        transaction = handover(sample)
        sample.receive_custody(transaction["id"], group="乙组", operator="李工")
        entry, missing = make_specimen(specimen, "A-19", "SP-2", "CUST-A-19", "甲组")
        assert entry is None
        assert "授权联" in missing[0]
        refusal = specimen.receipts(sample_no="A-19")["items"][-1]
        assert refusal["受理结果"] == "已拒绝"
        assert "不一致" in refusal["拒绝原因"]

    def test_new_group_accepts_with_handover_link(self, sample, specimen):
        register(sample)
        transaction = handover(sample)
        sample.receive_custody(transaction["id"], group="乙组", operator="李工")
        link = sample.transfer_options("A-19")["保管授权联"]
        entry, missing = make_specimen(specimen, "A-19", "SP-3", link, "乙组", "李工")
        assert entry is not None, missing
        assert entry["领用组"] == "乙组"
        assert entry["来源保管组"] == "乙组"
        assert entry["保管授权联"] == link

    def test_stale_draft_confirm_is_refused(self, sample, specimen):
        register(sample)
        draft, _ = make_specimen(specimen, "A-19", "SP-4", "CUST-A-19", "甲组")
        transaction = handover(sample)
        sample.receive_custody(transaction["id"], group="乙组", operator="李工")
        entry, message = specimen.run_action(
            draft["id"], "标本确认", group="甲组", operator="张工",
            values={"保管授权联": "CUST-A-19"})
        assert entry is None
        assert "失去资格" in message or "不一致" in message

    def test_open_draft_needs_current_link_on_confirm(self, sample, specimen):
        register(sample)
        transaction = handover(sample)
        sample.receive_custody(transaction["id"], group="乙组", operator="李工")
        link = sample.transfer_options("A-19")["保管授权联"]
        draft, missing = make_specimen(specimen, "A-19", "SP-5", link, "乙组", "李工")
        assert draft is not None, missing
        entry, message = specimen.run_action(
            draft["id"], "标本确认", group="乙组", operator="李工",
            values={"保管授权联": link})
        assert entry is not None, message
        receipt = entry["领用回执"]
        assert receipt["受理结果"] == "已受理"
        assert receipt["领用组"] == "乙组"
        assert receipt["经办人"] == "李工"
        assert receipt["保管授权联"] == link

    def test_completed_specimen_keeps_original_trace(self, sample, specimen):
        register(sample)
        done, _ = make_specimen(specimen, "A-19", "SP-6", "CUST-A-19", "甲组")
        specimen.run_action(
            done["id"], "标本确认", group="甲组", operator="张工",
            values={"保管授权联": "CUST-A-19"})
        handover(sample)
        record = specimen.get_entry(done["id"])
        assert record["status"] == "已确认"
        assert record["来源样本"] == "A-19"
        assert record["领用组"] == "甲组"
        assert record["来源保管组"] == "甲组"
        assert record["保管授权联"] == "CUST-A-19"
        assert record["受理凭证"].startswith("RC-SP-6")

    def test_receipt_is_written_to_sample_ledger(self, sample, specimen):
        register(sample)
        make_specimen(specimen, "A-19", "SP-7", "CUST-A-19", "甲组")
        ledger = sample.custody_ledger("A-19")
        assert ledger["当前保管组"] == "甲组"
        receipts = specimen.receipts(sample_no="A-19")["items"]
        assert receipts[-1]["领用组"] == "甲组"
        assert receipts[-1]["保管授权联"] == "CUST-A-19"
        assert receipts[-1]["来源样本"] == "A-19"
        # 领用结果同步到样本交接台账，台账行只记录不可办理。
        usage = [row for row in ledger["items"] if row["动作"] == "标本领用"]
        assert len(usage) == 1
        assert usage[0]["标本编号"] == "SP-7"
        assert usage[0]["回执号"] == receipts[-1]["回执号"]
        assert usage[0]["可办理"] is False

    def test_both_groups_keep_their_own_receipts(self, sample, specimen):
        register(sample)
        before, _ = make_specimen(specimen, "A-19", "SP-8", "CUST-A-19", "甲组", "张工")
        transaction = handover(sample)
        sample.receive_custody(transaction["id"], group="乙组", operator="李工")
        link = sample.transfer_options("A-19")["保管授权联"]
        after, _ = make_specimen(specimen, "A-19", "SP-9", link, "乙组", "李工")
        assert before["领用回执"]["领用组"] == "甲组"
        assert after["领用回执"]["领用组"] == "乙组"
        receipts = specimen.receipts(sample_no="A-19")["items"]
        assert {(row["领用组"], row["经办人"]) for row in receipts} == {
            ("甲组", "张工"), ("乙组", "李工")}
