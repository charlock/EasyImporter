<!-- 工作区向导落地页（2026-12-20 主人定）：登录即到其工作区，
  按日常工作四步引导：确认工作区 → 准备模板 → 上传导入 → 查看结果。
  每步状态由真实数据判定，当前步高亮并给出唯一主动作；不占菜单项。 -->
<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useI18n } from "vue-i18n";
import { RouterLink } from "vue-router";
import {
  ArrowRight,
  CircleCheck,
  CircleX,
  FileUp,
  FolderCog,
  History,
  LayoutTemplate,
} from "@lucide/vue";

import { api } from "@/api/client";
import StatusBadge from "@/components/StatusBadge.vue";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { ImportTask, Page, Template } from "@/lib/types";
import { useSession } from "@/stores/session";

const props = defineProps<{ workspaceId: number | null }>();
const { t } = useI18n();
const session = useSession();

const templates = ref<Template[]>([]);
const recent = ref<ImportTask[]>([]);
const healthOk = ref<boolean | null>(null);
const loading = ref(true);

const workspace = computed(
  () => session.workspaces.find((item) => item.id === props.workspaceId) ?? null,
);
const failed = computed(() => recent.value.filter((item) => item.status === "FAILED").length);
const succeeded = computed(
  () => recent.value.filter((item) => item.status === "SUCCEEDED").length,
);

/** 当前步：1 工作区 / 2 模板 / 3 导入 / 4 结果（有失败先处理结果）。 */
const currentStep = computed(() => {
  if (props.workspaceId == null) return 1;
  if (templates.value.length === 0) return 2;
  if (failed.value > 0) return 4;
  return 3;
});

const trend = computed(() => {
  const days: { label: string; count: number }[] = [];
  const now = new Date();
  for (let i = 6; i >= 0; i--) {
    const day = new Date(now.getFullYear(), now.getMonth(), now.getDate() - i);
    const key = day.toDateString();
    days.push({
      label: `${day.getMonth() + 1}-${day.getDate()}`,
      count: recent.value.filter(
        (item) => item.created_at && new Date(item.created_at).toDateString() === key,
      ).length,
    });
  }
  return days;
});
const trendMax = computed(() => Math.max(1, ...trend.value.map((day) => day.count)));

async function load(id: number | null): Promise<void> {
  loading.value = true;
  templates.value = [];
  recent.value = [];
  if (id != null) {
    const [tpls, page] = await Promise.all([
      api.get<Template[]>(`/workspaces/${id}/templates`).catch(() => []),
      api
        .get<Page<ImportTask>>(`/workspaces/${id}/imports`, { page: 1, size: 100 })
        .catch(() => null),
    ]);
    templates.value = tpls;
    recent.value = page?.items ?? [];
  }
  healthOk.value =
    (await api.get<{ status: string }>("/health").catch(() => null))?.status === "ok";
  loading.value = false;
}

watch(() => props.workspaceId, load, { immediate: true });

interface Step {
  n: number;
  icon: typeof FolderCog;
  title: string;
  desc: string;
  done: boolean;
}

const steps = computed<Step[]>(() => [
  {
    n: 1,
    icon: FolderCog,
    title: t("home.stepWorkspace"),
    desc:
      workspace.value != null
        ? t("home.stepWorkspaceDesc", { name: workspace.value.name })
        : session.isAdmin
          ? t("home.stepWorkspaceCreate")
          : t("home.stepWorkspaceNone"),
    done: workspace.value != null,
  },
  {
    n: 2,
    icon: LayoutTemplate,
    title: t("home.stepTemplate"),
    desc:
      templates.value.length > 0
        ? t("home.stepTemplateDesc", { n: templates.value.length })
        : session.isAdmin
          ? t("home.stepTemplateNoneAdmin")
          : t("home.stepTemplateNone"),
    done: templates.value.length > 0,
  },
  {
    n: 3,
    icon: FileUp,
    title: t("home.stepImport"),
    desc: t("home.stepImportDesc"),
    done: false,
  },
  {
    n: 4,
    icon: History,
    title: t("home.stepResult"),
    desc:
      failed.value > 0
        ? t("home.stepResultFailed", { n: failed.value })
        : recent.value.length > 0
          ? t("home.stepResultDesc", { n: recent.value.length, ok: succeeded.value })
          : t("home.stepResultNone"),
    done: recent.value.length > 0 && failed.value === 0,
  },
]);
</script>

<template>
  <div class="space-y-6">
    <section
      class="relative overflow-hidden rounded-xl border border-primary/20 bg-gradient-to-br from-primary/10 via-card to-card p-5 sm:p-6"
    >
      <div class="flex flex-wrap items-center justify-between gap-4">
        <div class="space-y-1">
          <h1 class="text-xl font-semibold">
            {{ t("home.greeting", { name: session.me?.username ?? "" }) }}
          </h1>
          <p class="text-sm text-muted-foreground">
            {{ workspace ? `${workspace.name} · ` : "" }}{{ t("home.subtitle") }}
          </p>
          <p class="flex items-center gap-1.5 pt-1 text-xs text-muted-foreground">
            <CircleCheck v-if="healthOk" class="size-3.5 text-emerald-600" />
            <CircleX v-else-if="healthOk === false" class="size-3.5 text-destructive" />
            {{ healthOk ? t("dashboard.healthOk") : healthOk === false ? t("dashboard.healthFail") : "" }}
          </p>
        </div>
        <div v-if="trend.some((day) => day.count > 0)" class="hidden sm:block">
          <p class="mb-1 text-xs text-muted-foreground">{{ t("dashboard.trend") }}</p>
          <div class="flex h-14 items-end gap-1.5">
            <div v-for="day in trend" :key="day.label" class="flex w-6 flex-col items-center gap-1">
              <div
                class="w-full rounded-sm bg-primary/80"
                :style="{ height: `${Math.max(day.count / trendMax, 0.08) * 36}px` }"
              />
              <span class="text-[10px] text-muted-foreground">{{ day.label }}</span>
            </div>
          </div>
        </div>
      </div>
    </section>

    <Alert v-if="failed > 0" variant="destructive" class="flex items-center justify-between gap-3">
      <AlertDescription class="flex items-center gap-2">
        <CircleX class="size-4 shrink-0" />{{ t("dashboard.failedAlert", { n: failed }) }}
      </AlertDescription>
      <Button variant="outline" size="sm" as-child>
        <RouterLink to="/imports">{{ t("dashboard.failedAction") }}</RouterLink>
      </Button>
    </Alert>

    <ol class="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
      <li
        v-for="step in steps"
        :key="step.n"
        class="flex flex-col gap-3 rounded-xl border bg-card p-5"
        :class="step.n === currentStep ? 'border-primary shadow-sm ring-1 ring-primary/30' : ''"
      >
        <div class="flex items-center justify-between">
          <span
            class="grid size-10 place-items-center rounded-lg"
            :class="step.done ? 'bg-primary text-primary-foreground' : 'bg-primary/10 text-primary'"
          >
            <CircleCheck v-if="step.done" class="size-5" />
            <component :is="step.icon" v-else class="size-5" />
          </span>
          <span class="text-xs font-medium text-muted-foreground">{{ step.n }} / 4</span>
        </div>
        <div class="flex-1 space-y-1">
          <h2 class="font-semibold">{{ step.title }}</h2>
          <p class="text-sm text-muted-foreground">{{ step.desc }}</p>
        </div>
        <div v-if="step.n === currentStep && !loading">
          <Button v-if="step.n === 1 && session.isAdmin" as-child>
            <RouterLink :to="{ path: '/admin', query: { tab: 'workspaces' } }">
              {{ t("home.createWorkspace") }}<ArrowRight />
            </RouterLink>
          </Button>
          <Button v-else-if="step.n === 2 && session.isAdmin" as-child>
            <RouterLink to="/templates/new">{{ t("dashboard.newTemplate") }}<ArrowRight /></RouterLink>
          </Button>
          <Button v-else-if="step.n === 3" as-child>
            <RouterLink to="/import">{{ t("home.goImport") }}<ArrowRight /></RouterLink>
          </Button>
          <Button v-else-if="step.n === 4" variant="destructive" as-child>
            <RouterLink to="/imports">{{ t("dashboard.failedAction") }}<ArrowRight /></RouterLink>
          </Button>
        </div>
        <div v-else-if="step.n === 2 && session.isAdmin && templates.length > 0">
          <Button variant="outline" size="sm" as-child>
            <RouterLink to="/templates">{{ t("home.manageTemplates") }}</RouterLink>
          </Button>
        </div>
        <div v-else-if="step.n === 4 && recent.length > 0">
          <Button variant="outline" size="sm" as-child>
            <RouterLink to="/imports">{{ t("home.viewResults") }}</RouterLink>
          </Button>
        </div>
      </li>
    </ol>

    <Card v-if="recent.length">
      <CardHeader class="flex flex-row items-center justify-between">
        <CardTitle>{{ t("home.recent") }}</CardTitle>
        <Button variant="ghost" size="sm" as-child>
          <RouterLink to="/imports">{{ t("dashboard.viewAll") }}</RouterLink>
        </Button>
      </CardHeader>
      <CardContent>
        <ul class="divide-y">
          <li
            v-for="task in recent.slice(0, 5)"
            :key="task.id"
            class="flex flex-wrap items-center gap-x-4 gap-y-1 py-2.5 text-sm"
          >
            <RouterLink :to="`/imports/${task.id}`" class="font-medium hover:underline">
              #{{ task.id }}
            </RouterLink>
            <span class="min-w-0 flex-1 truncate text-muted-foreground">
              {{ task.file_name || "—" }} · {{ task.target_table }}
            </span>
            <StatusBadge :status="task.status" />
            <span class="text-muted-foreground">{{ task.row_count }} {{ t("import.rows") }}</span>
            <span class="text-muted-foreground">
              {{ task.created_at ? new Date(task.created_at).toLocaleString() : "" }}
            </span>
          </li>
        </ul>
      </CardContent>
    </Card>
  </div>
</template>
