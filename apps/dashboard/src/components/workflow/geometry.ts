import type { GraphNode } from "../../lib/workflow/graph";

export interface Box {
  x: number;
  y: number;
  width: number;
  height: number;
}

export const ORCHESTRATOR_BOX = { width: 156, height: 74 };
export const TOOL_SIZE = 78;

export interface ToolBox extends Box {
  id: "instructions" | "claude" | "workspace" | "result";
  round: boolean;
}

/** Tool tiles fan out on the side of the agent that has free space. */
export function toolBoxes(node: GraphNode): ToolBox[] {
  const side = node.lane < 0 ? -1 : 1;
  const centre = node.x + node.width / 2;
  const edge = side > 0 ? node.y + node.height : node.y;
  const place = (offset: number, distance: number) => ({
    x: centre + offset - TOOL_SIZE / 2,
    y: edge + side * distance - TOOL_SIZE / 2,
    width: TOOL_SIZE,
    height: TOOL_SIZE,
  });
  return [
    { id: "instructions", round: true, ...place(-140, 128) },
    { id: "claude", round: true, ...place(0, 128) },
    { id: "workspace", round: true, ...place(140, 128) },
    { id: "result", round: false, ...place(0, 256) },
  ];
}

export function wirePath(from: Box, to: Box) {
  const x1 = from.x + from.width;
  const y1 = from.y + from.height / 2;
  const x2 = to.x;
  const y2 = to.y + to.height / 2;
  const bend = Math.max(46, (x2 - x1) * 0.5);
  return `M${x1} ${y1}C${x1 + bend} ${y1} ${x2 - bend} ${y2} ${x2} ${y2}`;
}

/** Vertical S-curve between the facing edges of two boxes. */
export function dropPath(from: Box, to: Box) {
  const down = to.y > from.y;
  const x1 = from.x + from.width / 2;
  const y1 = down ? from.y + from.height : from.y;
  const x2 = to.x + to.width / 2;
  const y2 = down ? to.y : to.y + to.height;
  const middle = (y1 + y2) / 2;
  return `M${x1} ${y1}C${x1} ${middle} ${x2} ${middle} ${x2} ${y2}`;
}

/** Point on a rounded rectangle's outline; `t` runs 0 to 1 from the left port, clockwise. */
export function outlinePoint(box: Box, radius: number, t: number): [number, number] {
  const { x, y, width: w, height: h } = box;
  const r = Math.min(radius, w / 2, h / 2);
  const arc = (Math.PI / 2) * r;
  const lengths = [h / 2 - r, arc, w - 2 * r, arc, h - 2 * r, arc, w - 2 * r, arc, h / 2 - r];
  let distance = (((t % 1) + 1) % 1) * lengths.reduce((sum, value) => sum + value, 0);
  let part = 0;
  while (part < lengths.length - 1 && distance > lengths[part]) {
    distance -= lengths[part];
    part += 1;
  }
  const angle = r ? distance / r : 0;
  switch (part) {
    case 0:
      return [x, y + h / 2 - distance];
    case 1:
      return [x + r - r * Math.cos(angle), y + r - r * Math.sin(angle)];
    case 2:
      return [x + r + distance, y];
    case 3:
      return [x + w - r + r * Math.sin(angle), y + r - r * Math.cos(angle)];
    case 4:
      return [x + w, y + r + distance];
    case 5:
      return [x + w - r + r * Math.cos(angle), y + h - r + r * Math.sin(angle)];
    case 6:
      return [x + w - r - distance, y + h];
    case 7:
      return [x + r - r * Math.sin(angle), y + h - r + r * Math.cos(angle)];
    default:
      return [x, y + h - r - distance];
  }
}
