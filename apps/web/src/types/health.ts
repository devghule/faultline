/** Mirrors `Health` in apps/api/src/faultline_api/main.py. */
export interface Health {
  status: string;
  version: string;
  env: "development" | "production";
}
