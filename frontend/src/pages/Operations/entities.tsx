import { hours, utc, type Column } from "../../components/common/ui";

export type FieldType = "text" | "number" | "int" | "select" | "datetime" | "reference";

export interface FieldDef {
  key: string;
  label: string;
  type: FieldType;
  options?: string[];
  ref?: { path: string; labelKey: string };
  required?: boolean;
  createOnly?: boolean; // not accepted by the PATCH schema
  hint?: string;
}

export interface EntityDef {
  key: string;
  label: string;
  path: string;
  defaultSort: string;
  columns: Column<Record<string, unknown>>[];
  fields: FieldDef[];
}

type Row = Record<string, unknown>;
const num = (k: string, header: string, digits = 1): Column<Row> => ({
  key: k, header, sortable: true, align: "right",
  render: (r) => (r[k] === null || r[k] === undefined ? "—" : Number(r[k]).toLocaleString("en-US", { maximumFractionDigits: digits })),
});  // prettier-ignore
const text = (k: string, header: string, sortable = true): Column<Row> => ({ key: k, header, sortable });
const time = (k: string, header: string): Column<Row> => ({ key: k, header, sortable: true, render: (r) => utc(r[k] as string | null) });

const VESSEL_CLASSES = ["FEEDER", "REGIONAL", "MAINLINE", "OTHER"];
const VISIT_STATUS = ["SCHEDULED", "ARRIVED", "BERTHED", "IN_SERVICE", "COMPLETED", "DEPARTED", "CANCELLED"];

export const ENTITIES: EntityDef[] = [
  {
    key: "vessels", label: "Vessels", path: "/vessels", defaultSort: "code",
    columns: [text("code", "Code"), text("name", "Name"), text("vessel_class", "Class"), num("length_m", "Length (m)"),
      num("beam_m", "Beam (m)"), num("draft_m", "Draft (m)"), num("capacity_teu", "TEU", 0), num("priority", "Priority", 0)],
    fields: [
      { key: "code", label: "Code", type: "text", required: true },
      { key: "name", label: "Name", type: "text", required: true },
      { key: "vessel_class", label: "Class", type: "select", options: VESSEL_CLASSES },
      { key: "length_m", label: "Length (m)", type: "number", required: true },
      { key: "beam_m", label: "Beam (m)", type: "number", required: true },
      { key: "draft_m", label: "Draft (m)", type: "number", required: true },
      { key: "capacity_teu", label: "Capacity (TEU)", type: "int" },
      { key: "priority", label: "Priority (1 = highest)", type: "int" },
    ],
  },
  {
    key: "vessel-visits", label: "Vessel visits", path: "/vessel-visits", defaultSort: "eta",
    columns: [text("visit_code", "Visit"), text("vessel_id", "Vessel id"), text("status", "Status"), time("eta", "ETA"),
      time("ata", "ATA"), time("berthing_time", "Berthing"), time("departure_time", "Departure"),
      num("container_volume", "Moves", 0),
      { key: "waiting_time_h", header: "Wait", align: "right", render: (r) => hours(r.waiting_time_h as number | null) },
      { key: "turnaround_time_h", header: "Turnaround", align: "right", render: (r) => hours(r.turnaround_time_h as number | null) }],
    fields: [
      { key: "vessel_id", label: "Vessel", type: "reference", ref: { path: "/vessels", labelKey: "code" }, required: true },
      { key: "visit_code", label: "Visit code", type: "text", required: true },
      { key: "status", label: "Status", type: "select", options: VISIT_STATUS },
      { key: "eta", label: "ETA (UTC)", type: "datetime", required: true },
      { key: "ata", label: "ATA (UTC)", type: "datetime" },
      { key: "berthing_time", label: "Berthing (UTC)", type: "datetime" },
      { key: "handling_start", label: "Handling start (UTC)", type: "datetime" },
      { key: "handling_end", label: "Handling end (UTC)", type: "datetime" },
      { key: "departure_time", label: "Departure (UTC)", type: "datetime" },
      { key: "import_moves", label: "Import moves", type: "int" },
      { key: "export_moves", label: "Export moves", type: "int" },
    ],
  },
  {
    key: "berths", label: "Berths", path: "/berths", defaultSort: "code",
    columns: [text("code", "Code"), text("name", "Name"), num("length_m", "Length (m)"), num("depth_m", "Depth (m)"),
      num("position_m", "Position (m)"), text("status", "Status")],
    fields: [
      { key: "code", label: "Code", type: "text", required: true },
      { key: "name", label: "Name", type: "text", required: true },
      { key: "length_m", label: "Length (m)", type: "number", required: true },
      { key: "depth_m", label: "Depth (m)", type: "number", required: true },
      { key: "position_m", label: "Quay position (m)", type: "number" },
      { key: "status", label: "Status", type: "select", options: ["AVAILABLE", "MAINTENANCE", "CLOSED"] },
    ],
  },
  {
    key: "cranes", label: "Cranes", path: "/cranes", defaultSort: "code",
    columns: [text("code", "Code"), text("name", "Name"), num("productivity_moves_per_hour", "Moves/h"), text("status", "Status")],
    fields: [
      { key: "code", label: "Code", type: "text", required: true },
      { key: "name", label: "Name", type: "text", required: true },
      { key: "productivity_moves_per_hour", label: "Productivity (moves/h)", type: "number", required: true },
      { key: "status", label: "Status", type: "select", options: ["OPERATIONAL", "MAINTENANCE", "FAILED", "OUT_OF_SERVICE"] },
    ],
  },
  {
    key: "yard-zones", label: "Yard zones", path: "/yard-zones", defaultSort: "code",
    columns: [text("code", "Code"), text("name", "Name"), text("zone_type", "Type"), num("capacity", "Capacity", 0),
      num("initial_occupancy", "Initial occupancy", 0), text("status", "Status")],
    fields: [
      { key: "code", label: "Code", type: "text", required: true },
      { key: "name", label: "Name", type: "text", required: true },
      { key: "zone_type", label: "Type", type: "select", options: ["IMPORT", "EXPORT", "MIXED"] },
      { key: "capacity", label: "Capacity (containers)", type: "int", required: true },
      { key: "initial_occupancy", label: "Initial occupancy", type: "int" },
      { key: "status", label: "Status", type: "select", options: ["ACTIVE", "CLOSED"] },
    ],
  },
  {
    key: "berth-assignments", label: "Berth assignments", path: "/berth-assignments", defaultSort: "start_time",
    columns: [text("visit_id", "Visit id"), text("berth_id", "Berth id"), time("start_time", "Start"), time("end_time", "End"),
      num("position_m", "Position (m)"), text("source", "Source", false)],
    fields: [
      { key: "visit_id", label: "Visit", type: "reference", ref: { path: "/vessel-visits", labelKey: "visit_code" }, required: true },
      { key: "berth_id", label: "Berth", type: "reference", ref: { path: "/berths", labelKey: "code" }, required: true },
      { key: "start_time", label: "Start (UTC)", type: "datetime", required: true },
      { key: "end_time", label: "End (UTC)", type: "datetime", required: true },
      { key: "position_m", label: "Position (m)", type: "number" },
    ],
  },
  {
    key: "crane-assignments", label: "Crane assignments", path: "/crane-assignments", defaultSort: "start_time",
    columns: [text("visit_id", "Visit id"), text("crane_id", "Crane id"), time("start_time", "Start"), time("end_time", "End"),
      num("moves_handled", "Moves", 0), text("source", "Source", false)],
    fields: [
      { key: "visit_id", label: "Visit", type: "reference", ref: { path: "/vessel-visits", labelKey: "visit_code" }, required: true },
      { key: "crane_id", label: "Crane", type: "reference", ref: { path: "/cranes", labelKey: "code" }, required: true },
      { key: "start_time", label: "Start (UTC)", type: "datetime", required: true },
      { key: "end_time", label: "End (UTC)", type: "datetime", required: true },
      { key: "moves_handled", label: "Moves handled", type: "int" },
    ],
  },
  {
    key: "maintenance-events", label: "Maintenance", path: "/maintenance-events", defaultSort: "start_time",
    columns: [text("resource_type", "Resource"), text("crane_id", "Crane id"), text("berth_id", "Berth id"),
      text("event_type", "Type"), time("start_time", "Start"), time("end_time", "End"), text("description", "Description", false)],
    fields: [
      { key: "resource_type", label: "Resource type", type: "select", options: ["CRANE", "BERTH"], required: true, createOnly: true },
      { key: "crane_id", label: "Crane (if CRANE)", type: "reference", ref: { path: "/cranes", labelKey: "code" }, createOnly: true },
      { key: "berth_id", label: "Berth (if BERTH)", type: "reference", ref: { path: "/berths", labelKey: "code" }, createOnly: true },
      { key: "event_type", label: "Type", type: "select", options: ["PLANNED_MAINTENANCE", "FAILURE", "CLOSURE"], required: true },
      { key: "start_time", label: "Start (UTC)", type: "datetime", required: true },
      { key: "end_time", label: "End (UTC)", type: "datetime", required: true },
      { key: "description", label: "Description", type: "text" },
    ],
  },
];  // prettier-ignore
