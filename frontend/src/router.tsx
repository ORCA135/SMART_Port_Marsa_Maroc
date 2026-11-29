import type { RouteObject } from "react-router";
import { AppShell } from "./components/layout/AppShell";
import { NotFoundPage, RouteErrorPage } from "./pages/NotFound/NotFoundPage";

/** Each page is a separate chunk (charts and forms load only when their page is opened). */
const page = (load: () => Promise<{ default: React.ComponentType }>) => async () => ({
  Component: (await load()).default,
});

/** Route table, shared by the browser router (main.tsx) and memory routers in tests. */
export const routes: RouteObject[] = [
  {
    path: "/",
    element: <AppShell />,
    hydrateFallbackElement: <p role="status" className="p-6 text-sm text-muted">Loading…</p>,
    errorElement: <RouteErrorPage />,
    children: [
      { index: true, lazy: page(() => import("./pages/Dashboard/DashboardPage").then((m) => ({ default: m.DashboardPage }))) },
      { path: "operations", lazy: page(() => import("./pages/Operations/OperationsPage").then((m) => ({ default: m.OperationsPage }))) },
      { path: "digital-twin", lazy: page(() => import("./pages/DigitalTwin/DigitalTwinPage").then((m) => ({ default: m.DigitalTwinPage }))) },
      { path: "predictions", lazy: page(() => import("./pages/Predictions/PredictionsPage").then((m) => ({ default: m.PredictionsPage }))) },
      { path: "optimization", lazy: page(() => import("./pages/Optimization/OptimizationPage").then((m) => ({ default: m.OptimizationPage }))) },
      { path: "simulation", lazy: page(() => import("./pages/Simulation/SimulationPage").then((m) => ({ default: m.SimulationPage }))) },
      { path: "analytics", lazy: page(() => import("./pages/Analytics/AnalyticsPage").then((m) => ({ default: m.AnalyticsPage }))) },
      { path: "configuration", lazy: page(() => import("./pages/Configuration/ConfigurationPage").then((m) => ({ default: m.ConfigurationPage }))) },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
];
