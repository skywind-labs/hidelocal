export type SupportedFormat = "pdf" | "docx" | "xlsx" | "txt" | "md" | "csv" | "png" | "jpg" | "jpeg" | "bmp" | "tif" | "tiff" | "webp" | "gif";
export type RedactionMode = "alias" | "partial" | "full" | "blank";
export type RuleTarget = "all" | "text" | "spreadsheet" | "docx_table";
export type HeaderMatchType = "plainText" | "wildcard" | "regex";
export type RuleCategory =
  | "general"
  | "personal_info"
  | "financial_info"
  | "technical_info"
  | "project_info"
  | "organization_info"
  | "vehicle_info";

export interface RuleHeaderScope {
  pattern: string;
  matchType: HeaderMatchType;
  searchRows: number;
}

export interface CustomRule {
  id?: string;
  label: string;
  displayLabel: string;
  kind: "regex" | "keyword";
  pattern: string;
  priority: number;
  confidence: number;
  target: RuleTarget;
  header: RuleHeaderScope | null;
  category?: RuleCategory;
  enabled?: boolean;
}

export interface WhitelistRule {
  kind: "literal" | "regex";
  pattern: string;
}

export interface RulesConfig {
  extended: boolean;
  stat_ner: boolean;
  disabled_builtin?: string[];
  custom: CustomRule[];
  whitelist: WhitelistRule[];
}

export interface RuleCatalogItem {
  id: string;
  label: string;
  displayLabel: string;
  group: "base" | "extended";
  category: RuleCategory;
  description: string;
  sample: string;
  priority: number;
  confidence: number;
  validator: string | null;
  enabled: boolean;
  disabled: boolean;
}

export interface RuleConflict {
  code: string;
  severity: "warning" | "info";
  message: string;
  ruleIds: string[];
}

export interface RulesetInfo {
  id: string;
  version: string;
  displayName: string;
  checksum: string;
  checksumVerified: boolean;
  mode: "merge" | "replace";
  ruleCount: number;
  modified: boolean;
}

export interface RulesMeta {
  version: number;
  checksum: string;
  ruleset: RulesetInfo | null;
  conflicts: RuleConflict[];
  counts: {
    builtinTotal: number;
    builtinEnabled: number;
    customTotal: number;
    customEnabled: number;
    whitelist: number;
  };
}

export interface RulesetPayload {
  format: "offline-docmask/ruleset/v1";
  ruleset_id: string;
  version: string;
  display_name: string;
  description: string;
  created_with: string;
  rules: CustomRule[];
  whitelist: WhitelistRule[];
  checksum: string;
}

export interface RulesetExportOptions {
  rulesetId?: string;
  version?: string;
  displayName?: string;
  description?: string;
}

export interface RulesetImportChanges {
  added: string[];
  updated: string[];
  unchanged: string[];
  removed: string[];
}

export interface RulesetImportConflict {
  code: string;
  label: string;
  existingRuleId?: string;
  incomingRuleId?: string;
  message: string;
}

export interface RulesetImportPreview {
  mode: "merge" | "replace";
  incoming: {
    rulesetId: string;
    version: string;
    displayName: string;
    description: string;
    checksum: string;
    checksumVerified: boolean;
    ruleCount: number;
    enabledRuleCount: number;
    whitelistCount: number;
  };
  changes: RulesetImportChanges;
  conflicts: RulesetImportConflict[];
  canApply: boolean;
  preview: {
    beforeTotal: number;
    afterTotal: number;
    delta: number;
    records: { recordId: string; name: string; relativePath: string; before: number; after: number; delta: number }[];
    note: string;
  } | null;
}

export interface RuleHistoryEntry {
  version: number;
  createdAt: string | null;
  reason: string;
  checksum: string;
  customCount: number;
  enabledCustomCount: number;
  disabledBuiltinCount: number;
  whitelistCount: number;
  ruleset: { id: string | null; version: string | null; checksum: string | null } | null;
  current: boolean;
}

export interface RuleHistory {
  currentVersion: number;
  items: RuleHistoryEntry[];
}

export interface RuleMutationResult {
  project: Project;
  rulesMeta: RulesMeta;
  history: RuleHistory;
}

export interface PersistenceStatus {
  available: boolean;
  encrypted: boolean;
  protection: "dpapi" | "key-file" | "unavailable";
  vaultPath: string;
}

export interface ApiErrorBody {
  error?: { code?: string; message?: string };
}

export interface ProjectStats {
  files: number;
  hits: number;
  accepted: number;
  rejected: number;
  manual: number;
}

export interface ProjectSummary {
  id: string;
  name: string;
  createdAt: string;
  revision: number;
  stats: ProjectStats;
}

export interface RecordSummary {
  recordId: string;
  name: string;
  relativePath: string;
  format: SupportedFormat;
  size: number;
  sha256: string;
  unitCount: number;
  hitCount: number;
  acceptedCount: number;
  rejectedCount: number;
  manualCount: number;
  warnings: string[];
  coverage: Record<string, unknown>;
  adapter: string;
}

export interface EntityView {
  entityId: string;
  label: string;
  displayLabel: string;
  original: string;
  alias: string;
  mode?: RedactionMode | null;
  fixed: boolean;
  createdAt: string;
  sourceRuleIds: string[];
  hitCount: number;
  acceptedCount: number;
}

export interface ExportFile {
  recordId: string;
  name: string;
  relativePath: string;
  format: SupportedFormat;
  size: number;
  sha256: string;
  warnings: string[];
  mappingEligible?: boolean;
}

export interface ExportReportTotals {
  files: number;
  hits: number;
  replaced: number;
  retained: number;
  removedWithCarrier: number;
  manualReplaced: number;
  modes: Record<RedactionMode, number>;
}

export interface ExportReportFile {
  recordId: string;
  name: string;
  relativePath: string;
  format: string;
  hitCount: number;
  replaced: number;
  retained: number;
  removedWithCarrier: number;
  manualReplaced: number;
  modes: Record<RedactionMode, number>;
}

export interface ExportRisk {
  code: string;
  severity: "high" | "medium" | "info";
  title: string;
  detail: string;
  count: number;
}

export interface ExportReport {
  schema: string;
  report_version?: number;
  projectId: string;
  exportId: string;
  createdAt: string;
  revision: number | null;
  entityCount: number;
  safeForExternalAI: boolean;
  shareLabel: string;
  totals: ExportReportTotals;
  files: ExportReportFile[];
  byLabel: { label: string; count: number }[];
  risks: ExportRisk[];
  verification?: ExportVerification;
}

export interface ExportSummary {
  exportId: string;
  createdAt?: string;
  revision: number | null;
  directory: string;
  redactedDirectory: string;
  mappingPath: string;
  manifestPath: string;
  entityCount: number;
  files: ExportFile[];
  warnings: string[];
  report?: ExportReport | null;
}

export interface Project extends ProjectSummary {
  keywords: string[];
  records: RecordSummary[];
  entities: EntityView[];
  exports: ExportSummary[];
  lastExportId: string | null;
  modeDefault?: RedactionMode;
  embeddedMediaPolicy?: "strip" | "redact";
  rules?: RulesConfig;
  rulesMeta?: RulesMeta;
  ruleCatalog?: RuleCatalogItem[];
  persistence?: PersistenceStatus;
}

export interface Unit {
  id: string;
  kind: string;
  label: string;
  text: string;
}

export interface RedactedPreviewUnit {
  id: string;
  kind: string;
  label: string;
  text: string;
  omitted: boolean;
  removedOnExport: boolean;
}

export interface RedactionPreview {
  recordId: string;
  revision: number;
  units: RedactedPreviewUnit[];
  summary: {
    replaced: number;
    retained: number;
    removedWithCarrier: number;
    manualReplaced: number;
    modes: Record<RedactionMode, number>;
    removedUnits: number;
    unitsRendered: number;
  };
}

export interface Hit {
  id: string;
  recordId: string;
  unitId: string;
  start: number;
  end: number;
  value: string;
  label: string;
  displayLabel: string;
  source: string;
  ruleId: string;
  confidence: number;
  entityId: string | null;
  alias: string;
  accepted: boolean;
  status: ReviewStatus;
  confidenceLevel?: "high" | "medium" | "low";
  evidence?: string;
  context?: string;
  category?: string;
  categoryLabel?: string;
  detailStatus?: ReviewStatus | "disabled";
  enabled?: boolean;
  manual: boolean;
  mode?: RedactionMode | null;
  note?: string;
  effectiveMode?: RedactionMode;
}

export interface RecordDetail {
  record: RecordSummary;
  units: Unit[];
  hits: Hit[];
  entities: EntityView[];
  revision: number;
}

export interface PreviewBox {
  hitId: string;
  x: number;
  y: number;
  width: number;
  height: number;
  label: string;
  alias: string;
  accepted: boolean;
  mode: RedactionMode;
  note: string;
  manual: boolean;
}

export interface PreviewOverlay {
  page: number;
  sourceFormat: string;
  supported: boolean;
  boxes: PreviewBox[];
  locatedHits: number;
}

export interface ImportResult {
  duplicate: boolean;
  recordId: string;
  name: string;
  format: SupportedFormat;
  warnings: string[];
  hitCount: number;
  project: Project;
}

export interface ExportResult extends ExportSummary {
  project: Project;
}

export interface ExportTaskProgress {
  completed: number;
  total: number;
  label: string;
}

export interface ExportTaskSummary {
  exportId: string | null;
  revision: number | null;
  entityCount?: number;
  fileCount?: number;
  warningCount?: number;
  replacedCount?: number;
  retainedCount?: number;
}

export interface ExportTaskSnapshot {
  taskId: string;
  kind: string;
  projectId?: string | null;
  retryOf?: string | null;
  status: "queued" | "running" | "cancelling" | "interrupted" | "succeeded" | "failed" | "cancelled";
  createdAt: string;
  startedAt: string | null;
  finishedAt: string | null;
  progress: ExportTaskProgress;
  result: ExportResult | null;
  resultSummary?: ExportTaskSummary | null;
  error: { code: string; message: string; statusCode: number } | null;
  cancellable: boolean;
  queuePosition?: number | null;
}

export interface RestoreResult {
  text: string;
  replaced: number;
  exportId: string;
  usedAliases: number;
}

export interface ImportError {
  name: string;
  message: string;
}

export interface ImportState {
  active: boolean;
  total: number;
  done: number;
  currentName: string;
  progress: number;
  added: number;
  duplicates: number;
  cancelled: boolean;
  errors: ImportError[];
}

export type MainTab = "scan" | "categories" | "preview" | "review" | "handoff" | "rules";

// ---------------- v2: server-owned review plan and verification ----------------
export type ReviewStatus = "accepted" | "rejected" | "pending_review" | "suggestion";
export type CategoryCounts = {
  total: number; accepted: number; effective: number; disabled: number;
  pending: number; pendingIncluded: number; suggestion: number; rejected: number;
};
export interface ReviewCategory extends RuleCatalogItem {
  riskHint?: "high" | "medium" | "low" | string;
  selected: boolean;
  counts: CategoryCounts;
}
export interface RecordCoverage {
  status: "complete" | "partial";
  issues: string[];
  formatNotes: string[];
  units: number;
  unitsWithText: number;
  adapter: string;
  structured: Record<string, unknown>;
}
export interface ReviewPlanRecord {
  recordId: string;
  name: string;
  relativePath: string;
  format: SupportedFormat;
  size: number;
  revision: number;
  hits: number;
  accepted: number;
  pending: number;
  pendingIncluded: number;
  suggestions: number;
  retained: number;
  manual: number;
  coverage: RecordCoverage;
  reviewState: "complete" | "partial" | "pending";
  categories: Record<string, Partial<CategoryCounts>>;
  warnings: string[];
}
export interface ReviewBlocker {
  code: string;
  severity: "blocking" | "warning";
  recordId?: string;
  title: string;
  detail: string;
  count: number;
}
export interface ReviewPlan {
  schema: string;
  projectId: string;
  projectName: string;
  revision: number;
  generatedFrom: "server";
  categories: ReviewCategory[];
  categorySelection: string[];
  records: ReviewPlanRecord[];
  summary: {
    files: number; hits: number; accepted: number; pending: number; suggestions: number;
    disabled: number; rejected: number; selectedCategories: number; totalCategories: number;
    recordCoverage: Record<string, number>; canExport: boolean;
    status: "empty" | "blocked" | "ready" | "nothing"; blockers: ReviewBlocker[]; warnings: ReviewBlocker[];
  };
}
export interface ExportVerificationRecord {
  recordId: string;
  status: "passed" | "failed";
  semantic?: { status: string; parser: string; units: number; checkedOriginals: number; survivingOriginals: number };
}
export interface ExportVerification {
  status: "passed" | "blocked" | "failed";
  records: ExportVerificationRecord[];
}
