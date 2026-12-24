import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";

import {
  AlertCircle,
  Bot,
  CheckCircle2,
  Copy,
  Info,
  RefreshCw,
  X,
} from "lucide-react";

import { AGENT_ICONS, ToastContext, agentName, type ToastTone } from "../lib/ui";

export function StatusBadge({ status, label }: { status: string; label?: string }) {
  const normalized = (status || "unknown").toLowerCase();

  return (
    <span className={`status-badge ${normalized.replaceAll("_", "-").replaceAll(" ", "-")}`}>
      <span className="status-dot" />
      {label ?? normalized.replaceAll("_", " ")}
    </span>
  );
}

export function RiskBadge({ risk }: { risk: string }) {
  return <span className={`risk risk-${risk}`}>{risk}</span>;
}

export function AgentChip({ agentId }: { agentId: string }) {
  const Icon = AGENT_ICONS[agentId] || Bot;
  return (
    <span className="agent-chip">
      <Icon size={12} />
      {agentName(agentId)}
    </span>
  );
}

export function EmptyState({
  icon: Icon,
  title,
  children,
}: {
  icon: typeof Bot;
  title: string;
  children?: ReactNode;
}) {
  return (
    <div className="empty-state">
      <Icon size={28} />
      <h3>{title}</h3>
      {children && <p>{children}</p>}
    </div>
  );
}

export function LoadingBlock({ label }: { label: string }) {
  return (
    <div className="loading-state" role="status">
      <RefreshCw className="spinning" size={22} />
      {label}
    </div>
  );
}

export function InlineError({ message, errors }: { message: string; errors?: string[] }) {
  if (!message) return null;
  return (
    <div className="inline-error" role="alert">
      <AlertCircle size={16} />
      <div>
        <strong>{message}</strong>
        {errors && errors.length > 0 && (
          <ul>
            {errors.map((error) => (
              <li key={error}>{error}</li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

export function CopyField({ label, value }: { label: string; value: string }) {
  const [copied, setCopied] = useState(false);

  return (
    <div className="copy-field">
      <span className="field-label">{label}</span>
      <div className="copy-row">
        <code>{value}</code>
        <button
          type="button"
          className="icon-button"
          title={`Copy ${label.toLowerCase()}`}
          aria-label={`Copy ${label.toLowerCase()}`}
          onClick={() => {
            void navigator.clipboard?.writeText(value).then(() => {
              setCopied(true);
              window.setTimeout(() => setCopied(false), 1500);
            });
          }}
        >
          {copied ? <CheckCircle2 size={14} /> : <Copy size={14} />}
        </button>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------
// Dialog
// ------------------------------------------------------------------

export function Dialog({
  title,
  children,
  onClose,
  footer,
  tone = "default",
}: {
  title: string;
  children: ReactNode;
  onClose: () => void;
  footer: ReactNode;
  tone?: "default" | "danger" | "success";
}) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    const first = ref.current?.querySelector<HTMLElement>(
      "textarea, input, button:not([data-close])",
    );
    first?.focus();

    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };

    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      previous?.focus();
    };
  }, [onClose]);

  return (
    <div className="dialog-backdrop" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
      <div
        className={`dialog dialog-${tone}`}
        role="dialog"
        aria-modal="true"
        aria-labelledby="dialog-title"
        ref={ref}
      >
        <div className="dialog-header">
          <h2 id="dialog-title">{title}</h2>
          <button type="button" className="icon-button" data-close aria-label="Close dialog" onClick={onClose}>
            <X size={16} />
          </button>
        </div>
        <div className="dialog-body">{children}</div>
        <div className="dialog-footer">{footer}</div>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------
// Toast notifications
// ------------------------------------------------------------------

interface Toast {
  id: number;
  tone: ToastTone;
  message: string;
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const counter = useRef(0);

  const notify = useCallback((tone: ToastTone, message: string) => {
    counter.current += 1;
    const id = counter.current;
    setToasts((current) => [...current.slice(-3), { id, tone, message }]);
    window.setTimeout(() => {
      setToasts((current) => current.filter((toast) => toast.id !== id));
    }, tone === "error" ? 8000 : 4500);
  }, []);

  return (
    <ToastContext.Provider value={notify}>
      {children}
      <div className="toast-stack" aria-live="polite">
        {toasts.map((toast) => (
          <div key={toast.id} className={`toast toast-${toast.tone}`} role={toast.tone === "error" ? "alert" : "status"}>
            {toast.tone === "success" ? (
              <CheckCircle2 size={16} />
            ) : toast.tone === "error" ? (
              <AlertCircle size={16} />
            ) : (
              <Info size={16} />
            )}
            <span>{toast.message}</span>
            <button
              type="button"
              className="icon-button"
              aria-label="Dismiss notification"
              onClick={() => setToasts((current) => current.filter((item) => item.id !== toast.id))}
            >
              <X size={14} />
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}
