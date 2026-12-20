<!-- 管理页：数据源 / 用户 / 工作区三标签合并（2026-12-20 菜单精简方案 B）。
  三个子页功能原样复用，仅导航合并；?tab= 同步，旧路由 /datasources 等重定向到对应标签。 -->
<script setup lang="ts">
import { computed } from "vue";
import { useI18n } from "vue-i18n";
import { useRoute, useRouter } from "vue-router";

import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";

import DatasourcePage from "./DatasourcePage.vue";
import UsersPage from "./UsersPage.vue";
import WorkspacesPage from "./WorkspacesPage.vue";

defineProps<{ workspaceId: number | null }>();
const { t } = useI18n();
const route = useRoute();
const router = useRouter();

const TABS = ["datasources", "users", "workspaces"] as const;
type AdminTab = (typeof TABS)[number];

const tab = computed<AdminTab>({
  get: () => {
    const value = route.query.tab;
    return TABS.includes(value as AdminTab) ? (value as AdminTab) : "datasources";
  },
  set: (value) => {
    void router.replace({ query: { ...route.query, tab: value } });
  },
});
</script>

<template>
  <Tabs v-model="tab" class="w-full">
    <TabsList class="mb-6">
      <TabsTrigger value="datasources">{{ t("nav.datasources") }}</TabsTrigger>
      <TabsTrigger value="users">{{ t("nav.users") }}</TabsTrigger>
      <TabsTrigger value="workspaces">{{ t("nav.workspaces") }}</TabsTrigger>
    </TabsList>
    <TabsContent value="datasources"><DatasourcePage :workspace-id="workspaceId" /></TabsContent>
    <TabsContent value="users"><UsersPage /></TabsContent>
    <TabsContent value="workspaces"><WorkspacesPage /></TabsContent>
  </Tabs>
</template>
