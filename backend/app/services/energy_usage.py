"""能耗分析领域服务：签认时从批量回执固化抄表依据，迟到异常可接续跟进。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.services.data_flow import accepted_reading_basis


class EnergyUsageService(BaseModuleService):
    MODULE = "energy_usage"
    ENTITY = "能耗记录"
    OPERATION_TERM = "签认能耗"
    LIST_FIELDS = ["设备编号", "用电度数", "用气立方", "用水吨数", "统计区间", "记录人员", "同比变化", "备注说明"]
    REQUIRED_FIELDS = ["设备编号", "用电度数", "用气立方"]
    STATUS_ORDER = ["草稿", "待签认", "已签认", "已报审"]
    ACTION_RULES = {"签认能耗": "已签认", "申报异常": "待签认", "上报审核": "已报审"}
    NEGATIVE_ACTIONS = []

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry, message = super().run_action(entry_id, action)
        if entry is None:
            return entry, message

        if action == "签认能耗":
            # 从批量审核的逐笔回执读取受理后的抄表依据并固化，
            # 此后即使发生迟到异常，已签认用量仍能查回当时的依据。
            basis = accepted_reading_basis(entry.get("设备编号"))
            entry["签认依据"] = basis
            entry["签认时间"] = datetime.now().isoformat(timespec="seconds")
            if basis:
                usages = "、".join(f"{item.get('用量')}度" for item in basis)
                message += f"，已固化{len(basis)}条受理抄表依据（用量 {usages}）"
            open_followups = [
                item for item in entry.get("异常跟进", [])
                if item.get("状态") == "待处理"
            ]
            if open_followups:
                message += (f"；本期尚有{len(open_followups)}条迟到异常更正待跟进，"
                            "可继续处理当前签认，或申报异常接下本期更正")
        elif action == "申报异常":
            # 主管接下本期更正：待处理的迟到异常跟进转入跟进中
            followups = entry.get("异常跟进", [])
            taken = 0
            for item in followups:
                if item.get("状态") == "待处理":
                    item["状态"] = "跟进中"
                    taken += 1
            if taken:
                message += f"，已接下{taken}条本期迟到异常更正"
        return entry, message
