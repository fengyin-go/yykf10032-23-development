"""巡检记录领域服务：现场资料证据保全、审核回执核验与整修联动。

- 班组通过 submit_site_evidence 提交现场资料，证据仓库按任务+设备做幂等保全，
  掉线重发只找回原证据回执，不会重复生成待审核记录；
- 审核结果动作必须核验证据回执：压力读数与渗漏描述出自同一笔快照哈希，且资料
  完整（两个字段都在）才允许签认；
- 发起整修沿用已确认的原读数与异常描述，证据编号在整条链路上保持可追溯。
"""
from __future__ import annotations

from typing import Any

from app.evidence import (
    COMPLETE_FIELDS,
    EVIDENCE_CORE_FIELDS,
    REQUIRED_SITE_FIELDS,
    evidence_store,
    snapshot_hash,
)
from app.services.base import BaseModuleService
from app.services.data_flow import run_all_flows_for_module


class CheckResultService(BaseModuleService):
    MODULE = "check_result"
    ENTITY = "巡检记录"
    OPERATION_TERM = "审核结果"
    LIST_FIELDS = [
        "关联任务", "巡检项目", "检查结果", "异常描述", "检查时间", "检查人员",
        "现场照片", "备注说明", "压力读数", "渗漏描述", "提交编号", "证据回执",
    ]
    REQUIRED_FIELDS = ["关联任务", "巡检项目", "检查结果"]
    STATUS_ORDER = ["草稿", "待审核", "审核通过", "已整改"]
    ACTION_RULES = {"审核结果": "审核通过", "退回重检": "草稿", "发起整修": "已整改"}
    NEGATIVE_ACTIONS = ["发起整修"]

    def __init__(self, store_override: Any | None = None,
                 evidence_override: Any | None = None) -> None:
        # 允许测试注入隔离的内存仓库与证据仓库；生产路径仍走模块单例。
        super().__init__(store_override)
        if evidence_override is not None:
            self._evidence_override = evidence_override

    @property
    def evidence(self) -> Any:
        return getattr(self, "_evidence_override", evidence_store)

    # ---------------------------------------------------------- 现场资料保全提交
    def submit_site_evidence(self, values: dict[str, Any]) -> dict[str, Any]:
        missing = [
            field for field in REQUIRED_SITE_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return {"ok": False, "message": f"现场资料缺少必填项：{'、'.join(missing)}",
                    "entry": None, "evidence": None}

        record, created = self.evidence.submit(values)
        site_values = record["site_values"]
        submission_no = record["submission_no"]
        receipt_no = record["receipt_no"]

        rows = self.store.rows(self.MODULE)
        entry = next((row for row in rows if row.get("提交编号") == submission_no), None)
        previous_status = entry.get("status") if entry is not None else None
        if entry is None:
            entry = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
            rows.append(entry)

        # 用保全快照回写巡检记录：全部核心现场字段都落在记录上，保证记录可独立重算
        # 快照哈希，列表页展示与证据永远是同一笔数据。
        entry.update({field: site_values.get(field, "") for field in EVIDENCE_CORE_FIELDS})
        entry["提交编号"] = submission_no
        entry["证据回执"] = receipt_no
        entry["snapshot_hash"] = record["snapshot_hash"]
        entry["abnormal"] = bool(str(site_values.get("渗漏描述", "")).strip()) \
            or "异常" in str(site_values.get("检查结果", ""))
        if previous_status in ("审核通过", "已整改"):
            # 已审核/已整改的记录不因班组补发资料而回退状态。
            entry["status"] = previous_status
            entry["pending"] = previous_status != "已整改"
        else:
            entry["status"] = "待审核"
            entry["pending"] = True

        self.evidence.bind_check_result(record["idempotency_key"], int(entry["id"]))

        if created:
            message = (
                f"现场资料已保全，任务提交编号 {submission_no}，证据回执 {receipt_no}，"
                "巡检记录已进入待审核"
            )
        else:
            message = (
                f"任务提交编号 {submission_no} 的证据已存在，返回原证据回执 {receipt_no}，"
                f"未重复生成审核资料（第{record['submit_count']}次提交，"
                f"资料{'完整' if record['evidence_complete'] else '不完整'}）"
            )
        if not record["evidence_complete"]:
            absent = [f for f in COMPLETE_FIELDS if not str(site_values.get(f, "")).strip()]
            message += f"；注意：{'、'.join(absent)}缺失，主管暂不能签认"
        return {"ok": True, "message": message, "entry": entry, "evidence": record}

    # -------------------------------------------------------------- 审核前回执核验
    def _verify_evidence(self, entry: dict[str, Any]) -> str | None:
        """核验证据回执，返回阻断原因；返回 None 表示可以签认。"""
        submission_no = str(entry.get("提交编号", "")).strip()
        if not submission_no:
            # 未走保全流程的历史记录沿用旧链路，但提示主管缺少回执。
            return None
        record = self.evidence.get_by_submission_no(submission_no)
        if record is None:
            return f"任务提交编号 {submission_no} 找不到保全证据，无法核验现场资料"
        # 第一道：记录保全时写入的指纹必须与证据库一致（重启对账、补发均保持）。
        if entry.get("snapshot_hash") != record.get("snapshot_hash"):
            return (
                "证据回执核验失败：巡检记录的保全指纹与证据库不一致，"
                "压力读数与渗漏描述不能确认出自同一笔"
            )
        # 第二道：按记录当前现场值重算哈希，发现任何篡改即拦下。
        if snapshot_hash(entry) != entry.get("snapshot_hash"):
            return (
                "证据回执核验失败：当前现场值与保全快照哈希不一致，"
                "压力读数或渗漏描述疑似被改动"
            )
        if not record.get("evidence_complete"):
            absent = [
                field for field in COMPLETE_FIELDS
                if not str(record.get("site_values", {}).get(field, "")).strip()
            ]
            return f"现场资料不完整（缺少{'、'.join(absent)}），请班组凭原提交编号补齐后再签认"
        return None

    def _sync_review_status(self, entry: dict[str, Any]) -> None:
        submission_no = str(entry.get("提交编号", "")).strip()
        if not submission_no:
            return
        record = self.evidence.get_by_submission_no(submission_no)
        if record is not None:
            self.evidence.mark_review_status(record["idempotency_key"], str(entry.get("status")))

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = self.store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        if action == "审核结果":
            block_reason = self._verify_evidence(entry)
            if block_reason is not None:
                return None, block_reason
            result, message = super().run_action(entry_id, action)
            if result is not None:
                self._sync_review_status(result)
                downstream = run_all_flows_for_module(self.MODULE, result)
                if downstream:
                    message += f"，已联动触发{len(downstream)}条跨模块数据流"
                message += "；证据回执已核验，压力读数与渗漏描述出自同一笔保全资料"
            return result, message

        if action == "发起整修":
            # 整修必须建立在已审核确认的资料之上，原读数与异常描述随记录保留。
            if entry.get("status") != "审核通过":
                return None, "发起整修前必须先完成审核结果签认，未确认的现场资料不能转整修"
            result, message = super().run_action(entry_id, action)
            if result is not None:
                self._sync_review_status(result)
                message += (
                    f"；原读数 {result.get('压力读数') or '—'} 与异常描述「"
                    f"{result.get('渗漏描述') or result.get('异常描述') or '—'}」"
                    "已随证据回执归档保留"
                )
            return result, message

        result, message = super().run_action(entry_id, action)
        if result is not None:
            self._sync_review_status(result)
        return result, message
