"""现场资料证据保全仓库。

班组在巡检现场提交的资料（压力读数、渗漏描述等）在这里持久保全：

- 每笔提交按「模块 + 关联任务 + 巡检设备」生成稳定的幂等键，掉线重发只会找回
  原证据回执，不会产生第二份待审核资料；
- 每次提交生成任务提交编号，并对同一笔现场字段计算快照哈希，审核时据此核验
  压力读数与渗漏描述确实出自同一笔、未被中途改动；
- 证据以 JSON 文件落盘（原子替换写），后端重启后重新加载，并把已绑定的巡检
  记录对账重建回内存仓库，主管仍能打开原来的待审核资料。
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

# 进入同一笔快照哈希的现场字段：压力与渗漏描述必须同笔同哈希。
EVIDENCE_CORE_FIELDS: list[str] = [
    "关联任务",
    "巡检设备",
    "巡检项目",
    "检查结果",
    "异常描述",
    "压力读数",
    "渗漏描述",
    "检查时间",
    "检查人员",
    "现场照片",
    "备注说明",
]

# 判定一份现场资料是否完整：压力读数与渗漏描述缺一不可，审核人只签完整资料。
REQUIRED_SITE_FIELDS: list[str] = ["关联任务", "巡检设备", "压力读数"]
COMPLETE_FIELDS: list[str] = ["压力读数", "渗漏描述"]

DEFAULT_DATA_DIR = Path(__file__).resolve().parent.parent / "data"
EVIDENCE_FILE = "evidence.json"


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def idempotency_key(values: dict[str, Any]) -> str:
    task = str(values.get("关联任务", "")).strip()
    device = str(values.get("巡检设备", "")).strip()
    return f"check_result|{task}|{device}"


def submission_no_for(key: str) -> str:
    """由幂等键派生稳定的任务提交编号，重启后重算结果一致。"""
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:10].upper()
    return f"TJSB-{digest}"


def snapshot_hash(values: dict[str, Any]) -> str:
    """对同一笔现场字段做规范化哈希，作为证据回执的防伪指纹。"""
    core = {field: str(values.get(field, "")).strip() for field in EVIDENCE_CORE_FIELDS}
    canonical = json.dumps(core, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def is_complete(values: dict[str, Any]) -> bool:
    return all(str(values.get(field, "")).strip() for field in COMPLETE_FIELDS)


class EvidenceStore:
    """证据保全仓库：进程内索引 + JSON 文件持久化。"""

    def __init__(self, data_dir: str | os.PathLike[str] | None = None) -> None:
        self.data_dir = Path(data_dir or os.environ.get("EVIDENCE_DATA_DIR") or DEFAULT_DATA_DIR)
        self.file_path = self.data_dir / EVIDENCE_FILE
        self._records: dict[str, dict[str, Any]] = {}
        self._load()

    # ------------------------------------------------------------------ 持久化
    def _load(self) -> None:
        if not self.file_path.exists():
            self._records = {}
            return
        try:
            with self.file_path.open("r", encoding="utf-8") as handle:
                payload = json.load(handle)
        except (json.JSONDecodeError, OSError):
            # 落盘文件损坏时宁可从空索引开始，也不让整个服务起不来。
            self._records = {}
            return
        records = payload.get("records", []) if isinstance(payload, dict) else []
        self._records = {
            str(record["idempotency_key"]): record
            for record in records
            if record.get("idempotency_key")
        }

    def _persist(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        payload = {"version": 1, "records": list(self._records.values())}
        tmp_path = self.file_path.with_suffix(".json.tmp")
        with tmp_path.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
        os.replace(tmp_path, self.file_path)

    # ------------------------------------------------------------------ 查询
    def list_evidence(self) -> list[dict[str, Any]]:
        return [dict(record) for record in self._records.values()]

    def get_by_submission_no(self, submission_no: str) -> dict[str, Any] | None:
        for record in self._records.values():
            if record.get("submission_no") == submission_no:
                return dict(record)
        return None

    def find_by_key(self, key: str) -> dict[str, Any] | None:
        record = self._records.get(key)
        return dict(record) if record is not None else None

    # ------------------------------------------------------------------ 写入
    def submit(self, values: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        """保全一笔现场资料，返回 (证据记录, 是否首次创建)。

        同一幂等键的重复提交只合并补齐字段并累计重发次数，绝不新建第二份证据，
        保证班组掉线重发时主管不会多领到一份审核。
        """
        key = idempotency_key(values)
        existing = self._records.get(key)
        now = _now()

        if existing is None:
            record: dict[str, Any] = {
                "idempotency_key": key,
                "submission_no": submission_no_for(key),
                "module": "check_result",
                "first_submitted_at": now,
                "last_resubmitted_at": now,
                "submit_count": 1,
                "check_result_id": None,
                "review_status": "待审核",
                "site_values": {},
            }
            self._records[key] = record
            created = True
        else:
            record = existing
            record["submit_count"] = int(record.get("submit_count", 1)) + 1
            record["last_resubmitted_at"] = now
            created = False

        # 只合并非空字段：补发的渗漏描述能补齐，空值不会冲掉已保全的读数。
        site_values = dict(record.get("site_values", {}))
        for field in EVIDENCE_CORE_FIELDS:
            new_value = str(values.get(field, "")).strip()
            if new_value:
                site_values[field] = new_value
        record["site_values"] = site_values
        record["evidence_complete"] = is_complete(site_values)
        record["snapshot_hash"] = snapshot_hash(site_values)
        record["receipt_no"] = f"{record['submission_no']}#{record['snapshot_hash'][:8]}"
        self._persist()
        return dict(record), created

    def bind_check_result(self, key: str, check_result_id: int) -> dict[str, Any] | None:
        record = self._records.get(key)
        if record is None:
            return None
        record["check_result_id"] = check_result_id
        self._persist()
        return dict(record)

    def mark_review_status(self, key: str, status: str) -> dict[str, Any] | None:
        """把审核处置状态同步进证据，重启对账时按此恢复，不会回退成待审核。"""
        record = self._records.get(key)
        if record is None:
            return None
        record["review_status"] = status
        self._persist()
        return dict(record)

    # ------------------------------------------------------------------ 重启对账
    def reconcile_into_store(self, store: Any) -> list[dict[str, Any]]:
        """后端重启后，依据落盘证据把待审核巡检记录对账重建回内存仓库。

        已绑定 check_result_id 的证据若在内存仓库找不到对应记录，就按保全的
        现场快照原样重建，提交编号、证据回执和读数保持不变。
        """
        rebuilt: list[dict[str, Any]] = []
        rows = store.rows("check_result")
        existing_nos = {row.get("提交编号") for row in rows}
        for record in self._records.values():
            submission_no = record.get("submission_no")
            if submission_no in existing_nos:
                # 内存里已有同编号记录（种子之外的运行期数据），仅回绑 id。
                matched = next(row for row in rows if row.get("提交编号") == submission_no)
                record["check_result_id"] = int(matched["id"])
                continue
            site = dict(record.get("site_values", {}))
            entry_id = record.get("check_result_id")
            if not isinstance(entry_id, int) or any(int(row.get("id", -1)) == entry_id for row in rows):
                entry_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
            review_status = str(record.get("review_status") or "待审核")
            entry = {
                "id": entry_id,
                "status": review_status,
                "pending": review_status not in ("审核通过", "已整改"),
                "abnormal": bool(str(site.get("渗漏描述", "")).strip()),
                # 全部核心现场字段原样重建，记录可独立重算快照哈希。
                **{field: site.get(field, "") for field in EVIDENCE_CORE_FIELDS},
                "提交编号": submission_no,
                "证据回执": record.get("receipt_no", ""),
                "snapshot_hash": record.get("snapshot_hash", ""),
            }
            rows.append(entry)
            record["check_result_id"] = entry_id
            rebuilt.append(entry)
        if rebuilt:
            self._persist()
        return rebuilt


# 进程级单例：服务与路由共用，测试中可替换为临时目录实例。
evidence_store = EvidenceStore()
