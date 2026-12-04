/** Mirrors faultline_api/demo.py and routes/costs.py (ADR 0011). */

export interface DemoFault {
  id: string;
  title: string;
  description: string;
  expect: string;
}

export interface DemoStatus {
  enabled: boolean;
  menu: DemoFault[];
  active: { id: string; fault: string; title: string; started_at: string; ends_at: string } | null;
  cooldown_until: string | null;
  remaining_for_you: number;
}

export interface Costs {
  monthly_cost_inr: number;
  live: {
    llm_tokens_today: number;
    llm_daily_budget: number;
    faultline_db_bytes: number;
    prometheus_tsdb_bytes: number | null;
  };
  free_tiers: { service: string; use: string; limit: string }[];
}
