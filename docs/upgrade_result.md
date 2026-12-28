# 规则库管理改造落地记录（第一阶段）

> 日期：2026-12-25  
> 对应需求：[upgrade.md](upgrade.md)  
> 结论：**第一阶段已完成并验证通过**。改造集中在规则目录、规则包离线交换、加密持久化、版本历史/回滚、Web API、CLI 与规则工作台界面；随后补齐了文本复检计数、OCR 版本漂移修复，并在不新增运行时依赖的前提下交付了基础离线性便携包。没有引入云端服务。

## 1. 已交付能力

### 1.1 内置规则目录与按条启停

- 原有 4 条基础规则（手机号、身份证、邮箱、银行卡）与 9 条扩展规则（固话、护照、车牌、VIN、IPv4、MAC、统一社会信用代码、URL、IPv6）保持原有检测语义；另接入显式标签启发式与可选统计 NER 的既有开关。
- 新增内置规则目录，按 `personal_info`、`financial_info`、`technical_info`、`project_info`、`organization_info`、`vehicle_info`、`general` 分类，返回显示名、说明、样例、基础/扩展分组及当前启用状态。
- 项目规则配置新增 `disabled_builtin` 与自定义规则 `enabled`、`category` 字段。`extended` 仍是扩展规则总开关；被单独停用的扩展规则不会因总开关打开而自动恢复，需重新勾选。
- 规则变更沿用既有的“重建自动命中并保留人工补标、拒绝状态、别名/代号映射”的路径。

### 1.2 离线规则包 v1

- 导出格式：`offline-docmask/ruleset/v1`，内容仅包含：

```json
{
  "format": "offline-docmask/ruleset/v1",
  "ruleset_id": "it_audit_basic",
  "version": "1.2.0",
  "display_name": "示例规则包",
  "description": "可选说明",
  "created_with": "offline-docmask/0.2.0",
  "rules": [],
  "whitelist": [],
  "checksum": "sha256:<64位小写十六进制>"
}
```

- `rules` 为规范化自定义规则（安全 JSON 子集，不是可执行脚本），`whitelist` 为白名单；**不包含**原件、命中原值、映射表、模型权重、内置规则正文和项目密钥。
- 校验和：去除 `checksum` 后的规范化 JSON（UTF-8、键排序、紧凑分隔符）的 SHA-256。它用于发现传输损坏或手工误改，**不是发布者身份签名**。
- 校验规则：
  - 携带校验和且不匹配：直接拒绝导入。
  - 未携带校验和：允许预览/导入，但明确标记“未携带校验和，已重新计算”，不宣称来源已验证。
- 导入模式：
  - **合并**：保留现有自定义规则、白名单和内置规则启停；新增包内新标识；同标识同定义视为不变；同标识不同定义列为冲突并阻止合并。
  - **替换**：用包内自定义规则与白名单整体替换；内置规则启停和扩展/统计 NER 总开关仍保持项目当前设置。
- 导入前可预览：新增/更新/不变/移除规则、冲突列表、校验状态，以及基于当前项目文件重新计算的自动命中总数与单文件变化。预览为纯计算；真正导入时校验预览时的 `checksum` 与 `version`，防止预览后文件被替换。

### 1.3 规则版本历史与回滚

- 每次真正的规则提交（手工编辑、内置规则启停、导入、回滚）生成递增版本和不可变快照；新项目初始版本为 `v0`，无历史项。
- 每个快照保存规则配置、规则配置校验和、时间、原因、来源规则包摘要，以及变更前的状态以便失败时恢复。
- 项目加密快照内最多保留最近 `50` 个规则版本（`MAX_RULE_HISTORY = 50`）。
- 回滚到旧版本会恢复该版本的规则、内置启停与来源包元数据，并**生成一个新的递增版本**，不会把历史指针倒退或删除较新的可回滚版本。回滚到当前版本是无副作用操作。
- 手工修改已导入规则后，保留导入来源信息并计算 `modified=true`；之后回滚到导入版本可恢复原包元数据。
- 规则历史随项目 `.vault` 密文持久化，CLI/Web 读取历史时不暴露规则包正文以外的原件或映射。

### 1.4 持久化、报告与审计

- 项目密文元数据新增 `ruleset_meta`（来源、版本、校验状态、导入模式、预览时配置校验和）、`rule_version`、`rule_history`；旧项目缺少这些字段时按初始状态兼容加载。
- 项目响应新增 `rulesMeta`、`ruleCatalog`；其中 `rulesMeta.modified` 通过比较当前规则配置校验和与应用时配置校验和得出。
- 脱敏导出报告新增 `rules` 快照：规则版本、配置校验和、来源包元数据、当前启停的内置规则 ID、启停/白名单数量；不写入规则模式正文。
- 新增审计动作（仅标识、版本、计数、哈希等非敏感元数据）：`ruleset.exported`、`ruleset.imported`、`rules.rolled_back`；手工编辑继续记录 `rules.updated`。

### 1.5 接口与界面

- 新增/扩展离线 API（均沿用本机回环、Host/Origin 校验与 HttpOnly 会话保护）：

| 方法 | 路径 | 作用 |
| --- | --- | --- |
| `GET` | `/api/projects/{id}/rules/history` | 查询当前规则版本与历史 |
| `POST` | `/api/projects/{id}/rules/export` | 导出规则包 JSON（只读，不增加规则版本） |
| `POST` | `/api/projects/{id}/rules/import-preview` | 校验规则包并预览差异/冲突/命中变化 |
| `POST` | `/api/projects/{id}/rules/import` | 确认导入并生成新版本 |
| `POST` | `/api/projects/{id}/rules/rollback` | 回滚到指定历史版本并生成新版本 |

- `PUT /api/projects/{id}/rules` 兼容原有字段并支持新的内置规则启停、自定义规则启停/分类字段。
- CLI 新增 `rules` 子命令族（历史、导出、预览、导入、回滚），并与 Web 使用同一仓储层和审计规则。
- 前端“识别规则”页新增“规则包与版本”工作区：按分类查看与勾选内置规则并保存、填写包元数据并下载 JSON、选择本地 JSON 文件后自动预览、切换合并/替换模式、确认导入、查看规则变更/命中影响与冲突、查看历史并回滚。
- 前端类型检查、Vite 生产构建通过；已重新生成 `app/ui/dist`，无需 Node 即可由启动器直接提供页面。

## 2. 主要变更文件

| 范围 | 文件 |
| --- | --- |
| 规则领域 | `app/src/offline_mask/domain/rules.py`、`rule_dsl.py`、`contracts.py`、`policy.py`、新增 `ruleset.py` |
| 加密持久化与导出 | `app/src/offline_mask/vault/store.py`、`persistence.py`、`serialize.py`、`export.py` |
| 接口与命令行 | `app/src/offline_mask/web/app.py`、`app/src/offline_mask/cli.py` |
| 规则工作台 | `app/ui/src/types.ts`、`api.ts`、`App.tsx`、`components/AdvancedRulesPanel.tsx`、`RulesWorkspace.tsx`、新增 `RulesetManager.tsx`、`styles.css` |
| 构建产物 | `app/ui/dist/index.html`、`dist/assets/index-B6pLPr2t.css`、`dist/assets/index-ColPTcvJ.js` |
| 回归测试 | 新增 `app/tests/test_ruleset_management.py` |

## 3. 验证记录（2026-12-25 本机）

### 3.1 自动化测试

```powershell
cd D:\test\craft_anything\app
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONPATH='src'
python -X utf8 -m pytest -q -p no:cacheprovider
```

- 全量：**72 passed，5 skipped，0 failed**（其中新增 7 个规则库管理测试；原 65 个通过 + 新 7 个；跳过项为既有需特定外部条件测试）。
- 新增测试覆盖：规范化/校验、内置目录与启停、规则包校验和校验与篡改拒绝、合并/替换/冲突、白名单合并、自动命中预览与重建、人工标注保留、版本历史/回滚/持久化、导出报告规则快照与审计脱敏、HTTP 全链路、CLI 子命令。
- 仅有既有第三方弃用/迁移提示（Starlette TestClient 对 httpx 的提示、fitz 迁移到 pymupdf 的提示），不影响结果。

### 3.2 前端构建

```powershell
cd D:\test\craft_anything\app\ui
npm run build
```

- `tsc -b && vite build` 成功，42 modules；输出 `dist/assets/index-ColPTcvJ.js`（378.86 kB，gzip 114.34 kB）与 `dist/assets/index-B6pLPr2t.css`（99.43 kB）。

### 3.3 真实浏览器验收

使用随应用启动器启动的全新临时数据目录与本机 Chrome 无头模式（CDP），通过真实页面交互完成并通过：

1. 在欢迎页创建虚构项目，切换到“识别规则”，确认规则库管理区域渲染、初始规则版本 `v0`。
2. 通过本机 API 写入一条示例自定义规则后刷新页面，确认加密持久化数据加载（规则版本 `v1`）。
3. 在界面取消勾选内置“邮箱”规则并点击“保存启停并重新识别”，确认提示保存为 `v2`、接口返回 `disabled_builtin` 包含 `builtin:email`、其它规则仍按目录状态显示。
4. 在界面填写规则包信息并点击下载，确认浏览器实际下载 `it_audit_basic-2.0.0.ruleset.json`，校验和格式正确，导出未改变规则版本。
5. 构造未携带校验和的 `v2.1.0` 候选包（保留原规则并新增一条“发票编号”自定义规则），经真实文件选择控件上传；预览显示“未携带校验和，已重新计算”“新增 1 / 不变 1 / 更新 0 / 移除 0”，无冲突，确认导入后版本 `v3`，来源规则包显示 `it_audit_basic@2.1.0`、`merge`、`checksumVerified=false`，历史为 `v3,v2,v1`。
6. 刷新浏览器确认 `v3`、导入来源与历史仍在密文中持久化。
7. 在版本历史点击回滚到 `v1`，确认提示生成 `v4`，自定义规则恢复为仅原一条、被停用的邮箱规则恢复启用、规则包来源清空，历史为 `v4,v3,v2,v1` 且 `v1` 仍保留可回滚。

验收覆盖了界面真实交互、真实浏览器下载、本机 API 状态和重载持久化；验收脚本位于会话临时目录，不纳入项目源码。

## 4. 当前边界与后续事项

本轮完成的是**规则库管理基础设施**，不把以下尚未实现的能力宣称为已完成：

- **不是行业规则包内容交付**：当前只提供通用内置规则目录与规则包容器，未在本轮编写 IT 审计、财务、工程、法律等行业规则内容库或行业配置包。
- **不是数字签名/信任体系**：现有校验和只能验证包内容是否与自身声明一致，无法证明发布者身份；来源签名、证书链、包依赖/版本兼容矩阵、市场分发和自动升级留待后续。
- **不是多包并存依赖解析器**：项目同一时刻记录最近导入来源；合并导入后来源元数据表示该次导入包，手工修改通过 `modified` 标记，不支持同时声明多个包版本约束。
- **内置规则仍随程序发布**：内置规则的更新依赖应用版本，不通过规则包热更新；规则包只交换自定义规则和白名单。扩展/统计 NER 开关与内置规则启停不会被导入包改写（回滚会恢复快照中的开关）。
- **无账号、订阅、授权与云端更新服务**：保持纯本地与离线；若未来商业化，可在现有规则包格式和来源元数据之上扩展签名与离线授权。
- **历史保留上限**：仅保留最近 50 个版本；更早版本被新快照挤出后无法回滚。
- **基础便携包不等于带签名安装器或全量 OCR 包**：现已提供 PyInstaller onedir 基础版供本机离线使用；未制作 MSI/安装向导、代码签名、自动更新器或独立 OCR 组件包。源码日常开发运行仍依赖本机 Python 环境。

## 5. 使用提示

- 修改内置规则启停后，点击“保存启停并重新识别”才会生成新版本并重建命中。
- 合并导入适合叠加新规则；同标识改定义时请使用“替换”模式，或修改规则标识后再合并。
- 规则包校验和用于完整性检查，不替代来源签名；从未知来源获得 JSON 时仍应在预览中核对规则、冲突和命中影响后再确认导入。
- 需要稳定回退点时，可先导出一份规则包留档；回滚依赖本机加密项目内的历史快照。

## 6. 后续补齐：基础离线性便携包（已验证）

### 6.1 交付与入口

- `app/packaging/docmask-basic.spec`：PyInstaller 6.22.3 的 onedir 构建规格；`app/packaging/portable_entry.py` 提供 GUI、CLI 与内部 Office COM 子进程的统一入口；`app/packaging/build_portable.ps1` 负责测试/前端构建（默认）、打包、复制说明与生成 ZIP。
- `app/launcher.py` 在冻结模式下区分随包只读资源（`_internal`）与可写数据目录（exe 同级 `data`）；`app/src/offline_mask/engines/legacy.py` 新增 `_worker_command`，将旧格式转换/Office 预览的 worker 调用改为冻结入口 `__office_worker__`，源码模式保持原行为。
- 产物：`app/dist/docmask-basic/`（775 个文件，117,056,098 字节，约 111.63 MiB）与 `app/dist/docmask-basic-0.2.0-windows-x64-portable.zip`（59,270,974 字节，约 56.53 MiB；SHA-256 `63e0f337c359f8591a87c4db64772201f916b2fd265333f35b53f6146cd3e74a`）。`app/dist`、`app/build` 为构建产物，不是源码依赖。

### 6.2 基础包边界

- 包内含：现代文档格式/文本/表格/可搜索 PDF 脱敏引擎、密码学持久化、规则库管理界面、CLI、显式标签启发式、随包约 55 KB 的本地线性统计人名/机构模型、Office 子进程入口。
- 基础包不含 OCR：`rapidocr-onnxruntime`、`onnxruntime`、`opencv-python`、`numpy` 等未打入；依赖 OCR 的扫描 PDF、内嵌位图/图片识别不在基础包能力内，需完整 Python 环境或后续独立 OCR 组件。界面仍会展示产品声明的格式总表，不能据此把基础包误认为含扫描 OCR。
- 亦过滤 PyMuPDF wheel 中未使用的版面分析 ONNX 资源、C 头文件/静态库与可选 ICU/OpenGL 大 DLL，保留核心 PDF 解析/渲染/redaction 所需运行文件。
- 本机安装桌面 Office 时旧格式转换与 Office 版式预览可用；无 Office 时相关分支提示不可用。未签名、未附公开发行许可证与第三方声明；对外分发前须处理 PyMuPDF 等依赖许可。

### 6.3 验证结果

- 后端回归：`81 passed, 5 skipped`（Windows，默认跳过 5 项 Office 可选集成）；新增冻结/源码 Office worker 命令契约测试。前端 `tsc -b && vite build` 成功。
- 冻结 CLI：仅用包内 exe（无 Python on PATH）对合成 TXT/XLSX/DOCX/PDF 批量脱敏，`done=4, failed=0, hits=7`；逐份核对导出保留对应版式/文本、敏感原值被别名替代、无效 Luhn 银行卡按规则保留。ZIP 解压到新临时目录后，`--help` 可用、健康检查 `ok`、首页与静态资源 HTTP 200。
- 冻结 GUI API：极简环境变量下完成建项目、4 类文件上传与预览、7 处别名导出、映射与代号还原 2 项，全部通过。
- 冻结 GUI 真实 Chrome：规则启停→导出→未签名候选预览→合并导入→刷新恢复→回滚全链路通过，证据为临时目录 `craft_ruleset_ui_0p8wha_m`。
- 冻结 Office：COM 预览生成 142,072 字节 PDF；合成旧 `.doc` 经冻结 CLI 转为 `.docx` 并脱敏成功（约 5.76 s）。测试文件均为虚构。
- 轻量实测：冻结包启动至健康接口约 2.64–4.08 s，空闲 2 秒进程树 RSS 约 101.3–101.8 MiB。数据来自本次本机测量，不代表其它硬件。

### 6.4 仍待后续

- 独立 OCR 组件与按需安装/校验机制、签名更新通道、MSI/安装向导、代码签名与许可证清单；以及 `docs/upgrade.md` 中未纳入本轮的行业规则内容、发布者数字签名与多包依赖解析。轻量包未开展真实大文档 OCR 峰值内存基准，因为该能力不在基础包内。
