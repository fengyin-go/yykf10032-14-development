"""仪表抄录领域服务：审核联动能耗分析；支持批量审核、逐笔回执与改值续办。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.services.data_flow import run_all_flows_for_module
from app.store import store

# 改值续办时允许修正的字段，其余字段不接受覆盖
CORRECTABLE_FIELDS = ("上次读数", "本次读数", "异常标记", "备注说明")


def _parse_reading(value: Any) -> float | None:
    """把读数解析成数值；空串、非数值一律视为无效读数。"""
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def _fmt_usage(usage: float) -> float | int:
    """用量为整数时按整数展示，避免 18.0 这类噪音。"""
    return int(usage) if usage == int(usage) else usage


class MeterReadingService(BaseModuleService):
    MODULE = "meter_reading"
    ENTITY = "抄表单"
    OPERATION_TERM = "审核抄表"
    LIST_FIELDS = ["仪表编号", "安装位置", "上次读数", "本次读数", "抄录时间", "抄录人员", "异常标记", "备注说明"]
    REQUIRED_FIELDS = ["仪表编号", "安装位置", "上次读数"]
    STATUS_ORDER = ["草稿", "待审核", "已审核", "已存档"]
    ACTION_RULES = {"提交审核": "待审核", "审核抄表": "已审核", "退回重抄": "草稿", "存档记录": "已存档"}
    NEGATIVE_ACTIONS = ["退回重抄"]

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry, message = super().run_action(entry_id, action)
        if entry is not None and action == "审核抄表":
            downstream = run_all_flows_for_module(self.MODULE, entry)
            if downstream:
                message += f"，已联动触发{len(downstream)}条跨模块数据流"
        return entry, message

    # ======== 批量审核 ========

    def batch_review(self, batch_id: str, entry_ids: list[int]) -> tuple[list[dict[str, Any]], str]:
        """批量审核抄表：逐笔受理并出具回执。

        - 错误读数只拒绝本笔，不影响批内其他抄录；
        - 同一 batch_id 重发时，已受理成功项直接返回原回执，不重复受理、不重复联动；
        - 批内曾被拒绝的笔，重发时按当前读数重新校验（配合改值续办）。
        """
        batch_id = str(batch_id).strip()
        if not batch_id:
            return [], "批次号不能为空"
        batch = store.get_batch(batch_id)
        if batch is None:
            batch = store.save_batch(batch_id, {
                "batch_id": batch_id,
                "module": self.MODULE,
                "action": "审核抄表",
                "created_at": datetime.now().isoformat(timespec="seconds"),
                "receipts": {},
            })

        receipts: list[dict[str, Any]] = []
        accepted = rejected = duplicated = 0
        for entry_id in entry_ids:
            key = str(entry_id)
            existing = batch["receipts"].get(key)
            if existing and existing.get("result") == "accepted":
                # 幂等：成功项不重复受理，回执照原样返回，仅标记本次为重复提交
                receipts.append({**existing, "result": "duplicate",
                                 "message": f"{existing['message']}（本批次已受理，不重复处理）"})
                duplicated += 1
                continue
            receipt = self._review_one(batch_id, entry_id)
            batch["receipts"][key] = receipt
            receipts.append(receipt)
            if receipt["result"] == "accepted":
                accepted += 1
            else:
                rejected += 1

        message = f"批次 {batch_id} 审核完成：受理 {accepted} 笔、拒绝 {rejected} 笔"
        if duplicated:
            message += f"、重复提交 {duplicated} 笔（已受理项未重复处理）"
        return receipts, message

    def _review_one(self, batch_id: str, entry_id: int) -> dict[str, Any]:
        """审核批内单笔并出具回执；拒绝只影响本笔。"""
        now = datetime.now().isoformat(timespec="seconds")
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return {"entry_id": entry_id, "仪表编号": "", "result": "rejected",
                    "message": f"抄表单 {entry_id} 不存在或已归档", "用量": None,
                    "依据": None, "异常标记": "", "时间": now}

        meter_no = str(entry.get("仪表编号", ""))
        base = {"entry_id": entry_id, "仪表编号": meter_no,
                "异常标记": str(entry.get("异常标记", "")), "时间": now}

        # 无论本笔受理与否，都登记所属批次，详情页才能沿原批项改值续办
        entry["审核批次"] = batch_id

        status = str(entry.get("status", ""))
        if status == "已审核":
            return {**base, "result": "duplicate",
                    "message": f"抄表单 {entry_id} 此前已审核受理，不重复处理",
                    "用量": None, "依据": None}
        if status != "待审核":
            return {**base, "result": "rejected",
                    "message": f"抄表单 {entry_id} 当前状态为「{status}」，仅待审核可提交批量审核",
                    "用量": None, "依据": None}

        prev = _parse_reading(entry.get("上次读数"))
        curr = _parse_reading(entry.get("本次读数"))
        if prev is None or curr is None:
            return {**base, "result": "rejected",
                    "message": f"抄表单 {entry_id} 读数无效（上次/本次读数须为数值），本笔未受理",
                    "用量": None, "依据": None}
        if curr < prev:
            return {**base, "result": "rejected",
                    "message": (f"抄表单 {entry_id} 本次读数 {_fmt_usage(curr)} 小于上次读数 "
                                f"{_fmt_usage(prev)}，读数有误，本笔未受理"),
                    "用量": None, "依据": None}

        # 受理：审核批次已在上面登记（联动数据流会读取），走标准审核动作
        entry, action_message = self.run_action(entry_id, "审核抄表")
        usage = _fmt_usage(curr - prev)
        basis = {
            "抄表ID": entry_id,
            "批次": batch_id,
            "仪表编号": meter_no,
            "上次读数": str(entry.get("上次读数", "")),
            "本次读数": str(entry.get("本次读数", "")),
            "用量": usage,
            "抄录时间": str(entry.get("抄录时间", "")),
            "抄录人员": str(entry.get("抄录人员", "")),
        }
        return {**base, "result": "accepted",
                "message": f"抄表单 {entry_id} 已受理：{action_message}",
                "用量": usage, "依据": basis}

    def correct_and_review(
        self,
        entry_id: int,
        values: dict[str, Any],
        batch_id: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """抄表详情页改值续办：沿原批项修正读数后重新审核，出具新回执。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"抄表单 {entry_id} 不存在或已归档"
        if entry.get("status") != "待审核":
            return None, f"抄表单 {entry_id} 当前状态为「{entry.get('status')}」，不能改值续办"

        batch_id = (batch_id or "").strip() or str(entry.get("审核批次", "")).strip()
        if not batch_id:
            return None, f"抄表单 {entry_id} 没有关联的审核批次，无法沿原批项续办"
        batch = store.get_batch(batch_id)
        if batch is None:
            return None, f"批次 {batch_id} 不存在，无法续办"

        changed = [field for field in CORRECTABLE_FIELDS if field in values]
        for field in changed:
            entry[field] = values[field]

        receipt = self._review_one(batch_id, entry_id)
        batch["receipts"][str(entry_id)] = receipt
        if receipt["result"] == "accepted":
            return receipt, f"已沿批次 {batch_id} 改值续办，本笔受理成功"
        return receipt, f"已沿批次 {batch_id} 改值续办，本笔仍未受理：{receipt['message']}"
