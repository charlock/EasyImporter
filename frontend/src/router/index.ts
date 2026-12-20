import { createRouter, createWebHistory } from "vue-router";

import { useSession } from "@/stores/session";

declare module "vue-router" {
  interface RouteMeta {
    /** 面包屑与侧边栏高亮用的 i18n key，如 nav.import */
    titleKey?: string;
    admin?: boolean;
    /** 页面随顶栏工作区切换器变化（否则隐藏切换器，避免误解）。 */
    workspace?: boolean;
  }
}

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: "/login", component: () => import("@/pages/LoginPage.vue") },
    {
      path: "/",
      component: () => import("@/layouts/AppShell.vue"),
      children: [
        { path: "", redirect: "/home" },
        { path: "dashboard", redirect: "/home" },
        { path: "home", component: () => import("@/pages/WorkspaceHomePage.vue"), meta: { titleKey: "home.title", workspace: true } },
        { path: "import", component: () => import("@/pages/ImportPage.vue"), meta: { titleKey: "nav.import", workspace: true } },
        { path: "imports", component: () => import("@/pages/ImportListPage.vue"), meta: { titleKey: "nav.imports", workspace: true } },
        { path: "imports/exports", component: () => import("@/pages/ImportExportPage.vue"), meta: { titleKey: "nav.imports", workspace: true } },
        { path: "imports/:id", component: () => import("@/pages/ImportDetailPage.vue"), meta: { titleKey: "nav.imports" } },
        { path: "imports/:id/exports", component: () => import("@/pages/ImportExportPage.vue"), meta: { titleKey: "nav.imports", workspace: true } },
        { path: "templates", component: () => import("@/pages/TemplateListPage.vue"), meta: { admin: true, titleKey: "nav.templates", workspace: true } },
        { path: "templates/new", component: () => import("@/pages/TemplateEditorPage.vue"), meta: { admin: true, titleKey: "nav.templates" } },
        { path: "templates/:id", component: () => import("@/pages/TemplateEditorPage.vue"), meta: { admin: true, titleKey: "nav.templates" } },
        { path: "datasources", redirect: { path: "/admin", query: { tab: "datasources" } } },
        { path: "users", redirect: { path: "/admin", query: { tab: "users" } } },
        { path: "workspaces", redirect: { path: "/admin", query: { tab: "workspaces" } } },
        { path: "settings", component: () => import("@/pages/SettingsPage.vue"), meta: { titleKey: "nav.settings" } },
        { path: "password", component: () => import("@/pages/PasswordPage.vue"), meta: { titleKey: "nav.password" } },
        { path: "admin", component: () => import("@/pages/AdminPage.vue"), meta: { admin: true, titleKey: "nav.admin" } },
        { path: ":pathMatch(.*)*", component: () => import("@/pages/NotFoundPage.vue") },
      ],
    },
  ],
});

router.beforeEach(async (to) => {
  const session = useSession();
  if (!session.ready) await session.load();
  if (to.path === "/login") return session.me ? "/" : true;
  // 未登录时记住去向，登录成功后回原页面。
  if (!session.me) return { path: "/login", query: { redirect: to.fullPath } };
  // 后端不拦截首次登录未改密的用户，由前端强制先改密。
  if (session.me.must_change_password && to.path !== "/password") return "/password";
  if (to.meta.admin && !session.isAdmin) return "/";
  return true;
});

export default router;
