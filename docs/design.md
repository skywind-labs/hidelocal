# LocalMask 自用离线重构：全功能架构蓝图与 MVP 设计

> **状态**：仅设计文档，不在 `app/` 写业务代码。依据是 [`analysis.md`](analysis.md) 的静态取证；所有示例均为虚构，模型/第三方库为设计选型，不代表对原产品的精确复刻。  
> **取舍**：面向个人自用、离线优先、尽可能覆盖分析到的功能；**内容正确性与隐私安全高于版式逐像素一致，也不要求输出数字签名仍然有效**。无法安全处理的结构必须拒绝或明确降级，不能“处理成功”却保留旧原文。  
> **刻意的简化**：商业授权、试用额度、设备绑定、遥测/自动更新、让第三方 AI 宿主不再读取文件的 Hook 不进入本机核心；可保留可选 CLI/MCP。原产品的私有加密格式、私有恢复标记、二进制规则加密容器不作为兼容目标。

## 1. 用户旅程与范围

1. 用户选择文件/文件夹，沿用或新建项目；选 `alias/partial/full/blank`、内置实体与项目规则，产生独立输出，原件永不改名或覆盖。
2. 本地引擎提取文字、表格、图片、注释等全部内容载体，产生带精确位置与来源的命中项；同一原文实体在项目内复用同一代号。
3. 桌面审阅按文本/原版式定位、增删/改类型/移动遮罩；修改保存为与引擎无关的修订记录，重新导出不重新 OCR。
4. `alias` 可从项目映射还原到支持的草稿；其余模式不可逆。PDF/图片不提供“恢复原文”。
5. 导出分两类：**干净交付件**（脱敏正文/表格/图片/PDF 等）与 **高敏工作底稿**（命中表、代号表、带原文的规则/标注）。默认只给前者，后者显式解锁、加密存放、永不进普通日志。

**不把原产品宣称当保证**：原程序的 OCR/NER/视觉识别只能借鉴功能面；本设计用合成金标准语料评估，准确率不足时宁可多标交由人工确认。

## 2. 功能对等矩阵与交付优先级

| 能力 | 分析依据 | 自研优先级 | 验收要点 |
|---|---|---|---|
| 本地 Web/桌面壳、项目列表、新建/追加/重命名/删除、原件不覆盖 | CLI/项目类型 | **M1 必须有** | 同项目代号/规则延续，目录冲突拒绝，操作可取消 |
| `alias/partial/full/blank`、黑白名单、plain/wildcard/regex/custom_term、表头规则 | CLI 帮助、规则类型/错误 | **M1 核心** | 优先级确定、revision 冲突拒绝、映射仅 alias 产生 |
| TXT/Markdown/CSV；DOCX 基础正文/表格/页眉脚注；数字 PDF 真删除 | 格式适配/日志 | **M1 安全闭环** | 独立校验器对原始流/像素扫描零残留 |
| PNG/JPEG 位图文字与视觉目标擦除（重建像素） | 图像链、颜色规则 | **M1 简版 / M2 完整** | 写像素、去元数据、重编码；无旧像素可达 |
| 命中审阅：文本视图/原版式/增删改、自动与手动命中 | ReviewScope/日志 | **M1 文本视图 + M2 版式视图** | 修订可重放、坐标稳定、高敏底稿加密 |
| 代号表固定/自动、同主体别名后缀、冲突处理、导入导出 | CLI/MCP/规则 | **M1 核心别名；M2 完整报表** | 同实体稳定、不同实体不可共用同一代号 |
| 扫描 PDF OCR、重建可搜索 PDF、图像印章/签名/人脸/二维码/条码 | OCR/SEG/FACE 日志 | **M2**（视觉检测按模型逐个验收） | OCR 位置映射可靠，像素重建不携带旧图或旧 OCR 层 |
| XLSX/XLSM/CSV 原生结构脱敏；XLS/ET 经 LibreOffice | 表格专用 worker、宏/外链线索 | **M2**（M1 可先 CSV 读写） | 清共享串/公式缓存/批注/隐藏对象；宏默认剥离 |
| DOC/WPS/RTF/PPT/PPTX 经 LibreOffice 转换；PDF/Markdown/DOCX 降级导出 | LO 便携树/转换错误 | **M2** | 中间件按秘密处理；不支持页/对象拒绝或明确降级；最终容器校验 |
| 可还原：DOCX 文本与尽可能多结构、XLSX/XLS/XLSM/CSV、TXT/MD | 帮助/结构恢复字符串 | **M2**：文本/表格保语义；**M3**：复杂 DOCX 结构保真/历史恢复增强 | 可逆模式白名单；版式变化允许，原文语义与关键内容字段必须恢复，无法恢复显式警告 |
| CLI + stdio MCP：redact/restore/export/rules/settings/status | CLI 帮助 | **M1 内部 API；M2 CLI；M3 MCP** | stdout 纯 JSON、日志不泄密、路径与项目授权边界 |
| 水印/留痕/标注版、命中 xlsx、诊断包 | 导出/诊断日志 | **M3（可选）** | 与干净交付件物理分离；敏感报表加密；诊断先脱敏 |
| 图形模板/相似图章搜索、复杂表格/全办公转换、DWG/二进制 DXF、保护台账/宿主 Hook | 规则/视觉/ODA/集成日志 | **M3 可选增强** | 逐项独立开关，不能拖累 M1 安全基线 |
| 授权/额度/签名续期/自动更新/遥测 | 授权字符串 | **不复刻** | 单用户离线即可运行 |

## 3. 技术栈备选与推荐

### 3.1 比较

| 方案 | 开发效率 | 离线打包体积（工程估算，未实测） | PDF 物理级文本移除能力 | 结论 |
|---|---|---|---|---|
| **A. 本地 Web（React/TS）+ Python 编排内核 + 原生库** | **最高**：一套语言做规则、文档、密码学、CLI/MCP；UI 与核心可独立测试 | 中等：无 OCR/LO 时约 80–250 MB；加 OCR/视觉模型再增数十到数百 MB；若随包 LibreOffice 再加约 1 GB | **强**：PyMuPDF 做内容级 redaction/对象图操作，pikepdf/QPDF 做清理检查，必要时栅格重建；仍必须自己写验证器 | **推荐首选**：最快做出内容正确的完整产品 |
| B. Tauri 2 + TypeScript UI + Rust 核心 | 中：壳更大更小，但多格式解析/图文引擎/加密/OCR 集成与调试慢 | 最小档：约 15–50 MB，加模型另算；依赖 WebView2 | 中到强：MuPDF/PDFium 的 Rust 绑定可做，但高级 redaction、字体子集、对象回收要更多原生工作 | 适合 M3 做可选薄桌面壳或资源敏感发布；不建议作为首版全部重写 |
| C. Electron + Node/TS | 最高之一：Web 生态最熟，跨平台一致 | 大：Chromium 通常约 150–300 MB 起步 | 弱在纯 JS；仍需 MuPDF/QPDF 原生模块或 sidecar | 对轻量自用不划算；若已熟 Electron 可只当 UI 壳 |
| D. C#/.NET + WPF/WebView2 | 中高：Windows 集成好、库成熟 | 约 60–150 MB 自包含 | 强依赖商业/第三方 PDF 库；开源方案对象清理能力参差 | Windows 单平台可接受时的备选，跨格式开源组合不如 A 直接 |

> 体积是预算不是测量值；PyMuPDF、QPDF/pikepdf、OCR 模型、LibreOffice 等许可证/再分发条款应在打包前核对。个人自用不需要构建自动更新服务。

### 3.2 推荐落地组合（方案 A）

- **UI**：TypeScript + React + Vite（或 Svelte，团队熟悉优先）；纯静态资源由本机服务提供，无 CDN/远程字体/埋点。M3 可用 Tauri 2 包裹同一静态 UI，核心不搬家。
- **本机服务/编排**：Python 3.12，FastAPI + Uvicorn；只监听 `127.0.0.1` 随机端口；单用户单实例，项目写入与导出通过有界队列/互斥锁，重型识别/转换在可取消子进程 worker，收集头尾日志与资源上限。
- **规则/领域**：Python 标准库 + `regex`（固定版本、禁止嵌套量词灾难回溯）或 RE2 风格；表头/通配自行实现确定性匹配器；Pydantic 验证契约。
- **文档**：TXT/MD/CSV 原生；DOCX 用 `lxml` 直接操作 OPC/ZIP XML，`python-docx` 只辅助检查；XLSX 用 OOXML 手术为主，普通报表可辅以 `openpyxl`，但不能接受其静默丢部件而不校验；旧 Office/PPT 用随包可选 LibreOffice 无界面转换（独立用户配置目录、禁用宏/允许禁用更新与外连）。
- **PDF**：PyMuPDF 做解析/渲染/redaction 与重建；pikepdf/QPDF 做清理重写/结构检查；仅用 MuPDF 而不做验证不够。字体用嵌入的开源子集或转为无害标记；中文 alias 若字体缺失，优先将替换文本绘制为带嵌入字体的新文本，不能默默出方框。
- **图像**：Pillow + libvips/ImageMagick 按需；实际像素擦除后重新编码。OCR 首选 ONNX Runtime + 可替换开放权重（如 PP-OCR/RapidOCR 系列，具体版本基准后锁定）；M1 可无模型，M2 作为下载/可选资产，始终离线。
- **可选智能识别**：开放权重的本地 OCR 文本检测/识别/方向分类；中文 NER 用可替换 ONNX token 分类模型 + 确定性校验器（证件/手机/银行卡号校验位、地区/机构词典）；视觉人脸/印章/签名分别做适配器，接受置信度与人工复核，不在核心硬绑一个不可替换模型。
- **存储/密码学**：SQLite 3（WAL）保存非敏感索引/项目状态；敏感字段/映射用 `cryptography` AES-256-GCM 加密后存 BLOB；每项目随机 256-bit DEK，Windows DPAPI（当前用户）包装 KEK，可选口令 Argon2id 独立包装；随机 nonce 永不复用，AAD 绑定 projectId/表/记录 ID/版本。Windows 下 `ctypes`/WinCrypt 调用 DPAPI；M1 可不做口令导出。
- **打包**：`uv` 锁依赖；PyInstaller/Nuitka onedir 生成自包含目录（比 onefile 启动快、临时解包更少），保留第三方许可证；附离线字体/模型；首次启动只做完整性/版本检查，不联网。Tauri 仅 M3 外壳，不要求先装 Rust 工具链。

> 选 A 的原因：PDF 彻底清理、OOXML 多 story、表格缓存、图像重编码与密码学都需要较强生态；Python 能最短路径先实现正确性，再由独立校验器兜底。代价是冻结分发包比纯 Rust 大、启动略慢、内存峰值取决于 PDF/OCR；M1 先用无模型核心，确保轻量。

## 4. 全功能架构与模块划分

```text
┌──────────────── 浏览器/未来 Tauri WebView：离线 SPA ────────────────┐
│ 项目/导入  规则与代号  任务进度  审阅(文本/版式/像素)  导出与还原  │
└──────────────────────────── HTTPS/本机Token ─────────────────────────┘
                 Localhost API 网关（随机端口/会话/CSP/审计事件）
   ┌───────────────┬────────────────┬────────────────┬─────────────────┐
   │ Project/Job   │ Rule & Policy  │ Review Service │ Export/Restore  │
   │ 项目、队列、  │ 黑白名单、优先级│ 修订、alias、  │ 重渲染/降级输出 │
   │ 取消、锁、限额│ 4 模式、置信度 │ 冲突、命中报表 │ 可逆性门禁      │
   └───────────────┴────────────────┴────────────────┴─────────────────┘
   ┌───────────────┬────────────────┬────────────────┬─────────────────┐
   │ Text Engines  │ Office Engines │ PDF Engine     │ Image/CAD...    │
   │ txt/md/csv    │ docx/xlsx；LO  │ PyMuPDF+QPDF   │ PIL; DXF parser │
   │ span 规范化   │ 旧格式/PPT 适配│ 栅格重建/清理  │ 可选外部转换器  │
   └───────────────┴────────────────┴────────────────┴─────────────────┘
   ┌─────────────────────── Detection / Normalization ────────────────┐
   │ 内置规则→词典/校验器→项目规则/NER→视觉检测；统一坐标/来源/置信度│
   │ 可替换 ONNX workers（OCR、NER、SEG/FACE），无模型降级为规则+人工 │
   └───────────────────────────────────────────────────────────────────┘
   ┌────────────── Vault + Verifier + Diagnostics ─────────────────────┐
   │ 加密映射/规则原文/修订/原件快照；输出重开、原串扫描、渲染/结构   │
   │ 自检；不留原文的结构化日志；只读诊断包；崩溃恢复与原子发布        │
   └───────────────────────────────────────────────────────────────────┘
```

### 4.1 模块职责

1. **API/会话层**：启动生成 256-bit 会话令牌，URL fragment 传到前端后立即清除并换 HttpOnly/SameSite=Strict Cookie；校验 Host/Origin/CSRF；文件选择只通过本机系统对话框或显式用户路径；不在 URL/日志暴露敏感路径。
2. **项目/任务域**：项目状态 `created → preparing → analyzing → reviewing → exporting → ready/failed/cancelled`；追加、删项目、改存储位置均显式。每项目互斥写锁，识别/导出可取消，取消后不发布半成品。错误码沿用可读类别（参数/不支持/需解锁/忙碌/资源/校验失败/取消），不照搬授权码语义。
3. **规则/策略域**：规则集版本、作用域、增删改乐观并发；检测候选归一化、区间映射、黑白名单合并、人工 override；别名分配唯一性。
4. **检测适配层**：文本规则与校验器作为默认可离线确定路径；NER/OCR/视觉统一返回 `Candidate{label, span,score,source,modelVersion,bbox?}`；后处理不能越过格式边界或把归一化后的偏移错用到原串。
5. **格式引擎层**：每个引擎实现 `inspect()`（支持度/加密/动态风险）、`extract()`（不可变内容单元与坐标映射）、`plan()`（哪些载体必须改/删）、`render()`（输出到私有工作区）、`verify()`（独立复查）；旧格式/转换器是可选 sidecar，失败不伪装成功。
6. **Vault**：保存加密映射、规则原文、人工修订、必要原件快照与预览缓存引用；只有 alias 模式产生 `entities`；不同模式仍保存命中元数据但无逆向手段。高敏表单独 `seal/reveal`。
7. **验证与诊断**：每次导出必跑机器验证；失败则不发布最终路径并标失败。结构化事件只记 ID、hash、计数、耗时、错误码；原文、alias→原文、路径文件名敏感部分不进普通日志。

### 4.2 未来目录草案（本次不创建）

```text
localmask-self/
├─ pyproject.toml / uv.lock
├─ src/localmask/
│  ├─ __main__.py, api.py, session.py, jobs.py
│  ├─ domain/       contracts.py, rules.py, policy.py, aliases.py, errors.py
│  ├─ detectors/    normalize.py, validators_zh.py, regex_safe.py, ner.py, ocr.py, visual.py
│  ├─ engines/      base.py, text.py, docx.py, xlsx.py, pdf.py, image.py, cad.py, office_lo.py
│  ├─ vault/        crypto.py, store.py, migrations.py, atomic.py
│  ├─ review/       spans.py, annotations.py, report.py
│  ├─ verify/       pdf_audit.py, ooxml_audit.py, image_audit.py, publish.py
│  ├─ cli.py, mcp_server.py, diagnostics.py
│  └─ web/          built static UI assets
├─ ui/              React/TS/Vite source（仅未来）
├─ resources/       fonts, optional open-weight models, third-party notices
├─ tests/           unit/, contract/, corpus_synthetic/, e2e/, security/
└─ scripts/         build, corpus generation, benchmark, audit
```

## 5. 核心数据契约

以下为自研契约，沿用分析证实的命名语义但不声称与原内部 JSON 全字段兼容。真实原词只在 Vault 密文中；日志/事件总线上只传 `valueRef` 或已脱敏 alias。

### 5.1 规则配置 `lm.rules/1`

```json
{
  "schema": "lm.rules/1",
  "scope": "project",
  "revision": 7,
  "globalEnabled": true,
  "spreadsheetHeaderSearchRows": 5,
  "blacklist": [
    {
      "id": "r_0001", "kind": "plainText", "pattern": "星海示例科技",
      "target": "all", "displayLabel": "单位", "fixedAlias": "〈甲方A〉", "enabled": true
    },
    {
      "id": "r_0002", "kind": "regex", "pattern": "HR-[0-9]{4}",
      "target": "all", "displayLabel": "员工编号", "enabled": true
    },
    {
      "id": "r_0003", "kind": "wildcard", "pattern": "示例项目编号：*",
      "target": "all", "displayLabel": "项目编号", "enabled": true
    },
    {
      "id": "r_0004", "kind": "custom_term", "pattern": "蓝鲸计划",
      "target": "all", "displayLabel": "内部项目", "enabled": true
    },
    {
      "id": "r_0005", "kind": "plainText", "pattern": "",
      "target": "spreadsheet", "header": {"matchType": "plainText", "pattern": "客户编号"},
      "displayLabel": "客户编号", "enabled": true
    }
  ],
  "whitelist": [
    {"id": "r_0101", "kind": "plainText", "pattern": "示例（仅演示）", "target": "all", "enabled": true}
  ]
}
```

- `id` 项目内稳定；`kind ∈ plainText|wildcard|regex|custom_term|image_template`；`target ∈ all|text|spreadsheet|docx_table`（后两类是自研可扩展枚举，不冒称原枚举）。`image_template` 仅 M3，引用 Vault 中加密模板元数据，导出规则包默认不带原图。
- `plainText` 非空；通配符 `*` 匹配零个或多个字符，其他字面化转义；`regex` 是文档化安全子集，整条模式不加 `/.../`，拒绝非法/空匹配；`custom_term` 等同非空字面自定义词只换标签。规则中的真实换行/制表符由结构化 JSON 表达；不允许借转义绕过长度限制。
- `header.pattern` 对整个表头单元格匹配，空 `pattern` 的 `plainText` + 表头表示整列；表头查找行数限制 1–100，逐 sheet 独立。表头规则改变列映射，仅对后续提取生效并刷新待审阅项目，不静默改写已交付文件。
- `fixedAlias` 只允许黑名单 `plainText/image_template`；非空、无控制字符、不含 `〈〉《》[]<>` 等定界冲突；同代号不能指向两实体。白名单不分配 alias。
- 变更 API `{baseRevision, add[], update[], removeIds[]}`；`baseRevision` 不等于当前则 409 并返回最新 revision。全局总开关只影响新项目；项目删除规则用 remove，不设项目级 enable。规则内容接口默认只返回计数/revision；`includeSensitive=true` 需显式确认，返回体不记录到历史。

### 5.2 脱敏命中 `lm.hits/1`

```json
{
  "schema": "lm.hits/1",
  "projectId": "prj_01JEXAMPLE",
  "recordId": "rec_01JEXAMPLE",
  "document": {"format": "pdf", "sha256": "<原始摘要>", "adapter": "pdf-mupdf/1"},
  "mode": "alias",
  "extractionRevision": "ext_7",
  "coverage": {"ocrUsed": true, "visualModels": ["seal/1"], "unsupportedCarriers": []},
  "hits": [
    {
      "hitId": "hit_0001", "status": "accepted", "label": "name", "displayLabel": "姓名",
      "source": "ner", "ruleId": null, "valueRef": "vault://records/rec_01JEXAMPLE/values/hit_0001",
      "action": "alias", "alias": "〈姓名A〉", "confidence": 0.93,
      "span": {"unit": "pdf_page", "page": 1, "start": 128, "end": 131,
               "bbox": [0.31, 0.22, 0.38, 0.24], "coordinateSpace": "normalized_top_left"},
      "revision": 3
    },
    {
      "hitId": "hit_0002", "status": "accepted", "label": "seal", "displayLabel": "印章",
      "source": "visual_model", "ruleId": null, "valueRef": null,
      "action": "blank", "alias": null, "confidence": 0.88,
      "span": {"unit": "image_region", "page": 2, "bbox": [0.61, 0.70, 0.79, 0.86], "coordinateSpace": "normalized_top_left"},
      "revision": 1
    }
  ],
  "updatedAt": "2026-12-23T12:00:00+08:00"
}
```

- 内部持久契约**不存 `original` 明文**：`valueRef` 解析到 Vault 密文，解密后的 `HitView` 仅在本机 UI 内存；alias/遮罩结果可显示；印章/人脸等纯视觉命中可为 `valueRef:null`，不可逆。分析时“原文预览”字段若存在，只在加密层内。
- `status ∈ candidate|accepted|rejected|manual_added`；自动命中需审阅确认后才进入最终计划（可配置全置信度自动接受，阈值明确）。`label` 系统稳定键，`displayLabel` 仅显示；`source ∈ builtin|project_rule|ner|ocr_ner|visual_model|manual`。
- `span.unit` 可为 `text_range|docx_story_range|spreadsheet_cell_range|pdf_page|image_region|cad_entity`。文本坐标以原始提取单元为基准（不是 NFKC 后文本），PDF/图像同时保留 bbox；表格含 sheet/row/col/共享串引用；改规则或 OCR 版本后 `extractionRevision` 变化，旧人工修订只能按内容指纹/上下文迁移，无法可靠迁移则重审。
- 最终计划合并同载体重叠区间：人工接受/新增 > 自动接受；同作用域白名单在自动候选阶段压制黑名单；不同长度重叠按“并集外边界 + 最具体规则/手动标签”，冲突必须显式解决，不能产生半遮蔽泄漏。`partial/full/blank` 永远无逆向 `valueRef` 可用路径，命中记录亦只留不可逆摘要/统计。
- `coverage.unsupportedCarriers` 必须为空或导出被用户显式降级允许；任何未检查的嵌入对象/加密容器均算覆盖缺口，不能写“全部脱敏”。

### 5.3 本地代号映射 `lm.alias-map/1`

```json
{
  "schema": "lm.alias-map/1",
  "projectId": "prj_01JEXAMPLE",
  "revision": 12,
  "hideAliasVariantsOnExport": true,
  "entities": [
    {
      "entityId": "ent_0001", "subjectKey": "hmac-sha256:base64url:<项目密钥派生索引>",
      "label": "name", "displayLabel": "姓名", "originalRef": "vault://project/prj_01JEXAMPLE/entities/ent_0001",
      "mainAlias": "〈姓名A〉", "variants": ["〈姓名A〉", "〈姓名A别名〉"],
      "fixedAlias": false, "sourceRuleIds": [], "firstSeenRecord": "rec_01JEXAMPLE", "createdAt": "2026-12-23T12:00:00+08:00"
    }
  ],
  "conflicts": []
}
```

- `subjectKey = HMAC-SHA256(K_index, label ‖ 0x00 ‖ canonicalOriginal)`：项目随机 `K_index` 保管在 Vault；用于判等而不暴露原词，**不保存裸 SHA-256 原词**（易被字典枚举）。`canonicalOriginal` 先做 Unicode NFC、去首尾空白；不做会改变主体身份的激进归并。姓名同字异人无法纯靠字符串区分，MVP 合并同标签同原文，审阅可手工拆分，拆分后分配新代号并记录范围修订。
- 自动代号 `〈{displayLabel}{序号}〉`，序号为主体在该标签的稳定顺序；可自定义固定代号并生成后缀变体；同一 `alias` 全局唯一指向一个 `entityId`。所有出现处以规范化 span 整段替换，跨 run/文本节点仍输出一个 alias。
- SQLite 逻辑：`projects`（非敏感元数据/wrapped key）、`records`（文件 hash、模式、适配器版本）、`rule_docs`（密文 JSON blob）、`hits`（密文 value/位置索引）、`entities`（密文原词、HMAC 索引、alias 唯一约束）、`aliases(entity_id, alias, variant_kind)`、`review_revisions`（密文修订、序号）、`jobs`（非敏感状态）。所有秘密字段密文含 `key_version/nonce/ciphertext`；AAD 绑定表名/项目/记录/字段。还原只接受 `mode=alias` 且项目密钥可解封；导出映射报表本身是高敏操作。
- 加密：独立项目 DEK；落盘只存 DPAPI 包裹后的 DEK；密文 AEAD 验签失败即拒绝，不返回部分明文。备份/迁移必须连同 keyslot 与对应密文一致导出；普通版本控制仓库不提交 keyslot。口令备份只是可选第二 KEK，不靠“记住密码”实现离线登录。

### 5.4 任务/修订最小事件契约（补充）

`JobEvent{jobId, seq, phase, unit, completed, total, status, errorCode, recordedAt}` 不含原文；`AnnotationPatch{hitId|newTempId, op:add|edit|accept|reject|move|resize|relabel, span?, label?, alias?, baseRevision}` 带乐观并发；`ExportManifest{recordId, outputIds, format, mode, contentSha256, verifierReportId, warnings[], signed:false}`，输出摘要不是原文。

## 6. 格式处理与“删除而非遮盖”的具体路线

### 6.1 文本型引擎

- **TXT/Markdown/CSV**：按字节解码严格 UTF-8（可选 BOM），偏移从源文本直接映射到 Python 字符串并保留换行；NFC 规范化建索引映射，不改写未命中字节。CSV 用 RFC 4180 解析，只在解码后字段中替换，再正确加引号；不对转义/引号全局正则。Markdown 应处理正文、链接文本/URL 可识别字段、图片 alt/title 与原始 HTML 文本节点；对仅隐藏于代码块/注释的原词也扫描，不能因为不渲染而跳过。输出新文件，不原地重写。
- **输出**：`source` 保存原格式；`markdown/docx` 是结构化文本导出（标题/段落/列表/表格尽量保留），明确不保原复杂版式。

### 6.2 DOCX：直接修改 OPC 包

1. 安全打开 ZIP：限大小/条目数/压缩比，拒绝路径穿越/重复条目/外部实体；解析 `[Content_Types].xml` 与关系，拒绝宏启用 `docm` 的 VBA 保留；带密码 OLE 容器提示先解密后导入（M1 可拒绝）。
2. 解包到作业私有目录，枚举**全部文本载体**：`word/document.xml`、headers/footers、footnotes/endnotes、comments（先决是否接受修订/移除批注）、`w:t` 与空 `w:t`、超链接/字段显示串、文本框 VML/WordprocessingML、内容控件 `sdt`、法律黑框等。修订 `w:ins/w:del` 统一接受可见结果或显式报错；删除历史原词，不能把旧 `w:delText` 留下。
3. 对每个 `w:t` 建字符偏移；跨 run 命中拆成保留原 `rPr` 的分段，替换文本放一个主 run，保留段落/样式；break/tab/符号等非文本节点累计模型偏移。每个替换别名是一个整节点，避免大小写/Word 拼写分割。拒绝 XML 中畸形编码或未支持绘图文本时 fail-closed。
4. 清旁路：删除或重建 `comments*.xml`、`people.xml`、已接受修订痕迹；清除 `docProps/core.xml/app/custom` 中敏感值；清不需的 `customXml`、`customUI` 宏回调、ActiveX、嵌入 OLE、外链模板与远程关系、需要联网的字段；动态域转静态脱敏文字或移除；替代文本/图片名称/批注等逐项处理。嵌入图片交图像引擎重建后替换媒体并去旧 rel；嵌入工作簿递归到表格引擎，否则拒绝/剥离并记录。
5. 默认移除数字签名相关部件/关系（`_xmlsignatures`、包签名）并写未签名新包；任何签名失效作为已知正常结果，不尝试重签。重新压缩时用确定性 ZIP 参数，临时文件原子重命名输出。
6. 验证：重开为 ZIP，解码所有 XML、解压所有媒体、扫描全部原词 canary；无旧部件可达；用 LibreOffice/Word 兼容渲染器抽查；再执行还原合成。M1 覆盖正文/表格/页眉页脚/脚注等常见 story；文本框/复杂图形未支持则报错而非只处理正文。

### 6.3 XLSX/XLSM 与旧表格

- **XLSX/XLSM（直接 OOXML）**：解析 workbook 关系、sharedStrings、inlineStr、公式与 cached value、批注/线程批注、定义名称、自定义属性、外部链接、连接、透视/查询缓存、图表缓存/嵌入工作簿、OLE、绘图文字等。单元格脱敏同时改显示字符串与公式结果缓存；公式中若包含敏感字面量，需改为安全公式或静态 alias，并删除重建缓存，不能只改 sharedString 后让公式取回原文。重建 sharedStrings 去除未使用旧串（包括孤立项）；隐藏行/列/工作表、筛选、页眉页脚、合并区域都要遍历。默认剥离 VBA/ActiveX/外部数据连接及数字签名，输出 `.xlsx`（或说明原宏不保留）；若要保留复杂图表/条件格式，尽量保留安全的非文本部件但需逐项白名单验证。
- **XLS/XLSM/ET 等旧二进制/LO 路由**：M2 先用 LibreOffice 转安全中间 OOXML/CSV 或逐表导出，再走原生脱敏；最终可提供降级 `.xlsx`/`.csv` 或经 LO 回写，模板/公式完全对等不作为 M1 承诺。宏剥离是默认；中间文件全程密级处理，可取消并清理。
- **CSV**：保留列结构，默认对显示字段做文本脱敏；生成公式注入防护属于导出安全加分项（以 `'` 转义前导 `= + - @`）但会改数据时应策略可选并文档化。

### 6.4 PDF：真正的移除与重建

1. **数字文本页**：用 MuPDF 打开，检测加密；无口令可用则安全报错（不尝试破解）。按页遍历实际渲染文本块/字符与 OCR 层；为命中生成精确 quad/rect。使用支持真实 redaction 的引擎从内容流移除命中的文本/图形对象；仅给页面盖黑矩形、只删文本提取缓存、只加 annotation、只重写 `/Contents` 显示缓存都不合格。替换 alias 时在删除后以嵌入字体新绘或重开新文字流，并验证可提取/可渲染。
2. **非文本/扫描页**：不再信任旧 OCR 层；以目标 DPI 渲染新位图→按坐标真实覆写像素（印章/签名/人脸任意多边形或 bbox；若局部覆盖字体边缘不干净，可整字格/整块擦除）→编码新图→从新图重建全新 PDF 页；不复制旧图像/旧内容流/旧字体/旧 OCR。可对擦除后的新位图重 OCR 生成新文字层，旧文字永不保留。页面输出会趋近图像型 PDF，接受版式轻微变化和体积增加。
3. **清理对象图**：移除或重建全部注释/表单/签章域/数字签名/附件/嵌入文件/脚本与动作/远程资源；清除 XMP/Info 元数据、书签或目录含原文项、缩略图、可选内容层隐藏文本、未引用对象；用 QPDF/pikepdf 清理并重写，按需对输出重新加密（仅新随机口令，不复用旧句柄）。图像 XObject 递归按图像引擎重建；矢量文本以外的路径对象如果含原词转轮廓，不能 OCR 识别的情形视作不可检查像素并报人工复核。
4. **审计**：对输出重新打开检查页数/可渲染；提取所有文本页/OCR 新页/注释/附件/元数据与原词 canary 比对；遍历解压对象流/嵌入图做字节/视觉双重扫描，确认旧命中 stream 不在可达对象图。若 redaction 引擎不能保证彻底，自动降级整页栅格重建并显式记录保真度下降；无法检查则失败不发布。
5. 对签名字迹/签章：M1 先按人工标注框真实删除；模型自动检测 M2 作为候选，置信度低交人工。PDF 数字签名默认全部移除；视觉水印/底纹文字可用 OCR+人工遮罩，不假设通用去水印。

### 6.5 图片

- 解码到像素矩阵，先按 EXIF orientation 归一（重编码也不保留原始方向标签）；对 OCR/视觉命中直接写目标色块（可加安全内边距防抗锯齿漏边），透明通道下也写入不透明色，确保旧像素不会由 alpha 露出。多页 TIFF 逐帧；GIF/WebP 动画逐帧处理并重编码；GIF 调色板有限色时优先输出真彩 PNG 或明确颜色近似。默认不保留 EXIF/IPTC/XMP/注释/缩略图/旧 ICC 若其可能携带情报，仅保留显示所需最小色彩配置或统一 sRGB。输出新文件名，源像素只读；随后重新解码像素/OCR/视觉模型确认目标区域不再可识别原文。JPEG 有损压缩可能扩散边缘，擦除框留安全边距并质量足够高。

### 6.6 DXF/DWG 与 Office 兼容层

- **ASCII DXF（P2 优先）**：按成对 group code/value 状态机解析，不把文件当普通文本全局替换；定位 TEXT/MTEXT/ATTRIB/ATTDEF/标注/DIMENSION 文字/块内文本及 `ACAD_PROXY_ENTITY`/XRECORD 等风险段。只修改文本值对应实体，保持结构/非文本 group code 不变；别名按实体长度重写可能移动句柄/偏移，重解析校验；原值不在缩略图/预览缓存/注释中留存。外部参照（XREF）不跟随读取，但输出中可泄露路径名或链接，按策略禁用/剥离并报错；签名块按标注剥离；DWG/二进制 DXF 需用户提供 ODA File Converter 路径，放隔离目录转 ASCII DXF/PDF 后处理，不能静默上传或读取未授权参照。
- **PPT/PPTX、DOC/DOCX legacy、WPS/RTF**：M2 以 LibreOffice 无界面、独立 profile、禁用宏/外链、每作业临时目录转换；优先转 PDF 或 OOXML 后交原生引擎。PPT 可能转逐页 PDF/图片并重建为脱敏 PDF（接受不可编辑/版式变化），或重新打包 PPTX 若后续实现；默认剥离备注、隐藏页、嵌入对象/母版旧文字。无法保持目标格式时提供 `--allow-degrade-to pdf|docx|markdown`，默认拒绝隐式变化。

## 7. 安全、隐私与正确性保障

- **数据最小化与残留**：原文件只读打开，输出写入同卷暂存再原子发布；任务结束成功/失败/取消都清理私有临时目录；受 Windows 句柄/第三方库缓存影响，不做“已不可恢复擦除 SSD”的虚假承诺。界面提供项目加密删除（丢 DEK 即密文不可读）和原件快照开关；M1 默认不留明文原始副本，Vault 仅密文。
- **威胁模型**：防本地磁盘泄露（离线加密项目）、跨目录输出意外覆盖、格式旁路残留、日志/报表误分享、恶意文档（Zip 炸弹/XML 实体/超长路径/畸形 PDF）；同登录用户下运行的恶意软件、管理员、内存取证不在纯软件绝对防御范围，文档明确边界。离线禁用一切 CDN/遥测/更新，模型只从本地资源加载。
- **fail-closed 优先于覆盖率**：加密且无可用口令、宏/OLE 无法安全检查、未知字体映射导致坐标不保、扫描质量低无法 OCR 的页面、PDF 中有不可擦除的富媒体等，都返回明确 unsupported 与原因。自动检测漏检是概率风险，提供召回优先档、人工全页审阅、输出验证；不能宣传 100% 实体识别。
- **签名/版式**：默认移除或忽略数字签名，输出明确 `signed:false`；用户已接受版式可能轻微变化，但不得影响语义关键信息。原安全公式/图表若保真成本高，显式降级并在清单标注；关键结构化数据丢失比轻微重排严重。

## 8. API、CLI、MCP 与可观测性

- 内部 HTTP API 示意：`POST /projects`；`POST /projects/{id}/records`（初始化脱敏）；`GET /jobs/{id}/events`；`GET /records/{id}/hits`；`PATCH /hits/{hitId}`；`POST /rules:apply`；`POST /aliases/import|export`；`POST /exports`；`POST /restores`；`GET/DELETE /projects/{id}`。每个变更带幂等 key/IF revision；路径参数只在服务端映射 opaque id。
- CLI 分两层：`localmask-self-core` 离线守护/子命令，或最终冻结 `localmask`：`redact/restore/export/rules/settings/status/mcp`。stdout 最终 JSON、stderr 人读进度；退出码自定 `0/1/2/会锁/不支持/验证失败` 文档化，不保留商业授权分支。输出已存在默认拒绝，`--force-new-name` 生成新名不覆盖。`.lmproject.json` 仅 opaque ID/hash/模式等非敏感信息。
- MCP（M3 可选）：只暴露本地 stdio，工具参数/返回值按契约去除原词；`rules list` 默认无敏感内容，`includeSensitive` 必须由实际用户确认；状态只读；不允许工具自动读回还原输出。它不是安全控制本身，核心 Vault/审阅权限仍在本机应用。
- 诊断：本地滚动 JSONL 事件只留脱敏 ID/hash/错误码；导出诊断包前运行白名单/秘密扫描，不含任何工作底稿；每次导出存 `verifierReportId`，报告可展示失败原因与覆盖缺口。

## 9. 端到端自检与测试计划

### 9.1 合成语料（不使用真实个人资料）

生成约 200 个小样本覆盖每格式/边界，每个植入唯一 canary 如 `林澜测试甲-7Q9X`、`13800001234`、`CN-TEST-0001`、虚构印章图案/二维码/签名线稿。标注 JSON 记录每个 canary 的载体、span、是否应保留（白名单）。变体：多 run 姓名、页眉页脚、批注/修订、隐藏行列/共享串旧项、外链/嵌入对象、扫描/旋转/低质/多帧、重叠命中、白名单嵌套、空匹配/恶意正则、加密/损坏/超限 ZIP。

### 9.2 测试层次

1. **单元/属性测试**：Unicode NFC/全半角/繁简映射回原偏移、正则安全子集与回溯预算、通配符、校验位、重叠合并优先级、别名稳定/冲突/变体、AEAD 篡改/非ce复用检测、路径规范化。
2. **格式契约**：每适配器 `extract→plan→render→verify` 固定输出；对 DOCX 参数化每个 story；对 XLSX 含公式/缓存/批注/隐藏 sheet；PDF 数字文本/扫描/混合/注释；图片透明/动画/EXIF。失败输入必须得到明确错误而非静默成功。
3. **端到端脱敏 Oracle**：
   - 输入快照 hash 不变；独立输出路径；只读原件。
   - 输出无陈旧原词：重新提取所有可见/隐藏文本、元数据、批注/附件字段、解压 XML/对象流扫描；对渲染后的新版面和实际像素重新 OCR/视觉检查命中区域 no longer reads canary。对 alias 输出只出现代号不含原词；partial/full/blank 不含可逆映射。
   - 无原 payload 可达：旧 DOCX parts/sharedStrings/image blobs/PDF old streams 的 hash/canary 不在新包；像素擦除复核目标框均值/方差与原始差异，透明通道不泄原图；原文件本身未被覆盖。
   - 版式回归：渲染前后非遮罩区差异在阈值内，允许字体/重排差异列人工复核；数值/表格行列/关键结构字段不得丢失到错误值；无法渲染必须失败可定位。
4. **可逆性测试**：仅 `alias` 模式可 restore；固定/自动/变体代号、追加第二文档继承、重开项目、搬移原路径、结构降级警告；恢复出的文案关键串等值原输入，数字签名不要求有效。对 partial/full/blank 调用 restore 必须拒绝；映射篡改/换 DPAPI 用户拒绝。
5. **审阅/持久化**：修改/删除/新增命中影响最终导出；重启恢复未完成任务；崩溃后无半成品发布；并发追加/改规则 revision 冲突不丢数据；取消所有阶段后临时目录清理；导出不重读原件可用缓存版本。
6. **安全/离线**：禁网环境完成全流程；浏览器/子进程无外连，日志/诊断/API 响应扫描 no canary 泄漏（显式解锁工作底稿除外）；ZIP slip/XXE/超长/压缩炸弹/路径注入拒绝；本地端口不可被其它 Origin 调用；报表文件权限/schema 版本迁移回滚。
7. **性能/资源**：50 MB/200 MB/大表格/1000 页（合成重复页）/高分辨率图基准；记录峰值内存、耗时、取消响应；M1 无需 GPU，OCR/视觉 M2 基准后设置并行度/单文件限额；超限友好拒绝而非 OOM 崩溃。
8. **视觉模型单独验证（M2+）**：每模型留存版本、阈值、合成/授权数据测试集；按精确率/召回率/漏检风险出报告。默认高风险自动擦除为“候选”，未达阈值走人工；印章/签名/人脸/二维码不共享一个泛化检测阈值。

### 9.3 发布门禁

M1 只有同时通过：单元测试全绿；TXT/MD/DOCX/数字 PDF（以及声称支持的图片）安全 oracle 零泄漏；restore 仅 alias；离线 e2e；无 `app/` 外未知改动之外，才允许宣称 MVP 可用。后续每增加格式必须补语料和验证器，否则标 experimental 而非 include in supported matrix。

## 10. 迭代里程碑与拍板点

- **M1（首版 MVP，安全闭环）**：本地 Web + Python 内核；项目/加密 Vault；规则黑白名单与四模式；TXT/Markdown/CSV 简单路径；DOCX 常见 story 与嵌入图片基本路径；数字 PDF 真实 redaction/必要时整页重建；PNG/JPEG OCR（可选模型）与人工框遮罩。文本审阅、别名/命中视图、导出与 alias 还原（DOCX 文本/表格和纯文本）。无 LibreOffice/PPT/CAD/复杂 NER。核心先正确，再扩大覆盖。
- **M2（常用办公完整）**：扫描 PDF 重建与混合页；XLSX/XLSM 原生脱敏、旧表格 LibreOffice；PPT/PPTX、DOC/WPS/RTF 转换/降级；OCR+词典/NER 改进；版式审阅/矩阵定位；命中/别名 xlsx 导出、固定代号导入、加密项目快照；可选离线 ONNX 模型管理。
- **M3（接近原功能面）**：ASCII DXF、DWG 可选外部转换器；视觉印章/签名/人脸/条码检测、图形模板/相似搜索；CLI 全命令与 stdio MCP；旧/复杂 DOCX 结构恢复增强、留痕/水印导出、诊断包；按需用 Tauri 包壳和性能优化。不复刻商业授权/云更新。

**需要用户拍板（影响设计但不阻塞本轮）**

1. **PDF 取舍**：是否接受“数字文本页优先安全真删；个别难页自动降级为栅格重建（版式/可编辑性下降但脱敏更稳）”？建议接受。
2. **密钥体验**：仅 Windows 当前用户 DPAPI 自动解锁（省事、同账户可解），还是另加启动口令/加密导出？建议 M1 DPAPI，M2 可选口令备份。
3. **项目留存**：默认只加密保存映射/规则/审阅，原件按路径引用；还是保存加密原件快照以支持原件删除后重导出？建议 M2 提供可选快照，默认不复制原件。
4. **范围节奏**：是否以 M1（文本 Office/数字 PDF/图片基础）先验收，再接旧 Office、PPT、CAD、自动视觉和 CLI/MCP？以及是否愿意为离线 OCR/视觉模型增加包体，或将其做成用户可选本地模型包。