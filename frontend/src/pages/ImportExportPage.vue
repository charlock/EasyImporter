<!-- 导出 SQL 子路径页：/imports/:id/exports（单条）与 /imports/exports?ids=1,2（批量）。
  左侧导出选项，右侧数据/SQL 预览；横向滚动只出现在数据预览表格内部，
  页面本身不横滚（预览区 min-w-0、SQL 预览自动换行）。 -->
<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useI18n } from "vue-i18n";
import { RouterLink, useRoute } from "vue-router";
import {
  AlertTriangle,
  ArrowDown,
  ArrowLeft,
  ArrowUp,
  ArrowUpDown,
  ChevronLeft,
  ChevronRight,
  Download,
  Loader2,
  Search,
} from "@lucide/vue";

import { api, postBlob } from "@/api/client";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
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
  filtered_count: number;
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

const props = defineProps<{ workspaceId: number | null }>();
const route = useRoute();
const { t } = useI18n();

const importIds = computed<number[]>(() => {
  if (route.params.id) return [Number(route.params.id)];
  return String(route.query.ids ?? "")
    .split(",")
    .map(Number)
    .filter((id) => Number.isInteger(id) && id > 0);
});
const tasks = ref<ImportTask[]>([]);
const single = computed(() => importIds.value.length === 1);

const dialect = ref("postgres");
const content = ref("both");
const syntax = ref("insert");
const createMode = ref("if_not_exists");
const transaction = ref(true);
const targetSchema = ref("");
const targetTable = ref("");

const preview = ref<Preview | null>(null);
const previewTableKey = ref("");
const filter = ref("");
const sortColumn = ref("");
const sortDesc = ref(false);
const page = ref(1);
const pageSize = ref(20);
const loading = ref(false);
const downloading = ref(false);
const error = ref("");

const currentTable = computed(
  () =>
    preview.value?.tables.find(
      (table) => `${table.schema ? `${table.schema}.` : ""}${table.table}` === previewTableKey.value,
    ) ??
    preview.value?.tables[0] ??
    null,
);
const pageCount = computed(() =>
  currentTable.value ? Math.max(1, Math.ceil(currentTable.value.filtered_count / pageSize.value)) : 1,
);

function payload(previewFlag: boolean) {
  return {
    import_ids: importIds.value,
    dialect: dialect.value,
    content: content.value,
    syntax: syntax.value,
    create_mode: createMode.value,
    transaction: transaction.value,
    target_schema: targetSchema.value.trim() === "" ? null : targetSchema.value.trim(),
    target_table: single.value && targetTable.value.trim() !== "" ? targetTable.value.trim() : null,
    preview: previewFlag,
    preview_table: previewTableKey.value,
    preview_page: page.value,
    preview_size: pageSize.value,
    preview_filter: filter.value.trim(),
    preview_sort: sortColumn.value,
    preview_desc: sortDesc.value,
  };
}

let previewSeq = 0;
async function refreshPreview(): Promise<void> {
  if (props.workspaceId == null || importIds.value.length === 0) return;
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
    if (!result.tables.some(
      (table) => `${table.schema ? `${table.schema}.` : ""}${table.table}` === previewTableKey.value,
    )) {
      const first = result.tables[0];
      previewTableKey.value = first ? `${first.schema ? `${first.schema}.` : ""}${first.table}` : "";
    }
  } catch (caught) {
    if (seq !== previewSeq) return;
    preview.value = null;
    error.value = errorMessage(caught);
  } finally {
    if (seq === previewSeq) loading.value = false;
  }
}

async function loadTasks(): Promise<void> {
  if (props.workspaceId == null || importIds.value.length === 0) return;
  tasks.value = (
    await Promise.all(
      importIds.value.map((id) =>
        api.get<ImportTask>(`/workspaces/${props.workspaceId}/imports/${id}`).catch(() => null),
      ),
    )
  ).filter((task): task is ImportTask => task !== null);
  dialect.value = tasks.value[0]?.datasource_type || "postgres";
  await refreshPreview();
}

watch(() => [props.workspaceId, route.fullPath], loadTasks, { immediate: true });
watch([dialect, content, syntax, createMode, transaction, targetSchema, targetTable], refreshPreview);
watch([previewTableKey, page, pageSize, sortColumn, sortDesc], refreshPreview);
let filterTimer: ReturnType<typeof setTimeout> | undefined;
watch(filter, () => {
  page.value = 1;
  clearTimeout(filterTimer);
  filterTimer = setTimeout(refreshPreview, 300);
});

function toggleSort(column: string): void {
  if (sortColumn.value !== column) {
    sortColumn.value = column;
    sortDesc.value = false;
  } else if (!sortDesc.value) {
    sortDesc.value = true;
  } else {
    sortColumn.value = "";
    sortDesc.value = false;
  }
  page.value = 1;
}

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
  } catch (caught) {
    error.value = errorMessage(caught);
  } finally {
    downloading.value = false;
  }
}
</script>

<template>
  <div class="min-w-0 space-y-4">
    <div class="flex flex-wrap items-center gap-3">
      <Button variant="ghost" size="sm" as-child>
        <RouterLink to="/imports"><ArrowLeft />{{ t("import.history") }}</RouterLink>
      </Button>
      <h1 class="text-lg font-semibold">{{ t("import.exportSqlTitle") }}</h1>
      <span class="text-sm text-muted-foreground">
        {{ importIds.map((id) => `#${id}`).join(" · ") }}
      </span>
      <span v-if="preview" class="text-sm text-muted-foreground">
        {{
          t("import.exportSummary", {
            tables: preview.tables.length,
            rows: preview.total_rows,
            kb: Math.max(1, Math.round(preview.sql_bytes / 1024)),
          })
        }}
      </span>
      <Loader2 v-if="loading" class="size-4 animate-spin text-muted-foreground" />
      <Button class="ml-auto" :disabled="!preview || downloading" @click="download">
        <Loader2 v-if="downloading" class="animate-spin" />
        <Download v-else />
        {{ t("import.exportDownload") }}
      </Button>
    </div>
    <p class="text-sm text-muted-foreground">{{ t("import.exportSqlHint") }}</p>

    <Alert v-if="error" variant="destructive">
      <AlertDescription>{{ error }}</AlertDescription>
    </Alert>
    <Alert v-if="preview && (preview.skipped.length || preview.warnings.length)">
      <AlertDescription>
        <p v-for="item in preview.skipped" :key="item.import_id">
          {{ t("import.exportSkipped") }} #{{ item.import_id }}：{{ item.reason }}
        </p>
        <p v-for="warning in preview.warnings" :key="warning">{{ warning }}</p>
      </AlertDescription>
    </Alert>

    <div class="grid min-w-0 gap-4 lg:grid-cols-[300px_minmax(0,1fr)]">
      <Card class="h-fit">
        <CardHeader><CardTitle class="text-base">{{ t("import.exportOptions") }}</CardTitle></CardHeader>
        <CardContent class="space-y-4">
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
          <Alert v-if="createMode === 'drop' && content !== 'data'" variant="destructive">
            <AlertDescription class="flex items-center gap-2">
              <AlertTriangle class="size-4 shrink-0" />{{ t("import.exportDrop") }}
            </AlertDescription>
          </Alert>
          <div class="space-y-1.5">
            <Label>{{ t("import.exportSchema") }}</Label>
            <Input v-model="targetSchema" :placeholder="t('import.exportSchemaPlaceholder')" />
          </div>
          <div v-if="single" class="space-y-1.5">
            <Label>{{ t("import.exportTable") }}</Label>
            <Input v-model="targetTable" :placeholder="t('import.exportTablePlaceholder')" />
          </div>
          <div class="flex items-center gap-2">
            <Switch id="export-transaction" v-model="transaction" />
            <Label for="export-transaction">{{ t("import.exportTransaction") }}</Label>
          </div>
        </CardContent>
      </Card>

      <Card class="min-w-0">
        <CardContent class="min-w-0 pt-6">
          <Tabs default-value="data" class="min-w-0">
            <TabsList>
              <TabsTrigger value="data">{{ t("import.exportPreviewData") }}</TabsTrigger>
              <TabsTrigger value="sql">{{ t("import.exportPreviewSql") }}</TabsTrigger>
            </TabsList>
            <TabsContent value="data" class="min-w-0 space-y-3">
              <div class="flex flex-wrap items-center gap-2">
                <Button
                  v-for="table in preview?.tables ?? []"
                  :key="`${table.schema}.${table.table}`"
                  size="sm"
                  :variant="
                    `${table.schema ? `${table.schema}.` : ''}${table.table}` === previewTableKey
                      ? 'default'
                      : 'outline'
                  "
                  @click="
                    previewTableKey = `${table.schema ? `${table.schema}.` : ''}${table.table}`;
                    page = 1;
                  "
                >
                  {{ table.schema ? `${table.schema}.` : "" }}{{ table.table }}（{{ table.row_count }}）
                </Button>
                <Badge v-if="currentTable" variant="secondary">
                  {{
                    currentTable.ddl_source === "live"
                      ? t("import.exportDdlLive")
                      : t("import.exportDdlInferred")
                  }}
                </Badge>
                <div class="relative ml-auto w-56">
                  <Search class="absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
                  <Input v-model="filter" class="pl-8" :placeholder="t('import.exportFilter')" />
                </div>
              </div>

              <div v-if="currentTable" class="max-h-[55vh] min-w-0 overflow-auto rounded-md border">
                <table class="w-max min-w-full text-left text-xs">
                  <thead class="sticky top-0 bg-muted">
                    <tr>
                      <th
                        v-for="column in currentTable.columns"
                        :key="column"
                        class="cursor-pointer px-3 py-2 font-medium whitespace-nowrap select-none"
                        @click="toggleSort(column)"
                      >
                        <span class="inline-flex items-center gap-1">
                          {{ column }}
                          <ArrowUp v-if="sortColumn === column && !sortDesc" class="size-3" />
                          <ArrowDown v-else-if="sortColumn === column" class="size-3" />
                          <ArrowUpDown v-else class="size-3 opacity-40" />
                        </span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr
                      v-for="(row, index) in currentTable.sample_rows"
                      :key="index"
                      class="border-t hover:bg-muted/50"
                    >
                      <td
                        v-for="column in currentTable.columns"
                        :key="column"
                        class="max-w-64 truncate px-3 py-1.5 whitespace-nowrap"
                        :title="String(row[column] ?? '')"
                      >
                        {{ row[column] ?? "—" }}
                      </td>
                    </tr>
                    <tr v-if="currentTable.sample_rows.length === 0">
                      <td :colspan="currentTable.columns.length" class="px-3 py-6 text-center text-muted-foreground">
                        {{ t("common.empty") }}
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>

              <div v-if="currentTable" class="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
                <span>
                  {{
                    t("import.exportPageInfo", {
                      page,
                      pages: pageCount,
                      total: currentTable.filtered_count,
                    })
                  }}
                </span>
                <Select :model-value="String(pageSize)" @update:model-value="(v) => { pageSize = Number(v); page = 1; }">
                  <SelectTrigger class="w-24"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="10">10</SelectItem>
                    <SelectItem value="20">20</SelectItem>
                    <SelectItem value="50">50</SelectItem>
                    <SelectItem value="100">100</SelectItem>
                  </SelectContent>
                </Select>
                <div class="ml-auto flex gap-1">
                  <Button size="sm" variant="outline" :disabled="page <= 1" @click="page -= 1">
                    <ChevronLeft />
                  </Button>
                  <Button size="sm" variant="outline" :disabled="page >= pageCount" @click="page += 1">
                    <ChevronRight />
                  </Button>
                </div>
              </div>
            </TabsContent>
            <TabsContent value="sql" class="min-w-0">
              <pre
                class="max-h-[60vh] overflow-x-hidden overflow-y-auto rounded-md border bg-muted/50 p-3 text-xs leading-relaxed break-all whitespace-pre-wrap"
              >{{ preview?.sql_preview ?? "" }}</pre>
            </TabsContent>
          </Tabs>
        </CardContent>
      </Card>
    </div>
  </div>
</template>
