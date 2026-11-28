"""批量审核抄表验收测试：逐笔回执、错误隔离、幂等重发、迟到异常跟进、改值续办。

对应需求场景：同批 A 表 100→118、B 表读数填错、C 表附迟到异常三笔发起审核，
同时提交 C 表本期能耗签认；随后能耗分析核对 A 只有一次 18 度审核依据，
B 沿原批项改值续办，C 的异常从本期继续处理。
"""
from __future__ import annotations

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.seed import SEED_ROWS as _ORIGINAL_SEED
from app.store import store


def _reset():
    """重置业务数据与批次台账，保证用例隔离。"""
    store._tables = {
        name: [dict(row) for row in rows] for name, rows in _ORIGINAL_SEED.items()
    }
    store.reset_batches()


def _new_pending_reading(svc, **fields) -> dict:
    """登记一条抄表并置为待审核（模拟巡检员提交后等待批量审核）。"""
    values = {
        "仪表编号": "METE-9000",
        "安装位置": "测试区配电柜",
        "上次读数": "0",
        "本次读数": "0",
        "抄录时间": "2026-11-28",
        "抄录人员": "测试员",
        "异常标记": "",
        "备注说明": "",
    }
    values.update(fields)
    entry, missing = svc.create_entry(values)
    assert not missing
    entry["status"] = "待审核"
    return entry


def _meter_svc():
    from app.services import service_for
    return service_for("meter_reading")


def _energy_svc():
    from app.services import service_for
    return service_for("energy_usage")


def _prepare_abc():
    """按需求场景准备 A/B/C 三笔待审核抄表，返回 (a, b, c)。"""
    svc = _meter_svc()
    a = _new_pending_reading(svc, 仪表编号="ENER-0001", 上次读数="100", 本次读数="118")
    b = _new_pending_reading(svc, 仪表编号="ENER-0005", 上次读数="100", 本次读数="90")
    c = _new_pending_reading(svc, 仪表编号="ENER-0003", 上次读数="800", 本次读数="860",
                             异常标记="迟到异常：表计故障待查")
    return a, b, c


# ============================================================
# 批量审核：逐笔回执与错误隔离
# ============================================================
class TestBatchReviewReceipts:
    def test_batch_review_issues_per_item_receipts(self):
        """同批三笔：A 受理 18 度、B 读数错误被拒、C 受理，逐笔回执互不阻塞"""
        _reset()
        a, b, c = _prepare_abc()
        svc = _meter_svc()
        receipts, message = svc.batch_review("BATCH-2026-11", [a["id"], b["id"], c["id"]])

        assert len(receipts) == 3
        by_id = {r["entry_id"]: r for r in receipts}

        # A：受理，用量 118-100=18
        assert by_id[a["id"]]["result"] == "accepted"
        assert by_id[a["id"]]["用量"] == 18
        assert by_id[a["id"]]["依据"]["批次"] == "BATCH-2026-11"

        # B：本次读数 90 < 上次 100，只挡住本笔
        assert by_id[b["id"]]["result"] == "rejected"
        assert "读数" in by_id[b["id"]]["message"]

        # C：受理（异常标记不影响受理，异常走联动跟进）
        assert by_id[c["id"]]["result"] == "accepted"
        assert by_id[c["id"]]["用量"] == 60

        # 状态核验：A/C 已审核，B 仍待审核
        assert store.find("meter_reading", a["id"])["status"] == "已审核"
        assert store.find("meter_reading", b["id"])["status"] == "待审核"
        assert store.find("meter_reading", c["id"])["status"] == "已审核"
        assert "受理 2 笔" in message and "拒绝 1 笔" in message

    def test_invalid_reading_blocks_only_itself(self):
        """错误读数只挡住本笔，其他有效抄录仍可审核"""
        _reset()
        a, b, c = _prepare_abc()
        svc = _meter_svc()
        receipts, _ = svc.batch_review("BATCH-ISO", [b["id"], a["id"]])
        results = {r["entry_id"]: r["result"] for r in receipts}
        assert results[b["id"]] == "rejected"
        assert results[a["id"]] == "accepted"

    def test_missing_entry_rejected_without_blocking(self):
        """批内混入不存在的单号只拒绝该笔"""
        _reset()
        a, _, _ = _prepare_abc()
        svc = _meter_svc()
        receipts, _ = svc.batch_review("BATCH-MISS", [9999, a["id"]])
        results = {r["entry_id"]: r["result"] for r in receipts}
        assert results[9999] == "rejected"
        assert results[a["id"]] == "accepted"

    def test_empty_batch_id_rejected(self):
        _reset()
        svc = _meter_svc()
        receipts, message = svc.batch_review("  ", [1])
        assert receipts == []
        assert "批次号" in message


# ============================================================
# 幂等：收到部分回执后再发同一批，不得重复受理成功项
# ============================================================
class TestBatchIdempotency:
    def test_resend_same_batch_does_not_reaccept(self):
        """重发同批：成功项返回重复标记，不重复受理、不重复联动"""
        _reset()
        a, b, c = _prepare_abc()
        svc = _meter_svc()
        first, _ = svc.batch_review("BATCH-RE", [a["id"], b["id"], c["id"]])
        assert {r["entry_id"]: r["result"] for r in first} == {
            a["id"]: "accepted", b["id"]: "rejected", c["id"]: "accepted",
        }
        energy_count = len(store.rows("energy_usage"))

        second, message = svc.batch_review("BATCH-RE", [a["id"], b["id"], c["id"]])
        by_id = {r["entry_id"]: r for r in second}
        # 成功项不重复受理
        assert by_id[a["id"]]["result"] == "duplicate"
        assert by_id[c["id"]]["result"] == "duplicate"
        assert "不重复" in by_id[a["id"]]["message"]
        # 拒绝项重发时重新校验（仍未改值，保持拒绝）
        assert by_id[b["id"]]["result"] == "rejected"
        # 没有新增能耗联动产物
        assert len(store.rows("energy_usage")) == energy_count
        assert "重复提交 2 笔" in message

    def test_accepted_basis_stays_single_after_resend(self):
        """能耗分析核对：A 只有一次 18 度的审核依据，重发同批后仍只有一次"""
        _reset()
        from app.services.data_flow import accepted_reading_basis
        a, b, c = _prepare_abc()
        svc = _meter_svc()
        svc.batch_review("BATCH-A", [a["id"], b["id"], c["id"]])
        svc.batch_review("BATCH-A", [a["id"], b["id"], c["id"]])  # 重发同批

        basis = accepted_reading_basis("ENER-0001")
        assert len(basis) == 1
        assert basis[0]["用量"] == 18
        assert basis[0]["批次"] == "BATCH-A"

    def test_same_entry_in_two_batches_not_double_accepted(self):
        """同一笔跨批重发也不重复受理（状态已审核）"""
        _reset()
        a, _, _ = _prepare_abc()
        svc = _meter_svc()
        svc.batch_review("BATCH-1", [a["id"]])
        receipts, _ = svc.batch_review("BATCH-2", [a["id"]])
        assert receipts[0]["result"] == "duplicate"
        from app.services.data_flow import accepted_reading_basis
        assert len(accepted_reading_basis("ENER-0001")) == 1


# ============================================================
# 改值续办：B 在抄表详情页沿原批项改值后受理
# ============================================================
class TestCorrectAndReview:
    def test_correct_along_original_batch(self):
        """B 被拒后沿原批项改值续办，出具受理回执"""
        _reset()
        _, b, _ = _prepare_abc()
        svc = _meter_svc()
        svc.batch_review("BATCH-FIX", [b["id"]])

        receipt, message = svc.correct_and_review(b["id"], {"本次读数": "118"})
        assert receipt is not None and receipt["result"] == "accepted"
        assert receipt["用量"] == 18
        assert receipt["依据"]["批次"] == "BATCH-FIX"
        assert "改值续办" in message
        assert store.find("meter_reading", b["id"])["status"] == "已审核"

        # 批次回执已更新为受理
        batch = store.get_batch("BATCH-FIX")
        assert batch["receipts"][str(b["id"])]["result"] == "accepted"

    def test_correct_with_still_invalid_value(self):
        """改值后仍错误：本笔仍不受理，可再次续办"""
        _reset()
        _, b, _ = _prepare_abc()
        svc = _meter_svc()
        svc.batch_review("BATCH-FIX2", [b["id"]])
        receipt, _ = svc.correct_and_review(b["id"], {"本次读数": "80"})
        assert receipt["result"] == "rejected"
        assert store.find("meter_reading", b["id"])["status"] == "待审核"
        # 再次改对
        receipt, _ = svc.correct_and_review(b["id"], {"本次读数": "130"})
        assert receipt["result"] == "accepted"
        assert receipt["用量"] == 30

    def test_correct_requires_pending_status(self):
        """已审核的抄表不能改值续办"""
        _reset()
        a, _, _ = _prepare_abc()
        svc = _meter_svc()
        svc.batch_review("BATCH-FIX3", [a["id"]])
        receipt, message = svc.correct_and_review(a["id"], {"本次读数": "999"})
        assert receipt is None
        assert "不能改值续办" in message

    def test_correct_without_batch_rejected(self):
        """没有关联批次的抄表无法续办"""
        _reset()
        svc = _meter_svc()
        lone = _new_pending_reading(svc, 仪表编号="ENER-0002", 上次读数="1", 本次读数="2")
        receipt, message = svc.correct_and_review(lone["id"], {"本次读数": "3"})
        assert receipt is None
        assert "批次" in message


# ============================================================
# 迟到异常：能耗签认已提交，异常可跟进且依据可查回
# ============================================================
class TestLateExceptionFollowUp:
    def test_late_exception_after_signoff_keeps_basis(self):
        """C 表迟到异常到达时本期能耗已签认：已签认用量保留依据，异常挂跟进"""
        _reset()
        _, _, c = _prepare_abc()
        # 先提交 C 设备本期能耗签认（此时 C 表尚未受理，无依据可固化）
        energy_svc = _energy_svc()
        energy_entry, missing = energy_svc.create_entry({
            "设备编号": "ENER-0003", "用电度数": "60", "用气立方": "0",
            "用水吨数": "0", "统计区间": "2026-11", "记录人员": "能耗专员A",
            "同比变化": "+1%", "备注说明": "本期能耗",
        })
        assert not missing
        signed, sign_msg = energy_svc.run_action(energy_entry["id"], "签认能耗")
        assert signed["status"] == "已签认"
        assert signed["签认依据"] == []  # 签认时 C 表尚未受理

        # 批量审核走到 C 的迟到异常
        svc = _meter_svc()
        receipts, _ = svc.batch_review("BATCH-LATE", [c["id"]])
        assert receipts[0]["result"] == "accepted"

        # 已签认记录：状态与签认依据不被冲掉，异常以跟进形式挂上
        after = store.find("energy_usage", energy_entry["id"])
        assert after["status"] == "已签认"
        assert after["签认依据"] == []
        assert len(after["异常跟进"]) == 1
        follow = after["异常跟进"][0]
        assert follow["状态"] == "待处理"
        assert follow["批次"] == "BATCH-LATE"
        assert "表计故障" in follow["异常标记"]

    def test_supervisor_takes_over_correction(self):
        """主管接下本期更正：申报异常把待处理跟进转为跟进中，可继续签认"""
        _reset()
        _, _, c = _prepare_abc()
        energy_svc = _energy_svc()
        energy_entry, _ = energy_svc.create_entry({
            "设备编号": "ENER-0003", "用电度数": "60", "用气立方": "0",
            "用水吨数": "0", "统计区间": "2026-11", "记录人员": "能耗专员A",
            "同比变化": "+1%", "备注说明": "本期能耗",
        })
        energy_svc.run_action(energy_entry["id"], "签认能耗")
        _meter_svc().batch_review("BATCH-LATE2", [c["id"]])

        # 接下本期更正
        entry, msg = energy_svc.run_action(energy_entry["id"], "申报异常")
        assert entry["status"] == "待签认"
        assert "接下" in msg
        assert entry["异常跟进"][0]["状态"] == "跟进中"

        # 更正处理完再签认：本次签认读取到 C 表已受理的 60 度依据
        entry, msg = energy_svc.run_action(energy_entry["id"], "签认能耗")
        assert entry["status"] == "已签认"
        assert len(entry["签认依据"]) == 1
        assert entry["签认依据"][0]["用量"] == 60
        assert entry["签认依据"][0]["批次"] == "BATCH-LATE2"

    def test_signoff_message_mentions_open_followups(self):
        """签认时若仍有待处理跟进，回执提示可继续处理或接下更正"""
        _reset()
        _, _, c = _prepare_abc()
        energy_svc = _energy_svc()
        energy_entry, _ = energy_svc.create_entry({
            "设备编号": "ENER-0003", "用电度数": "60", "用气立方": "0",
            "用水吨数": "0", "统计区间": "2026-11", "记录人员": "能耗专员A",
            "同比变化": "+1%", "备注说明": "本期能耗",
        })
        energy_svc.run_action(energy_entry["id"], "签认能耗")
        _meter_svc().batch_review("BATCH-LATE3", [c["id"]])
        # 主管选择继续处理当前签认（记录回到待签认后再签认的场景用申报异常模拟不了，
        # 直接对已签认记录再次签认验证提示语）
        entry, msg = energy_svc.run_action(energy_entry["id"], "签认能耗")
        assert "迟到异常更正" in msg


# ============================================================
# 能耗分析：从逐笔回执读取受理依据并固化
# ============================================================
class TestEnergyBasisFromReceipts:
    def test_signoff_snapshots_accepted_basis(self):
        """A 受理后签认能耗：固化 18 度依据，之后可查回"""
        _reset()
        a, _, _ = _prepare_abc()
        _meter_svc().batch_review("BATCH-BASIS", [a["id"]])

        energy_svc = _energy_svc()
        entry, msg = energy_svc.run_action(1, "签认能耗")  # seed id=1 设备 ENER-0001
        assert entry["status"] == "已签认"
        assert len(entry["签认依据"]) == 1
        assert entry["签认依据"][0]["用量"] == 18
        assert entry["签认依据"][0]["抄表ID"] == a["id"]
        assert "18度" in msg

        # 已正式签认的用量仍能查回当时的抄录依据
        again = store.find("energy_usage", 1)
        assert again["签认依据"][0]["批次"] == "BATCH-BASIS"

    def test_unsigned_device_has_empty_basis(self):
        """没有受理回执的设备签认时依据为空"""
        _reset()
        energy_svc = _energy_svc()
        entry, _ = energy_svc.run_action(8, "签认能耗")  # ENER-0005 无受理回执
        assert entry["签认依据"] == []


# ============================================================
# 需求验收场景串联
# ============================================================
class TestAcceptanceScenario:
    def test_full_scenario(self):
        """同批 A/B/C 发起审核 + C 同期能耗签认 → 核对依据、改值续办、异常跟进"""
        _reset()
        from app.services.data_flow import accepted_reading_basis
        a, b, c = _prepare_abc()
        meter_svc = _meter_svc()
        energy_svc = _energy_svc()

        # 1) 同时提交 C 表本期能耗签认（签认先于批量走到 C 的迟到异常）
        c_energy, _ = energy_svc.create_entry({
            "设备编号": "ENER-0003", "用电度数": "60", "用气立方": "0",
            "用水吨数": "0", "统计区间": "2026-11", "记录人员": "能耗专员A",
            "同比变化": "+1%", "备注说明": "C 本期能耗",
        })
        energy_svc.run_action(c_energy["id"], "签认能耗")

        # 2) 同批发起审核
        receipts, _ = meter_svc.batch_review("BATCH-2026-11", [a["id"], b["id"], c["id"]])
        results = {r["entry_id"]: r["result"] for r in receipts}
        assert results == {a["id"]: "accepted", b["id"]: "rejected", c["id"]: "accepted"}

        # 3) 收到部分回执后再发同一批：成功项不重复受理
        again, _ = meter_svc.batch_review("BATCH-2026-11", [a["id"], b["id"], c["id"]])
        again_results = {r["entry_id"]: r["result"] for r in again}
        assert again_results[a["id"]] == "duplicate"
        assert again_results[c["id"]] == "duplicate"

        # 4) 能耗分析核对 A：只有一次 18 度的审核依据
        basis_a = accepted_reading_basis("ENER-0001")
        assert len(basis_a) == 1 and basis_a[0]["用量"] == 18

        # 5) B 在抄表详情页沿原批项改值续办
        receipt, msg = meter_svc.correct_and_review(b["id"], {"本次读数": "118"})
        assert receipt["result"] == "accepted" and receipt["用量"] == 18

        # 6) C 的迟到异常：已签认用量依据未丢，异常可从本期继续处理
        c_after = store.find("energy_usage", c_energy["id"])
        assert c_after["status"] == "已签认"
        assert c_after["签认依据"] == []
        assert c_after["异常跟进"][0]["状态"] == "待处理"
        entry, msg = energy_svc.run_action(c_energy["id"], "申报异常")
        assert entry["异常跟进"][0]["状态"] == "跟进中"
