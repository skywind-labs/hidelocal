# 隐文 LOCAL · update v1 评估与重构设计报告

> **日期：** 2026-12-31
> **依据：** [update v1.md](./update%20v1.md) 第十一章（任务 A–F）与第十二章（本轮约束）
> **评估对象：** 本仓库 `main` 分支 `53331ef`（源码、测试、前端与文档）
> **取证方式：** 只读代码审查 + 本地实测。实测环境为项目内新建的 `.venv`（Python 3.13.5，`pip install -r requirements.txt`，已加入 `.gitignore`），未使用任何真实客户资料。
> **本轮约束遵守情况：** 没有修改任何业务源码、没有删除现有功能、没有调整目录结构；只新增本报告并在 [docs/README.md](./README.md) 登记。
> **状态标记：** `[已实现]` 代码与测试均具备；`[部分实现]` 有基础但有明显缺口；`[需重构]` 能跑但结构或语义不符合目标；`[未实现]` 无代码；`[未来规划]` 仅属路线，不在本轮。

---

## 0. 结论摘要

1. **工程底座比文档描述的更扎实，但“默认识别面”比界面给人的印象窄得多。** 默认配置只开启 5 条固定格式规则：手机号、金额、身份证号、邮箱、银行卡号（`src/offline_mask/domain/rules.py:53-99`）；`extended=True` 只增加 9 条扩展格式规则与“标签：值”形式的低召回锚定（`domain/policy.py:96-97`，`detectors/label_ner.py:49-75`）；自由文本的人名/机构靠默认关闭的 `stat_ner`（`domain/policy.py:98-102`）。**职务、部门、项目名称三类没有任何识别器**，`job_title` 仅存在于“职位：值”的标签锚定里。**[源码 + 实测]**
2. **实测四句典型业务文本：默认配置 0 命中；仅开 `extended` 仍 0 命中（人名/职务/部门/项目句）；`extended+stat_ner` 能认出部分人名与“信息中心/XX集团有限公司”，但仍漏掉“财务部部长、信息中心主任、财务部、董事长、总经理助理、XX项目、华信建设项目”。** 这与 update v1 §3 记录的实际使用反馈（“只认出邮箱”“职务没被识别”）完全吻合，是当前第一优先级问题。**[实测，见 A.4]**
3. **核心能力事实上已经“库化”，但编排层与项目状态耦合在 `VaultStore` 里。** `detectors/`、`domain/`、`engines/` 都是可独立 import 的纯逻辑；`VaultStore`（891 行）同时承担项目管理、加密封存、识别重建、规则事务、导出、还原；没有 `scan/redact/verify/restore` 这样的引擎级接口，也没有统一 Findings 模型（`Candidate`/`Hit`/`PreviewHit` 三套并存）。**抽离 Engine 的条件基本具备，建议“增量抽壳”而不是重写。** **[源码]**
4. **“复检”名不副实。** 目前只有导出时的引擎级 `verify`（核对导出件与预期文本一致、原值不残留、人工保留次数一致，如 `engines/text.py:103-130`、`vault/export.py:434-441`），**没有“对脱敏结果重新跑一遍识别器”的语义复检**（update v1 §4.5 要求）。且 `safeForExternalAI` 只判断 `retained == 0 and replaced > 0`（`vault/export.py:244`），解析失败、OCR 失败、格式边界提示都只是 `info` 级风险，**仍可能显示“可外发”**——正是现状说明书里批评的“错误安全感”。 **[源码]**
5. **Desktop 2.0 的差距主要在信息架构而不是缺组件。** 现有三个主标签（审阅工作台 / 导出与还原 / 识别规则，`ui/src/App.tsx:1017-1030`）里，审阅台一个页面就包含统计条、脱敏模式条、文件栏、三视图预览（文本/对比/版面）、命中面板（5 种筛选、批注、别名编辑、手动标注、逐条开关）。对比预览（`ReviewWorkspace.tsx:1014-1070`）已存在，但**没有批量确认、没有撤销/重做、没有“待确认/未检查/解析失败”状态分区、置信度未参与 UI 决策**，且所有自动命中默认 `status="accepted"`（`vault/store.py:267-310, 425-427`）。 **[源码]**
6. **两个“可选项”被摆在了主流程上，反而把简单任务做复杂；而真正该默认开启的识别类别却默认关闭。** 规则包导入导出/版本回滚（`RulesetManager.tsx` 536 行）、自定义正则/白名单/表头作用域（`AdvancedRulesPanel.tsx`）、文本批量还原（`HandoffWorkspace.tsx` 1214 行）都在主标签“识别规则 / 导出与还原”里；而 `extended`、`stat_ner` 默认 `False`。 **[源码]**
7. **API MVP 与 Audit MVP 都是“从零加壳”，但可复用资产不少。** 现有 `/api/*` 是本机 UI 专用通道（一次性令牌换 HttpOnly Cookie、Host/Origin 白名单、`web/app.py:148-180`），没有 `/api/v1`、没有 API Key、没有限流与超时、没有任务级映射隔离；操作审计 `vault/audit.py` 只记录元数据，与“AI 数据安全审计”不是同一件事。两者都不建议在本轮动工。 **[源码]**

### 0.1 实测基线

| 项目 | 结果 | 性质 |
|---|---|---|
| 默认 `pytest`（未设置 `OFFLINE_MASK_TEST_OFFICE`） | **85 passed, 5 skipped, 0 failed**，48.48 秒 | [实测] |
| 测试文件 / 用例规模 | 25 个测试文件，收集 90 条 | [实测] |
| 跳过原因 | Office COM 相关（`tests/test_p1_office_legacy.py:12-14`、`tests/test_phase2_formats.py:19-21`）；中文字体/OCR 条件（`tests/test_image_ocr.py:25`、`tests/test_pdf_embedded_ocr.py:23,52,102,142`） | [源码] |
| 代码规模（src + ui/src + tests） | 21,868 行；其中 `src` 41 个 Python 文件，`ui/src` 12 个 tsx + 5 个 ts，`tests` 25 个 py | [实测] |
| 前端测试 | **无**（只有 `tsc -b` 类型检查与 `scripts/verify_ui_artifacts.py` 产物校验） | [源码] |
| 依赖体积（新建 venv 安装后） | `.venv` 约 511 MB；`cv2` 127 MB、`pymupdf` 105 MB、`onnxruntime` 54 MB、`numpy`+`numpy.libs` 61 MB 为大头 | [实测] |
| 便携包 | `packaging/docmask-basic.spec` 已排除 `rapidocr_onnxruntime`/`onnxruntime`（第 38-40 行）；README 记载基础 onedir 包约 111.6 MiB | [源码/文档] |
| 许可证 | 仓库根目录**无 LICENSE 文件** | [实测] |

---

## 1. 能力现状总表（按五种状态区分）

| 能力 | 状态 | 代码/测试依据 | 说明 |
|---|---|---|---|
| PDF/DOCX/XLSX/PPTX/TXT/MD/CSV/图片解析 | [已实现] | `engines/{pdf,docx,xlsx,pptx,text,image}.py` | 各引擎 `extract/render/verify` 三件套齐全 |
| 旧格式 DOC/XLS/PPT/RTF 本机 Office 转换 | [已实现] | `engines/legacy.py`、`vault/store.py:338-363` | 依赖本机桌面 Office；相关测试按条件跳过 |
| 本地 OCR（扫描 PDF / 图片 / 嵌入位图） | [已实现] | `engines/pdf.py:450-530`、`engines/image.py:400-553`、`engines/docx.py:272-286` | RapidOCR+onnxruntime；便携基础版不含 OCR |
| ZIP 炸弹 / 路径穿越 / DTD / 宏防护 | [已实现] | `engines/base.py:78-141`、`engines/docx.py:236-237` | 含条目数、单文件、总量、压缩比、加密条目校验 |
| 固定格式识别（手机/身份证/邮箱/银行卡/金额） | [已实现] | `domain/rules.py:53-99`、`detectors/validators_zh.py` | 带校验位/日期/金额语义校验 |
| 扩展格式识别（固话/护照/车牌/VIN/IP/MAC/信用代码/URL/IPv6） | [部分实现] | `domain/rules.py:102-112` | 需显式 `extended=True`，默认关闭 |
| 标签锚定识别（姓名/机构/地址/职位/关系） | [部分实现] | `detectors/label_ner.py:49-124` | 只认“标签：值”，`extended=True` 才启用；自由句不生效 |
| 自由文本统计 NER（人名/机构） | [部分实现] | `detectors/stat_ner.py`、`stat_ner_model.json`（53 KB，9,043 条合成句训练） | 默认关闭；元数据自述“PER/ORG only; no addresses”；不含职务/部门/项目 |
| 职务、部门、项目名称识别 | [未实现] | 全仓无 `department`/`project_name` 识别器；`rules.py:6-26` 无对应 label | 仅能用自定义关键词/正则硬配 |
| 上下文关联（“张三担任财务部部长”） | [未实现] | `domain/policy.py` 仅逐单元独立匹配 | 唯一“上下文”是表头作用域（`domain/rule_dsl.py:293-368`） |
| 敏感信息类别体系（§3.1 十二类） | [部分实现] | `domain/rules.py:6-26, 119-127` | 仅有 phone/amount/id_card/email/bank_card/person_name/organization/address/job_title 等零散 label，无统一 category |
| 置信度与人工复核 | [部分实现] | Hit.confidence 存了但 UI 不按置信度分流；`_new_hit` 默认 `accepted` | 无“待确认”初始态 |
| 自定义正则/关键词/白名单 | [已实现] | `domain/rule_dsl.py:95-270`、`detectors/keywords.py` | 含回溯拒绝、长度限制、白名单抑制 |
| 表头作用域规则（表格列范围） | [已实现] | `domain/rule_dsl.py:273-368`、`tests/test_phase3_header_scope.py` | 只对 XLSX/DOCX 表格生效 |
| 规则包导出/导入预览/冲突检测/版本回滚 | [已实现] | `domain/ruleset.py`（`offline-docmask/ruleset/v1`）、`vault/store.py:698-780` | 但放在主流程“识别规则”页 |
| 统一 Findings 模型 | [需重构] | `domain/contracts.py:42-90`、`engines/preview.py:40-56` | Candidate/Hit/PreviewHit 三套字段 |
| 映射 Vault（实体→代号、加密持久化） | [已实现] | `vault/persistence.py:61-99`（AES-256-GCM 主密钥 + DPAPI）、`vault/export.py:251-293` | 仅项目级；无任务级 TTL/销毁/多租户隔离 |
| 文本/文件级还原 | [已实现] | `vault/export.py:527-563`、`vault/restore_files.py` | 仅 alias 模式可还原 |
| 导出前复检（引擎级 verify） | [部分实现] | `vault/export.py:434-441`、各引擎 `verify()` | 校一致性/残留，不重新识别 |
| 复检（语义级重扫） | [未实现] | 无对应模块 | update v1 §4.5 的核心要求 |
| 导出报告 | [部分实现] | `vault/export.py:140-248` | 有统计/风险/规则快照；缺“未检查/解析失败/待确认/复检结果”，`safeForExternalAI` 语义过宽 |
| 三步式主流程 | [未实现] | `ui/src/App.tsx:1017-1030` 三标签，但内容仍是“工作台 + 规则后台” | 见任务 B |
| 原文/脱敏对比预览 | [已实现] | `ReviewWorkspace.tsx:349, 1014-1070`、`vault/export.py:69-137` | 原文侧高亮命中，脱敏侧纯文本；无行级 diff |
| 批量确认 / 撤销 / 重新应用规则 | [未实现] | 全仓无对应 API 与 UI | 只能逐条 toggle；规则回滚只回滚规则不撤销审阅 |
| 解析失败/未检查状态呈现 | [部分实现] | 各引擎 warnings + `coverage` 字段；UX 仅提示条 | 未汇总成导出前检查清单 |
| 本机安全（会话/来源校验/CSP） | [已实现] | `web/app.py:148-180`、`web/session.py`、`launcher.py:93-130` | 只监听 127.0.0.1，随机令牌换 HttpOnly Cookie |
| 后台导出任务（取消/重试/持久化） | [已实现] | `web/tasks.py:26-360`、`web/app.py:523-565` | 单工作线程 FIFO |
| CLI（mask/restore/restore-file/projects/audit/rules） | [已实现] | `cli.py:342-380`、`tests/test_p1_cli_audit.py` | 直接调用 `VaultStore` |
| 公开 HTTP API（`/api/v1/*`、API Key） | [未实现] | `web/app.py` 无相关路由 | 见任务 D |
| AI 数据安全审计 | [未实现] | `vault/audit.py` 只是本机操作元数据日志 | 见任务 E |
| 真实文档测试集与 Precision/Recall 指标 | [未实现] | `tests/` 全为合成夹具 | 见 B.10 / F.4 |
| 开源许可证 | [未实现] | 无 LICENSE | §8 开源前提 |

---

## 2. 任务 A：现有项目架构评估

### A.1 当前代码模块与依赖关系

代码集中在包 `src/offline_mask/`，分为五层，依赖方向基本是单向的：

```
ui/src (React 19 + Vite，仅通过 fetch 调 /api/*)
   │  HTTP
   ▼
web/ (FastAPI: app.py 696 行, tasks.py 360 行, session.py)
   │
   ├── vault/ (store.py 891 行, export.py 563 行, persistence.py 351 行, restore_files.py, serialize.py, audit.py)
   │        │
   │        ├── domain/ (policy.py 111 行, rule_dsl.py 380 行, ruleset.py 397 行, rules.py 176 行, aliases.py, contracts.py, errors.py, task_control.py)
   │        ├── detectors/ (stat_ner.py 422 行, label_ner.py 125 行, keywords.py 59 行, regex_safe.py, validators_zh.py, normalize.py)
   │        └── engines/ (pdf.py 926 行, docx.py 616 行, pptx.py 561 行, image.py 553 行, xlsx.py 520 行, preview.py 300 行, base.py 244 行, text.py 130 行, legacy.py, legacy_worker.py)
   │
cli.py (425 行，直接复用 VaultStore + engines)
launcher.py (启动 uvicorn，托管 ui/dist)
```

| 层 | 职责 | 是否依赖 UI/HTTP | 评估 |
|---|---|---|---|
| `detectors/` + `domain/policy.py` | 纯文本扫描：内置规则、扩展规则、标签锚定、统计 NER、关键词、自定义规则、白名单、重叠消解 | 否 | 最接近“引擎资产”的部分，函数签名纯，易抽离 |
| `domain/rules.py`、`rule_dsl.py`、`ruleset.py` | 规则定义、DSL 校验、作用域、规则包格式与合并 | 否 | 可复用，但“类别体系”需要重设（见 B.2） |
| `engines/` | 每种格式的 `extract → render → verify`，含 ZIP/XML 安全与 OCR | 否 | 资产厚实；接口三方法松散，无统一基类协议 |
| `vault/` | 项目状态、实体/代号、加密封存、导出编排、还原、审计 | 否（但依赖项目模型） | **编排 + 持久化 + 领域状态三合一**，是抽离 Engine 的主要障碍 |
| `web/` | 本机 UI 的 REST 接口、会话、后台任务 | 是 | 路由面向“项目/记录/命中”，不是面向“扫描/脱敏/复检” |
| `ui/` | 纯展示与交互 | — | 与后端零耦合（只认 `api.ts` 的 HTTP 契约），重构 UI 不需要动后端协议以外的东西 |
| `cli.py` | 批处理入口 | 否 | 已证明“无 Web 也能跑完整链路” |

**结论：** 模块边界本身是清楚的，问题不在“ spaghetti”，而在 **`vault/store.py` 与 `vault/export.py` 把编排逻辑裹进了项目状态机和 Vault**。`cli.py` 只能整段复用 `VaultStore`，无法只调用“识别 + 脱敏”两步——这是 Engine 抽离要解决的核心。**[源码]**

### A.2 UI 与核心业务逻辑的耦合程度

- **前端不与 Python 共享逻辑**：`ui/src/api.ts`（387 行）封装全部 HTTP 调用；`App.tsx` 1253 行里是项目管理、导入队列、导出任务和标签切换；`ReviewWorkspace.tsx`（1433 行）、`HandoffWorkspace.tsx`（1214 行）只消费接口返回的 `Project/RecordDetail/Hit`。
- **真正的耦合在“接口形状”**：几乎所有接口都以 `projectId` 为前缀（`/api/projects/{id}/records`、`/hits/{hitId}`、`/exports`），返回整份 `project_payload`（`web/app.py:230-299, 476-514`）。识别、脱敏、复检没有独立入口，因此 API 与 Audit 想复用，只能先建“假项目”再调 `VaultStore`——不可接受。
- **前端复杂度集中在两个巨型组件**：`ReviewWorkspace.tsx` 同时管理文件选择、导入进度、统计、脱敏模式、三视图预览、命中筛选/批注/别名/手动标注（状态见 343-353 行）；`HandoffWorkspace.tsx` 同时管理导出、导出历史、风险摘要、文本还原、批量还原队列、文件级还原。**它们就是“界面过于复杂”的直接来源。** **[源码]**

### A.3 解析、识别、脱敏、复检的代码位置

| 阶段 | 位置 | 说明 |
|---|---|---|
| 解析（Parse） | `engines/*.extract()`，入口分派在 `vault/store.py:389-392` | 输出 `Extraction(units, warnings, coverage)`（`domain/contracts.py:33-39`）；DOCX 覆盖正文+页眉页脚/脚注尾注（`engines/docx.py:40`），XLSX 含隐藏表并给出提示（`engines/xlsx.py:115-130,172-174`），PPTX 备注/批注/媒体在导出时整部件移除（`engines/pptx.py:41-43,335`） |
| 识别（Detect） | `domain/policy.py:58-111` `detect_text()` | 组装 `_COMPILED_BUILTINS` + `_COMPILED_EXTENDED` + `label_ner` + `stat_ner` + `keywords` + `custom`，再白名单过滤与 `_merge_candidates` 消解（16-55 行） |
| 结果落库 | `vault/store.py:422-427`（导入时）、`613-637`（规则/关键词变更时重建） | 每个单元独立扫描；自动命中一律 `status="accepted"` |
| 规则执行 | `domain/rule_dsl.py`（`normalize_rules` 95-195、`compile_project_rules` 202-228、`detect_custom` 235-270、`build_rule_scope_map` 293-368） | 有界正则 + 超时 + 回溯探针；禁止反向引用/递归/嵌套量词 |
| 脱敏（Redact） | `vault/export.py:301-524` `export_project()`；文本级预览 `preview_redaction()` 69-137 | 按 `hit.mode → entity.mode → project.mode_default` 计算替换值（`domain/aliases.py:22-45`），调用 `engine.render()` 写 staging 目录，全部文件成功后才 `os.rename` 发布（501-502 行） |
| 复检（Verify，引擎级） | `vault/export.py:434-441` 调 `engine.verify()`；如 `engines/text.py:103-130` | 校验导出一致性、编码/列结构不变、原值不残留、人工保留计数一致 |
| 导出报告 | `vault/export.py:140-248` `_make_report()` | 写 `_private/report.json`、`manifest.json`、`alias-map.json` |
| 还原（Restore） | `vault/export.py:527-563`、`vault/restore_files.py` | 文本按别名长度倒序正则替换；文件级支持 TXT/MD/CSV/DOCX/XLSX/PPTX |

### A.4 当前识别逻辑有哪些不足（含实测）

**实测方法：** 直接调用 `offline_mask.domain.policy.detect_text`，对四句典型语句分别在“默认 / extended / extended+stat_ner”三种配置下扫描（脚本一次性，不进入仓库）。

| 输入句 | 默认配置 | `extended=True` | `extended+stat_ner` |
|---|---|---|---|
| 句1：张三担任财务部部长，李四是信息中心主任，王五负责XX项目。 | 无 | 无 | 张三、李四（`ner:common_name`）、信息中心（`ner:stat_org`）；**漏** 财务部部长、信息中心主任、王五、XX项目 |
| 句2：本集团董事长张三与财务负责人李四参会，财务部、信息中心参加。 | 无 | 无 | 张三、李四、信息中心；**漏** 董事长、财务负责人、财务部 |
| 句3：XX集团有限公司与华信建设项目签订合同，金额人民币 1,200 万元，联系人刘洋，电话13800138000，邮箱 liuyang@example.test。 | amount(`人民币 1,200 万元`)、phone、email | 同左 | 另加 XX集团有限公司(`ner:formal_org`)、刘洋(`ner:stat_person`)；**漏** 华信建设项目、联系人（职务/角色） |
| 句4：董事长王建国、总经理助理陈晓明、信息中心主任赵磊均出席会议。 | 无 | 无 | 王建国、陈晓明、赵磊（`ner:stat_person`）、信息中心；**漏** 董事长、总经理助理、信息中心主任 |

据此归纳不足：

1. **默认套件过窄且“扩展”名不副实。** 默认 5 条规则全是格式固定型；`extended` 打开后，自由文本（不是“标签：值”结构）的正文仍然零产出——因为 `label_ner` 全是 `锚点\s*[:：]\s*值` 结构（`detectors/label_ner.py:52-73`），句子中的“担任/是/负责”不会被利用。用户不勾选“扩展/统计”时，看到的就是“只认出邮箱”。**[源码+实测]**
2. **缺三类实体：职务、部门、项目名称。** 全仓无 `department`、`project_name` 识别；`job_title` 只在 `label_ner` 的“职位：值”里，且 `rules.py:6-26` 的 `LABEL_DISPLAY` 都没有登记 `job_title`。**[源码]**
3. **缺上下文关联。** `detect_text` 是逐单元、逐规则独立匹配，唯一跨单元信息是表头作用域；没有“职务词 ↔ 人名”“部门名 ↔ 组织名”“项目名 ↔ 负责人”的关系抽取，也没有“实体出现在职务前后”的窗口机制。**[源码]**
4. **统计 NER 覆盖窄、来源单一。** 仅 `person_name`/`organization` 两类；模型是 candidate-level 逻辑回归，训练语料为 9,043 条合成句（`detectors/stat_ner_model.json` metadata）；无地址、职务、部门、项目；且需手动开启。**[源码]**
5. **置信度未用于分流。** 所有候选——无论 0.93 的常见名启发式还是 0.99 的校验位规则——都直接 `status="accepted"`（`vault/store.py:273, 306, 426`）。UI 里只有“已采用/保留原文”两态，没有“待确认”，更没有按 category 的“默认策略”。**[源码]**
6. **“安全结论”过宽。** `safeForExternalAI = retained == 0 and replaced > 0`（`vault/export.py:244`）。当某文件解析失败/部分 OCR 失败/含无法检查的嵌入对象时，只产生 `info` 级 `FORMAT_BOUNDARIES` 或文件 warning（`export.py:215-222`），不阻止“可外发”标签；也没有“未检查/解析失败”计数进入 `totals`（140-157 行只有 files/hits/replaced/retained/removedWithCarrier/manualReplaced/modes）。**[源码]**
7. **没有语义复检。** 导出后只用引擎 `verify` 检查“计划被执行”，不会把导出件重新走一遍识别器去发现“计划本身漏了的东西”。**[源码]**
8. **无质量度量。** 全部测试是合成夹具的功能回归，没有 Precision/Recall/漏检率/误报率统计脚本或语料。**[源码]**

### A.5 哪些能力可以直接复用

| 资产 | 复用方式 | 依据 |
|---|---|---|
| `engines/*` 的 `extract/render/verify` 与 `base.py` 安全校验 | Engine 的 Parser/Redactor/Verifier 层直接包装，不改内部 | `engines/base.py`、`tests/test_stage1_core.py`、`test_p0_e2e.py` |
| `detectors/validators_zh.py`、`regex_safe.py`、`keywords.py`、`label_ner.py`、`stat_ner.py` | Detector 层原样复用；`label_ner` 扩展锚点词表、`stat_ner` 扩训练语料/类别 | 同上 |
| `domain/rule_dsl.py` 的安全 DSL + 作用域 + 白名单 | Rule Engine 直接复用，只需补“类别→规则”的映射 | `tests/test_phase3_header_scope.py`、`test_ruleset_management.py` |
| `domain/ruleset.py` 规则包格式（带 checksum、合并预览、版本） | Policy 文件的现成载体；建议把 category 写进规则包 | `domain/ruleset.py:22, 130-152` |
| `vault/persistence.py`（AES-GCM + DPAPI）+ `vault/export.py` 的 staging 原子发布 | Mapping Vault 的加密底座；导出仍走原子发布 | `tests/test_stage1_core.py` |
| `web/session.py`、`web/app.py` 中间件与统一错误模型 | API 层的安全基线与错误码（需升级为 API Key） | `web/app.py:148-210` |
| `web/tasks.py` 的持久化任务与取消/重试 | API 批量任务、Desktop 导出任务共用 | `tests/test_task_registry.py` |
| `vault/audit.py` 的“只记元数据”写法 | API 调用日志、Audit 工具的证据脱敏原则 | `vault/audit.py:1-40` |
| 90 条回归测试 | 重构的防退化网 | 0.1 节 |

### A.6 哪些能力需要重构

| 对象 | 现状问题 | 重构方向 |
|---|---|---|
| `VaultStore`（`vault/store.py` 891 行） | 项目 CRUD、加密存取、识别、规则事务、导出、还原全在一个类；持有一把全局 `RLock`；`web/app.py:366, 650` 甚至直接访问 `store._lock`、`store._find_hit` | 拆为 `ProjectService`（状态 + 持久化）与 `core` 引擎门面；对外行为不变，内部调用 `engine.scan/redact/verify/restore` |
| `Candidate` / `Hit` / `PreviewHit` / `ExportReport` | 各自演化，字段不统一；新能力（状态、置信度档、locator、复检）要改三处 | 统一为 `Finding`（见 C.3），保留旧名字为兼容别名 |
| 导出报告与“可外发”语义 | 统计口径不全、`safeForExternalAI` 过宽、复检只有引擎级 | 报告 schema v2：新增 `pendingReview / unchecked / parseFailed / verify` 字段；`safeForExternalAI` 改为 fail-closed（任一非零即 `false`） |
| 类别体系 | label 是技术标签，不是产品类别；UI 无从按“个人姓名/职务/部门…”开关 | 在 `rules.py` 引入 `CATEGORIES`（与 update v1 §3.1 对齐），每个内置/自定义规则与锚定器归属 category |
| UI 信息架构 | 三标签 = 工作台 + 规则后台 + 导出还原混合 | 改成三步 stepper；高级能力收进“高级设置”抽屉（见任务 B） |
| 规则/导出/还原的暴露层级 | 规则包管理、批量还原都在一级导航 | 降级为二级页或“工具”，默认路径只剩导入→预览→导出 |

> 说明：`ui/` 不需要“重构”，只需要“重排 + 拆组件”；`ReviewWorkspace`、`HandoffWorkspace` 内部逻辑大量可保留。

### A.7 是否具备抽离独立 Engine 的条件

**结论：具备，且不需要新建一套技术架构。** 理由：

- `detectors/`、`domain/policy.py`、`domain/rule_dsl.py`、`engines/` 对 `vault/` 与 `web/` 零反向依赖（`grep` 结果显示 `domain/*` 只 import `detectors` 与 `contracts`，`engines/*` 只 import `domain/errors` 与 `contracts`）。**[源码]**
- 已有“无 Web 入口”的成功先例：`cli.py` 仅依赖 `VaultStore` + `engines` 即可完成整条链路，证明业务可以脱离 HTTP 运行。**[源码]**
- 缺的不是“能力”而是三样东西：**①引擎级接口契约（scan/redact/verify/restore 的输入输出类型）；②统一 Findings 模型；③把编排从 `VaultStore` 移到一层薄薄的 `core` 服务**。
- 推荐路径：**增量抽壳**（新增 `core/` 命名空间 + 适配器，`VaultStore` 改为调用方，90 条测试保持通过），而不是把 `src/offline_mask` 目录按 update v1 §7.1 目标结构整体搬家。**理由：** 目录搬家收益低、回归面大（所有 import 路径、`pyproject`、`packaging/*.spec`、`tests` 的 `pythonpath` 都要改），与 §7.1“这只是目标结构，不要求一次性完成全部拆分”不冲突。具体设计见任务 C。

---

## 3. 任务 B：Desktop 2.0 设计

### B.1 目标信息架构：三步式主流程

```
┌─────────────────────────────────────────────────────────────────┐
│ 隐文 LOCAL      [① 导入文档] ─── [② 规则与预览] ─── [③ 确认导出]   │  ← 顶部 stepper，唯一一级导航
│                                        项目切换 ▾   ⚙ 高级设置     │
└─────────────────────────────────────────────────────────────────┘
```

| 步骤 | 页面职责 | 承载的现有组件 | 必须新增 |
|---|---|---|---|
| ① 导入文档 | 单文件/多文件/文件夹/拖拽；导入后自动提取+扫描；显示每个文件的“解析状态 + 命中数” | `ReviewWorkspace` 的空态与导入进度（`587-750` 行）、`Sidebar` 的项目列表 | 每个文件的**状态徽标**：已扫描 / 解析失败 / 部分未检查（OCR 失败页、加密、宏）；导入即显示类别计数 |
| ② 规则与预览 | 左侧：**敏感信息类别开关**（12 类，默认策略见 B.2）；中间：原文/脱敏对比 + 差异；右侧：**按类别分组的命中清单**，支持批量接受/取消、单条改代号、手动补标；顶部：统计条（已识别/已处理/待确认/保留） | 现有 `file-panel`、`preview-panel`（text/compare 两视图）、`hit-panel` 里的逐条卡片、别名编辑器、手动标注逻辑 | 类别开关、置信度徽标与“待确认”筛选、批量操作、撤销/重做、差异高亮、按类别统计 |
| ③ 确认导出 | 导出前检查清单（6 项数字 + 复检结果）→ 生成副本 → 下载/打开目录 | `HandoffWorkspace` 的导出区与导出报告卡片（456-800 行） | 清单式安全门、复检结果区块、未检查项确认 |

**降级（不在主导航）的能力：**

| 现有功能 | 现状 | Desktop 2.0 去向 |
|---|---|---|
| 脱敏模式条（alias/partial/full/blank，`ReviewWorkspace.tsx:804`） | 一级页面常驻 | 移入“高级设置 → 脱敏方式”，默认 alias 不再展示 |
| 版面预览（`LayoutPreview.tsx`、`contentMode="layout"`） | 与文本/对比并列 | 收进预览区“更多视图 ▾”，默认不显示 |
| 批注（`HitNoteEditor`） | 命中卡片内常驻 | 保留，折叠在卡片“备注”图标后 |
| 规则包导入导出/冲突预览/历史回滚（`RulesetManager.tsx` 536 行） | 主标签“识别规则”内 | 高级设置 → 规则包管理 |
| 自定义正则/关键词/白名单/表头作用域（`AdvancedRulesPanel.tsx`） | 主标签内 | 高级设置 → 自定义规则 |
| 文本/批量/文件级还原（`HandoffWorkspace.tsx:816-1214`、`FileRestorePanel.tsx`） | 主标签“导出与还原”内 | 顶部右侧“还原工具”二级页（有独立入口，但不占三步主流程） |
| 内置规则目录（`RulesWorkspace.tsx`） | 主标签内 | 高级设置 → 规则目录 |

**设计原则落点：** 普通用户只需理解两件事——**“哪些东西要被藏起来”（类别开关 + 命中清单）** 与 **“导出的文件安不安全”（检查清单）**；正则、规则包、还原、版面预览属于进阶用户。

### B.2 敏感信息类别（12 类）与当前实现映射

| 类别（update v1 §3.1） | 建议内部 category | 默认策略 | 当前最接近的实现 | 状态 |
|---|---|---|---|---|
| 个人姓名 | `person` | 替换为代号 | `label_ner`(姓名：) / `stat_ner` | [部分实现] 需免费开放 + 上下文 |
| 职务 | `job_title` | 按规则替换（默认替换） | 仅 `label_ner` “职位：值” | [部分实现] |
| 部门 | `department` | 替换或保留（默认替换） | 无 | [未实现] |
| 组织机构 | `organization` | 替换 | `label_ner`(机构/公司：) / `stat_ner`/`credit_code` | [部分实现] |
| 联系方式 | `contact` | 替换 | phone/email 默认；landline 扩展 | [已实现] |
| 身份证件 | `identity` | 替换 | id_card 默认；passport 扩展 | [已实现] |
| 银行信息 | `bank` | 替换 | bank_card（Luhn） | [已实现] |
| 地址 | `address` | 按规则替换 | 仅 `label_ner`(地址：) | [部分实现] |
| 项目名称 | `project` | 替换 | 无 | [未实现] |
| 财务金额 | `amount` | 按规则替换（默认替换） | `builtin:amount` | [已实现] |
| 技术资产 | `tech_asset` | 按规则替换（默认替换） | ipv4/ipv6/mac/url 扩展 | [已实现] 需默认开或按场景开 |
| 自定义关键词 | `custom` | 替换 | `keywords` + 自定义规则 | [已实现] |

**默认策略建议：**
- 默认开启（高确定）：联系方式、身份证件、银行信息、财务金额、自定义关键词。
- 默认开启（本次整改新增，需配合 B.4 的置信度分流）：个人姓名、组织机构、职务、部门、项目名称、地址、技术资产——但**中低置信结果以 `pending_review` 进入“待确认”**，不自动替换；只有高确定结果自动 `accepted`。
- 每类提供三态开关：`替换（默认） / 仅标记不替换 / 关闭`。这比现在的四模式（alias/partial/full/blank）更贴近“按类别给默认策略”的文档要求；四种底层模式仍保留在高级设置里。

### B.3 默认规则与高级规则

| 层级 | 内容 | 界面位置 |
|---|---|---|
| 默认规则 | 12 类开关 + 每类策略三态 + 全局默认脱敏方式（代号） | 步骤②顶部“类别栏” |
| 项目级规则 | 自定义关键词、用户自建正则、白名单 | 高级设置（现有 `AdvancedRulesPanel` 简化后迁入） |
| 规则包 | 导出/导入/冲突预览/版本回滚 | 高级设置 → 规则包（现有 `RulesetManager` 原样迁入） |
| 表格字段范围 | 表头作用域规则 | 高级设置 → 表格列规则（现有能力保留） |
| OCR 参数 / 代号生成 / 导出格式控制 | 目前无可配项（OCR 自动；代号自动 `标签_序号`） | 高级设置占位，不新增功能 |

**硬约束：** 高级设置里的任何配置保存后不得阻塞基本流程；类别开关状态用项目默认值持久化（写入 `project.rules` 或新字段 `project.categories`）。

### B.4 人名、职务、部门、组织和项目的识别方案

按 update v1 §3.1 的五层，逐层说明“用什么、识别什么、置信度、误报控制”：

| 层 | 技术 | 目标类别 | 置信度 | 现有资产 | 新增工作 |
|---|---|---|---|---|---|
| L1 正则+校验 | 现有 `BUILTIN_RULES` + `EXTENDED_BUILTIN_RULES` + 校验器 | 手机/邮箱/身份证/银行卡/金额/固话/护照/IP/MAC/信用代码/URL | 0.92–0.99 | 全部已有 | 类别归并；`tech_asset` 默认开启策略 |
| L2 词典/词表 | 纯词表匹配 + 后缀模式 | 职务、部门、组织、项目 | 0.80–0.92（词典精确命中）/ 0.65–0.80（后缀启发） | 无（仅 `label_ner` 锚点词） | **新建三个内置词表**：`职务词表`（董事长/总经理/财务负责人/部长/主任/主管/经理/专员/总监…约 150 词）、`部门后缀`（部/处/科/室/中心/办公室/事业部/研究院/委员会/工作组…）、`组织后缀`（有限公司/集团/研究院/事务所/银行/医院/大学/协会…，可复用 `stat_ner._direct_organization_spans` 后缀表）、`项目后缀`（项目/工程/计划/课题/专项/建设项目/采购项目…） |
| L3 NER | 扩展现有：`label_ner` 锚点扩表；`stat_ner` 扩类别 | 人名、组织；新增职务/部门边界判定 | 0.6–0.95 | `stat_ner.py` + 模型 | 用合成语料给“职务/部门/项目”训练窗口分类器，或先用 L2+L4 规则化，控制依赖 |
| L4 上下文关联 | **新建** `detectors/context.py`：句式模板 + 邻近窗口 | 职务↔人名、部门↔人名、组织↔部门、项目↔人名 | 0.70–0.90 | 无 | 模式示例：`(?P<person>[\u4e00-\u9fa5]{2,4})\s*(?:担任|任|是|系|为|出任|兼任)\s*(?P<dept>[…]{2,12}(?:部|处|科|室|中心|…))?\s*(?P<title>董事长|总经理|…|[^\s，。]{0,6}(?:部长|主任|经理|总监|负责人))`；`(?P<person>…)负责(?P<project>[^\s，。]{2,20}(?:项目|工程|课题))`；`(?P<org>…)的?(?P<dept>…(?:部|中心))`。命中后把**人名、职务、部门/项目分别产出候选**，标记 `source="context"`、`category` 各自独立 |
| L5 用户自定义 | 现有 `keywords` + `custom` 规则 + 白名单 | 任意 | 用户设定（1.0/自定义） | 全部已有 | 关键词也归入 `custom` 类别并可在类别栏看到 |

**避免“为了召回乱替换”的机制（对应 §3.1 注意事项）：**
1. **置信度三分档**：`确定`（≥0.9 且来自 L1 或词典精确命中）→ 自动 `accepted`；`建议确认`（0.7–0.9，如上下文关联、标签锚定）→ 初始 `pending_review`；`低置信`（0.5–0.7，如统计 NER 推断）→ 初始 `suggestion`（不计入替换，只提示）。**这是把 `_new_hit` 默认 `accepted` 改成按置信度/类别决定的初始态。**
2. **类别单独开关**：上下文关联产出的“职务”与“人名”分别归 `job_title`/`person`，用户可只替换职务而保留姓名。
3. **词典白名单**：“部部长/中心主任/董事长”等职务词本身若设为“保留”，则只脱敏姓名；反向亦可。
4. **重叠消解保持现有分层**：确定性规则 > 用户显式规则 > 启发式（`domain/policy.py:16-55`），上下文候选放启发式层，不得覆盖 `builtin:*` 与 `custom:*`。

**落地顺序（阶段一内）：**
- 第一批（必做，1–2 天）：L2 三张词表 + 类别归并 + 置信度分流 + 默认开启策略；先解决“职务/部门/项目完全认不出”。
- 第二批：L4 句式模板（10–15 条高频模板）+ 人名邻近。
- 第三批（可择机）：`stat_ner` 扩语料/扩类别；`label_ner` 锚点扩表。

### B.5 原文与脱敏结果预览

- **保留**现有 compare 双栏（`ReviewWorkspace.tsx:1014-1070`）：左栏原文高亮命中、可拖选补标；右栏导出后文本。
- **新增**：右栏对“被替换/被删除/被保留”三类位置做**差异高亮**（替换处底色 + 悬浮显示“原 `张三` → `NAME_001`”；保留处用警示色，对应现有 `compare-retained-note`）。
- **新增**：顶部“差异摘要条”——`已替换 N 处 / 保留原文 M 处 / 待确认 K 处 / 未检查项`；点击数字即筛选命中清单。
- **保留**文本视图用于编辑标注；版面预览（`LayoutPreview`）降为更多视图。
- 技术上无需新接口：`/records/{id}/redacted`（`web/app.py:360-371` → `preview_redaction`）已返回导出后逐单元文本与 summary；差异位置可由此接口加 `hits` 的 `start/end` 推导，或让 `preview_redaction` 返回 `replacements: [{start,end,replacement}]`（更稳，推荐）。

### B.6 批量确认与修改

| 能力 | 现状 | 设计 |
|---|---|---|
| 逐条接受/取消 | 有（`PATCH /hits/{id}`） | 保留 |
| 按类别批量接受/取消 | 无 | 命中清单按 category 分组；组头提供“全部采用 / 全部保留”；后端新增 `POST /api/projects/{id}/hits/batch`（`{hitIds[]} 或 {category, accepted}`），内部循环 `set_hit_status` 一次 `_bump` |
| 按状态筛选 | 现有 5 种筛选（全部/自动/手动/已采用/保留） | 改为“待确认 / 已采用 / 保留原文 / 低置信” |
| 单条修改（改代号/改模式/改边界/写备注） | 有 | 保留；手动标注保留 |
| 批量撤销 / 重做 | 无 | 客户端撤销栈（最近 50 步，记录操作前 hit 状态/实体），或后端 `review_history`；**建议先客户端栈**（无需持久化），仅覆盖“采用/保留/批量操作” |
| 重新应用规则 | 规则变更自动重建自动命中（`_rebuild_auto_hits` 保留已审状态，`store.py:613-637`） | 保留，并在 UI 提示“规则已变，已按新规则重扫，您的历史确认已保留”；增加“放弃人工确认，全部重来”入口 |

### B.7 导出前复检与安全门

**两段式复检：**

```
导出件（staging）
   │
   ├─ 阶段 1：引擎级 verify（现有）——计划是否被正确执行
   │    残留原值扫描 / 预期单元一致 / 编码与结构不变 / 人工保留计数一致
   │
   └─ 阶段 2：语义级复检（新增）——把导出件重新 extract 成文本，再跑一遍同一识别配置
        剩余命中与“人工保留清单”比对：
          · 剩余命中 ⊆ 人工保留 → 通过
          · 出现不在保留清单里的新命中 → 复检未通过，逐条列出（不放原文，给单元/位置/类别/置信度）
```

- 阶段 2 实现形态：`core/verify.py` 中 `rescan_redacted(export_dir, policy) -> VerifyReport`，复用 `engines/*.extract()` 与 `detect_text()`；**独立于第一次识别**（不复用第一次的 `hits`，从导出件重新提取）。
- 对无法复检的格式（如图片 OCR 失败、加密文件）明确记为 `unverifiable`，**不得视为通过**。

**导出前检查清单（对应 §3.1 第三步的 6 个数字）：**

| 字段 | 现有来源 | 说明 |
|---|---|---|
| 已识别数量 `identified` | `report.totals.hits` | 有 |
| 已处理数量 `replaced` | `report.totals.replaced` | 有 |
| 待确认数量 `pendingReview` | **新增**（`pending_review` 状态计数） | 现无此状态 |
| 未检查内容 `unchecked` | **新增**（OCR 失败页、超限跳过、不可检查嵌入对象） | 现仅在 warnings 文本里 |
| 解析失败内容 `parseFailed` | **新增**（导入失败/部分失败的文件数） | 现导入失败即报错，不进入项目；部分失败未建模 |
| 复检结果 `verify` | **新增**（阶段 2 结果：`passed/failed/unverifiable` + 残留列表） | 现只有引擎 verify |

**`safeForExternalAI` 语义收紧（fail-closed）：** 仅当 `retained==0 且 pendingReview==0 且 unchecked==0 且 parseFailed==0 且 verify.passed==true 且 replaced>0` 时才为 `true`；否则一律 `false` 并在 `shareLabel` 写明原因。报告 schema 升为 `offline-docmask/export-report/2`（旧报告读取仍兼容）。

### B.8 失败与未检查状态的展示

| 状态 | 触发 | 现状 | 设计 |
|---|---|---|---|
| 解析失败 | 文件无法 extract（损坏/加密/宏） | 导入接口报错，文件不进入项目；批量导入时逐项失败见 `empty-import-errors` | 保留“未导入即明示”，并在步骤①文件列表显示失败项与原因 |
| 部分未检查 | PDF 某页 OCR 失败、超过 64 张嵌入图、不支持的嵌入对象/图表/SmartArt/文本框 | 引擎写 warnings（如 `docx.py:287-306`、`pdf` 的 `ocr_failed_pages`、`xlsx.py:172-174`） | 升级为结构化 `coverage` 计数，在步骤①文件行与步骤③清单中显示“N 项未检查”，并阻止“可外发” |
| 待确认 | 中置信/低置信候选 | 无 | 命中卡片“待确认”徽标 + 筛选 |
| 人工保留 | 用户取消的命中 | 有（`retained`） | 保留并在清单高亮 |

### B.9 组件复用与改造清单

| 现有文件 | 行数 | 处置 |
|---|---|---|
| `ui/src/App.tsx` | 1253 | **改造**：顶层 `MainTab` 三值 → 三步 stepper（`step: import | review | export`）+ 二级“还原工具/高级设置”；保留项目管理、导入队列、导出任务逻辑 |
| `ui/src/components/ReviewWorkspace.tsx` | 1433 | **拆分**：`FileRail`（空态+导入+文件列表+状态徽标）、`PreviewPane`（text/compare/差异）、`HitList`（分类别分组+批量+置信度徽标）、`CategoryBar`（新增类别开关+统计）；现有渲染函数 `renderUnitContent`、`AliasEditor`、`HitNoteEditor` 复用 |
| `ui/src/components/HandoffWorkspace.tsx` | 1214 | **拆分**：导出区留步骤③；`RestorePanel`（文本还原、批量还原）移至“还原工具”二级页；`FileRestorePanel` 同 |
| `ui/src/components/RulesWorkspace.tsx` | 338 | 拆为“高级设置→规则目录”与“类别开关”两部分；关键词管理保留在高级设置 |
| `ui/src/components/RulesetManager.tsx` | 536 | 原样迁入高级设置，不动逻辑 |
| `ui/src/components/AdvancedRulesPanel.tsx` | — | 原样迁入高级设置 |
| `ui/src/components/Sidebar.tsx`、`LayoutPreview.tsx`、`Icons.tsx` | — | 保留 |
| `ui/src/api.ts` / `types.ts` | 387 / 474 | 增补：类别开关、批量命中、复检结果、报告 v2 字段；其余不动 |

### B.10 阶段一验收对照（对应 update v1 §十）

- 普通用户不看技术文档能完成：向导式 stepper + 默认类别 + 只暴露两个决策点（类别开关、检查清单）。**[设计已覆盖]**
- 识别常见人员、组织与业务敏感信息：B.2/B.4 的 12 类与分层方案；以 A.4 四句实测为回归用例（改造后应能识别：财务部部长、信息中心主任、财务部、XX项目、董事长、总经理助理、华信建设项目）。**[待实现后验证]**
- 可查看每条脱敏记录、检查前后差异：现有 + B.5/B.6。**[部分已有]**
- 解析失败不误认为成功：B.7/B.8 的 fail-closed 清单。**[待实现]**
- 导出文件可正常打开：现有 `engines.verify` + 全部测试。**[已有]**
- 可重复执行的质量测试：见 F.4（建议建 `tests/corpus/` + `scripts/eval_metrics.py`，当前没有）。**[未实现]**

---

## 4. 任务 C：核心引擎抽离设计

### C.1 目录结构（增量方案，不推倒现有包）

在现有 `src/offline_mask/` 内新增 `core/` 命名空间，旧模块保留并逐步变成薄适配器：

```
src/offline_mask/
├── core/                       # 新增：独立于 UI 与 Vault 的引擎
│   ├── __init__.py             # 导出 scan / redact / verify / restore
│   ├── models.py               # Finding / ScanResult / RedactPlan / VerifyResult / Policy
│   ├── policy.py               # 由 domain/policy.py 迁入（保留旧路径 import 别名）
│   ├── scan.py                 # scan(input_data, options) -> ScanResult
│   ├── redact.py               # redact(scan_result, policy) -> RedactResult（文本/文档两路）
│   ├── verify.py               # verify(redacted_result, policy) -> VerifyResult（含语义重扫）
│   ├── mapping.py              # MappingVault 接口 + 内存/加密文件实现（项目级与任务级）
│   └── errors.py               # 统一错误码（PARSE_FAILED / UNCHECKED / LIMIT_EXCEEDED ...）
├── detectors/                  # 保留，作为 core 的内部实现（不变）
├── domain/                     # 保留：rules / rule_dsl / ruleset / aliases / contracts / errors
├── engines/                    # 保留：成为 core.redact 的“文档适配器”
├── vault/                      # 保留：store.py 改为调用 core；persistence.py 提供 MappingVault 存储实现
├── web/                        # Desktop 的本机网关；未来 api/ 作为第二个网关并列
└── cli.py
```

**为什么不是 update v1 §7.1 的 `app/ + core/ + policies/` 大搬家：** ①90 条测试与 `pyproject.toml`、`packaging/docmask-basic.spec` 都基于 `src/offline_mask`；②目录名变化不产生任何用户价值；③文档本身注明“这只是目标结构，不要求一次性完成全部拆分”。**等价收益：** `core/` 不 import `vault/`、`web/`、`fastapi`；用一条测试守卫这个依赖方向（类似现有 `tests/test_dependency_contract.py`）。

### C.2 内部接口

```python
# core/__init__.py  —— 第一阶段：同步 Python 接口，不引入 HTTP
def scan(input_data: TextInput | DocumentInput | BatchInput, options: ScanOptions) -> ScanResult: ...
def redact(scan_result: ScanResult, policy: Policy) -> RedactResult: ...
def verify(redacted_result: RedactResult, policy: Policy) -> VerifyResult: ...
def restore(redacted_result: RedactResult, mapping_vault: MappingVault) -> RestoreResult: ...
```

契约要点：

| 接口 | 输入 | 输出 | 说明 |
|---|---|---|---|
| `scan` | `TextInput(text, locator?)` 或 `DocumentInput(path/bytes, filename)` 或批量；`ScanOptions(categories, rules, whitelist, keywords, ocr, max_bytes, timeout)` | `ScanResult(findings[], coverage, warnings, detector_version, rule_version)` | 文本走 `detect_text`；文档走 `engines.extract()` → 逐 unit `detect_text`；**不写项目状态** |
| `redact` | `ScanResult` + `Policy`（每类别策略、模式、alias 生成器、人工保留清单） | `RedactResult(artifacts, expected_units, applied[], retained[], mapping_delta)` | 文本直接做 edits；文档调 `engine.render()` 到调用方给的路径；**不落盘 Vault** |
| `verify` | `RedactResult` + `Policy` | `VerifyResult(engine_checks, rescan_findings[], status=passed/failed/unverifiable, unchecked[])` | 引擎校验 + 语义重扫（见 C.6） |
| `restore` | `RedactResult` + `MappingVault` | `RestoreResult(text_or_files, replaced, used_aliases)` | 仅 alias 模式可还原；按 vault 作用域取映射 |

**兼容层：** `VaultStore.add_record` 改为 `scan(unit_text...)` 的下游消费者；`VaultStore.export` 改为 `redact() + verify()` 的编排器。对外 HTTP 与 UI 行为不变，先用现有 90 条测试做回归门。

### C.3 统一 Findings 数据模型

```jsonc
{
  "id": "f_000123",
  "file_id": "rec_ab12…",            // 文本任务为 null
  "category": "job_title",            // 产品类别（B.2）
  "entity_type": "job_title",         // 细分类，兼容现有 label
  "original_text": "财务部部长",       // 仅存在加密 Vault / 内存；导出报告不得带原文
  "start": 6, "end": 11,
  "locator": {                        // 取代散落的 unit_id / meta
    "unit_id": "u0012", "kind": "docx_paragraph",
    "page": null, "sheet": null, "row": null, "col": null, "table_id": null
  },
  "confidence": 0.86,
  "confidence_band": "confirm",       // certain | confirm | suggestion
  "source": "context",                // builtin | label | stat_ner | context | custom_rule | custom_keyword | manual
  "detector_id": "ctx:person_title_dept",  // 取代 rule_id 的特例，规则 id 统一命名
  "rule_id": "ctx:person_title_dept",
  "suggested_action": "replace",      // replace | keep | review
  "status": "pending_review",         // accepted | pending_review | suggestion | rejected
  "mode": null,                       // alias | partial | full | blank
  "note": "",
  "detector_version": "2026.12.1",
  "rule_version": 7,
  "verify_state": "unverified",       // unverified | passed | residual | unverifiable
  "history": [{"at": "…", "by": "user", "action": "accepted"}]
}
```

与现有结构的映射：`Candidate` 是“未落库的 Finding”；`Hit` 是“落库后的 Finding（+ entity_key/order）”；`PreviewHit` 是“预览投影”。实现上可让 `Hit` 继承/组合 `Finding`，旧字段名保留（`unit_id/start/end/value/label/rule_id`）以避免大改前端；新增字段全部可选默认值。**[需重构，约 2–3 天]**

### C.4 规则执行机制与策略文件

- **策略文件**采用可版本化 JSON（与现有 `offline-docmask/ruleset/v1` 对齐，升 `v2` 增加 `categories` 段）：

```jsonc
{
  "format": "offline-docmask/ruleset/v2",
  "ruleset_id": "default-cn-office",
  "version": "2.0.0",
  "categories": {
    "person":      {"enabled": true, "policy": "replace", "min_auto_accept": 0.90},
    "job_title":   {"enabled": true, "policy": "replace", "min_auto_accept": 0.90},
    "department":  {"enabled": true, "policy": "replace", "min_auto_accept": 0.90},
    "organization":{"enabled": true, "policy": "replace", "min_auto_accept": 0.90},
    "project":     {"enabled": true, "policy": "replace", "min_auto_accept": 0.90},
    "contact":     {"enabled": true, "policy": "replace"},
    "amount":      {"enabled": true, "policy": "replace"}
  },
  "lexicons": {
    "job_titles": ["董事长", "总经理", "财务负责人", "部长", "主任", "…"],
    "department_suffixes": ["部", "处", "科", "室", "中心", "办公室", "事业部", "研究院", "委员会"],
    "org_suffixes": ["有限公司", "集团", "研究院", "事务所", "银行", "医院", "大学", "协会", "…"],
    "project_suffixes": ["项目", "工程", "计划", "课题", "专项", "建设项目"]
  },
  "builtin": {"disabled": [], "extended": true},
  "custom": [], "whitelist": []
}
```

- **执行顺序不变：** `builtin → label/context/stat（启发式） → keywords → custom → 白名单 → 重叠消解`；`context` 与 `stat` 放启发式 tier（`domain/policy.py:23-28`），不覆盖确定性规则与用户显式规则。
- **默认策略文件随包分发**（`policies/default/*.json` 或打包进 `src/offline_mask/core/builtin_policy.py`）；用户可导出/导入（沿用 `RulesetManager`）。
- **版本与审计：** 每次规则/策略变更记 `rule_version` + checksum（现有 `_commit_rules`，`store.py:653-695`），导出报告/复检记录引用同一版本号，保证“当时用什么规则判的”可追溯。

### C.5 映射管理机制

| 要求（update v1 §4.4） | 现状 | 设计 |
|---|---|---|
| 映射按项目或任务隔离 | 项目级（`project.entities`/`alias_owner`） | `MappingVault` 接口支持 `scope="project"｜"task"`；任务级 mapping 独立密钥/独立文件，前缀含 `task_id` |
| 不同用户默认不共享 | 单用户本机 | API 时代：`scope=(api_key_id, task_id)`，键空间隔离；查询/还原必须同 scope |
| 映射文件加密存储 | 实现在 `project` 加密 Vault 里；导出目录 `_private/alias-map.json` 是明文 JSON（`export.py:470`） | 导出私有映射保持本机文件权限（当前 0600），API 默认不写明文映射文件；任务映射 AES-GCM（可复用 `persistence.py` 的 DPAPI/密钥机制），TTL 到期销毁 |
| 恢复操作权限检查 | 无（本机会话即可） | API：必须持对应 API Key 且带 `mapping_token`；Desktop：维持本机会话 |
| 映射支持过期和销毁 | 无（只随项目存在） | `MappingVault.destroy(scope)` + TTL（默认 24h，可配）；导出历史仍保留在项目 Vault 中不受影响 |
| 不在普通日志记录原始敏感信息 | 已做到（`audit.py` 只记元数据；`restore` 记 chars/replaced） | API 调用日志沿用同原则 |

### C.6 独立复检机制

```
redact()产物
   │
   ├─(1) 引擎级 verify（现有 engines/*.verify）
   │      失败 → VerifyResult.status=failed，阻断导出/返回 422
   │
   └─(2) 语义级重扫（新增 core/verify.py）
         对每个导出件重新 extract → 逐 unit detect_text（同一 policy）
         剩余 findings 与“人工保留清单（code+span）”比对：
           · 全部属于保留清单 → passed，附 residual_retained 列表
           · 出现清单外的新命中 → failed，逐条列 category/entity_type/位置/置信度（不带原文）
           · 有单元无法提取/OCR 失败 → unverifiable（除非 policy 显式允许）
```

- **独立性要求：** 不得复用第一次 `ScanResult` 的 findings；必须从导出件重新抽取文本、重新执行检测；使用与第一次相同的 policy 版本（记录版本号）。
- **误报处理：** 重扫可能命中原 alias 的形态（如 `PHONE_001` 不会命中手机号规则，但 `13500000000` 若本身是代号则另说）；对 alias 生成器加“代号不得命中任何启用规则”的自检（现有 `validate_alias` 只检查不含原文）。把“保留清单”作为白名单传入。
- **性能：** 重扫是同量级的一次扫描+解析，导出时间约增加 1 倍；可并行按文件处理（引擎本身无共享状态，`preview_locks` 模式可复用）。

### C.7 文件处理能力与错误处理机制

- **文件处理**：`core.redact` 对文档走 `ENGINES[fmt].extract/render/verify`；新增格式只需实现三方法并在注册表登记（现状 `vault/store.py:44-50` 与 `cli.py:25-28` 两处硬编码注册表——重构时合并为一处）。
- **错误分类（统一错误码）：**

| 场景 | 错误码 | 行为 |
|---|---|---|
| 文件损坏/格式不支持 | `PARSE_FAILED` / `UNSUPPORTED_FORMAT` | 导入即失败并明示；批量导入逐项记录，不阻塞其余 |
| 加密/宏/压缩炸弹 | `UNSAFE_DOCUMENT` / `UNSUPPORTED_ENCRYPTED` | 拒绝处理（现有 `base.py:78-107`、`docx.py:236-237`） |
| 部分内容无法检查（OCR 失败页、超嵌入图上限、嵌入对象/图表/SmartArt） | `PARTIAL_UNCHECKED` | 不失败，但 `coverage.unchecked>0`，导出清单显示，`safeForExternalAI=false` |
| 超限（文件/文本/数量/时间） | `FILE_TOO_LARGE` / `TEXT_TOO_LARGE` / `LIMIT_EXCEEDED` / `TIMEOUT` | 拒绝，不产生部分输出 |
| 复检残留 | `VERIFY_RESIDUAL` | 阻断导出或返回明确失败结果（API） |
| 内部异常 | `INTERNAL_ERROR` | 不泄露路径/原文（现有 `web/app.py:207-210` 已如此） |

### C.8 测试方案

| 层 | 内容 | 现状 |
|---|---|---|
| 单元测试 | `scan/redact/verify/restore` 契约、Finding 模型、类别开关、置信度分流、上下文模板、词表 | 新增（现有 `tests/` 可保留） |
| 引擎回归 | 现有 90 条全部保持通过；新增 12 类各 ≥1 条正/负例 | 现有 + 扩充 |
| 集成测试 | Desktop 三步流程对应的 API 端到端；导出→复检→报告 v2 | 扩展现有 `test_p0_e2e.py` |
| 安全测试 | ZIP 炸弹/路径穿越/DTD/宏/加密文档/超限/恶意正则回溯 | 现有覆盖，保持 |
| 语料测试（质量） | `tests/corpus/` 授权样本（脱敏后入库），`scripts/eval_metrics.py` 输出 Precision/Recall/漏检率/误报率（按类别×格式） | **缺失，建议建** |
| 依赖守卫 | `core/` 不得 import `web/`、`vault/`、`fastapi` | 新增，模式照 `test_dependency_contract.py` |

### C.9 Desktop 与 API 如何复用同一套核心

```
Desktop (web/app.py 路由) ──┐
                            ├──► core.scan / redact / verify / restore ──► detectors / engines / policy
API (web/api_v1.py 未来)  ──┘
                            │
                    MappingVault（项目级 / 任务级）
```

- Desktop 路由保留现有 `/api/projects/...` 形状（前端不动），内部改为调 `core`。
- API 路由（未来 `/api/v1/*`）只做“鉴权 + 限流 + 参数校验 + 调 core + 序列化结果”，不依赖项目模型；需要项目时通过 `MappingVault` 而非 `VaultStore`。
- Audit 工具（未来）只依赖 `core.scan` 与 `Policy`，不依赖 Desktop。

### C.10 分步迁移（每步都可独立回归）

| 步骤 | 内容 | 退出条件 |
|---|---|---|
| 1 | 新增 `core/models.py`（Finding）与 `core/scan.py`（包装 `detect_text`）；`Hit` 增加 `category/confidence_band` 字段 | 现有 90 条全过 |
| 2 | 新增 `core/redact.py`、`core/verify.py` 文本路径；`VaultStore.export` 对 txt/md/csv 改走 core | 相关测试过 |
| 3 | 文档路径接入、`MappingVault` 接口与项目级实现；`VaultStore.export/restore` 全面改走 core | 全量测试过 + e2e |
| 4 | `core/` 依赖守卫测试；清理 `VaultStore` 中已下沉的重复逻辑 | 依赖守卫通过 |
| 5 | 之后才允许开始 API MVP | — |

---

## 5. 任务 D：API MVP 可行性

### D.1 接口设计（update v1 §4.2 + §5.3 范围）

| 方法与路径 | 请求（JSON） | 响应要点 |
|---|---|---|
| `GET /api/v1/capabilities` | — | 版本、支持的格式、类别、策略版本、限制（大小/超时） |
| `POST /api/v1/scan` | `{text, options:{categories, ruleset?}}` 或 multipart `file` | `{findings:[{id,category,entity_type,start,end,confidence,confidence_band,source,suggested_action,status}], summary, coverage, warnings, versions}` —— **默认不回传 `original_text`**（避免把原文再吐一遍）；`include_original=true` 需显式开启 |
| `POST /api/v1/redact` | `{text, policy}` 或 `{task_id}` 或 multipart `file`+`policy` | 文本：`{text, summary, verify, mapping_token}`；文件：二进制（或 base64 / 临时下载地址）+ 响应头 summary |
| `POST /api/v1/verify` | `{task_id}` 或 `{text, policy}` 或 multipart | `{status, residual:[…], unchecked:[…], engine_checks}` |
| `POST /api/v1/restore` | `{text, mapping_token}` 或 multipart | `{text}` / 文件；必须校验 `mapping_token` 与作用域 |
| 批量任务（可选，MVP 后） | `POST /api/v1/jobs` + `GET /api/v1/jobs/{id}` | 复用 `web/tasks.py` 模式 |

**第一阶段只做同步接口**（单文件/单文本），不引入队列与分布式调度；多文件批处理用“多次调用”或第二阶段加 jobs。

### D.2 文本与文件处理

- **文本**：走 `core.scan`/`core.redact` 的文本路径，无临时文件、无 OCR。
- **文件**：复用现有 100 MB 上限、格式白名单、安全校验（`engines/base.py`、`store.py:51, 330-371`）；`multipart` 上传到受限临时目录（0700，随机名），处理完**立即删除**（现有 `web/app.py:316-350` 的写法可复用）；禁止按文件名写盘（只存随机名）。
- **策略**：请求可传 `ruleset`（`offline-docmask/ruleset/v2`）或 `category_switches`，或服务器预置 `default`/`custom` 策略文件（`policies/` 目录，对应 §7.1）。
- **默认不保存原文**：请求正文与上传文件仅在内存/临时文件存活于单次请求；日志仅记录元数据。

### D.3 身份认证

- **API Key**（MVP）：`Authorization: Bearer <key>`；服务端只存 `sha256(key)` + 名称 + 权限（scan/redact/restore）+ 是否启用；首次生成时明文只显示一次。配置文件/数据库：单文件 JSON（0600）或 SQLite；不引入 Redis。
- **与现有 Desktop 会话分离**：`/api/v1/*` 走 API Key 中间件，不走 Cookie；默认只监听 `127.0.0.1`，`--host 0.0.0.0` 为显式选项（供企业内网单机部署）。
- **还原权限**：`restore` 单独权限位，默认关闭；`mapping_token` 由 `redact` 返回，绑定 API Key 与任务。
- **密钥轮换/撤销**：`DELETE /api/v1/keys/{id}` 或配置文件删除 + 重启；MVP 不做自助管理界面。

### D.4 文件大小、请求超时与并发控制

| 项 | 建议 | 现状可复用 |
|---|---|---|
| 文本上限 | 1–5 MB（可配） | 现有 restore 20 MB 上限可参考 |
| 文件上限 | 100 MB（沿用 `MAX_FILE_BYTES`） | `store.py:51`、`web/app.py:327-329` |
| 处理超时 | 请求级 `asyncio.wait_for`（如 120 s）包裹 `run_in_threadpool`；超时返回 504 且删除临时文件 | 无，需加 |
| 正回溯 | 现有规则 DSL 超时（`rule_dsl.py:42, 246, 259`） | 已有 |
| 并发 | 单进程 uvicorn + 有限线程池（默认 4）；引擎无共享可变状态；Vault/项目锁仅在 Desktop 路径；API 路径不经过项目锁 | `web/app.py` 的 `preview_locks` 思路可参考 |
| 限流 | 每 Key 令牌桶（内存实现即可，如 60 次/分） | 无，需加 |
| 取消 | 超时即断；不做协作式取消（MVP） | `task_control.py` 可留作二期 |

### D.5 映射数据保护

- 任务级 `MappingVault`：`task_id = random 128bit`；`mapping_token = HMAC(server_secret, task_id|key_id)`；映射内容 AES-256-GCM 加密存本地文件或内存（MVP 可选“仅内存 + TTL”，进程退出即失）；TTL 默认 24h 定期清理；`destroy` 立即删除。
- **隔离**：`restore` 时按 `(key_id, task_id)` 取映射，不同 Key 或不同任务互不可见；对应 §4.4 “一个用户或会话不能恢复另一个用户的映射”。
- 响应中的文件产物存 `TASK_DIR/<task_id>/`（0700），下载一次或 TTL 后清理。

### D.6 最小必要日志

- 复用 `vault/audit.py` 的“只写元数据”模式，但 API 日志单独落 `api-audit.jsonl`：`time, key_id, route, status, bytes_in, bytes_out, duration_ms, findings_count, categories_count, error_code`；**不写原文、不写 findings 文本、不写映射**。
- 可选请求 ID（`X-Request-Id`）便于排错。

### D.7 部署到普通 Linux 服务器

- 依赖：现有 `requirements.txt` 已含 fastapi/uvicorn；`pywin32` 是 Windows-only 标记（`; sys_platform == "win32"`），Linux 不装；Vault 主密钥在非 Windows 用 `RAW1`（`persistence.py:89-92`）→ 需补“主密钥文件权限 0600 + 启动告警”或环境变量注入。
- 启动：`uvicorn offline_mask.web.api:app --host 127.0.0.1 --port 8787` + systemd 单元（Restart=on-failure、User=专用低权限、NoNewPrivileges、`ProtectSystem=strict`、`ReadWritePaths` 仅限数据目录）；反代层做 TLS。
- 不引入：Redis、Kafka、Kubernetes、消息队列（与 §7.2 一致）。

### D.8 如何保证 API 故障不会造成数据泄露

1. **Fail-closed**：任何扫描/解析/复检异常返回错误，**绝不**“原样透传”输入当作成功结果；响应中 `verified:false` 不得被调用方误判为已脱敏（HTTP 状态码 4xx/5xx 明确）。
2. **默认不落原文**：临时文件单请求生命周期；异常路径 `finally` 清理（现有导入/还原端点的写法可复用）。
3. **日志最小化**（D.6）。
4. **错误信息不携带原文/路径**（现有 `web/app.py:182-210` 的稳定错误码风格）。
5. **映射加密 + 作用域隔离 + TTL**（D.5）。

### D.9 现状缺口与可行性结论

| 能力 | 现状 | 说明 |
|---|---|---|
| HTTP 服务框架 | [已实现] | FastAPI，可加新路由 |
| API Key 认证 | [未实现] | 现只有本机会话 Cookie |
| `/api/v1/*` 接口 | [未实现] | 现全为 `/api/projects/...` |
| 引擎级接口（核心依赖） | [需重构] | 见任务 C；API 必须先有 `core.scan/redact/verify` |
| 请求大小/超时/限流 | [部分实现] | 仅有单文件 100 MB 上限 |
| 最小化日志 | [部分实现] | `audit.py` 可参考，API 需独立日志 |
| 映射任务级隔离/TTL | [未实现] | 仅项目级 |

**结论：可行，风险中低，前置条件是任务 C 完成。** 单人约 **6–12 人日**（路由与 Key 2–3、限制与超时 1–2、MappingVault 任务级 2–3、文档与集成示例 1–2、测试 2）。不建议提前做用户管理/租户/控制台（与 §5.3 一致）。

---

## 6. 任务 E：AI 数据安全审计 MVP 可行性

> 定位：**离线分析已有记录，发现风险并形成审计证据；不是实时拦截，也不是“员工监控系统”。** 需在 Desktop 与 Engine 稳定后验证。

### E.1 可以接入哪些日志、各能得到什么

| 数据源 | 典型可得字段 | 能证明什么 | 能否拿到请求正文/附件内容 |
|---|---|---|---|
| 浏览器访问记录（History SQLite） | 时间、URL、标题 | 访问过某 AI 服务；标题可能泄露主题 | 否（除非页面标题含关键词） |
| 企业代理日志（Squid/Bluecoat 等） | 时间、用户/IP、域名、URL、字节数；若开启 HTTPS 解密才有正文 | 访问行为；未解密时仅域名 | 通常否；解密代理才有 |
| DNS 日志 | 时间、源 IP、查询域名 | 访问过某域名（含子域可推断服务） | 否 |
| 防火墙日志 | 时间、源/目的 IP、端口、字节 | 连接行为（CDN/共享 IP 时甚至无法确定服务） | 否 |
| 终端安全/EDR 日志 | 进程、网络连接、文件操作 | 哪个进程访问了哪个 AI 域名 | 否 |
| AI 平台审计日志（ChatGPT Enterprise/文心/通义等） | 用户、时间、会话 ID、提示词/附件名（取决于平台） | 可确认提交了内容（平台提供了才有） | 平台若记 prompt 则有，否则仅元数据 |
| AI API 调用日志（企业自建网关/API 平台） | Key、时间、model、prompt/completion、token 数 | 确认提交内容 | **通常有**（取决于网关是否记录） |
| 企业内部 Agent 日志 | 会话、工具调用、输入输出 | 确认 Agent 送了哪些资料 | 视实现 |
| 用户主动提供的文档/记录 | 文档本身、导出聊天记录 | 可分析内容 | 有 |

**核心判断（与 §6.2 一致）：** 绝大多数企业现有日志**只能证明访问行为**，不能还原提交内容；“访问了 AI 域名”≠“泄露了敏感信息”。产品必须四态分明：`已确认敏感信息` / `疑似敏感信息` / `仅访问行为` / `无法获取内容`。

### E.2 统一事件模型与处理流程

```
导入日志/记录（CSV/JSONL/SQLite/浏览器 History/文本导出）
        │
        ▼  格式适配器（每源一个 parser）→ AuditEvent
        │
        ▼  AI 服务识别（域名/URL 规则库：openai.com、chatgpt.com、claude.ai、gemini.google.com、
        │  doubao.com、tongyi.aliyun.com、yiyan.baidu.com、kimi.moonshot.cn、deepseek.com …）
        │
        ▼  内容获取判定 content_state ∈ {full, partial, none}
        │      full/partial → 调 core.scan 得到 findings（不带原文入库，仅存类别/位置/哈希）
        │      none          → 只记“访问行为”
        │
        ▼  用户/时间/设备关联（user、ts、source、host）
        │
        ▼  风险记录 RiskRecord（confidence: confirmed / suspected / access_only / unable_to_verify）
        │
        ▼  人工复核（确认/排除/标注）
        │
        ▼  审计报告（HTML/Markdown/JSON）
```

**统一事件 schema（建议）：**

```jsonc
{
  "event_id": "evt_…",
  "ts": "2026-12-30T09:12:33+08:00",
  "user": "zhangsan" | "10.0.0.12" | null,
  "source": "proxy" | "dns" | "firewall" | "browser_history" | "ai_platform" | "ai_api" | "agent" | "manual",
  "destination": {"domain": "chatgpt.com", "ip": "…", "url": "…"},
  "ai_service": "chatgpt" | "unknown_ai" | null,
  "action": "visit" | "submit" | "upload" | "api_call" | "unknown",
  "content_state": "full" | "partial" | "none",
  "content_ref": "evidence/blob_sha256…",   // 可选；默认不进库，指向授权保管的原始证据
  "content_meta": {"chars": 1200, "attachments": ["预算表.xlsx"]},
  "content_hash": "sha256(…)",               // 用于去重，不可逆
  "parse_notes": ["proxy log has no body"]
}
```

### E.3 与核心 Engine 的集成

- 只依赖 `core.scan` + `Policy`（任务 C）：对 `content_state=full/partial` 的事件文本调用 `core.scan(TextInput)`，得到 `findings`（类别/置信度/位置）；**不调用 `redact`**（审计不改原文）。
- 证据保存：原文内容不入库（或仅存加密 blob + 哈希，由用户显式开启“保留证据”并设 TTL）；报告里只引用 `event_id`、位置、类别、熵/哈希片段。
- 规则复用：同一份策略文件（类别开关）确保“审计看到的类别”和“Desktop 脱敏的类别”一致。

### E.4 风险记录与审计报告

| 字段 | 说明 |
|---|---|
| `risk_level` | `high/medium/low/info`（由类别 + 置信度 + 频次决定，仅作排序依据） |
| `certainty` | `confirmed`（内容可得且扫描命中高置信）/ `suspected`（低置信或部分内容）/ `access_only`（仅访问行为）/ `unverifiable`（无法获取内容） |
| `evidence` | `event_id`、时间、用户、目标服务、类别列表、位置、哈希 |
| `status` | `open / confirmed_by_reviewer / dismissed / needs_more_info` |

报告结构（MVP）：概览（时间范围、数据源、事件总数、四态计数、Top 服务/用户/类别）→ 高风险条目（含证据定位）→ 疑似条目 → 仅访问行为统计 → 无法判定说明 → 方法学与局限（明确写“仅凭访问记录不能认定泄露”）。

### E.5 误报控制

1. **服务识别**用“域名规则库 + 置信度”：精确域名=高，共享域名/子域=中，未知域名=仅记录不归类 AI；规则库可维护、可版本化。
2. **四态输出**本身即防误报：不把 `access_only` 写成“泄露”。
3. **低置信不放 confirmed**；`core.scan` 的 `confidence_band` 直接映射。
4. **去重与基线**：同一 `(user, service, content_hash)` 合并计数；白名单域名/合法业务用途可排除。
5. **人工复核闭环**：每条风险可标记确认/排除，排除原因进入统计。

### E.6 现状缺口、成本与结论

| 能力 | 状态 |
|---|---|
| `core.scan`（见任务 C） | [需重构] 前置 |
| 日志 parser（CSV/JSONL/浏览器 History 等） | [未实现] |
| AI 服务域名规则库 | [未实现]（现有规则全是 PII/技术资产，不含 AI 服务） |
| 事件模型/关联/风险记录/复核 UI/报告 | [未实现] |
| 证据加密保管 | [部分实现] 可复用 Vault 加密原语，但无此业务 |

**结论：技术上可行，产品不确定性最高。** 单人 **10–18 人日** 可做出离线 MVP（parser 3–5、服务识别 1–2、风险与报告 3–5、简单复核页/CLI 2–3、测试 2–3）。**建议：** 不并入 Desktop 主线；作为独立 CLI/小工具在 Desktop 2.0 + Engine 稳定后，用“真实且授权的测试日志”先验证 3–5 家潜在用户是否真有数据可分析、是否愿意为报告付费（对应 §8.4）。**最大风险不是开发量，而是“客户没有正文日志 → 报告只有访问行为 → 价值不成立”。**

---

## 7. 任务 F：开发成本与风险评估

> 估算假设：单人全职、熟悉现有代码；单位“人日”= 8 小时；不含需求等待、真实语料收集与客户沟通；不含已有 90 条测试的维护时间。所有数字是规划用估算，不是承诺。

### F.1 分阶段评估

| 阶段 | 预计工作量 | 代码改造风险 | 技术依赖 | 长期维护成本 | 单人可行性 | 需要外部服务 | 可推迟部分 |
|---|---|---|---|---|---|---|---|
| **Desktop 2.0**（阶段一） | **15–25 人日**：①识别整改（类别体系+词表+上下文+置信度分流）6–10；②三步 UI 拆分与改造 5–8；③差异高亮/批量/撤销 3–5；④导出检查清单+报告 v2+复检语义版 3–5；⑤真实/合成测试集与指标脚本 2–4 | **中**：动 `_new_hit` 初始态与报告口径会影响现有测试断言（如 `test_p0_e2e`、`test_text_verify_counts`）；建议分 3–4 个小 PR，每步跑全量测试 | 无新依赖可选；**OCR 可选安装**现状保持；词表纯 Python | 中：词表/模板需随场景迭代 | **高**：纯本机、无外部服务 | 无 | 版面预览优化、统计 NER 扩训练、规则包加密签名 |
| **Engine 抽离**（阶段二） | **8–14 人日**：Finding 模型 2–3；`core.scan/redact/verify` 4–6；`MappingVault` 2–3；依赖守卫与测试 1–2 | **中**：最大风险是 891 行 `VaultStore` 改调用方时引入行为差异；用 90 条测试 + 新增契约测试兜底；不改 HTTP 契约则前端零影响 | 无 | 低-中：边界清晰后维护更省 | **高** | 无 | 文档路径迁移可分两批；`policies/` 目录物理迁移可推迟 |
| **API MVP**（阶段三） | **6–12 人日**：路由+Key 2–3；限制/超时/限流 1–2；任务级 MappingVault 2–3；文档+示例 1–2；测试 2 | **低-中**：新增路由不动旧路由；复用现有安全原语 | 依赖阶段二；无新基础设施（不引入 Redis/Kafka） | 中：对外兼容性、Key 管理 | **高**：普通 Linux 单机即可 | 无（可选反向代理 TLS 由用户自备） | 批量 jobs、Key 自助管理、计费 |
| **Audit MVP**（阶段四） | **10–18 人日**：parser 3–5；AI 服务库 1–2；风险/报告 3–5；复核界面或 CLI 2–3；测试 2–3 | **中-高**：日志格式碎片化；需求未验证 | 依赖阶段二；只读本地文件 | 高：不同客户日志格式持续适配 | **中**：开发可行，但销售/交付不确定 | 无强制；真实日志需客户授权 | 实时接入、浏览器插件、SIEM 集成（明确不做） |
| **商业化**（阶段五） | 不预估开发，先验证需求 | — | — | — | — | — | 规则包、企业配置管理、私有化部署 |

### F.2 应当删除、合并或推迟的功能

| 项 | 建议 | 理由 |
|---|---|---|
| `safeForExternalAI` 现有判定 | **改语义（等价于删除旧口径）** | 现口径会产生错误安全感（A.4 第 6 条） |
| 脱敏模式条（四模式）在主界面 | **合并**到高级设置，默认 alias | 降低首屏认知负担 |
| 规则包管理、自定义规则、内置规则目录 | **合并**进“高级设置”抽屉 | 它们是进阶能力 |
| 版面预览 | **推迟/折叠**到“更多视图” | 非主流程必需 |
| 文本/批量/文件还原 | **合并**为二级页“还原工具” | 保留价值、不占主流程 |
| 统计 NER 的继续扩类 | **推迟**到 L2/L4 规则验证后再评估 | 先解决职务/部门/项目；避免“为召回乱替换” |
| 语音/视频/压缩包审计、实时拦截、浏览器插件 | **不做/推迟**（与 §9 一致） | 超出产品定位 |
| API 多租户/控制台/审批流 | **推迟** | 未验证需求 |
| Audit 的实时监控/SIEM 对接 | **不做** | 与 §6.3/§9 一致 |
| `ui/` 现有 CSS（99 KB） | **保留**，不重写设计系统 | 重排结构即可，避免无谓重做 |

### F.3 建议开发计划（在 update v1 §十 的五阶段内的细化）

**阶段一 · 第 1 批（识别止血，约 4–6 人日）：**
1. `rules.py` 增加 `CATEGORIES` 与 12 类映射；`job_title` 等 label 归位。
2. 置信度分流：`_new_hit` 初始状态规则化（certain→accepted，confirm→pending_review，suggestion→suggestion）；为兼容旧测试可先加开关，默认新行为。
3. 新增 L2 词表（职务/部门/组织/项目后缀）与检测器；`extended` 默认 `True`（或拆成 `categories` 默认值）。
4. 把 A.4 的四句做成新测试 `tests/test_context_entities.py`，断言职务/部门/项目/人名均被识别（先红后绿）。

**阶段一 · 第 2 批（三步 UI，约 5–8 人日）：**
1. `App.tsx` 顶层改为 stepper；三个现有工作区按 B.9 拆分搬迁。
2. 新增 `CategoryBar`（类别开关 + 统计：已识别/已处理/待确认/保留）。
3. 命中清单按类别分组 + 置信度徽标 + 批量接受/取消（新后端 `hits/batch`）+ 客户端撤销栈。
4. `preview_redaction` 返回 `replacements`，前端 compare 右栏做差异高亮。

**阶段一 · 第 3 批（安全门与复检，约 4–6 人日）：**
1. 结构化 `coverage.unchecked`（PDF/图片/Office 的 OCR 失败、上限截断、嵌入对象计数）。
2. `report.json` 升 v2：新增 6 项计数 + `verify`；`safeForExternalAI` fail-closed；导出报告 UI 清单化。
3. `core/verify.py` 语义重扫接入导出流程（先在文本/Office 生效，PDF/图片随后）。
4. 新测试：解析失败/部分未检查不显示“可外发”。

**阶段一 · 第 4 批（质量基线与收尾，约 2–4 人日）：**
1. 建 `tests/corpus/`（合成 + 授权脱敏样本）与 `scripts/eval_metrics.py`（Precision/Recall/漏检率/误报率，按类别×格式输出）；基线结果写入文档。
2. 更新 README/docs 索引；回归全量测试。

**阶段二/三/四** 按 update v1 顺序推进；**每阶段开始前用本报告对应章节做设计复核，结束后以 §十 验收标准验收。**

### F.4 质量度量（当前缺失、建议补）

| 指标 | 定义 | 统计方式 |
|---|---|---|
| Precision | 命中中真实敏感的比例 | 语料标注 `expected_spans`，`tp / (tp+fp)` |
| Recall | 真实敏感被命中的比例 | `tp / (tp+fn)` |
| 漏检率 | `1 - Recall` | 同上 |
| 误报率 | `fp / (fp+tp)` 或按千字误报数 | 同上 |
| 解析成功率 | 能成功 extract 的文件占比 | 按格式 |
| 导出完整性 | 导出件可被目标软件/引擎重新解析且预期文本一致 | 现有 verify + 打开抽检 |
| 复检发现率 | 语义复检发现“第一次漏掉”的残留比例 | 注入漏检的对抗样本 |

**语料最小集合（对齐 §3.4）：** 人员信息、职务/组织信息、财务资料、项目资料、合同、技术文档、表格、扫描件、混合格式各 ≥5 个样本；每个样本带人工标注的 `expected_spans`（类别 + 起止）。**只使用授权资料，入库前脱敏；不把任何真实客户原文放进仓库。**

---

## 8. 本轮结论与建议下一步

1. **本轮（按第十二章）只交报告，未动任何业务代码。** 报告结论均可回溯到文件/行号或实测数据；涉及“判断”的部分已标为设计建议。
2. **最值得先做的三件事（按投入产出排序）：**
   - **① 识别止血**（F.3 第 1 批）：类别体系 + 置信度分流 + 职务/部门/项目词表与上下文关联——直接回应“职务没识别、只认出邮箱”的反馈；用 A.4 四句做回归。
   - **② 安全门口径**（F.3 第 3 批）：`safeForExternalAI` fail-closed + 导出检查清单六项 + 语义复检——消除“错误安全感”，这是“可信”定位的底线。
   - **③ 三步信息架构**（F.3 第 2 批）：把高级能力收进抽屉、把类别开关和检查清单推到面前——直接回应“界面复杂”。
3. **Engine 抽离在阶段一之后立即做**（8–14 人日），它是 API 与 Audit 的共同前置；不做 Engine 抽离就开 API，只会复制一份 `VaultStore`。
4. **API 与 Audit 暂缓**：等阶段一验收（真实用户完成基本脱敏、导出件可复核）后再投入；Audit 先做需求验证再写代码。
5. **开源前提待决策：** 仓库当前无 LICENSE；`PyMuPDF` 为 AGPL-3.0/商业双许可（见 `docs/evaluate_result.md` 摘要），若核心要按宽松许可证开源，需先确定 PDF 引擎策略——这是产品/法务决策，不影响本轮技术方案，但影响“开源核心”路线能否成立。

---

## 附录：本报告引用的关键文件与行号索引

| 主题 | 位置 |
|---|---|
| 内置/扩展规则与 label 表 | `src/offline_mask/domain/rules.py:6-26, 53-112, 119-127, 130-145` |
| 识别主入口与分层消解 | `src/offline_mask/domain/policy.py:16-55, 58-111` |
| 标签锚定 NER 词表与规则 | `src/offline_mask/detectors/label_ner.py:31-75, 80-124` |
| 统计 NER 模型元数据 | `src/offline_mask/detectors/stat_ner_model.json`（53,114 字节，9,043 合成句） |
| 规则 DSL / 作用域 / 白名单 | `src/offline_mask/domain/rule_dsl.py:95-195, 202-270, 293-368, 371-380` |
| 规则包格式 | `src/offline_mask/domain/ruleset.py:22, 130-152` |
| VaultStore 职责与识别落库 | `src/offline_mask/vault/store.py:94-110, 267-310, 320-441, 613-637, 653-695, 698-780, 824-885` |
| 导出/报告/映射/还原 | `src/offline_mask/vault/export.py:69-137, 140-248, 251-293, 301-524, 527-563` |
| 引擎安全（ZIP/XML） | `src/offline_mask/engines/base.py:78-107, 127-141, 148-158` |
| 文本引擎 verify | `src/offline_mask/engines/text.py:103-130` |
| DOCX 覆盖/提示 | `src/offline_mask/engines/docx.py:40, 232-323` |
| XLSX 隐藏表与批注 | `src/offline_mask/engines/xlsx.py:115-130, 172-174` |
| PPTX 抽取与剥离范围 | `src/offline_mask/engines/pptx.py:41-43, 334-413` |
| 本机 API 中间件/路由/任务 | `src/offline_mask/web/app.py:148-180, 213-228, 230-677` |
| 会话守卫 | `src/offline_mask/web/session.py:14-52` |
| 后台任务 | `src/offline_mask/web/tasks.py:26-360` |
| 持久化加密 | `src/offline_mask/vault/persistence.py:61-99` |
| 操作审计（仅元数据） | `src/offline_mask/vault/audit.py:1-58` |
| 启动器 | `launcher.py:88-130` |
| CLI | `src/offline_mask/cli.py:21-28, 342-380` |
| 前端导航与工作区 | `ui/src/App.tsx:1017-1030, 1115-1200` |
| 审阅工作台 | `ui/src/components/ReviewWorkspace.tsx:343-353, 751-820, 1014-1070, 1119-1390` |
| 导出与还原 | `ui/src/components/HandoffWorkspace.tsx:85-120, 456-820, 816-1214` |
| 规则工作区/规则包/高级规则 | `ui/src/components/RulesWorkspace.tsx:20`、`RulesetManager.tsx:69-106`、`AdvancedRulesPanel.tsx:18-31` |
| 测试跳过条件 | `tests/test_p1_office_legacy.py:12-14`、`tests/test_phase2_formats.py:19-21`、`tests/test_image_ocr.py:25`、`tests/test_pdf_embedded_ocr.py:23,52,102,142` |
| 便携包排除 OCR | `packaging/docmask-basic.spec:38-40` |
