# P0 端到端验收记录

验收对象：最终重新构建的 Vue 3 前端 + 本机 FastAPI 服务（`127.0.0.1:8792`，独立临时数据目录 `artifacts/ui-e2e-final-data7`）。全部数据为合成假数据；没有调用 craft-anything 或任何外网/云 API。

## 1. 结论

| 验收层 | 结果 | 说明 |
|---|---|---|
| 后端自动化 `python -m pytest -q` | **5 passed** | 规则正反例、DOCX/XLSX/PDF 全链路、会话边界、选择性取消 + 部分同名手动补标回归 |
| 真实 Chromium UI 闭环 | **通过** | 启动→建项目→改关键词→选文件→审阅→取消一处→手动框选→改代号→导出→真实下载→粘贴 AI 文本→还原 |
| 独立下载物验收 `scripts/verify_ui_artifacts.py` | **23 / 23 PASS** | 不导入应用引擎，直接分析真实下载的 OOXML、ZIP 结构、映射 JSON 与还原证据 |
| 离线资源观测 | **通过** | 最终页面加载资源 origin 仅 `http://127.0.0.1:8792` |

后端 Pytest 仅有两条第三方弃用提示：`fitz` 建议改用 `pymupdf` 导入名、`httpx` 与 Starlette TestClient 的弃用警告；未导致失败。真实浏览器工具为会话提供的 `ego-browser`，仅访问回环地址；其本机驱动/探索器与业务界面分离，业务 UI 自身没有外部请求。

## 2. 真实浏览器操作轨迹（最终运行）

最终项目 ID `prj_ffdc36d8dd8242f2bee5`，名称“UI验收-星河供应链”，导出 ID `exp_cc5571dffd674c8cbca5`，修订 `v6`。

1. **新建项目并保存词典**
   - 顶部“新建”→ 填项目名 →“创建并开始”。
   - “识别规则”添加 `星海计划,晨星科技` →“保存并重新识别”，等待“与当前生效词典一致”。
2. **导入**
   - 通过真实的 `<input type=file accept=".pdf,.docx,.xlsx">` 一次选中两份合成文件：
     - `员工入职与薪酬核对表_虚构.docx`（20,980 B）
     - `供应商结算清单_虚构.xlsx`（6,125 B）
   - 初始 `stats = {files:2, hits:35, accepted:35, rejected:0, manual:0}`；XLSX 17 命中、DOCX 18 命中；9 个实体（两个自定义关键词 + 2 手机号 + 2 邮箱 + 2 银行卡 + 1 身份证）。没有靠 API 代做导入，浏览器回执另存以供独立比对。
   - 工作台提示 XLSX 的隐藏工作表“隐藏核对表”也纳入处理。
3. **编辑实体代号**
   - 在命中卡片中把 `星海计划` 的替换代号从默认 `〈自定义关键词1〉` 改为 `〈项目A〉` 并确认；实体 `ent_0001.fixedAlias=true`，其它已采用出现处统一更新。
   - 其余自动实体保持默认：`晨星科技 → 〈自定义关键词2〉`、`13800138000 → 〈手机号1〉`、`13900139000 → 〈手机号2〉`、`lin.xiaolan@example.test → 〈邮箱1〉`、`zhou.mingyuan@example.test → 〈邮箱2〉`、`6222 0212 3456 7894 → 〈银行卡号1〉`、`4111 1111 1111 1111 → 〈银行卡号2〉`、`11010519491231002X → 〈身份证号1〉`。
4. **人工取消一个命中**
   - 取消 XLSX 可见表第一处 `13800138000`（单元格 D5），该勾选框 `aria-label` 从“取消脱敏…”变成“采用脱敏：手机号 13800138000”，`checked=false`；同一实体的其它两个取消标签勾选框仍为 `checked=true`。
   - `stats = {files:2, hits:35, accepted:34, rejected:1, manual:0}`，底部“当前 34 处已采用脱敏，对应 9 个代号实体”；手机号实体的 `hitCount=7, acceptedCount=6`。同实体其它位置继续脱敏，没有全局关闭手机号。
5. **手动补标**
   - 在 XLSX 可见表单元格 C5 选中文字“林晓岚”，填写代号 `〈联系人A〉` 并添加。
   - 新增 `hit_000036`：`label=manual, source=manual, manual=true, accepted=true, value=林晓岚, entityId=ent_0010, alias=〈联系人A〉`。
   - `stats = {files:2, hits:36, accepted:35, rejected:1, manual:1}`，底部“当前 35 处已采用脱敏，对应 10 个代号实体”。手动标记是**位置级**，只用于 C5；XLSX C7 及 DOCX 正文/表格里的同名“林晓岚”没有被选中补标，保持原文。
6. **导出并真实下载**
   - 点击“生成脱敏副本并创建导出”，进入“导出与还原”，UI 显示“最新导出已就绪”、修订 v6、10 个实体。
   - 导出回执警告（原文）：`供应商结算清单_虚构.xlsx：人工保留了 1 处命中未脱敏，副本中仍含对应原文。`；`…工作簿含隐藏工作表（隐藏核对表）：隐藏表文本同样参与识别并在导出时处理。`
   - 通过浏览器真实下载拦截取得三个文件到 `artifacts/e2e-final/downloads/`：XLSX 副本、DOCX 副本、`alias-map-exp_cc5571dffd674c8cbca5.json`。没有从私有输出目录伪造下载物。
   - 最终 UI 卡片准确说明映射“仅含代号、变体与 Vault 引用，不含原值明文”，并提示还原需本机 Vault 配合。此为验收中修正过的不准确文案，重建后重新跑完整 E2E。
7. **外部 AI 文本还原**
   - 将一段包含全部 10 个活动代号（其中关键词用新代号 `〈项目A〉`）、两个未知占位（`〈手机号99〉`、`〈自定义关键词1〉`）以及人工保留的原文 `13800138000` 的合成“外部 AI 返回”粘贴进框并点击“还原原始信息”。
   - UI 显示“原始信息已还原”“10 处代号已还原 / 10 个实体被使用”。实际还原文本等于独立按激活代号表把 alias 换回 original 的结果；AI 文本最后一行本来就有的原手机号没有被误替换，两个未知代号原样保留。

关键截图：

- [导入与初始审阅](artifacts/e2e-final/evidence/01-review-imported.png)
- [选择性取消一处手机号](artifacts/e2e-final/evidence/02-selective-reject.png)
- [手动补标与修改代号后](artifacts/e2e-final/evidence/03-manual-review.png)
- [导出副本与私有映射就绪](artifacts/e2e-final/evidence/04-export-ready.png)
- [还原结果（最终构建）](artifacts/e2e-final/evidence/05-restored.png)

## 3. 独立产物验收明细

命令：`python scripts/verify_ui_artifacts.py` → `INDEPENDENT_ACCEPTANCE_OK 23 checks`。验收器不调用 `offline_mask` 引擎/vault，只用 `python-docx`、`openpyxl`、`zipfile` 和 XML 关系读取文件；机器可读结果在 [`artifacts/e2e-final/verification.json`](artifacts/e2e-final/verification.json)。

### 3.1 原件与副本

| 文件 | 原件 | 脱敏副本 |
|---|---|---|
| DOCX | SHA-256 `116706fa…63bbb4ca`，验收后仍与验收前一致（未改写） | 20,980 B；`d33558f13c98050462d9fbc1b14d7654b10c7c3e72b97490d8027129323f6e89`，与导出回执一致，与原件不同 |
| XLSX | SHA-256 `4f88a9d8…82c94fc7`，验收后仍与验收前一致（未改写） | 6,125 B；`3e32da2843c646cb4af8370f033baf43bbbbd0786b516e8850cc3c682e0f2f3a`，与导出回执一致，与原件不同 |

- 两份 OOXML：`ZipFile.testzip()` 正常，主文档部件存在，关系文件各 2 个；无宏、OLE/嵌入对象、ActiveX、外部关系或锁文件。独立检查结果与导出后的包结构复检相互印证（仅针对此次两份合成样例）。

### 3.2 DOCX 内容（正文 12 个非空段落、1 个表格、1 节页眉/页脚）

- 以原始 DOCX 读取全文，独立把 9 个自动实体的原文替换为最终别名（排除未被选中的手动实体），与真实下载副本的正文、表格单元格、页眉、页脚、首页页眉/页脚逐项相等。
- 表格仍为合成假数据样式；敏感项 `联系电话` 的 `13800138000/13900139000`、邮箱、证件号均变成代号；未含自动规则的姓名未被擅自更改。
- 页眉 `〈项目A〉 · 内部演示（虚构）`；页脚 `仅供功能验证 · 虚构联系电话：〈手机号1〉`。人工补标只在 XLSX C5，所以 DOCX 正文“联系人：林晓岚（虚构）…”和表格首列姓名仍为“林晓岚”，DOCX 中没有 `〈联系人A〉`。这是本轮位置级人工补标的真实行为，不是漏替换自动规则命中。

### 3.3 XLSX 内容（2 表、59 个底层单元格全部比对）

| 工作表 | 状态/范围 | 结果 |
|---|---|---|
| 供应商结算清单 | visible，7 行 × 7 列 | 每个单元格等于独立按最终实体表加位置例外变换的结果 |
| 隐藏核对表 | hidden，5 行 × 2 列 | 保持隐藏；B3 `〈手机号1〉`、B4 `〈邮箱1〉`、B5 `〈自定义关键词2〉` 已替换 |

关键位置：

| 位置 | 原文（合成） | 下载副本实际值 | 解释 |
|---|---|---|---|
| D5 | `13800138000` | `13800138000` | 浏览器取消的唯一命中，保留并告警 |
| C5 | `林晓岚` | `〈联系人A〉` | 人工补标唯一位置 |
| C7 | `林晓岚` | `林晓岚` | 同名未被选中，未自动脱敏 |
| 其它手机号位置 | `13800138000` | `〈手机号1〉` | 同实体剩余 2 个 XLSX 位置仍脱敏（A2 等含原始号码信息的其它自动命中不在此列） |

- 两文件合并可见文本中，10 个活动代号出现次数为：`〈项目A〉` 4、`〈自定义关键词2〉` 4、`〈手机号1〉` 6、`〈邮箱1〉` 5、`〈银行卡号1〉` 3、`〈手机号2〉` 4、`〈邮箱2〉` 3、`〈银行卡号2〉` 2、`〈身份证号1〉` 3、`〈联系人A〉` 1，合计 **35**，等于导出回执中已采用脱敏处数。
- 原值残留精确为：`13800138000` 1 处（D5 取消）；`林晓岚` 3 处（XLSX C7 + DOCX 正文 + DOCX 表格，均未补标）；其余 8 个实体原文出现 0 次。保留项与用户审阅选择一致，没有把未处理的其它原值误当“全脱敏成功”。

### 3.4 私密映射 JSON

- 文件名 `alias-map-exp_cc5571dffd674c8cbca5.json`；下载 4,463 B（传输时压缩空白，语义等于服务器 `_private` 中 5,792 B 的私有映射）；SHA-256 `50b4dd03a7b1024ceaf682b3fd8a291c0df038ac86b69804ab13dd755519d1f7`。
- `schema=lm.alias-map/1`、`projectId` 匹配、`revision=6`、`hideAliasVariantsOnExport=true`、`conflicts=[]`。
- 10 个实体 ID、主代号和别名变体与导出时项目实体表一致；例如 `ent_0001.mainAlias=〈项目A〉`、`variants=[〈项目A〉]`、`fixedAlias=true`；手动实体 `ent_0010.mainAlias=〈联系人A〉`。
- 每个 `subjectKey` 是 `hmac-sha256:base64url:<43 字符>`；每个 `originalRef` 精确指向 `vault://project/prj_ffdc36d8dd8242f2bee5/entities/<entityId>`，10 个引用一一对应。
- JSON 原文不包含 10 个合成原值任何一项的明文；它不是明文备份。原值仍在本地运行期 Vault 中，还原时仅在内存中使用并输出到页面/还原框。

### 3.5 还原结果

- UI 显示的文本、API `restoreApi.text`、验收器独立 `alias → original` 计算结果三者完全相等（172 字符，10 处替换，10 个实体被使用，`exportId=exp_cc5571dffd674c8cbca5`）。
- 还原样例结果：

```text
项目星海计划由林晓岚负责，合作方为晨星科技。
联系方式：13800138000、13900139000；邮箱：lin.xiaolan@example.test、zhou.mingyuan@example.test。
结算账户：6222 0212 3456 7894、4111 1111 1111 1111；证件号码：11010519491231002X。
未匹配代号应保留：〈手机号99〉、〈自定义关键词1〉。
外部回复复述了人工保留的原文：13800138000。
```

- `〈项目A〉` 被换成新原值；两个未知占位不变（`〈自定义关键词1〉` 是关键词改名之前的旧代号，不属于激活别名）；末尾本来就含原手机号，不含代号，所以原样输出。

## 4. 自动化测试与修复记录

`tests/test_p0_e2e.py` 5 项通过，包含：

1. `test_builtin_rules_and_custom_keywords_with_checksum_negatives`：规则正例与校验反例（手机号、身份证、邮箱、银行卡、关键词特殊字符）。
2. `test_docx_xlsx_pdf_full_workflow`：DOCX / XLSX / PDF 全流程——导入、去重、隐藏表/元数据等提示、取消与手动补标、代号编辑、导出、映射下载及还原。
3. `test_selective_rejection_and_integrity_guard_on_repeated_pdf_value`：PDF 重复值的定向取消与导出完整性校验。
4. `test_restore_requires_an_export_and_session_is_required`：没有导出记录时还原返回错误，匿名会话被拒绝。
5. `test_manual_mark_partial_repeated_value_and_selective_reject_export`：当人工只补标一个同名文本，或取消同一手机号的其中一处时，导出复检仍能区分“用户明确保留”与“错误漏替换”，不误报，也不放过真正应清除的值。

验收中发现并修正的问题：

- 导出 XLSX 时，旧校验把“人工只标记了一个同名位置、另一位置按用户选择保留”的共享值误判为泄漏。修复为逐单元精确校验 + 保留值计数校验，真正应完全清除的原值仍做整包零残留扫描；同时加入上述回归测试。修复后现有 5 项后端测试全部通过，再重建并重跑真实浏览器完整链路。
- 导出与还原界面原先称映射“包含原值”，与设计 §5.3 的 Vault 引用格式不符。已改为“仅含代号、变体与 Vault 引用，不含原值明文”，并以最终构建重新验收、重拍截图。

## 5. 剩余问题（交付时必须知道）

1. **重启不保留项目状态**：P0 的 `store`、Vault、命中修订在内存。下载的副本/映射保存在本机磁盘，但关闭进程后新实例是空列表；下载的映射仅引用原 Vault，不能脱离本机运行期 Vault 单独还原。SQLite WAL、AES-256-GCM DEK、DPAPI/口令 KEK、重启恢复与事务崩溃恢复是设计蓝图后续阶段，本轮没有声称做完；这是当前 P0 原型的首要限制。
2. 手工补标是位置级（见验收 C5 vs C7/DOCX）；同原文不同人按设计暂合并同实体，本轮没有拆分实体功能。若希望自动识别未标注的人名，需要后续 NER 或先把关键词/规则纳入项目；可在审阅中逐个补标。
3. 规则只覆盖本轮要求的内置类别 + 关键词，不是通用 DLP；没有 OCR、云模型、恶意文件沙箱或通用版式保真。含图片、宏、嵌入件等按引擎提示移除/拒绝。（P0 阶段 PDF 仅自动测试数字文本样例；P1 已补真实浏览器交互和下载物验证，见下。）
4. Pytest 的第三方弃用警告见上；不影响本轮结果，后续可升级为 `pymupdf` 导入名并更新 httpx 测试客户端依赖。

# P1 增量验收记录（在 P0 代码上迭代）

验收日期：2026-12-23。未重写 P0 模块；仅修改 PDF 导出引擎、还原界面/前端辅助模块及测试文档。

## 6. 自动化自检

- `python -m pytest -q`：**7 passed**。保留全部 P0 回归，新增 `tests/test_p1_enhancements.py` 两项：
  1. PDF 选中某一关键词取消、给手机号/关键词改别名，导出后用 PyMuPDF 提取正文确认被采用的原值均不存在、取消的原值仍保留一次、7 个（含手工修改的）可提取代号存在；检查导出内容流相对原件已变、注释/绘制图元为空、元数据/XMP 清空；EOF 后拼入旧原文的负控文件会被 `PdfEngine.verify` 以底层流残留拒绝。
  2. 用现有 DOCX 引擎生成含前 4 个代号的 **364,277 字符**外部回复（>20 万），调用本机还原接口，断言全文与独立替换逐字符一致，`replaced`、`usedAliases` 与导出 ID 正确；并检查未匹配代号保留。
- 既有 `scripts/verify_ui_artifacts.py` 的 P0 独立产物验收保持 **23/23 PASS**。

## 7. 真实浏览器验收（P1 最终构建）

服务为本机 `127.0.0.1:8793`，独立临时数据目录 `artifacts/e2e-p1-data`，项目名“P1验收-星海计划-物理PDF与批量还原（虚构）”。一次运行走通规则保存、PDF 导入、审阅、导出、实际下载、大段粘贴直接还原、粘贴加入批量队列、5 份本地文本导入（含粘贴共 6 项）、批量还原、逐项预览及 4 份 TXT 实际下载。

### 7.1 PDF 物理级脱敏

- 真实浏览器通过文件选择器导入 `fixtures/星海计划_物理脱敏源_虚构.pdf`（3,208 B），自动识别 7 处/7 实体；保存自定义词典后导出 v2 并真实下载 `downloads/redacted.pdf`（1,487 B，SHA-256 `730ef6dd4942545cef18324a485e3b8dfee003daa9dbda45a20fe739a9815313`）。
- 独立使用 PyMuPDF 读取真实 UI 下载物（未调用应用引擎）：
  - 源 PDF 负控：`13800138000`、`13900139000`、`lin.xiaolan@example.test`、`11010519491231002X`、`6222021234567894`、`星海计划` 在源文件可检索文本中均存在。
  - 下载副本 `page.get_text("text")` 可提取到全部 7 个中文代号与说明文字；上述原值逐项直接查找、去空白查找均不存在。`晨星科技` 因未反选，正常替换成 `〈自定义关键词2〉`；选择性取消保留的用例由自动化自检覆盖。
  - 元数据 `title/author/subject/keywords/creator/producer` 全为空字符串，XMP 为空；`page.annots()` 与 `page.get_drawings()` 均为空（不依赖覆盖矩形）；与源 PDF 的页面内容流字节不同。
  - 对原始 PDF 字节、每个 xref 解压内容流检查 UTF-8 与 UTF-16BE 编码原值，全部无残留。原件测试样本未被改写。
- 截图：[审阅真实 PDF](artifacts/e2e-p1/evidence-01-review-pdf.png)、[生成并下载](artifacts/e2e-p1/evidence-02-exported.png)。
- 备注：曾用浏览器自动化一次性插入 27 万字符时工具报告 `PageUnresponsiveError`，随后观察到页面已完成输入并成功还原；改用较小的输入事件/普通粘贴体验会更顺滑，这是自动化注入特性，不是导出或还原错误。另一次检查系统剪贴板读权限触发了浏览器权限提示，未将该提示计为功能失败；文本复制按钮与下载按钮实现独立，实际下载已验收。

### 7.2 批量代号还原

- 选中的导出映射含 7 个有效代号；真实浏览器粘贴框插入 **272,627 字符**合成外部返回（2,350 块，每块包含全部 7 个代号及未知占位），直接还原输出 **364,277 字符**，显示“已还原 16450 处代号 / 7 个实体”；正文与按当前导出映射独立计算的预期逐字符一致，所有有效代号清除，2,350 个未知占位均保留。
- 点击“把当前粘贴加入队列”后主输入归零、旧直接结果清除，队列出现 1 项“粘贴文本 1 / 272,627 字符”。再通过真实文件输入一次选入 4 份本地文本：
  - `valid_long_reply.txt`：UTF-8 文件，在浏览器中保留 Windows CRLF，UI 计 274,978 个 UTF-16 代码单元；还原后预览为 364,277 字符（textarea 按 HTML 规范报告 LF）。
  - `valid_short_note.md`：7 个有效代号 + 未知占位；还原 7 处/7 实体。
  - `gb18030_legacy_note.txt`：GB18030 解码正确，3 个有效代号 + 未知占位；还原 3 处/3 实体。
  - `empty_note.txt`（0 字节）与 `binary_note.txt`（23 字节，含 NUL/非文本）：按项显示“未完成”及具体原因，未使其它项失败。
- 点击“批量还原 4 项”：4 项成功、2 项未完成；主文本区保持空，不再保留旧的直接还原结果；4 个“查看结果”预览分别与预期精确一致，未知占位/未登记文字保留。逐项真实下载 TXT 并以 Node 独立按相同公开规则替换后逐字符比较（对源文件保持 CRLF、粘贴文本保持 LF）：

| 批量项 | 实际下载 | 字节 | 与独立预期 |
|---|---|---:|---|
| 粘贴文本 1 | `粘贴文本-1.restored.txt` | 688,629 | 一致 |
| valid_long_reply.txt | `valid_long_reply.restored.txt` | 690,980 | 一致 |
| valid_short_note.md | `valid_short_note.restored.txt` | 281 | 一致 |
| gb18030_legacy_note.txt | `gb18030_legacy_note.restored.txt` | 140 | 一致 |

- 真实浏览器观测到的已加载资源仅 `http://127.0.0.1:8793/`，批量报告 `unexpectedNetworkResources=[]`。截图：[粘贴入队与导入](artifacts/e2e-p1/evidence-05-batch-queued.png)、[批量成功及空/坏项提示](artifacts/e2e-p1/evidence-06-batch-done.png)、[GB18030 项预览](artifacts/e2e-p1/evidence-07-batch-preview.png)、[大段直接还原](artifacts/e2e-p1/evidence-04-large-paste-restored.png)。
- 机器可读记录：`artifacts/e2e-p1/evidence/browser-batch-report.json`；真实下载物在 `artifacts/e2e-p1/downloads/`（含 `redacted.pdf`、`mapping.json`、`batch/`）。

## 8. P1 后续边界与可选优化

- 扫描图像、图片内文字、转曲/手写文字不会被 OCR 或物理移除；加密 PDF 继续拒绝，PDF 重建代号使用替代中文字体，不承诺任意复杂 PDF 的像素级版式一致。
- 批量输入当前是本地 UTF-8/UTF-16 BOM/GB18030 纯文本读取，并非任意二进制附件；单批 50 项、单篇 2000 万字符、单文件 60 MB 均在浏览器内存处理，超大文件可拆批。
- 项目/Vault 仍是 P0 的进程内存储，重启后映射 JSON 不能脱离运行期 Vault 独立还原；跨重启加密持久化仍是后续阶段。
- 可将 60 MB 级文本导入改为 Web Worker + 流式解码；增加批量压缩包导出、Excel/CSV 对照表、重复批量任务复用同一导出映射等能力。

---

# 阶段扩展复核附录（2026-12-24，优先于上文早期阶段状态）

> 上文 P0/P1 记录保留作历史证据。其中“仅在内存”“不做 OCR”“未支持 PPT”等描述已不代表当前代码；当前以本附录和 README 为准。

## 9. 本轮真实执行结果

| 检查 | 结果 |
|---|---|
| 后端全量 pytest（`OFFLINE_MASK_TEST_OFFICE=1`） | **16 passed**，无跳过；含原 P0/P1 回归、加密重启恢复、M1 规则/模式/撤销恢复语义（如测试覆盖）、DOC/RTF/XLS/PPT/PPTX 本机 Office 适配、审计/CLI |
| 前端 | `npm run build` 通过（tsc -b + Vite，40 modules）；产物自包含 |
| 本机启动器冒烟 | `launcher.py --port 8795 --no-open` 独立新数据目录：GET `/api/health` = ok，`redactionModes=alias,partial,full,blank`，`AES-256-GCM`；成功从本机回环读取首页与最新 JS bundle，bundle 含新增格式选择标记；退出后清理自启进程 |
| RTF 本地转换 | 实际 Word COM 打开合成 RTF → DOCX；导出 DOCX 独立读取，手机号和邮箱原值不再出现，别名保留，源文件 SHA-256 未变 |
| PPT / PPTX 降级适配 | 分别由本机 PowerPoint 生成虚构 `.ppt`/`.pptx` 夹具；经应用 API 导入、规则命中、导出。输出为脱敏 PDF，PyMuPDF 提取文本不含 4 个原值，含中文代号和保留文本；源文件哈希未变并明确警告“并非可再编辑的 PPT/PPTX” |

最近一次执行命令：

```powershell
$env:OFFLINE_MASK_TEST_OFFICE='1'
& 'D:\SoftwareInstall\anaconda202506\python.exe' -X utf8 -m pytest -q --disable-warnings
# 输出：................ [100%]
```

## 10. 尚未交付的增强项 / 已知边界

- 仍未实现通用本地中文姓名/地址/机构 NER；姓名等未入关键词或未手动补标时不会凭空识别。当前自动识别仍是确定性正则、校验、关键词/扩展规则和白名单。
- 图片/图表/嵌入对象等非文本载体尚未逐类 OCR 或视觉候选；DOCX/XLSX/PDF 按警告清理或重建，不应宣称全载体无损脱敏。
- OCR 针对无文本层的扫描页面，已用合成扫描件测到真正替换位图像素；手写、旋转、遮挡、复杂表格/版式、文字转曲/矢量路径、漏识别等仍需人工检查，OCR 依赖超限时会阻断而非静默假装完成。
- PPT/PPTX 为本地 PowerPoint 导出 PDF 后的降级链路，不保留可编辑幻灯片、动画、切换、备注/批注；PDF 文件不能经文件级还原入口恢复成原 PPT/PPTX。旧格式依赖本机桌面 Office 与 COM 可用性。
- 没有通用后台任务中心/长任务取消/暂停/恢复、可视化任意版式预览或跨机器同步；当前提供的是请求级大小/条数/超时/文件数/页数等防护和本地单机使用模型。若下一阶段要求大文件多人并发或可取消长任务，需要独立任务队列与进度协议。
- 本轮重建前端后仅做了构建与回环静态资源烟雾，最新界面未重复执行完整的真实 Chromium 逐按钮下载验收（历史 P0/P1 浏览器证据仍见 `artifacts/e2e-final`、`artifacts/e2e-p1`）。

# 图片物理脱敏增量自检（2026-12-24，在既有 P0/P1/M1 模块上增量）

## 11. 本轮可复现证据

- 新增 `engines/image.py`（PNG/JPG/JPEG/BMP/TIF/TIFF/WebP/GIF），通过本地 RapidOCR 定位，再用 Pillow 直接填充命中像素并重绘代号，最后重新编码为白底 RGB；不传递原 EXIF/IPTC/XMP/ICC 或原压缩块。多帧 GIF/WebP/TIFF 逐帧处理并保留时长。
- 实测修正在合成图上发现的边界：OCR 检测框比字形小导致银行卡号边缘红字仍可见。改为按检测框行高扩展安全边距后再全部擦除、最后统一重绘代号；以**原红字像素 ROI 计数**验证导出图为零，而不是只比对文本。
- `tests/test_image_ocr.py` 新增 4 项：PNG 像素/元数据/二次 OCR、未擦除图拒绝与区间/像素/帧数限额、JPEG EXIF/ TIFF 基线标签/两帧 GIF 时序与逐帧脱敏、图片经 HTTP 本机接口导入导出全链路。
- 自检命令：`$env:PYTHONPATH='src'; python -X utf8 -m pytest tests/test_image_ocr.py -q` → 4 项通过；全量 `pytest -q` → `20 passed, 4 skipped`。前端 `npm run typecheck && npm run build` 成功（静态包已更新）。
- 额外实测 7 种位图格式（jpg/jpeg/bmp/tif/tiff/webp/gif）及动画 GIF：导出帧数/尺寸/逐帧时长保留，重新 OCR 不含各帧手机号原文；JPEG EXIF 被剥离，TIFF `getexif()` 仅剩布局所需的基线技术标签（不再含 ImageDescription 等隐私字段）。这些是本机合成测试，不代表对手写/复杂背景/遮挡/低清晰度图片的通用保证。

## 12. 更新后的剩余边界

- 常见位图已有本地 OCR 物理擦除与元数据清理；PDF 页面内嵌图片、DOCX/XLSX 图片与图表缓存尚不逐一解码脱敏，按对应适配器策略清理或警告。
- 仍未实现通用本地中文姓名/地址/机构 NER、可视化任意版式预览、独立可取消任务队列/进度中心、保持可编辑的 PPT/PPTX 输出。

# 可选标签弱识别增量自检（2026-12-24）

- 新增 `detectors/label_ner.py`，仅在项目启用 `rules.extended` 时运行。只接受显式 `标签：值`：姓名（联系人/负责人/法定代表人等）、机构（合作单位/开户行/公司等）、地址（地址/住址/通讯地址等）；不依赖网络、不加载第三方模型。P0 默认 `extended=false` 时没有额外命中。
- 保守边界：至少两个汉字、边界标点/空白、占位词与自由句谓词拦截、泛化地址词（如“见附件”）拦截；白名单优先，仍可由用户在审阅台取消。该能力是明确标注的弱识别，不等同于通用统计 NER。
- 新增 `tests/test_label_ner.py` 两项：纯检测器字段/边界/白名单/P0 不漂移；HTTP 导入→启用扩展→候选→人工取消某弱候选→导出→映射不含明文→下载脱敏文本→按导出代号还原。全量回归：**22 passed, 4 skipped**（Office 集成组默认未启用）。前端已重新类型检查并构建（`index-D6YLEyTY.js` / `index-DakRoqKw.css`）。
- 批量还原增加协作取消：运行期间显示进度并提供“取消批量还原”。取消会递增前端运行代次、丢弃在途响应、把 `restoring` 条目恢复为 `pending` 且保留已完成结果；仅取消前端队列循环，不声称中止已到达本机的单个 HTTP 还原请求。该交互通过类型检查与构建，尚未补浏览器自动化点击测试或独立的通用后台任务队列。

# 本机后台导出任务与协作取消（2026-12-24）

- 新增 `src/offline_mask/web/tasks.py: TaskRegistry`，只登记本进程内的导出任务（最多保留100条终态记录），状态为 `queued / running / cancelling / succeeded / failed / cancelled`，提供进度、错误和导出结果；后台线程异常不把原始本机路径/正文回显给界面。
- 新 API：`POST /api/tasks/exports`（202）、`GET /api/tasks/{task_id}`、`POST /api/tasks/{task_id}/cancel`；沿用会话 Cookie、Host/Origin 校验。`vault/store.py: VaultStore.export` 与 `vault/export.py: export_project` 新增可选 `progress/cancel` 参数，原同步导出保持兼容。
- 取消在准备阶段、每个文件渲染前、每个文件完成验证后、写映射及发布前检查。新增 `domain/task_control.py` 的线程局部 `cancellation_scope/checkpoint`，由 `VaultStore.export` 为导出线程安装取消探针；PDF、图片、DOCX、XLSX 引擎在页面、帧、OCR 行、段落、单元格等安全点检查并抛出 `TASK_CANCELLED`。取消后清理 staging，不发布半成品、不改动项目最后导出记录。它不会抢占正在执行的单次 OCR / XML 解析调用；任务由仓库全局锁串行执行，未实现暂停/恢复、持久任务队列或进程崩溃后的任务恢复。
- 前端 `ui/src/api.ts` 与 `ui/src/App.tsx` 改用本机后台导出并轮询进度；`ui/src/components/HandoffWorkspace.tsx` 显示当前文件/总数、进度条、阶段提示及“取消导出”。前端取消仅在本机，不增加外网依赖。
- 新增 `tests/test_task_registry.py` 三项：用可控阻塞的测试文本引擎验证真实后台线程进入 `running` → `cancelling` → `cancelled`，导出目录为空（无 staging/半成品）；随后完成一次成功导出并验证终态不可逆、会话鉴权与未知任务 404；通过真实 `ImageEngine.render` 的取消探针验证在帧渲染期间命中 `TASK_CANCELLED`、未生成目标文件且作用域退出后不泄漏信号。全量回归 **25 passed, 4 skipped**（跳过项为桌面 Office 集成组默认未启用）。前端已更新取消提示并重新生产构建：`ui/dist/assets/index-CVb1xRGu.js` / `ui/dist/assets/index-BM9SEbUR.css`（`npm run build` 成功）。该前端取消提示与更细粒度安全点为自动化测试与生产构建验证，未新增真实浏览器截图；未改动既有 P0 导出结果格式。

## 第 5 轮增量：混合版式 PDF 内嵌图片本地 OCR 物理脱敏（2026-12-24）

- 原有“纯扫描页整页 OCR”保持；增量针对**带原生文本层的页面内被忽略的位图截图**。`engines/pdf.py` 在提取时为每个图片 XObject 生成本地 OCR 文本单元 `img-x{xref}`（`pdf_embedded_image_text`）；同一 XObject 在单页/跨页复用只生成一个单元，避免重复命中与跨页选择不一致。OCR 文字已包含在原生文本层中时跳过图片单元，兼容 OCR 扫描件的隐藏文字层，避免重复计数。
- 安全上限：最多对 120 个唯一图片对象运行 OCR，单图不超过 4000 万像素；解码/OCR 失败、超限会在提取警告中提示。RapidOCR 延迟加载并沿用全局互斥锁，全程本机处理。
- 导出时 `PdfEngine.render` 先读取被选中的 `img-x*` 单元，通过 `_load_embedded_image` 解码原图像素；`PdfEngine._redact_ocr_bitmap` 以 OCR 坐标把命中文字像素覆盖为纯白（外扩 1px），并用本地 MuPDF 内置 CJK 字体把代号真实烧录到新位图；PNG 通过 `Page.replace_image(xref, stream=...)` 替换对象定义，保留页面显示位置/尺寸。MuPDF `garbage=4` 清理未被引用的旧图像流；原件不改写。未选中的同一图片内其他敏感文字仍保留（负控）。
- 验证增强：`PdfEngine.verify` 除文本层、扫描页 OCR、底层解压流残留检查外，新增对原生页导出后实际图片对象的 OCR 复检，发现原始敏感字符串仍在位图可读文本中即失败；对人工显式保留（`allowed_originals` 非零）的值不做整图零残留误判。
- 新增 `tests/test_pdf_embedded_ocr.py` 两项：
  1. 合成 900×220 位图（中文标签 + 假手机号 `13900139000` + 假邮箱 `zhou.mingyuan@example.test`）嵌进带英文原生文本层的 PDF；断言提取出图片单元与原生单元、仅替换选中手机号。导出 PDF 用 PyMuPDF 取回实际位图，再用 RapidOCR 复检：原手机号消失、代号可识别、未选中的邮箱仍可见；页面原生文字及其文本层仍可提取（另一处未选中的原生手机号保持）。对未脱敏原件运行 `verify` 必须因“内嵌图片像素校验未通过”失败（负控）。
  2. 同一图片 XObject 放在两页带文本层页面：仅 1 个嵌入图片命中单元；导出后两页共享同一新图像对象，且两页位图 OCR 均不含原手机号，仍保留邮箱负控。
- 全量回归：**27 passed, 4 skipped**（Office 桌面集成组默认未启用）；本次未改前端，无需重建静态包。
- 保留边界：本增量不等于所有 PDF 图文版式视觉理解。图片数量/像素上限之外的图片不处理；旋转、裁切、半透明滤镜叠加、矢量路径/图表文字、印章或极低清图片不保证 OCR 检出；同一 XObject 多页共用时按一个单元审查；仅处理 RapidOCR 已识别置信度≥0.35 的文字。扫描件整页与嵌入图片的代号烧录外观依赖本机字体与 OCR 框，复杂字体下可能与原文宽度不同。
- 验证边界：本轮对前端新增进度/取消控件做了 TypeScript 类型检查、Vite 构建及后端任务 API 并发行为测试，未新增真实浏览器点击取消的截图证据；真实桌面 Office 转换组仍按原方式默认跳过，需设置集成环境后单独验收。

## 第 6 轮增量：内嵌图片 OCR 命中走通完整应用闭环（2026-12-24）

- 本轮不改生产代码，不重写已验证模块；为混合版式 PDF 的内嵌图片 OCR 命中补充独立的端到端生命周期验证。在 `tests/test_pdf_embedded_ocr.py` 新增第三项：合成带“应收对账截图”的混合版式虚构 PDF，截图内为假手机号 `13900139000` 与假邮箱 `zhou.mingyuan@example.test`，页面原生文本层另含假手机号 `13800138000`。
- 使用临时数据目录启动真实 FastAPI 应用，通过本机会话登录、创建项目、上传 PDF；断言导入警告提示内嵌图片 OCR、提取恰为三个命中、图片命中单元 ID 以 `img-x` 开头。随后调用同步导出 API，断言三处均进入映射，下载实际脱敏副本：PDF 原生文本层不再含 `13800138000`，独立渲染的位图 OCR 不再含图片手机/邮箱，`PdfEngine.verify` 用三处原始值复检通过。
- 读取私有映射下载响应，断言三处原文均未出现在映射文本；从导出回执的实体取图片命中的实际代号，构造外部 AI 风格回复，经应用 `/restore` API 还原，断言恢复为假手机号与假邮箱。因此覆盖了“图片 OCR 命中 → 人工可审 → 导出替换 → 私有映射 → 外部文本还原”，不只是直接调用引擎的单元验证。
- 专项自检：`python -X utf8 -m pytest -q tests/test_pdf_embedded_ocr.py` → **3 passed**。
- 全量离线回归：**28 passed, 4 skipped**；4 项跳过为桌面 Office 集成组默认未启用。本轮未改动前端或依赖，无需重新构建。
- 保留边界：新增的是验证覆盖，不改变第 5 轮的 OCR 上限、复杂旋转/透明叠加不保证、单 XObject 跨页共享单元等边界。DOCX/XLSX 的内嵌图片/图表缓存仍沿用原适配器的清理与显式警告策略；尚未提供通用统计模型 NER、完整可编辑幻灯片、可视化版式预览等高级项。

## 第 7 轮增量：逐命中本机审阅批注（2026-12-24）

- `domain/contracts.py` 的 `Hit` 增加默认空字符串的 `note` 字段，旧版加密快照没有该键时由默认值兼容加载；`vault/serialize.py` 的记录详情返回 `note`。`vault/store.py` 新增 `set_hit_note`，去首尾空白、最多 300 字符，拒绝控制字符，未知命中沿用 404；规范化后无变化不递增修订，不写重复审计。修订化保存复用原有 AES-256-GCM 加密项目快照，批注不改变命中采用状态、统计、别名、映射或脱敏输出。
- `web/app.py` 新增会话保护的 `PATCH /api/projects/{project_id}/hits/{hit_id}/note`，返回更新后的记录详情；审计动作 `hit.annotated` 只记录项目/记录/命中 ID、修订号及 `hasNote` 布尔值，不记录批注正文。
- `ui/src/api.ts`、`types.ts`、`App.tsx`、`ReviewWorkspace.tsx`、`styles.css`：每张命中卡片新增可折叠“审阅批注”区域，可填写、修改或清空，Ctrl/Cmd+Enter 保存、Esc 还原，显示保存中/失败状态；界面明确提示批注只加密保存在本机，不进入导出副本、映射或审计明文。真实浏览器交互截图尚未补充，本轮 UI 经过 TypeScript 类型检查与 Vite 生产构建。
- 新增 `tests/test_hit_annotation.py`：走真实 FastAPI 应用与本机会话，TXT 上传出假手机号/邮箱，保存故意引用原文的批注；断言去空白、长度/控制字符校验、幂等保存、重复不增加修订、自动取消后批注保留、审计无正文；关闭并新实例重启后从加密快照恢复批注；扫描临时数据目录所有文件不含批注 UTF-8 明文（测试开启 raw key 文件仍只存密钥）；导出回执/映射/副本不含批注，导出不改变批注。
- 专项自检：`pytest -q tests/test_hit_annotation.py` → **1 passed**；`npm run typecheck && npm run build` 成功，生成 `ui/dist/assets/index-CSMBi8Ns.js` 与 `ui/dist/assets/index-LrY0fQ98.css`。全量回归：**29 passed, 4 skipped**。
- 保留边界：这是应用内审阅备注，不是在 DOCX/XLSX/PDF 原版式中创建或回写 Office/PDF 原生批注，也未实现可视化版式预览。被人工取消的人工补标会连同其批注移除；另存为新导出不会把备注发送给任何外部服务。

## 第 8 轮增量：位图 OCR 同像素缓存（2026-12-24）

- `engines/image.py` 的 `_ocr_lines` 新增进程内有界 LRU（最多 48 个结果）。缓存键由图像模式、尺寸与规范化像素字节的 BLAKE2b 指纹组成，不按文件名、路径或修改时间复用，避免篡改/替换图像后命中旧 OCR 文本；像素指纹不落盘，也不写入日志或项目数据。
- 缓存仅保存本地 OCR 定位结果（文本与框），每次返回新列表，调用方修改不会污染缓存；缓存命中前后均保留协作取消检查点。`_clear_ocr_lines_cache()` 供测试和显式释放内存使用。PDF 导入、嵌入位图脱敏与导出后像素复检共用该底层路径，重复识别同一嵌入位图时减少本地 ONNX 调用。
- 新增 `tests/test_ocr_cache.py` 两项自检：相同像素仅调用 OCR 一次、修改返回列表不污染缓存、修改像素后重新识别；LRU 容量与淘汰顺序、取消时即使命中缓存也返回 `TASK_CANCELLED` 且不启动 OCR。专项 **2 passed**；受影响回归 `test_pdf_embedded_ocr.py` + `test_image_ocr.py` **7 passed**；全量离线回归 **31 passed, 4 skipped**。
- 边界：缓存为进程内、非持久化、非跨进程共享；退出后自动释放，再次启动的首次识别仍需重新计算。后端/协议层未改变，前端无需重建。OCR 的复杂布局/半透明叠加等识别精度边界与第 5 轮一致。

## 第 9 轮增量：扩展内置实体 URL / IPv6（2026-12-24）

- `domain/rules.py` 扩展候选组新增 `builtin:url`（显示“网址”）与 `builtin:ipv6`（显示“IPv6 地址”），默认不启用，只有项目显式开启 `extended` 才运行，因此旧项目命中与 P0 默认规则不漂移。新增实体自动进入代号、映射、还原、审计和规则 ID 白名单链路，无需新增存储格式。
- `detectors/validators_zh.py`：URL 使用标准库 `urlsplit` 校验协议/主机/端口并拒绝空主机、双点/边界连字符主机；IPv6 使用 `ipaddress.IPv6Address` 校验压缩写法、回环和 `%zone` 作用域地址。MAC 地址仍只归 MAC，时间/版本号等普通冒号分隔数字不命中 IPv6。
- 新增 `tests/test_extended_network_rules.py` **7 passed**：默认关闭不漂移；扩展规则目录与显示标签；URL 保留完整查询串、剥离中英文句末标点；IPv6 压缩/作用域/回环与 MAC/时间负控；IPv4 内嵌形式（`::ffff:192.0.2.128`、`2001:db8::192.0.2.33`）和英文句末/分号剥离（`2001:db8::1.Next.` 仍提取合法地址）；坏 URL 不误报且普通邮箱仍识别；含邮箱或 IPv6 的 URL 作为单个 URL 命中而不重复切片；以及真实 FastAPI 应用启用扩展规则 → 上传虚构 TXT → 导出 → 下载映射/副本 → 用代号批量还原回完整 URL 与 IPv6 的闭环。映射与副本均不含原始 URL/IP、无需改前端或重建静态包。
- 全量离线回归：**38 passed, 4 skipped**。跳过项为默认未启用的桌面 Office 转换集成组。第 10 轮进一步扩展 IPv6 正则覆盖内嵌 IPv4 与英文标点，并补充上述专项断言；其余检测/存储代码未变。
- 边界：URL 识别以 ASCII 可打印 URL 字符为主，中文路径/国际化域名及末尾需保留的 ASCII 右括号属于保守取舍；是否脱敏由扩展规则开关决定。未在真实浏览器里单独截图验收此增量；后端 API 与前端规则页沿用既有扩展开关、自动读取 `displayLabel` 渲染。

## 第 11 轮增量：原生可编辑 PPTX 段落脱敏（2026-12-24）

- 新增 `engines/pptx.py` 的 `PptxEngine`（`pptx-ooxml`），按演示顺序读取所有幻灯片中的 DrawingML `a:p` 可编辑段落（含普通文本框、形状与表格段落，换行 `a:br` 视为 `\n`），每段为一个独立审阅单元。现代 `.pptx` 已从 `legacy.py::LEGACY_FORMATS` 移出，改由 `store.ENGINES` / `cli.ENGINES` 原生路由，**不再依赖 PowerPoint 转 PDF**；旧二进制 `.ppt` 仍走原有本机转换路线。
- `render` 对已采用的命中直接改写底层 XML 文本（非黑框覆盖、非图片栅格化），再写回标准 `.pptx`。跨 run 命中会把被编辑段落合并到首个文本 run，保留段落位置和首个 run 样式。安全白名单剔除演讲者备注、批注、图片/音视频、图表/SmartArt、嵌入对象、模板/控件/动画/切换/外部关系与可识别元数据；母版/布局/幻灯片中的图片和超链接清掉。导出后独立 `verify` 复查禁用载体、悬空关系、未清理的关系引用、压缩 XML 中原始敏感值零残留、重新提取的段落文本逐项等于脱敏计划，以及部分保留时的原文计数。
- 新增 `tests/test_native_pptx.py` **3 passed**。使用本机 PowerPoint 生成的虚构离线样例（`tests/fixtures/synthetic_presentation.pptx`，含两页正文与带假敏感信息的演讲者备注），并在测试临时副本里额外塞入批注/媒体/嵌入残留：验证原生提取、全量与部分脱敏、备注/批注/媒体/嵌入部件物理移除、原文在 XML 中零残留、篡改导出后校验失败、API 导入→加密保存→导出→下载副本→映射→代号还原闭环。未改前端，上传入口原本已接受 `.pptx`。
- 用本机 Microsoft PowerPoint 实际打开导出副本并导出 PDF 复核：成功识别 2 页，PDF 文本只含替换后的代号，不含 `星海计划`/`林晓岚`/`13800138000`；本地渲染图见 `artifacts/native-pptx-smoke/render-1.png`。这比仅检查 ZIP 更强，确认产物可被真实演示软件读取。
- 全量离线回归：**41 passed, 4 skipped**。跳过项仍是默认未启用的桌面 Office 转换集成组。
- 边界：当前仅原生处理 PPTX 文本段落，不执行演示文稿内嵌图片的 OCR、不保留图片/图表/SmartArt/音视频/嵌入对象与动画切换，不保留备注/批注；被编辑段落的 run 级混合格式会简化。旧 `.ppt` 的可编辑转换未实现，仍退化为 PDF 物理脱敏（需要本机 PowerPoint）。通用统计 NER、DOCX/XLSX 内嵌图片 OCR 与可视化原版式预览仍未纳入本轮。

## 第 12 轮增量：DOCX / XLSX 内嵌位图 OCR 审阅检出（2026-12-24）

- `engines/image.py` 新增 `ocr_embedded_media(data, name)`：对 Office 包内识别的常见位图字节解码为 RGB 帧，逐帧调用与图片/PDF 共用的本地 RapidOCR 路径（含像素指纹 LRU、取消检查点与最末清理临时文件）；支持 PNG/JPG/JPEG/BMP/GIF/TIF/TIFF/WebP，不支持矢量图、EMF、SVG、音视频。
- `engines/docx.py` 与 `engines/xlsx.py` 的 `extract` 现在会分别扫描 `word/media/*` 与 `xl/media/*`（各最多 64 个部件），将位图 OCR 文本追加为独立审阅单元（`docx_embedded_image_ocr` / `xlsx_embedded_image_ocr`），标签注明“导出移除载体”，元数据含 `removedOnExport`、`mediaPart` 与帧号；覆盖信息记录 `imageOcr: true`、`imageOcrUnits`，无法解码/不支持的媒体给出警告。OCR 单元保留原始识别文本以支持人工校对与补标，不把值写入任何日志。
- `vault/export.py` 在导出计划与预期单元构建中识别 `removedOnExport`：这些仅审阅单元不进入导出替换、映射来源、保留计数或预期输出，因此不会产生“导出包含未实际输出的代号/原始值”的不一致。导出仍按既有白名单整部件移除媒体；该增量是**识别/审阅覆盖增强，不是保留 Office 图片并在图内物理替换**。
- 新增 `tests/test_embedded_office_ocr.py` 4 项：在临时目录用 python-docx/openpyxl 生成带合法内嵌 PNG 的 DOCX/XLSX，以可控本地 OCR 桩校验“提取 → 命中 → 审阅元数据”；再走真实 FastAPI 会话的应用闭环：上传（命中列入统计）→导出→下载副本物理不含媒体/原始手机号→映射不含原文→文本还原接口可用。映射仍为已采用的代号实体提供加密引用（别名未出现在副本也不影响本地还原），已相应断言还原结果。另以 `artifacts/image-smoke/sample.png` 做**真实 RapidOCR** 冒烟：`ocr_embedded_media` 返回 5 行，真实 python-docx 内嵌该图的临时 DOCX 提取出 5 条 OCR 单元（假手机号/邮箱/银行卡等）；未修改原件或提交临时文件。
- 专项自检：`python -X utf8 -m pytest -q tests/test_embedded_office_ocr.py` → **4 passed**。全量离线回归：`python -X utf8 -m pytest -o addopts='' -q --disable-warnings` → **45 passed, 4 skipped**（跳过项为默认未启用的桌面 Office 集成组）。未改前端/依赖，无需重建。
- 边界：媒体部件超过前 64 个的位图不再 OCR；多帧逐帧识别但只保留文本行，不保留坐标/版式；EMF/SVG/视频/图表/嵌入对象不做 OCR；OCR 命中的别名不会出现在最终副本（载体已移除），因此该处无需代号还原。真实 Office 图片保留式物理擦除、通用统计 NER、可视化原版式预览等仍未实现。
## 第 13 轮增量：原生 PPTX 内嵌位图 OCR 审阅检出（2026-12-24）

- `engines/pptx.py` 的 `PptxEngine.extract` 新增 `ppt/media/*` 常见位图扫描（最多 64 个部件），复用 `ocr_embedded_media` 的本地逐帧 OCR（进程内像素 LRU、取消检查点、临时文件 finally 清理），追加 `pptx_embedded_image_ocr` 审阅单元（`meta.removedOnExport=true`、`mediaPart`、`frame`），标签含“导出移除载体”；`coverage` 增加 `imageOcr:true` 与 `imageOcrUnits`。无法解码的图片与不支持的 EMF/SVG/音视频给警告，不进入命中。导出逻辑沿用现有原生 PPTX 安全白名单整部件移除媒体；仅审阅 OCR 单元由 `vault/export.py` 既有过滤跳过，不成为输出或映射来源。
- `docx.py`/`xlsx.py`/`pptx.py` 的媒体警告统一保留“图片”关键词并说明：位图已做本地 OCR 供人工审阅，导出移除全部媒体，矢量/EMF/SVG/音视频不 OCR，原生可编辑文本/形状/表格继续保留，避免破坏既有 PPTX 适配器断言。
- `tests/test_embedded_office_ocr.py` 扩展为 DOCX/XLSX/PPTX 三格式参数化（**6 passed**）：PPTX 用真实 PowerPoint 生成的夹具替换为中性正文后注入有效 PNG，验证 OCR 单元元数据/覆盖计数、API 上传命中、导出副本不含 `ppt/media`/原始手机号、映射不含原文、文本还原闭环。DOCX/XLSX 同时覆盖同样闭环（注入 PNG 与可控本地 OCR 桩）。
- 全量离线回归：`python -X utf8 -m pytest -o addopts='' -q --disable-warnings` → **47 passed, 4 skipped**（2 条依赖弃用警告；4 skipped 为默认未启用的桌面 Office 集成组）。本轮未改前端或依赖，无需重建。
- 边界：仅覆盖前 64 个 `ppt/media` 常见位图；OCR 只进入审阅列表供定位/补充校对，不出现在最终 `.pptx` 也不写映射引用；模板母版等其它载体位图不单独 OCR；原生 PPTX 图内保留式物理擦除、所有触达的媒体类型、通用统计 NER、可视化原版式预览及旧 `.ppt` 可编辑转换仍未实现。

## 第 14 轮增量：原生 PPTX 文件级代号还原（2026-12-24）

- 增量接通既有的本地文件级还原入口与原生 PPTX 引擎：`vault/restore_files.py`、`web/app.py` 的格式白名单/响应 MIME 与 `ui/src/components/FileRestorePanel.tsx` 的文件选择器、提示同步支持 `.pptx`，CLI `restore-file` 帮助文字同步。仍然只替换所选导出映射中采用 `alias` 模式的代号，不恢复部分遮蔽/完全掩码/删除，不处理未知占位或 PDF 像素反脱敏；还原只处理上传的副本，不修改原件，不把原文写回 Vault 或日志。
- 回归扩展：`tests/test_native_pptx.py` 的原生 PPTX API 闭环在下载脱敏副本后，将该真实下载文件再次上传至 `/restore-file`，断言 HTTP 200、PPTX MIME、`X-Restore-Replaced=4`、`X-Restore-Used-Aliases=4`；独立用 `PptxEngine.extract` 读取还原副本，5 个段落文本逐一等于原件，仍为原生幻灯片 XML 且没有媒体/备注残留。专项 **3 passed, 1 warning**；前端 `npm run typecheck && npm run build` 成功，输出 `ui/dist/assets/index-B4wIMyZF.js` 与 `ui/dist/assets/index-LrY0fQ98.css`。
- 边界：仅原生可编辑的 PPTX 文本可做文件级代号还原；不能还原被安全白名单移除的图片、图表、备注、批注、动画等载体，也不对旧 `.ppt`/PDF 提供结构化反脱敏。界面更新经类型检查与构建，未另做本轮浏览器截图验收。

## 第 15 轮增量：本机只读原版式预览（2026-12-24）

> 本节保留第 15 轮当时状态；第 16 轮已增加 PDF/位图命中定位层并记录其新的边界，见下节。

- 新增 `engines/preview.py`：`render_preview(source, format, page=1)` 返回 PNG、当前页与总页数；PDF 用 PyMuPDF 渲染，PNG/JPG/JPEG/BMP/TIF/TIFF/WebP/GIF 用 Pillow 按帧解码并缩放为长边不超过 1600 的 RGB PNG；DOCX/XLSX/PPTX 通过本机 Office 在临时目录转换为 PDF 后复用渲染逻辑，不依赖第三方在线转换器。
- `engines/legacy_worker.py` 增加只供预览使用的三种格式分支；`engines/legacy.py::render_office_preview_pdf` 以隔离子进程调用，固定本地环回，超时与错误均转为本地提示。`web/app.py` 新增会话保护的 `GET /api/projects/{project_id}/records/{record_id}/preview?page=N`，返回 `image/png`、`no-store`、页数/页号/源格式头；PDF 与位图之外不支持的格式返回 415，页码越界返回 400，渲染失败返回 422。加密持久化项目由现有 Vault 临时解密原件，`finally` 中重新封存并清理临时明文。
- 前端新增 `ui/src/components/LayoutPreview.tsx` 并在审阅页提供「文本校对 / 原版式预览」切换。预览用浏览器短期对象 URL 显示，不落 IndexedDB/localStorage；界面明确提示画面是上传原件、不是脱敏副本。切回文本校对保留原有命中列表、人工补标与导出入口。
- 联调发现并修复两处边界：① 预览响应采用短期 `blob:` 图像，原 CSP 的 `img-src 'self' data:` 会拦截；现已允许 `img-src 'self' data: blob:`，`connect-src` 仍仅 `'self'`，并加入后端回归断言。② 重启后首次进入已持久化项目时，未指定首选文件导致首份材料的预览一直停在读取中；现首轮启动明确选择项目首份材料，已用全新 Chromium 会话复核恢复后首屏直接显示命中的文本预览。
- 专项：`tests/test_layout_preview.py` 覆盖 PDF 两页读取、页码边界、内容协商/响应头、位图多帧解码、临时明文重新封存，及 Office 可选集成；`python -X utf8 -m pytest -o addopts='' -q tests/test_layout_preview.py tests/test_p0_e2e.py` → **7 passed, 1 skipped, 2 warnings**。设置 `OFFLINE_MASK_OFFICE_PREVIEW=1` 单独跑 Office 分支 → **1 passed**（真实 Word/Excel/PowerPoint→临时 PDF→PNG）。全量离线回归（未启用桌面集成）：**49 passed, 5 skipped, 2 warnings**。
- 实际浏览器冒烟（独立 `launcher.py --port 8809 --data-dir artifacts/ui-preview-data --no-open` 与合成两页 PDF）：从全新浏览器会话首次载入后命中卡片 2 条可直接显示；切换「原版式预览」首屏图像 naturalWidth=780、naturalHeight=510，目标标签「第 1 / 2 页」；点击下一页到「第 2 / 2 页」并加载 780×510 的第二页图像；返回文本校对恢复 2 条命中。资源 origin 只有本机 `http://127.0.0.1:8809`；证据与截图在 `artifacts/ui-preview-smoke/`（`fresh-layout.png`、`layout-preview-page2.png`）。
- 边界：画面是上传原件的只读渲染，不是脱敏后的预览，也不在版式图上画命中框或允许拖拽补标；位图为静态图，页面以图像呈现而非可选中文本；DOCX/XLSX/PPTX 依赖本机桌面 Office 与交互会话，复杂字体/版式取决于 Office 导出，转换失败会显示本机提示；未新增原生批注写回、通用统计 NER 或旧 `.ppt` 可编辑文本转换。

## 第 16 轮增量：原版式预览命中定位层与并发封存修复（2026-12-24）

- `engines/preview.py` 新增 `PreviewHit`、`PreviewBox`、`PreviewOverlay` 与 `locate_preview_hits(source, format, page, hits)`，复用物理脱敏引擎的文本定位能力而不改写源文件：
  - 原生可提取文字 PDF：按行合并字形矩形、加小边距并归一化到页面宽高；命中与字形区间映射后可显示精确字形框。
  - 纯扫描 PDF 与位图：按本机 OCR 行文本的匹配区间生成行级框，并把 OCR 像素坐标按对应 DPI 归一化；旋转、裁切、漏识或复杂排版仍可能偏差。
  - Office 与 TXT/MD/CSV 返回 `supported=false`、空框列表，不伪造版式坐标。定位元数据只含 `hitId/unitId/start/end/label/alias/accepted/mode/note/manual` 与归一化矩形，不含命中原文。
- `web/app.py` 新增会话保护的本机接口 `GET /api/projects/{project_id}/records/{record_id}/preview/overlay?page=N`，`no-store`；页码越界 400，渲染/定位失败 422，TXT/Office 表示不支持；密文项目仅在请求期间物化原件并在 `finally` 重新封存，不修改已有导出/映射/审计。
- 前端 `types.ts`、`api.ts`、`LayoutPreview.tsx`、`styles.css`：原版式图上叠加可交互的命中框，已采用/已取消使用不同视觉状态；点击框显示标签、代号与审阅备注，已选框高亮；可隐藏/显示定位框、翻页、无命中页提示、失败回退；底部说明原图与定位层均为内存辅助回查，原件不因此被脱敏。切回文本校对仍保留命中与人工补标。
- 发现并修复真实浏览器并行加载暴露的竞态：同一密文记录的 `/preview` 与 `/preview/overlay` 同时物化 `source.*.tmp` 竞争导致 `WinError 32`。`web/app.py` 按 `(project_id, record_id)` 维护 `threading.Lock`，将“物化 → 读取/渲染 → 重新封存”完整临界区串行化，不同记录仍可并行。回归 `test_preview_and_overlay_serialize_ephemeral_source_access` 用同步闸门证明并行请求的引擎峰值并发为 1、均 HTTP 200、请求后无临时明文残留且后续请求可独立完成。
- 自检：
  - 专项 `python -X utf8 -m pytest -o addopts='' -q --disable-warnings tests/test_layout_preview.py -k 'not optional'` → **6 passed, 1 deselected, 2 warnings**。
  - UI 专项联合旧 P0：`tests/test_layout_preview.py tests/test_p0_e2e.py` → **10 passed, 1 skipped, 2 warnings**（扩展实施后、并发锁修复前）。
  - 全量离线回归（并发锁修复与文档更新后）→ **53 passed, 5 skipped, 2 warnings in 159.66s**；`5 skipped` 为 4 条桌面 Office 转换集成 + 1 条原版式 Office 预览集成默认未启用，不是失败。前端 `npm run typecheck` 与 `npm run build` 通过，产物 `index-uigdpPrD.css` / `index-W_TNh4J_.js`。
  - 可选桌面 Office 预览集成（`OFFLINE_MASK_OFFICE_PREVIEW=1`，真实 Word/Excel/PowerPoint → 临时 PDF → PNG）→ **1 passed, 6 deselected, 2 warnings in 91.20s**。
- 实际浏览器（重启隔离 `launcher.py --port 8812 --data-dir artifacts/ui-preview-data --no-open`，真实 Chromium，本机回环）：
  - 两页合成 PDF（加密重启恢复后的持久化项目）：切到原版式预览，图像为 `780×510` Blob，页标签“第 1 / 2 页”，定位层 2 个框均位于图像内、`aria-label` 仅为“手机号：〈手机号1〉”“邮箱：〈邮箱1〉”，定位 DOM 不含原手机号 `13800138000`。
  - 点击第一框：显示代号、`hit_000001` 命中卡，选中态为 1；点击“隐藏定位框”图层移除并切为“显示定位框 · 2”，再次显示恢复；下一页“第 2 / 2 页”框数 0 显示“本页没有可定位的命中”；切回文本校对恢复 2 条命中。
  - 运行期资源来源只有 `http://127.0.0.1:8812`；截图 [round16-locator.png](artifacts/ui-preview-smoke/round16-locator.png)，脚本 `artifacts/ui-preview-smoke/round16-locator.mjs`；服务已停止，未保留浏览器任务空间。
- 边界：定位层是**原始版式预览的本机辅助定位**，不改变导出副本、不写回原生批注、不支持在图上拖拽补标；PDF 原生框为近似字形行框而非逐字符边界，OCR 行框可能比命中的单个词宽；TXT/Office 不提供精确坐标；加密临时原件在并发请求之间仍按同一记录锁串行且请求结束封存，但浏览器仅在内存持有当前页图像与定位元数据。总体目标仍未完成，下一步可选：通用统计 NER、旧 `.ppt` 可编辑输出、Office 图表/矢量/母版完整处理及原生批注、更多格式定位层等。

## 第 17 轮增量：旧版 `.ppt` 转为可编辑、可还原的 `.pptx`（2026-12-24）

> 第 1–16 轮中关于旧 `.ppt`“仅导出 PDF、不再可编辑”的句子是当时历史状态；从本轮起该实现已被下述增量取代，现代 PDF 脱敏链路本身未回退。

- 增量修改 `engines/legacy.py::LEGACY_FORMATS["ppt"] = "pptx"`；`engines/legacy_worker.py` 对旧 `.ppt` 调用本机 PowerPoint `Presentations.Open(..., ReadOnly=True, WithWindow=False)` 后 `SaveAs(..., 24)`（`ppSaveAsOpenXMLPresentation`，宏无关的 Open XML 演示文稿），不再保存为 PDF。隔离进程、只读打开、宏强制禁用、临时副本、超时/失败清理保持不变。转换完成后由既有原生 `PptxEngine` 解析、定位与白名单导出，复用既有文本脱敏、映射、文本还原、文件级还原能力；未改写 P0/P1 的 PDF、DOCX、XLSX、TXT/MD/CSV 或前端模块。
- `vault/store.py` 更新旧 `.ppt` 警告为准确的产品行为：已转为可编辑 `.pptx`，输出为脱敏 `.pptx`；同时提示 Office 转换可能重排复杂版式，宏/动画/切换/批注/备注/媒体/图表/嵌入对象不保留。DOC/RTF→DOCX、XLS→XLSX 的既有适配不变。
- 测试：
  - 新增默认离线回归 `tests/test_legacy_ppt_editable.py`：用确定性本地转换桩供给原生 OOXML 夹具，走完整 API：上传 `.ppt` → 记录格式/文件名为 `.pptx` → 命中 4 个虚构敏感实体 → 导出 `.pptx`（ZIP 完整、保留 slides/presentation、移除媒体与备注、输出字节无 4 个原值且含代号）→ 私有映射不含原值 → 纯文本还原 → 对实际脱敏 `pptx` 做文件级还原，恢复可编辑文本中的 4 个原值；合成 `.ppt` 输入字节未被改写。**1 passed in 3.77s**。
  - 更新 `tests/test_phase2_formats.py::test_powerpoint_local_export_stays_editable_and_redacted`：真实本机 PowerPoint 分别创建虚构旧 `.ppt` 与现代 `.pptx`，经应用上传、审阅、导出后，断言 2 份输出均为合法可编辑 `.pptx`、PyMuPDF/Pillow 路线不再适用而以 `PptxEngine` 重新解析确认真实文本；4 个原值不留在解包后的可见文本或导出字节中，旧 `.ppt` 警告含“可编辑的 `.pptx`/脱敏 `.pptx`”，来源哈希不变，映射与文本还原 4 个原值。实测 `OFFLINE_MASK_TEST_OFFICE=1 pytest ... -k powerpoint` → **2 passed, 1 deselected in 58.23s**。
  - 桌面旧 DOC/XLS 回归 `OFFLINE_MASK_TEST_OFFICE=1 pytest tests/test_p1_office_legacy.py` → **1 passed in 25.70s**，确认共享旧格式适配器无回退。
  - 全量默认离线回归 `python -X utf8 -m pytest -o addopts='' -q --disable-warnings` → **54 passed, 5 skipped, 2 warnings in 128.81s**。5 条 skipped 为未设置环境开关的桌面 Office 产品集成（旧 DOC/RTF/XLS、旧/现代 PPT 转换、Office 原版式预览）；本轮已单独启用其中有改动的桌面路径并实测通过。警告仍为第三方测试/导入弃用提示，无失败。
- 边界：该能力要求 Windows 桌面、本机桌面 Microsoft Office 与可用的 PowerPoint COM；无 Office 或非 Windows 时旧 `.ppt` 转换会返回本地错误，不引入在线转换器。转换由 Office 完成，复杂字体、版式、图形母版效果可能简化/重排；导出走安全白名单，不保留宏、动画/切换、演讲者备注、批注、音视频、嵌入对象、外部关系及原始元数据。真实 `.ppt` 仍被视为不可信二进制输入，仅在只读模式本地转换；本轮不实现独立于 Office 的 `.ppt` 解析器、通用统计 NER 或 Office 图表/EMF/SVG 的文本/视觉恢复。长期 M1/M2 目标仍有剩余项，继续保留 active。

## 第 18 轮增量：可选、纯本地的统计人名 / 机构候选（2026-12-24）

- 新增 `src/offline_mask/detectors/stat_ner_model.json`（约 55 KB）与 `detectors/stat_ner.py`。模型是候选级 `DictVectorizer + 逻辑回归` 线性评分器：训练阶段由本机 scikit-learn 拟合，运行时只使用 Python 标准库读取随包 JSON 权重；不访问网络，不引入云端 API，也不覆盖或改写原有正则/关键词检测结果。训练脚本为 `scripts/train_local_stat_ner.py`，训练语料全部为固定随机种子的合成虚构姓名与机构，不随包保存训练语料。
- 模型仅提供可选 `person_name` / `organization` 候选，默认关闭；在「识别规则 → 高级规则」打开 `启用本地统计 NER（人名 / 机构名）` 后才参与自由句识别（`rules.stat_ner`）。候选继续经过既有白名单、重叠消解、人工校对、四态处理和代号映射；可由统一规则接口持久化。运行时采用惰性导入，统计模型关闭或只使用原有 P0 规则时不会加载模型。
- 合成留出集回归门槛（不是实际业务准确率）：3183 句，人名 TP=1730 / FP=5 / FN=190，P=0.9971 / R=0.9010 / F1=0.9466；机构 TP=627 / FP=26 / FN=213，P=0.9602 / R=0.7464 / F1=0.8399。为降低自由句误报并覆盖常见正式机构后缀，识别时叠加保守词法守卫：完整机构后缀候选、引导语裁剪、角色短语过滤与少量高频虚构测试姓名保护；不将其宣称为通用中文 NER。
- 新增 `tests/test_stat_ner.py` 3 项：模型离线元数据与回归门槛；默认关闭不漂移、启用可识别未见姓名与机构；复姓/常见姓名/多个机构与“代表公司”等负例；API 规则持久化、白名单优先、导出不留原文、文本还原闭环。`tests/test_stat_ner.py tests/test_label_ner.py` → **5 passed, 1 warning in 2.89s**。`npm run build`（`tsc -b && vite build`）成功，前端构建产物 `ui/dist/assets/index-uigdpPrD.css`、`ui/dist/assets/index-KmZ5Ndc.js`。
- 文档更新后全量默认离线回归：`python -X utf8 -m pytest -o addopts='' -q --disable-warnings` → **57 passed, 5 skipped, 2 warnings in 113.40s**。跳过项仍为默认未启用的桌面 Office 集成组；本轮未重新运行 Office 自动化，也未重新执行完整浏览器逐项验收（开关接线经类型检查、构建及 API 集成验证）。
- 边界：模型只做可选的人名/机构候选，不做地址、职位、关系抽取；只在合成语料上评估，对真实文本中的未登录人名/简称/复杂机构、跨行或领域专名可能漏报或误报，合成指标不代表生产准确率或召回保证。词法补充仅覆盖常见正式后缀和少量常见姓名，不替代人工校对；原文仍只保存在本机加密 Vault，映射与导出安全边界沿用既有实现。至此既定目标的主要可交付项均已落地并有分层自检；真实业务域评估、更多 Office/矢量视觉载体、原生批注写回等仍作为后续可选优化，不宣称覆盖所有复杂文档。

## 优化包增量：轻量优化包 + 打工人效包（2026-12-25）

本轮在既有 P0/P1/M1/M2 代码上增量实现，未重写已跑通的 P0 模块；仍仅本机回环、无外网请求与云端 API；用户指定的「推荐的首轮完整优化包」与「保证增强深化」仅登记在 `docs/HANDOVER.md` 第 6 节，未在本轮实施。

### 1. 增加的可验证能力

- **只读脱敏对照**：审阅页增加「正文预览 / 前后对照 / 原版式预览」切换。对照面板按当前逐条勾选、每条处理模式（代号/部分遮蔽/完全掩码/删除）和全局实体代号计算左右文本；保留原文命中在输出侧与提示区显式标明；该计算不写文件、不改变映射和既有导出。审阅命中列表增加「全部 / 自动 / 手动 / 已采用 / 保留原文」筛选，方便复核人员优先确认取消识别项。
- **导出前复检摘要与保留风险提示**：导出返回与本机任务登记增加结构化摘要（按替换/保留/部分遮蔽/完全掩码/删除/人工补标及逐文件提示统计）。界面展示导出前复检摘要，存在人工保留原文或格式边界时给出告警，并可将导出结果作为后续复检依据；摘要和历史仅为本机数据，不把原文写入审计日志。
- **本机后台导出任务**：新增进程内任务登记与进度查询、协作取消接口，并由前端轮询展示进度/阶段与取消入口。任务完成结果、失败原因与历史摘要保存在本机私有状态，进程重启后恢复有限终态历史并明确标记被中断的未完成任务；成功任务不可重复启用，失败或取消不发布半成品、不覆盖之前已有导出；取消由导出线程安全点响应，不抢占单次底层 OCR/XML 调用。
- **回归测试与真实浏览器应急验证**：`tests/test_efficiency_optimizations.py` 3 项覆盖只读对照不改状态、保留原文进入风险摘要、后台导出任务/取消/失败重试/重启恢复。修复测试暴露的 `web/app.py` 缺少 `export_report` 导入（导致增量接口 `NameError`）；相应测试断言按真实返回结构修正后通过。

### 2. 实测结果

- 前端 `npm run typecheck && npm run build`：成功，`tsc -b && vite build` 输出 `ui/dist/assets/index-CCEVOVY4.js`、`ui/dist/assets/index-B0QVnNDZ.css`（41 modules）。
- 全量默认离线回归（历史记录，仅对应轻量包/人效包交付时）：`python -X utf8 -m pytest -o addopts='' -q --disable-warnings` → **60 passed, 5 skipped, 2 warnings in 128.09s**。5 条 skipped 为未设置桌面 Office 集成环境开关的历史可选集成，不是失败；后续完成 desktop Office 复验与完整优化包后的最新结果见文末「完整优化包与保真增强增量」。
- 增量专项：`tests/test_efficiency_optimizations.py` → **3 passed**。
- 真实 Chromium 冒烟（隔离数据目录 `artifacts/e2e-optimization-data-20261225`、本机端口 `8846`）：登录本机回环页面后，对虚构 TXT 走通「审阅 → 前后对照显示 6 处替换 → 取消手机号一条 → 已采用 5 / 保留原文 1 → 筛选保留原文只剩该条 → 本机后台导出 → 导出前摘要显示风险与保留 1 → 查看导出结果和任务历史 → 还原外部回复只替换实际导出的代号，未知/未导出代号保持原样」。运行期资源来源只观察到 `http://127.0.0.1:8846`。
- 证据截图：`artifacts/ego-optimization/01-review-compare.png`、`02-retained-risk.png`、`03-export-report-restore.png`；对应浏览器脚本在 `artifacts/ego-optimization/`。

### 3. 风险与边界（本轮不做）

- 对照与摘要只辅助人工复核，**有保留原文命中时脱敏副本仍可能含敏感内容**，发送给外部 AI 或第三方前必须确认；不自动替用户判断资料公开性。
- 后台任务仅登记当前进程内导出任务，有限终态历史可持久恢复；不提供跨进程任务接管、崩溃后续跑、暂停/恢复或抢占单次底层 OCR/XML 调用。取消语义与历史轮次一致，为上下文安全检查点上的协作取消。
- 当时登记到 `docs/HANDOVER.md` 第 6 节的「推荐的首轮完整优化包」和「保证增强深化」当时仅登记；用户随后要求也在当前机器实现，已完成可验证范围并更新第 6 节状态与文末验收记录，剩余深化边界不再列为已交付。

## 完整优化包与保真增强增量（2026-12-25）

用户在轻量优化包与打工人效包完成后，要求在当前机器继续实现「推荐的首轮完整优化包」和「保证增强深化」。本轮按可验证范围增量落地，没有重写已通过 P0 的导入、规则识别、人工校对、脱敏导出或映射还原模块，也没有引入外网请求或云 API。

### 1. 增加或更新的能力

- **DOCX 原位位图脱敏**：导出设置新增项目级策略 `embeddedMediaPolicy`（`strip` 默认 / `redact`）。原位模式仅保留 OCR 成功、引用简单且已纳入审阅的位图；导出时在原始图片像素上重绘代号并重新编码，清理不受支持媒体。`vault/export.py` 仅对 DOCX 传递原位媒体策略，导出后引擎重新 OCR 检查原值残留与预期文本，复杂或解码失败的媒体仍整载体移除并保留提示。
- **PPTX 原位位图脱敏**：原生 PPTX 原本只保留可编辑文本段落；本轮在 `engines/pptx.py` 增加批准位图集合、保守图片清洗、保留已批准 `p:pic` 的 `r:embed` 与关系/媒体部件、重绘位图字节及导出复检逻辑。仅满足安全条件的简单 OCR 图片可在 `redact` 策略下原位保留；其余媒体、图表、SmartArt、嵌入对象、备注等仍被移除。保留可编辑文本段落和多 run 基线不回退。
- **职位/关系标签弱识别**：`detectors/label_ner.py` 在原有姓名/机构/地址标签规则上新增**职位**（职位/职务/岗位/职称/头衔）和**关系**（亲属/家庭/身份/社会关系、与甲方关系等）候选，带停用词过滤与置信度，受扩展规则开关、白名单与人工审阅约束。它们属于确定性标签规则，不是统计 NER，也不改变 P0 默认命中。
- **前端策略界面**：导出与还原页新增「DOCX / PPTX 内嵌位图处理」单选项，说明随载体移除与原位像素擦除的安全边界；切换后保存到当前项目并给出状态提示，仅影响后续导出，不修改原件或已有导出。
- **自检扩展**：`tests/test_embedded_media_inplace.py` 追加/覆盖 DOCX 和 PPTX 原位位图测试；`tests/test_label_ner.py` 追加职位/关系候选与导出还原 API 闭环测试。

### 2. 实测结果

- 后端默认离线全量：`python -X utf8 -m pytest -o addopts='' -q tests` → **65 passed, 5 skipped, 2 warnings in 130.88s**（退出码 0）。跳过项是默认未启用的本机桌面 Office 可选集成组。
- 桌面 Office/旧格式/预览集成（本机显式开启）：`OFFLINE_MASK_TEST_OFFICE=1`、`OFFLINE_MASK_OFFICE_PREVIEW=1` 运行 `tests/test_p1_office_legacy.py tests/test_phase2_formats.py tests/test_layout_preview.py` → **11 passed, 2 warnings in 70.34s**。本机检测到 Word/Excel/PowerPoint COM；不保证其他机器或版本具有相同 Office 保真度。
- 本轮专项：`tests/test_embedded_media_inplace.py` → **3 passed, 1 warning in 4.38s**；`tests/test_native_pptx.py tests/test_embedded_office_ocr.py tests/test_embedded_media_inplace.py` → **12 passed, 1 warning in 9.19s**。
- 前端：`npm run typecheck` 与 `npm run build` 成功，生成 `ui/dist/assets/index-R5NyLq0t.js`、`index-C7mIFjeJ.css`。
- 真实 Chromium 策略冒烟（隔离数据目录 `artifacts/fullopt-ui-data-20261225`、本机端口 `8814`）：登录本机回环页面后导入虚构 DOCX（手机号/邮箱各 1 命中），在导出与还原页观察到默认「随载体移除」和「原位像素擦除」选项；切换第二项后页面显示切换提示，项目接口回读 `embeddedMediaPolicy: redact`。截图：`artifacts/fullopt-ui-smoke/01-policy-strip.png`、`02-policy-redact.png`。

### 3. 交付范围与仍存边界

- **已实现并验证**：桌面 Office 本机集成复验；DOCX/PPTX 受控原位位图擦除与导出复检；职位/关系标签候选；导出策略 UI；既有 OCR、扫描 PDF、规则/白名单、批量与文件还原、任务取消和安全限额全量回归。
- **仅部分实现**：`推荐的首轮完整优化包` 中更强的本地语义、跨行/简称/嵌套机构/真实业务域评估未完成；审阅体验尚未提供原生 Office/PDF 批注回写和版本差异专门面板。`保证增强深化` 中 PPTX 混合 run 版式保真仅维持基线，原位位图仅覆盖简单安全位图，深层 OCR 鲁棒性、任务抢占/跨进程恢复、密钥轮换/迁移、系统化模糊测试与离线依赖打包未完成。
- **安全工作边界**：XLSX 内嵌图片/图表仍整部件清理而非原位像素处理；DOCX/PPTX 中的图表、EMF、SVG、SmartArt、音视频、嵌入对象不做完整 OCR/视觉擦除，复杂位图仍被移除并提示；位图像素复检依赖 OCR 能再次识别原值，不能替代人工对导出副本的最终复核。脱敏副本只包含处理后的数据，私有映射表和 Vault 属于高敏材料。
