import { useEffect, useRef, useState } from "react";

import { FitAddon } from "@xterm/addon-fit";
import { Terminal } from "@xterm/xterm";
import "@xterm/xterm/css/xterm.css";

import { TERMINAL_THEMES, useTheme } from "../lib/theme";

import { Lock, Square, Terminal as TerminalIcon } from "lucide-react";

import {
  errorMessage,
  stopTerminalSession,
  terminalStreamUrl,
  type TerminalSession,
} from "../api";
import {
  StatusBadge,
} from "./common";
import {
  formatDateTime,
  useToast,
} from "../lib/ui";

type Connection = "connecting" | "connected" | "closed" | "error";

/**
 * Interactive Claude Code terminal.
 *
 * Bytes come from a real PTY on the Beta Leonis backend. Keystrokes are sent
 * back verbatim, so Claude Code's own permission prompts are answered
 * here by the human operator.
 */
export function TerminalPanel({
  session,
  onSessionUpdate,
}: {
  session: TerminalSession;
  onSessionUpdate?: (session: TerminalSession) => void;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const updateRef = useRef(onSessionUpdate);
  const [connection, setConnection] = useState<Connection>("connecting");
  const [live, setLive] = useState<TerminalSession>(session);
  const [stopping, setStopping] = useState(false);
  const notify = useToast();
  const { resolved: theme } = useTheme();
  const themeRef = useRef(theme);
  const terminalRef = useRef<Terminal | null>(null);

  useEffect(() => {
    themeRef.current = theme;
    if (terminalRef.current) terminalRef.current.options.theme = { ...TERMINAL_THEMES[theme] };
  }, [theme]);

  useEffect(() => {
    updateRef.current = onSessionUpdate;
  }, [onSessionUpdate]);

  const sessionId = session.session_id;

  useEffect(() => {
    if (!containerRef.current) return;

    const terminal = new Terminal({
      cursorBlink: true,
      fontFamily: "'SF Mono', Menlo, Monaco, 'Cascadia Code', monospace",
      fontSize: 12,
      lineHeight: 1.15,
      scrollback: 5000,
      allowProposedApi: false,
      theme: { ...TERMINAL_THEMES[themeRef.current] },
    });
    const fit = new FitAddon();
    terminal.loadAddon(fit);
    terminal.open(containerRef.current);
    terminalRef.current = terminal;

    const socket = new WebSocket(terminalStreamUrl(sessionId));
    socket.binaryType = "arraybuffer";

    const sendResize = () => {
      try {
        fit.fit();
      } catch {
        return;
      }
      if (socket.readyState === WebSocket.OPEN) {
        socket.send(JSON.stringify({ type: "resize", cols: terminal.cols, rows: terminal.rows }));
      }
    };

    socket.onopen = () => {
      setConnection("connected");
      sendResize();
      terminal.focus();
    };

    socket.onmessage = (event) => {
      if (typeof event.data === "string") {
        try {
          const message = JSON.parse(event.data);
          if (message.type === "status" && message.session) {
            setLive(message.session);
            updateRef.current?.(message.session);
          }
        } catch {
          /* ignore malformed control frames */
        }
        return;
      }
      terminal.write(new Uint8Array(event.data as ArrayBuffer));
    };

    socket.onerror = () => setConnection("error");
    socket.onclose = () => setConnection((current) => (current === "error" ? current : "closed"));

    const input = terminal.onData((data) => {
      if (socket.readyState === WebSocket.OPEN) {
        socket.send(JSON.stringify({ type: "input", data }));
      }
    });

    const observer = new ResizeObserver(() => sendResize());
    observer.observe(containerRef.current);

    return () => {
      observer.disconnect();
      input.dispose();
      socket.close();
      terminalRef.current = null;
      terminal.dispose();
    };
  }, [sessionId]);

  const stop = async () => {
    setStopping(true);
    try {
      const updated = await stopTerminalSession(sessionId);
      setLive(updated);
      onSessionUpdate?.(updated);
      notify("info", "Claude Code session stopped.");
    } catch (err) {
      notify("error", errorMessage(err, "Unable to stop the session."));
    } finally {
      setStopping(false);
    }
  };

  return (
    <section className="terminal-panel" aria-label="Claude Code terminal">
      <header className="terminal-header">
        <div className="terminal-title">
          <TerminalIcon size={16} />
          <strong>Claude Code</strong>
          <StatusBadge status={live.status} />
          <span className={`connection-pill ${connection}`}>{connection}</span>
        </div>
        <div className="terminal-meta">
          <span>PID {live.pid ?? "—"}</span>
          {live.exit_code !== null && <span>Exit {live.exit_code}</span>}
          <span>Started {formatDateTime(live.started_at)}</span>
          <button
            type="button"
            className="danger-button small"
            onClick={() => void stop()}
            disabled={!live.active || stopping}
          >
            <Square size={13} />
            {stopping ? "Stopping…" : "Stop session"}
          </button>
        </div>
      </header>
      <div className="terminal-notice">
        <Lock size={12} />
        Runs as your macOS user in <code>{live.workspace}</code>. Not a sandbox — review every
        permission prompt before answering.
      </div>
      <div className="terminal-container" ref={containerRef} />
      {!live.active && (
        <div className="terminal-ended">
          Session {live.status}
          {live.exit_code !== null ? ` (exit code ${live.exit_code})` : ""} at{" "}
          {formatDateTime(live.ended_at)}.
        </div>
      )}
    </section>
  );
}
