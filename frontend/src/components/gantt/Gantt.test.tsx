import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { planToGantt } from "../../pages/Optimization/OptimizationPage";
import type { PlanRow } from "../../types/models";
import { Gantt, ganttScale, ganttWidth, tickStep } from "./Gantt";

const PLAN: PlanRow[] = [
  { visit_code: "VIS-0001", berth_code: "B2", berth_start_h: 0, handling_start_h: 1, handling_end_h: 9, departure_h: 9.5, n_cranes: 2, cranes: ["QC02", "QC01"] },
  { visit_code: "VIS-0002", berth_code: "B1", berth_start_h: 4, handling_start_h: 5, handling_end_h: 20, departure_h: 20.5, n_cranes: 1, cranes: ["QC03"] },
];  // prettier-ignore

describe("Gantt geometry", () => {
  it("maps time linearly into the plot area and clamps outside values", () => {
    const x = ganttScale(0, 100, 900);
    expect(x(0)).toBe(70);
    expect(x(50)).toBe(70 + 450);
    expect(x(100)).toBe(970);
    expect(x(-5)).toBe(70);
    expect(x(1e6)).toBe(970);
  });

  it("chooses at most the allowed number of ticks", () => {
    expect(tickStep(10)).toBe(1);
    expect(tickStep(100)).toBe(12);
    expect(tickStep(720)).toBe(72);
    expect(720 / tickStep(720)).toBeLessThanOrEqual(12);
    expect(tickStep(720, 40)).toBe(24);
  });

  it("keeps a readable pixel scale for long horizons", () => {
    expect(ganttWidth(0, 20)).toBe(1000); // short plans fill the minimum width
    expect(ganttWidth(0, 720)).toBe(70 + 10 + 720 * 4); // 4 px per simulated hour
  });

  it("derives berth and crane lanes from a plan", () => {
    const g = planToGantt(PLAN);
    expect(g.berthLanes).toEqual(["B1", "B2"]);
    expect(g.craneLanes).toEqual(["QC01", "QC02", "QC03"]);
    expect(g.end).toBe(20.5);
    expect(g.berths[0]).toMatchObject({ lane: "B2", start: 0, end: 9.5, inner: [1, 9] });
    expect(g.cranes.filter((c) => c.id.startsWith("VIS-0001"))).toHaveLength(2);
  });

  it("renders one accessible bar per item", () => {
    const g = planToGantt(PLAN);
    render(<Gantt title="Berths" lanes={g.berthLanes.map((b) => ({ id: b, label: b }))} items={g.berths} end={g.end} />);
    expect(screen.getByRole("img", { name: /Berths: 2 bars/ })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /VIS-0002 at B1: berth 4–20.5 h/ })).toBeInTheDocument();
  });
});
