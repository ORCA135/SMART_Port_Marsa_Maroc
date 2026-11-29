import type { IconName } from "../components/common/Icon";

export interface NavItem {
  path: string;
  label: string;
  icon: IconName;
}

/** Single source of truth for sidebar entries and page titles. */
export const NAV_ITEMS: NavItem[] = [
  { path: "/", label: "Executive Overview", icon: "overview" },
  { path: "/operations", label: "Port Operations", icon: "operations" },
  { path: "/digital-twin", label: "Digital Twin", icon: "twin" },
  { path: "/predictions", label: "AI Congestion Prediction", icon: "prediction" },
  { path: "/optimization", label: "Optimization Center", icon: "optimization" },
  { path: "/simulation", label: "Simulation & What-if Lab", icon: "simulation" },
  { path: "/analytics", label: "Performance Analytics", icon: "analytics" },
  { path: "/configuration", label: "Data & Configuration", icon: "configuration" },
];
