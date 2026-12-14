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
