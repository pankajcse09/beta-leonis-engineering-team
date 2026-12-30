import type { WorkflowEffect } from "../../lib/workflow/replay";
import { outlinePoint, type Box } from "./geometry";

type Tone = "hot" | "cool" | "done" | "error" | "review";

const COLOURS: Record<Tone, string> = {
  hot: "255,122,24",
  cool: "56,170,255",
  done: "70,224,150",
  error: "255,72,72",
  review: "255,196,64",
};

export interface FxTile extends Box {
  radius: number;
}

interface Comet {
  path: SVGPathElement;
  length: number;
  started: number;
  duration: number;
  tone: Tone;
  /** Travels the path from its end to its start. */
  reverse: boolean;
  target: string | null;
}

interface Sweep {
  tile: string;
  started: number;
  tone: Tone;
}

interface Spark {
  x: number;
  y: number;
  vx: number;
  vy: number;
  born: number;
  life: number;
  size: number;
  tone: Tone;
}

interface Camera {
  x: number;
  y: number;
  zoom: number;
}

const SWEEP_MS = 620;
const MAX_SPARKS = 420;
const ease = (t: number) => (t < 0.5 ? 2 * t * t : 1 - (-2 * t + 2) ** 2 / 2);

/**
 * Camera and light effects for the workflow canvas. Lives outside React: it
 * moves every frame, and only sleeps when nothing on screen is changing.
 */
export class WorkflowFx {
  zoomChanged: ((zoom: number) => void) | null = null;

  private readonly context: CanvasRenderingContext2D | null;
  private readonly sprites = new Map<Tone, HTMLCanvasElement>();
  private readonly surface: HTMLElement;
  private readonly world: HTMLElement;
  private readonly grid: HTMLElement;
  private readonly canvas: HTMLCanvasElement;
  private tiles = new Map<string, FxTile>();
  private burning: Array<{ id: string; tone: Tone }> = [];
  private comets: Comet[] = [];
  private sweeps: Sweep[] = [];
  private sparks: Spark[] = [];
  private camera: Camera = { x: 0, y: 0, zoom: 1 };
  private target: Camera = { x: 0, y: 0, zoom: 1 };
  private placed = false;
  private frame = 0;
  private last = 0;
  private width = 0;
  private height = 0;
  private ratio = 1;
  private still: boolean;

  constructor(surface: HTMLElement, world: HTMLElement, grid: HTMLElement, canvas: HTMLCanvasElement) {
    this.surface = surface;
    this.world = world;
    this.grid = grid;
    this.canvas = canvas;
    this.context = canvas.getContext("2d");
    this.still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
    this.resize();
  }

  destroy() {
    cancelAnimationFrame(this.frame);
    this.frame = -1;
  }

  resize() {
    this.width = this.surface.clientWidth;
    this.height = this.surface.clientHeight;
    this.ratio = Math.min(2, window.devicePixelRatio || 1);
    this.canvas.width = Math.round(this.width * this.ratio);
    this.canvas.height = Math.round(this.height * this.ratio);
    this.applyCamera();
    this.wake();
  }

  setTiles(tiles: Map<string, FxTile>) {
    this.tiles = tiles;
    this.wake();
  }

  /** Tiles that keep glowing: the working agent (hot) and its tools (cool). */
  setBurning(burning: Array<{ id: string; tone: "hot" | "cool" | "error" }>) {
    this.burning = burning;
    this.wake();
  }

  clear() {
    this.comets = [];
    this.sweeps = [];
    this.sparks = [];
  }

  // ---------------------------------------------------------------- camera

  get zoom() {
    return this.target.zoom;
  }

  lookAt(x: number, y: number, zoom = this.target.zoom) {
    this.target = { x, y, zoom };
    if (!this.placed || this.still) {
      this.camera = { ...this.target };
      this.placed = true;
      this.applyCamera();
    }
    this.zoomChanged?.(zoom);
    this.wake();
  }

  fit(bounds: { minX: number; minY: number; maxX: number; maxY: number }, visible: { width: number; height: number }) {
    const zoom = Math.min(visible.width / (bounds.maxX - bounds.minX), visible.height / (bounds.maxY - bounds.minY), 1);
    this.lookAt((bounds.minX + bounds.maxX) / 2, (bounds.minY + bounds.maxY) / 2, Math.max(0.25, zoom));
  }

  pan(dx: number, dy: number) {
    this.target.x -= dx / this.camera.zoom;
    this.target.y -= dy / this.camera.zoom;
    this.camera = { ...this.target };
    this.applyCamera();
    this.wake();
  }

  zoomBy(factor: number) {
    this.lookAt(this.target.x, this.target.y, Math.min(1.8, Math.max(0.25, this.target.zoom * factor)));
  }

  private applyCamera() {
    const { x, y, zoom } = this.camera;
    const left = this.width / 2 - x * zoom;
    const top = this.height / 2 - y * zoom;
    this.world.style.transform = `translate(${left}px, ${top}px) scale(${zoom})`;
    this.grid.style.setProperty("--cell", `${132 * zoom}px`);
    this.grid.style.backgroundPosition = `${left}px ${top}px`;
  }

  // ---------------------------------------------------------------- effects

  play(effects: WorkflowEffect[]) {
    if (this.still) return;
    const now = performance.now();
    const arrival = new Map<string, number>();

    for (const effect of effects) {
      if (effect.type === "handoff" || effect.type === "dispatch" || effect.type === "report") {
        const key =
          effect.type === "handoff"
            ? `${effect.from}->${effect.to}`
            : `dispatch->${effect.type === "report" ? effect.from : effect.to}`;
        const path = this.world.querySelector<SVGPathElement>(`[data-wire="${CSS.escape(key)}"]`);
        if (!path) continue;
        const length = path.getTotalLength();
        const duration = Math.max(620, Math.min(1500, length * 2.6));
        // A hand-off that continues another one waits for it to arrive.
        const started = effect.type === "handoff" ? (arrival.get(effect.from) ?? now) : now;
        if (effect.type === "handoff") arrival.set(effect.to, started + duration + SWEEP_MS * 0.6);
        const rework = effect.type === "dispatch" && effect.rework;
        this.comets.push({
          path,
          length,
          started,
          duration,
          tone: effect.type === "report" ? "cool" : rework ? "review" : "hot",
          reverse: effect.type === "report",
          target: effect.type === "handoff" || rework ? effect.to : null,
        });
      } else if (effect.type === "ignite") {
        this.sweeps.push({ tile: effect.node, started: now, tone: "hot" });
      } else {
        this.sweeps.push({ tile: effect.node, started: now, tone: effect.tone });
        this.burst(effect.node, effect.tone, 46);
      }
    }
    this.wake();
  }

  private burst(id: string, tone: Tone, count: number) {
    const tile = this.tiles.get(id);
    if (!tile) return;
    for (let i = 0; i < count; i += 1) this.sparkFrom(tile, Math.random(), tone, 1.6);
  }

  private sparkFrom(tile: FxTile, t: number, tone: Tone, force: number) {
    const [x, y] = outlinePoint(tile, tile.radius, t);
    const angle = Math.atan2(y - (tile.y + tile.height / 2), x - (tile.x + tile.width / 2)) + (Math.random() - 0.5) * 1.2;
    this.spark(x, y, angle, (8 + Math.random() * 34) * force, tone);
  }

  private spark(x: number, y: number, angle: number, speed: number, tone: Tone) {
    if (this.sparks.length >= MAX_SPARKS) return;
    this.sparks.push({
      x,
      y,
      vx: Math.cos(angle) * speed,
      vy: Math.sin(angle) * speed,
      born: performance.now(),
      life: 380 + Math.random() * 760,
      size: 0.9 + Math.random() * 1.9,
      tone,
    });
  }

  // ---------------------------------------------------------------- drawing

  private wake() {
    if (this.frame === 0) {
      this.last = performance.now();
      this.frame = requestAnimationFrame(this.tick);
    }
  }

  private readonly tick = (now: number) => {
    if (this.frame === -1) return;
    const elapsed = Math.min(64, now - this.last);
    this.last = now;

    const dx = this.target.x - this.camera.x;
    const dy = this.target.y - this.camera.y;
    const dz = this.target.zoom - this.camera.zoom;
    const moving = Math.abs(dx) > 0.3 || Math.abs(dy) > 0.3 || Math.abs(dz) > 0.001;
    if (moving) {
      const step = 1 - Math.exp(-elapsed / 300);
      this.camera = { x: this.camera.x + dx * step, y: this.camera.y + dy * step, zoom: this.camera.zoom + dz * step };
      this.applyCamera();
    }

    this.draw(now, elapsed);

    const lively =
      this.comets.length > 0 || this.sweeps.length > 0 || this.sparks.length > 0 || (this.burning.length > 0 && !this.still);
    this.frame = moving || lively ? requestAnimationFrame(this.tick) : 0;
  };

  private sprite(tone: Tone) {
    let sprite = this.sprites.get(tone);
    if (!sprite) {
      sprite = document.createElement("canvas");
      sprite.width = sprite.height = 64;
      const context = sprite.getContext("2d");
      if (context) {
        const glow = context.createRadialGradient(32, 32, 0, 32, 32, 32);
        glow.addColorStop(0, `rgba(${COLOURS[tone]},0.95)`);
        glow.addColorStop(0.28, `rgba(${COLOURS[tone]},0.42)`);
        glow.addColorStop(1, `rgba(${COLOURS[tone]},0)`);
        context.fillStyle = glow;
        context.fillRect(0, 0, 64, 64);
      }
      this.sprites.set(tone, sprite);
    }
    return sprite;
  }

  private glow(context: CanvasRenderingContext2D, x: number, y: number, size: number, tone: Tone, alpha: number) {
    context.globalAlpha = alpha;
    context.drawImage(this.sprite(tone), x - size, y - size, size * 2, size * 2);
  }

  private draw(now: number, elapsed: number) {
    const context = this.context;
    if (!context) return;
    const { x, y, zoom } = this.camera;
    const scale = zoom * this.ratio;
    context.setTransform(1, 0, 0, 1, 0, 0);
    context.clearRect(0, 0, this.canvas.width, this.canvas.height);
    if (this.still) return;
    context.setTransform(
      scale,
      0,
      0,
      scale,
      (this.width / 2) * this.ratio - x * scale,
      (this.height / 2) * this.ratio - y * scale,
    );
    context.globalCompositeOperation = "lighter";
    context.lineCap = "round";

    this.comets = this.comets.filter((comet) => this.drawComet(context, comet, now));
    this.sweeps = this.sweeps.filter((sweep) => this.drawSweep(context, sweep, now));
    for (const { id, tone } of this.burning) this.drawBurning(context, id, tone, now, elapsed);

    this.sparks = this.sparks.filter((spark) => {
      const age = (now - spark.born) / spark.life;
      if (age >= 1) return false;
      const seconds = elapsed / 1000;
      spark.x += spark.vx * seconds;
      spark.y += spark.vy * seconds;
      spark.vx *= 0.985;
      spark.vy = spark.vy * 0.985 - 5 * seconds;
      const alpha = (1 - age) * (0.65 + Math.random() * 0.35);
      this.glow(context, spark.x, spark.y, spark.size * 3.4, spark.tone, alpha * 0.8);
      context.globalAlpha = alpha;
      context.fillStyle = spark.tone === "hot" ? "#ffe2ad" : spark.tone === "cool" ? "#cdf0ff" : "#fff";
      context.fillRect(spark.x - spark.size / 2, spark.y - spark.size / 2, spark.size, spark.size);
      return true;
    });

    context.globalAlpha = 1;
    context.globalCompositeOperation = "source-over";
  }

  private drawComet(context: CanvasRenderingContext2D, comet: Comet, now: number) {
    if (!comet.path.isConnected) return false;
    const progress = (now - comet.started) / comet.duration;
    if (progress < 0) return true;
    const head = ease(Math.min(1, progress)) * comet.length;
    const tail = Math.min(head, comet.tone === "hot" ? 118 : 70);
    const points = 16;
    const at = (distance: number) => comet.path.getPointAtLength(comet.reverse ? comet.length - distance : distance);
    let previous = at(head);
    const front = previous;

    for (let i = 1; i <= points; i += 1) {
      const point = at(head - (tail * i) / points);
      const heat = 1 - i / points;
      this.glow(context, point.x, point.y, 9 + heat * 17, comet.tone, 0.1 + heat * 0.42);
      context.globalAlpha = heat;
      context.strokeStyle = comet.tone === "hot" ? "#ffd9a0" : "#bfeaff";
      context.lineWidth = 1.2 + heat * (comet.tone === "hot" ? 6 : 3);
      context.beginPath();
      context.moveTo(previous.x, previous.y);
      context.lineTo(point.x, point.y);
      context.stroke();
      previous = point;
    }
    this.glow(context, front.x, front.y, comet.tone === "hot" ? 36 : 22, comet.tone, 0.9);

    if (Math.random() < 0.75) {
      const behind = at(Math.max(0, head - Math.random() * tail));
      this.spark(behind.x, behind.y, Math.random() * Math.PI * 2, 10 + Math.random() * 30, comet.tone);
    }

    if (progress < 1) return true;
    if (comet.target) {
      this.sweeps.push({ tile: comet.target, started: now, tone: comet.tone });
      this.burst(comet.target, comet.tone, 14);
    }
    return false;
  }

  /** Fire runs both ways round the border from the input port, then fades. */
  private drawSweep(context: CanvasRenderingContext2D, sweep: Sweep, now: number) {
    const tile = this.tiles.get(sweep.tile);
    if (!tile) return false;
    const age = now - sweep.started;
    const reach = ease(Math.min(1, age / SWEEP_MS)) * 0.5;
    const fade = age < SWEEP_MS ? 1 : 1 - (age - SWEEP_MS) / 700;
    if (fade <= 0) return false;

    const colour = COLOURS[sweep.tone];
    for (const direction of [1, -1]) {
      context.beginPath();
      for (let i = 0; i <= 26; i += 1) {
        const [px, py] = outlinePoint(tile, tile.radius, direction * reach * (i / 26));
        if (i) context.lineTo(px, py);
        else context.moveTo(px, py);
      }
      for (const [width, alpha, stroke] of [
        [15, 0.14, `rgb(${colour})`],
        [7, 0.4, `rgb(${colour})`],
        [2.4, 0.95, "#fff3df"],
      ] as const) {
        context.globalAlpha = alpha * fade;
        context.lineWidth = width;
        context.strokeStyle = stroke;
        context.stroke();
      }
      const [hx, hy] = outlinePoint(tile, tile.radius, direction * reach);
      if (age < SWEEP_MS) {
        this.glow(context, hx, hy, 26, sweep.tone, 0.9);
        if (Math.random() < 0.7) this.sparkFrom(tile, direction * reach, sweep.tone, 1.3);
      }
    }
    return true;
  }

  private drawBurning(context: CanvasRenderingContext2D, id: string, tone: Tone, now: number, elapsed: number) {
    const tile = this.tiles.get(id);
    if (!tile) return;
    const speed = tone === "cool" ? 5200 : 3400;
    for (const offset of [0, 0.5]) {
      for (let i = 0; i < 9; i += 1) {
        const [px, py] = outlinePoint(tile, tile.radius, now / speed + offset - i * 0.011);
        this.glow(context, px, py, tone === "cool" ? 10 : 15, tone, 0.5 * (1 - i / 9));
      }
    }
    const rate = (tone === "cool" ? 9 : 34) / 1000;
    if (Math.random() < rate * elapsed) this.sparkFrom(tile, Math.random(), tone, tone === "cool" ? 0.6 : 1);
  }
}
