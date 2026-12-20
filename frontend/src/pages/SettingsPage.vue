<!-- 设置页（2026-12-20 精简）：主题/语言只在顶栏切换，本页只留改密与关于。
  入口仅用户菜单；/password 独立页保留给首次登录强制改密流程。 -->
<script setup lang="ts">
import { onMounted, ref } from "vue";
import { useI18n } from "vue-i18n";
import { useRouter } from "vue-router";
import { CircleCheck, CircleX } from "@lucide/vue";
import { toast } from "vue-sonner";

import { api } from "@/api/client";
import PageHeader from "@/components/PageHeader.vue";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { errorMessage } from "@/lib/errors";
import { useSession } from "@/stores/session";

const { t } = useI18n();
const router = useRouter();
const session = useSession();
const healthOk = ref<boolean | null>(null);

const oldPassword = ref("");
const newPassword = ref("");
const confirmPassword = ref("");
const error = ref("");
const submitting = ref(false);

onMounted(async () => {
  healthOk.value = (await api.get<{ status: string }>("/health").catch(() => null))?.status === "ok";
});

async function submit(): Promise<void> {
  error.value = "";
  if (newPassword.value.length < 8) {
    error.value = t("auth.passwordTooShort");
    return;
  }
  if (newPassword.value !== confirmPassword.value) {
    error.value = t("auth.passwordMismatch");
    return;
  }
  submitting.value = true;
  try {
    await api.post("/auth/password", {
      old_password: oldPassword.value,
      new_password: newPassword.value,
    });
    // 后端改密后删除该用户全部会话，本地状态随之作废。
    session.reset();
    toast.success(t("auth.passwordChanged"));
    await router.push("/login");
  } catch (caught) {
    error.value = errorMessage(caught);
  } finally {
    submitting.value = false;
  }
}
</script>

<template>
  <div class="space-y-6">
    <PageHeader :title="t('settings.title')" :description="t('settings.description')" />

    <Card class="max-w-2xl">
      <CardHeader>
        <CardTitle>{{ t("auth.changePassword") }}</CardTitle>
      </CardHeader>
      <CardContent>
        <form class="max-w-md space-y-4" @submit.prevent="submit">
          <div class="space-y-2">
            <Label for="old-password">{{ t("auth.oldPassword") }}</Label>
            <Input
              id="old-password"
              v-model="oldPassword"
              type="password"
              autocomplete="current-password"
              required
            />
          </div>
          <div class="space-y-2">
            <Label for="new-password">{{ t("auth.newPassword") }}</Label>
            <Input
              id="new-password"
              v-model="newPassword"
              type="password"
              autocomplete="new-password"
              minlength="8"
              required
            />
          </div>
          <div class="space-y-2">
            <Label for="confirm-password">{{ t("auth.confirmPassword") }}</Label>
            <Input
              id="confirm-password"
              v-model="confirmPassword"
              type="password"
              autocomplete="new-password"
              required
            />
          </div>
          <Alert v-if="error" variant="destructive">
            <AlertDescription>{{ error }}</AlertDescription>
          </Alert>
          <Button type="submit" :disabled="submitting">{{ t("common.save") }}</Button>
        </form>
      </CardContent>
    </Card>

    <Card class="max-w-2xl">
      <CardHeader>
        <CardTitle>{{ t("settings.about") }}</CardTitle>
      </CardHeader>
      <CardContent class="space-y-2 text-sm">
        <p class="flex justify-between gap-4">
          <span class="text-muted-foreground">{{ t("settings.version") }}</span>
          <span class="font-medium">v0.1.0</span>
        </p>
        <p class="flex justify-between gap-4">
          <span class="text-muted-foreground">{{ t("settings.repo") }}</span>
          <a
            class="font-medium text-primary hover:underline"
            href="https://github.com/charlock/EasyImporter"
            target="_blank"
            rel="noreferrer"
          >charlock/EasyImporter</a>
        </p>
        <p class="flex justify-between gap-4">
          <span class="text-muted-foreground">{{ t("settings.health") }}</span>
          <span class="flex items-center gap-1.5 font-medium">
            <template v-if="healthOk == null">…</template>
            <template v-else-if="healthOk">
              <CircleCheck class="size-4 text-emerald-600" />{{ t("settings.healthOk") }}
            </template>
            <template v-else>
              <CircleX class="size-4 text-destructive" />{{ t("settings.healthFail") }}
            </template>
          </span>
        </p>
      </CardContent>
    </Card>
  </div>
</template>
