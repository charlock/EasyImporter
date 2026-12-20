import {
  FileSpreadsheet,
  FileUp,
  History,
  LayoutTemplate,
  ShieldCheck,
  type LucideIcon,
} from "@lucide/vue";

export interface NavItem {
  to: string;
  titleKey: string;
  icon: LucideIcon;
  /** 仅管理员可见 */
  admin?: boolean;
}

export const brandIcon = FileSpreadsheet;

/**
 * 精简后菜单（2026-12-20 方案 B）：导入员 2 项、管理员 4 项，无分组标签。
 * 概览已删（主动作区/失败警示/趋势并入导入记录页）；模板仅管理员；
 * 数据源/用户/工作区合并为「管理」三标签；设置只在用户菜单。
 */
export const navItems: NavItem[] = [
  { to: "/import", titleKey: "nav.import", icon: FileUp },
  { to: "/imports", titleKey: "nav.imports", icon: History },
  { to: "/templates", titleKey: "nav.templates", icon: LayoutTemplate, admin: true },
  { to: "/admin", titleKey: "nav.admin", icon: ShieldCheck, admin: true },
];
