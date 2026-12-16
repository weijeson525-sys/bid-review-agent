import json,subprocess,sys,pathlib,tempfile,os
ROOT=pathlib.Path(__file__).resolve().parents[1]
PATCH=ROOT/"scripts"; BASE=ROOT/"scripts"
ENV={**os.environ,"PYTHONPATH":f"{PATCH}:{BASE}"}
PAD="\n本项目为博物馆展陈服务采购，投标文件按招标文件要求编制，章节完整，页码连续。"*3
def run(script,*args):
    r=subprocess.run([sys.executable,str(PATCH/script),*args],capture_output=True,text=True,env=ENV)
    return r.returncode,r.stdout+r.stderr
def pair(t,b):
    d=tempfile.mkdtemp(); tp=f"{d}/t.txt"; bp=f"{d}/b.txt"
    open(tp,"w").write(t+PAD); open(bp,"w").write(b+PAD); return tp,bp
def test_addendum_guarantee_old_value():
    t,b=pair("投标保证金100000元。补遗1：保证金更正为200000元，其余不变。","投标保证金100000元，已缴纳。投标总价1000000元。")
    ec,out=run("check_cert_addendum.py",t,b); assert ec==2 and "200000" in out,out
def test_fresh_window():
    _,b=pair("x","信用查询截图日期2026年12月20日，无失信记录。")
    ec,out=run("check_dates.py",b,"--deadline","2027-01-10","--fresh-days","3")
    assert ec==2 and "窗口" in out,out
    _,b2=pair("x","信用查询截图日期2027年1月9日，无失信记录。")
    ec,out=run("check_dates.py",b2,"--deadline","2027-01-10","--fresh-days","3")
    assert ec==0,out
def test_proof_material_missing():
    t,b=pair("▲须提供第三方检测报告，透光率不低于92%。","透光率92%，完全响应。投标总价1000000元。")
    ec,out=run("check_consistency.py",b,"--tender",t); assert ec==2 and "检测报告" in out,out
def test_conditional_and_base_swap():
    t,b=pair("质保期5年免费维修。质保金为合同总价的5%。","质保期5年，在厂家政策允许范围内免费维修。质保金为设备价的5%。投标总价1000000元。")
    ec,out=run("check_consistency.py",b,"--tender",t)
    assert ec==2 and "附条件" in out and "基数不一致" in out,out
def test_clean_no_new_alarms():
    t,b=pair("质保期5年免费维修。质保金为合同总价的5%。须提供检测报告。","质保期5年免费维修。质保金为合同总价的5%。检测报告见附件。投标总价1000000元。")
    ec,out=run("check_consistency.py",b,"--tender",t); assert ec==0,out
def test_arm_fairness():
    good={"arms":{a:{"input_token_cap":20000,"output_token_cap":8000,"call_cap":30,"findings_cap":25,"evidence_char_cap":240} for a in ("combined","subtraction","naive")},
     "judge":{"blind":True,"random_order":True,"valid_frozen_before_outputs":True},
     "clean_samples":10,"burden_metrics":["count","chars"],"redline_subtypes":["资格","证明缺失"],
     "subset_pairs":[["sub","combined"]],"mines":[{"id":"m1","hits":{"sub":True,"combined":True}}]}
    d=tempfile.mkdtemp(); p=f"{d}/g.json"; open(p,"w").write(json.dumps(good))
    ec,out=run("arm_fairness_check.py",p); assert ec==0,out
    good["arms"]["naive"]["findings_cap"]=25; good["arms"]["combined"]["findings_cap"]=99
    good["clean_samples"]=0; good["mines"]=[{"id":"m1","hits":{"sub":True,"combined":False}}]
    open(p,"w").write(json.dumps(good)); ec,out=run("arm_fairness_check.py",p)
    assert ec==2 and "unequal" in out and "monotonicity" in out,out
if __name__=="__main__":
    for n,f in sorted(globals().items()):
        if n.startswith("test_"): f(); print("PASS",n)
