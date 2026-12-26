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
  PackageCheck,
  Plus,
  Rotate3d,
  Stamp,
  SquareTerminal,
  UserRound,
  Workflow,
  X,
  type LucideIcon,
} from "lucide-react";

import type { ActivityEvent } from "../../api";
import { AGENT_PROFILES } from "../../lib/workflow/agents";
import type { GraphNode, NodeState, WorkflowGraph, WorkflowSnapshot } from "../../lib/workflow/graph";
import { effectsFor } from "../../lib/workflow/replay";
import { WorkflowFx, type FxTile } from "./fx";
import { ORCHESTRATOR_BOX, dropPath, toolBoxes, wirePath, type Box } from "./geometry";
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

const ORCHESTRATOR = "orchestrator";

/** Leave room for the tool's caption, so the next wire starts past it. */
const withLabel = (box: Box, lane: number): Box => ({
  ...box,
  y: lane < 0 ? box.y - 32 : box.y,
  height: box.height + 32,
});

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
  const [tilted, setTilted] = useState(true);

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

  const orchestratorBox = { ...graph.orchestrator, ...ORCHESTRATOR_BOX };
  const activeDispatch = graph.orchestrator.targets.find(
    // On gated plans you can still start a task yourself; the chain did not send that one.
    (id) => states[id] === "running" && (!graph.orchestrator.automatic || snapshot.tasks[id]?.automatic),
  );
  const chainState = snapshot.pausedReason ? "paused" : activeDispatch ? "active" : "standby";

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
    engine.current?.setTiles(tiles);
  }, [graph, tools]);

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
    const side = centre.lane < 0 ? -1 : 1;
    const width = stage.current?.clientWidth ?? 1000;
    const zoom = width < 720 ? 0.78 : 1;
    const drop = centre.taskId ? 122 * side : 0;
    const shift = panelOpen && width > 900 ? 170 / zoom : 0;
    engine.current?.lookAt(centre.x + centre.width / 2 + shift, centre.y + centre.height / 2 + drop, zoom);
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
      className={`wf-stage${tilted ? " tilted" : ""}`}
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
                className={`wf-link${id === activeDispatch ? " live" : ""}`}
                d={dropPath(orchestratorBox, graph.byId.get(id)!)}
              />
            ))}
            {toolOwner &&
              tools.map((tool) => (
                <path
                  key={tool.id}
                  className={`wf-link tool${toolLit[tool.id] ? " live" : ""}${tool.id === "instructions" ? " inward" : ""}`}
                  d={dropPath(tool.id === "result" ? withLabel(tools[1], toolOwner.lane) : toolOwner, tool)}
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
            className={`wf-tile orchestrator ${chainState}`}
            style={{ left: orchestratorBox.x, top: orchestratorBox.y, width: orchestratorBox.width, height: orchestratorBox.height }}
            data-node={ORCHESTRATOR}
          >
            {graph.orchestrator.automatic ? <Workflow size={24} /> : <UserRound size={24} />}
            <span>
              <strong>{graph.orchestrator.automatic ? "Auto-chain" : "Execution queue"}</strong>
              <small>
                {chainState === "paused"
                  ? "Paused"
                  : !graph.orchestrator.automatic
                    ? "You start each task"
                    : chainState === "active"
                      ? "Running a task"
                      : "Standing by"}
              </small>
            </span>
          </div>

          {graph.nodes.map((node) => {
            const state = states[node.id];
            const { icon: Icon, tint } = tileIcon(node);
            const wide = node.kind === "agent";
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

          {tools.map((tool) => {
            const info = TOOL_INFO[tool.id];
            const label = headless && tool.id === "result" ? "Requirements" : info.label;
            return (
              <div
                key={tool.id}
                className={`wf-tool${tool.round ? " round" : ""}${toolLit[tool.id] ? " live" : ""}${toolOwner && toolOwner.lane < 0 ? " above" : ""}`}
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
        <button type="button" className={tilted ? "active" : ""} aria-pressed={tilted} onClick={() => setTilted((value) => !value)} title="Tilt the view">
          <Rotate3d size={15} /> Tilt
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
