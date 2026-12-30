import { useCallback, useEffect, useMemo, useState } from "react";

import {
  Activity,
  AlertCircle,
  Bot,
  Briefcase,
  ClipboardCheck,
  CheckCircle2,
  ChevronRight,
  Clock3,
  Command,
  FolderKanban,
  Gavel,
  Hourglass,
  Monitor,
  Network,
  Moon,
  LayoutDashboard,
  ListTodo,
  RefreshCw,
  Rocket,
  Sparkles,
  Sun,
  Waypoints,
  Wifi,
  WifiOff,
} from "lucide-react";

import { useTheme, type ThemePreference } from "./lib/theme";
import {
  API_BASE_URL,
  getActivityEvents,
  getAgents,
  getBusinessPlans,
  getClaudeStatus,
  getHealth,
  getMonitor,
  getOrchestrator,
  getPlans,
  getTasks,
  type ActivityEvent,
  type Agent,
  type BusinessPlanListItem,
  type ClaudeStatus,
  type MonitorOverview,
  type PlanSummaryItem,
  type Task,
} from "./api";
import { ToastProvider } from "./components/common";
import { ActivityFeed, AgentCard, MetricCard, TaskTable } from "./components/dashboard";
import { eventLabel } from "./lib/ui";
import { AgentWorkflow } from "./pages/AgentWorkflow";
import { ApprovalCenter } from "./pages/ApprovalCenter";
import { BusinessPlanning } from "./pages/BusinessPlanning";
import { RequirementsReview } from "./pages/RequirementsReview";
import { ExecutionQueue } from "./pages/ExecutionQueue";
import { Orchestrator } from "./pages/Orchestrator";
import { PlanBuilder } from "./pages/PlanBuilder";
import { Plans } from "./pages/Plans";
import { Tasks } from "./pages/Tasks";

import "./App.css";

type Page =
  | "overview"
  | "orchestrator"
  | "workflow"
  | "business"
  | "requirements"
  | "builder"
  | "plans"
  | "approvals"
  | "agents"
  | "queue"
  | "tasks"
  | "activity";

const PAGES: Array<{ key: Page; label: string; title: string; icon: typeof Bot }> = [
  { key: "overview", label: "Overview", title: "Factory Overview", icon: LayoutDashboard },
  { key: "orchestrator", label: "Orchestrator", title: "Orchestrator", icon: Network },
  { key: "workflow", label: "Agent Workflow", title: "Agent Workflow", icon: Waypoints },
  { key: "business", label: "Business Planning", title: "Business Planning", icon: Briefcase },
  { key: "requirements", label: "Requirements Review", title: "Requirements Review Center", icon: ClipboardCheck },
  { key: "builder", label: "Plan Builder", title: "Plan Builder", icon: Sparkles },
  { key: "plans", label: "Plans", title: "Plan Management", icon: FolderKanban },
  { key: "approvals", label: "Approval Center", title: "Approval Center", icon: Gavel },
  { key: "agents", label: "Agents", title: "Agent Monitor", icon: Bot },
  { key: "queue", label: "Execution Queue", title: "Execution Queue", icon: Rocket },
  { key: "tasks", label: "Tasks", title: "Task Management", icon: ListTodo },
  { key: "activity", label: "Live Activity", title: "Live Agent Activity", icon: Activity },
];

const PLANNING_KEY = "beta-leonis.activePlanningId";

export default function App() {
  return (
    <ToastProvider>
      <Dashboard />
    </ToastProvider>
  );
}

function Dashboard() {
  const [page, setPage] = useState<Page>("overview");

  const [monitor, setMonitor] = useState<MonitorOverview | null>(null);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [plans, setPlans] = useState<PlanSummaryItem[]>([]);
  const [businessPlans, setBusinessPlans] = useState<BusinessPlanListItem[]>([]);
  const [waitingForYou, setWaitingForYou] = useState(0);
  const [businessPlanId, setBusinessPlanId] = useState<string | null>(null);
  const [requirementsId, setRequirementsId] = useState<string | null>(null);
  const [events, setEvents] = useState<ActivityEvent[]>([]);
  const [activityError, setActivityError] = useState("");
  const [claude, setClaude] = useState<ClaudeStatus | null>(null);

  const [apiOnline, setApiOnline] = useState(false);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState("");
  const [lastUpdated, setLastUpdated] = useState("");
  const [refreshKey, setRefreshKey] = useState(0);

  const [selectedPlanId, setSelectedPlanId] = useState<string | null>(null);
  const [approvalPlanId, setApprovalPlanId] = useState<string | null>(null);
  const [activePlanningId, setActivePlanningIdState] = useState<string | null>(
    () => window.localStorage.getItem(PLANNING_KEY) ?? window.localStorage.getItem("jarvis.activePlanningId"),
  );
  const [activityFilter, setActivityFilter] = useState("all");

  const setActivePlanningId = useCallback((id: string | null) => {
    if (id) window.localStorage.setItem(PLANNING_KEY, id);
    else window.localStorage.removeItem(PLANNING_KEY);
    setActivePlanningIdState(id);
  }, []);

  const refresh = useCallback(async (manual = false) => {
    if (manual) setRefreshing(true);

    try {
      const [health, dashboard, agentResponse, taskResponse, planResponse] = await Promise.all([
        getHealth(),
        getMonitor(),
        getAgents(),
        getTasks(),
        getPlans(),
      ]);

      setApiOnline(health.status === "healthy");
      setMonitor(dashboard);
      setAgents(agentResponse.items);
      setTasks(taskResponse.items);
      setPlans(planResponse.items);
      // Optional: an older backend without the business workflow just shows no badge.
      getBusinessPlans()
        .then((response) => setBusinessPlans(response.items))
        .catch(() => setBusinessPlans([]));
      getOrchestrator()
        .then((response) => setWaitingForYou(response.waiting_for_you))
        .catch(() => setWaitingForYou(0));
      setError("");
      setLastUpdated(new Date().toLocaleTimeString());
      setRefreshKey((value) => value + 1);
    } catch (err) {
      setApiOnline(false);
      setError(err instanceof Error ? err.message : "Unable to connect to Beta Leonis.");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 5000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  const refreshActivity = useCallback(async () => {
    try {
      const response = await getActivityEvents(100);
      setEvents(response.items);
      setActivityError("");
    } catch (err) {
      setActivityError(err instanceof Error ? err.message : "Unable to load recent events.");
    }
  }, []);

  useEffect(() => {
    void refreshActivity();
    const activityTimer = window.setInterval(() => void refreshActivity(), 2000);
    return () => window.clearInterval(activityTimer);
  }, [refreshActivity]);

  const refreshClaude = useCallback(async () => {
    try {
      setClaude(await getClaudeStatus());
    } catch {
      setClaude(null);
    }
  }, []);

  useEffect(() => {
    void refreshClaude();
    const timer = window.setInterval(() => void refreshClaude(), 60000);
    return () => window.clearInterval(timer);
  }, [refreshClaude]);

  const dataChanged = useCallback(() => {
    void refresh();
    void refreshActivity();
  }, [refresh, refreshActivity]);

  const completed = monitor?.task_counts.completed ?? 0;
  const failed = monitor?.task_counts.failed ?? 0;
  const queued = monitor?.task_counts.queued ?? 0;
  const blocked = monitor?.task_counts.blocked ?? 0;
  const running = monitor?.task_counts.running ?? 0;
  const pendingPlans = plans.filter((plan) => plan.status === "awaiting_approval").length;
  const pendingRequirements = plans.filter(
    (plan) => plan.requirements_state === "pending_review" && plan.workflow_mode !== "business_gated",
  ).length;
  const draftPlans = plans.filter((plan) => plan.status === "draft").length;

  const eventTypes = useMemo(
    () => [...new Set(events.map((event) => event.event_type))].sort(),
    [events],
  );
  const shownEvents =
    activityFilter === "all" ? events : events.filter((event) => event.event_type === activityFilter);

  const businessAwaiting = businessPlans.filter((item) => item.workflow.stage === "awaiting_business_plan_approval").length;
  const requirementsAwaiting = plans.filter(
    (plan) => plan.workflow_mode === "business_gated" && plan.requirements_state === "pending_review",
  ).length;

  const navCount: Partial<Record<Page, number>> = {
    orchestrator: waitingForYou,
    business: businessAwaiting,
    requirements: requirementsAwaiting,
    agents: agents.length || 6,
    approvals: pendingPlans + pendingRequirements,
    plans: plans.length,
    queue: queued + running,
  };

  const current = PAGES.find((item) => item.key === page)!;

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-logo">
            <Command size={24} />
          </div>

          <div>
            <div className="brand-name">Beta Leonis</div>
            <div className="brand-caption">Engineering Expert Team</div>
          </div>
        </div>

        <div className="sidebar-label">COMMAND CENTER</div>

        <nav className="navigation" aria-label="Main">
          {PAGES.map((item) => (
            <button
              key={item.key}
              type="button"
              className={page === item.key ? "nav-item active" : "nav-item"}
              aria-current={page === item.key ? "page" : undefined}
              title={item.label}
              onClick={() => setPage(item.key)}
            >
              <item.icon size={18} />
              {item.label}
              {navCount[item.key] ? <span className="nav-count">{navCount[item.key]}</span> : null}
            </button>
          ))}
        </nav>

        <div className="sidebar-bottom">
          <div className="connection-card">
            <div className="connection-heading">
              <span className={apiOnline ? "connection-dot online" : "connection-dot"} />
              Beta Leonis API
            </div>
            <div className="connection-caption">
              {apiOnline ? "Local service connected" : "Service unavailable"}
            </div>
            <div className="connection-url">{API_BASE_URL.replace(/^https?:\/\//, "")}</div>
          </div>

          <div className="connection-card">
            <div className="connection-heading">
              <span
                className={
                  claude?.auth.first_party_account ? "connection-dot online" : "connection-dot"
                }
              />
              Claude Code
            </div>
            <div className="connection-caption">
              {!claude
                ? "Checking…"
                : !claude.available
                  ? "CLI not found"
                  : claude.auth.logged_in
                    ? `${claude.auth.subscription_type ?? ""} · ${claude.auth.api_provider ?? ""}`
                    : "Not signed in"}
            </div>
            <div className="connection-url">{claude?.version || "claude"}</div>
          </div>

          <div className="sidebar-version">Beta Leonis Factory · Local Runtime</div>
        </div>
      </aside>

      <main className="main-area">
        <header className="topbar">
          <div>
            <div className="breadcrumb">
              COMMAND CENTER <ChevronRight size={13} /> {current.label.toUpperCase()}
            </div>
            <h1>{current.title}</h1>
          </div>

          <div className="topbar-actions">
            <span className="live-label">
              <span className="live-dot" />
              Dashboard 5s · Activity 2s
            </span>

            <ThemeSwitcher />

            <button
              type="button"
              className="refresh-button"
              onClick={() => {
                void refresh(true);
                void refreshActivity();
                void refreshClaude();
              }}
              disabled={refreshing}
              title="Refresh data"
            >
              <RefreshCw size={17} className={refreshing ? "spinning" : ""} />
              Refresh
            </button>
          </div>
        </header>

        {error && (
          <div className="error-banner" role="alert">
            <WifiOff size={18} />
            <div>
              <strong>Unable to reach Beta Leonis</strong>
              <p>{error}</p>
              <span>Start the FastAPI service on port 8000.</span>
            </div>
          </div>
        )}

        {!error && (
          <div className="api-banner">
            <Wifi size={16} />
            Connected to your local Beta Leonis service
            <span>{lastUpdated ? `Updated ${lastUpdated}` : "Connecting..."}</span>
          </div>
        )}

        {loading ? (
          <div className="loading-state">
            <RefreshCw className="spinning" size={27} />
            Loading Beta Leonis factory...
          </div>
        ) : (
          <>
            {page === "overview" && (
              <>
                <section className="metric-grid">
                  <MetricCard
                    label="Registered agents"
                    value={monitor?.registered_agents ?? agents.length}
                    detail="Engineering specialists"
                    icon={Bot}
                    tone="blue"
                  />
                  <MetricCard
                    label="Active agents"
                    value={monitor?.busy_agents ?? 0}
                    detail="Currently executing"
                    icon={Activity}
                    tone="green"
                  />
                  <MetricCard
                    label="Completed tasks"
                    value={completed}
                    detail="Successfully delivered"
                    icon={CheckCircle2}
                    tone="green"
                  />
                  <MetricCard
                    label="Failed tasks"
                    value={failed}
                    detail="Require attention"
                    icon={AlertCircle}
                    tone="red"
                  />
                </section>

                <section className="metric-grid">
                  <MetricCard
                    label="Plans awaiting approval"
                    value={pendingPlans}
                    detail="Open the Approval Center"
                    icon={Gavel}
                    tone="amber"
                    onClick={() => setPage("approvals")}
                  />
                  <MetricCard
                    label="Plans in planning"
                    value={draftPlans}
                    detail="Not yet imported"
                    icon={Sparkles}
                    tone="blue"
                    onClick={() => setPage("plans")}
                  />
                  <MetricCard
                    label="Queued tasks"
                    value={queued}
                    detail="Awaiting manual dispatch"
                    icon={Rocket}
                    tone="blue"
                    onClick={() => setPage("queue")}
                  />
                  <MetricCard
                    label="Blocked tasks"
                    value={blocked}
                    detail="Waiting for dependencies"
                    icon={Hourglass}
                    tone="amber"
                    onClick={() => setPage("tasks")}
                  />
                </section>

                <section className="section-block">
                  <div className="section-heading">
                    <div>
                      <h2>Engineering Agents</h2>
                      <p>Live status of your six specialist agents.</p>
                    </div>
                    <button type="button" className="text-button" onClick={() => setPage("agents")}>
                      View all <ChevronRight size={16} />
                    </button>
                  </div>
                  <div className="agent-grid">
                    {agents.map((agent) => (
                      <AgentCard key={agent.agent_id} agent={agent} />
                    ))}
                  </div>
                </section>

                <section className="section-block">
                  <div className="section-heading">
                    <div>
                      <h2>Recent Tasks</h2>
                      <p>Latest activity in the software factory.</p>
                    </div>
                    <button type="button" className="text-button" onClick={() => setPage("tasks")}>
                      All tasks <ChevronRight size={16} />
                    </button>
                  </div>
                  <TaskTable tasks={tasks.slice(0, 6)} />
                </section>

                <section className="section-block">
                  <div className="section-heading">
                    <div>
                      <h2>Live Agent Activity</h2>
                      <p>Persistent events from the Beta Leonis task queue · updates every 2 seconds.</p>
                    </div>
                    <button type="button" className="text-button" onClick={() => setPage("activity")}>
                      {events.length} events <ChevronRight size={16} />
                    </button>
                  </div>
                  <ActivityFeed events={events} error={activityError} />
                </section>
              </>
            )}

            {page === "orchestrator" && (
              <Orchestrator
                refreshKey={refreshKey}
                onDataChanged={dataChanged}
                onOpenApproval={(planId) => {
                  setApprovalPlanId(planId);
                  setPage("approvals");
                }}
                onOpenRequirements={() => setPage("requirements")}
                onOpenQueue={() => setPage("queue")}
              />
            )}

            {page === "workflow" && (
              <AgentWorkflow
                plans={plans}
                onOpenOrchestrator={() => setPage("orchestrator")}
                onOpenQueue={() => setPage("queue")}
                onOpenApprovals={(planId) => {
                  setApprovalPlanId(planId);
                  setPage("approvals");
                }}
                onOpenRequirements={() => setPage("requirements")}
                onOpenBuilder={(planId) => {
                  setActivePlanningId(planId);
                  setPage("builder");
                }}
              />
            )}

            {page === "business" && (
              <BusinessPlanning
                selectedId={businessPlanId}
                onSelect={setBusinessPlanId}
                onOpenRequirements={(id) => {
                  setRequirementsId(id);
                  setPage("requirements");
                }}
              />
            )}

            {page === "requirements" && (
              <RequirementsReview
                selectedId={requirementsId}
                onSelect={setRequirementsId}
                onOpenBusinessPlan={(id) => {
                  setBusinessPlanId(id);
                  setPage("business");
                }}
              />
            )}

            {page === "builder" && (
              <PlanBuilder
                claude={claude}
                activePlanningId={activePlanningId}
                setActivePlanningId={setActivePlanningId}
                onOpenPlan={(planId) => {
                  setSelectedPlanId(planId);
                  setPage("plans");
                }}
                onDataChanged={dataChanged}
              />
            )}

            {page === "plans" && (
              <Plans
                plans={plans}
                selectedPlanId={selectedPlanId}
                onSelect={setSelectedPlanId}
                onResumePlanning={(planId) => {
                  setActivePlanningId(planId);
                  setPage("builder");
                }}
                onOpenApproval={(planId) => {
                  setApprovalPlanId(planId);
                  setPage("approvals");
                }}
                onDeleted={(planId) => {
                  setSelectedPlanId(null);
                  if (activePlanningId === planId) setActivePlanningId(null);
                  if (approvalPlanId === planId) setApprovalPlanId(null);
                  dataChanged();
                }}
                refreshKey={refreshKey}
              />
            )}

            {page === "approvals" && (
              <ApprovalCenter
                plans={plans}
                selectedPlanId={approvalPlanId}
                onSelect={setApprovalPlanId}
                onDecided={dataChanged}
                refreshKey={refreshKey}
                businessPending={businessAwaiting}
                onOpenBusinessPlanning={() => setPage("business")}
                onOpenRequirementsReview={() => setPage("requirements")}
              />
            )}

            {page === "agents" && (
              <section className="section-block">
                <div className="section-heading">
                  <div>
                    <h2>All registered agents</h2>
                    <p>Execution permissions and task assignments.</p>
                  </div>
                  <span className="count-label">{agents.length} agents</span>
                </div>
                <div className="agent-grid">
                  {agents.map((agent) => (
                    <AgentCard key={agent.agent_id} agent={agent} progress="current" tasks={tasks} plans={plans} />
                  ))}
                </div>
              </section>
            )}

            {page === "queue" && <ExecutionQueue onDataChanged={dataChanged} />}

            {page === "tasks" && <Tasks tasks={tasks} plans={plans} />}

            {page === "activity" && (
              <section className="section-block">
                <div className="section-heading">
                  <div>
                    <h2>Live Agent Activity</h2>
                    <p>
                      Persistent audit events (latest 100) · updates every 2 seconds. Terminal content is never
                      stored here.
                    </p>
                  </div>
                  <label className="inline-select">
                    Event
                    <select value={activityFilter} onChange={(event) => setActivityFilter(event.target.value)}>
                      <option value="all">All events</option>
                      {eventTypes.map((type) => (
                        <option key={type} value={type}>
                          {eventLabel(type)}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
                <ActivityFeed events={shownEvents} error={activityError} limit={100} />
              </section>
            )}
          </>
        )}

        <footer className="footer">
          <span>Beta Leonis Agentic Software Factory</span>
          <span>
            <Clock3 size={13} />
            Local development environment
          </span>
        </footer>
      </main>
    </div>
  );
}

const THEME_OPTIONS: { value: ThemePreference; label: string; icon: typeof Sun }[] = [
  { value: "light", label: "Light", icon: Sun },
  { value: "dark", label: "Dark", icon: Moon },
  { value: "system", label: "System", icon: Monitor },
];

function ThemeSwitcher() {
  const { preference, setPreference } = useTheme();
  return (
    <div className="theme-switcher" role="radiogroup" aria-label="Colour theme">
      {THEME_OPTIONS.map(({ value, label, icon: Icon }) => (
        <button
          key={value}
          type="button"
          role="radio"
          aria-checked={preference === value}
          className={preference === value ? "active" : ""}
          onClick={() => setPreference(value)}
          title={value === "system" ? "Follow system setting" : `${label} theme`}
        >
          <Icon size={15} />
          <span>{label}</span>
        </button>
      ))}
    </div>
  );
}
