import importlib.util, pathlib, sys
H = pathlib.Path.home()
sys.path.insert(0, str(H/'workspace/custom-skills/bid-review-agent/scripts'))
def load(n,p):
    s=importlib.util.spec_from_file_location(n,p); m=importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
cand = load('cand', str(H/'workspace/custom-skills/bid-review-agent/scripts/check_relations.py'))
cov = load('covcand', str(H/'workspace/custom-skills/bid-review-agent/scripts/coverage_semantic.py'))
A = cand.alarms
def has(t,b,prefix): return any(x.startswith(prefix) for x in A(t,b))
# weak forms
assert has("=== tender_addendum ===\n关于巡检频次的补遗更正：原值为每周1次，更正值为每周3次。",
           "承诺巡检频次为每周1次。","ADDENDUM")
assert has("=== tender_addendum ===\n调整对象为驻场人数，原值为2人，更正值为4人。",
           "承诺驻场人数为2人。","ADDENDUM")
assert has("=== tender_addendum ===\n关于演练频次的补遗更正：原值为演练频次每半年1次，更正值为演练频次每季度1次。",
           "承诺演练频次为每半年1次。","ADDENDUM")
assert has("业绩须同一法人。","投标人全称甲山展陈工程有限公司。业绩合同由乙水展陈工程有限公司签署；乙水展陈工程有限公司(以下简称“甲山”)。","ALIAS")
assert has("业绩须同一法人。","甲山展陈工程有限公司递交投标文件。业绩合同由乙水展陈工程有限公司签署。","ALIAS")
# round25 fixes preserved
# CN numeral old value + months fold
assert has("=== tender_addendum ===\n校准频次由12个月更正为6个月。","承诺校准频次为12个月。","ADDENDUM")
assert has("=== tender_addendum ===\n驻场人数由两人更正为4人。","承诺驻场人数为2人。","ADDENDUM")
# chain final wins + coexist alarm
t=("=== tender_addendum ===\n巡检频次由每周1次更正为每周2次。\n"
   "=== tender_addendum ===\n巡检频次由每周2次更正为每周3次。")
assert has(t,"承诺巡检频次为每周2次。","ADDENDUM")  # superseded intermediate
assert has(t,"承诺巡检频次为每周1次，另注巡检频次每周3次。","ADDENDUM")  # coexist
assert not has(t,"承诺巡检频次为每周3次。","ADDENDUM")
# bidder name keeps 华为
assert has("业绩须同一法人。","投标人全称华为技术有限公司。业绩合同由华为技术有限公司签署。","ALIAS") is False
# alias later definition wins + negation guard
b=("投标人全称为甲山展陈工程有限公司。乙水展陈工程有限公司(以下简称“甲山”)。"
   "甲山展陈工程有限公司(以下简称“甲山”)。业绩合同由甲山签署。")
assert not has("业绩须同一法人。",b,"ALIAS")
b2=("投标人全称为甲山展陈工程有限公司。乙水展陈工程有限公司(以下简称“乙水”)。"
    "业绩合同未由乙水签署。")
assert not has("业绩须同一法人。",b2,"ALIAS")
# multi-cert expiry: one good cert must not mask expired one
t2="投标截止日期为2028年6月1日。资格证书须覆盖截止。"
b3="证书一有效期至2029年1月1日。证书二有效期至2027年1月1日。"
assert has(t2,b3,"DATE")
# scope object filter: unrelated same-unit objects cannot fill gap
t3="附件：东展厅与西展厅合并统计须达到60组配置。"
b4="东展厅配置27组，西展厅配置25组。"  # no object word 配置? req_obj=配置 present
assert has(t3,b4,"SCOPE")
# coverage candidate未过门不接入，仅护栏存在性
assert cov.guard_keep({"text":"投标人不得分包，违约解除合同并赔偿。"})
print("test_round27_c OK")
