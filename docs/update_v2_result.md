# 隐文 LOCAL · update v2 开发交付与验证报告

> **日期：** 2026-12-31
> **依据：** [update v2.md](./update%20v2.md)
> **范围：** 阶段 1–3 的落地实现，以及阶段 4 的**合成语料**回归；阶段 5 Engine、阶段 6 开源、阶段 7 API/Audit 按原文档暂缓。
> **数据声明：** 本轮没有收到可使用的真实授权业务文档。所有质量数字与端到端演示均来自人工构造样例，不代表真实业务环境中的召回率或绝对安全。

## 1. 交付结论

| 文档阶段 | 状态 | 本轮结果 |
|---|---|---|
| 阶段 0：基线确认 | 已完成 | 复核原有 25 个测试文件 / 90 条收集用例的基线，保留旧接口兼容路径。 |
| 阶段 1：中文敏感信息识别整改 | 已实现 | 统一 20 个产品类别；补齐中文职务、部门、组织、项目名称、人物识别与置信度分流；默认启用中文上下文规则。 |
| 阶段 2：Desktop 2.0 三步 UI | 已实现 | 新的三步主流程、服务端类别统计、待确认队列、单条/批量审阅、别名、对比预览、撤销/重做。 |
| 阶段 3：导出安全门与复检 | 已实现（边界见 §6） | 导出前阻断门、类别关闭后的如实保留、导出后重解析与确定性残留核对、`report_version: 2`、保守安全结论。 |
| 阶段 4：真实语料与质量收尾 | 部分完成 | 建立 46 条正例 + 32 条纯负例的合成回归集并自动评分；**没有真实授权语料，未做真实场景指标**。 |
| 阶段 5：Engine 抽离 | 不在本轮 | 未改动 `vault/` 编排与引擎的边界。 |
| 阶段 6：开源发布准备 | 不在本轮 | 未添加 LICENSE，未做发布合规处置。 |
| 阶段 7：API/Audit | 不在本轮 | 未增加 `/api/v1`、API Key、限流或 AI 数据安全审计。 |

## 2. 实际完成的改动

### 2.1 统一类别、置信度与审阅状态

- 新增 `src/offline_mask/domain/categories.py`，由服务端统一维护 20 个类别：人员信息、职务信息、部门信息、组织机构、项目名称、手机号、固定电话、身份证号、邮箱、银行卡号、金额、地址、技术资产、护照号、车牌号、车辆识别码、统一社会信用代码、自定义规则/关键词、手动标注、其他信息。
- 保留内部 label 兼容：旧 Vault 的 `person_name`、`ipv4` 等仍可解密、还原和导出；产品面对外按统一类别计数。
- 加入 `review_level` / `status_for`：高置信→`accepted`；中置信→`pending_review`；低置信→`suggestion`。旧版确定性规则和显式开启的旧模型维持原有默认接受行为，避免打开旧项目时静默改变语义。
- `Project` 新增 `category_selection`；`Hit` 新增置信等级与依据字段；规则配置新增默认开启的 `zh_context`。

### 2.2 中文实体识别与回归集

- 新增 `src/offline_mask/detectors/zh_entities.py` 及外部词典 `config/zh_entities.json`，覆盖五类目标：
  - 中文人物：词典姓名与上下文称谓；
  - 职务：常见职务词典及组织关系上下文；
  - 部门：部门后缀、组织内部语境与边界约束；
  - 组织机构：公司/集团/医院/学校/政府等机构后缀，避免把关系前缀或普通叙述带入；
  - 项目名称：项目/工程/专项等后缀及引导词，过滤短词和纯表头单据。
- 扫描仍复用既有文本单元与去重流程，支持别名一致性、规则 DSL、类别开关、局部白名单和原有脱敏引擎；未绕过任何旧规则或引入新运行时依赖。
- 新增 `scripts/evaluate_zh_entities.py` 与 `config/zh_entities_eval.jsonl`，对合成集逐类计算 Precision / Recall / F1，并报告整句命中与纯负例误报。
- 本轮实测合成集：**TP 102、FP 0、FN 0**；人物、职务、部门、组织、项目五类均为 **1.000 / 1.000 / 1.000**，46 正例整句命中，32 条纯负例零误报。完整输出见 `artifacts/update-v2-zh-eval.md`。
- 上述满分只说明规则在**这批人工构造样例**上自洽，不能外推为真实业务准确率。

### 2.3 三步式审阅 UI

- App 的旧工作台/导出与还原/规则管理仍保留并通过“高级工具”进入；新增 `ui/src/components/ReviewFlowV2.tsx` 作为默认主流程。
- 三步结构：`识别与确认 → 类别选择 → 结果预览与导出`，统一展示总命中、已接受、待确认、已保留、建议复核和文件扫描状态；第三步支持按文件查看原文/脱敏成对结果与调整单条命中。
- **第一步：** 左侧按类别筛选，逐条卡片显示统一类别、置信等级、依据、来源文件与原文上下文；支持单条接受/保留、统一代号编辑、低置信建议复核；按当前类别提供“本类全部接受 / 本类全部保留”。
- **第二步：** 按类别显示总数、已接受、待确认和建议数，可全选/全部关闭/单独切换；关闭类别不会删除历史审阅记录，只是让已接受项不生效；服务端重新计算生效计数；打开类别也不会自动确认其中的待确认项。
- **撤销/重做：** 单条和批量状态变更保存为历史项，通过专用批量恢复接口以原子请求回滚；最多保留 20 步，新操作清空重做栈。导出、保存或其他请求进行时禁用，失败不弹栈。历史只保存在当前页面内存，刷新或切换项目后清空；针对手动标注的变更或包含手动标注的混合批次不进入历史，避免仅凭状态重放造成语义变化。

### 2.4 导出前检查、复扫与报告

- 新增 `src/offline_mask/vault/review_plan.py`：每次从 Vault 重算类别计数、每文件解析覆盖、待确认阻塞、格式边界提醒与 `canExport`。
- 导出前阻断：启用的类别仍有待确认命中，或文件存在未能确认的识别/OCR 区域（报错、跳过 OCR、无法解码等）时拒绝导出；未检查不等于批准导出。
- 类别关闭语义：在预览、实际导出、映射表和安全结论中一致跳过该类别；被关闭类别里的已接受命中计入保留/未替换，不会继续进入替换映射或声称已脱敏。类别提示只属于格式边界（例如隐藏工作表/文档元数据被清除）时不阻断，但报告保留风险说明。
- 导出后：重新用对应引擎解析产物，进行引擎级一致性校验，再做 `_semantic_recheck`：在 NFKC 与空白归一化后比对“已接受原值”的预期出现次数与重解析文本中的出现次数，超过预期则判失败并使整次导出原子失败，不发布半成品；成功后报告逐文件写入 `verification`。
- 导出报告兼容升级：`report_version: 2`，保留原有字段并为前端提供 `verification`；`safeForExternalAI` 收紧为“无保留、确有替换、引擎验证与逐文件复扫均通过”。存在人工保留、关闭类别遗留、覆盖率问题或验证不通过时均为 `false` 并显示风险指引。**它只是保守兼容字段，不再代表绝对安全。**
- 修复前端导出成功提示曾与风险提示矛盾的问题：有风险时改为提示“仍有保留原文的风险项，请人工复核后再决定是否外发”。

### 2.5 API 与数据结构

- 新增项目级接口：`GET /api/projects/{id}/review-plan`、`PUT /api/projects/{id}/categories`、`GET /api/projects/{id}/exports/{exportId}/report`。
- 新增命中审阅接口：`PATCH /api/projects/{id}/hits/{hitId}/review`、`POST /api/projects/{id}/hits/review-batch`、`POST /api/projects/{id}/hits/review-restore`。批量接口上限 5000 条，前端对更大目标自动再分片；恢复接口供本页面撤销/重做，不持久化独立历史表。
- 项目响应增加 `categoryCatalog`、`categorySelection`、`categoryStats`，文件摘要增加 `pendingCount`、`suggestionCount`；旧项目加载时补齐默认类别。Vault 持久化与检测版本升级逻辑同步修改，继续保留旧项目可加载性。
- 导出报告增加 `report_version`、逐文件 `verification.records[].semantic`；manifest 增加相应版本和复核摘要。没有把真实敏感原值写入报告。

## 3. 修改文件清单

**新增（本轮功能）：**

- `config/zh_entities.json`、`config/zh_entities_eval.jsonl`
- `scripts/evaluate_zh_entities.py`
- `src/offline_mask/detectors/zh_entities.py`
- `src/offline_mask/domain/categories.py`
- `src/offline_mask/vault/review_plan.py`
- `tests/test_v2_detectors.py`、`tests/test_v2_review.py`
- `ui/src/components/ReviewFlowV2.tsx`、本报告

**修改：**

- 后端：`domain/contracts.py`、`domain/policy.py`、`domain/rule_dsl.py`、`vault/store.py`、`vault/persistence.py`、`vault/serialize.py`、`vault/export.py`、`web/app.py`
- 前端：`ui/src/App.tsx`、`ui/src/api.ts`、`ui/src/types.ts`、`ui/src/components/Icons.tsx`、`ui/src/styles.css`
- 产物与索引：`ui/dist/index.html`、`ui/dist/assets/index-COGM6ue2.js`、`ui/dist/assets/index-DU-aNkLF.css`、`docs/README.md`
- 工作树中的 `docs/update v2.md`、`docs/update_v1_result.md` 及 README 中既有的 v1 记录是开工前已有内容，不是本轮新增实现。

## 4. 验证记录

| 验证项 | 最终结果 |
|---|---|
| 后端全量 `pytest`（默认跳过条件不满足的 Office/OCR 项） | **120 passed, 5 skipped, 2 warnings in 41.14s**；退出码 0 |
| 测试收集规模 | **125 条**（含默认跳过）；基线为 90 条，v2 新增 35 条参数化/流程用例 |
| v2 定向测试 | 合成识别回归、类别关闭、待确认阻塞与类别确认隔离、单条/批量持久化、撤销重做原子恢复、保守安全报告、复扫失败回滚与重试、未检查区域阻断、空项目边界 |
| 前端 | `npm run typecheck` 与生产构建通过；产物已更新为当前 `index-COGM6ue2.js` / `index-DU-aNkLF.css` |
| Python 编译检查 | `compileall` 通过；`git diff --check` 无错误 |
| 合成集自动评测 | TP 102 / FP 0 / FN 0；五类 P/R/F1 均 1.000；正例整句 46/46；纯负例 0 误报 |
| 本地真实 Chromium 冒烟 | 三步切换、类别关闭与重新开启、待确认手动接受、别名保存、批量接受/保留、预览、安全与不安全导出、撤销/重做、20 步历史上限、刷新后服务端状态保持，均按预期工作 |

**端到端事实摘要：**

- 真实 UI 导入 3 个合成文件（XLSX/DOCX/PDF），初始共 33 处高置信命中，全部为已接受。
- 关闭「身份证号」后生效脱敏降为 29、保留 4；导出报告为存活风险状态 `safeForExternalAI=false`，Toast 不再宣称可安全外发，导出后复检仍完成。
- 重新开启全部类别后生效脱敏 33；导出 3 份副本与报告 `report_version: 2`，报告摘要“可导出的命中已完成替换”且复检通过。
- 单条保留后该文件生效接受 12、保留 1，撤销后恢复 13；批量保留该类别 13 处后撤销/重做恢复一致；刷新后状态仍来自服务端。
- 关闭类别或存在保留项时，UI 与报告都明确提示“对外发送前复核”，未把“已生成文件”表述为内容绝对安全。

**证据与产物：**

- 截图：`artifacts/v2-step1-scan-hits-scrolled.png`、`artifacts/v2-step2-categories-2.png`、`artifacts/v2-step3-preview-2.png`、`artifacts/v2-safe-export-done.png`、`artifacts/v2-unsafe-export-new-toast.png`
- 撤销/重做：`artifacts/v2-batch-controls.png`、`artifacts/v2-batch-retained.png`、`artifacts/v2-undo-single-retained.png`、`artifacts/v2-undo-single-undone.png`、`artifacts/v2-undo-batch-retained.png`、`artifacts/v2-undo-preview-retained.png`、`artifacts/v2-undo-preview-undone.png`
- 浏览器驱动脚本：`artifacts/v2-e2e-round*.mjs`、`artifacts/v2-undo-e2e-round*.mjs`；最终测试日志：`artifacts/update-v2-final-pytest.log`；合成评测报告：`artifacts/update-v2-zh-eval.md`
- 浏览器冒烟使用本机临时测试服务和 `artifacts/v2-undo-e2e-data` 内的合成数据，不接触用户个人文档；验收后停止测试服务，正式使用仍由项目自带启动器托管构建产物。

## 5. 已知局限与未完成项

1. **真实语料缺失（阶段 4 未完整验收）。** 合成集是按规则构造的正负例，可以防明显回归，但无法证明真实合同、简历、公文、扫描件上的泛化；不能把 1.000 的分数用于对外质量承诺。下一步应由业务方提供脱敏授权样本，分别按文件格式、类别、置信度统计漏报/误报与人工工作量。
2. **语义复检不是完整识别器二次推理。** 当前是“重解析 + 已接受原值残留计数 + 引擎一致性校验”的确定性复核，能发现渲染漏替换、格式错位与部分泄漏，但不会重新发现未在首轮命中的新型敏感信息；统计 NER/OCR 语义和疑似残留规则仍需补齐。报告中的 `verification.records[].semantic` 只表示该确定性复扫通过，不表示泛化安全证明。
3. **导出安全状态是保守布尔值。** 文档建议的新状态枚举已在 UI 提示/阻断与报告信息中体现为可读路径，但旧 `safeForExternalAI` 字段为兼容仍保留；任何“检查通过”都不应被解释为绝对无敏感信息。
4. **撤销/重做范围有限。** 只覆盖当前页面内存中的单条/批量状态变更，最多 20 步、刷新/切换项目后清空；别名、手动标注、类别切换与导入不进入历史。后端 `review-restore` 只负责原子恢复给定状态，不提供可审计的全局撤销栈。
5. **旧能力的边界保持原样。** 默认未安装/未满足条件的 OCR、旧格式 Office COM 测试本轮按环境跳过；原有引擎的格式边界提示仍可能存在，故没有被报告成“全面解析成功”。中文上下文规则使用外部词典与确定性模式，词典外新实体、别名和隐晦表达仍需真实语料迭代。
6. **阶段 5–7 明确未做。** 没有独立 Engine 包、没有 `/api/v1`/API Key/限流、没有 AI 数据安全审计、没有许可证。这是按 update v2 的分阶段路线主动保持范围，不是本轮回归。

## 6. 下一阶段建议

1. 首先建立经授权的真实业务小集（按格式、类别分层抽样）与误报/漏报复核流程，冻结评测脚本，再调整词典和阈值；禁止把合成集高分当作上线依据。
2. 把确定性残留复扫扩展到“二次运行规则识别器并对脱敏代号/正常数字做来源关联”，为无法确认的残留输出疑似状态，而不是只计数原值。
3. 若需要跨刷新可审计的撤销，给审阅历史增加服务端事件与时间线，同时评估敏感原文脱敏存储和保留期限。
4. 待阶段 1–4 在真实语料稳定后，再按文档单独启动 Engine 抽离、开源与 API/Audit 需求验证，避免在本轮同时扩大失败面。
