import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    assert cond, name
import score_matrix as sm, check_coverage as cc, partial_triage as pt
import eval_ledger as el, degenerate_probe as dp, dedup_check as dc
import diff_versions as dv, visual_check as vc, full_read_lane as fr
check("clean7", sm.clean_name("七、技术方案") == "技术方案")
check("iso9001", sm.name_ok("ISO9001认证"))
check("anchor-threshold", not sm.extract("[[p.1]]\n主观分总分15分以下\n" + "评分标准说明文字。"*5)[0])
check("anchor-120", sm.extract("[[p.1]]\n评分办法\n本项目共120分\n" + "评分标准说明文字。"*5)[0][0][2] == 120)
check("gate-fullwidth-dup", not sm.gate([(1,"总分",100)],[],[{"name":"技术评分","score":40},{"name":"技术评分　","score":40},{"name":"报价评分","score":20}])[0])
h={"id":"H1","categories":["资格门槛"],"keywords_by_cat":{"资格门槛":["资格要求"]},"keyword":"资格要求","text":"投标人须提供有效营业执照及税务登记证明材料","location":"p.3"}
check("cov-p0a-kw", bool(cc.uncovered_hits([h],"已核对提供有效营业执照及税务登记证明材料，见 p.3")))
check("cov-endash", not cc.uncovered_hits([dict(h,location="p.4")],"资格要求已核对，见 p.3–p.5"))
check("pt-redline", "redline" in pt._axes("不满足实质性要求的，否决投标。"))
check("pt-jaccard-empty", pt._jaccard("","") == 0.0)
check("vc-square", vc.demand_kind("法定代表人签章")[2])
d=el.dual_ledger([{"id":"T1","purpose":"tuning","sha":"a","quote":"甲乙丙丁戊己庚辛壬癸子丑","hit":True},{"id":"V1","purpose":"verification","sha":"b","quote":"甲乙丙丁戊己庚辛壬癸子丑寅","hit":True}])
check("ledger-near-not-ok", not d["ok"])
o=el.overlap_report([{"id":"N1","sha":"n","quote":"新样本独有内容甲","text":"甲乙丙丁戊己庚辛壬癸子丑寅"}],[{"id":"P1","sha":"o","quote":"旧样本独有内容乙","text":"甲乙丙丁戊己庚辛壬癸子丑"}])
check("ledger-text-field", not o["zero_overlap"])
check("ledger-nan", not el.validate_batches([{"batch_id":"B1","source":"x","purpose":"formal","n_total":2,"n_valid":1,"claimed_validity_rate":float("nan")}])["ok"])
check("ledger-excluded-neg", not el.validate_batches([{"batch_id":"B1","source":"x","purpose":"formal","n_total":2,"n_valid":1,"n_invalid":1,"excluded":-99}])["ok"])
import json
txt=json.dumps([{"id":f"G{i:02d}","verdict":"不通过","evidence":"投标文件未提供要求的完整资格证明材料","reason":"缺少资格证明材料，无法确认投标人满足招标文件规定的资格条件"} for i in range(10)],ensure_ascii=False,separators=(",",":"))
check("degen-compact", dp.shape_probe(txt,repeat_threshold=0.5,min_segments=10)["abort"])
check("degen-dup-expect", len(dp.batch_census([{"id":"G01"}],["G01","G01"])["accepted"]) == 1)
check("dedup-short", bool(dc.paragraphs("投标人不得转包或违法分包工程项目")))
check("diff-short", bool(dv.paragraphs("否决")))
check("fullread-parse", len(fr.parse_findings('说明：[以下为审查结果]\n[{"title":"资质不满足","reason":"缺少一级资质","evidence":"未提供一级资质证明"}]')) == 1)
print("ALL PASS")
