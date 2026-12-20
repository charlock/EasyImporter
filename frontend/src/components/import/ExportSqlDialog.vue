<!-- 导出 SQL 弹窗：单条记录或勾选批量共用。选项变化即刷新预览
  （数据预览前 20 行 + SQL 头部），确认后下载 .sql。 -->
<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useI18n } from "vue-i18n";
import { AlertTriangle, Download, Loader2 } from "@lucide/vue";

import { api, postBlob } from "@/api/client";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { downloadBlob } from "@/features/import/exportMapped";
import { errorMessage } from "@/lib/errors";
import type { ImportTask } from "@/lib/types";

interface PreviewTable {
  schema: string;
  table: string;
  import_ids: number[];
  row_count: number;
  columns: string[];
  ddl_source: string;
  business_keys: string[];
  sample_rows: Record<string, unknown>[];
}
interface Preview {
  tables: PreviewTable[];
  total_rows: number;
  skipped: { import_id: number; reason: string }[];
  warnings: string[];
  sql_preview: string;
  sql_bytes: number;
}

const props = defineProps<{ workspaceId: number | null; tasks: ImportTask[] }>();
const open = defineModel<boolean>("open", { required: true });
const { t } = useI18n();

const dialect = ref("postgres");
const content = ref("both");
const syntax = ref("insert");
const createMode = ref("if_not_exists");
const transaction = ref(true);
const targetSchema = ref("");
const targetTable = ref("");
const preview = ref<Preview | null>(null);
const previewTable = ref(0);
const loading = ref(false);
const downloading = ref(false);
const error = ref("");

const single = computed(() => props.tasks.length === 1);
const currentTable = computed(() => preview.value?.tables[previewTable.value] ?? null);

function payload(previewFlag: boolean) {
  return {
    import_ids: props.tasks.map((task) => task.id),
    dialect: dialect.value,
    content: content.value,
    syntax: syntax.value,
    create_mode: createMode.value,
    transaction: transaction.value,
    target_schema: targetSchema.value.trim() === "" ? null : targetSchema.value.trim(),
    target_table: single.value && targetTable.value.trim() !== "" ? targetTable.value.trim() : null,
    preview: previewFlag,
  };
}

let previewSeq = 0;
async function refreshPreview(): Promise<void> {
  if (!open.value || props.workspaceId == null || props.tasks.length === 0) return;
  const seq = ++previewSeq;
  loading.value = true;
  error.value = "";
  try {
    const result = await api.post<Preview>(
      `/workspaces/${props.workspaceId}/imports/export-sql`,
      payload(true),
    );
    if (seq !== previewSeq) return;
    preview.value = result;
    if (previewTable.value >= result.tables.length) previewTable.value = 0;
  } catch (caught) {
    if (seq !== previewSeq) return;
    preview.value = null;
    error.value = errorMessage(caught);
  } finally {
    if (seq === previewSeq) loading.value = false;
  }
}

watch(open, (value) => {
  if (!value) return;
  dialect.value = props.tasks[0]?.datasource_type || "postgres";
  content.value = "both";
  syntax.value = "insert";
  createMode.value = "if_not_exists";
  transaction.value = true;
  targetSchema.value = "";
  targetTable.value = "";
  previewTable.value = 0;
  void refreshPreview();
});
watch([dialect, content, syntax, createMode, transaction, targetSchema, targetTable], () => {
  void refreshPreview();
});

async function download(): Promise<void> {
  if (props.workspaceId == null) return;
  downloading.value = true;
  error.value = "";
  try {
    const { blob, filename } = await postBlob(
      `/workspaces/${props.workspaceId}/imports/export-sql`,
      payload(false),
    );
    downloadBlob(blob, filename);
    open.value = false;
  } catch (caught) {
    error.value = errorMessage(caught);
  } finally {
    downloading.value = false;
  }
}
</script>

<template>
  <Dialog v-model:open="open">
    <DialogContent class="max-h-[90vh] overflow-y-auto sm:max-w-3xl">
      <DialogHeader>
        <DialogTitle>{{ t("import.exportSqlTitle") }}</DialogTitle>
        <DialogDescription>{{ t("import.exportSqlHint") }}</DialogDescription>
      </DialogHeader>

      <div class="grid grid-cols-2 gap-4 sm:grid-cols-3">
        <div class="space-y-1.5">
          <Label>{{ t("import.exportDialect") }}</Label>
          <Select v-model="dialect">
            <SelectTrigger class="w-full"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="postgres">PostgreSQL</SelectItem>
              <SelectItem value="mysql">MySQL</SelectItem>
              <SelectItem value="dameng">达梦 DM8</SelectItem>
            </SelectContent>
          </Select>
        </div>
        <div class="space-y-1.5">
          <Label>{{ t("import.exportContent") }}</Label>
          <Select v-model="content">
            <SelectTrigger class="w-full"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="both">{{ t("import.exportBoth") }}</SelectItem>
              <SelectItem value="ddl">{{ t("import.exportDdlOnly") }}</SelectItem>
              <SelectItem value="data">{{ t("import.exportDataOnly") }}</SelectItem>
            </SelectContent>
          </Select>
        </div>
        <div class="space-y-1.5">
          <Label>{{ t("import.exportSyntax") }}</Label>
          <Select v-model="syntax" :disabled="content === 'ddl'">
            <SelectTrigger class="w-full"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="insert">{{ t("import.exportInsert") }}</SelectItem>
              <SelectItem value="upsert">{{ t("import.exportUpsert") }}</SelectItem>
            </SelectContent>
          </Select>
        </div>
        <div class="space-y-1.5">
          <Label>{{ t("import.exportCreateMode") }}</Label>
          <Select v-model="createMode" :disabled="content === 'data'">
            <SelectTrigger class="w-full"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="if_not_exists">{{ t("import.exportIfNotExists") }}</SelectItem>
              <SelectItem value="plain">{{ t("import.exportPlain") }}</SelectItem>
              <SelectItem value="drop">{{ t("import.exportDrop") }}</SelectItem>
            </SelectContent>
          </Select>
        </div>
        <div class="space-y-1.5">
          <Label>{{ t("import.exportSchema") }}</Label>
          <Input v-model="targetSchema" :placeholder="t('import.exportSchemaPlaceholder')" />
        </div>
        <div v-if="single" class="space-y-1.5">
          <Label>{{ t("import.exportTable") }}</Label>
          <Input v-model="targetTable" :placeholder="t('import.exportTablePlaceholder')" />
        </div>
        <div class="flex items-center gap-2 self-end pb-1">
          <Switch id="export-transaction" v-model="transaction" />
          <Label for="export-transaction">{{ t("import.exportTransaction") }}</Label>
        </div>
      </div>

      <Alert v-if="createMode === 'drop' && content !== 'data'" variant="destructive">
        <AlertDescription class="flex items-center gap-2">
          <AlertTriangle class="size-4 shrink-0" />{{ t("import.exportDrop") }}
        </AlertDescription>
      </Alert>
      <Alert v-if="error" variant="destructive">
        <AlertDescription>{{ error }}</AlertDescription>
      </Alert>

      <div v-if="preview" class="space-y-3">
        <p class="text-sm text-muted-foreground">
          {{
            t("import.exportSummary", {
              tables: preview.tables.length,
              rows: preview.total_rows,
              kb: Math.max(1, Math.round(preview.sql_bytes / 1024)),
            })
          }}
          <Loader2 v-if="loading" class="ml-2 inline size-4 animate-spin" />
        </p>
        <Alert v-if="preview.skipped.length || preview.warnings.length">
          <AlertDescription>
            <p v-for="item in preview.skipped" :key="item.import_id">
              {{ t("import.exportSkipped") }} #{{ item.import_id }}：{{ item.reason }}
            </p>
            <p v-for="warning in preview.warnings" :key="warning">{{ warning }}</p>
          </AlertDescription>
        </Alert>

        <Tabs default-value="data">
          <TabsList>
            <TabsTrigger value="data">{{ t("import.exportPreviewData") }}</TabsTrigger>
            <TabsTrigger value="sql">{{ t("import.exportPreviewSql") }}</TabsTrigger>
          </TabsList>
          <TabsContent value="data" class="space-y-2">
            <div class="flex flex-wrap items-center gap-2">
              <Button
                v-for="(table, index) in preview.tables"
                :key="`${table.schema}.${table.table}`"
                size="sm"
                :variant="index === previewTable ? 'default' : 'outline'"
                @click="previewTable = index"
              >
                {{ table.schema ? `${table.schema}.` : "" }}{{ table.table }}（{{ table.row_count }}）
              </Button>
              <Badge v-if="currentTable" variant="secondary">
                {{ currentTable.ddl_source === "live" ? t("import.exportDdlLive") : t("import.exportDdlInferred") }}
              </Badge>
              <span class="text-xs text-muted-foreground">{{ t("import.exportSampleHint") }}</span>
            </div>
            <div v-if="currentTable" class="max-h-64 overflow-auto rounded-md border">
              <table class="w-full text-left text-xs">
                <thead class="sticky top-0 bg-muted">
                  <tr>
                    <th v-for="column in currentTable.columns" :key="column" class="px-2 py-1.5 font-medium">
                      {{ column }}
                    </th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="(row, index) in currentTable.sample_rows" :key="index" class="border-t">
                    <td v-for="column in currentTable.columns" :key="column" class="max-w-40 truncate px-2 py-1.5">
                      {{ row[column] ?? "—" }}
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </TabsContent>
          <TabsContent value="sql">
            <pre class="max-h-64 overflow-auto rounded-md border bg-muted/50 p-3 text-xs leading-relaxed">{{ preview.sql_preview }}</pre>
          </TabsContent>
        </Tabs>
      </div>
      <p v-else-if="loading" class="flex items-center gap-2 text-sm text-muted-foreground">
        <Loader2 class="size-4 animate-spin" />{{ t("common.loading") }}
      </p>

      <DialogFooter>
        <Button variant="outline" @click="open = false">{{ t("common.cancel") }}</Button>
        <Button :disabled="!preview || downloading" @click="download">
          <Loader2 v-if="downloading" class="animate-spin" />
          <Download v-else />
          {{ t("import.exportDownload") }}
        </Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>
