# 全量功能实现方案：个人自用离线文档脱敏工具

> **状态**：实施规划文档（本轮只做调研、架构设计与实施规划，不含业务代码）。
> **输入基线**：`docs/analysis.md`（localmask 26.12.19 安装包只读分析·扩展核验版）、`docs/design.md`（MVP 设计蓝图）、`app/`（P0/P1 现状实现与验收记录）。
> **编写日期**：2026-12-23（第一版）；**2026-12-23 第二轮修订**：经用户授权对原安装包解压副本执行**动态分析**（合成 canary 语料 + GUI 试用额度内实际脱敏 + 输出多通道复检 + 落盘/网络取证），U1–U16 大部分未知项升级为实证结论，见 §2.4；推荐架构结论不变，新增安全设计要点与决策项 D9。
> **目标**：把当前 P0/P1 原型发展为功能尽量对齐原软件（localmask 26.12.19）**所有可证实用户可见功能面**的个人自用离线文档脱敏工具；优先保安全与内容正确，允许合理范围内版式变化与签名失效，不得以删除正文/图片/表格/批注等功能内容冒充完整实现；客观受限项明确写出限制、验证办法与备选路线。

---

## 1. 执行摘要与推荐路线

**推荐架构：渐进式混合架构（Python 内核为主干，浏览器优先 UI，Tauri 2 桌面壳与重型组件作为 M3 可选层）。**

- **M1/M2 主干沿用现有路线**：FastAPI（仅回环）+ React/TS 静态前端 + Python 格式/规则/加密内核。理由：现有 P0/P1 代码资产（PDF 物理删除、OOXML 手术、会话安全、验证器）可直接复用；PDF 彻底清理、OOXML 全载体、加密、OCR/NER 生态在 Python 侧最成熟；单人自用场景下开发效率是第一约束。
- **Rust 不承担业务内核**。Rust 仅在两处可选出现：M3 的 Tauri 壳（复用同一套静态 UI 与本机服务，不重写核心）；以及若未来需要把"规则扫描热路径"抽成原生模块再考虑，本轮不做。
- **重型与不可控组件进程隔离**：LibreOffice 无头转换、ONNX 推理（OCR/NER/视觉）、大文件渲染全部跑在可取消的独立 worker 子进程，主进程只做编排与安全边界，与原软件"Rust 主进程 + LO 便携树 + ORT sidecar"的分层思路对齐，但用更高效的实现语言组合。

**核心结论**：
1. 当前 P0/P1 已覆盖约 20% 功能面（PDF 数字文本物理删除闭环、DOCX/XLSX 基础手术、别名审阅、外部文本还原），质量路径正确，应保留并强化，而非重写。
2. 最大缺口按风险排序：扫描件 OCR 闭环、四脱敏模式与策略引擎、持久化加密 Vault、规则引擎完整化（正则/通配/白名单/表头）、旧格式（DOC/WPS/RTF/XLS/ET/PPT）转换、文件级还原、CLI/MCP、视觉检测、CAD。
3. 全部工作分三个里程碑（M1 基线硬化 ≈18–26 人日；M2 扫描件与办公全格式 ≈35–50 人日；M3 对齐与自动化 ≈30–45 人日；合计约 83–121 人日，假设 1 名熟悉 Python/TS 的全职工程师）。
4. 高风险技术验证（V1–V7）前置到 M1 末启动，未达标即触发备选路线（见 §7.2），不悄悄缩小范围。
5. **第二轮动态分析（§2.4）确认**：原软件可实证行为与既有设计兼容，推荐架构与里程碑不变；新增三点硬性输入——① 原软件扫描件为"OCR 整页重建"路线而自研坚持像素擦除保原图（D9）；② 原软件 TEMP 明文 prepared PDF 退出残留，自研将"进程残留扫描"提升为发布门禁（§8.2 通道 9）；③ NER 边界不稳定（同串异上下文）实证，强化人工复核与实体合并（V4 样本组）。DOCX/XLSX/旧格式/图片/CAD 的实际脱敏行为因试用额度耗尽未动态验证，维持静态证据等级并在 V 系列实验中补齐。

---

## 2. 证据口径与关键未知项

### 2.1 证据等级定义（贯穿全文与差距矩阵）

| 等级 | 含义 |
|---|---|
| **A 原软件已证实** | 在安装包字节、解压清单、CLI 内嵌帮助或产品说明文本中直接观察到（静态直读）；证明"存在该接口/流程/文案"，不等于已动态证明在所有输入上正确 |
| **A+ 原软件动态实证** | 实际运行原软件（解压副本）观察到的行为（CLI 输出、GUI 操作、脱敏输出复检、落盘/网络取证）；限于本次观察样本，不等于在全部输入上成立。证据明细见 §2.4 |
| **B 仅推断** | 仅从字符串、依赖、日志名推断的能力；静态出现某库/文案 ≠ 功能可用 |
| **C 外部已核实** | 本轮通过官方文档/仓库核实的能力与许可（来源 URL 见 §9.1） |
| **D 设计决策** | 自研方案决策，无对齐义务 |
| **E 当前已实现** | 当前 `app/` 实现且由 pytest / 真实浏览器 e2e / 独立产物验收覆盖（见 `app/VERIFICATION.md`） |
| **P 部分实现** | 当前实现覆盖子集，验收口径见 README §3–6 |

### 2.2 关键未知项处理原则

`analysis.md` §三 的 U1–U16 未知项**已在本轮动态分析中大部分转正**（逐项实证结论见 §2.4，本节原则不变，证据等级已更新）：

- **U1（安装器行为）**：不复刻 NSIS 安装器；发行用"绿色便携目录 + 可选 Inno Setup/NSIS 简装"，见 §6.7。动态验证：原软件解压负载绿色目录可完整运行（§2.4 U1），该路线可行。
- **U2（原 IPC/UI 细节）**：不追求协议兼容，自定稳定 API（§6.5）；原 CLI 契约与退出码已动态实证（§2.4 U2），对齐参考。
- **U3（19 个加密 blob）**：不尝试解密；自研用开放权重模型替代（RapidOCR/PP-OCRv4、LAC-ONNX/UIE 类，均已核实可离线再分发，§9.1）。动态观察：模型进程内加载、无明文落盘（§2.4 U3）。
- **U4（模型精度）**：不接受"类名=精度"；V1/V4 实验用合成金标准语料定基线，未达标降级为"候选+人工复核"。动态已见 NER 边界不稳定实证（§2.4 U4/D-2），人工复核为必选项。
- **U5/U6（PDF 清理完备性、签章残留）**：验收标准高于原软件可观察行为——多通道泄漏扫描（提取文本/原始字节/解压流/重 OCR/像素）零残留才发布（§8.2）。动态实证：原软件数字 PDF 输出经 8 通道复检零残留（§2.4 U5）。
- **U7–U10（OOXML/旧格式/CAD 细节）**：全载体枚举 + 逐部件白名单；DWG 依赖用户提供的 ODA File Converter，不承诺字节级还原。扫描件策略差异见 §2.4 U10/D-1 与 D9。
- **U11–U13（规则引擎、加密边界）**：规则契约与存储布局已动态实证（§2.4 U11/U12/U13）；自研契约吸收实证结论（fancy-regex 语法门、add/update/remove 结构、信封加密、保护台账），威胁模型见 §6.4。
- **U14–U16（授权/额度/水印默认值）**：商业授权不复刻（额度按文件计数、授权门语义已实证，§2.4 U14）；水印/报表默认关闭并显式解锁（原软件默认值已实证，§2.4 U15）。

### 2.3 本轮补充调研结论（C 级证据）

- **PyMuPDF/MuPDF**：AGPL-3.0 或商业双许可；完全本地运行、无遥测/许可回调；`add_redact_annot + apply_redactions` 为官方真删除 API（内容流级移除，非遮盖）。个人自用满足 AGPL；若未来闭源分发需购商业许可（§9.1）。注意：**PyMuPDF Office（Office 转换）为纯商业产品**，因此旧 Office 格式转换必须走 LibreOffice 路线。
- **RapidOCR（PP-OCRv4 ONNX）**：代码与模型均 Apache-2.0（模型源自 PaddleOCR，同许可再分发），检测+识别+方向三模型合计约 15.4 MB，默认中英文，纯离线 ONNX Runtime 推理。满足 FR-210 首选。
- **LAC-ONNX**：百度 LAC 的 ONNX 移植（分词+词性+NER），约 30 MB，仅依赖 onnxruntime+numpy，无 Paddle 依赖；作为中文 NER 轻量首选候选，**其包许可待最终锁定前复核**（上游 LAC 为 Apache-2.0）。备选：PaddleNLP UIE（Apache-2.0，可导出 ONNX，约 118M 参数）做高召回档。
- **LibreOffice**：MPL-2.0（部分组件 LGPLv3+/GPL），未修改二进制随包再分发合法，需附许可清单；无头转换（`soffice --headless --convert-to`）为稳定公开接口。

### 2.4 第二轮动态执行分析：U1–U16 实证结论（A+ 级）

**方法与边界**：不安装原安装包，用 7-Zip 解压出的负载目录（`_dyn\payload\`）绿色运行 `localmask.exe` / `localmask-cli.exe`；全部输入为合成 canary 语料（19 文件全格式，含数字/扫描/混合 PDF、全载体 DOCX/XLSX、旧格式 DOC/RTF/XLS/PPT/PPTX、图片、DXF、TXT/MD/CSV，canary 值见 `_dyn\corpus\canaries.json`）；试用额度仅允许实际脱敏 **2 个文件**（额度按文件计数，见 U14），故选择技术风险最高的 `digital.pdf`（数字文本全载体）与 `scanned.pdf`（200dpi 中文扫描件）执行 GUI 全流程，输出经 8 通道独立复检（`_dyn\scripts\verify_outputs.py`）；全程 netstat 轮询监控外连；不修改样本与原程序文件。**未测试项**：DOCX/XLSX/旧格式/图片/CAD/还原的实际脱敏行为（额度耗尽）、安装器执行、激活流程。

#### U1–U16 逐项结论

| 编号 | 动态结论 | 状态 |
|---|---|---|
| U1 安装器 | 未执行安装器（避免污染系统）；解压负载绿色目录运行全程可行，`install-location.json` 记录运行目录；自研"便携目录发行"路线获实证支持 | 部分验证（安装器本身未执行） |
| U2 IPC/UI/状态机 | CLI 契约动态全量证实（用法/JSON 输出/退出码 2=INVALID_ARGUMENTS、3=LICENSE_REQUIRED 实测/首调拉起后台）；IPC 为命名管道 `localmask-<hash>`（`cli.json`：protocolVersion 6）；GUI 状态机大量观察（试用额度弹窗→审阅→代号表→项目规则→导出全流程） | **已实证（CLI+GUI 主链路）** |
| U3 模型资产 | 19 个 blob 保持加密不落明文；运行时进程内加载（内存 563MB→约 1.0GB 峰值，DirectML DLL 在位）；TEMP 无解密模型文件；`visual_features.enc`（45KB，对应数字 PDF）表明视觉特征加密落盘。具体算法未解密（遵守不破解原则） | 部分验证（加载行为实证，算法未知） |
| U4 识别精度 | 合成 canary 5 类全中（姓名/身份证/地址/电话/单位，扫描页 OCR 同样命中）；**同字面不同上下文边界不一致**："林澜测试甲"在第 1 页整体匹配为人物A，在第 2 页与扫描页仅匹配"林澜"（人物D）残留"测试甲"；无规则的自定义词（星海计划7Q9X）正确未脱敏 | 已实证（仅合成样本，不外推真实精度） |
| U5 PDF 数字文本清理 | **已实证**：输出 8 通道复检零 canary 残留（提取文本/原始字节/解压流/元数据/批注/表单/附件/TOC）；批注**保留但内容净化**（注入 `localmask-annotation-*` ID）；TOC 保留净化；**表单域、嵌入附件整体移除**；元数据清空仅剩 `Producer=LocalMask`；代号以内联文本+深色 chip 白字呈现（〈人物A〉，全角尖括号） | **已实证** |
| U6 PDF 签章/水印 | 样本无签章未测；水印为偏好键 `exportWatermark`（默认关） | 未验证（签章） |
| U7 DOCX 全 story | 未测（额度限制），保持静态结论 | 未验证 |
| U8 旧格式 | 未测（额度限制），保持静态结论 | 未验证 |
| U9 CAD | 未测；偏好键 `exportCadAsDwg`（默认 false）存在，暗示 DXF→DWG 导出能力 | 未验证 |
| U10 图片/扫描视觉 | **已实证（扫描页）**：扫描件输出为 **OCR 重建页**——原位图完全丢弃（11.6MB→30KB），输出=重建文本层（含代号）+ 近空白光栅嵌入图（chip 快照）；**非原图打码/像素擦除**；非文本视觉内容（签章/手写）在该路线下必然丢失 | **已实证（策略）；人脸/印章未测** |
| U11 正则引擎 | 引擎指纹=fancy-regex 0.19.2（二进制 crate 路径）；实测保存时接受：环视/负向前瞻/反向引用/命名组/`\p{Han}`/原子组/占有量词/`\G`；拒绝：递归 `(?R)`、子程序调用 `\g<1>`。仅验证"保存接受"，运行时匹配语义未逐项验证 | 已实证（引擎指纹与语法门） |
| U12 规则契约 | 变更 JSON 全结构实证：`{revision, add[{list,rule{pattern,matchType:plainText\|wildcard\|regex,target:text\|spreadsheet,entityId,displayLabel,fixedAlias?,enabled?,header{pattern,matchType}?}}], update[{id,rule}], remove[ids], spreadsheetHeaderSearchRows≤100, enable}`；revision=内容哈希（清空可复原原值）；自动 id `blacklist-<16hex>`；响应 `appliesTo:"newProjects"`（新项目生效）；全局词典以明文存于 `%APPDATA%\com.localmask\custom_dictionary.json` | **已实证** |
| U13 存储/加密边界 | 存储布局全实证：`%LOCALAPPDATA%\com.localmask\review-records\`＝`projects.sqlite3`（索引）+ `projects\<pid>\project.json`（明文 ID/时间）+ `records\<rid>\{document.enc, meta.enc, prepared_preview.enc, visual_features.enc?, source\original.pdf.enc}`（**原件加密快照默认保存**）；`.enc` 自定义信封头 `LMC1`/`LMB1`（非 DPAPI 魔数，应用自管密钥；密钥派生与存放位置未验证）；`protection-ledger.json` 明文记源文件 SHA-256+mtime。**安全缺口实证：`%TEMP%\localmask\_prepared-preview-cache\` 明文 prepared PDF（含未脱敏内容）在应用正常退出后残留**；预览 jpg/png 退出后被清理，但 prepared PDF 未清理 | **已实证（含负面发现）** |
| U14 授权/额度/联网 | 试用额度**按文件计数**（初始 2 文件；批量导入 19 文件时弹窗"试用额度剩余2个"阻止超额）；额度耗尽后 `status` 仍为 trial、`remainingTrialCount=0`、GUI 显示"试用已结束"、CLI redact/restore 一律 exit 3；**处理全程（导入→OCR→脱敏→导出，25 分钟 netstat 1.5s 轮询、40748 行记录）原软件进程零外连**（未点击检查更新/激活）；机器码采集字段未深挖 | **已实证（额度与离线行为）** |
| U15 输出默认值 | 默认导出=原格式；导出对话框三选：原格式（可勾"PDF高压缩"，默认不勾）/ Markdown（"适合交给AI阅读和分析"）/ Word；偏好键默认值：`exportWatermark=false`、`exportHideAliasSuffix=false`、`exportKeepRedactionColor=false`、`exportCadAsDwg=false`；输出命名 `<stem> (脱敏版).<ext>` | **已实证** |
| U16 性能/限额 | 2 文件（含 11.6MB 200dpi 扫描件 OCR）在约 2 分钟内完成；内存峰值约 1.0GB（模型常驻后回落 440–460MB）；精确文件上限/并行度/取消/崩溃恢复未测 | 部分（观察值，非基准） |

#### 关键新发现与对本方案的影响

- **D-1 扫描件策略差异（重要）**：原软件扫描件输出=OCR 重建页，丢弃原位图，非文本视觉（签章/手写/照片）必然丢失。本方案 §6.1/V1 选择**像素擦除保留原图视觉**（保真更高、泄漏面更小），与原软件行为刻意不同；V1 不达标时的备选才是"整页重建"（对齐原软件，需文档化保真度损失）。新增决策项 **D9**。
- **D-2 NER 边界不稳定**：同一字面串在不同上下文得到不同切分（全名 vs 部分匹配残留）。强化 FR-208（置信度分级+人工复核）与 V4 实验（必须包含"同串多上下文"样本组）；代号表 UI 必须支持实体合并（人物A/人物D 合并）——原软件代号表已提供该操作面。
- **D-3 存储布局对照**：原软件=SQLite 索引 + 逐记录目录树 + 独立 `.enc` 文件（自定义信封）。自研 §5.1 维持"单库 + 密文 BLOB + DPAPI/DEK"设计（事务一致性更强），但吸收两点：① `project.json` 明文锚点文件（非敏感元数据独立可读）；② `protection-ledger.json` 式保护台账（只记哈希+mtime，明文无泄露面）。
- **D-4 TEMP 明文残留教训（安全设计强化）**：原软件 prepared PDF 缓存退出不清理，构成离线取证泄漏面。自研规则：**预览/prepared 缓存只存密文（vault 通路）或注册退出钩子强制清理**；§8.2 验证器新增第 9 通道"进程残留扫描"（任务结束+应用退出后扫描 %TEMP% 与暂存目录无明文原值）。
- **D-5 零外连基线**：原软件处理主链路实测零外连。NFR-007 验收对齐该基线（全程抓包/轮询为 0 才通过）。
- **D-6 代号呈现与实体模型细节**：别名格式〈人物A〉（全角尖括号、类型+序号）；跨文件实体自动合并（身份证号A 出现于 2 文件、林澜=人物D 跨文件计数 3 次）；代号修改全局同步；"移除标注后对应正文不再脱敏"。这些落到 FR-306/307/408 的契约细节（§5.5 hit 契约已兼容）。
- **D-7 授权语义映射**：原软件"授权门"在自研中映射为"Vault 加锁/未解锁"（FR-703 退出码 3 语义改写），无商业授权逻辑。
- **D-8 载体级差异处理实证**：批注=净化后保留、表单域/附件=整体移除、元数据=清空、TOC=净化保留——证明"逐载体策略表"（§6.1）是可实现且原软件采用的同构设计；FR-106 把批注从"剥离"升级为"净化保留"获得原软件行为背书。

---

## 3. 功能基线与差距矩阵

### 3.1 编号规则

`FR-0xx` 交付与运行时；`FR-1xx` 格式导入/脱敏/导出/还原；`FR-2xx` 识别与规则；`FR-3xx` 交互与策略；`FR-4xx` 审阅与工作流；`FR-5xx` 输出与还原；`FR-6xx` 项目存储与隐私；`FR-7xx` 自动化与集成；`NFR-0xx` 资源治理与质量。

优先级：**P0**=安全闭环必需（M1）；**P1**=常用功能完整（M2）；**P2**=对齐与增强（M3）；**OPT**=可选组件。

### 3.2 交付与运行时（FR-001 ~ FR-010）

| 需求ID | 目标行为 | 证据与可信度 | 当前状态 | 缺口根因 | 优先级 | 依赖 |
|---|---|---|---|---|---|---|
| FR-001 | 桌面应用壳：窗口化应用、系统对话框、多窗口审阅 | A（原 Tauri 2.10.3/WebView2 已证实） | 缺失（浏览器标签页形态，P 级体验） | 未引入壳 | P2/OPT | WP-3.6 |
| FR-002 | 安装包/便携目录双发行，附许可证清单 | A（原 NSIS 安装器已证实） | 缺失（脚本启动） | 未做打包 | P2 | FR-003, WP-3.5 |
| FR-003 | 随包依赖与模型资产：版本化清单、哈希校验、可选组件 | A（原 runtime-assets-manifest 19 blob/611MB 已证实） | 缺失（无模型资产） | 无推理层 | P1 | WP-2.1, WP-3.5 |
| FR-004 | 版本升级与数据迁移（schema 版本 + 迁移脚本 + 回滚） | B（原迁移/回滚线索） | 缺失（无持久化） | 无存储层 | P1 | FR-601 |
| FR-005 | 完全离线边界：无 CDN/遥测/更新/云 API，断网可用 | D（自研高于原软件：原网络库用途未证实） | **已实现（E）**：回环+本地资源+验收 | — | P0 | — |
| FR-006 | 数据目录可配置、磁盘空间检查 | B（原字符串线索） | 缺失 | 未做 | P1 | FR-601 |
| FR-007 | 诊断包导出（脱敏后的日志/清单） | B（原诊断包线索） | 缺失 | 未做 | P2 | FR-601 |
| FR-008 | 单实例互斥与忙碌语义（busy 错误码） | A（原 CLI 退出码 4=忙碌 已证实） | 缺失（并发行为未定义） | 无任务互斥 | P1 | NFR-003 |
| FR-009 | 启动自检：完整性/依赖/模型可用性检查，缺组件降级提示 | B（原首次启动检查线索） | 缺失 | 未做 | P1 | FR-003 |
| FR-010 | 端口与会话安全：随机端口、一次性令牌、Host/Origin 校验 | D（自研，参照原"本机隐私闸门"理念） | **已实现（E）** | — | P0 | — |

### 3.3 格式矩阵（FR-101 ~ FR-120）

统一语义：每格式给出**载体枚举**（必须扫描的内容位置）、**保留**（脱敏后必须仍存在）、**清理**（默认剥离/重建的旁路载体）。

| 需求ID | 格式/能力 | 证据与可信度 | 当前状态 | 载体→保留/清理要点 | 优先级 | 依赖 |
|---|---|---|---|---|---|---|
| FR-101 | PDF 可检索数字文本：内容流级物理删除+代号重写 | A（原 pdfium/mupdf/对账线索）；C（PyMuPDF redaction API） | **已实现（E/P1）**：物理删除+复检三通道 | 载体：页文本、注释、表单、元数据/XMP、附件、脚本、缩略图、隐藏层；保留：非命中正文/表格/图形；清理：批注/附件/脚本/签名默认清 | P0 | — |
| FR-102 | PDF 扫描件：OCR→命中→像素擦除→重建页面 | A（原 DBNet/CRNN/方向分类链已证实）；A+（动态：200dpi 中文扫描件 OCR 命中 5 类、输出为 OCR 重建页而非原图打码——见 §2.4 U10/D-1） | 缺失（界面明示警告） | 载体：页面位图全像素；保留：版式视觉；清理：旧 OCR 层/旧内容流/旧字体全部重建 | P1 | FR-210, V1 |
| FR-103 | PDF 混合件：数字页+扫描页分别处理 | A（OCR 对账 ocr_reconcile 线索） | 缺失 | 同上，逐页路由 | P1 | FR-101/102 |
| FR-104 | PDF 嵌入图像内文字/隐藏层/表单值/附件全清理 | A（载体存在已证实）；A+（动态：表单域/附件整体移除、批注/TOC 净化保留、元数据清空，输出 8 通道零残留——§2.4 U5） | 部分（P）：清批注/附件/元数据；**嵌入图像仅移除不脱敏** | 图像 XObject 递归交图像引擎；文字转曲/不可 OCR 矢量→人工复核 | P1 | FR-114, V2 |
| FR-105 | PDF 加密件：有口令可解则处理，无口令明确拒绝 | A（原口令/会话错误已证实） | 部分（P）：一律拒绝 | Owner/User 口令参数化；解密后按普通件处理；输出用新随机口令或不加密 | P1 | FR-101 |
| FR-106 | DOCX：全部 story 手术式脱敏；批注/脚注等内容性载体**净化保留**（值替换）而非剥离——A+ 背书：原软件 PDF 批注即"保留但净化"（§2.4 U5/D-8）；修订历史/宏/OLE/外链/签名仍清理 | A（原直改管线已证实） | 部分（P）：正文/表格/页眉页脚；**脚注/尾注/批注/文本框/修订以剥离处理** | 载体：document/headers/footers/footnotes/endnotes/comments/textbox/sdt/字段/alt text/自定义属性/嵌入对象；保留：样式/表格/列表/图形（非文本） | P0 | V3 |
| FR-107 | DOC/WPS/RTF：LibreOffice 转换后处理 | B（原 LO 便携树+转换错误线索） | 缺失 | 转 DOCX 或 PDF 中间件（秘密级处理）；输出容器=中间格式或回写；宏默认剥离 | P1 | V6 |
| FR-108 | WPS 专用格式（.wps/.et/.dps） | B | 缺失 | 同 FR-107 | P2 | V6 |
| FR-109 | XLSX/XLSM：全载体结构脱敏 | A（原表格专用 worker 已证实） | 部分（P）：可见/隐藏表、共享串、内联串、公式静态化；**批注/图表/透视缓存/名称管理器/外链以剥离处理；XLSM 含宏拒绝** | 载体：cell/sharedStrings/inlineStr/公式及缓存/批注/隐藏行列与表/定义名/自定义属性/外链/连接/图表缓存/嵌入工作簿；保留：结构/样式/公式语义；清理：VBA/ActiveX/外链/签名 | P1 | V3 |
| FR-110 | XLS/ET 旧二进制表格 | B（LO 转换线索） | 缺失 | LO→XLSX→FR-109；输出 `.xlsx` 降级 | P1 | V6 |
| FR-111 | CSV：RFC4180 解析、引号安全、编码探测 | A（原支持 CSV 已证实） | 缺失 | 载体：所有字段；保留：列结构/转义；可选公式注入防护（`'` 前缀，默认开且文档化） | P0 | — |
| FR-112 | TXT/Markdown：编码/BOM/换行、MD 链接/alt/HTML 节点 | A（原支持已证实） | **缺失（注意：当前 SUPPORTED_FORMATS 仅 pdf/docx/xlsx）** | 载体：全文+MD 链接文字/URL/图片 alt/代码块；保留：原格式原样 | P0 | — |
| FR-113 | PPT/PPTX：备注/隐藏页/母版/图表内簿清理 | B（原每页转换/中断超时线索） | 缺失 | 首选降级为逐页 PDF 重建（接受不可编辑）或 LO→PPTX 手术；默认剥离备注/隐藏页 | P2 | V6 |
| FR-114 | 位图 PNG/JPG/JPEG/TIFF/BMP/WebP/GIF：OCR+视觉擦除+重编码去元数据 | A（原格式列表+EXIF/多帧线索已证实） | 缺失 | 载体：全像素+EXIF/IPTC/XMP/缩略图；保留：非命中区域视觉；清理：全部元数据/旧缩略图；多帧逐帧；透明通道写入不透明色 | P1 | FR-210/211, V1 |
| FR-115 | ASCII DXF 原生：group-code 状态机、只改文本值、结构校验 | A（原 DXF 错误码/原生还原已证实） | 缺失 | 载体：TEXT/MTEXT/ATTRIB/ATTDEF/DIMENSION/块内文本/XRECORD；保留：结构/句柄；清理：缩略图/XREF 链接/签名块 | P2 | — |
| FR-116 | DWG/二进制 DXF：外部转换器（ODA）路由 | A（原外部转换器配置已证实） | 缺失 | 用户提供 ODA File Converter 路径→转 DXF→FR-115；无法提供则降级仅导出脱敏 PDF/图片 | P2/OPT | FR-115 |
| FR-117 | 输出格式：`source`（保原格式）/`markdown`/`docx`（结构化文本） | A（原 CLI --format 已证实）；A+（动态：导出对话框三选+PDF高压缩选项实证，§2.4 U15） | 部分（P）：仅 source | markdown/docx 渲染器从 Extraction 生成，不承诺原版式 | P1 | FR-101..112 |
| FR-118 | 可还原格式白名单：DOCX/TXT/MD/XLSX/XLSM/XLS/CSV/DXF(ASCII)/DWG | A（原帮助已证实；PDF/PPT/图片明确不可还原） | 部分（P）：无文件还原概念 | 还原=alias 映射替换回写+结构恢复报告 | P1 | FR-603 |
| FR-119 | 文件还原：单文件精确输出、批/目录追加"（还原版）"、防覆盖 | A（原 API 语义已证实） | 缺失（仅外部文本还原） | matchedCount/usedMappingCount/structureRestored 统计语义对齐 | P1 | FR-118 |
| FR-120 | 扫描件/PPT/图片的 markdown/docx 消费输出（识别文本直接脱敏导出） | A（原帮助已证实） | 缺失 | 依赖 OCR 文本层 | P2 | FR-102 |

### 3.4 识别与规则（FR-201 ~ FR-214）

原软件 CLI 帮助可证实的实体 ID 全集（A 级）：`name、org、other_org、id_card、ssn、gender、age、ethnicity、religion、passport、hk_macau_permit、phone、email、url、address、postal_code、bank_account、securities_account、generic_no、standard_no、invoice_no、real_estate_cert_no、plate、vin、social_account、ip、mac、organization_code、patent_no、copyright_no、case_no、amount、doc_issue_no、date、stock_code、seal、fingerprint、face、qr_code` 及 14 个机构分类（court…judicial_appraisal）。其中视觉类（seal/fingerprint/face/qr_code）与 signature 的可用性归 FR-211 独立验证，不因存在 ID 即宣称可用。

**GUI 默认勾选清单（A+，动态实证，§2.4）**：默认开启=姓名、身份证号、地址、电话号码、单位、机构代码、邮箱、金融账户、其他编号、司法案号、发文字号、车牌号/车架号、发票号码、网址、印章、移除页眉页脚、移除水印、文件名/目录名；默认关闭=社交账号、金额、日期、出入境证件号、性别/年龄、民族/宗教、标准号、不动产证号、IP/MAC地址、知识产权编号、股票代码、人脸/指印、二维码、移除批注/注释。自研默认值对齐此清单（差异项须文档化理由）。

| 需求ID | 目标行为 | 证据与可信度 | 当前状态 | 缺口根因 | 优先级 | 依赖 |
|---|---|---|---|---|---|---|
| FR-201 | 内置实体规则族（上表全 ID；正则+校验位+词典混合） | A（ID 列表已证实）；各 ID 精度 B | 部分（P）：仅 phone/id_card/email/bank_card 四类+校验 | 规则库未扩展 | P0（文本类）/P1（复杂类） | — |
| FR-202 | 自定义关键词（custom_term/plainText），字面安全匹配 | A | **已实现（E）**：项目级关键词 | — | P0 | — |
| FR-203 | 自定义正则（文档化安全子集：前瞻后瞻、非空匹配、无递归/回溯控制） | A（原自有语法已证实） | 缺失 | 未实现规则 DSL | P0 | WP-1.2 |
| FR-204 | 通配规则（`*` 固定范围） | A | 缺失 | 同上 | P0 | WP-1.2 |
| FR-205 | 白名单（排除自动命中；同规则不得同黑白两边） | A | 缺失 | 同上 | P0 | WP-1.2 |
| FR-206 | 表头/范围规则：header.pattern+matchType 整单元格匹配；spreadsheetHeaderSearchRows 1–100 逐表；表头+空=整列 | A | 缺失 | 表格结构感知未做 | P1 | FR-109 |
| FR-207 | 优先级与重叠消歧：更具体作用域优先、同域白名单优先、重叠合并无半遮蔽 | A（语义已证实）；A/E（现实现长词优先合并） | 部分（P）：单层合并，无作用域/白名单参与 | 策略引擎缺层级 | P0 | FR-203..206 |
| FR-208 | 置信度分级：阈值自动接受 / 候选人工复核，阈值可配置 | B（原 confidence 字段线索） | 部分（P）：字段存在，无分级处置 | 无策略层 | P1 | FR-209/211 |
| FR-209 | 中文 NER：人名/地址/机构（模型+词典+校验混合，输出对齐原字符区间） | A（原 NER 模型加载/中文后处理已证实）；A+（动态：姓名/地址/机构等命中成功，但同串不同上下文边界不一致，§2.4 U4/D-2） | 缺失 | 无推理层 | P1 | V4 |
| FR-210 | OCR：检测+识别+方向分类，中文优先，坐标可靠 | A（原 DBNet/CRNN 链已证实）；A+（动态：200dpi 中文扫描件 OCR 5 类命中并重建页面，§2.4 U10） | 缺失 | 同上 | P1 | V1 |
| FR-211 | 视觉检测：人脸/印章/签名/指纹/二维码/条码（候选+置信度+人工复核，不承诺全自动） | A（模型链存在已证实）；各模型可用性 B | 缺失 | 无模型与训练数据 | P2 | V1, 语料 |
| FR-212 | 规则/映射模板导入导出（含敏感原词，按秘密处理） | A（原全局规则导入导出已证实） | 缺失 | 无持久化与导出格式 | P1 | FR-603 |
| FR-213 | 规则 displayLabel 系统稳定键+显示标签 | A | 部分（P）：固定映射 | DSL 扩展 | P0 | WP-1.2 |
| FR-214 | 固定代号：仅黑名单 plainText/图形规则；非空/无控制字符/无定界符；冲突报错不静默 | A | 部分（P）：别名唯一性已有；规则级固定代号与冲突检查缺 | DSL+策略 | P1 | WP-1.2 |

### 3.5 交互与策略（FR-301 ~ FR-313）

| 需求ID | 目标行为 | 证据与可信度 | 当前状态 | 缺口根因 | 优先级 | 依赖 |
|---|---|---|---|---|---|---|
| FR-301 | alias 代号模式（唯一可逆） | A | **已实现（E）** | — | P0 | — |
| FR-302 | partial 部分遮蔽（保留首尾，掩中部，规则可配保留位数） | A | 缺失 | 策略引擎 | P0 | WP-1.3 |
| FR-303 | full 全遮蔽 | A | 缺失 | 同上 | P0 | WP-1.3 |
| FR-304 | blank 内容擦除（删除内容不留代号） | A | 缺失 | 同上 | P0 | WP-1.3 |
| FR-305 | 脱敏颜色：`--redaction-color`；PDF/图片遵循；Word/Excel 默认不加底色除非显式开启；纯文本无色 | A | 缺失 | 渲染层参数化 | P1 | FR-101/106/114 |
| FR-306 | 别名变体：主代号+`A别名`/`A别名2` 后缀，同主体共享映射，导出可隐藏变体 | A | 缺失 | 别名状态机 | P1 | FR-301 |
| FR-307 | 实体合并：同标签同原文自动同一实体 | A/E（现实现已做） | **已实现（E）** | — | P0 | — |
| FR-308 | 实体拆分：同字异人手动拆分，新代号+范围修订 | A（拆分线索） | 缺失 | 修订模型 | P2 | FR-601 |
| FR-309 | 命中改类型（relabel） | A（换实体类型线索） | 缺失 | UI+契约 | P1 | FR-4xx |
| FR-310 | 逐命中接受/取消，取消不连带同实体其它位置 | A | **已实现（E，验收明确覆盖）** | — | P0 | — |
| FR-311 | 人工补标：文本选区（已有）+视觉框选（M2） | A（标注增删改线索） | 部分（P）：文本级已有 | 坐标/渲染层 | P1（文本）/P2（框选） | FR-401 |
| FR-312 | 别名/映射模板导入导出、冲突处理 | A | 缺失 | 持久化+导出格式 | P1 | FR-212 |
| FR-313 | 项目追加：共用规则/模式/代号，禁止同时改 mode/entities/rules | A | 部分（P）：会话内同项目可继续导入；无跨重启追加 | 持久化 | P1 | FR-601 |

### 3.6 审阅与工作流（FR-401 ~ FR-411）

| 需求ID | 目标行为 | 证据与可信度 | 当前状态 | 缺口根因 | 优先级 | 依赖 |
|---|---|---|---|---|---|---|
| FR-401 | 原版式预览：PDF 页渲染、DOCX→PDF 渲染、表格视图；坐标映射与降级回退 | A（原版式视图/预览缓存已证实）；A+（动态：原文/脱敏预览切换、命中 chip 标注、页面缩放导航实证） | 缺失（纯文本单元列表） | 渲染管线+坐标契约 | P1 | V6 |
| FR-402 | 命中高亮（文本+版式双层一致） | A | 部分（P）：文本级高亮 | FR-401 | P1 | FR-401 |
| FR-403 | OCR 框可视化与可编辑 | A（OCR 行集合/预览矩形已证实） | 缺失 | FR-210 | P1 | FR-210 |
| FR-404 | 图形模板规则/相似图章搜索（visual_rules） | A（类型已证实）；能力 B | 缺失 | 特征索引+模型 | P2/OPT | FR-211 |
| FR-405 | 选择性脱敏（逐命中/逐文件选择） | A | **已实现（E）**（逐命中取消语义） | — | P0 | — |
| FR-406 | 项目保存/重开/追加；`.lmproject.json` 非敏感项目文件 | A（项目文件已证实） | 缺失（重启即空） | 无存储层 | P0 | FR-601 |
| FR-407 | 项目管理：列表/重命名/删除/统计/缺失原件重处理 | A | 部分（P）：会话内列表 | 持久化 | P1 | FR-601 |
| FR-408 | 审计留痕：命中对照表（标签/原文/代号/次数）xlsx 导出，高敏加密 | A（导出线索）；A+（动态：项目代号表列结构=标签/原文/代号/相关文件/出现次数/状态，代号修改全局同步、跨文件实体合并实证） | 缺失 | 报表层 | P1 | FR-603 |
| FR-409 | 水印 | A（水印设置线索）；A+（动态：`exportWatermark` 偏好键默认关实证） | 缺失 | 渲染层 | P2/OPT | — |
| FR-410 | 重新导出不重识别/不重 OCR（缓存审阅结果） | A（export 语义已证实） | 部分（P）：会话内成立 | 持久化 | P1 | FR-601 |
| FR-411 | 跨页/跨区域选取、重叠标注冲突检测 | A（错误文案已证实） | 缺失 | 坐标合并 | P2 | FR-401 |

### 3.7 输出与还原（FR-501 ~ FR-507）

| 需求ID | 目标行为 | 证据与可信度 | 当前状态 | 缺口根因 | 优先级 | 依赖 |
|---|---|---|---|---|---|---|
| FR-501 | 外部 AI 文本还原（粘贴/批量队列/本地文件） | D（自研增强，对齐原"AI 还原结果交还用户"理念） | **已实现（E，含 50 项批量+编码探测+失败隔离）** | — | P0 | — |
| FR-502 | 未知代号安全处理：原样保留不误伤 | D | **已实现（E）** | — | P0 | — |
| FR-503 | 文件级还原（alias 白名单格式） | A | 缺失 | 还原引擎 | P1 | FR-118 |
| FR-504 | 按项目/文件批量还原 + "（还原版）"后缀 + 防覆盖 | A | 缺失 | 同上 | P1 | FR-503 |
| FR-505 | 映射版本隔离：每次导出独立映射实例，旧导出不因后续修改失效 | A（旧输出保持原样已证实）；E（会话内按导出实例隔离） | 部分（P）：跨重启无版本概念 | 持久化 | P1 | FR-601 |
| FR-506 | 输出防覆盖：独立目录、不与原件同目录、不覆盖既有输出 | A | **已实现（E）** | — | P0 | — |
| FR-507 | 批量上限与递归（单次 ≤10,000 文件、单文件 ≤1024MB 量级、`--no-recursive`、保留相对层级） | A（原限额文案已证实） | 部分（P）：目录导入保留层级；无上限与递归开关 | 任务治理 | P1 | NFR-001 |

### 3.8 项目、存储与隐私（FR-601 ~ FR-607）

| 需求ID | 目标行为 | 证据与可信度 | 当前状态 | 缺口根因 | 优先级 | 依赖 |
|---|---|---|---|---|---|---|
| FR-601 | SQLite（WAL）持久化：项目/记录/命中/实体/导出账本 + 迁移版本 | A（原 SQLite/rusqlite 已证实）；A+（动态：projects.sqlite3 索引+逐记录 .enc 目录树布局实证，§2.4 U13） | 缺失（全内存） | 未做 | P0 | V5 |
| FR-602 | 每项目随机 DEK；DPAPI（当前用户）包裹 KEK；可选口令 Argon2id 第二 KEK | B（原 DPAPI/AES-GCM 线索）；A+（动态：.enc 自定义信封 LMC1/LMB1 实证，应用自管密钥；密钥派生/存放未验证 U13）；D | 缺失 | 同上 | P0 | V5 |
| FR-603 | 敏感字段 AES-256-GCM 加密落盘：映射/规则原文/命中值/修订；AAD 绑定表/项目/记录/字段 | B/D；A+（动态：document/meta/prepared_preview/原件均 .enc 加密落盘实证；但全局词典明文存 custom_dictionary.json） | 部分（P）：内存中 HMAC 索引键；无落盘加密 | 同上 | P0 | FR-602 |
| FR-604 | 锁定清除：删项目即丢 DEK（密文不可读）；锁定视图 | B/D | 缺失 | 同上 | P1 | FR-602 |
| FR-605 | 崩溃清理：临时目录回收、半成品不发布、重启恢复任务状态 | B（原取消/恢复线索） | 部分（P）：导出目录隔离 | 任务状态机 | P1 | NFR-003 |
| FR-606 | 原件快照（可选开关，默认关闭，加密存储支持重导出） | A+（动态：原软件**默认保存**加密原件快照 source\original.pdf.enc，§2.4 U13）；D（自研默认关） | 缺失 | 存储策略 | P2/OPT | FR-603 |
| FR-607 | 日志脱敏：结构化事件只含 ID/hash/计数/错误码；无原文/别名对 | A（原保护台账理念）/D | 部分（P）：当前日志本就不含原值 | 事件总线规范 | P0 | — |

### 3.9 自动化与集成（FR-701 ~ FR-705）

| 需求ID | 目标行为 | 证据与可信度 | 当前状态 | 缺口根因 | 优先级 | 依赖 |
|---|---|---|---|---|---|---|
| FR-701 | CLI：redact/restore/export/rules list\|apply/settings/status；stdout 最终 JSON、stderr 进度 | A（原 CLI 帮助已证实）；A+（动态：CLI 冒烟实测 --version/status/rules list/settings 用法与 JSON 输出，§2.4 U2） | 缺失 | 未做 | P2 | 全部引擎 |
| FR-702 | MCP（stdio）：redact/restore/export/rules/settings/status 六工具；隐私闸门语义（AI 只见脱敏副本） | A（原工具名已证实） | 缺失 | 未做 | P2 | FR-701 |
| FR-703 | 退出码：0 成功/1 部分或全部失败/2 参数错/3 未授权→自研改为"未解锁"/4 忙碌/5 后台不可用 | A；A+（动态：exit 2=INVALID_ARGUMENTS、exit 3=LICENSE_REQUIRED 实测） | 缺失 | 同上 | P2 | FR-701 |
| FR-704 | 无界面批处理：目录递归/多文件/追加项目/防覆盖 | A | 缺失 | 同上 | P2 | FR-701, NFR-001 |
| FR-705 | 错误恢复：幂等、重试、取消事务性 | A（重试/取消线索） | 缺失 | 任务治理 | P1 | NFR-002/003 |

### 3.10 资源治理与质量（NFR-001 ~ NFR-010）

| 需求ID | 目标行为 | 证据与可信度 | 当前状态 | 缺口根因 | 优先级 | 依赖 |
|---|---|---|---|---|---|---|
| NFR-001 | 大文件/大目录：1024MB/10,000 文件上限、分段处理、进度 | A（原限额已证实） | 缺失（仅小样本验证） | 未做 | P1 | — |
| NFR-002 | 取消/超时：各阶段可取消、超时不挂死、取消后无半成品 | A（原取消/超时线索） | 缺失 | 进程隔离 | P1 | V6 |
| NFR-003 | 并发隔离：worker 子进程、互斥写、资源限额（内存水位 E205 语义） | A（原 worker/内存监控线索） | 缺失 | 同上 | P1 | V5/V6 |
| NFR-004 | 泄漏零残留验证器（多通道：提取文本/原始字节/解压流/重 OCR/像素/共享串/修订历史） | D（自研验收高于原软件） | 部分（P）：PDF 三通道+DOCX/XLSX 包结构复检有；图片/CAD/OCR 无 | 验证器泛化 | P0 | WP-1.6 |
| NFR-005 | 合成金标准语料：≥200 样本 × 全格式 × canary 植入 × 边界变体 | D | 部分（P）：fixtures 少量 | 语料工程 | P0 | WP-1.6 |
| NFR-006 | 恶意输入防御：ZIP 炸弹/路径穿越/XXE/超长/损坏文件 | D | 部分（P）：ZIP 炸弹+路径穿越已有（engines/base.py） | 补 XXE/畸形样本 | P0 | — |
| NFR-007 | 断网验证：全流程无外连（抓包/资源 origin 审计） | D/E（P0 已做 origin 审计）；A+（动态：原软件处理全程 25 分钟 netstat 轮询零外连——自研对齐该基线，§2.4 U14） | 部分 | 增加抓包层 | P1 | — |
| NFR-008 | 性能基准：50MB/200MB/1000 页/大表；记录峰值内存与耗时；超限友好拒绝 | B/D | 缺失 | 基准脚本 | P2 | — |
| NFR-009 | 许可合规：第三方许可清单随包（AGPL/MPL/Apache 等）+ 修改声明 | C（§9.1） | 缺失 | 打包流程 | P1 | FR-002 |
| NFR-010 | 体积预算：核心 ≤400MB、+OCR ≈16MB、+NER ≈30–120MB、LO 便携树为可选组件 | C/D | 缺失 | 打包流程 | P2 | WP-3.5 |

**覆盖性声明**：原软件全部 A 级功能面均已映射到 FR-001~FR-707/NFR-001~010；§6–§8 各章节均引用上述 ID，无游离功能。

---

## 4. 架构选择对比与推荐

### 4.1 四路线对比

| 维度 | A. 纯 Python 服务 + 浏览器 | B. Tauri 2 + Rust 核心 + React | C. Electron/Node + 原生扩展 | D. 混合：Python 内核 + Tauri 壳（渐进） |
|---|---|---|---|---|
| 开发效率（单人） | **最高**：现有代码 100% 复用；PDF/OOXML/加密/OCR 生态最全 | 低：全部引擎需 Rust 重写或 FFI；MuPDF/pikepdf 绑定可用但 redaction/QPDF 清理工作量大 | 中高：UI 熟，但 PDF 物理删除/OOXML 手术仍需原生 sidecar | **高**：主干同 A，壳层增量 ~3–5 人日 |
| 安装体积（估算） | 250–400MB（Python 运行时+依赖） | 15–50MB（不含模型/LO） | 150–300MB（Chromium） | A 基础 +5–10MB（Tauri 壳） |
| 内存占用 | 中（可按需加载模型；worker 可回收） | 低 | 高（Chromium 常驻） | 同 A |
| 跨进程稳定性 | 好（uvicorn+子进程 worker，成熟模式） | 好（原生） | 中（Node 单进程易阻塞） | 好 |
| 模型/Office 组件集成 | **最强**：onnxruntime-python、RapidOCR、LO subprocess 成熟 | 中：ORT Rust 可用但模型工程链长 | 中 | **最强**（继承 A） |
| 离线打包 | PyInstaller/Nuitka onedir 成熟 | 官方支持最好 | 成熟 | 两层各自成熟 |
| 签名/升级维护 | 中（自建升级=目录替换） | 好（Tauri updater，可断网禁用） | 中 | 可选 Tauri updater |
| 许可影响 | PyMuPDF AGPL（个人自用无碍） | 同样绑定 MuPDF 系许可 | 同 | 同 |
| 与现有代码关系 | 直接演进 | 推倒重来 | 重写 UI 层 | **直接演进 + 增量壳** |

### 4.2 推荐：路线 D（渐进式混合）

- **M1/M2 = 路线 A**：现有 FastAPI + React/TS 资产直接演进；不引入新语言栈。
- **M3 增量 = Tauri 2 壳（可选组件）**：包裹同一静态 UI，核心仍为 Python sidecar（Tauri sidecar 机制托管 `localmask-core.exe`），获得窗口化体验、系统文件对话框与单 exe 分发；不迁移业务代码到 Rust。
- **Electron 否决**：体积/内存劣于 A 且无独有能力。
- **纯 Rust 否决（本轮）**：单人成本不可接受，MuPDF redaction/QPDF 清理/OCR 工程链在 Rust 侧均需重做；P1 已验证的 Python PDF 管线是既有质量资产。

### 4.3 进程与安全边界

```text
┌ Tauri 壳（M3 可选；当前=系统默认浏览器）
│   仅加载 http://127.0.0.1:<rand>（一次性令牌）
└ main: localmask-core（Python，uvicorn）
    ├ API/会话/审计事件（回环、Host/Origin/CSRF、幂等键）
    ├ Project/Job 状态机（SQLite WAL + 文件锁）
    ├ Rule/Policy 引擎（纯内存，快）
    ├ Vault（DEK/DPAPI/AES-GCM；密文读写 SQLite BLOB）
    └ worker 子进程池（按需 spawn，可 cancel/kill，资源限额）
        ├ w-docx / w-xlsx（OOXML 手术）
        ├ w-pdf（PyMuPDF + pikepdf 清理/验证）
        ├ w-ocr（onnxruntime + RapidOCR 模型，DirectML 不可用则 CPU）
        ├ w-ner（onnxruntime + LAC/UIE）
        └ w-lo（LibreOffice --headless，独立 profile，禁宏/外链/更新）
```

- 主进程永不解析不可信文档字节（只做路由与元数据）；所有文档解析在 worker。
- 密钥只存在于主进程内存；worker 收到的任务不含密钥（需要原值回写时由主进程注入最小必要片段或由 worker 返回待加密缓冲）。
- 完全离线：无任何 http 出站；更新检查默认禁用。

---

## 5. 数据模型、安全模型、目录结构与核心接口契约

### 5.1 存储布局

```text
%LOCALAPPDATA%\LocalMaskSelf\          # 可配置（FR-006）
├─ index.db                            # SQLite WAL：非敏感索引+密文 BLOB
├─ keys\
│  ├─ machine.kek                      # DPAPI(CurrentUser) 包裹的各项目 DEK 槽
│  └─ passphrase.slots                 # 可选 Argon2id 口令槽（FR-602）
├─ projects\<pid>\
│  ├─ project.json                     # 非敏感：ID/模式/规则摘要/统计（=.lmproject.json 语义，FR-406）
│  ├─ vault.db                         # 密文：命中值/实体原值/修订/规则原文（AEAD BLOB）
│  ├─ sources\                         # 可选加密原件快照（FR-606，默认关）
│  └─ exports\<expid>\{redacted\,_private\}
└─ cache\preview\                      # 预览缓存（可清除，不含原值明文）
```

### 5.2 SQLite 逻辑表（FR-601/603）

```sql
meta(key, value)                                   -- schema_version 等
projects(id, name, mode, rules_revision, rules_cipher BLOB, dek_slot TEXT, created_at, updated_at, deleted INTEGER)
records(id, project_id, name, rel_path, format, size, sha256, adapter, extraction_rev, status)
hits(id, record_id, unit_id, span_json, label, source, rule_id, status, manual, value_cipher BLOB, revision)
entities(id, project_id, label, subject_hmac, original_cipher BLOB, main_alias, fixed, created_at)
aliases(entity_id, alias, variant_kind, UNIQUE(entity_id,alias), UNIQUE(alias))
revisions(id, project_id, seq, patch_cipher BLOB, base_revision)   -- 乐观并发（FR-207）
exports(id, project_id, created_at, dir, manifest_json, mapping_cipher BLOB)
jobs(id, project_id, phase, status, progress, error_code, created_at, updated_at)
events(seq, ts, kind, job_id, payload_json)        -- 审计事件，无原文（FR-607）
```

- 所有 `*_cipher` = `v{key_version} ‖ nonce(12B) ‖ AES-256-GCM(ct ‖ tag)`；AAD=`table ‖ project_id ‖ record_id? ‖ field`。
- `subject_hmac = HMAC-SHA256(K_index, label ‖ 0x00 ‖ NFC(original))`，用于判等与索引，**不存裸哈希**（防字典枚举）。

### 5.3 密钥层级与生命周期（FR-602）

```text
DPAPI(CurrentUser) ──unwrap──> KEK_machine ──unwrap──> DEK_project(每项目随机 256bit)
（可选）Argon2id(passphrase, salt, m=64MB,t=3) ──unwrap──> KEK_passphrase ─┘
```

- DEK 生成即封装两个 KEK 槽（DPAPI 必有、口令可选）；任一槽可解封。
- 删除项目 = 删 DEK 槽 + 标记密文 deleted（空间复用）；UI 提供"清除并覆盖"（对残留 BLOB 做多轮覆写，同盘机械盘有效；SSD 不做不可恢复承诺，文档明示）。
- 备份导出 = 口令槽包裹的 vault.db + 密文整体；无口令槽时禁止导出迁移（防"拖走即解"）。
- 崩溃一致性：所有写走 `BEGIN IMMEDIATE` + WAL；导出发布走"暂存目录→fsync→rename"原子发布（NFR/FR-605）。

### 5.4 规则 DSL `lm.rules/2`（继承 design.md §5.1 并扩展）

在 `lm.rules/1` 基础上新增字段（向后兼容：缺省即旧行为）：

```json
{
  "schema": "lm.rules/2",
  "scope": "project", "revision": 7,
  "globalEnabled": true,
  "spreadsheetHeaderSearchRows": 5,
  "modeDefaults": { "partial": { "keepHead": 1, "keepTail": 1, "maskChar": "*" } },
  "blacklist": [
    { "id": "r_0001", "kind": "plainText", "pattern": "星海示例科技", "target": "all",
      "displayLabel": "单位", "fixedAlias": "〈甲方A〉", "enabled": true, "priority": 60 }
  ],
  "whitelist": [ { "id": "r_0101", "kind": "regex", "pattern": "示例（仅演示）", "target": "all", "enabled": true } ]
}
```

- `kind ∈ plainText|wildcard|regex|custom_term|image_template(M3)`；`target ∈ all|text|spreadsheet|docx_table`。
- 正则安全子集：Python `regex` 编译 + 显式禁用递归/子程序调用/`\G`/回溯控制；匹配时限（软超时 100ms/条）与最大返回数（10000/条/单元）；空匹配拒绝；错误返回结构化 `rule_invalid`。
- 表头规则：`header.matchType ∈ plainText|wildcard|regex`，整单元格匹配；`pattern=""` 表示整列（FR-206）；改动只影响后续提取并触发待重审标记。
- 优先级数值越大越具体；消歧顺序：手动 > 白名单（同域压制）> 更高 priority > 更长匹配 > 稳定规则 ID 字典序；结果必须无部分重叠（含重叠者取并集外边界并标 `merged_dispute` 入审阅，禁止自动半遮蔽）。
- 变更 API：`{baseRevision, add[], update[], removeIds[]}`；冲突 409 + 最新 revision（FR-207/FR-313）。

### 5.5 命中/计划契约 `lm.hits/2`

沿用 design.md §5.2 结构，扩展：

```json
{
  "hitId": "hit_0001", "status": "accepted", "label": "name", "displayLabel": "姓名",
  "source": "ner", "ruleId": null,
  "valueRef": "vault://records/rec_x/hits/hit_0001",
  "action": "alias", "alias": "〈姓名A〉", "confidence": 0.93,
  "reviewState": { "autoAccepted": false, "threshold": null },
  "span": { "unit": "pdf_page", "page": 1, "start": 128, "end": 131,
            "bbox": [0.31,0.22,0.38,0.24], "coordinateSpace": "normalized_top_left" },
  "mode": "alias"
}
```

- 新增 `mode`（每命中可被策略覆盖：默认继承项目模式，命中级可改 action，支持"此命中改 blank"）；`action ∈ alias|partial|full|blank`。
- `source ∈ builtin|project_rule|ner|ocr_ner|visual_model|manual`；`confidence` 为 0–1 校准分数，`autoAcceptThreshold` 项目级配置（FR-208）。
- 坐标空间统一 `normalized_top_left`（PDF 页/图片/渲染页共用），文本单元另保留字符偏移；两套坐标在 `extractionRevision` 变化时同时失效并触发重审标记（FR-410 例外：已导出的修订不动）。

### 5.6 任务状态机（FR-705/NFR-002）

```text
job: queued → preparing → extracting → detecting → reviewing(暂停点) → planning
     → rendering → verifying → publishing → done
任意态 → cancelling → cancelled（清理暂存，不发布）
任意失败态 → failed(error_code)；可安全重试（幂等：同 job 参数+输入 hash 不变则复用产物）
```

- 取消：协作式（阶段检查点）+ 强制（kill worker 子进程）；渲染/验证阶段取消后暂存目录整删。
- 超时：每阶段默认上限（LO 转换 120s/文件、OCR 60s/页、渲染 30s/页），可配置；超时转 failed 可重试。
- 互斥：项目级写锁（文件锁 + SQLite 会话表）；全局并发 worker 数默认 2（FR-008/NFR-003）。

### 5.7 HTTP API 增量（现有 15 个端点保留）

新增（对齐 FR）：

```text
PUT  /api/projects/{pid}/rules                # lm.rules/2 + baseRevision（FR-203..207,213,214）
POST /api/projects/{pid}/records/{rid}/reextract          # 规则变更后重识别（FR-206）
POST /api/projects/{pid}/entities/{eid}/split             # 实体拆分（FR-308）
PATCH /api/projects/{pid}/hits/{hid}           # 扩展：relabel / mode 覆盖（FR-302..304,309）
POST /api/projects/{pid}/exports               # 扩展：format=source|markdown|docx（FR-117）
POST /api/projects/{pid}/restore/files         # 文件还原（FR-503/504）
GET  /api/projects/{pid}/records/{rid}/preview # 版式预览 PNG/坐标（FR-401）
GET  /api/jobs/{jid}/events                    # SSE 进度（NFR-001）
POST /api/jobs/{jid}/cancel                    # NFR-002
POST /api/system/lock                          # 锁定清除（FR-604）
```

### 5.8 CLI/MCP 契约（FR-701~704）

```text
localmask-cli redact <inputs...> --out <dir> [--project <id|path>] [--mode alias|partial|full|blank]
    [--entities id,...] [--rules file] [--format source|markdown|docx] [--color #RRGGBB]
    [--no-recursive] [--header-rows N]   # 退出码 0/1/2/4/5；stdout 单个最终 JSON
localmask-cli restore <inputs...> --project <id> [--output-file p] [--output dir]
localmask-cli export --project <id> --output <dir> [--format ...] [--record ID...]
localmask-cli rules list [--include-content] | apply --file rules.json
localmask-cli settings set --redaction-color "#RRGGBB"
localmask-cli status        # 版本/后台/存储可用性（无授权语义，"未解锁"=Vault 加锁）
localmask-cli mcp           # stdio；工具：redact/restore/export/rules/settings/status
```

- 所有命令先连接本机核心（同 UI 进程），单实例互斥（FR-008）；JSON 输出与 REST 同构；进度仅 stderr。
- MCP 默认渐进式工具集，`--all-tools` 开全量（对齐原产品形态）；隐私闸门语义：restore 结果落盘交还用户，MCP 不回读、不写入持久记忆（FR-702）。

### 5.9 目标源码目录（演进自现有 app/，不破坏现有结构）

```text
app/src/offline_mask/
├─ domain/     contracts.py(扩展 hit.mode/span) rules2.py policy_modes.py aliases.py(变体)
├─ detectors/  + regex_dsl.py wildcard.py header_rules.py ner/ocr/visual(worker 侧)
├─ engines/    base.py docx.py xlsx.py pdf.py + text.py(md/csv) image.py dxf.py office_lo.py
├─ vault/      + crypto.py dpapi.py store_db.py(替代内存 store) migrations.py
├─ jobs/       state.py workers.py limits.py
├─ review/     spans_merge.py preview_render.py report.py
├─ verify/     leak_scanner.py(pdf/ooxml/image/cad 多通道) publish.py
├─ cli.py mcp_server.py diagnostics.py
```

---

## 6. 分模块详细实现方案与技术选型

### 6.1 格式适配器统一接口（全部引擎实现同一契约）

```python
class Engine:
    def inspect(self, path) -> InspectReport      # 支持度/加密/动态风险/大小预算
    def extract(self, path, job) -> Extraction    # 不可变内容单元 + 坐标（unit: text/docx_story/cell_range/pdf_page/image_region/dxf_entity）
    def plan(self, extraction, hits) -> EditPlan  # 载体级操作清单（改/删/重建），含 mode 语义展开
    def render(self, path, plan, job) -> staged   # 输出到暂存目录，绝不写原件
    def verify(self, staged, canaries) -> Report  # 独立复查（§8.2 多通道）
    def restore(self, redacted, mapping, job) -> Restored  # 仅 alias 白名单格式（FR-118）
```

失败策略统一：`unsupported`（明确原因+建议）/`degraded`（记录保真度损失+用户确认）/`failed`（不发布）。任何载体无法检查即 `coverage.unsupportedCarriers` 非空 → 默认拒绝导出，除非用户显式降级（对齐 design.md §5.2）。

**逐格式选型与边界**：

| 引擎 | 首选 | 备选 | 关键限制与对策 |
|---|---|---|---|
| PDF | PyMuPDF（解析/redaction/重建）+ pikepdf（对象图清理/重写） | PDFium 绑定（不引入） | redaction 后必须 `pikepdf` 重写回收对象；嵌入图递归交 image 引擎；文字转曲/不可 OCR 矢量→人工复核（fail-visible） |
| DOCX | lxml 直改 OPC（现有管线扩展全部 story） | python-docx 仅辅助校验 | 脚注/尾注/批注从"剥离"升级为"脱敏后保留"（M1 内做到：FR-106 完整版）；修订统一先接受可见结果 |
| XLSX/XLSM | lxml OOXML 手术（现有）+ openpyxl 辅助 | — | 公式含敏感字面量→静态化并删缓存；sharedStrings 重建去孤儿；XLSM 宏默认剥离输出 xlsx |
| TXT/MD/CSV | 标准库 + `regex` | — | MD 解析链接/alt/HTML 文本节点；CSV RFC4180；编码探测 chardet 子集 |
| DOC/WPS/RTF/XLS/ET/PPT | LibreOffice headless（独立 profile、`--convert-to`） | — | 中间件秘密级；PPT 首选降级逐页 PDF；转换超时/失败→明确 failed |
| 图片 | Pillow + libvips（大图） | — | 全元数据剥离；多帧逐帧；透明通道写不透明色 |
| DXF | ezdxf（读+手术）或自研 group-code 状态机 | — | 只改文本值实体；结构校验重解析；句柄偏移重写校验 |
| DWG | ODA File Converter（用户提供路径） | 拒绝并降级导出 PDF | 外部进程隔离；转换暂存秘密级 |

**四模式在载体中的语义表**（实现必须逐格对齐，FR-301~304）：

| 载体 | alias | partial | full | blank |
|---|---|---|---|---|
| 文本单元/DOCX run | 替换为代号（保留 rPr） | 首尾保留+中部掩码 | 同长度掩码 | 删除文本节点 |
| 表格单元格 | 代号 | 掩码 | 掩码 | 清空单元格（保留结构） |
| PDF 数字文本 | 删 glyph+绘入代号 | 删 glyph+绘掩码串 | 删 glyph+绘全掩码 | 删 glyph 不补 |
| 图片/扫描区域 | 不适用（视觉目标无文本语义）→按 full 处理并提示 | 同 full | 像素擦除+目标色块 | 像素擦除（背景色） |
| DXF 文本实体 | 重写值 | 掩码 | 掩码 | 置空字符串（结构保留） |

> **动态对照（A+，§2.4 U10/D-1）**：原软件扫描件输出为 **OCR 重建页**（原位图丢弃、文本层重排、代号 chip 光栅化嵌入），非文本视觉（签章/手写/照片）随之丢失，且输出体积极小（11.6MB 扫描件→30KB）。本方案对扫描区域选择**像素擦除保留原图视觉**（保真更高、泄漏面更小、可保留签章供审阅），与原软件行为刻意不同；V1 验证该路线，若不达标备选才降级为"整页重建"（须文档化保真度损失并提示用户），见决策 D9。

### 6.2 识别与规则引擎

- **流水线**：`normalize(NFKC+偏移映射，现有) → 内置正则+校验位 → 规则 DSL(黑/白) → 表头/范围过滤 → NER(可选 worker) → OCR 文本后处理(可选) → 视觉检测(可选) → 统一 Candidate{label,span,bbox,score,source}` → 策略合并（§5.4 消歧）→ 命中入库。
- **partial 算法**（FR-302）：`mask = head + '*'*(n-keepHead-keepTail) + tail`；短值（≤3 字符）全掩码；掩码不泄露长度时用固定宽度（可配置，默认保长，文档化泄露风险）；身份证/卡号类固定显示前 3 后 4 规则可按 label 覆盖。
- **NER 选型**（FR-209）：首选 LAC-ONNX（30MB，CPU 实时）；召回不足时叠加 UIE-Base ONNX（118M）做二次召回（仅 name/address/org 三类 prompt）；输出经 `chinese_matching` 式对齐回原字符区间；词典型校验器（行政区划/姓氏/机构后缀，自建开放数据表）做置信度校准；阈值默认保守（高精确档），低置信一律候选入审阅（FR-208）。
- **OCR 选型**（FR-210）：RapidOCR PP-OCRv4 det+rec+cls（16MB）；DPI ≥200 渲染；行框→整行识别→span 映射 bbox；识别置信 <0.8 的行标记"OCR 低置信"强制人工；OCR 结果缓存按 (sha256, 模型版本, DPI) 键（FR-410）。
- **视觉检测**（FR-211）：人脸=OpenCV YuNet（Apache-2.0，CPU 快）；二维码/条码=OpenCV+zbar 绑定；印章=红色圆形 HSV 启发式 + 可选 YOLO 微调（自训，M3，语料自建）；签名/手写=无现成开放模型，先人工框选 + 模板匹配（FR-404）。全部输出候选+人工复核，默认不自动擦除（对齐 design.md §9.2-8）。

### 6.3 审阅与版式预览

- 预览渲染（FR-401）：PDF→PyMuPDF page pixmap；DOCX/XLSX/PPT→LO 转 PDF→同管线（缓存，绑定 extractionRevision）；文本视图保留为兜底（原软件亦有"回退文本视图"语义）。
- 坐标契约：预览层坐标 = `normalized_top_left` × 页高宽；命中框/OCR 框/人工框同空间存储（§5.5）；重叠冲突检测在保存修订时执行（FR-411）。
- 审阅修订（FR-3xx/4xx）：现有 PATCH/manual API 扩展 relabel/mode/split/视觉框；修订以 patch 序列持久化，可重放（FR-601 revisions 表）。

### 6.4 安全模型（汇总）

- 威胁模型边界（写入用户文档）：防本机磁盘离线取证（密文落盘）、防误分享（高敏底稿加密+显式解锁）、防格式旁路（多通道验证）、防恶意文档（worker 隔离+限额）；**不防**：同用户恶意进程实时读内存、管理员、物理取证 SSD 残留、侧信道。
- 原件只读；输出原子发布；任务结束清理暂存；预览缓存不含原值明文（渲染 PNG 属"原值可视化"，存 cache 且随项目删除清除，文档明示）。
- **TEMP/缓存残留对策（A+ 教训，§2.4 U13/D-4）**：原软件 `%TEMP%\localmask\_prepared-preview-cache\` 的明文 prepared PDF 在应用正常退出后仍残留，构成离线取证泄漏面。自研强制要求：prepared/预览缓存一律走 vault 密文通路，或退出钩子+任务结束双重强制清理；§8.2 第 9 通道"进程残留扫描"纳入发布门禁。
- 高敏工作底稿（命中表/代号表/含原值规则）与干净交付件物理分离目录 + 默认加密 + 导出显式解锁（FR-408/FR-212）。

### 6.5 UI 增量（React/TS，现有组件演进）

- 新增页面状态：规则编辑器（DSL 表单+导入导出+冲突预览）、模式选择器（四模式+颜色）、版式预览面板（canvas 叠加命中/OCR/人工框）、任务中心（进度/取消）、还原工作台扩展（文件还原）。
- 大列表虚拟化（10k 命中）；预览懒加载分页。

### 6.6 打包与体积（FR-002/003, NFR-009/010）

- M2 前：便携目录发行（PyInstaller onedir + 前端 dist + 许可清单 + fonts）。
- M3：Inno Setup 安装包 + Tauri 壳可选；模型资产 `assets-manifest.json`（版本+哈希，对齐原产品形态）；LO 便携树为**可选组件**（首启检测未安装则旧格式降级提示，从本地包导入安装，全程离线）。
- 预算：核心 ≤400MB；OCR +16MB；NER +30MB（LAC）或 +150MB（+UIE）；字体（思源黑体子集）+15MB；LO ≈1.2GB 可选。

### 6.7 升级与运维

- `meta.schema_version` 迁移脚本链 + 失败回滚（备份旧库）；升级前导出诊断包（脱敏）。
- 版本号语义 `MAJOR.MINOR.PATCH`；模型资产独立版本（`modelReleaseTag` 对齐原产品理念）。

---

## 7. 里程碑、工作包与风险优先的验证

### 7.1 里程碑总览

| 里程碑 | 目标 | 人日（估） | 出口判据 |
|---|---|---|---|
| M0 | （已完成）P0/P1 现状 | — | 见 `app/VERIFICATION.md` |
| **M1 基线硬化** | 安全闭环补全：持久化加密 Vault、四模式、规则引擎完整化、TXT/MD/CSV、文件还原、验证器泛化 | 18–26 | §8.3 M1 门禁 |
| **M2 扫描件与办公全格式** | OCR 闭环、PDF 全载体、XLSX 完整、LO 转换、NER、版式预览、审计报表 | 35–50 | §8.3 M2 门禁 |
| **M3 对齐与自动化** | CAD、视觉检测、CLI/MCP、水印/模板、打包升级、Tauri 壳（可选） | 30–45 | §8.3 M3 门禁 |

（假设：1 名熟悉 Python/TS 的全职工程师；复用现有代码；不计 LO/模型打包脚本调试的偶发开销。）

### 7.2 高风险技术验证（前置，M1 内启动，未达标触发备选）

| ID | 风险 | 最小实验 | 样本 | 通过标准 | 未达标备选 |
|---|---|---|---|---|---|
| V1 | 扫描中文 OCR 召回/坐标回写/像素重建 | RapidOCR 3 模型离线推理 + 坐标→PyMuPDF 像素擦除 + 重 OCR 复检 | 50 页合成扫描件（3 字号×3 旋转×3 噪声档）+ canary | 字级 recall ≥95%、坐标回写偏移 ≤2px、复检 canary 零命中（原软件 200dpi 中文扫描件 OCR 实测可命中，A+，§2.4 U10） | 降 DPI 重跑/换 PP-OCRv5/整页栅格化兜底（对齐原软件 OCR 整页重建路线，D9，须提示保真损失）；最坏：扫描件标"仅人工审阅"不自动擦除 |
| V2 | 复杂 PDF 底层删除完备性 | 表单值/附件/隐藏 OCG/ObjStm/线性化各构造 10 例 → redact+pikepdf 清理 → 多通道扫描 | 自构造+公开畸形样本 | 8 通道零残留（§8.2） | 自动整页栅格降级（FR-101→FR-102 路径）+ 警告 |
| V3 | DOCX/XLSX 全载体与还原往返 | 全 story/修订/批注/隐藏表/共享串孤儿/公式缓存参数化样本 40 例，脱敏→还原→结构 diff | 合成参数化语料 | 载体枚举 100% 覆盖清单；还原后关键内容字段 100% 等值；无孤儿旧串 | 不支持的载体显式剥离+警告（不冒充成功） |
| V4 | 中文 NER 召回/误报基线 | LAC-ONNX vs LAC+UIE 双档 vs 纯规则，含词典校准 | 500 句合成+公开脱敏语料（MSRA/CLUENER 子集）+ 同字面多上下文边界组（A+ 实证同串异上下文切分不一致，§2.4 U4/D-2） | 高精确档 precision ≥90%（name/org）；召回不足接受（候选人工） | 双档模型；最坏：NER 整体降级为"候选生成器"全人工确认 |
| V5 | 加密持久化与崩溃一致性 | DPAPI 封装/WAL 断电模拟（kill -9 循环）/篡改检测/迁移回滚 | 脚本化 1000 次随机 kill | 0 数据损坏；篡改 100% 拒绝；崩溃后任务可恢复或安全失败 | 降级"会话内存+显式导出加密文件"（保持 M0 模式但明示） |
| V6 | LO 无头转换稳定性/隔离 | 200 次 DOC/RTF/XLS/PPT 循环转换，独立 profile，内存/句柄监控 | 混合真实旧格式样本 | 0 泄漏 profile；0 僵尸进程；超时可取消 | 转换失败明确 failed；格式支持矩阵收窄并文档化 |
| V7 | 体积与启动控制 | PyInstaller onedir + 模型裁剪 + 冷启动计时 | 打包产物 | 核心 ≤400MB；冷启动 ≤5s（SSD） | 模型全量改可选组件；字体进一步子集化 |

### 7.3 工作包分解

**M1（基线硬化）**

| WP | 内容 | 需求 | 步骤要点 | 交付物 | 人日 |
|---|---|---|---|---|---|
| WP-1.1 | 存储与 Vault | FR-601~605, FR-406/407/410/413 | SQLite schema + DEK/DPAPI + AEAD 字段迁移 + 原子发布 + 迁移框架 | store_db.py + 迁移脚本 + V5 报告 | 4–6 |
| WP-1.2 | 规则引擎 lm.rules/2 | FR-203~207,213,214, FR-313 | DSL 解析/安全正则/通配/白名单/优先级消歧/revision 并发/导入导出 | rules2.py + 契约测试 + 规则 UI | 3–5 |
| WP-1.3 | 四模式策略引擎 | FR-301~305 | mode 语义表（§6.1）落到 hit.action + partial 算法 + 颜色参数 | policy_modes.py + 各引擎渲染分支 | 3–4 |
| WP-1.4 | TXT/MD/CSV 引擎 | FR-111,112,117 | 三个引擎 + 编码探测 + MD 结构节点 | text.py + 语料 | 2–3 |
| WP-1.5 | 文件级还原 | FR-118,119,503,504 | 白名单引擎 restore() + 批量后缀/防覆盖 + 结构恢复报告 | restore 管线 + 往返测试 | 3–4 |
| WP-1.6 | 验证器泛化+语料 | NFR-004,005,006 | canary 框架 + 8 通道扫描器 + 200 样本生成器 | leak_scanner.py + corpus | 2–3 |
| WP-1.7 | 任务治理基线 | FR-008, NFR-002,003 | worker 池 + 取消/超时 + 项目锁 + SSE 进度 | jobs/ 模块 | 1–3 |

**M2（扫描件与办公全格式）**

| WP | 内容 | 需求 | 人日 |
|---|---|---|---|
| WP-2.1 | V1 OCR 实验→扫描 PDF/混合件闭环→可搜索 PDF 重建 | FR-102,103,120,210,403 | 8–12 |
| WP-2.2 | PDF 全载体强化（嵌入图/表单/附件/加密件） | FR-104,105,305 | 3–5 |
| WP-2.3 | XLSX/XLSM 全载体（批注保留脱敏/图表缓存/名称/连接）+ 表头规则 | FR-109,206 | 4–6 |
| WP-2.4 | LO sidecar + DOC/WPS/RTF/XLS/ET | FR-107,108,110, NFR-002 | 5–7 |
| WP-2.5 | PPT/PPTX（LO 逐页 PDF 降级路线） | FR-113 | 4–6 |
| WP-2.6 | V4 NER 双档 + 词典校准 + 置信度策略 | FR-208,209 | 5–8 |
| WP-2.7 | 版式预览 + 高亮 + OCR 框 + 视觉框选补标 | FR-311,401,402,403,411 | 5–8 |
| WP-2.8 | 审计报表/命中对照 xlsx（加密高敏）+ 别名变体/拆分 | FR-306,308,312,408 | 2–3 |

**M3（对齐与自动化）**

| WP | 内容 | 需求 | 人日 |
|---|---|---|---|
| WP-3.1 | ASCII DXF + DWG/ODA 路由 | FR-115,116 | 4–7 |
| WP-3.2 | 视觉检测（人脸/二维码/印章启发式/签名模板）+ 相似搜索 | FR-211,404 | 6–10 |
| WP-3.3 | CLI + MCP + 退出码/批处理/幂等 | FR-701~705,507 | 5–8 |
| WP-3.4 | 水印/留痕导出 + 图形模板规则 | FR-309,312,404,409 | 4–7 |
| WP-3.5 | 打包/升级/诊断包/资产清单 | FR-002,003,004,006,007,009, NFR-009,010 | 4–6 |
| WP-3.6 | Tauri 壳（可选组件） | FR-001 | 3–5 |
| WP-3.7 | 性能基准与资源限额调优 | NFR-001,008 | 2–4 |

依赖关系：WP-1.1 → 1.5/2.8/3.3；WP-1.2 → 1.3 → 2.2/2.3；V1 → WP-2.1 → 2.7；V6 → WP-2.4/2.5；WP-2.x → 3.x。V1–V7 在 WP-1.1/1.2 并行期间即启动。

---

## 8. 端到端测试与发布验收计划

### 8.1 语料工程（NFR-005）

- 合成生成器（扩展现有 `generate_demo.py`）：每格式 ≥20 基础样本 + 边界变体（多 run/页眉页脚/批注修订/隐藏行列/共享串孤儿/外链嵌入/扫描旋转低质/多帧动画/重叠命中/白名单嵌套/空匹配/恶意正则/加密损坏超限 ZIP/路径穿越/XXE 载荷）。
- 每样本 canary 唯一（`林澜测试甲-7Q9X` 风格）+ 金标准 JSON（span/应否保留/载体）。
- 公开真实样本（脱敏用途的开源 PDF/Office 集合）仅做兼容性，不做精度金标准。

### 8.2 泄漏验证器（NFR-004，每次导出强制执行）

| 通道 | 检查 |
|---|---|
| 1 提取文本 | PyMuPDF/python-docx/openpyxl 重开输出，全文 canary 扫描 |
| 2 原始字节 | 输出文件字节级 canary 搜索 |
| 3 解压流 | ZIP 全部件/XML/PDF 对象流逐个解压扫描（含 ObjStm 展开） |
| 4 隐藏载体 | DOCX 修订/批注/自定义属性/孤儿子串；XLSX 隐藏表/名称/缓存；PDF OCG/表单/附件/缩略图 |
| 5 像素 | 擦除区重渲染→重 OCR；区域均值/方差 vs 原图差异阈值 |
| 6 元数据 | 全格式元数据字段白名单 |
| 7 结构 | OOXML 关系图完整、无孤儿引用；PDF 对象图无可疑旧 stream hash |
| 8 往返 | alias 输出→restore→关键字段等值比对 |
| 9 进程残留 | 任务结束+应用退出后扫描 %TEMP%/暂存/cache 目录无明文原值与 prepared 副本（A+ 教训：原软件 prepared PDF 残留，§2.4 U13/D-4；发布门禁） |

任一通道命中 canary → 导出失败不发布（fail-closed），报告定位到通道+载体。
本验证器方法论已在本轮动态分析中对原软件输出实测跑通（`_dyn\scripts\verify_outputs.py`，8 通道：文本/原始字节/解压流/元数据/批注/表单/附件/TOC + 像素渲染），可作为 leak_scanner 的实现起点。

### 8.3 各里程碑发布门禁（可量化 DoD）

- **M1**：pytest 全绿；§8.2 九通道对 PDF/DOCX/XLSX/TXT/MD/CSV 零泄漏；四模式×格式语义表全参数化用例通过；restore 仅 alias 白名单且往返等值 100%；DPAPI/WAL kill -9 循环 1000 次零损坏；断网 e2e；规则消歧无部分重叠断言。
- **M2**：V1/V3/V4/V6 报告达标或备选生效；扫描/混合 PDF 闭环 + OCR 缓存命中；全格式矩阵（§3.3）P0/P1 项 100% 实现或显式 experimental 标注；NER 高精确档 P≥90%（合成集）；版式预览坐标回写偏差 ≤2px；50MB 文档 ≤60s（基准机）。
- **M3**：CLI/MCP 契约测试 + 六工具 e2e；CAD 往返结构校验；视觉检测逐模型报告（P/R/阈值）；打包体积 ≤ 预算 + 冷启动 ≤5s；升级迁移演练（M2 库→M3 库）回滚成功。

### 8.4 安全测试专项

断网抓包（本机全接口 e2e 无外连）；重启/崩溃后解密恢复与明文残留扫描（含 pagefile 提示、cache 目录审计）；并发（同项目双写 409、取消竞争、双实例互斥）；恶意文档（压缩炸弹/XXE/超长路径/畸形结构全部拒绝且错误可读）。

---

## 9. 许可、体积、版本升级与运维

### 9.1 许可清单（打包前逐项复核，NFR-009）

| 组件 | 许可 | 个人自用结论 | 来源 |
|---|---|---|---|
| PyMuPDF/MuPDF | AGPL-3.0 或 Artifex 商业 | 自用+不分发无碍；**若未来对外分发闭源需商业许可**；PyMuPDF Office 纯商业、不使用 | https://pymupdf.io/licensing ；https://pypi.org/project/pymupdf/2.1/ |
| pikepdf/qpdf | MPL-2.0 / Apache-2.0 | 可用 | 官方仓库 |
| RapidOCR + PP-OCRv4 模型 | Apache-2.0（模型同许可再分发） | 可用可再分发 | https://rapidai.github.io/RapidOCRDocs/latest/en/model_licenses/ |
| LAC-ONNX | 上游 LAC Apache-2.0；包许可待复核 | 锁定前复核（U 级） | https://pypi.org/project/lac-onnx/ |
| UIE（PaddleNLP） | Apache-2.0 | 可用 | PaddleNLP 官方 |
| LibreOffice | MPL-2.0（部分 LGPL/GPL 组件） | 未修改二进制可再分发，附清单 | https://www.libreoffice.org/licenses/ |
| OpenCV(YuNet)/zbar、FastAPI、pydantic、lxml、openpyxl、python-docx、onnxruntime、ezdxf | Apache-2.0/MIT/BSD 系 | 可用 | 各官方仓库 |
| ODA File Converter | 免费但不可再分发 | 用户自行下载提供路径 | ODA 官网 |

### 9.2 体积与升级

见 §6.6/6.7。资产清单 `assets-manifest.json`（name/sha256/version/modelReleaseTag），启动自检校验（FR-009）；损坏资产→按清单提示重导入本地包，全程离线。

### 9.3 运维事项

数据目录迁移（FR-006）；诊断包=脱敏事件日志+版本+检查结果（FR-007）；项目归档=口令槽加密导出（§5.3）。

---

## 10. 未决问题与需要拍板的最少决策清单

| # | 决策 | 推荐 | 理由与备选 |
|---|---|---|---|
| D1 | PDF 难页（无法证明删净）自动降级整页栅格重建，是否接受？ | **接受** | 版式轻微变化换取确定性零泄漏；备选：拒绝导出强制人工 |
| D2 | 密钥体验：仅 DPAPI（同账户免密）vs 增加启动口令 | **M1 仅 DPAPI，M2 加可选口令槽** | 易用优先；口令槽同时是备份导出的前提 |
| D3 | 原件快照：默认不保存 vs 默认加密快照 | **默认关，提供可选加密快照（FR-606）** | 省空间且降低复制面；需要"删原件后仍可重导出"再开。注：原软件实测**默认保存**加密原件快照（A+，§2.4 U13），对齐派可改默认开 |
| D4 | 模型打包：OCR 内嵌（+16MB）/ NER 内嵌 vs 全部可选组件 | **OCR 内嵌、NER+视觉可选** | OCR 是扫描件刚需；NER 体积大且可规则兜底 |
| D5 | LibreOffice 便携树（≈1.2GB）：随包 vs 可选组件本地导入 | **可选组件** | 核心包保持 ≤400MB；旧格式用户一次导入 |
| D6 | DWG：接受"用户提供 ODA File Converter"前提，否则降级导出 PDF？ | **接受** | 无开放 DWG 库；备选：完全不做 DWG |
| D7 | PPT/PPTX 首选降级为逐页 PDF（不可编辑）是否接受？ | **接受**（M3 若 LO 回写 PPTX 验证通过再升级） | 保真不可控时安全优先 |
| D8 | 是否需要 Tauri 桌面壳 | **M3 可选** | 浏览器形态已可用；壳仅提升体验 |
| D9 | 扫描件输出路线：像素擦除保留原图 vs 对齐原软件"OCR 整页重建" | **像素擦除保留原图**（与原软件刻意不同） | A+ 实证原软件扫描输出丢弃原位图整页重建（11.6MB→30KB），签章/手写/照片必然丢失（§2.4 U10/D-1）；像素擦除保真更高、泄漏面更小；V1 实验不达标时备选降级为整页重建并显式提示保真度损失 |

其余取舍（正则子集、消歧顺序、partial 规则、白名单语义等）均已在 §5/§6 给出推荐实现，无歧义则按文档执行。

---

## 11. 立即可以启动的第一批任务（按顺序）

1. **WP-1.1 存储与 Vault**（FR-601~605）：SQLite schema + DPAPI/DEK + AEAD 字段 + 迁移框架——一切持久化功能的前置；同步启动 **V5** 崩溃一致性脚本。
2. **WP-1.2 规则引擎 lm.rules/2**（FR-203~207/213/214）：DSL+安全正则+消歧+revision——可与 1 并行。
3. **WP-1.3 四模式策略引擎**（FR-301~305）：语义表落地 + partial 算法 + 颜色。
4. **WP-1.4 TXT/MD/CSV 引擎**（FR-111/112/117）：最短路径补齐基础格式面。
5. **WP-1.5 文件级还原**（FR-118/119/503/504）。
6. **WP-1.6 验证器泛化 + 合成语料**（NFR-004/005/006）：canary 九通道（§8.2，含进程残留扫描）——后续所有格式的质量地基。可直接复用本轮动态分析的 `_dyn\scripts\verify_outputs.py` 与 19 文件 canary 语料作为起点。
7. **WP-1.7 任务治理基线**（FR-008/NFR-002/003）。
8. **V1 OCR 最小实验**（与 1–3 并行）：RapidOCR 离线推理 + 坐标回写 + 像素擦除原型，产出 M2 范围决策数据。
9. **V6 LibreOffice 转换循环测试**（提前暴露旧格式路线风险，不需要等 WP-2.4）。

> 执行约束重申：本方案落地时不得修改 `docs/analysis.md`、`docs/design.md` 与既有测试语义；`app/` 演进遵循现有模块布局；每个工作包合入前必须通过 §8.2 验证器与对应门禁用例。
