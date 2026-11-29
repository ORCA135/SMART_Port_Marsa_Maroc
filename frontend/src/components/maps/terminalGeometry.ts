import type { TwinLayout, TwinState, VesselTwin } from "../../types/digitalTwin";

/** Pure layout maths for the schematic view (no React, unit-testable). */
export const VIEW = {
  width: 1000,
  height: 400,
  margin: 24,
  parkWidth: 150, // right-hand strip for unassigned cranes
  anchorageY: 18,
  craneY: 104,
  hullY: 140,
  quayY: 182,
  berthLabelY: 204,
  yardY: 262,
  yardHeight: 44,
};

export interface BerthBox {
  code: string;
  x: number;
  width: number;
  occupant: string | null;
  closed: boolean;
}

export interface HullBox {
  vessel: VesselTwin;
  x: number;
  y: number;
  width: number;
}

export interface CraneMark {
  code: string;
  x: number;
  y: number;
  phase: string;
  vessel: string | null;
  downKind: string | null;
}

export interface Geometry {
  scale: number;
  quayX: number;
  quayWidth: number;
  berths: BerthBox[];
  berthed: HullBox[];
  anchorage: HullBox[];
  cranes: CraneMark[];
  parkX: number;
}

export function terminalGeometry(layout: TwinLayout, state: TwinState): Geometry {
  const quayX = VIEW.margin;
  const quayWidth = VIEW.width - 2 * VIEW.margin - VIEW.parkWidth;
  const scale = layout.quay_length_m > 0 ? quayWidth / layout.quay_length_m : 1;
  const byCode = new Map(state.berths.map((b) => [b.code, b]));
  const berths: BerthBox[] = layout.berths.map((b) => ({
    code: b.code,
    x: quayX + b.position_m * scale,
    width: b.length_m * scale,
    occupant: byCode.get(b.code)?.occupant ?? null,
    closed: byCode.get(b.code)?.closed ?? false,
  }));
  const vessels = new Map(state.vessels.map((v) => [v.visit_code, v]));

  const berthed: HullBox[] = [];
  for (const box of berths) {
    const v = box.occupant ? vessels.get(box.occupant) : undefined;
    if (!v) continue;
    const width = Math.min(v.length_m * scale, box.width);
    berthed.push({ vessel: v, x: box.x + (box.width - width) / 2, y: VIEW.hullY, width });
  }

  // waiting vessels in queue order, then those just arrived (berth request in progress)
  const waiting = [
    ...state.queue.map((c) => vessels.get(c)).filter((v): v is VesselTwin => Boolean(v)),
    ...state.vessels.filter((v) => v.phase === "ARRIVED"),
  ];
  const anchorage: HullBox[] = [];
  let x = quayX;
  for (const v of waiting) {
    const width = Math.max(36, Math.min(110, v.length_m * scale * 0.6));
    if (x + width > quayX + quayWidth) break; // overflow is reported in text
    anchorage.push({ vessel: v, x, y: VIEW.anchorageY + 24, width });
    x += width + 14;
  }

  const hulls = new Map(berthed.map((h) => [h.vessel.visit_code, h]));
  const parkX = quayX + quayWidth + 24;
  const cranes: CraneMark[] = [];
  const parked = state.cranes.filter((c) => c.phase !== "WORKING" || !c.vessel || !hulls.has(c.vessel));
  for (const hull of berthed) {
    const assigned = state.cranes.filter((c) => c.phase === "WORKING" && c.vessel === hull.vessel.visit_code);
    assigned.forEach((c, i) => {
      cranes.push({
        code: c.code,
        x: hull.x + ((i + 1) * hull.width) / (assigned.length + 1),
        y: VIEW.craneY,
        phase: c.phase,
        vessel: c.vessel,
        downKind: c.down_kind,
      });
    });
  }
  parked.forEach((c, i) => {
    cranes.push({
      code: c.code,
      x: parkX + 30 + (i % 3) * 40,
      y: VIEW.craneY - 22 + Math.floor(i / 3) * 52,
      phase: c.phase,
      vessel: null,
      downKind: c.down_kind,
    });
  });
  return { scale, quayX, quayWidth, berths, berthed, anchorage, cranes, parkX };
}

export function vesselStatusLabel(v: VesselTwin): string {
  if (v.blocked_by_yard) return "BLOCKED: yard full";
  if (v.waiting_for_exports) return "waiting for exports";
  if (v.phase === "MOORED" && v.cranes.length === 0) return "MOORED: no crane";
  if (v.phase === "HANDLING" && v.moves_total > 0) {
    return `HANDLING ${Math.round((100 * v.moves_done) / v.moves_total)}%`;
  }
  return v.phase;
}
