import { useEffect, useRef, useState } from "react";

import {
  errorMessage,
  getActivityEvents,
  getPlanDetails,
  getPlanEvents,
  getTerminalSessions,
  type ActivityEvent,
  type PlanDetails,
} from "../../api";

const POLL_MS = 1500;
/** Refresh the plan this often even when no event arrives. */
const REFRESH_EVERY = 4;

export interface LivePlan {
  details: PlanDetails | null;
  events: ActivityEvent[];
  /** IDs of the Claude Code sessions that are alive now. */
  sessions: string[] | null;
  error: string;
}

const EMPTY: LivePlan = { details: null, events: [], sessions: null, error: "" };

async function loadPlan(id: string) {
  const [details, terminals] = await Promise.all([getPlanDetails(id), getTerminalSessions().catch(() => null)]);
  return {
    details,
    sessions: terminals?.items.filter((session) => session.active).map((session) => session.session_id) ?? null,
  };
}

/**
 * Follow one plan through the existing API. New audit events are read with a
 * cursor; when some arrive the plan is reloaded and `onEvents` is told, so
 * the page can animate exactly what changed.
 */
export function useLivePlan(planId: string | null, onEvents: (events: ActivityEvent[]) => void): LivePlan {
  const [state, setState] = useState<{ planId: string | null; data: LivePlan }>({ planId: null, data: EMPTY });
  const listener = useRef(onEvents);

  useEffect(() => {
    listener.current = onEvents;
  }, [onEvents]);

  useEffect(() => {
    if (!planId) return;
    let active = true;
    let timer = 0;
    let cursor: number | null = null;
    let round = 0;

    const poll = async () => {
      try {
        if (cursor === null) {
          const [current, history] = await Promise.all([loadPlan(planId), getPlanEvents(planId)]);
          if (!active) return;
          cursor = history.items.at(-1)?.event_id ?? 0;
          setState({ planId, data: { ...current, events: history.items, error: "" } });
        } else {
          round += 1;
          const recent = await getActivityEvents(200, cursor);
          if (!active) return;
          cursor = Math.max(cursor, ...recent.items.map((event) => event.event_id));
          const fresh = recent.items
            .filter((event) => event.plan_id === planId)
            .sort((a, b) => a.event_id - b.event_id);

          if (fresh.length || round % REFRESH_EVERY === 0) {
            const latest = await loadPlan(planId);
            if (!active) return;
            setState((current) => ({
              planId,
              data: { ...latest, events: [...current.data.events, ...fresh], error: "" },
            }));
            if (fresh.length) listener.current(fresh);
          }
        }
      } catch (err) {
        if (!active) return;
        const error = errorMessage(err, "Unable to load the plan.");
        setState((current) => ({
          planId,
          data: current.planId === planId ? { ...current.data, error } : { ...EMPTY, error },
        }));
      }
      if (active) timer = window.setTimeout(() => void poll(), POLL_MS);
    };

    void poll();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [planId]);

  return state.planId === planId ? state.data : EMPTY;
}
