#!/usr/bin/env python3
"""round24 C: 关系车道句式补后新鲜验过门接入回归（合成）。
新鲜验: Astra造14有雷70雷+5干净, 号池裁判valid 59/69=85.5%,
干净误报0/项目, 诱饵额外报警0。"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import check_relations as cr

fails = 0
def check(name, cond):
    global fails
    print(("PASS " if cond else "FAIL ") + name)
    if not cond: fails += 1

TENDER = """=== tender_main ===
合成项目最高限价为500万元（含税），投标截止日期为2028-10-22。
业绩须属于投标人同一法人。资格证书须覆盖投标截止日期。原列演练频次为每季度1次。
=== tender_addendum ===
本次补遗更正事项为演练频次，原值“每季度1次”改为“每季度2次”。
=== tender_annex ===
东厅与西厅须合并统计，合并配置须达到80组。
"""
BID_BAD = """=== bid_business ===
投标人全称记为衡信展陈工程有限公司。简称表载明：「衡信」系「越溪展陈工程有限公司」的简称。
业绩合同由衡信签署。
=== bid_technical ===
东厅配置34组，西厅配置41组。本投标承诺演练频次为每季度1次。
=== bid_proof ===
资格证书颁发日为2023-06-13，有效期5年。
=== bid_quote ===
投标总价为490万元（不含税），增值税税率为9%。
"""
BID_GOOD = """=== bid_business ===
投标人全称为衡信展陈工程有限公司。衡信展陈工程有限公司（以下简称“衡信”）。
业绩合同由衡信签署。
=== bid_technical ===
东厅配置42组，西厅配置41组。本投标承诺演练频次为每季度2次。
=== bid_proof ===
资格证书颁发日为2026年6月13日，有效期5年，有效期届满日为2031年6月12日。
=== bid_quote ===
投标总价为440万元（不含税），增值税税率为9%，含税投标总价列示为479.6万元。
"""
a = cr.alarms(TENDER, BID_BAD)
kinds = [x.split()[0] for x in a]
for t in ["ALIAS", "TAX", "SCOPE", "ADDENDUM", "DATE"]:
    check(f"五型查出-{t}", t in kinds)
check("干净样本零报警", cr.alarms(TENDER, BID_GOOD) == [])
# slash date + stated expiry before deadline
t2 = TENDER.replace("2028-10-22", "2028/10/22")
b2 = BID_GOOD.replace("2026年6月13日", "2023/6/13").replace("2031年6月12日", "2028/6/12")
check("斜杠日期届满日直比", any(x.startswith("DATE") for x in cr.alarms(t2, b2)))
# addendum generic item not in old noun list
t3 = TENDER.replace("演练频次", "巡查频次").replace("每季度1次", "每周1次").replace("每季度2次", "每周2次")
b3 = BID_BAD.replace("演练频次", "巡查频次").replace("每季度1次", "每周1次")
check("补遗通用事项抽取", any(x.startswith("ADDENDUM") for x in cr.alarms(t3, b3)))
print("fails", fails)
sys.exit(1 if fails else 0)
