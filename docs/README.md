# 隐文 · LOCAL 文档索引

本目录存放与 hidelocal 软件本体相关的全部设计与评估文档，现随项目统一管理（原位于工作区根目录 `docs/`）。
阅读约定：`app/...` 路径是目录更名为 `hidelocal/` 之前的旧记录，现对应项目根目录；`docs/...` 即本目录。

## 1. 调研与设计

| 文档 | 日期 | 内容 |
|---|---|---|
| [analysis.md](analysis.md) | 2026-12-23 | 竞品 localmask 26.12.19 安装包只读结构与功能面分析（扩展核验）。 |
| [design.md](design.md) | 2026-12-23 | 自用离线重构的架构蓝图与 MVP 设计。 |
| [full-implementation-plan.md](full-implementation-plan.md) | 2026-12-23 | 全量功能实现方案与分阶段路线（P0 → M3）。 |

## 2. 评估与商业化

| 文档 | 日期 | 内容 |
|---|---|---|
| [evaluate.md](evaluate.md) | 2026-12-25 | 第一轮评估任务书（产品化诊断与商业化可行性信息采集）。 |
| [evaluate_result.md](evaluate_result.md) | 2026-12-25 | 第一轮评估报告：v0.2.0 现状盘点、许可证与规则外置建议。 |
| [evaluate_v1.md](evaluate_v1.md) | 2026-12-25 | 第二轮交付要求：最终评估报告必须包含的章节与格式。 |
| [FINAL_PRODUCT_ASSESSMENT.md](FINAL_PRODUCT_ASSESSMENT.md) | 2026-12-25 | 最终产品评估（战略修订版）：定位、市场、技术路线与预算。 |
| [upgrade.md](upgrade.md) | 2026-12-25 | 战略修订任务书：定位调整为通用本地脱敏工具，提出规则库管理需求。 |
| [upgrade_result.md](upgrade_result.md) | 2026-12-25 | 规则库管理改造第一阶段落地记录与便携包验收。 |
| [update v1.md](update%20v1.md) | 2026-12-30 | 产品战略调整与实施方案（修订版）：定位、架构、Desktop 2.0 / Engine / API / Audit 路线与本轮 A–F 评估任务书。 |
| [update_v1_result.md](update_v1_result.md) | 2026-12-31 | update v1 第一轮任务 A–F 评估与重构设计报告（只读审查 + 实测基线：85 passed / 5 skipped）。 |
| [update v2.md](update%20v2.md) | 2026-12-31 | update v2 产品改造总方案：中文敏感识别、三步审阅 UI、导出安全门及后续阶段路线。 |
| [update_v2_result.md](update_v2_result.md) | 2026-12-31 | update v2 开发交付与验证报告：阶段 1–3 实现、合成语料回归、已知边界与后续建议。 |

## 3. 交接、现状与验收

| 文档 | 日期 | 内容 |
|---|---|---|
| [HANDOVER.md](HANDOVER.md) | 2026-12-25 | 跨电脑交接文档：已交付范围、未覆盖边界与迁移说明。 |
| [STATUS_AND_ROADMAP.md](STATUS_AND_ROADMAP.md) | 2026-12-25 | 功能现状与演进路线盘点（能力边界、实现方式、待办优先级）。 |
| [amount_redaction_0.2.1.md](amount_redaction_0.2.1.md) | 2026-12-25 | 0.2.1 金额脱敏修订的根因、回归与便携包黑盒验收。 |
| [PROJECT_REVIEW_HANDBOOK_20261230.md](PROJECT_REVIEW_HANDBOOK_20261230.md) | 2026-12-30 | 交给外部评审 AI 的项目现状说明书：当前能力、主流程、已知失配与评审问题清单。 |

## 4. 项目根目录的配套文档

| 文档 | 说明 |
|---|---|
| [../README.md](../README.md) | 项目总说明、启动方式、能力边界与测试入口。 |
| [../VERIFICATION.md](../VERIFICATION.md) | 各阶段验证记录；所引用的截图与校验文件保存在 `artifacts/` 指定证据目录中。 |

## 5. 维护约定

- 新增文档直接放入本目录，并在上表登记；文件名使用小写英文或约定俗成的全大写。
- 文档之间的相对链接一律相对本目录书写；引用源码时使用 `../src/...`。
- 过程性测试产物不要写入本目录（应放在已被 `.gitignore` 忽略的 `artifacts/`）。
