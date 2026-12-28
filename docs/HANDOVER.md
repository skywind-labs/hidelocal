# 离线文档脱敏工作台 · 跨电脑交接文档

整理日期：2026-12-25（完整优化包与保证增强交付后更新）  
原工作区：`D:\test\craft_anything`  
当前阶段：P0、P1、M1/M2、轻量优化包与打工人效包均已落地；**用户指定的「推荐的首轮完整优化包」与「保证增强深化」已按可验证范围在原电脑完成增量实现与测试**。第 6 节保留已交付范围与仍未覆盖的真实边界，后续可继续深化。项目**没有 Git 仓库/提交历史**，以下文件集合就是当前可继续开发的状态。

> 重要：**不要直接拷贝整个 `D:\test\craft_anything`**。工作区根目录里还有与项目无关的大文件、网络诊断脚本和日志；运行数据、缓存、历史验收输出也不需要随项目迁移。建议把交接内容放到独立目录或压缩包再传输。

## 1. 新电脑需要拷贝什么

建议目标目录结构保持为：

```text
offline-docmask/
├─ docs/
│  ├─ HANDOVER.md                   本交接文档
│  ├─ analysis.md                   原始需求/技术分析
│  ├─ design.md                     目录与架构设计
│  └─ full-implementation-plan.md   分阶段实施计划
└─ app/
   ├─ README.md                     当前能力、启动方式、边界
   ├─ VERIFICATION.md               分轮验证记录与证据索引
   ├─ launcher.py / docmask.py      图形界面本机启动器 / 本地 CLI
   ├─ start.bat / start.ps1         一键启动脚本
   ├─ requirements.txt               Python 直接依赖
   ├─ pyproject.toml                包元数据与 pytest 配置
   ├─ src/offline_mask/             全部后端源码，含 NER 模型权重 JSON
   ├─ ui/                           前端源码、构建产物和锁文件
   ├─ tests/                        后端/接口/合成夹具回归
   ├─ scripts/                      演示文件生成、NER 训练、验收辅助脚本
   ├─ fixtures/demo/                3 个虚构演示文件
   └─ artifacts/                    可选：历史验收截图、日志与合成样本
```

### 1.1 必须拷贝（最小可运行、可继续开发集合）

| 原位置 | 拷到新电脑 | 内容/作用 | 大小（原机实测，约） |
|---|---|---|---:|
| `docs\` | `<目标>\docs\` | 本交接文档、架构/设计/实施计划 | 约 0.15 MB |
| `app\src\` | `<目标>\app\src\` | 全部后端、格式引擎、加密仓库、规则、符号模型；**必须包含** `src\offline_mask\detectors\stat_ner_model.json` | 小于 1 MB |
| `app\ui\src\`、`app\ui\public\`、`app\ui\dist\` | `<目标>\app\ui\` 对应目录 | 前端源码与已构建静态界面；`dist\index.html` 是启动器必需项 | 约 0.8 MB |
| `app\ui\index.html`、`package.json`、`package-lock.json`、`tsconfig.json`、`vite.config.ts` | `<目标>\app\ui\` | 重新类型检查和构建所需 | 小于 0.1 MB |
| `app\tests\` | `<目标>\app\tests\` | 回归测试、测试夹具；跳过 `__pycache__` | 约 1 MB |
| `app\scripts\` | `<目标>\app\scripts\` | 演示夹具、本地 NER 离线重训脚本、UI 验收辅助脚本 | 约 0.1 MB |
| `app\fixtures\demo\` | `<目标>\app\fixtures\demo\` | 3 个完全虚构的 PDF/DOCX/XLSX 演示材料 | 约 0.05 MB |
| `app\docmask.py`、`app\launcher.py`、`app\start.bat`、`app\start.ps1`、`app\requirements.txt`、`app\pyproject.toml`、`app\README.md`、`app\VERIFICATION.md` | `<目标>\app\` | 启动、依赖、说明与验证记录 | 小于 0.1 MB |

以上核心源码/文档合计约 **3 MB**（不含可选的 `node_modules` 与 `artifacts`）。复制后不要把 `src`、`ui`、`tests` 等目录之间的相对位置打乱；`launcher.py` 使用自身所在目录定位 `src` 与 `ui\dist`，不依赖原来的 `D:` 盘路径。

### 1.2 建议带上（继续做前端修改、离线重建）

| 原位置 | 是否必带 | 说明 |
|---|---|---|
| `app\ui\node_modules\` | 建议 | 约 **63.5 MB**。当前机器为 Windows x64，已装好本地 React/Vite/TypeScript 依赖。带上后新电脑可直接 `npm run build` / `npm run typecheck`，无需先访问 npm。若只运行、不改前端，可不带。建议用 ZIP 或 `robocopy /E` 复制，保留目录结构。 |
| `app\ui\package-lock.json` | 必须（若自己装前端依赖） | 约 61 KB。新电脑从 registry 重装时用 `npm ci`，避免依赖漂移。 |
| `app\artifacts\` | 可选 | 约 **23.4 MB**，是历史轮次的截图、合成夹具、验证日志及少数合成测试输出。**运行和构建都不需要它**；需要回看证据或运行 `scripts\verify_ui_artifacts.py` 时再带。优先只挑 `*.png`、`*.json` 证据或 `e2e-final`、`e2e-p1`；无需带各 `*-data` 合成测试仓库。 |

### 1.3 明确不要拷贝

| 不拷贝项 | 原因 |
|---|---|
| 工作区根目录的 `_dyn\`、`localmask-26.12.19-windows-x64-zh-CN.exe`（约 1 GB）、`collect-towngas-network.ps1`、`run-towngas-diagnostics.cmd`、`network-diag-hotspot-baseline-*.log` | 与本脱敏工作台源码无关，且体积大；不要将整个工作区根目录打包。 |
| `app\data\` 及其下 `runtime\`、`vault\` | 运行时私有数据。当前 `app\data\runtime` 为空，没有需要迁移的业务项目。详见第 4 节。 |
| `app\artifacts\` 下的 `*-data*` 等合成仓库 | 可再生成的测试状态，不是源码或依赖。 |
| `app\.pytest_cache\`、任意 `__pycache__\`、`app\ui\tsconfig.tsbuildinfo`、临时日志 | 本机缓存/临时产物；新机自动重建。`artifacts\*.log` 仅属历史证据。 |
| Python 安装目录（如 `D:\SoftwareInstall\anaconda202506`） | 不具可搬移性；在新机新建虚拟环境并按 `requirements.txt` 安装。 |

### 1.4 一个可直接执行的复制示例

在**原电脑** PowerShell 中执行，目标可改成实际 U 盘/共享目录：

```powershell
$Src = 'D:\test\craft_anything'
$Dst = 'E:\transfer\offline-docmask'

New-Item -ItemType Directory -Force "$Dst\app\ui" | Out-Null
Copy-Item "$Src\docs" "$Dst\docs" -Recurse -Force
robocopy "$Src\app\src" "$Dst\app\src" /E /XD __pycache__
robocopy "$Src\app\ui\src" "$Dst\app\ui\src" /E /XD __pycache__
Copy-Item "$Src\app\ui\public" "$Dst\app\ui\public" -Recurse -Force
Copy-Item "$Src\app\ui\dist" "$Dst\app\ui\dist" -Recurse -Force
Get-ChildItem "$Src\app\ui" -File | Where-Object Name -in @('index.html','package.json','package-lock.json','tsconfig.json','vite.config.ts') | Copy-Item -Destination "$Dst\app\ui" -Force
robocopy "$Src\app\tests" "$Dst\app\tests" /E /XD __pycache__ .pytest_cache
robocopy "$Src\app\scripts" "$Dst\app\scripts" /E /XD __pycache__
robocopy "$Src\app\fixtures" "$Dst\app\fixtures" /E
Get-ChildItem "$Src\app" -File | Where-Object Name -in @('docmask.py','launcher.py','start.bat','start.ps1','requirements.txt','pyproject.toml','README.md','VERIFICATION.md') | Copy-Item -Destination "$Dst\app" -Force

# 可选：离线重建前端所需依赖（同一 Windows x64 架构）
# robocopy "$Src\app\ui\node_modules" "$Dst\app\ui\node_modules" /E

# 可选：历史验收证据（体积较小，可按需）
# robocopy "$Src\app\artifacts" "$Dst\app\artifacts" /E
```

传输结束后建议核对文件数与总大小，或对压缩包计算 SHA-256。`Copy-Item` 不会复制隐藏的 `.git`（当前也不存在）；无需迁移 Git 状态。

## 2. 新电脑环境准备

### 2.1 已验证环境

- 操作系统：Windows（原机实际验证）；旧 Office 转换、Office 原版式预览依赖本机桌面 Microsoft Office + PowerShell COM 自动化，只有在需要这些能力时才安装。
- Python：README 要求 3.11+；原机实际运行为 **Python 3.13.5**。本次未在 macOS/Linux 上验证，建议新电脑同样用 Windows。
- Node.js：原机 **v24.19.0 / npm 11.17.0**，仅前端重建时需要；日常启动已带 `ui\dist`，不需要 Node。
- 运行时完全在本机回环 `127.0.0.1` 提供服务；不调用云端 API、不收集遥测。安装 Python/npm 依赖属于开发环境准备。

### 2.2 安装 Python 依赖

在新电脑 PowerShell 中：

```powershell
cd E:\transfer\offline-docmask\app
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

如果新电脑离线：先在能联网的 Windows x64 机器上（尽量与目标机 Python 版本/架构一致）执行 `python -m pip download -r app\requirements.txt -d wheelhouse`，把 `wheelhouse` 一起带过去，然后：

```powershell
python -m pip install --no-index --find-links E:\transfer\wheelhouse -r requirements.txt
```

这次交接没有预先生成 `wheelhouse` 或独立安装包，需要按目标机网络情况准备。Python 依赖不要在电脑之间直接拷贝虚拟环境目录。

原机实测的关键包元数据版本（供排查；`requirements.txt` 使用的是兼容范围，不是完全锁死版本）：

```text
fastapi 0.168.4, uvicorn 0.58.0, pydantic 2.10.3, python-multipart 0.0.37
PyMuPDF 元数据版本 2.2, python-docx 1.2.0, openpyxl 3.1.5, lxml 5.3.0
regex 2024.11.6, cryptography 44.0.1, Pillow 13.0.0
rapidocr-onnxruntime 1.2.3, onnxruntime 1.32.0, numpy 2.1.3
pywin32 308, pytest 8.3.4, httpx 0.28.1
```

### 2.3 前端依赖

- **只运行/只改后端**：`app\ui\dist` 已存在即可，无需执行 npm。
- **会改前端、且已经复制了 `ui\node_modules`**：进入 `app\ui` 后可直接 `npm run typecheck`、`npm run build`。
- **没有复制 `ui\node_modules`**：在 `app\ui` 执行 `npm ci`（依据 `package-lock.json`），或从原机带完整 `node_modules`。新环境无网络时需准备 npm 离线缓存。

## 3. 启动与交接自检

```powershell
cd E:\transfer\offline-docmask\app
.\.venv\Scripts\Activate.ps1
python launcher.py --port 8765 --data-dir .\data
```

- 默认只绑定 `127.0.0.1`。启动器会打开默认浏览器，终端同时打印带一次性令牌的本机地址；如果自动打开失败，复制终端中 `http://127.0.0.1:8765/#token=...` 到浏览器。
- 不需要自动开浏览器时加 `--no-open`。端口占用时换 `--port`。首次启动会自动创建 `data\runtime` 等目录。
- 也可以 `.\start.ps1` / `.\start.bat`，前提是 `python` 指向已装好依赖的环境（激活 venv 后运行最稳）。
- 合成演示材料在 `app\fixtures\demo\`，可用于新机人工走一遍导入→审阅→导出→还原。均为虚构数据。

基础回归：

```powershell
python -X utf8 -m pytest -o addopts='' -q --disable-warnings
```

最近一次默认离线全量结果（2026-12-25 完整优化包与保证增强交付后）：**65 passed，5 skipped，2 warnings，约 131 秒**。5 条 skipped 是默认未启用的桌面 Office 集成测试，不代表失败；未安装 Office 的新电脑同样会跳过。需要验证旧 DOC/RTF/XLS/PPT 转换或 Office 版式预览时，安装本机桌面 Office 后按测试文件内的环境变量开关单独启用（例如 `OFFLINE_MASK_TEST_OFFICE=1`、`OFFLINE_MASK_OFFICE_PREVIEW=1`）。**本轮已在原机显式启用相关集成并全部通过（11 passed）**，证明本机 Word/Excel/PowerPoint COM 可用。

前端重建检查：

```powershell
cd E:\transfer\offline-docmask\app\ui
npm run typecheck
npm run build
```

### 3.1 本次在原电脑完成的优化包（2026-12-25）

本轮在既有 P0/P1/M1/M2 模块上做增量优化，未重写已跑通的 P0 模块，仍只绑定本机回环 `127.0.0.1`，无外网请求、无云端 API：

- **轻量优化包 — 脱敏效果对照与导出前复检**：审阅区新增「正文预览 / 前后对照 / 原版式预览」切换；对照面板实时按当前勾选、单条处理模式和全局代号计算左右文本，保留原文会明确标注，并提示导出后外部 AI 实际看到的文本与风险。审阅命中清单支持按「全部 / 自动 / 手动 / 已采用 / 保留原文」筛选，可快速定位未处理项；导出前服务端生成结构化 `report`（替换、保留、部分遮蔽、完全掩码、删除、人工补标及逐文件提示），界面展示导出前复检摘要与保留原文风险，已取消命中的原值会继续保留，需人工确认后再发送给外部模型。只读对照和摘要不会改写原件、已有导出、映射或审计。
- **打工人效包 — 本机后台导出任务与进度/协作取消**：新增进程内任务登记（`POST /api/tasks/exports`、`GET /api/tasks/{task_id}`、`POST /api/tasks/{task_id}/cancel`），界面可看到后台导出进度、当前阶段、完成结果和取消入口；任务元数据保存到本机私有状态，重启后保留有限终态历史，未完成的任务提示在上一进程中断且可重新发起。成功导出带复检结果；失败或取消不发布半成品，历史导出不被覆盖。取消仍为协作式，不会抢占正在执行的单次 OCR/XML 底层调用。
- **回归与真实验收**：新增 `app/tests/test_efficiency_optimizations.py` 3 项，覆盖只读预览、导出摘要/保留风险、任务创建/取消/失败重试/重启恢复；默认离线全量回归 **60 passed，5 skipped，2 warnings in 128.09s**。前端 `npm run typecheck`、`npm run build` 成功；使用隔离数据目录及真实 Chromium 走通「导入虚构 TXT → 对照视图 → 取消一条并筛选保留原文 → 导出 → 查看复检摘要与任务历史 → 还原外部回复」，资源来源仅本机回环。截图与说明见 `app\artifacts\ego-optimization\01-review-compare.png`、`02-retained-risk.png`、`03-export-report-restore.png`；详细记录见 `app\VERIFICATION.md` 的「优化包增量」章节。
- **交付边界**：对照、复检摘要与风险提示是辅助复核，不会自动替用户判断业务可公开性；如果保留原文命中，脱敏副本仍可能含敏感信息，发送前须由人工确认。后台任务为单进程内任务登记，不提供跨进程队列、恢复运行中的任务或抢占底层 OCR/XML 调用。

### 3.2 本次继续在原电脑完成的完整优化与保真增强（2026-12-25）

- **推荐的首轮完整优化包（受控范围）**：保留并验证本机 Word/Excel/PowerPoint 桌面 Office 全链路；DOCX 在已有 OCR 审阅基础上新增项目级「原位像素擦除」，仅对 OCR 成功且引用简单的安全位图重绘代号并重编码，复杂载体仍清理/提示；PPTX 同步支持受控原位位图，继续保留可编辑文本段落和表格段落，避免整部件删除后丢失全部简单配图；显式标签弱识别扩展 **职位/关系**（如职位、职务、岗位、亲属关系、与甲方关系），仍默认关闭、保守过滤并由人工确认；导出前风险摘要、保留原文告警、逐命中批注与文件级还原继续由既有入口提供。新增核心测试 `app/tests/test_embedded_media_inplace.py`、扩展 `app/tests/test_label_ner.py`。
- **保证增强深化（已交付的可测部分）**：本机桌面 Office 适配与版式预览实测通过；对导出后的 DOCX/PPTX 做结构校验、禁用载体检查、原文残留扫描，并重新解码/OCR 内嵌位图复检代号；可选 OCR 位图只在白名单条件下原位保留，重编码去除附属元数据；任务取消沿用上下文安全点协作取消并保持不发布半成品；离线 Vault、加密映射、批量还原与既有对抗性/限额测试继续全量回归。对应渲染细节见 `app/VERIFICATION.md` 的「完整优化包与保真增强增量」章节。
- **本轮回归证据**：默认离线全量 **65 passed, 5 skipped, 2 warnings in 130.88s**；显式桌面 Office 集成 **11 passed, 2 warnings in 70.34s**；前端 `npm run typecheck && npm run build` 成功（`index-R5NyLq0t.js` / `index-C7mIFjeJ.css`）；真实 Chromium 冒烟在导出页确认策略文案、切换「原位像素擦除」后收到状态提示并回读项目策略为 `redact`，截图 `app/artifacts/fullopt-ui-smoke/01-policy-strip.png`、`02-policy-redact.png`。
- **仍未达到的边界**：XLSX 图片/绘图仍整移除而未原位擦除；Office 图表/EMF/SVG/SmartArt/音视频/嵌入对象未完整识别，复杂位图不保证原位保留；职位/关系是确定性标签规则而非统计 NER，未做跨行/简称/嵌套机构深度解析或真实业务数据评估；批注仍是应用内审阅备注，未回写原生 Office 批注；PPTX 被编辑段落仍会压平为首个 run 样式；OCR 旋转/低清/手写、任务抢占、密钥轮换、模糊测试与离线 wheelhouse 属后续可选深化，不宣称已经完成。

## 4. 关于 `data`、DPAPI 与已有项目迁移

原机 `app\data\runtime` 为空，因此本次交接按**源码/合成夹具/验证产物**迁移即可。不要把 `app\data` 当源码拷贝，也不要把 `app\artifacts\*-data*` 混入新环境。

后续如果原机产生了真实业务项目，需要注意：

- 项目密文和原件封存在 `data\vault`，原始格式采用 AES-256-GCM；Windows 下 `master.key` 用当前用户的 **DPAPI（`CryptProtectData`，默认 CurrentUser 范围）** 包装。它绑定原 Windows 用户/机器保护上下文，直接复制 `vault` 到另一台电脑或另一个 Windows 用户通常无法解开，不能当作可搬移备份。
- 现有实现没有提供经过验证的“跨机器迁移加密项目/主密钥”一键导出包。最稳妥的是在新机从原始材料重新导入；已经生成的脱敏副本和私有映射表只按业务需要单独保管，私有映射 JSON 属于高敏感还原材料。
- 复制源码、说明、合成 fixtures 和公开测试产物不含业务密钥；真正敏感的是用户导入的原件、Vault、映射和导出副本。

## 5. 续接开发时先看哪里

1. `app\README.md`：当前已实现能力、启动、边界。
2. `app\VERIFICATION.md`：从第 15～18 轮附近看历史增量与测试证据；本次优化包见「优化包增量」章节；最新状态以源码和最近测试为准。
3. `docs\design.md`、`docs\analysis.md`、`docs\full-implementation-plan.md`：最初设计与计划，部分历史限制可能已被后续轮次覆盖。
4. 核心入口：
   - 启动器/本机鉴权：`app\launcher.py`、`app\src\offline_mask\web\app.py`、`session.py`
   - 规则与检测：`app\src\offline_mask\domain\{rules,rule_dsl,policy}.py`、`app\src\offline_mask\detectors\`
   - 格式引擎：`app\src\offline_mask\engines\{pdf,docx,xlsx,pptx,image,text,legacy,preview}.py`
   - 加密仓库、导出、还原：`app\src\offline_mask\vault\`
   - 前端：`app\ui\src\App.tsx` 及 `components\`
5. 本轮完成的可选本地 NER：模型权重在 `src\offline_mask\detectors\stat_ner_model.json`（约 55 KB，运行时仅 Python 标准库），训练脚本 `scripts\train_local_stat_ner.py` 使用合成语料；相关测试 `tests\test_stat_ner.py`。新电脑只要完整复制 `src` 就包含权重。

## 6. 后续加强诉求：本轮已交付范围与剩余深化

用户 2026-12-25 先要求在当前电脑完成「轻量优化包」和「打工人效包」；随后又明确要求**「推荐的首轮完整优化包」和「保证增强深化」也在当前机器上实现**。两项已按可验证范围完成原机增量实现，结果见 3.2 与 `app/VERIFICATION.md`；下面保留原始诉求及状态标注，新电脑接手时继续按独立轮次深化，不重写已验收的 P0 链路。全程仍保持离线、本机处理、不接云端 API。

### 6.1 推荐的首轮完整优化包（本轮实现：桌面 Office 复验、受控原位位图、职位/关系标签、策略 UI；其余为后续深化）

建议目标是把「可用」推进到「复杂真实材料下可审计地稳用」：

1. **桌面 Office 全链路复验与兼容性矩阵 — 已在本机验证**：Word/Excel/PowerPoint COM 可用；显式开启 `OFFLINE_MASK_TEST_OFFICE=1` / `OFFLINE_MASK_OFFICE_PREVIEW=1` 后相关集成 11 项全通过。新机器仍需按本机 Office 版本重跑；缺 Office 的回退沿用既有错误提示。
2. **Office 与复杂载体的保真和安全增强 — 部分交付，继续深化**：DOCX/PPTX 已支持受控原位像素擦除、PPTX 多 run 基线及导出后 OCR/结构复检；XLSX、复杂图片、图表/EMF/SVG/SmartArt/音视频/嵌入对象仍按安全策略清理或降级提示，完整视觉识别尚未实现。
3. **更强本地语义识别 — 部分交付，继续深化**：标签弱识别已扩展职位/关系，地址已有；统计 NER 仍只覆盖人名/机构（可选、合成语料训练）。跨行/简称/嵌套机构、可解释统计置信度与真实业务域标注评估尚未完成。
4. **审阅与还原体验完善 — 基础已具备，继续深化**：逐命中审阅批注、导出前风险摘要、只读对照、文件级还原及批量粘贴/文件还原已具备；尚未实现导出修订可选差异对比和原生 Office/PDF 批注回写。
5. **真实桌面与回归验收 — 已补本轮证据**：完成桌面 Office 集成、65 项离线回归、前端构建和策略开关真实 Chromium 冒烟；不是所有 Office 格式的“每个导出再下载回读”全矩阵，后续可继续补。

### 6.2 保证增强深化（已交付部分实测；其余保留为后续打包/研究项）

建议面向长期可靠性、保真度和安全边界继续深化：

1. **保真深化 — 部分交付**：PPTX 多 run 混合格式/表格段已具备基线；原位位图仅限简单安全位图，被编辑段落仍会压平到首个 run 样式；旧 `.ppt` 经 Office 转换后的母版/动画/备注保真尚未增强。
2. **OCR 与视觉鲁棒性 — 基础已有，继续深化**：沿用扫描 PDF/图片 OCR 限额、缓存与导出后二次 OCR 复检，并新增 DOCX/PPTX 原位位图复检；旋转、裁切、半透明、印章、低清和手写的鲁棒性未完成专项评估。
3. **本机任务中心深化 — 基础已有，继续深化**：导出任务在进程内有进度/协作取消/失败重试/有限终态重启恢复；跨进程崩溃续跑、暂停恢复、底层调用抢占与每项目隔离配额未实现。
4. **密钥与持久化安全深化 — 未新增迁移方案**：继续沿用 AES-256-GCM + Windows DPAPI 与加密映射；密钥轮换、可搬移受控备份、跨机/跨用户迁移未实现，仍需在新机重新导入原件。
5. **对抗性与资源安全 — 基础已有，继续深化**：既有危险正则/宏/外部关系/资源限额与原型安全校验继续回归；尚未形成系统化模糊测试语料库和新一轮压缩炸弹专项审计。
6. **可维护发布 — 未完成离线打包**：仍无 Git 仓库；依赖固定版本、离线 wheelhouse/npm 缓存与一键跨机打包尚未制作，本轮只更新源码、测试与交接文档。

两项诉求的共同约束不变：全程离线、本机处理、不接云端 API；所有增强以不破坏已通过回归的 P0 文件导入、识别、人工校对、脱敏导出与代号还原为前提。
