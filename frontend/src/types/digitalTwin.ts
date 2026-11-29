/** Mirrors backend `app/schemas/digital_twin.py` and `intelligence/digital_twin/state/model.py`. */
export type VesselPhase =
  | "EXPECTED"
  | "ARRIVED"
  | "WAITING"
  | "BERTHING"
  | "MOORED"
  | "HANDLING"
  | "UNBERTHING"
  | "DEPARTED";
export type CranePhase = "IDLE" | "WORKING" | "DOWN";

export interface VesselTwin {
  visit_code: string;
  vessel_code: string;
  name: string;
  vessel_class: string;
  length_m: number;
  priority: number;
  eta_h: number;
  phase: VesselPhase;
  arrival_h: number | null;
  berth: string | null;
  cranes: string[];
  moves_total: number;
  moves_done: number;
  blocked_by_yard: boolean;
  waiting_for_exports: boolean;
}

export interface BerthTwin {
  code: string;
  name: string;
  length_m: number;
  depth_m: number;
  position_m: number;
  occupant: string | null;
  closed: boolean;
}

export interface CraneTwin {
  code: string;
  name: string;
  productivity: number;
  phase: CranePhase;
  vessel: string | null;
  down_kind: string | null;
}

export interface TwinSummary {
  queue_length: number;
  berths_occupied: number;
  berths_closed: number;
  berths_total: number;
  cranes_working: number;
  cranes_down: number;
  cranes_idle: number;
  yard_occupancy: number;
  yard_capacity: number;
  yard_occupancy_ratio: number | null;
  vessels_arrived: number;
  vessels_departed: number;
  vessels_in_port: number;
  vessels_blocked_by_yard: number;
  moves_handled: number;
}

export interface TwinEvent {
  seq: number;
  time_h: number;
  event_type: string;
  visit_code: string | null;
  berth_code: string | null;
  crane_code: string | null;
  quantity: number | null;
}

export interface TwinState {
  run_id: number;
  time_h: number;
  sim_time: string;
  end_h: number;
  event_index: number;
  ended: boolean;
  summary: TwinSummary;
  queue: string[];
  vessels: VesselTwin[];
  berths: BerthTwin[];
  cranes: CraneTwin[];
  yard: { capacity: number; occupancy: number };
  recent_events: TwinEvent[];
  time_note: string;
}

export interface TwinLayout {
  run_id: number;
  dataset_id: number;
  dataset_name: string;
  strategy: string;
  seed: number;
  end_h: number;
  quay_length_m: number;
  berths: { code: string; name: string; length_m: number; position_m: number }[];
  cranes: { code: string; name: string; productivity: number }[];
  yard: { capacity: number; zones: { code: string; name: string; capacity: number }[]; note: string };
  note: string;
}

export interface TwinSession {
  id: string;
  run_id: number;
  playing: boolean;
  speed: number;
  end_h: number;
  state: TwinState;
}

export type ControlAction = "play" | "pause" | "step" | "step_back" | "seek" | "speed";
