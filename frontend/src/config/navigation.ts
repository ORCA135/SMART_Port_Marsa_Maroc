import type { IconName } from "../components/common/Icon";

export interface NavItem {
  path: string;
  label: string;
  icon: IconName;
  group: NavGroup;
}

/** Groups follow the operator's work: watch the terminal, decide, then analyse. */
export type NavGroup = "Monitor" | "Decide" | "Analyse & data";
export const NAV_GROUPS: NavGroup[] = ["Monitor", "Decide", "Analyse & data"];

/** Single source of truth for sidebar entries and page titles. */
export const NAV_ITEMS: NavItem[] = [
  { path: "/", label: "Executive Overview", icon: "overview", group: "Monitor" },
  { path: "/digital-twin", label: "Digital Twin", icon: "twin", group: "Monitor" },
  { path: "/operations", label: "Port Operations", icon: "operations", group: "Monitor" },
  { path: "/optimization", label: "Optimization Center", icon: "optimization", group: "Decide" },
  { path: "/simulation", label: "Simulation & What-if Lab", icon: "simulation", group: "Decide" },
  { path: "/predictions", label: "AI Congestion Prediction", icon: "prediction", group: "Decide" },
  { path: "/analytics", label: "Performance Analytics", icon: "analytics", group: "Analyse & data" },
  { path: "/configuration", label: "Data & Configuration", icon: "configuration", group: "Analyse & data" },
];
