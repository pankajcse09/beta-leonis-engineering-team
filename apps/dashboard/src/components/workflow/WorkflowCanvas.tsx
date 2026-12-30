import {
  useEffect,
  useImperativeHandle,
  useMemo,
  useRef,
  useState,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
  type Ref,
} from "react";

import {
  Check,
  FileCheck2,
  FileInput,
  FolderGit2,
  LocateFixed,
  Maximize2,
  Minus,
  Network,
  PackageCheck,
  Plus,
  Shield,
  ShieldAlert,
  ShieldCheck,
  Stamp,
  SquareTerminal,
  UserRound,
  Workflow,
  X,
  type LucideIcon,
} from "lucide-react";

import type { ActivityEvent } from "../../api";
import { AGENT_PROFILES } from "../../lib/workflow/agents";
import {
  orchestratorStatus,
  type GateResult,
  type GraphNode,
  type NodeState,
  type WorkflowGraph,
  type WorkflowSnapshot,
} from "../../lib/workflow/graph";
import { effectsFor, guardId } from "../../lib/workflow/replay";
import { WorkflowFx, type FxTile } from "./fx";
import { GUARD_SIZE, dropPath, guardBox, spokePath, toolBoxes, wirePath, type Box } from "./geometry";
import { STATE_LABELS } from "./labels";

export interface WorkflowCanvasHandle {
  play: (events: ActivityEvent[]) => void;
  reset: () => void;
}

const TOOL_INFO: Record<string, { label: string; icon: LucideIcon }> = {
  instructions: { label: "TASK.md", icon: FileInput },
  claude: { label: "Claude Code", icon: SquareTerminal },
  workspace: { label: "Workspace", icon: FolderGit2 },
  result: { label: "RESULT.md", icon: FileCheck2 },
};

/** Leave room for the tool's caption, so the next wire starts past it. */
const withLabel = (box: Box): Box => ({ ...box, height: box.height + 32 });

const GUARD_INFO: Record<GateResult, { label: string; icon: LucideIcon }> = {
  none: { label: "not checked yet", icon: Shield },
  checking: { label: "checking", icon: Shield },
  passed: { label: "passed", icon: ShieldCheck },
  stopped: { label: "stopped", icon: ShieldAlert },
};
const RAIL_LABEL = 440;

function spokeClass(state: NodeState, feedback: string | null | undefined) {
  if (state === "checking") return " live inward";
  if (feedback && (state === "running" || state === "queued")) return " live rework";
  return state === "running" ? " live" : "";
}

function tileIcon(node: GraphNode): { icon: LucideIcon; tint: string } {
  if (node.kind === "trigger") return { icon: UserRound, tint: "#fdba74" };
  if (node.kind === "gate") return { icon: Stamp, tint: "#fdba74" };
  if (node.kind === "end") return { icon: PackageCheck, tint: "#86efac" };
  return AGENT_PROFILES[node.agentId ?? ""] ?? { icon: Workflow, tint: "#cbd5e1" };
}

export function WorkflowCanvas({
  ref,
  graph,
  states,
  snapshot,
  focusId,
  selectedId,
  onSelect,
  panelOpen,
  onOpenOrchestrator,
  children,
}: {
  ref: Ref<WorkflowCanvasHandle>;
  graph: WorkflowGraph;
  states: Record<string, NodeState>;
  snapshot: WorkflowSnapshot;
  focusId: string;
  selectedId: string | null;
  onSelect: (id: string | null) => void;
  panelOpen: boolean;
  /** Only when the Orchestrator page manages the plan on show. */
  onOpenOrchestrator?: () => void;
  children?: ReactNode;
}) {
  const stage = useRef<HTMLDivElement>(null);
  const surface = useRef<HTMLDivElement>(null);
  const world = useRef<HTMLDivElement>(null);
  const grid = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const engine = useRef<WorkflowFx | null>(null);
  const drag = useRef<{ x: number; y: number; moved: boolean } | null>(null);

  const [following, setFollowing] = useState(true);

  const centreId = selectedId ?? focusId;
  const centre = graph.byId.get(centreId) ?? graph.nodes[0];
  const toolOwner = centre.taskId ? centre : null;
  const tools = useMemo(() => (toolOwner ? toolBoxes(toolOwner) : []), [toolOwner]);
  const ownerTask = toolOwner?.taskId ? snapshot.tasks[toolOwner.taskId] : undefined;
  const ownerState = toolOwner ? states[toolOwner.id] : "idle";
  const working = ownerState === "running";
  const headless = snapshot.requirements !== "none" && toolOwner?.agentId === "product_manager";
  const toolLit: Record<string, boolean> = {
    instructions: working || Boolean(ownerTask?.prepared),
    claude: working,
    workspace: working,
    result: ownerTask?.resultReady ?? false,
  };
  const litKey = Object.keys(toolLit).filter((id) => toolLit[id]).join(",");

  const rail = graph.orchestrator;
  const status = orchestratorStatus(graph, states, snapshot);
  // The rail is wider than the view, so its label stays with the tile in focus.
  const railLabel = Math.max(
    16,
    Math.min(rail.width - RAIL_LABEL - 16, centre.x + centre.width / 2 - RAIL_LABEL / 2 - rail.x),
  );
  const guards = useMemo(
    () =>
      rail.automatic
        ? rail.targets
            .map((id) => graph.byId.get(id)!)
            // The requirements are checked by you at their own gate.
            .filter((node) => node.agentId !== "product_manager")
            .map((node) => ({ node, box: guardBox(rail, node) }))
        : [],
    [graph, rail],
  );

  // Engine lifecycle.
  useEffect(() => {
    if (!stage.current || !surface.current || !world.current || !grid.current || !canvas.current) return;
    const fx = new WorkflowFx(surface.current, world.current, grid.current, canvas.current);
    engine.current = fx;

    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(() => fx.resize());
    observer?.observe(surface.current);

    // Trackpad pinch arrives as ctrl+wheel. Plain scrolling still moves the page.
    const element = stage.current;
    const onWheel = (event: WheelEvent) => {
      if (!event.ctrlKey && !event.metaKey) return;
      event.preventDefault();
      setFollowing(false);
      fx.zoomBy(Math.exp(-event.deltaY * 0.01));
    };
    element.addEventListener("wheel", onWheel, { passive: false });

    return () => {
      element.removeEventListener("wheel", onWheel);
      observer?.disconnect();
      fx.destroy();
      engine.current = null;
    };
  }, []);

  useEffect(() => {
    const tiles = new Map<string, FxTile>();
    for (const node of graph.nodes) {
      tiles.set(node.id, {
        x: node.x,
        y: node.y,
        width: node.width,
        height: node.height,
        radius: node.kind === "trigger" ? 34 : 13,
      });
    }
    for (const tool of tools) tiles.set(`tool:${tool.id}`, { ...tool, radius: tool.round ? tool.width / 2 : 13 });
    for (const { node, box } of guards) tiles.set(guardId(node.id), { ...box, radius: GUARD_SIZE / 2 });
    engine.current?.setTiles(tiles);
  }, [graph, tools, guards]);

  useEffect(() => {
    engine.current?.setBurning([
      ...graph.nodes
        .filter((node) => states[node.id] === "running" || states[node.id] === "error")
        .map((node) => ({ id: node.id, tone: states[node.id] === "error" ? ("error" as const) : ("hot" as const) })),
      ...litKey
        .split(",")
        .filter(Boolean)
        .map((id) => ({ id: `tool:${id}`, tone: "cool" as const })),
    ]);
  }, [graph, states, litKey]);

  // The camera follows the work, or shows the tile that was picked.
  useEffect(() => {
    if (!following && !selectedId) return;
    const width = stage.current?.clientWidth ?? 1000;
    const height = stage.current?.clientHeight ?? 700;
    // Fit the rail above the agent and the tools below it.
    const zoom = Math.max(0.74, Math.min(1, height / 760, width / 760));
    // Tiles on a lower step stay lower in the view, so the rail is still visible.
    const middle = centre.y + centre.height / 2;
    const y = centre.taskId ? 44 + middle * 0.3 : middle;
    const shift = panelOpen && width > 900 ? 170 / zoom : 0;
    engine.current?.lookAt(centre.x + centre.width / 2 + shift, y, zoom);
  }, [centre, following, selectedId, panelOpen]);

  useImperativeHandle(
    ref,
    () => ({
      play: (events) => engine.current?.play(events.flatMap((event) => effectsFor(event, graph))),
      reset: () => engine.current?.clear(),
    }),
    [graph],
  );

  const showAll = () => {
    setFollowing(false);
    onSelect(null);
    const element = stage.current;
    if (element) engine.current?.fit(graph.bounds, { width: element.clientWidth - 60, height: element.clientHeight - 130 });
  };

  const onPointerDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (event.button !== 0 || (event.target as HTMLElement).closest("button, select, input, a, .wf-panel, .wf-bar")) return;
    drag.current = { x: event.clientX, y: event.clientY, moved: false };
    event.currentTarget.setPointerCapture(event.pointerId);
  };

  const onPointerMove = (event: ReactPointerEvent<HTMLDivElement>) => {
    const start = drag.current;
    if (!start) return;
    const dx = event.clientX - start.x;
    const dy = event.clientY - start.y;
    if (!start.moved && Math.hypot(dx, dy) < 4) return;
    if (!start.moved) setFollowing(false);
    drag.current = { x: event.clientX, y: event.clientY, moved: true };
    engine.current?.pan(dx, dy);
  };

  const onPointerUp = () => {
    if (drag.current && !drag.current.moved) onSelect(null);
    drag.current = null;
  };

  const wireState = (from: string, to: string) => {
    if (states[from] !== "completed") return "waiting";
    return states[to] === "idle" || states[to] === "cancelled" ? "ready" : "done";
  };

  return (
    <div
      className="wf-stage"
      ref={stage}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerUp}
    >
      <div className="wf-surface" ref={surface}>
        <div className="wf-grid" ref={grid} aria-hidden="true" />

        <div className="wf-world" ref={world}>
          <svg className="wf-wires" aria-hidden="true">
            <defs>
              <marker id="wf-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto">
                <path d="M0 0.6L7.4 4L0 7.4z" />
              </marker>
            </defs>
            {graph.orchestrator.targets.map((id) => (
              <path
                key={id}
                data-wire={`dispatch->${id}`}
                className={`wf-link${spokeClass(states[id], snapshot.tasks[id]?.feedback)}`}
                d={spokePath(rail, graph.byId.get(id)!)}
              />
            ))}
            {toolOwner &&
              tools.map((tool) => (
                <path
                  key={tool.id}
                  className={`wf-link tool${toolLit[tool.id] ? " live" : ""}${tool.id === "instructions" ? " inward" : ""}`}
                  d={dropPath(tool.id === "result" ? withLabel(tools[1]) : toolOwner, tool)}
                />
              ))}
            {graph.edges.map((edge) => (
              <path
                key={edge.id}
                data-wire={edge.id}
                className={`wf-wire ${wireState(edge.from, edge.to)}`}
                d={wirePath(graph.byId.get(edge.from)!, graph.byId.get(edge.to)!)}
                markerEnd="url(#wf-arrow)"
              />
            ))}
          </svg>

          <div
            className={`wf-rail ${status.state}`}
            style={{ left: rail.x, top: rail.y, width: rail.width, height: rail.height }}
          >
            <button
              type="button"
              className="wf-rail-label"
              style={{ width: RAIL_LABEL, transform: `translateX(${railLabel}px)` }}
              disabled={!onOpenOrchestrator}
              title={onOpenOrchestrator ? "Open the Orchestrator" : undefined}
              onClick={onOpenOrchestrator}
            >
              {rail.automatic ? <Network size={22} /> : <UserRound size={22} />}
              <strong>{rail.automatic ? "Orchestrator" : "Execution queue"}</strong>
              <small>{status.text}</small>
            </button>
          </div>

          {graph.nodes.map((node) => {
            const state = states[node.id];
            const { icon: Icon, tint } = tileIcon(node);
            const wide = node.kind === "agent";
            const task = node.taskId ? snapshot.tasks[node.taskId] : undefined;
            return (
              <button
                key={node.id}
                type="button"
                data-node={node.id}
                data-state={state}
                className={`wf-tile ${node.kind} ${state}${selectedId === node.id ? " selected" : ""}`}
                style={{ left: node.x, top: node.y, width: node.width, height: node.height }}
                aria-pressed={selectedId === node.id}
                aria-label={`${node.label}: ${STATE_LABELS[state]}. ${node.detail}`}
                onClick={() => onSelect(selectedId === node.id ? null : node.id)}
                onFocus={(event) => {
                  if (!event.currentTarget.matches(":focus-visible")) return;
                  setFollowing(false);
                  engine.current?.lookAt(node.x + node.width / 2, node.y + node.height / 2);
                }}
              >
                {node.kind !== "trigger" && <i className="wf-port in" />}
                {node.kind !== "end" && <i className="wf-port out" />}
                <Icon className="wf-icon" size={wide ? 32 : 36} strokeWidth={1.7} style={{ color: tint }} />
                {wide && (
                  <span className="wf-copy">
                    <strong>{node.label}</strong>
                    <small>{node.detail}</small>
                  </span>
                )}
                {Boolean(task?.rounds) && (
                  <span className="wf-rounds" title={`Sent back ${task!.rounds} time${task!.rounds > 1 ? "s" : ""}`}>
                    Round {task!.rounds + 1}
                  </span>
                )}
                {state === "completed" && (
                  <i className="wf-mark">
                    <Check size={11} strokeWidth={3.4} />
                  </i>
                )}
                {state === "error" && (
                  <i className="wf-mark">
                    <X size={11} strokeWidth={3.4} />
                  </i>
                )}
                <span className="wf-state">{STATE_LABELS[state]}</span>
                {!wide && (
                  <span className="wf-caption">
                    <strong>{node.label}</strong>
                  </span>
                )}
              </button>
            );
          })}

          {guards.map(({ node, box }) => {
            const gate = snapshot.tasks[node.id]?.gate ?? "none";
            const { label, icon: Icon } = GUARD_INFO[gate];
            return (
              <div
                key={node.id}
                className={`wf-guard ${gate}`}
                data-guard={node.id}
                style={{ left: box.x, top: box.y, width: box.width, height: box.height }}
                role="img"
                aria-label={`Security gate for ${node.label}: ${label}`}
                title={`Security gate: ${label}`}
              >
                <Icon size={20} strokeWidth={2} />
              </div>
            );
          })}

          {tools.map((tool) => {
            const info = TOOL_INFO[tool.id];
            const label = headless && tool.id === "result" ? "Requirements" : info.label;
            return (
              <div
                key={tool.id}
                className={`wf-tool${tool.round ? " round" : ""}${toolLit[tool.id] ? " live" : ""}`}
                data-tool={tool.id}
                style={{ left: tool.x, top: tool.y, width: tool.width, height: tool.height }}
              >
                <info.icon size={28} strokeWidth={1.6} />
                <span>{label}</span>
              </div>
            );
          })}
        </div>

        <canvas className="wf-fx" ref={canvas} aria-hidden="true" />
      </div>

      {children}

      <div className="wf-camera wf-bar" role="group" aria-label="View">
        <button
          type="button"
          className={following && !selectedId ? "active" : ""}
          aria-pressed={following && !selectedId}
          onClick={() => {
            onSelect(null);
            setFollowing(true);
          }}
          title="Keep the working agent in view"
        >
          <LocateFixed size={15} /> Follow
        </button>
        <button type="button" onClick={showAll} title="Show the whole workflow">
          <Maximize2 size={15} /> Show all
        </button>
        <button type="button" aria-label="Zoom out" onClick={() => { setFollowing(false); engine.current?.zoomBy(1 / 1.25); }}>
          <Minus size={15} />
        </button>
        <button type="button" aria-label="Zoom in" onClick={() => { setFollowing(false); engine.current?.zoomBy(1.25); }}>
          <Plus size={15} />
        </button>
      </div>
    </div>
  );
}
