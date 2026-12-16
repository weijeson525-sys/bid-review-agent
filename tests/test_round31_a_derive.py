#!/usr/bin/env python3
"""round31 A derive-recall tests: REQ_HINT sentence shapes, embedded
duties in scoring/contract/definition segments, footnote/annex
carriers, table-row merging. No pool calls.
Run: python3 tests/test_round31_a_derive.py"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent
                       / "scripts"))
import semantic_lane as sl  # noqa: E402

FAIL = []


def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        FAIL.append(name)


def find(clauses, needle):
    return [c for c in clauses if needle in c["text"]]


TENDER = """某博物馆陈列改造项目招标文件
本项累计最高得5分，每提供一份同类业绩证明材料得2分，不重复计分。
从业人员20人及以上，且营业收入800万元及以上的为小型企业。
报价出现前后不一致的，按照下列规定修正：单价乘以数量不等于总价，以单价乘以数量为准。
周末值班按3人计算，全年共52天。
响应文件再加封条密封，在封线处加盖公章及法定代表人印章。
本项目不接受电子备份投标文件。
投标人具有展览陈列工程设计与施工一体化一级资质。
质量保修期自工程竣工验收合格之日起计算，保修期为2年。
含税投标总价与开标一览表中的总价一致。
采购预算为人民币860万元，报价超过采购预算的投标将被拒绝。
图书送交到指定地点之前所发生的费用及风险全部由中标人承担。
四、项目组织与实施计划（包括但不限于组织架构与职责、进度计划、沟通与协调机制等）。
以上各项评分内容，如投标单位未提供相对应内容，评标委员会不受最低评分标准限制。
服务方案评分：人员稳定（若发生人员调动须经采购人审核同意）、应急保障措施完整，最高得8分。
8、根据供应商针对本项目的工作组织计划（包括但不限于项目组织机构、人员安排等方面）进行评分。
注：展厅相对湿度控制精度不低于±3%RH，恒温恒湿机组配置2台。
附件3表下注：投标人须提供检测报告复印件并加盖公章。
| 参数 | 要求 |
| 温度 | 20±2℃ |
| 相对湿度 | 50±5%RH |
| 照度 | 不超过150勒克斯 |
第二次付款：验收合格后，乙方向甲方提供合法有效的增值税普通发票，甲方在30个工作日内向乙方支付合同总价60%的款项。
乙方逾期交付的，每逾期一天按合同总金额的0.03%支付违约金。
3.7.4响应文件份数：加密的电子响应文件壹份，提交至交易中心电子交易平台。
法定代表人（签字）：
评标委员会由5名专家组成，负责评审并推荐中标候选人。
本项目采用综合评分法，技术方案40分，商务部分30分。
中小企业是指依法设立、人员规模和经营规模符合划型标准的企业。
"""
clauses, hard = sl.derive_clause_pool(TENDER)


def alarm(needle):
    return any(c["grade"] in ("P0", "P1") for c in find(clauses, needle))


def derived(needle):
    return bool(find(clauses, needle))


check("scoring cap derived", derived("累计最高得5分"))
check("material-count scoring alarm-grade", alarm("每提供一份同类业绩"))
check("SME threshold alarm-grade", alarm("为小型企业"))
check("price correction alarm-grade", alarm("单价乘以数量"))
check("count quota alarm-grade", alarm("全年共52天"))
check("sealing/加盖 derived", derived("加盖公章"))
check("backup refusal derived", derived("不接受电子备份"))
check("qualification noun list derived", derived("一体化一级资质"))
check("warranty start derived", derived("质量保修期自工程竣工"))
check("total consistency derived", derived("总价一致"))
check("budget figure derived", derived("采购预算为人民币860万元"))
check("cost/risk bearing derived", derived("费用及风险全部由中标人承担"))
check("content checklist alarm-grade", alarm("项目组织与实施计划"))
check("scoring embedded 未提供 alarm-grade", alarm("未提供相对应内容"))
check("scoring embedded personnel change alarm-grade",
      alarm("人员调动须经采购人审核同意"))
check("scoring content plan alarm-grade", alarm("工作组织计划"))
check("footnote carrier alarm-grade", alarm("相对湿度控制精度"))
check("annex footnote alarm-grade", alarm("附件3表下注"))
check("table rows merged one clause",
      len(find(clauses, "20±2℃")) == 1
      and any("20±2℃" in c["text"] and "150勒克斯" in c["text"]
              for c in clauses))
check("table parameter alarm-grade", alarm("20±2℃"))
check("contract payment precondition alarm-grade", alarm("提供合法有效的增值税"))
check("contract breach alarm-grade", alarm("逾期交付"))
check("copies duty not hard-dropped", derived("电子响应文件壹份"))
check("pure form blank hard-dropped",
      not derived("法定代表人（签字）："))
check("pure procedure not alarm-grade", not alarm("评标委员会由5名专家组成"))
check("pure scoring not alarm-grade", not alarm("技术方案40分"))
check("pure definition not alarm-grade", not alarm("中小企业是指依法设立"))

print("round31a derive tests %d fail" % len(FAIL))
sys.exit(1 if FAIL else 0)
