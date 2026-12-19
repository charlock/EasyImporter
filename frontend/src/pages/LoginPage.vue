<script setup lang="ts">
import { computed, ref } from "vue";
import { useI18n } from "vue-i18n";
import { useRoute, useRouter } from "vue-router";
import { CircleCheck, FileSpreadsheet } from "@lucide/vue";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { resolveLoginRedirect } from "@/lib/auth";
import { errorMessage } from "@/lib/errors";
import { useSession } from "@/stores/session";

const session = useSession();
const route = useRoute();
const router = useRouter();
const { t } = useI18n();

const username = ref("");
const password = ref("");
const error = ref("");
const submitting = ref(false);

/** 从其它页面因会话过期跳过来时，提示重新登录。 */
const sessionExpired = computed(() => route.query.expired === "1");

async function submit(): Promise<void> {
  error.value = "";
  submitting.value = true;
  try {
    const me = await session.login(username.value.trim(), password.value);
    await router.push(
      me.must_change_password ? "/password" : resolveLoginRedirect(route.query.redirect),
    );
  } catch (caught) {
    error.value = errorMessage(caught);
  } finally {
    submitting.value = false;
  }
}
</script>

<template>
  <div class="grid min-h-screen lg:grid-cols-[1.1fr_1fr]">
    <!-- 品牌区：落地页式层级（价值主张 + 能力要点 + 表格网格纹理），移动端收起 -->
    <section
      class="relative hidden overflow-hidden bg-primary text-primary-foreground lg:flex lg:flex-col lg:justify-between lg:p-12"
    >
      <div
        aria-hidden="true"
        class="pointer-events-none absolute inset-0 opacity-[0.14] [background-image:linear-gradient(to_right,currentColor_1px,transparent_1px),linear-gradient(to_bottom,currentColor_1px,transparent_1px)] [background-size:44px_44px]"
      />
      <div class="relative flex items-center gap-3">
        <span class="grid size-10 place-items-center rounded-lg bg-primary-foreground/15">
          <FileSpreadsheet class="size-5" />
        </span>
        <div>
          <p class="text-lg font-semibold leading-tight">{{ t("app.name") }}</p>
          <p class="text-sm opacity-80">{{ t("app.subtitle") }}</p>
        </div>
      </div>
      <div class="relative max-w-md space-y-6">
        <h1 class="text-3xl font-semibold leading-snug">{{ t("app.tagline") }}</h1>
        <ul class="space-y-3 text-[15px]">
          <li v-for="key in ['auth.brandPoint1', 'auth.brandPoint2', 'auth.brandPoint3']" :key="key" class="flex items-start gap-2.5">
            <CircleCheck class="mt-0.5 size-5 shrink-0 opacity-90" />
            <span>{{ t(key) }}</span>
          </li>
        </ul>
      </div>
      <p class="relative text-sm opacity-70">PostgreSQL · MySQL · 达梦 DM8</p>
    </section>

    <section class="flex items-center justify-center px-4 py-10">
      <div class="w-full max-w-sm space-y-6">
        <div class="flex items-center gap-3 lg:hidden">
          <span class="grid size-10 place-items-center rounded-lg bg-primary text-primary-foreground">
            <FileSpreadsheet class="size-5" />
          </span>
          <div>
            <p class="text-lg font-semibold leading-tight">{{ t("app.name") }}</p>
            <p class="text-sm text-muted-foreground">{{ t("app.subtitle") }}</p>
          </div>
        </div>
        <Card>
          <CardHeader>
            <CardTitle class="text-2xl">{{ t("auth.login") }}</CardTitle>
            <CardDescription>{{ t("app.tagline") }}</CardDescription>
          </CardHeader>
          <CardContent>
            <form class="space-y-4" @submit.prevent="submit">
              <div class="space-y-2">
                <Label for="username">{{ t("auth.username") }}</Label>
                <Input id="username" v-model="username" autocomplete="username" required />
              </div>
              <div class="space-y-2">
                <Label for="password">{{ t("auth.password") }}</Label>
                <Input
                  id="password"
                  v-model="password"
                  type="password"
                  autocomplete="current-password"
                  required
                />
              </div>
              <Alert v-if="sessionExpired">
                <AlertDescription>{{ t("auth.sessionExpired") }}</AlertDescription>
              </Alert>
              <Alert v-if="error" variant="destructive">
                <AlertDescription>{{ error }}</AlertDescription>
              </Alert>
              <Button type="submit" class="w-full" :disabled="submitting">
                {{ t("auth.submit") }}
              </Button>
            </form>
          </CardContent>
        </Card>
      </div>
    </section>
  </div>
</template>
