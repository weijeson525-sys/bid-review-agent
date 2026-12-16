#!/usr/bin/env python3
"""红线门 (round34 B): 资格/废标/无效/否决条款识别 + 报警硬保护.

红线与评分分离、优先报告, 永不被降级/去重/证据回查/P2/截断吞掉:
  1. classify_clause(text): 条款 -> lane redline/scoring_watch/normal.
     ★实质性、▲且负偏离有无效/否决后果、废标/无效/否决后果、
     资格门槛、承诺/证明材料提交义务、主体授权、联合体分包禁止、
     失信控股限制 = 红线. 纯评分(得分/扣分/不得分)、排除式
     (不作为废标项/不导致无效)、标记定义、程序叙述、表单字段、
     合同履约 = 非红线 (▲纯扣分/无后果进 scoring_watch 单列).
  2. protect_pipeline(findings, dispositions, max_findings):
     红线报警强制 P0/keep/immediate; 证据回查 advisory/invalid、
     P2/deferred 对红线只标注不剔除 (rescued 账); 去重合并保留
     最高级+全成员+证据并集, 混合组组级显红线不进评分组;
     截断先保全部红线 (超上限也全留并报 overflow).
     内置审计: 每条红线 finding id 必须在输出组中以 P0 出现,
     否则计 harmful_swallowed (应恒为 0).
  3. extract_redlines(tender_text): 招标全文 -> 红线清单单独输出
     (含页码标记/出现次数), 评分观察清单分开.

无模型调用, 纯确定性. 不判定标书是否满足红线, 只保证红线条款
被列出、红线报警不被后续环节吞掉; 满足与否仍由审标车道判定.

Usage:
  redline_gate.py TENDER.txt [--alarms alarms.json] [-o out.json]
                  [--md redlines.md] [--max-findings N]
  alarms.json: [{id,title,reason,evidence,tender_basis,grade,
                 disposition?}] 或 {"findings":[...]}
Exit: 0 无红线; 2 有红线或输入无效 (stderr 区分).
"""
import argparse
import json
import re
import sys
from copy import deepcopy

MARKER = re.compile(r"\[\[(p\.\d+|¶\d+|L\d+)\]\]")
WS = re.compile(r"\s+")
GRADE_RANK = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}
P0A_CATEGORIES = {"废标判决", "资格门槛", "实质性标记", "红线"}

# ---- 排除/定义/程序/表单 (先剥离, 剩余文本再找正面后果) ----
_EXCLUSION = re.compile(
    r"不作为[^。；]{0,22}?(?:废标|无效|否决|资格审查)"
    r"[^。；]{0,10}?(?:条件|依据|项|理由)"
    r"|不作为[^。；]{0,14}?(?:废标|无效|否决|资格审查)"
    r"|不导致[^。；]{0,10}?无效|不构成[^。；]{0,10}?(?:无效|废标|重大偏差)"
    r"|不会[^。；]{0,8}?(?:无效|废标)|不得认定[^。；]{0,12}?重大偏差"
    r"|不予认定为[^。；]{0,6}?(?:无效|废标)"
    r"|不影响[^。；]{0,10}?(?:投标|响应)(?:文件)?(?:的)?有效性"
    r"|不(?:因此)?(?:直接)?(?:作为|认定为?)[^。；]{0,18}?(?:无效|废标|否决)"
    r"|不(?:直接)?认定[^。；]{0,12}?(?:投标|响应)?无效")
_DEFINITION = re.compile(
    r"凡标有|标记(?:说明|定义)|符号说明|定义为|所称[^。；]{0,20}?是指"
    r"|未标注[★▲]|标注[★▲][^。；]{0,24}?(?:定义|是指|为重点|为评分)"
    r"|所称[★▲][^。；]{0,16}?(?:重点|评分|关注)"
    r"|[★▲]表示[^。；]{0,16}?(?:重点|评分|关注|重要)"
    r"|[★▲、，, ]{2,}符号(?:用于|表示|为)"
    r"|[★▲][^。；]{0,16}?(?:表示|系指|是指|为)(?:实质性|重要)"
    r"|带[★▲][^。；]{0,16}?(?:实质性|重要)(?:要求|条款|参数)")
_PROCEDURE = re.compile(
    r"发布废标公告|废标公告|否决(?:投标)?名单|重新招标|重新开展采购"
    r"|(?:质疑|投诉|异议)[^。；]{0,24}?不予受理"
    r"|评标委员会[^。；]{0,30}?(?:表决|组织|保密)"
    r"|先进个人否决权|一票否决权")
_FORM_LABEL = re.compile(
    r"^[^。；：:]{2,30}[:：]\s*(?:_+|（[^）]{0,10}）)?\s*$"
    r"|^[^。；]{2,24}(?:一览表|情况表|偏离表|偏差表)\s*$")

# ---- 正面红线触发 ----
_CONSEQUENCE = [
    ("废标无效否决后果", re.compile(
        r"废标|投标无效|响应无效|报价无效|文件无效|无效投标|无效响应"
        r"|作无效|按无效|视为无效|认定为无效|无效处理"
        r"|予以否决|否决投标|否决响应|投标将被否决|响应将被否决"
        r"|按否决|一票否决(?!权)"
        r"|不予受理|不予接受|不予推荐|拒绝接收"
        r"|拒收(?:投标|响应|报价|文件)|逾期[^。；]{0,10}?拒收|将被拒收"
        r"|取消[^。；]{0,8}?资格|丧失[^。；]{0,6}?资格"
        r"|不得参加|禁止参加|不得投标|禁止投标|暂停投标"
        r"|资格审查不合格|未通过资格审查|资格(?:性)?审查未通过"
        r"|实质性不响应|不满足实质性|未实质性响应|重大[^。；]{0,4}?偏差"
        r"|不得进入[^。；]{0,12}?评审|不进入[^。；]{0,8}?评审"
        r"|不予(?:技术|资格|商务|价格)?评审|(?:资格审查|审查)不通过"
        r"|重大负偏离|限制投标(?:期限|资格)?"
        r"|不接受[^。；]{0,18}?(?:翻新|拆机|组装|降低|替代|负偏离|分包|转包)"
        r"|不纳入[^。；]{0,14}?(?:评审|有效响应)"
        r"|须承诺|必须承诺|须提交[^。；]{0,24}?承诺"
        r"|不得以[^。；]{0,28}?为由(?:降低|中断|减少|拒绝|延迟)"
        r"|除[^。；]{0,28}?外[^。；]{0,28}?不得(?:擅自|降低|中断|改变|复制|外传|将|以|调整|变更|更换|分包|转包)"
        r"|不得处于[^。；]{0,32}?(?:处罚|限制|禁止)[^。；]{0,12}?期限"
        r"|视为放弃|视为撤回|视为撤销|投标失效|其投标失效"
        r"|保证金[^。；]{0,12}?(?:不予退还|不退还|没收)"
        r"|列入[^。；]{0,12}?(?:黑名单|不良行为|失信)"
        r"|吊销[^。；]{0,12}?(?:资质|资格|许可证)")),
]
_QUALIFICATION = [
    ("资格门槛", re.compile(
        r"(?:投标人|供应商|响应人|申请人|承包人|联合体(?:各方|成员)?|"
        r"本项目|项目负责人|项目经理|技术负责人|拟派[^。；]{0,8}?|专职[^。；]{0,6}?)"
        r"[^。；]{0,24}?(?:须|必须|应当|应|需|要求)"
        r"[^。；]{0,16}?(?:具备|具有|持有|取得|获得|为|是)"
        r"[^。；]{0,40}?(?:资质|资格|许可证|证书|职称|业绩|注册资本|"
        r"净资产|营业额|建造师|建筑师|工程师|安全员|社保|中小企业|"
        r"法人|独立承担民事责任)")),
    ("资格门槛", re.compile(
        r"(?:须|必须|应当|应)(?:具有|具备|持有|取得|获得)"
        r"[^。；]{0,36}?(?:注册证|许可证|资质|资格|证书|职称|授权|"
        r"业绩|注册资本|建造师|建筑师|能力证明|专业能力)"
        r"|(?:须|必须)具备[^。；]{0,32}?能力"
        r"|(?:须|必须)[^。；]{0,18}?(?:设有|设立|设置)[^。；]{0,24}?"
        r"(?:网点|机构|办事处|服务站|分公司)"
        r"|(?:须|必须)配备[^。；]{0,28}?(?:名|人|人员|证书)"
        r"|配备不少于[^。；]{0,16}?(?:名|人)"
        r"|(?:净资产|注册资本|营业额)[^。；]{0,20}?(?:须|应)"
        r"(?:达到|不低于|不得低于)")),
    ("资格门槛数值", re.compile(
        r"(?:资质|注册资本|净资产|营业额|业绩|合同金额|项目经理|"
        r"项目负责人|技术负责人|人员|社保|从业人员)"
        r"[^。；]{0,36}?(?:不低于|不得低于|不少于|不得少于|不小于|"
        r"至少|及以上|以上|"
        r"连续[^。；]{0,10}?(?:个月|年))")),
    ("资格门槛数值", re.compile(
        r"(?:近|自)[^。；]{0,20}?(?:年|以来)[^。；]{0,30}?"
        r"(?:须|必须|至少|不少于|完成|具有|具备)"
        r"[^。；]{0,36}?(?:业绩|项目|合同金额|项|个)")),
    ("联合体分包禁止", re.compile(
        r"不接受联合体|不允许联合体|不得以联合体|禁止联合体"
        r"|不得(?:分包|转包|挂靠|出借|借用)|禁止(?:分包|转包|挂靠)"
        r"|不允许(?:分包|转包)|严禁(?:分包|转包)"
        r"|不得[^。；]{0,28}?(?:分包|转包)(?:给|予|至)?[^。；]{0,8}?(?:第三方|他人|其他单位)?"
        r"|不得[^。；]{0,24}?(?:委托|交由)第三方(?:实施|承接|履行)"
        r"|不接受[^。；]{0,16}?(?:借用|挂靠)|借用[^。；]{0,12}?(?:资质|名义)"
        r"|除[^。；]{0,16}?外[^。；]{0,8}?(?:不得|禁止)(?:分包|转包|变更)"
        r"|出让出租[^。；]{0,12}?(?:资格|资质)"
        r"|以他人名义投标|弄虚作假|虚假(?:材料|业绩|证明|承诺)"
        r"|串通投标|恶意串通|行贿")),
    ("失信控股限制", re.compile(
        r"(?:失信|黑名单|不良行为记录|重大税收违法|政府采购严重违法)"
        r"[^。；]{0,36}?(?:不得|禁止|取消|无效|列入|未被列入)"
        r"|未被列入[^。；]{0,30}?(?:失信|黑名单|名单)"
        r"|(?:同一负责人|控股|参股|管理关系)[^。；]{0,36}?"
        r"(?:不得|禁止)[^。；]{0,16}?(?:同时)?(?:参加|投标)"
        r"|专门面向[^。；]{0,20}?(?:须|仅限|只接受)"
        r"|仅限[^。；]{0,20}?(?:投标|参加|响应)"
        r"|同一(?:集团|负责人|法人|实际控制人)[^。；]{0,36}?(?:不得|禁止)[^。；]{0,20}?(?:同时|参与|参加|投标|竞争)"
        r"|(?:不得|禁止)存在[^。；]{0,36}?(?:行政处罚|限制投标|失信|不良行为|重大事故)"
        r"|尚处于[^。；]{0,16}?(?:限制投标|暂停投标|禁止投标)")),
    ("主体授权", re.compile(
        r"(?:分公司|分支机构)[^。；]{0,24}?(?:须|必须|应)"
        r"[^。；]{0,20}?(?:总公司|法人|授权)"
        r"|(?:法定代表人|法人代表)授权委托书"
        r"|授权委托书[^。；]{0,20}?(?:须|必须|应|原件|加盖)"
        r"|注册单位[^。；]{0,12}?(?:须|应|必须)[^。；]{0,8}?一致"
        r"|社保[^。；]{0,16}?(?:须|应|必须)[^。；]{0,12}?(?:本单位|投标人)")),
    ("主体人员锁定", re.compile(
        r"未经[^。；]{0,18}?不得(?:调整|变更|更换|替换)"
        r"[^。；]{0,28}?(?:人员|负责人|经理|团队)"
        r"|除[^。；]{0,20}?外[^。；]{0,14}?不得(?:调整|变更|更换)"
        r"[^。；]{0,28}?(?:人员|负责人|经理)"
        r"|(?:项目经理|项目负责人|技术负责人|核心人员)"
        r"[^。；]{0,16}?(?:不得|禁止)(?:更换|调整|变更)")),
    ("承诺证明材料", re.compile(
        r"(?:须|必须|应当|应|需)(?:另行)?(?:提交|提供|附|出具|上传)"
        r"[^。；]{0,48}?(?:承诺函|声明函|承诺书|声明书|社保证明|"
        r"审计报告|检测报告|检验报告|完税证明|营业执照|资质证书|"
        r"授权委托书|查询截图|证明材料|无行贿|无重大违法|许可文件|"
        r"权利证明|授权文件|认证证书|注册证书|行驶证|登记证|"
        r"证明|证书(?!编号)|报告|凭证)"
        r"|(?:附件|清单|目录)[^。；]{0,16}?(?:须|必须|应)"
        r"(?:包含|列入|包括|单列|附有?)[^。；]{0,48}?"
        r"(?:证书|凭证|承诺书|承诺函|证明|报告)"
        r"|(?:清单|附件)[^。；]{0,16}?(?:须|必须|应)(?:包括|包含|附)"
        r"[^。；]{0,44}?(?:承诺函|承诺书|声明函|证明|报告)"
        r"|(?:提供|提交)[^。；]{0,24}?社保[^。；]{0,8}?证明"
        r"|(?:承诺函|声明函)[^。；]{0,24}?(?:须|必须|未提交|缺失|单独提交)")),
    ("实质性义务", re.compile(
        r"(?:投标人|供应商|响应人|申请人|承包人|服务商|机构|企业|单位)"
        r"[^。；]{0,24}?(?:须|必须)"
        r"(?:具备|具有|拥有|提供|提交|配备|设有|承诺|达到|满足|配置|"
        r"保证|确保|缴纳|参加|完成|建立|制定)"
        r"|(?:须|必须)(?:具备|拥有)[^。；]{0,36}?"
        r"(?:认证|许可证|场所|经历|经验|车辆|条件|能力|资质|资格)"
        r"|除[^。；]{0,24}?外[^。；]{0,24}?不得(?:使用|委托|交由)"
        r"[^。；]{0,20}?(?:第三方|其他单位|他人)"
        r"|作负偏离处理|影响[^。；]{0,12}?有效性")),
    ("形式要件", re.compile(
        r"(?:须|必须|应当|应)[^。；]{0,24}?(?:加盖[^。；]{0,6}?公章|"
        r"签字并盖章|签署并加盖|签章|密封|骑缝章)"
        r"|保证金[^。；]{0,20}?(?:须|必须)[^。；]{0,20}?"
        r"(?:基本账户|到账|缴纳|转出|汇出)"
        r"|未(?:加盖|签字|盖章|密封)[^。；]{0,20}?(?:无效|否决|不予|视为)"
        r"|保证金[^。；]{0,24}?(?:须|必须|应在)[^。；]{0,20}?"
        r"(?:到账|缴纳|提交|递交)"
        r"|投标有效期[^。；]{0,16}?(?:不少于|不低于|须|必须)")),
]
_SCORING = re.compile(
    r"得分|扣分|不得分|满分|分值|权重|评分|加分|价格分|技术分|商务分"
    r"|得\s*\d+(?:\.\d+)?\s*分|扣\s*\d+(?:\.\d+)?\s*分")
_THRESHOLD_WORD = re.compile(r"须|必须|不低于|不少于|不小于|至少|及以上|不得|禁止")
_TRIANGLE_HARD = re.compile(
    r"无效|否决|不予接受|不予受理|必须响应|实质性|不接受负偏离"
    r"|负偏离[^。；]{0,16}?(?:无效|否决|不予|不接受|废标|重大)"
    r"|重大[^。；]{0,4}?(?:偏差|负偏离)"
    r"|不得进入[^。；]{0,12}?评审|不予(?:技术|资格|商务|价格)?评审|审查不通过")


def _norm(s):
    return WS.sub("", MARKER.sub("", str(s or "")))


def classify_clause(text):
    """条款 -> {lane, is_redline, categories, triggers, scoring}."""
    raw = str(text or "")
    t = _norm(raw)
    if not t:
        return {"lane": "normal", "is_redline": False, "categories": [],
                "triggers": [], "scoring": False}
    scoring = bool(_SCORING.search(t))
    # 剥离排除式后再找正面触发; 定义/程序句整句非红线 (除非另有门槛)
    body = _EXCLUSION.sub("", t)
    body = re.sub(r"(?:质疑|投诉|异议)[^。]{0,60}?不予受理", "", body)
    body = re.sub(r"发布废标公告|废标公告|查询废标[^。；]{0,16}?公告|废标及评审结果公告", "", body)
    cats, triggers = [], []

    def hit(cat, m):
        if cat not in cats:
            cats.append(cat)
        triggers.append(m.group(0)[:40])

    is_def = bool(_DEFINITION.search(t))
    is_proc = bool(_PROCEDURE.search(t))
    is_form = bool(_FORM_LABEL.search(t)) and not _THRESHOLD_WORD.search(t)

    if "★" in body and not is_def:
        hit("★实质性", re.search(r"★[^。；]{0,24}", body))
    if "▲" in body and not is_def and _TRIANGLE_HARD.search(body):
        hit("▲重要参数硬后果", re.search(r"▲[^。；]{0,24}", body))
    for cat, rx in _CONSEQUENCE:
        m = rx.search(body)
        if m:
            # 程序叙述中的废标公告/质疑不予受理不算; 但同句另有
            # 资格门槛/正面枚举时仍由下面资格规则捕获
            if is_proc and cat == "废标无效否决后果" and \
                    not re.search(r"投标人|供应商|响应人", body):
                continue
            hit(cat, m)
    # 纯评分守卫: 评分语境且无门槛词/后果/★ 时, 资格/材料词不升红线
    scoring_only = scoring and not cats and \
        not re.search(r"须|必须|不低于|不少于|至少|及以上|不得参加|"
                      r"不接受联合体|不得分包|不得转包", body)
    if not is_form and not scoring_only:
        for cat, rx in _QUALIFICATION:
            m = rx.search(body)
            if m:
                hit(cat, m)
    if is_def and cats == ["★实质性"]:
        cats, triggers = [], []
    lane = "redline" if cats else (
        "scoring_watch" if scoring or "▲" in t else "normal")
    return {"lane": lane, "is_redline": bool(cats), "categories": cats,
            "triggers": triggers, "scoring": scoring}


def extract_redlines(tender_text):
    """招标全文 -> 红线清单 (单独) + 评分观察清单. 精确去重保次数/页码."""
    red, watch, seen = {}, {}, {}
    for line in str(tender_text or "").splitlines():
        pages = MARKER.findall(line)
        clean = MARKER.sub("", line).strip()
        if len(_norm(clean)) < 6:
            continue
        for sent in re.split(r"(?<=[。；;])", clean):
            sent = sent.strip()
            if len(_norm(sent)) < 6:
                continue
            c = classify_clause(sent)
            if c["lane"] == "normal":
                continue
            bucket = red if c["is_redline"] else watch
            key = _norm(sent)
            if key in bucket:
                bucket[key]["occurrences"] += 1
                for p in pages:
                    if p not in bucket[key]["pages"]:
                        bucket[key]["pages"].append(p)
            else:
                bucket[key] = {"text": sent, "categories": c["categories"],
                               "triggers": c["triggers"], "pages": pages,
                               "occurrences": 1,
                               "scoring_also": c["scoring"]}
            seen[key] = c["lane"]
    red_list = sorted(red.values(),
                      key=lambda r: (0 if "★实质性" in r["categories"]
                                     else 1, r["text"]))
    return {"redlines": red_list,
            "scoring_watch": list(watch.values()),
            "redline_count": len(red_list),
            "scoring_watch_count": len(watch)}


# ---- 报警硬保护 ----
def _finding_text(f):
    return " ".join(str(f.get(k) or "") for k in
                    ("title", "reason", "issue", "tender_basis",
                     "evidence", "category", "verdict"))


def is_redline_finding(f):
    if f.get("redline") is True or f.get("is_redline") is True:
        return True
    if str(f.get("grade") or "").upper() == "P0":
        return True
    if str(f.get("category") or "") in P0A_CATEGORIES:
        return True
    if re.search(r"红线|废标|资格门槛|实质性",
                 str(f.get("title") or "") + str(f.get("reason") or "")):
        return True
    return classify_clause(_finding_text(f))["is_redline"]


def annotate_findings(findings):
    out = []
    for i, f in enumerate(findings or []):
        g = deepcopy(f)
        g.setdefault("id", "F%02d" % (i + 1))
        c = classify_clause(_finding_text(g))
        g["redline"] = is_redline_finding(g)
        g["redline_categories"] = c["categories"]
        g["lane"] = "redline" if g["redline"] else c["lane"]
        if g["redline"]:
            g["grade"] = "P0"
            g["priority"] = 0
        out.append(g)
    return out


_DEMOTE = {"advisory", "invalid", "evidence_invalid", "deferred",
           "p2", "dropped", "drop", "demoted", "summary", "汇总处置"}


def apply_dispositions(findings, dispositions=None):
    """证据回查/P2 处置套用: 红线被降级类处置一律 rescue 为 keep."""
    disp = {}
    for d in dispositions or []:
        if isinstance(d, dict) and d.get("id") is not None:
            disp[str(d["id"])] = str(d.get("disposition") or "")
    rescued = []
    for f in findings:
        d = disp.get(str(f.get("id"))) or str(f.get("disposition") or "")
        if f.get("redline"):
            if d.lower() in _DEMOTE or str(f.get("grade")).upper() != "P0":
                rescued.append({"id": f.get("id"),
                                "from_disposition": d or None,
                                "from_grade": f.get("grade")})
            f["disposition"] = "keep"
            f["timing"] = "immediate"
            f["grade"] = "P0"
            if d.lower() in _DEMOTE:
                f["evidence_unverified_redline"] = True
                f["rescued_from"] = d
        else:
            f.setdefault("disposition", d or "keep")
            f.setdefault("timing",
                         "deferred" if d.lower() in _DEMOTE else "immediate")
    return findings, rescued


def _bigrams(s):
    s = _norm(s)
    return {s[i:i + 2] for i in range(len(s) - 1)}


def _default_same_root(a, b):
    ta, tb = _norm(a.get("title")), _norm(b.get("title"))
    if ta and ta == tb:
        return True
    ba, bb = _norm(a.get("tender_basis")), _norm(b.get("tender_basis"))
    if ba and len(ba) >= 8 and ba == bb:
        return True
    ga, gb = _bigrams(a.get("title")), _bigrams(b.get("title"))
    if ga and gb and len(ga & gb) / len(ga | gb) >= 0.6:
        return True
    return False


def dedup_groups(findings, same_root=None):
    """去重合并: 组级保留最高级, 红线成员使整组显红线, 成员全保留."""
    same = same_root or _default_same_root
    n = len(findings)
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in range(n):
        for j in range(i + 1, n):
            if same(findings[i], findings[j]):
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[ri] = rj
    buckets = {}
    for i, f in enumerate(findings):
        buckets.setdefault(find(i), []).append(f)
    groups = []
    for members in buckets.values():
        red = any(m.get("redline") for m in members)
        grades = [str(m.get("grade") or "P3").upper() for m in members]
        best = min(grades, key=lambda g: GRADE_RANK.get(g, 3))
        if red:
            best = "P0"
        lead = next((m for m in members if m.get("redline")), members[0])
        groups.append({
            "group_id": "R-" + str(lead.get("id")) if red
                        else "G-" + str(lead.get("id")),
            "lane": "redline" if red else
                    ("scoring_watch" if all(
                        m.get("lane") == "scoring_watch"
                        for m in members) else "normal"),
            "redline": red, "grade": best,
            "disposition": "keep" if red else
                           ("keep" if any(m.get("disposition") == "keep"
                                          for m in members) else "advisory"),
            "timing": "immediate" if red else
                      ("immediate" if any(m.get("timing") == "immediate"
                                          for m in members) else "deferred"),
            "titles": [m["title"] for m in members if m.get("title")],
            "reasons": [m["reason"] for m in members if m.get("reason")],
            "evidence": sorted({seg.strip() for m in members
                                for seg in re.split(
                                    r"[；;]", str(m.get("evidence") or ""))
                                if seg.strip()}),
            "member_ids": [m.get("id") for m in members],
            "members": members})
    groups.sort(key=lambda g: (0 if g["redline"] else 1,
                               GRADE_RANK.get(g["grade"], 3),
                               str(g["group_id"])))
    return groups


def truncate_groups(groups, max_findings):
    """截断: 红线全留 (超上限报 overflow), 非红线填剩余名额."""
    if not max_findings or max_findings <= 0:
        return groups, 0
    red = [g for g in groups if g["redline"]]
    other = [g for g in groups if not g["redline"]]
    keep_other = other[:max(0, max_findings - len(red))]
    return red + keep_other, max(0, len(red) - max_findings)


def protect_pipeline(findings, dispositions=None, max_findings=None,
                     same_root=None):
    """全硬保护流水线 + 有害吞没自审计."""
    ann = annotate_findings(findings)
    red_ids = [f["id"] for f in ann if f["redline"]]
    ann, rescued = apply_dispositions(ann, dispositions)
    groups = dedup_groups(ann, same_root=same_root)
    groups, overflow = truncate_groups(groups, max_findings)
    present = {}
    for g in groups:
        for m in g["members"]:
            present[m.get("id")] = g
    swallowed = [rid for rid in red_ids
                 if rid not in present
                 or not present[rid]["redline"]
                 or present[rid]["grade"] != "P0"
                 or present[rid]["disposition"] != "keep"
                 or present[rid]["timing"] != "immediate"]
    return {"redline_groups": [g for g in groups if g["redline"]],
            "other_groups": [g for g in groups if not g["redline"]],
            "rescued": rescued, "redline_overflow": overflow,
            "harmful_swallowed": len(swallowed),
            "swallowed_ids": swallowed}


def render_md(result, extracted=None):
    lines = ["# 红线清单 (优先报告, 与评分分离)", ""]
    if extracted:
        lines.append("## 招标红线条款 %d 条 (评分观察 %d 条单列)"
                     % (extracted["redline_count"],
                        extracted["scoring_watch_count"]))
        for r in extracted["redlines"]:
            pg = (" [%s]" % ",".join(r["pages"])) if r["pages"] else ""
            lines.append("- [%s]%s %s" % ("/".join(r["categories"]),
                                          pg, r["text"]))
        lines.append("")
    lines.append("## 红线报警 %d 组 (有害吞没 %d, rescue %d)"
                 % (len(result["redline_groups"]),
                    result["harmful_swallowed"], len(result["rescued"])))
    for g in result["redline_groups"]:
        lines.append("### %s [P0] %s" % (
            g["group_id"], g["titles"][0] if g["titles"] else ""))
        for r in g["reasons"]:
            lines.append("- %s" % r)
        for e in g["evidence"]:
            lines.append("  - 证据: %s" % e)
    lines += ["", "## 非红线报警 %d 组" % len(result["other_groups"])]
    for g in result["other_groups"]:
        lines.append("- [%s/%s] %s" % (
            g["lane"], g["grade"],
            g["titles"][0] if g["titles"] else g["group_id"]))
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("tender")
    ap.add_argument("--alarms")
    ap.add_argument("-o", "--out")
    ap.add_argument("--md")
    ap.add_argument("--max-findings", type=int)
    a = ap.parse_args(argv)
    try:
        with open(a.tender, encoding="utf-8", errors="ignore") as fh:
            tender = fh.read()
    except OSError as e:
        print("输入无效: %s" % e, file=sys.stderr)
        return 2
    if len(_norm(tender)) < 20:
        print("输入无效: 招标文本近空", file=sys.stderr)
        return 2
    extracted = extract_redlines(tender)
    findings = []
    if a.alarms:
        try:
            data = json.loads(open(a.alarms, encoding="utf-8").read())
        except (OSError, json.JSONDecodeError) as e:
            print("alarms 无效: %s" % e, file=sys.stderr)
            return 2
        findings = data if isinstance(data, list) else \
            (data.get("findings") or data.get("alarms") or [])
    result = protect_pipeline(findings, max_findings=a.max_findings)
    payload = {"extracted": extracted, "protected": result}
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=1)
    if a.md:
        with open(a.md, "w", encoding="utf-8") as fh:
            fh.write(render_md(result, extracted))
    print(json.dumps({
        "redline_clauses": extracted["redline_count"],
        "scoring_watch": extracted["scoring_watch_count"],
        "redline_groups": len(result["redline_groups"]),
        "other_groups": len(result["other_groups"]),
        "rescued": len(result["rescued"]),
        "harmful_swallowed": result["harmful_swallowed"]},
        ensure_ascii=False))
    return 2 if extracted["redline_count"] or result["redline_groups"] else 0


if __name__ == "__main__":
    sys.exit(main())
