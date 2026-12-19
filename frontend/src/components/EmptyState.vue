<script setup lang="ts">
import { Inbox } from "@lucide/vue";

defineProps<{ title: string; hint?: string }>();
</script>

<template>
  <div
    class="flex flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-primary/30 bg-gradient-to-b from-primary/5 to-transparent px-6 py-12 text-center"
  >
    <span class="mb-1 grid size-12 place-items-center rounded-full bg-primary/10 text-primary">
      <Inbox class="size-6" />
    </span>
    <p class="font-medium">{{ title }}</p>
    <p v-if="hint" class="max-w-md text-sm text-muted-foreground">{{ hint }}</p>
    <div v-if="$slots.default" class="mt-3 flex flex-wrap justify-center gap-2">
      <slot />
    </div>
  </div>
</template>
