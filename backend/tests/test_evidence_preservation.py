"""现场资料证据保全测试：覆盖提交编号、幂等重发、重启对账、回执核验与整修链路。

测试通过临时目录隔离证据落盘，并向服务注入独立内存仓库，模拟后端重启。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.evidence import EvidenceStore, idempotency_key, snapshot_hash, submission_no_for
from app.services.check_result import CheckResultService
from app.store import Store


PUMP_VALUES = {
    "关联任务": "EQUI-0009",
    "巡检设备": "EQUI-0009",
    "巡检项目": "冷却泵出口压力",
    "检查结果": "异常",
    "压力读数": "2.1",
    "渗漏描述": "密封圈处渗漏",
    "检查人员": "赵六",
    "检查时间": "2026-11-28",
    "备注说明": "泵房巡检",
}


@pytest.fixture()
def boot_factory(tmp_path: Path):
    """返回一个可反复调用的「后端启动」工厂：每次调用模拟一次进程重启。"""
    data_dir = tmp_path / "evidence"

    def _boot():
        evidence = EvidenceStore(str(data_dir))
        memory = Store()
        evidence.reconcile_into_store(memory)
        service = CheckResultService(store_override=memory, evidence_override=evidence)
        return evidence, memory, service

    return _boot


class TestEvidenceSubmission:
    def test_first_submission_persists_evidence_and_receipt(self, boot_factory):
        """首次提交生成任务提交编号与证据回执，并落盘、回写巡检记录。"""
        evidence, memory, service = boot_factory()
        result = service.submit_site_evidence(dict(PUMP_VALUES))

        assert result["ok"] is True
        record = result["evidence"]
        entry = result["entry"]
        assert record["submission_no"].startswith("TJSB-")
        assert record["receipt_no"].startswith(record["submission_no"] + "#")
        assert entry["提交编号"] == record["submission_no"]
        assert entry["证据回执"] == record["receipt_no"]
        assert entry["压力读数"] == "2.1"
        assert entry["渗漏描述"] == "密封圈处渗漏"
        assert entry["status"] == "待审核"
        # 落盘文件确实生成，现场资料持久保存。
        assert (Path(evidence.data_dir) / "evidence.json").exists()

    def test_missing_required_field_rejected(self, boot_factory):
        """缺少关联任务/巡检设备/压力读数等必填项时拒绝保全。"""
        _, _, service = boot_factory()
        result = service.submit_site_evidence({"关联任务": "EQUI-0009"})
        assert result["ok"] is False
        assert "必填" in result["message"]

    def test_submission_no_is_stable_for_same_task_and_device(self):
        """同一任务+设备的提交编号由幂等键稳定派生，重算结果一致。"""
        key = idempotency_key(PUMP_VALUES)
        assert key == "check_result|EQUI-0009|EQUI-0009"
        assert submission_no_for(key) == submission_no_for(key)
        other = submission_no_for(idempotency_key({**PUMP_VALUES, "巡检设备": "EQUI-0010"}))
        assert other != submission_no_for(key)

    def test_hash_covers_pressure_and_leak_together(self):
        """压力与渗漏描述任一字段变化都会改变快照哈希（必须同笔）。"""
        base = snapshot_hash(PUMP_VALUES)
        assert snapshot_hash({**PUMP_VALUES, "压力读数": "2.2"}) != base
        assert snapshot_hash({**PUMP_VALUES, "渗漏描述": "法兰处渗漏"}) != base
        assert snapshot_hash(dict(PUMP_VALUES)) == base


class TestIdempotentResubmit:
    def test_resubmit_returns_original_receipt_without_second_review(self, boot_factory):
        """掉线重发同一份现场数据，只找回原回执，主管不会多领到一份审核。"""
        _, memory, service = boot_factory()
        first = service.submit_site_evidence(dict(PUMP_VALUES))
        before = len(memory.rows("check_result"))

        second = service.submit_site_evidence(dict(PUMP_VALUES))
        after = len(memory.rows("check_result"))

        assert after == before
        assert second["evidence"]["submission_no"] == first["evidence"]["submission_no"]
        assert second["evidence"]["receipt_no"] == first["evidence"]["receipt_no"]
        assert second["evidence"]["submit_count"] == 2
        assert second["entry"]["id"] == first["entry"]["id"]
        assert "已存在" in second["message"]

    def test_supplement_fills_missing_leak_under_same_receipt(self, boot_factory):
        """先交无渗漏描述的资料，再凭原任务+设备补发，补齐到同一笔证据。"""
        _, memory, service = boot_factory()
        incomplete = {k: v for k, v in PUMP_VALUES.items() if k != "渗漏描述"}
        first = service.submit_site_evidence(incomplete)
        assert first["evidence"]["evidence_complete"] is False

        supplemented = service.submit_site_evidence(dict(PUMP_VALUES))
        assert supplemented["evidence"]["evidence_complete"] is True
        assert supplemented["evidence"]["submission_no"] == first["evidence"]["submission_no"]
        assert supplemented["evidence"]["submit_count"] == 2
        # 仍是同一条巡检记录，没有产生第二份待审核资料。
        assert supplemented["entry"]["id"] == first["entry"]["id"]
        assert len(memory.rows("check_result")) == 9


class TestRestartRecovery:
    def test_restart_recovers_pending_evidence_by_submission_no(self, boot_factory):
        """后端重启后能用任务提交编号找回原证据，待审核资料原样重建。"""
        evidence, _, service = boot_factory()
        result = service.submit_site_evidence(dict(PUMP_VALUES))
        submission_no = result["evidence"]["submission_no"]
        entry_id = result["entry"]["id"]

        evidence_2, memory_2, _ = boot_factory()
        recovered = evidence_2.get_by_submission_no(submission_no)
        assert recovered is not None
        rows = [r for r in memory_2.rows("check_result") if r.get("提交编号") == submission_no]
        assert len(rows) == 1
        assert rows[0]["id"] == entry_id
        assert rows[0]["压力读数"] == "2.1"
        assert rows[0]["渗漏描述"] == "密封圈处渗漏"
        assert rows[0]["snapshot_hash"] == recovered["snapshot_hash"]

    def test_restart_keeps_review_and_rework_status(self, boot_factory):
        """审核通过/已整改状态随证据持久化，重启不回退、读数不丢。"""
        _, _, service = boot_factory()
        result = service.submit_site_evidence(dict(PUMP_VALUES))
        entry_id = result["entry"]["id"]
        service.run_action(entry_id, "审核结果")
        service.run_action(entry_id, "发起整修")

        _, memory_2, _ = boot_factory()
        rebuilt = memory_2.find("check_result", entry_id)
        assert rebuilt["status"] == "已整改"
        assert rebuilt["pending"] is False
        assert rebuilt["压力读数"] == "2.1"
        assert rebuilt["渗漏描述"] == "密封圈处渗漏"

    def test_repeated_restarts_do_not_duplicate_rows(self, boot_factory):
        """多次重启对账不会重复生成巡检记录。"""
        _, memory_1, service = boot_factory()
        service.submit_site_evidence(dict(PUMP_VALUES))
        boot_factory()
        evidence_3, memory_3, _ = boot_factory()
        submissions = [
            r.get("提交编号") for r in memory_3.rows("check_result") if r.get("提交编号")
        ]
        assert len(submissions) == len(set(submissions)) == 1
        assert len(evidence_3.list_evidence()) == 1


class TestReviewEvidenceGate:
    def test_incomplete_site_data_cannot_be_signed(self, boot_factory):
        """主管未收到渗漏描述时不能签认。"""
        _, _, service = boot_factory()
        incomplete = {k: v for k, v in PUMP_VALUES.items() if k != "渗漏描述"}
        entry_id = service.submit_site_evidence(incomplete)["entry"]["id"]

        result, message = service.run_action(entry_id, "审核结果")
        assert result is None
        assert "渗漏描述" in message
        # 状态保持待审核。
        assert service.store.find("check_result", entry_id)["status"] == "待审核"

    def test_complete_data_passes_review_with_receipt_verification(self, boot_factory):
        """资料补齐后审核通过，回执核验确认压力与渗漏出自同一笔。"""
        _, _, service = boot_factory()
        entry_id = service.submit_site_evidence(dict(PUMP_VALUES))["entry"]["id"]
        result, message = service.run_action(entry_id, "审核结果")
        assert result["status"] == "审核通过"
        assert "同一笔" in message

    def test_tampered_reading_blocked_by_hash(self, boot_factory):
        """审核后篡改压力读数，再次签认会被快照哈希拦截。"""
        _, memory, service = boot_factory()
        entry_id = service.submit_site_evidence(dict(PUMP_VALUES))["entry"]["id"]
        service.run_action(entry_id, "审核结果")

        memory.find("check_result", entry_id)["压力读数"] = "9.9"
        result, message = service.run_action(entry_id, "审核结果")
        assert result is None
        assert "哈希" in message

    def test_review_status_synced_to_evidence(self, boot_factory):
        """审核处置同步进证据记录，供重启恢复。"""
        evidence, _, service = boot_factory()
        entry_id = service.submit_site_evidence(dict(PUMP_VALUES))["entry"]["id"]
        service.run_action(entry_id, "审核结果")
        record = evidence.list_evidence()[0]
        assert record["review_status"] == "审核通过"


class TestReworkFlow:
    def test_rework_requires_prior_approval(self, boot_factory):
        """未审核确认的现场资料不能直接发起整修。"""
        _, _, service = boot_factory()
        entry_id = service.submit_site_evidence(dict(PUMP_VALUES))["entry"]["id"]
        result, message = service.run_action(entry_id, "发起整修")
        assert result is None
        assert "审核结果签认" in message

    def test_rework_keeps_confirmed_readings(self, boot_factory):
        """发起整修后仍能看到被确认过的原读数与异常描述。"""
        _, _, service = boot_factory()
        entry_id = service.submit_site_evidence(dict(PUMP_VALUES))["entry"]["id"]
        service.run_action(entry_id, "审核结果")
        result, message = service.run_action(entry_id, "发起整修")

        assert result["status"] == "已整改"
        assert result["压力读数"] == "2.1"
        assert result["渗漏描述"] == "密封圈处渗漏"
        assert "2.1" in message and "密封圈处渗漏" in message


class TestLegacyCompatibility:
    def test_seed_records_without_receipt_keep_old_flow(self, boot_factory):
        """未走保全流程的历史种子记录仍可按原动作链路审核与整修。"""
        _, _, service = boot_factory()
        entry, _ = service.run_action(2, "审核结果")
        assert entry is not None and entry["status"] == "审核通过"
        entry, _ = service.run_action(3, "退回重检")
        assert entry["status"] == "草稿"

    def test_legacy_rework_seed_record(self, boot_factory):
        """种子已审核记录仍可发起整修（无回执时不启用新闸门）。"""
        _, _, service = boot_factory()
        entry, _ = service.run_action(3, "发起整修")
        assert entry["status"] == "已整改"
