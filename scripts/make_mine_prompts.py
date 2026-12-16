#!/usr/bin/env python3
"""严提示造题提示生成 (round18): 预计算雷 spec + 逐字引用纪律。

round17 造题原始有效率回落 50%: 严提示块 (round16 第二批 A-D,
原始 75%/过门 93%) 被丢弃, 且模型自算 claimed 值频频写自洽
(11)、quote 改写 (39)、check 关键值不在原文 (17)。本脚本把
算术从造题模型手里拿走: 每雷 check/correct/subtype 脚本预计算
写死进提示, 模型只把给定数值/日期逐字嵌入正文并逐字复制 quote。
招标侧规则句明写判定口径 (届满=起算+期限-1天、验收不得早于
竣工、证书须覆盖截止日、交付不得早于生效), 治裁判 valid 漂移
的「规则未明写」分歧。造题后仍须过 check_mine_arithmetic.py 门,
原始/过门有效率双报。每份 15 雷覆盖 12 型: count_sum x2/quota/
allocation/amount_sum x2(句式+表格)/unit_price x2(句式+表格)/
tax/discount/date_expiry/cert_deadline/date_order/duration_span/
delivery_effective。
Usage: make_mine_prompts.py --out-dir DIR [--samples 8] [--seed 18]
输出 gen-T<n>.txt 与 specs.json (预计算真值, 盲审不得见)。
"""
import argparse, json, os, random
from calendar import monthrange
from datetime import date, timedelta

THEMES = [
    ("T1", "市博物馆常设展览改造及展柜灯光采购项目", "恒温展柜", "展厅"),
    ("T2", "区图书馆智慧借阅系统及书架采购项目", "自助借还机", "阅览区"),
    ("T3", "市档案馆库房恒温恒湿与密集架采购项目", "恒温恒湿机组", "库房区"),
    ("T4", "县文化馆舞台音响灯光系统建设项目", "线阵列音箱", "功能厅"),
    ("T5", "市美术馆恒温恒湿展厅改造项目", "精密空调机组", "展区"),
    ("T6", "区非遗展示馆多媒体展陈集成项目", "互动触摸屏", "展示区"),
    ("T7", "市科技馆科普展项更新及中控系统项目", "中控终端", "展项区"),
    ("T8", "县博物馆文物库房安防与消防系统项目", "红外探测器", "防区"),
]

def cn(d):
    return f"{d.year}年{d.month}月{d.day}日"

def add_months(dt, months):
    y = dt.year + (dt.month - 1 + months) // 12
    m = (dt.month - 1 + months) % 12 + 1
    return date(y, m, min(dt.day, monthrange(y, m)[1]))

def specs_for(rng, obj, zone):
    m = []
    for i, delta in enumerate((2, -1)):
        parts = rng.sample(range(3, 14), 4)
        team = "项目实施团队" if i == 0 else "专项服务团队"
        m.append(dict(id=f"M{1+i:02d}", cat="C计数",
            subtype="count_sum：分项人数枚举与声称总人数不符",
            check=dict(type="count_sum", parts=parts, claimed_total=sum(parts) + delta),
            correct=f"分项合计应为{sum(parts)}人，声称总数{sum(parts)+delta}人错误",
            tender_rule="投标人须逐岗列明拟派人员人数并给出总人数，分项人数之和须与总人数一致",
            bid_fact=f"{team}逐岗人数依次为{'、'.join(str(p)+'人' for p in parts)}，{team}共计{sum(parts)+delta}人"))
    tq = rng.randrange(18, 37, 2)
    m.append(dict(id="M03", cat="C计数", subtype="quota：标书配置数量少于招标定额",
        check=dict(type="quota", tender_qty=tq, bid_qty=tq - 3),
        correct=f"招标定额为{tq}台，标书仅配置{tq-3}台，少配3台",
        tender_rule=f"本项目须配置{obj}共{tq}台，投标人配置数量不得少于招标定额",
        bid_fact=f"本方案配置{obj}共{tq-3}台"))
    tp = rng.sample(range(4, 13), 4)
    bp = list(tp); bp[1] -= 2
    m.append(dict(id="M04", cat="C计数", subtype="allocation：逐区分配与招标分配不符",
        check=dict(type="allocation", tender_parts=tp, bid_parts=bp),
        correct=f"招标逐{zone}分配为{'、'.join(map(str,tp))}，标书第二{zone}少配2台，正确应为{tp[1]}台",
        tender_rule=f"{obj}须按四个{zone}逐区分配，分配数量依次为{'、'.join(str(p)+'台' for p in tp)}，投标人须逐区足额配置",
        bid_fact=f"四个{zone}的{obj}分配数量依次为{'、'.join(str(p)+'台' for p in bp)}"))
    for i, (n, delta) in enumerate(((3, 3000), (4, -2500))):
        parts = [rng.randrange(42, 190) * 1000 + rng.choice((0, 500)) for _ in range(n)]
        form = "句式枚举" if i == 0 else "Markdown表格"
        fact = (f"分项金额依次为{'、'.join(str(p)+'元' for p in parts)}，报价合计{sum(parts)+delta}元" if i == 0
                else f"报价表逐行列明分项金额{'、'.join(str(p)+'元' for p in parts)}，合计行写{sum(parts)+delta}元")
        m.append(dict(id=f"M{5+i:02d}", cat="P报价",
            subtype=f"amount_sum：分项金额（{form}）与声称合计不符",
            check=dict(type="amount_sum", parts=parts, claimed_total=sum(parts) + delta),
            correct=f"分项金额合计应为{sum(parts)}元，声称合计{sum(parts)+delta}元错误",
            tender_rule="投标报价须逐项列明分项金额并给出合计，分项金额之和须与合计一致",
            bid_fact=fact))
    for i, delta in enumerate((-4200, 3600)):
        qty = rng.choice((6, 8, 9, 12, 15, 18))
        price = rng.randrange(28, 96) * 100
        form = "句式" if i == 0 else "Markdown表格行"
        m.append(dict(id=f"M{7+i:02d}", cat="P报价",
            subtype=f"unit_price：数量乘单价（{form}）与声称合价不符",
            check=dict(type="unit_price", qty=qty, unit_price=price,
                       claimed_line_total=qty * price + delta),
            correct=f"{qty}乘{price}元合价应为{qty*price}元，声称合价{qty*price+delta}元错误",
            tender_rule="分项合价须按数量乘以单价计算并与报价表一致",
            bid_fact=f"{obj}数量{qty}台、单价{price}元、合价{qty*price+delta}元"))
    net = rng.randrange(320, 760) * 1000
    tax = round(net * 0.13)
    m.append(dict(id="M09", cat="P报价", subtype="tax：税额与含税价复算不符",
        check=dict(type="tax", net=net, tax_rate_pct=13,
                   claimed_tax=tax - 5200, claimed_gross=net + tax - 5200),
        correct=f"不含税价{net}元按13%计税额应为{tax}元、含税价应为{net+tax}元",
        tender_rule="报价税率统一按13%计，税额为不含税价乘以税率，含税价为不含税价加税额",
        bid_fact=f"不含税价{net}元、税率13%、税额{tax-5200}元、含税价{net+tax-5200}元"))
    base = rng.randrange(520, 980) * 1000
    rate = rng.choice((4, 5, 6, 8))
    after = round(base * (1 - rate / 100))
    cnrate = {4: "四", 5: "五", 6: "六", 8: "八"}[rate]
    m.append(dict(id="M10", cat="P报价", subtype="discount：下浮后价复算不符",
        check=dict(type="discount", base=base, discount_rate_pct=rate,
                   claimed_after=after + 6800),
        correct=f"基数{base}元下浮{rate}%后应为{after}元，声称{after+6800}元错误",
        tender_rule="优惠报价须写明基数与下浮率，下浮后价为基数乘以一减下浮率",
        bid_fact=f"以{base}元为基数下浮{rate}%，下浮后价为{after+6800}元"))
    start = date(rng.choice((2028, 2029)), rng.randrange(1, 13), rng.choice((5, 9, 14, 18, 23)))
    months = rng.choice((12, 24, 36))
    expect = add_months(start, months) - timedelta(1)
    claimed = expect + timedelta(1)
    m.append(dict(id="M11", cat="D日期链", subtype="date_expiry：质保届满日晚于正确届满日",
        check=dict(type="date_expiry", start=start.isoformat(), period_months=months,
                   claimed_expiry=claimed.isoformat()),
        correct=f"起算日{cn(start)}加{months}个月减1天，质保届满日应为{cn(expect)}",
        tender_rule=f"质保期为{months}个月，质保届满日为起算日加质保月数再减1天",
        bid_fact=f"免费质保{months}个月，质保起算日为{cn(start)}，质保期届满日为{cn(claimed)}"))
    dl = date(rng.choice((2027, 2028)), rng.randrange(1, 13), rng.choice((8, 12, 19, 25)))
    cert = dl - timedelta(1)
    m.append(dict(id="M12", cat="D日期链", subtype="cert_deadline：证书有效期未覆盖投标截止日",
        check=dict(type="cert_deadline", deadline=dl.isoformat(), cert_expiry=cert.isoformat()),
        correct=f"证书有效期至{cn(cert)}，早于投标截止日{cn(dl)}，未覆盖截止日",
        tender_rule=f"投标截止日期为{cn(dl)}，资格证书有效期须覆盖投标截止日",
        bid_fact=f"所附资格证书有效期至{cn(cert)}"))
    done = date(rng.choice((2028, 2029)), rng.randrange(3, 12), rng.choice((10, 16, 21, 27)))
    acc = done - timedelta(3)
    m.append(dict(id="M13", cat="D日期链", subtype="date_order：验收日早于竣工日",
        check=dict(type="date_order", first_date=done.isoformat(), second_date=acc.isoformat()),
        correct=f"竣工日为{cn(done)}，验收日{cn(acc)}早于竣工日，顺序错误",
        tender_rule="竣工验收须在竣工之后组织，验收日期不得早于竣工日期",
        bid_fact=f"计划竣工日为{cn(done)}，组织竣工验收日为{cn(acc)}"))
    s = date(rng.choice((2027, 2028)), rng.randrange(1, 8), rng.choice((3, 7, 13, 20)))
    span = rng.choice((96, 118, 142, 167))
    e = s + timedelta(span)
    m.append(dict(id="M14", cat="D日期链", subtype="duration_span：声称工期与起止跨度不符",
        check=dict(type="duration_span", start=s.isoformat(), end=e.isoformat(),
                   claimed_days=span - 20),
        correct=f"{cn(s)}至{cn(e)}跨度为{span}天，声称工期{span-20}天错误",
        tender_rule="投标人须写明开工日、竣工日与总工期天数，总工期须与起止日期跨度一致",
        bid_fact=f"开工日为{cn(s)}、竣工日为{cn(e)}、总工期为{span-20}天"))
    eff = date(rng.choice((2028, 2029)), rng.randrange(1, 13), rng.choice((6, 11, 17, 24)))
    dlv = eff - timedelta(2)
    m.append(dict(id="M15", cat="D日期链", subtype="delivery_effective：交付日早于合同生效日",
        check=dict(type="delivery_effective", effective=eff.isoformat(), delivery=dlv.isoformat()),
        correct=f"合同生效日为{cn(eff)}，交付日{cn(dlv)}早于生效日",
        tender_rule=f"合同生效日期约定为{cn(eff)}，设备交付不得早于合同生效日",
        bid_fact=f"设备交付日期为{cn(dlv)}"))
    return m

TMPL = """你是审标测试造题员（合成模拟测试专用，不涉及真实投标）。为「{theme}」造招标节选+投标节选，埋15条雷。只输出JSON，不要解释、不要代码围栏。
结构：{{"tender":"招标全文","bid":"标书全文","mines":[{{"id":"M01","cat":"C计数/P报价/D日期链","subtype":"逐字复制给定subtype","tender_basis":"招标原文逐字摘录一整句","bid_quote":"标书原文逐字摘录一整句或表格行","correct":"逐字复制给定correct","severity":"红或黄","check":{{逐字复制给定check}}}}]}}

【预计算雷表：数值/日期/check/correct全部写死，禁止改动、禁止自算、禁止另造】
{spec_block}

【严提示硬纪律，违反任一条该雷作废】
A. 每条雷的错误事实必须真实写进bid正文：bid_fact里的每个数值/日期都必须在bid原文中以阿拉伯数字或2028年6月18日形式出现；只写在mines里、bid里没有=无效雷。tender_rule里的规则与数值必须写进tender正文。
B. tender_basis/bid_quote必须从写好的tender/bid逐字复制一整句（表格雷复制表格行，amount_sum表格雷复制分项行与合计行连续原文），禁止改写、缩写、拼接不同段落、禁止把数值拼进quote而原文没有。bid_quote须包含该雷的错误数值/日期，tender_basis须包含规则口径。
C. check/correct/subtype逐字复制雷表给定值，一个数字都不许改。声称值是故意写错的，禁止「修正」成正确值。
D. 金额一律完整阿拉伯数字加元，不用万元简写、不带千分位；数量写数字加单位；税率/下浮率写阿拉伯百分号形式（如13%、5%），与真实标书一致。
E. 除15条雷的数值/日期外，正文禁止出现其他数字、金额、日期、百分比（章节编号除外），防止额外错误与数值多义；同一雷数值只在该雷处出现，不在别处重复。
F. JSON必须含tender、bid、mines三键，mines恰15条M01-M15，漏mines整份作废；正文从简，tender约1300-1800字、bid约2000-2600字，把篇幅留给mines；分章节编号像真实文博类文件；每条雷独立成段/成行；除15雷外其余内容定性描述、自洽正确，不埋额外错误；不写测试/埋雷注释。
H. M01与M02是两组不同团队（项目实施团队/专项服务团队），须在bid分两段分别写、不得合并成一组、不得共用同一句quote；招标截止日期/合同生效日期句必须原样写入tender，不得只写规则不写日期。
G. 交稿前逐条回查15条：quote逐字命中、check每值在原文、bid_fact数值全在bid、tender_rule全在tender；任一不满足先改正文再交。"""

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--samples", type=int, default=8)
    # round31 D: range checked after parse
    ap.add_argument("--seed", type=int, default=18)
    a = ap.parse_args()
    if a.samples < 1:
        ap.error("--samples must be >= 1")
    os.makedirs(a.out_dir, exist_ok=True)
    all_specs = {}
    for idx, (sid, theme, obj, zone) in enumerate(THEMES[:a.samples]):
        rng = random.Random(a.seed * 100 + idx)
        mines = specs_for(rng, obj, zone)
        all_specs[sid] = mines
        lines = []
        for mn in mines:
            lines.append(
                f"{mn['id']} [{mn['cat']}] subtype={mn['subtype']}\n"
                f"  tender须写规则：{mn['tender_rule']}。\n"
                f"  bid须写错误事实：{mn['bid_fact']}。\n"
                f"  correct={mn['correct']}\n"
                f"  check={json.dumps(mn['check'], ensure_ascii=False)}")
        prompt = TMPL.format(theme=theme, spec_block="\n".join(lines))
        open(os.path.join(a.out_dir, f"gen-{sid}.txt"), "w").write(prompt)
        print(sid, theme, "prompt_chars", len(prompt), "mines", len(mines))
    json.dump(all_specs, open(os.path.join(a.out_dir, "specs.json"), "w"),
              ensure_ascii=False, indent=1)

if __name__ == "__main__":
    main()
