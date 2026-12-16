import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
from redline_gate import (classify_clause, extract_redlines,
                          protect_pipeline)

def test_star_and_consequence_redline():
    assert classify_clause("★设备须达到IP67，负偏离投标无效。")["is_redline"]
    assert classify_clause("未按时缴纳保证金的，投标将被否决。")["is_redline"]
    assert classify_clause("投标人须具备建筑工程总承包二级及以上资质。")["is_redline"]

def test_scoring_separated():
    c = classify_clause("类似业绩每项得2分，最高10分。")
    assert not c["is_redline"] and c["lane"] == "scoring_watch"
    c = classify_clause("▲重要参数负偏离扣3分。")
    assert not c["is_redline"] and c["lane"] == "scoring_watch"
    # 同句评分+无效后果按红线
    assert classify_clause("业绩得5分；未达到资格条件的投标文件无效。")["is_redline"]

def test_exclusion_definition_procedure_not_redline():
    assert not classify_clause("格式不一致不作为无效投标条件。")["is_redline"]
    assert not classify_clause("凡标有★的条款均系实质性要求。")["is_redline"]
    assert not classify_clause("采购人将发布废标公告并重新招标。")["is_redline"]
    assert not classify_clause("资质类别和等级：____")["is_redline"]

def test_hidden_commitment_subject_exception():
    assert classify_clause("附件清单须包括廉洁承诺函及社保证明。")["is_redline"]
    assert classify_clause("分公司投标须取得总公司授权。")["is_redline"]
    assert classify_clause("除经采购人批准外，不得将核心业务分包给第三方。")["is_redline"]

def test_extract_separate_lists():
    tender = ("[[p.3]] ★主机须为原装，负偏离无效。\n"
              "技术方案得10分，业绩每项得2分。\n"
              "投标人须具有安全生产许可证。\n")
    r = extract_redlines(tender)
    assert r["redline_count"] == 2 and r["scoring_watch_count"] == 1
    assert r["redlines"][0]["pages"] == ["p.3"]

def test_dedup_keeps_highest_and_redline_group():
    findings = [
        {"id": "a", "title": "保证金未到账", "reason": "保证金未到账投标无效",
         "evidence": "证据甲", "grade": "P2", "tender_basis": "保证金须到账"},
        {"id": "b", "title": "保证金未到账", "reason": "评分项得分低",
         "evidence": "证据乙", "grade": "P2", "tender_basis": "保证金须到账"}]
    res = protect_pipeline(findings, max_findings=1)
    assert res["harmful_swallowed"] == 0
    g = res["redline_groups"][0]
    assert g["grade"] == "P0" and g["lane"] == "redline"
    assert set(g["member_ids"]) == {"a", "b"}
    assert set(g["evidence"]) == {"证据甲", "证据乙"}

def test_evidence_and_p2_rescue():
    findings = [{"id": "x", "title": "资格不符", "reason": "资质等级不满足资格门槛",
                 "evidence": "编造", "grade": "P2", "disposition": "deferred"}]
    res = protect_pipeline(findings,
                           dispositions=[{"id": "x",
                                          "disposition": "advisory"}])
    assert res["harmful_swallowed"] == 0 and len(res["rescued"]) == 1
    g = res["redline_groups"][0]
    assert g["disposition"] == "keep" and g["timing"] == "immediate"
    assert g["members"][0]["evidence_unverified_redline"] is True

def test_truncate_never_cuts_redline():
    findings = [{"id": "r%d" % i, "title": "红线%d资格" % i,
                 "reason": "投标无效", "grade": "P1"} for i in range(5)] + \
               [{"id": "n1", "title": "格式", "reason": "页边距不齐",
                 "grade": "P3"}]
    res = protect_pipeline(findings, max_findings=2)
    assert len(res["redline_groups"]) == 5
    assert res["redline_overflow"] == 3
    assert res["harmful_swallowed"] == 0

def test_non_redline_unchanged():
    findings = [{"id": "s", "title": "业绩评分", "reason": "业绩项不得分",
                 "grade": "P2", "disposition": "advisory"}]
    res = protect_pipeline(findings)
    assert not res["redline_groups"] and len(res["other_groups"]) == 1
    assert res["other_groups"][0]["grade"] == "P2"
