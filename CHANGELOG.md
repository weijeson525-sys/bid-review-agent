# Changelog

## 1.5.0 — 2026-12-14

- 真实招标文件实测（老格式 .doc、256 页转换分页、21 万字）暴露并修复：
  extract_doc 新增 .doc/.rtf/.odt 支持（LibreOffice 无头转 PDF 后按页抽取，
  页码为转换分页）；此前 .doc 直接 SKIP，真实招标文件常见此格式。
- scan_keywords 补判决词：视为撤销/视为撤回/将被拒绝/不予考虑/
  按否决投标处理/取消中标资格/异常低价（实测废标判决命中 23→31）。
- check_dates：招标编号里的 2026-6-01 不再误读为日期；上下文取前后
  各数行，表格里关键词在日期下一行（澄清截止）也能正确分类。
- check_amounts --help 与文件不存在不再抛 traceback。

## 1.0.0 — 2026-12-14

- 首版：投标拆解 + 审标双流程，红线表与评分矩阵分离，
  结论双向举证（招标条款 + 标书证据页码），估分只给区间。
- extract_doc.py：PDF 按页、DOCX 按段落抽取并保留位置标记，
  空文本（扫描件）退出码 2 明示需 OCR。
- 模板：评分对照表 CSV、审标报告、投标任务清单。

## 1.1.0 — 2026-12-14

- GitHub 同类项目调研（见 REFERENCES.md）：方法吸收、代码自研，
  未复制上游源码（标擎 PolyForm 非商用、BidMaster-Pro AGPL、
  tender-review-kit 许可未确认，均只借鉴思想）。
- 新增双扫描撒网 scan_keywords.py + 覆盖护栏 check_coverage.py
  （命中未交代完退出码 2，防漏抄红线），合成招标文本测试通过。
- 新增合规检查清单模板；SKILL 增加 Go/No-Go、三道人工闸口、
  暗标、素材索引、整改闭环。
- 上游 wenbiao / aitoubiaoling-bid-review / BidMaster-Pro 已 fork 存档。

## 1.2.0 — 2026-12-14

- 付费产品功能对标（WorkBuddy/标捷/链企Buddy/智标领航/云境/标小信/
  tocheck/Loopio，见 REFERENCES.md）：clean-room 复刻，不翻付费代码。
- 新增 dedup_check.py 段落查重（5-gram Jaccard，合成文本测出 100% 雷同段）
  与 diff_versions.py 多版本比对留痕。
- SKILL 增加红黄绿分级、四角色并行审、防重差异化四维。

## 1.3.0 — 2026-12-14

- 老板定范围：不做标讯，主攻审标细节。
- 新增 check_dates.py（有效期覆盖截止日、不存在的日期，合成文本测出两类风险）
  与 check_amounts.py（大写金额解析与小写比对，测出大小写不一致）。
- 新增签章证件核对表模板（逐页视觉核对盖章/签名/证件），
  SKILL 增加审标细节专节。

## 1.4.0 — 2026-12-14

- 全网付费产品调研完成（38 个产品、12 功能大类，research/paid-products-2026-12-14.md，
  来源分级、软文价格标未核实；标讯不在范围）。
- 按审标细节缺口排序补齐：check_outline.py 漏项目录、seal_hint.py 疑似无章页
  （渲染数红色像素）、scan_residue.py 模板残留/暗标、check_pages.py 空白缺页、
  check_boq.py 清单清标；合成样本逐个测出预期风险。

## 1.4.1 — 2026-12-14

- 真实公开招标文件实测（上海市政府采购网公开 PDF，56 页）发现并修复误报：
  check_amounts 不再把裸单位「万元/亿元」当大写金额（修复前 70 条假风险，
  修复后真实文件 0 条、合成大小写不一致仍能拦）；
  scan_residue 占位符只报占位语义【投标人名称】类，不再误报文号【2011】/
  引用【技术说明书】，手机号加数字边界不再截账号子串，裸「模板」不再报。
- check_outline / check_boq 增加 --help 与参数缺失提示，不再抛 traceback。
- check_dates 分类改看前 3 行上下文（博物馆招标实测：投标截止标题与日期分行，
  修复前截止日全标「其他」，修复后正确标「截止/开标」）。
