#!/usr/bin/env python3
"""撒网扫描: find judgment-bearing lines in extracted tender text.

Deterministic guardrail (method absorbed from tender-review-kit's
双扫描 idea, implemented from scratch): the model must not rely on
reading alone; this scan produces a hit list that the review then
has to account for line by line (see check_coverage.py).

Categories: 废标判决/资格门槛/证明材料/时间节点/评分/实质性标记/判决动词/电子投标/承诺声明/程序救济/合同商务 (v1.6.0 词库扩容: 旧58词实测仅覆盖约18%判决行; 归一化跨行匹配治PDF断词; 同行全词记录不再break)
Usage: scan_keywords.py EXTRACTED.txt [-o hits.json]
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
    "电子投标": ["加密", "电子签章", "数字证书", "CA签章", "CA证书", "企业CA", "个人CA", "上传", "平台",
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


def scan(text: str) -> list[dict]:
    hits = []
    location = "?"
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = MARKER.search(line)
        if m:
            location = m.group(1)
        own = _norm(line)
        if len(own) < 4:  # v1.7.0 空行/碎行命中是假阳性大头(抽样22-40%)
            continue
        joined = own + (_norm(lines[i + 1]) if i + 1 < len(lines) else "")
        for cat, words in CATEGORIES.items():
            matched = [w for w in words
                       if w in own or (len(w) >= 3 and w in joined)]
            if matched:
                hits.append({
                    "id": f"H{len(hits)+1:04d}",
                    "category": cat,
                    "keyword": matched[0],
                    "keywords": matched,
                    "location": location,
                    "line": i + 1,
                    "text": line.strip()[:200],
                })
    return hits


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("file")
    ap.add_argument("-o", "--out")
    args = ap.parse_args()
    text = read_input(args.file)
    hits = scan(text)
    payload = {"source": args.file, "total": len(hits), "hits": hits}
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
