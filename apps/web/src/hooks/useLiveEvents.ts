import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { incidentKeys } from "@/hooks/useIncidents";

export type LiveState = "connecting" | "live" | "offline";

const KINDS = ["incident", "evidence", "investigation"] as const;

/**
 * Subscribes to /api/events (SSE). Events only carry IDs, so each one just
 * invalidates the affected queries and TanStack Query refetches them. After a
 * reconnect, or a "reset" from the server (its listener restarted or this tab fell
 * behind), events may have been missed, so everything incident-related is refetched.
 */
export function useLiveEvents(enabled: boolean): LiveState {
  const client = useQueryClient();
  const [state, setState] = useState<LiveState>("connecting");

  useEffect(() => {
    if (!enabled) return;
    const source = new EventSource("/api/events", { withCredentials: true });
    let opened = false;
    const refetchAll = () => {
      void client.invalidateQueries({ queryKey: incidentKeys.all });
    };
    source.onopen = () => {
      setState("live");
      if (opened) refetchAll(); // reconnected: we may have missed events
      opened = true;
    };
    source.addEventListener("reset", refetchAll);
    source.onerror = () => {
      setState(source.readyState === EventSource.CLOSED ? "offline" : "connecting");
    };
    const onEvent = (event: MessageEvent<string>) => {
      let incidentId: string | undefined;
      try {
        incidentId = (JSON.parse(event.data) as { incident_id?: string }).incident_id;
      } catch {
        return;
      }
      void client.invalidateQueries({ queryKey: ["incidents", "list"] });
      if (incidentId) void client.invalidateQueries({ queryKey: incidentKeys.detail(incidentId) });
    };
    for (const kind of KINDS) source.addEventListener(kind, onEvent);
    return () => {
      source.close();
    };
  }, [enabled, client]);

  return enabled ? state : "offline";
}
