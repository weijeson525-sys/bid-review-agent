#!/usr/bin/env python3
"""撒网扫描: find judgment-bearing lines in extracted tender text.

Deterministic guardrail (method absorbed from tender-review-kit's
双扫描 idea, implemented from scratch): the model must not rely on
reading alone; this scan produces a hit list that the review then
has to account for line by line (see check_coverage.py).

Categories: 废标判决/资格门槛/证明材料/时间节点/评分/实质性标记/判决动词/电子投标/承诺声明/程序救济/合同商务 (v1.6.0 词库扩容: 旧58词实测仅覆盖约18%判决行; 归一化跨行匹配治PDF断词; 同行全词记录不再break)
Usage: scan_keywords.py EXTRACTED.txt [-o hits.json] [--raw]
v1.8.0 noise governance (round-2 labelled sample: false positives
38.6% -> 11.8%, zero true hits dropped in-sample): attribution fix
(keyword wholly on next line no longer counts here; cross-line split
words kept), title/form-label/TOC-line drops, weak-word context
rules, exact-duplicate folding (dup count kept). --raw = pre-1.8.0
behaviour. New files: spot-check dropped list before trusting.
Spiral-9 (unreleased): strip [[p.N]]/[[¶N]] markers before matching
(they broke heading/label rules on DOCX and polluted hit text);
weak-word context v2 (template first-person declarations, marker
definitions, checkbox core-product, weight-without-number, score
fragments, 份数/签字 misclassification, glued trailing headings,
continuation fragments); same-line multi-category hits are clustered
into ONE hit (category=highest priority, categories/keywords_all keep
every category/keyword) so one disposition clears the line once --
line-level recall unchanged, category detail preserved.
"""
import argparse
import json
import re
import sys
from pathlib import Path
from _guard import read_input

CATEGORIES = {
    "废标判决": ["废标", "无效投标", "无效标", "无效文件", "投标无效",
                 "否决", "不予受理", "不予接受", "不予推荐", "不予退还",
                 "不予考虑", "取消投标资格", "取消中标资格", "作废",
                 "拒收", "拒绝接收", "不得参加", "一票否决", "视为撤销",
                 "视为撤回", "视为放弃", "将被拒绝", "按否决投标处理",
                 "异常低价", "不再评标", "重新招标", "其投标失效",
                 "未实质性响应", "不满足实质性"],
    "资格门槛": ["资格要求", "资质", "注册资本", "业绩", "信誉", "失信",
                 "联合体", "分包", "转包", "安全生产许可证", "黑名单",
                 "不良行为记录", "行贿", "串通", "控股", "同一负责人",
                 "禁止投标", "暂停投标", "吊销", "停产停业"],
    "证明材料": ["营业执照", "资质证书", "检测报告", "审计报告", "社保证明",
                 "养老保险", "完税证明", "授权委托书", "法人代表",
                 "身份证复印件", "原件扫描件", "加盖公章", "查询截图",
                 "CMA", "防爆合格证", "等保", "测评通知书", "竣工验收证明",
                 "中标通知书", "职称", "注册建造师", "注册建筑师"],
    "时间节点": ["投标截止", "开标时间", "递交截止", "保证金", "投标有效期",
                 "答疑", "澄清截止", "踏勘", "提问截止", "解密",
                 "工作日内", "日历天", "签订合同", "中标通知"],
    "评分": ["评分办法", "评分标准", "得分", "分值", "权重", "评标基准价",
             "价格分", "技术分", "商务分", "扣分", "不得分", "满分",
             "核心产品", "同品牌"],
    "实质性标记": ["★", "▲", "实质性响应", "负偏离", "正偏离", "偏离表",
                   "偏差表"],
    "判决动词": ["不得", "必须", "应当", "禁止", "严禁", "视为", "放弃",
                 "失效", "没收", "不退还", "终止", "解除合同", "赔偿",
                 "违约金", "罚款", "列入", "承诺", "保证"],
    "电子投标": ["加密", "电子签章", "数字证书", "CA", "上传", "平台",
                 "投标管家", "电子投标", "纸质文件", "密封", "正本",
                 "副本", "份数", "签字", "盖章", "骑缝章"],
    "承诺声明": ["承诺函", "声明函", "承诺书", "声明书", "虚假", "弄虚作假"],
    "程序救济": ["质疑", "投诉", "异议", "询问", "澄清", "补正", "顺延",
                 "备选方案", "撤回", "修改投标"],
    "合同商务": ["付款", "预付款", "质保金", "质量保证金", "验收", "质保",
                 "缺陷责任", "索赔", "拒收货物", "转让", "争议", "仲裁",
                 "诉讼", "保险", "农民工", "知识产权", "保密", "变更",
                 "结算", "发票", "不可抗力", "保修", "移交", "培训"],
}
MARKER = re.compile(r"\[\[(p\.\d+|¶\d+|L\d+)\]\]")


WS = re.compile(r"\s+")


def _norm(s: str) -> str:
    return WS.sub("", s)


CONSEQ = ["无效","不得","必须","不允许","拒绝","否决","满分","不得分",
          "不予","禁止","严禁","否则","不组织","不召开","自行踏勘","无需"]
HEADING = re.compile(r"^(第[一二三四五六七八九十\d]+[章节条部分篇]|"
                     r"[一二三四五六七八九十]+、|（[一二三四五六七八九十\d]+）|"
                     r"\d+(\.\d+)*[、.．]?)\s*[^\d。；：]{2,20}$")
FORMTITLE = re.compile(r"^[^。；：]{2,16}(表|函|书|证明|声明|承诺|协议书|一览表)"
                       r"(（[^）]{1,6}）)?$")
LABEL = re.compile(r"(签字|签章|盖章|公章|法人代表|委托代理人|投标人|响应人|"
                   r"名称|日期|职称|电话)[^。；]{0,12}[:：]?\s*$")


def _crossing(own, nxt, kw):
    return any(own.endswith(kw[:k]) and nxt.startswith(kw[k:])
               for k in range(1, len(kw)))


def drop_reason(cat, kw, line, nxt_line):
    """Noise filter; None = keep. Rules from round-2 labelled sample."""
    own, nxt = _norm(line), _norm(nxt_line)
    if kw not in own and not _crossing(own, nxt, kw):
        return "下一行归属"
    # round15 P0a residual false positives (fresh 150 uncovered
    # labelled 36.7% false: SME consortium/subcontract policy,
    # dishonesty-list fragments, form headers, deviation-form
    # instructions, marker definitions, bare headings). Text-shape
    # rules with true-hit guards （不接受联合体/不得分包/未被列入/
    # 须提供/无效 consequences always keep the line).
    if not re.search(r"不接受联合体|不得分包|不得转包|不允许分包|"
                     r"未被列入|不得参加|无效|须提供|应提供|须逐条|"
                     r"不得将合同分包|专门面向|以联合体形式参加|控股|"
                     r"声明函|须在《|提供《|组成联合体或者允许", own):
        if re.search(r"中小企业|小微企业|合同份额|预留份额", own) \
                and re.search(r"联合体|分包|视同|价格.{0,6}扣除|"
                              r"参加评审|预留", own):
            return "中小企业政策背景"
        if "失信" in own and (
                re.search(r"名单[；;]\s*$", own) and len(own) < 45
                or re.search(r"www\.[^)]+\)[“\"]?(?:记录失信|查询|失信)",
                             own)
                or re.search(r"失信行\s*$|失信被执行人或重大\s*$", own)):
            return "失信名单碎行"
        if re.search(r"偏离.{0,16}(?:据实填写|应列明).{0,16}"
                     r"(?:正偏离|负偏离)", own):
            return "偏离表填写说明"
        if re.search(r"凡标有[“\"]?[★▲][”\"]?的条款均系实质性", own):
            return "标记定义句"
        if re.match(r"^附件\s*\d+(?:-\d+)?[:：]?.{0,24}"
                    r"(?:一览表|情况表|表（格式)", own):
            return "附件表单标题"
        if re.search(r"（格式，本项目不适用）|拟分包情况表", own):
            return "表单不适用"
        if re.match(r"^(?:\d+[、.])?\s*(?:注册资本|业绩|资格要求)[:：]?\s*$",
                    own):
            return "裸标签行"
        if re.search(r"其他特定资格要求[:：]\s*/\s*$|"
                     r"资格要求[:：]（本项目为资格后审）", own):
            return "资格标题残留"
        if re.search(r"采购代理机构资质证书编号", own):
            return "代理机构资质"
        if re.search(r"响应文件不予退还|拒绝接收全部或部分工程", own):
            return "程序性不予退还"
        if re.search(r"^[a-z]?\.?\s*[★▲]采购代理机构.{0,20}组织供应商",
                     own):
            return "标记粘连程序句"
        if re.search(r"相关信誉好.{0,24}(?:综合评审|打分区间)", own):
            return "信誉评分描述"
        if re.search(r"业绩\s*\d+\s*(?:客观分|主观分)\s*$", own):
            return "业绩评分行"
        if "失信" in own and (
                re.search(r"www\.[^)]+\)[^。；]{0,6}失信", own)
                or re.search(r"(?:名单|当事|违法失|严重违|记录名|"
                             r"失信主体[”\"]。?)\s*$", own)
                and not re.search(r"不得|未被|列入[^。；]{0,20}不得", own)):
            return "失信名单碎行"
        if re.search(r"同意甲方拒收货物|拒收货物并", own):
            return "拒收货物合同句"
        if re.search(r"联合体中标的|质疑应当由组成联合体|"
                     r"声明函》由[^。；]{0,20}出具", own):
            return "联合体程序句"
        if re.search(r"^(?:\d+\s+)?[\u4e00-\u9fff]{2,8}\s*"
                     r"(?:\d+(?:\.\d+)?\s*分|[（(]\d+\s*分[）)])\s*$",
                     own) or re.search(r"每有一项[^。；]{0,12}业绩得\s*$|"
                                       r"证书[（(][^）)]*[）)]的得\s*\d+\s*分",
                                       own):
            return "评分行"
        if re.search(r"资格要求[（(]如有[）)]|无不良行为记录|"
                     r"列入不良行为记录名单", own) \
                and not re.search(r"禁止参加|不得参加", own):
            return "不良记录碎行"
        if re.search(r"废标后[^。；]{0,24}废标理由|无效质疑|"
                     r"视为放弃质疑|质疑[^。；]{0,24}不予接受|"
                     r"逾期系统将拒绝接收", own):
            return "质疑程序句"
        if re.search(r"统一社会信用代码\s+注册资本|履历\s+业绩|"
                     r"资质等级证书编号[:：]\s*$", own):
            return "表单表头行"
        if re.match(r"^[★▲][一二三四五六七八九十]+、[^。；]{2,14}$", own) \
                or re.match(r"^附件\s*\d+[:：][^。；]{2,20}偏离表", own) \
                or re.search(r"资格要求\s+以本文件[^。；]{0,20}为准", own):
            return "标题目录"
        if re.search(r"偏离表列出的偏离外|正偏离项目不作扣分|"
                     r"履约保证金不予退还的情况", own):
            return "偏离表说明"
        if re.search(r"采购人在政府采购活动中应当合理确定", own):
            return "政策背景"
        if re.search(r"实质性响应的供应商[^。；]{0,24}最后报价|"
                     r"磋商小组对符合资格要求", own):
            return "程序叙述"
        if re.search(r"分包合同项下的权益转让|暂估价[^。；]{0,24}分包|"
                     r"分包人在分包合同项下的义务|与第三人串通给甲方|"
                     r"树立正确的[^。；]{0,24}信誉|具有相关资质的第三", own):
            return "合同碎行"
        if re.search(r"平台[”\"]?拒收|系统将拒绝接收|本表所指的控股|"
                     r"接受联合体的，还应遵守|联合体中的一方或者多方共同交纳|"
                     r"不得参加[^。；]{0,24}(?:宴请|评审活动|代理的政府采购)|"
                     r"关于分包合同价款支付的约定|依法重新招标|"
                     r"一定比例分包给|偏离情况填写为|上缴国库|"
                     r"保证金的不予退还\s*$|"
                     r"报价给予\s*\d+%的扣除|价格扣除|"
                     r"可以分包履行的具体内容[:：]_|是否允许分包[:：]\s*$|"
                     r"允许分包方式履行合同|虚假资质文件|积极扩大联合|"
                     r"组成联合体或者接受分包合同的中|合同份额占到合同总金额|"
                     r"技术参数共\s*\d+\s*项[^。；]{0,16}负偏离扣|"
                     r"发布废标公告|予以废标|"
                     r"不存在恶意串通|主要工作业绩[:：]\s*$|确定资质等级", own):
            return "程序/政策/评分碎行"
        if re.match(r"^[一二三四五六七八九十]+、无效投标情形\s*$", own) \
                or re.match(r"^转让、分包[:：]\s*$", own) \
                or re.search(r"落实政府采购政策满足的资格要求[:：]\s*$",
                             own):
            return "标题目录"
        if re.search(r"业绩得\s*\d+\s*分|每提供一份得\s*\d+\s*分，满分|"
                     r"类似业绩\s+0-\d+|有一个有效业绩得", own):
            return "业绩评分行"
        if "失信" in own and re.search(
                r"(?:严重违法失信|违法失信|失信)\s*$", own):
            return "失信名单碎行"
        # form field-header line: >=3 field labels, no duty verb
        fields = sum(w in own for w in
                     ("名称", "类别", "等级", "电话", "邮箱", "地址",
                      "负责人", "分包项", "金额", "联系人"))
        if fields >= 3 and not re.search(r"须|应|必须|不得|提供|提交",
                                         own):
            return "表单表头行"
    t = line.strip()
    if re.search(r"\.{4,}|…{3,}", t) and len(own) < 60:
        return "目录行"
    if kw == "平台" and re.search(
            r"(宣传|微信|融资|交流|展示)平台|系指.*平台|平台.*系指", own):
        return "平台非投标语境"
    if cat == "判决动词" and kw == "保证" and re.search(r"质量保证|保证金", own) \
            and not re.search(r"保证(?!金)", own.replace("质量保证", "")):
        return "保证名词化"
    if kw == "验收" and "验收规范" in own and re.search(r"GB|JGJ|规范\s*$", own):
        return "验收规范清单"
    if kw == "培训" and re.search(r"培训(资料|手册)", own):
        return "培训资料"
    if kw == "保险" and re.search(
            r"社会保险|养老保险|保险机构|统筹保险金|保险、利润|运输、保险", own) \
            and not re.search(r"购买.{0,12}保险|责任保险|投保", own):
        return "保险非投保要求"
    if kw == "营业执照" and "电子营业执照" in own and re.search(
            r"系统|平台|手册|扫码|登录", own):
        return "电子营业执照系统名"
    if cat == "证明材料" and kw == "中标通知书" and not re.search(
            r"附上|附件|附后|须附|应附|随附|提供|复印件|扫描件", own):
        return "中标通知书误分类"
    if kw == "分包" and not re.search(r"(?<!划)分包(?!件)", own):
        return "分包跨词"
    if kw == "核心产品" and "不适用" in own:
        return "核心产品不适用"
    if cat == "证明材料" and kw == "职称" and not re.search(
            r"具有|须|高级|中级|工程师|要求", own):
        return "职称表头"
    # --- spiral-9 weak-word context v2 (round2 out-of-sample sample) ---
    conseq = any(c in own for c in CONSEQ) or "无效" in own or "否则" in own
    if cat == "实质性标记" and re.search(r"[★▲][”\"']{0,3}(系指|是指)", own):
        return "标记定义句"
    if cat in ("判决动词", "承诺声明", "时间节点", "合同商务",
               "实质性标记") and not conseq and re.search(
            r"^(我方|我公司|本公司|我单位)(承诺|声明)|我方承诺除", own):
        return "模板承诺正文"
    if kw == "虚假" and re.search(r"虚假(陈述|宣传)", own):
        return "虚假陈述套话"
    if kw == "承诺" and re.search(r"履职尽责承诺|承诺的(质量|工期|服务)", own) \
            and not re.search(r"承诺函|承诺书", own):
        return "承诺评分项名"
    if kw == "核心产品" and not re.search(r"品牌|评审|得分|价格", own):
        return "核心产品勾选/背景"
    if kw == "权重" and not re.search(r"%|分|占", own + nxt):
        return "权重无数值"
    if cat == "评分" and kw == "得分" and len(own) <= 18 \
            and not re.search(r"\d|不得分|满分", own):
        return "得分碎行"
    if kw == "份数" and not re.search(r"投标文件|响应文件|正本|副本", own):
        return "份数非标书"
    if kw in ("签字", "签章") and re.search(r"会议纪要|会议记录", own):
        return "签字会议语境"
    if kw == "签订合同" and re.search(r"与你方|以我方名义", own):
        return "模板签订合同"
    if kw == "保证金" and "保证金额人民币（大写）" in own:
        return "保证金表单填空"
    if cat in ("合同商务", "判决动词") and len(own) <= 14 \
            and own[:1] in "及和或的" and not conseq \
            and not re.search(r"\d", own):
        return "碎行续行"
    # heading glued to end of previous paragraph (DOCX): 。4.询问、质疑、投诉、补偿救济
    tail = re.search(r"。\d+(?:\.\d+)*[.、]?([^。；]{2,20})$", own)
    if tail and kw in tail.group(1) and not conseq and len(own) > 30:
        return "段末粘连标题"
    if re.search(r"（正本或副本）$", own) and len(own) <= 20:
        return "标题/表单标签"
    if re.search(r"(须|应|必须|不得|禁止)(提交|提供|附|出具|缴纳)", own):
        return None  # obligation sentence, not a form title
    if not (cat == "实质性标记" and ("★" in own or "▲" in own)):
        if len(own) <= 24 and not any(c in own for c in CONSEQ) \
                and not re.search(r"得\d+(\.\d+)?分|满分", own):
            if HEADING.match(t) or FORMTITLE.match(own) or \
                    (len(own) <= 20 and LABEL.search(t) and "。" not in t):
                return "标题/表单标签"
    return None


PRIORITY = ["废标判决", "资格门槛", "实质性标记", "承诺声明", "电子投标",
            "证明材料", "时间节点", "评分", "程序救济", "合同商务",
            "判决动词"]


def scan(text: str, raw_mode: bool = False) -> list[dict]:
    hits = []
    dropped = {}
    location = "?"
    lines = text.splitlines()
    for i, raw_line in enumerate(lines):
        m = MARKER.search(raw_line)
        if m:
            location = m.group(1)
        line = raw_line if raw_mode else MARKER.sub("", raw_line)
        own = _norm(line)
        nxt_raw = lines[i + 1] if i + 1 < len(lines) else ""
        nxt = nxt_raw if raw_mode else MARKER.sub("", nxt_raw)
        joined = own + _norm(nxt)
        if len(own) < 2:
            continue
        for cat, words in CATEGORIES.items():
            # Two-char keywords split across lines （不得\n分包） count
            # when they truly cross the boundary (audit recall group).
            matched = [w for w in words
                       if w in own or _crossing(own, _norm(nxt), w)]
            if not matched:
                continue
            if not raw_mode:
                kept = [w for w in matched
                        if drop_reason(cat, w, line, nxt) is None]
                if not kept:
                    r = drop_reason(cat, matched[0], line, nxt)
                    dropped[r] = dropped.get(r, 0) + 1
                    continue
                matched = kept
            hits.append({
                "id": f"H{len(hits)+1:04d}",
                "category": cat,
                "keyword": matched[0],
                "keywords": matched,
                "location": location,
                "line": i + 1,
                "text": line.strip()[:1000],
            })
    scan.dropped = dropped
    if raw_mode:
        return hits
    # cluster same-line multi-category hits into one disposition unit;
    # every category/keyword is preserved on the clustered hit.
    by_line, order = {}, []
    for h in hits:
        if h["line"] not in by_line:
            by_line[h["line"]] = []
            order.append(h["line"])
        by_line[h["line"]].append(h)
    clustered = []
    for ln in order:
        grp = sorted(by_line[ln],
                     key=lambda h: PRIORITY.index(h["category"]))
        head = dict(grp[0])
        head["categories"] = [h["category"] for h in grp]
        head["keywords_all"] = [w for h in grp for w in h["keywords"]]
        head["keywords_by_cat"] = {h["category"]: h["keywords"]
                                   for h in grp}
        clustered.append(head)
    seen, folded = {}, []
    for h in clustered:
        k = (tuple(sorted(h["categories"])), _norm(h["text"]))
        if k in seen:
            seen[k]["dup"] = seen[k].get("dup", 1) + 1
        else:
            seen[k] = h
            folded.append(h)
    for i, h in enumerate(folded, 1):
        h["id"] = f"H{i:04d}"
    return folded


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("file")
    ap.add_argument("-o", "--out")
    ap.add_argument("--raw", action="store_true", help="pre-1.8.0 no filtering")
    args = ap.parse_args()
    text = read_input(args.file)
    hits = scan(text, raw_mode=args.raw)
    payload = {"source": args.file, "total": len(hits), "dropped": getattr(scan, "dropped", {}), "hits": hits}
    out = json.dumps(payload, ensure_ascii=False, indent=1)
    if args.out:
        Path(args.out).write_text(out, encoding="utf-8")
        by_cat = {}
        for h in hits:
            by_cat[h["category"]] = by_cat.get(h["category"], 0) + 1
        print(f"{len(hits)} hits -> {args.out}  {by_cat}")
    else:
        print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
