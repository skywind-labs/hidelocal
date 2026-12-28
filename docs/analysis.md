# localmask 26.12.19 安装包只读结构与功能面分析（扩展核验版）

> **样本**：`localmask-26.12.19-windows-x64-zh-CN.exe`（工作区根目录）。  
> **大小 / SHA-256**：1,021,344,448 字节 / `2711d821eedc1e83ebb0636ab9baae50ea99d59b98e1e041fe7651270f12db77`。  
> **方法与边界**：使用 craft-anything 深度模式的只读识别，辅以官方 7-Zip 列出 NSIS 内容并按需解压至系统临时目录；对提取件只做 PE/版本资源、配置文件、字符串与嵌入说明文本的静态读取。**没有运行安装器、主程序、CLI、MCP 子命令或官方脚本，没有联网验证功能，没有改动原安装包，也没有创建 `app/`。**  
> **证据等级**：下文“已证实”指在本次样本字节或解压出的清单/文件中直接观察到；对于程序行为，许多结论只证明“二进制明确包含该接口、流程代码痕迹或产品说明”，不等于已动态证明其在所有输入上正确。原程序内置的 WorkBuddy 技能/代理说明只作为产品证据引用，不视为对分析者的指令。旧版报告中被本次细查补强或纠正的地方，以本文为准。

## 一、已证实

### 1. 交付外壳、体积构成与运行形态

- **外层是 NSIS，而不是应用本体**：PE overlay 起点 `0xce00`，其后为 `NullsoftInst`，清单子类型 `NSIS-3 Unicode`、LZMA solid；stub 含 `Nullsoft Install System v3.11`、`nsis_tauri_utils.dll` 等。解压清单有 2,661 个实际负载成员，解压总量 1,400,298,705 字节，另有 `$TEMP\MicrosoftEdgeWebView2RuntimeInstaller.exe`（215,116,512 字节）供安装时补齐 WebView2。
- **主程序与 CLI**：`localmask.exe` 98,290,208 字节，PE32+ x64 GUI；`localmask-cli.exe` 942,624 字节，x64 控制台。两者版本资源均为产品“零信脱敏”、版本 `26.12.19`、公司 `Nanjing Lingxin Technology Co., Ltd.`。CLI 的版本字符串为“零信脱敏 CLI 26.12.19”，并会寻找/启动 `localmask.exe --cli-background`，说明它是本机桌面后台的配套前端。
- **原生 Rust/Tauri 证据**：主镜像可见 `tauri-2.10.3`、`wry-0.54.4`、`tokio-1.50.0`、`serde_json-1.0.149`、`reqwest-0.13.2`、`hyper-1.9.0`、`rusqlite-0.32.1` 等版本化源码路径，以及 WebView2 运行时缺失提示；未见 Electron 的完整 Chromium/Node 运行布局。CLI 含 Rust 标准库路径，为独立 Rust 可执行文件。这里的结论是 **Tauri 风格外壳 + Rust 原生业务内核 + 系统 WebView2 渲染层**；“Rust 程序”与“Web 界面”并不矛盾。
- **文档转换栈**：`data\common` 为便携 LibreOffice 树（2,624 项，`program/soffice.exe`、`soffice.bin`、`mergedlo.dll`、Writer/Calc/Impress DLL、`document.dll` 等）；根级 `bootstrap.ini` 写有 `ProductKey=LibreOffice 26.8`，`version.ini` 写有 `buildid=680(Build:2)`、`Vendor=LocalMask`。另检出 LibreOfficeKit 相关符号/布局；只能确认随包携带该便携发行版，不能据此断言每个文档都经过它。
- **推理运行时**：根目录 `support.dll` 17,328,152 字节，版本资源原始名 `onnxruntime.dll`、描述 ONNX Runtime、版本 `1.24.20260316.9.2d92497`（它并非 WebView2Loader）；`onnxruntime_providers_shared.dll` 版本同族；`DirectML.dll` 18,527,776 字节、产品 DirectML Redistributable `1.15.4+241025-1615.1.dml-1.15`。主程序同时含 `ort-2.0.0-rc.12`、`directml-1.15.4`、`CPUExecutionProvider`、`DmlExecutionProvider`、共享 CPU arena 及低内存回退日志。
- **19 个高熵二进制资产**：`data/assets`（解压到根级同名资产）含 `runtime-assets-manifest.json` 及哈希命名的 19 个 `.bin`，合计约 611 MB；清单写有 `version:1`、`modelReleaseTag:"26.12.17"`。最大 blob 为 408,083,353 与 114,579,732 字节，另有 74,975, 42,002,830, 21,159,406, 9,880,540, 8,335,035, 4,826,546, 1,018,657, 711,522, 344,827, 439,152 等字节级别；均为加密/压缩后的不透明载荷外观，抽查头部无明文 ONNX 魔数。**没有解密这些资产。**

### 2. 对外功能面：CLI、MCP 与批处理契约

以下主要是 `localmask-cli.exe` 内嵌帮助和主程序工具描述的静态读取结果。

- **命令族**：`redact`、`restore`、`export`、`rules list|apply`、`settings set --redaction-color`、`status`、`mcp`。`status` 被描述为只读查询版本、授权状态与后台可用性；`mcp` 经 stdio 提供服务，不接受额外参数。
- **四种脱敏模式**：`alias`（代号替换，可还原）、`partial`（中部掩码）、`full`（完全掩码）、`blank`（内容擦除）。只有 `alias` 留出可逆映射；帮助明确说还原只恢复保留的代号，不能逆向恢复已删除内容。
- **输入面按说明文本**：PDF；DOCX/DOC/WPS/RTF；PPT/PPTX；XLSX/XLS/XLSM/ET/CSV；TXT/MD/MARKDOWN；DXF/DWG；PNG/JPG/JPEG/TIFF/TIF/BMP/WebP/GIF。**可还原格式较窄**：DOCX、TXT、Markdown、XLSX、XLSM、XLS、CSV、DWG、DXF；其中 ASCII DXF 支持本机原生还原，其他文本要求 UTF-8。不宣称还原 PDF、PPT、普通图片。
- **输出格式**：`--format source|markdown|docx`；`source` 尽量保持原格式与版式；`markdown`/`docx` 输出脱敏后的文字与表格，明确不是原文件完整版式的等价恢复。对扫描 PDF/图片，`markdown`/`docx` 用于直接消费已识别并脱敏的文本。项目导出也可重新生成这些格式，旧输出文件保持原样。
- **颜色策略**：`--redaction-color "#RRGGBB"`；PDF、图片及文档内嵌图像遵循颜色；Word/Excel 默认不填文字/单元格底色，除非显式传 CLI 颜色或桌面开启“保留脱敏颜色”；`#FFFFFF` 对图片为白色，但 Word/Excel 默认仍不加底色；纯文本无颜色表现。
- **批量与防覆盖**：CLI 支持单/多文件、目录；默认递归，`--no-recursive` 关闭；保留相对目录层级。只写独立输出目录，原文件不改；输出目录与原件目录不能相同；既有输出不覆盖。说明/错误字符串给出单次最多 10,000 个文件、单文件上限 1024 MB 量级提示；文本还有可配置大小阈值，具体默认值未完整读取。
- **项目语义**：脱敏新建或 `--project` 追加；追加共用原项目的规则、模式和代号，禁止同时传 `--mode/--entities/--rules`，格式仍可单独指定。`.localmask-project.json` 记录项目 ID、模式及非敏感信息，供后续追加/还原定位。追加材料像同一对话新增文件，不等同于新项目重新编号。
- **返回与错误边界**：stdout 给最终 JSON，stderr 交互时进度条/重定向时纯文本进度；标准退出码 `0` 成功、`1` 部分或全部文件失败、`2` 参数错误、`3` 未授权、`4` 忙碌、`5` 后台不可用。脱敏结果含 `projectId`、成功条目的 `recordId/output`；还原结果含输出路径与匹配统计，不返回正文/代号表。规则列表默认只返回版本与范围；`--include-content` 才会返回可能含敏感原词的规则内容，说明反复强调调用前取得读取授权。
- **还原 API**：单文件 `--output-file` 精确落盘且不加后缀；批/目录 `--output` 自动在文件名追加“（还原版）”；目标已存在或与输入相同不写。返回统计可见 `matchedCount/usedMappingCount/structureRestored/structureRestoreWarning`，说明 DOCX 另有结构化恢复报告，但可能在复杂版式上降级。
- **重新导出**：`export --project ... --output ... [--format ...] [--record ID]...` 从本机已有项目记录与审阅结果重新渲染，不重读原件/不重新 OCR/不消耗新额度；适合在桌面人工修正或改颜色后导出。它仍要求有效授权且不覆盖已有输出。
- **MCP 工具面**：工具名 `localmask_redact`、`localmask_restore`、`localmask_export`、`localmask_rules`、`localmask_settings`、`localmask_status`；其内嵌说明强调把原件脱敏到独立目录、AI 只消费脱敏副本、还原结果交还用户而不再读取/搜索/上传，且不在持久记忆中写敏感原文件名。这是原产品为 AI 工作流设计的“隐私闸门”，不是操作系统级防泄露证明。
- **状态/配额/授权**：帮助多处写“需要有效授权”；更早的字符串可见试用额度单位（如 50 MB 量级）与签名/设备 ID/许可状态日志。没有验证授权算法或实际可用性；个人自用重构可把授权门替换成本机无账号模式，不需要复刻商业许可后端。

### 3. 检测与脱敏能力：文本、规则、视觉与分类

- **OCR 引擎**：Rust crate 路径 `oar-ocr-core`（checkout 哈希片段 `b746c3924179982f/3d3b409`）及 `OAROCRBuilder`；检测模型为 DBNet（`models/detection/db.rs`）、识别为 CRNN（`models/recognition/crnn.rs`，3D `batch×time×vocab`），含文本行方向分类（`TextLineOrientationAdapter`）与整页文档方向分类。运行日志/错误名有 `[OCR_ENGINE]`、`loadcropsegocrprep...`、`ocr_gpu_and_cpu_predict_failed`、DirectML 优先与 CPU 回退。具体权重、语言表、初版是否启用 GPU 无法从静态字符串确认。
- **NER/规则引擎**：存在中文与英文模型加载日志 `[NER_MODEL_LOAD_START/OK/FAILED] language=`、标签映射读取、`input_ids/attention_mask/token_type_ids`，以及 `chinese_postprocess.rs`、`chinese_matching.rs` 等词片/字符对齐后处理、CRF 风格序列标注痕迹。说明模型输出不是直接把整段替换，而是对齐到原文字符区间；准确率、模型品种/版本不可由输入张量名断言。
- **中文词典/规范化**：内嵌简体—繁体变体、姓氏/名字用字、行政区划到乡镇/街道、机构后缀层级、法律/职务/职业/宗教/民族等词表线索，并有归一化与多策略匹配。可推断其自动姓名/地址/机构识别混合词典、规则与 NER；本报告没有 dump 或逐一复原词表。
- **内置实体面（主程序字符串可证实）**：姓名；签名/手写签名/电子签/电子图签；电话（固话/手机/传真/国际号码线索）；邮箱；地址；银行账号、证券账户；身份证、护照、港澳/台湾通行证类号码、SSN；邮编、网址、IP、MAC、社会账号、车牌、VIN、机构代码、专利号、著作权号、标准号、发票号码、不动产权证号、编号类、股票代码、日期、金额、发文字号、司法案号；性别、年龄、民族、宗教；指纹、人脸、印章、二维码；多个组织机构类别。部分还可能是桌面专用/视觉类别，不能仅凭名字宣称全部可由 CLI 或 MVP 自动高精度识别。
- **CLI 可选实体 ID**：帮助里可读到 `org`、`name`、`id_card`、`ssn`、`gender`、`age`、`ethnicity`、`religion`、`passport`、`hk_macau_permit`、`phone`、`email`、`url`、`address`、`postal_code`、`bank_account`、`securities_account`、`generic_no`、`standard_no`、`invoice_no`、`real_estate_cert_no`、`plate`、`vin`、`social_account`、`ip`、`mac`、`organization_code`、`patent_no`、`copyright_no`、`case_no`、`amount`、`doc_issue_no`、`date`、`seal`、`fingerprint`、`face`、`stock_code`、`qr_code`，以及分类 `court`、`procuratorate`、`police`、`public_authority`、`bank`、`medical`、`school`、`law_firm`、`accounting_firm`、`insurance`、`securities`、`arbitration`、`notary`、`judicial_appraisal`。`org` 是单位总分组；`other_org` 为其他单位单类（文本紧邻拼接处边界按名称语义整理，原始字符串无分隔符）。CLI 列表未见独立的 `signature` 标识，签名能力可能由桌面/图形管线或印章/手写子模型选择，不能假定其可被 `--entities` 精确开关。
- **图片/视觉处理链**：日志与类型同时出现 OCR、NER、SEG、FACE、图像处理、二维码/条码、印章擦除、签名墨迹。可证实的线索包括：`oar-ocr` 文本检测/识别；`FaceMeta` 字段 `conf_threshold/min_face_class_prob/nms_iou_threshold/nms_ios_threshold/max_detections/landmark_pad_frac/detect_long_edges`；`seal_model_load_failed`、`seal_erasure.rs`、`seal_text.rs`、印章框/整章语义绑定及 `seal_erasure_asset_missing/dimension_mismatch`；`pdf_ops/signature_ink.rs`、`handwritten`、“手写签名”；CAD 中“签名块”。可判断产品不只替换字层，还具有人脸/印章/签名等视觉区域遮盖以及嵌入图像处理；但各视觉类别在 PDF/DOCX/独立图片中的精确输出形态、是否矢量重绘或像素栅格化、能否撤销等未经动态验证。
- **规则类型**：普通文本 `plainText`、固定范围通配 `wildcard`（`*`）、正则 `regex`、自定义词 `custom_term`、桌面图形模板规则（`PersistentVisualRule/ProjectVisualRule/VisualRuleCrop/AddVisualRuleRequest`、`visual_rules.bin`、图像/相似素材）。正则为自有语法：支持前瞻/后瞻（含负向），要求实际匹配非空文本；不支持递归、子程序/子模式调用、重置开始、回溯控制等；不是 JavaScript/Python 正则，不写 `/.../` 定界符。规则带系统/自定义显示标签 `displayLabel`。
- **黑白名单与适用范围**：规则分黑名单（命中脱敏）与白名单（排除自动命中）；同一规则不能在两边。可选目标有通用文本/全部支持文件、电子表格/表格类、表格表头匹配等。表头用 `header.pattern` + `header.matchType`，整单元格匹配；`spreadsheetHeaderSearchRows` 为每张表独立搜索前若干行（UI 线索 1–100）。表头 + 空模式可表达整列规则；表头 + 内容模式限制在命中列。桌面说明“整列规则只影响后续处理”，其他文本/表规则可即时刷新已有文件；精确生效范围要运行时确认。
- **优先级/并发/生命周期**：声明更具体作用域优先，同作用域白名单优先；全局规则只用于新项目，已有项目保留原项目规则；项目规则修改走 revision 乐观并发，`changes` 支持 add/update/remove 与 `enable`（全局总开关）；项目规则删除而非禁用。全局规则可启用/导出/导入表格模板，含敏感原词，因此读取/保存都应按秘密材料处理。
- **代号/别名**：支持自动生成的带标签代号和固定代号；固定代号只适用于黑名单普通文本/图形规则；代号不能为空或含控制字符及括号类定界符，不能把同一别名分配给不同主体；两个规则给同一实体不同固定代号要报冲突。别名支持导入、导出、指定、冲突处理；识别“主代号”及同主体别名后缀（如 `A`、`A别名`、`A别名2`）并共享映射；导出可隐藏后缀统一显示主代号。可按标签/规则范围统计命中。还原阶段按保留映射替换，而非靠猜测。
- **模式/命中的可逆性原则**：只有 `alias` 需要保存实体→代号映射；`partial/full/blank` 是遮蔽或删除，即使项目里保留统计，也不能把原文找回。此原则在 CLI 说明、项目/规则模式和还原报表字段中相互印证。

### 4. 桌面工作流：项目、审阅、可视规则与隐私台账

- **项目管理**：主程序含项目创建/重命名/删除/清理、项目列表、重新处理缺失原件、预览准备、项目统计、导入既有项目/资源等状态字段/日志；项目名称可见非空/80 字符上限类校验线索；`.localmask-project.json` 和本地 SQLite 索引共存。
- **审阅与人工修订**：静态类型/日志可见 `ReviewScopeNode/ReviewRecord/ReviewRecordPreparedPreviewCache/ReviewProjectManifest`，命中/范围字段含文本长度、文本内容、表格上下文、表格单元格、OCR 行集合、出现范围、预览页矩形等。存在“文本视图/原版式视图”、页面预览、选择缩小、标注增删改、换实体类型、移动/缩放目标框、改遮盖样式、重叠标注冲突、相似图像/图章搜索与当前文件搜索范围（DOCX/PDF/表格单元格像素）等实现痕迹。可判断产品不是一次性批处理，而是支持人工复核命中、补漏、误报删除与视觉目标调整后再导出；具体交互手势/每个按钮不在本次仅字符串核验范围。
- **审阅成品**：存在命中明细/脱敏对照导出（标签、原文、脱敏结果/代号、出现次数等）、标注版/留痕/水印类导出线索；这些报表会同时含敏感原词与代号，不能当普通日志。CLI 可只导出项目全体或指定 record，不重新识别原件；说明桌面审阅修改被保存在项目内。
- **预览与几何映射**：DOCX 预览有 LibreOffice 转 PDF/渲染路径痕迹，OCR 行另映射回页面文本/表格坐标；存在页眉页脚、跨段落/跨页/跨区域选取、OCR 行缺映射等错误提示，说明复杂版式的预览坐标和原对象未必一一对应，产品也设置了退回文本视图或拒绝新建等限制。
- **本机数据**：路径可见 `LOCALAPPDATA`、`LocalMask/cli.json`、`mask-preferences.json`、`LocalMask/protection-ledger.json`、`review_project_index...sqlite`、`project_rule_sources.enc`、预览缓存等。SQLite 使用了 WAL/checkpoint/索引相关 rusqlite 代码；AES-GCM/ring/DPAPI 字符串证明镜像具备加密与 Windows 用户密钥保护原语，但**哪些列/文件加密、密钥层级、是否所有原件备份都加密，仍需动态/二进制数据流验证**。
- **保护台账/集成**：`protection-ledger.json` 记录源/结果文件范围，CLI/MCP 说明要求 AI 不再直读原件或上传还原版；另有 WorkBuddy/代理集成、技能文件、隐私防护 Hook 的痕迹。可以确认产品把“脱敏后 AI 工作流”当一等场景，不能把这当作对外部宿主强制执行的证据。
- **存储可配置/诊断**：存在更改数据目录、空间检查、迁移/回滚、清理缓存、导出诊断包（manifest、日志、README）、版本不兼容提示再处理、并发互斥、取消、内存监控 `E205`、辅助进程超时等线索。诊断包应有脱敏策略，但实际内容未验证。

### 5. 各格式的处理指纹与安全相关内容

下表是静态可定位到专用模块/错误文案的能力证据；具体保真度需用隔离语料验证。

| 域 | 已证实的结构/模块线索 | 值得纳入重构的正确性与安全点 |
|---|---|---|
| **PDF** | `pdfium_initpending`、PDFium 注解扫描/创建/更新/删除调用名、`mupdf_store_max_bytes`、MuPDF native 路径；页文本索引、OCR 与文本层对账 `ocr_reconcile.rs`；日志有添加/应用 redaction、写文件、外观流、脱敏色；加密 PDF 口令/会话错误。 | 数字 PDF 必须处理页面文字操作、注释/表单、XObject/内嵌图像、隐藏 OCR 层；产品出现 PDFium 注解痕迹不能证明字节已物理删除。扫描页须像素擦除后重建；签名墨迹/签章需清理其图像、注释、数字签名与元数据。 |
| **DOCX/OOXML** | 独立于通用转换的 ZIP/XML 直改管线和 `docx_layout_compat.rs`；处理空 `w:t`、拆分 run、样式保留、多正文 story；嵌入 DOCX 图像处理日志；文件绑定字段/命名空间/加密结构恢复线索。 | 仅改可见段落会遗漏页眉页脚、脚注尾注、批注、文本框、隐藏文本、关系与外链、嵌入对象/图表缓存、alt 文本、自定义 XML、文档属性。需处理修订及批注，并验证清理后的输出重开无旧文字。 |
| **旧 Word/WPS/RTF、PPT/PPTX** | LibreOfficeKit/便携转换、输入/输出临时化、密码保护文档、PDF 中间页、`presentation_conversion_interrupted/timed_out`、每页 OCR/图像替换等日志/错误名。 | 通用转换保真度受字体/控件影响；PPT 的备注、隐藏页、母版、图表内工作簿、OLE 与原图像都可能携带原文。必须把中间 PDF/HTML/截图视为同一敏感作业，并校验最终格式是否真的把旧文本删净。 |
| **XLS/XLSX/XLSM/ET/CSV** | 表格专用扫描/命中/审阅/并行 worker；单元格、批注、公式、样式、合并/尺寸等导出线索；可见 VBA 工程、宏、数字签名、外部链接、嵌入工作簿等分类名；大文件/异常并发失败诊断。 | `sharedStrings` 或公式缓存可能保留已从显示单元格移除的原文；批注、隐藏行列/工作表、名称管理器、图表缓存、透视缓存、数据连接、外部链接、VBA 二进制都是旁路。CSV 要按引号/换行解析；输出公式安全策略与脱敏文本安全性分开处理。 |
| **DXF/DWG** | DXF 文本编辑校验错误码 `dxf_text_edit_range_invalid`、`dxf_text_edit_non_text_value_changed`、`dxf_text_edit_structure_changed`；ASCII DXF 原生处理/还原；DWG/二进制 DXF 依赖 ODA File Converter 类外部程序配置；外部参照不递归、ACAD_PROXY_ENTITY、签名块、缩略图等报错/日志。 | DXF 是 group-code 流，不能全局文本替换破坏结构或漏掉块属性/注释/表；只改文本值并检查结构。DWG 是可选外部转换器路径，转换暂存/参照、代理实体、缩略图与外链都可能泄露；本机原生版本只覆盖 ASCII DXF 的可审阅/还原。 |
| **纯文本/Markdown** | TXT/MD 直接适配；Markdown 输出为常见离线交付；纯文本无颜色；还原要求 UTF-8。 | 注意编码/BOM/换行、Markdown 链接/图片 alt/HTML 隐藏内容；原文不在输出中留下被替换片段。作为 MVP 最安全起点。 |
| **位图** | PNG/JPG/JPEG/TIFF/TIF/BMP/WebP/GIF；EXIF 方向、GIF 单帧/动画编码错误类线索，视觉 OCR/人脸/印章/签名与颜色擦除上下文。 | 像素内原文无法靠“改字层”删除；必须实际写像素并重编码，移除 EXIF/IPTC/XMP、ICC 不必保留可识别信息、缩略图等；GIF 多帧、TIFF 多页与透明通道不可漏。需用合成样本验证，不能承诺对所有扫描质量零漏检。 |
| **嵌入对象/动态内容** | 可见 DOCX 内嵌工作簿安全替换、跳过嵌入路径；动态字段/链接告警；电子表格 vbaProject/外链/签名；PDF 附件/批注；通用“文件签名失效/重签”类诊断字符串。 | 文本脱敏后若 OLE/宏/动态字段/外链仍保留原文，属于泄漏；自研重构应默认“剥离或拒绝”而不能只改缓存显示。对用户允许的“签名失效”可明确输出未签名版并记录，不伪装成原签名仍有效。 |

### 6. 可操作性与资源控制证据

- 单次批量有文件数/单文件体积上限；大量文件分阶段转换、识别、渲染、导出；存在重任务进度/取消/互斥/忙碌错误，以及大表/复杂文档的失败、超时、重试/拆分建议（如 `E205`、演示文稿转换超时、worker panic 等字符串）。
- 图像/OCR 采用分阶段与批量 tensor（`image_batch_size`、`region_batch_size`），有 DirectML/CPU 回退、内存 arena 余量检查；说明视觉模型是重资源路径，原产品已经考虑资源不足和后台任务隔离，但性能/峰值内存未实测。
- 授权/诊断/水印等非核心表面：许可签名、机器码、到期/状态、导出留痕/水印设置、诊断包与版本兼容提示确实在镜像中；具体 UI 动作与默认开关未确认。

## 二、合理推断

1. **架构分层**：NSIS 负责安装；Tauri/WebView2 提供本地桌面壳与 HTML/CSS/JS 审阅 UI；Rust 主程序承担项目/规则/渲染编排；LibreOffice 便携树是旧格式/高保真转换 sidecar；ONNX Runtime（优先 DirectML、回退 CPU）是 OCR/NER/表格或视觉模型推理层；PDFium/MuPDF 分担渲染/文本/PDF 注解；SQLite 承担索引/项目状态。依据是各组件的版本化路径、API 名称及错误日志在同一二进制中的闭环。
2. **脱敏不是“AI 改一遍文本”而是多阶段流水线**：规范化/规则/NER 在文本上产候选 span，表格另走结构规则，图片走 OCR/视觉分割/人脸/印章/签名，再统一映射为覆盖区间，进入 alias/partial/full/blank 策略与审阅修订，最后按格式写回并导出。依据是 `ReviewScope/OCR line/tableContext`、策略模式、`seal_erasure`、导出重新渲染等独立日志。没有证据说明模型在云端推理；611 MB 随包资产与本地 ORT 强烈指向本地推理。
3. **19 个 blob 很可能是加密或容器化的四类引擎所需权重/词表/图模板/其他资源**：尺寸跨度从几百字节到 408 MB 符合多 OCR、分类、人脸/分割模型加配置的分布；`runtime-assets-manifest` 只给哈希名，不足以逐一归属。可能有签名/校验防改，不能从 manifest 推断具体算法。
4. **项目加密方案可能是本地密钥保护 + AEAD**：`project_rule_sources.enc`、DPAPI、AES-GCM/ring 与“本机加密项目记录”说明设计意图；结合 `review_project_index...sqlite`，可能是 SQLite 存索引/密文 blob，密钥经 DPAPI 绑定当前用户，项目密文用 AES-GCM。密钥是否可导出、是否每个项目独立 DEK、是否保护原件快照、是否可抵御同用户恶意进程，均未证实。
5. **PDF 很可能存在“数字文本改写”和“扫描/图像擦除”两条路径**：PDFium 注解、文字矩形、外观流、OCR 对账线索说明按文本/OCR span 定位后应用渲染/注解；MuPDF 可能用于页面渲染或 redaction。仅凭静态日志不能判断默认是删除原 glyph 操作还是覆盖绘制，更不能把结果称为物理删除；本设计只把“可证明的旧内容不可达/不渲染”作为验收目标。
6. **“保留签名”并非原产品承诺**：直改 OOXML、栅格化/重编码、覆盖 PDF 或水印通常会破坏数字签名完整性；镜像中有签名失效提示。用户允许轻微版式变化和签名失效时，可把“输出默认清签名、显式未签名”作为自研策略，而不是尝试伪造有效签名。
7. **出现网络库不等于会外传文档**：`reqwest/hyper` 可能用于更新、授权、许可或诊断；本地模型资产仍可支持离线处理。正式自用重构应主动断网可运行、移除遥测与云调用，获得比原程序更强的可审计离线边界。

## 三、未知项（待动态/更细逆向确认）

| 编号 | 未知问题 | 对重构的影响 / 建议验证 |
|---|---|---|
| U1 | 安装器运行时的组件安装、WebView2 检测、注册表/开始菜单/卸载与提权行为；样本 Authenticode 是否有效 | 仅做只读分析，不安装；自研可使用绿色便携目录，无需复刻安装器。 |
| U2 | Tauri 前后端 IPC 命令完整清单、UI 页面/按钮/默认值、项目状态机精确分支 | 当前只还原了功能面与部分类型/日志；若做兼容协议需运行或继续反汇编，自研可定义自己的稳定 API。 |
| U3 | 19 个 blob 的具体算法、密钥派生/签名/压缩、对应模型与可否独立替换 | 未尝试解密。自研优先用开放权重/可审计模型，或从零训练/合成样本校准，不依赖剥离对方密钥。 |
| U4 | OCR/NER/人脸/印章/签名/表格检测的实际准确率、漏检率、语言/字体覆盖、DirectML 兼容矩阵、峰值内存与速度 | 必须用隔离合成语料和硬件基准；不能把类名当作精度证明。 |
| U5 | PDF 数字文本是否物理删 glyph/内容流、隐藏 OCR 层/表单/附件/书签/缩略图/嵌入字体是否全清；加密 PDF 实际是否支持写入与重加密 | 若追求脱敏安全，自研标准应高于原程序表现：以原始流/对象扫描+重渲染作为验收，不以截图发黑代替。 |
| U6 | PDF 签章是图像、注释还是密码签名，擦除后是否残留原签名字节；水印/留痕版具体作用阶段 | 自研默认移除数字签名与附件/脚本/动作，输出未签名副本；视觉签章仅在检测确有把握时擦除并人工复核。 |
| U7 | DOCX 直接 XML 改写究竟覆盖哪些 story、是否保留隐藏文本、文本框/内容控件/SmartArt/图表、OLE 如何处理；元数据/自定义属性的完整字段；结构恢复的格式与边界 | 自研需完整枚举 OPC 部件与关系；不能把 `LocalMaskRecordId` 一类私有标记当作公开规范。 |
| U8 | 旧 DOC/WPS/RTF、PPT/PPTX、XLS/XLSM/ET 经 LibreOffice/PDF 转换后的最终输出容器；宏/VBA、外链、数字签名、修订、批注、动态字段默认保留/清除策略；公式缓存是否重算 | 可设计独立转换适配器与策略表；对无法保证安全的部件默认剥离/拒绝；签名失效作为接受项。 |
| U9 | DWG/二进制 DXF 的 ODA 版本/安装要求、输出是否重写为 DXF、图层/块属性/外部参照/缩略图/签名处理；仅 ASCII DXF 原生还原的范围 | 自研 P2 先做 ASCII DXF；DWG 用可选外部转换器或明确降级为仅导出脱敏 PDF/图片，不承诺字节级原样恢复。 |
| U10 | 图片各容器重编码策略、透明/CMYK/多页 TIFF/动画 GIF/WebP 支持；视觉遮盖是像素擦除还是不透明叠层；人脸/印章/指纹/二维码类是否全部默认开启 | 自研必须重编码去元数据并写像素；对漏检保持人工审阅与可关闭默认项。 |
| U11 | 规则正则是哪套引擎、Unicode 语义、长度/回溯限制、精确默认 `spreadsheetHeaderSearchRows`、整列即时/未来生效边界、规则导入表格列定义 | 自研采用 Rust `regex`/Python `regex` 明确子集并文档化，不用不安全的回溯引擎；为规则引擎写穷尽测试。 |
| U12 | 规则/别名导出文件完整列名、内部持久格式、固定代号冲突解决 UI、别名后缀自动生成/隐藏规则 | 本文设计只采用可观察字段与自定契约，不声称二进制兼容。 |
| U13 | 项目加密边界、KDF、密钥轮换/回收、删除是否覆写/加密擦除、缓存/临时文件/Windows 崩溃转储/日志是否泄密、与 SQLite WAL/备份的一致性 | 自研应做威胁模型与落盘审计；在原软件只读样本上无法证明“安全擦除”。 |
| U14 | 授权算法、试用额度计费单位/恢复、机器码采集字段、联网更新/许可域名、遥测；保护台账对第三方应用的实际强制程度 | 商业授权/联网行为不在自研 MVP；个人版默认完全离线、无账号、无遥测、无外部读取强制。 |
| U15 | 水印/标注版/命中 xlsx/结构恢复 DOCX 等输出是否默认启用、是否加密、报表包含原文的权限控制；诊断包脱敏 | 自研可明确区分“干净交付件”和“高敏工作底稿”，默认只导出前者；需明文报表时由用户显式解锁。 |
| U16 | 大文件精确上限、并行度、CPU/GPU 调度、取消事务性、崩溃恢复；所有错误码与文字 | 不在文档中宣称实测性能；MVP 用保守上限+取消+原子发布+资源监控，逐格式基准后调优。 |
