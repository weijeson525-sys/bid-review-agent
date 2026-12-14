# 上游调研与吸收记录（2026-12-14）

GitHub 同类项目调研结论：**方法吸收、代码自研**。下列项目只借鉴
工作流思想，本仓库代码均为原创实现，未复制其源码。

| 项目 | 许可 | 值得学的 | 为什么不整包引入 |
|---|---|---|---|
| panvv-ai/bid-engine（标擎） | PolyForm Noncommercial（源码公开，非 OSI 开源） | 全流程链路、Go/No-Go 评标、暗标模式、整改闭环、素材库、红线记忆 | 许可限非商用；Next+Go+MySQL+pgvector+Redis+MinIO 重栈 |
| guangshu100/BidMaster-Pro | AGPL-3.0（README 的 MIT 徽章与 LICENSE 不符，以 LICENSE 为准） | 四阶段流水线、21 项合规检查、MinerU OCR、RAG 素材库、docx 排版导出 | AGPL 网络传染；PostgreSQL/Redis/MinIO/Chroma 重栈；已 fork 存档 |
| huifeng168/tender-review-kit | 未确认 | 双扫描（撒网+补词）、判词库分类、程序护栏防漏抄、Excel 多 sheet、词库沉淀需人审入库 | 许可未确认，只吸收方法 |
| hanbon-labs/wenbiao（文标） | MIT | 先拆评分点再写、三道人工闸口（目录确认/章节审稿/导出前终审）、分章写 | Prompt 工作流，已 fork 存档，方法并入投标流程 |
| zslzxy/aitoubiaoling-bid-review | MIT | 商务/技术/通用风险分类、视觉复核、无招标文件时只做内部一致性 | DSH 插件形态，已 fork 存档，分类法并入检查清单 |

吸收落点：
- 双扫描 + 覆盖护栏 → `scripts/scan_keywords.py` + `scripts/check_coverage.py`
- 21 项合规检查思想 → `templates/合规检查清单.md`（自拟条目）
- Go/No-Go、三道闸口、暗标、整改闭环、素材库 → `SKILL.md` v1.1

## 付费产品调研（2026-12-14，clean-room 复刻）

只看公开功能与定价做功能对标，**不翻付费产品代码/提示词、不复制其资产**，
功能用原创代码实现。价格多来自博客盘点（疑似推广文），未经官网核实，仅作量级参考。

| 产品 | 定位/量级价格（未核实） | 复刻进本技能的功能 |
|---|---|---|
| 腾讯 WorkBuddy（标书审核专家） | 通用智能体工作台，国内标准版约 ¥99/月起 | 专家角色 + 技能包形态（本技能即此形态） |
| 标捷 | 编写+审核+查重一体，按导出份数计费 | 红黄绿分级、模拟预评分、查重两两比对、多版本比对留痕 |
| 链企Buddy | 专家团智能体，个人 ¥198/月起、企业年费数万 | 商务/技术/报价/形式四角色并行审 |
| 智标领航 | 写标月卡 ¥88 起、检查月卡 ¥98 起、企业版年费 | 检查与编写分离、待补项分派 |
| 云境标书AI / 标小信 | 月卡 ¥68–388，解析目录免费 | 防重差异化四维、素材知识库隔离 |
| tocheck / 标保安 | 查重废标检测，积分/VIP 或授权制 | 废标风险检测（撒网扫描已覆盖） |
| Loopio | 海外 RFP 响应库，年合同约 $2.4 万量级 | 响应素材库复用（本地素材索引） |

落点：`scripts/dedup_check.py`、`scripts/diff_versions.py`、SKILL 红黄绿/四角色/差异化。

## W02 增强器借鉴（2026-12-14）

老板指示拉仓借鉴 2 号增强器。核查：525 账号无独立 booster 仓；
私仓 muse-fleet-system 本体仅 README+1 文档，完整包在 Release
fleet-snapshot-v1.0.0.zip，其中 booster_bridge.py 是桥接封装层
（自述「将 W02 性能增强器封装为 OpenAI 兼容服务」，子进程调外部
booster_client.py），**原版本体不在包内**；全包无投标/审标场景
编排证据（「标书」仅 1 处为 PDF 触发词）。故只迁移其通用机制：
确定性验证车道、双路一致门控、提示家族多样性、经验记忆层
（注入+候选回写不自动准入）、完成门、失败显式化。落点见
SKILL.md「多路复查与确定性车道」与 scripts/check_consistency.py、
scripts/_guard.py。舰队私有细节未进本仓。
