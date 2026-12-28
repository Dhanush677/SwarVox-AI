import {
  Activity,
  Bot,
  Building2,
  CalendarClock,
  Headphones,
  PhoneCall,
  Users,
  Workflow,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import {
  API_BASE_URL,
  apiRequest,
  ApiError,
  responseJson,
} from "./api";
import type { AuthenticatedUser, AuthResponse } from "./api";
import VoiceAssistantView from "./VoiceAssistantView";

type HealthState = "checking" | "online" | "offline";
type RecentActivityState = "loading" | "ready" | "error";
type CallsState = "idle" | "loading" | "ready" | "error";
type LeadsState = "idle" | "loading" | "ready" | "error";
type AgentsState = "idle" | "loading" | "ready" | "error";
type AppointmentsState = "idle" | "loading" | "ready" | "error";
type WorkflowsState = "idle" | "loading" | "ready" | "error";
type BusinessProfileState = "idle" | "loading" | "ready" | "error";
type Section =
  | "Overview"
  | "Calls"
  | "Voice Assistant"
  | "Leads"
  | "Agents"
  | "Appointments"
  | "Workflows"
  | "Business Settings";

type LeadEvent = {
  id: string;
  event_type: string;
  source: string;
  workflow_id?: string | null;
  customer_payload?: {
    name?: string | null;
    phone?: string | null;
    email?: string | null;
  } | null;
  payload?: Record<string, unknown>;
  status: string;
  created_at: string;
};

type EventApiItem = LeadEvent;
type AppointmentEvent = LeadEvent;

type CallApiItem = {
  id: string;
  customer_id: string | null;
  event_id: string | null;
  agent_id: string | null;
  direction: string;
  status: string;
  provider: string | null;
  from_number: string | null;
  to_number: string | null;
  duration_seconds: number | null;
  outcome: string | null;
  summary: string | null;
  failure_reason: string | null;
  created_at: string;
};

type AgentApiItem = {
  id: string;
  name: string;
  language: string;
  voice: string | null;
  personality: string;
  is_active: boolean;
  created_at: string;
};

type WorkflowApiItem = {
  id: string;
  name: string;
  trigger: string;
  action: string;
  agent_id: string | null;
  timing: string;
  config: Record<string, unknown>;
  enabled: boolean;
  created_at: string;
};

type BusinessProfileApiItem = {
  id: string;
  name: string;
  timezone: string;
  phone_number: string | null;
  settings: Record<string, unknown>;
};

type BusinessProfileUpdatePayload = {
  name: string;
  timezone: string;
  phone_number: string | null;
};

type WorkflowCreatePayload = {
  name: string;
  trigger: "lead.created" | "appointment.created";
  action: "outbound_call";
  agent_id?: string;
  timing: "immediate";
  config: Record<string, unknown>;
  enabled: boolean;
};

type RecentActivityItem = {
  id: string;
  kind: "lead" | "appointment" | "event" | "inbound-call" | "outbound-call";
  title: string;
  detail: string;
  createdAt: string;
};

const navigation = [
  ["Overview", Activity],
  ["Calls", PhoneCall],
  ["Voice Assistant", Headphones],
  ["Leads", Users],
  ["Agents", Headphones],
  ["Appointments", CalendarClock],
  ["Workflows", Workflow],
  ["Business Settings", Building2],
] as const;

function textValue(value: unknown): string | undefined {
  return typeof value === "string" && value.trim() ? value.trim() : undefined;
}

function formatActivityTimestamp(timestamp: string): string {
  const date = new Date(timestamp);
  return Number.isNaN(date.getTime()) ? timestamp : date.toLocaleString();
}

function normalizeEvent(event: EventApiItem): RecentActivityItem {
  const customerName = textValue(event.customer_payload?.name);
  const location = textValue(event.payload?.location);
  const propertyType = textValue(
    event.payload?.property_type ?? event.payload?.propertyType,
  );
  const scheduledDate = textValue(
    event.payload?.scheduled_date ?? event.payload?.date ?? event.payload?.preferred_date,
  );
  const scheduledTime = textValue(
    event.payload?.scheduled_time ?? event.payload?.time ?? event.payload?.preferred_time,
  );
  const schedule = [scheduledDate, scheduledTime].filter(Boolean).join(" at ");
  const detail = [location, propertyType, schedule]
    .filter((value): value is string => Boolean(value))
    .join(" · ");

  if (event.event_type === "lead.created") {
    return {
      id: `event-${event.id}`,
      kind: "lead",
      title: customerName ? `New lead — ${customerName}` : "New lead",
      detail: detail || "Lead submitted",
      createdAt: event.created_at,
    };
  }

  if (event.event_type === "appointment.created") {
    return {
      id: `event-${event.id}`,
      kind: "appointment",
      title: customerName
        ? `Site visit scheduled — ${customerName}`
        : "Site visit scheduled",
      detail: detail || "Appointment created",
      createdAt: event.created_at,
    };
  }

  return {
    id: `event-${event.id}`,
    kind: "event",
    title: customerName ? `New activity — ${customerName}` : "New activity",
    detail: detail || event.event_type.replace(".", " "),
    createdAt: event.created_at,
  };
}

function normalizeCall(call: CallApiItem): RecentActivityItem {
  const isOutbound = call.direction === "OUTBOUND";
  const outcome = textValue(call.outcome);
  const summary = textValue(call.summary);
  const status = call.status.replace(/_/g, " ").toLowerCase();

  return {
    id: `call-${call.id}`,
    kind: isOutbound ? "outbound-call" : "inbound-call",
    title: isOutbound ? "Outbound call" : "Inbound call",
    detail: summary || outcome || `Call ${status}`,
    createdAt: call.created_at,
  };
}

function formatCallDuration(durationSeconds: number | null): string {
  if (typeof durationSeconds !== "number") return "Not available";

  const minutes = Math.floor(durationSeconds / 60);
  const seconds = durationSeconds % 60;
  return `${minutes}m ${seconds}s`;
}

function humanizeCallValue(value: string): string {
  return value.replace(/_/g, " ").toLowerCase();
}

function payloadDisplayValue(value: unknown): string | undefined {
  if (typeof value === "string") return textValue(value);
  if (typeof value === "number") return String(value);
  return undefined;
}

function recordValue(value: unknown): Record<string, unknown> | undefined {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : undefined;
}

type AuthState = {
  user: AuthenticatedUser;
  csrfToken: string;
};

type BootstrapState = "loading" | "authenticated" | "unauthenticated" | "error";

export default function App() {
  const [bootstrapState, setBootstrapState] = useState<BootstrapState>("loading");
  const [auth, setAuth] = useState<AuthState | null>(null);
  const [bootstrapError, setBootstrapError] = useState("");
  const [loginNotice, setLoginNotice] = useState("");
  const startedBootstrap = useRef(false);

  const bootstrapSession = useCallback(async () => {
    setBootstrapState("loading");
    setBootstrapError("");
    try {
      const response = await apiRequest("/api/v1/auth/me");
      if (response.status === 401) {
        setAuth(null);
        setLoginNotice("");
        setBootstrapState("unauthenticated");
        return;
      }
      const session = await responseJson<AuthResponse>(response);
      setAuth({ user: session.user, csrfToken: session.csrf_token });
      setLoginNotice("");
      setBootstrapState("authenticated");
    } catch (error) {
      setAuth(null);
      setBootstrapError(
        error instanceof ApiError && error.status >= 500
          ? "The service is temporarily unavailable. Check your connection and try again."
          : "Unable to verify your session. Check your connection and try again.",
      );
      setBootstrapState("error");
    }
  }, []);

  useEffect(() => {
    // React Strict Mode replays effects in development; only start one initial request.
    if (startedBootstrap.current) return;
    startedBootstrap.current = true;
    void bootstrapSession();
  }, [bootstrapSession]);

  const handleLogin = useCallback((session: AuthResponse) => {
    setAuth({ user: session.user, csrfToken: session.csrf_token });
    setLoginNotice("");
    setBootstrapState("authenticated");
  }, []);

  const handleSessionExpired = useCallback(() => {
    setAuth(null);
    setLoginNotice("Your session has expired. Please sign in again.");
    setBootstrapState("unauthenticated");
  }, []);

  const handleLogout = useCallback(async () => {
    if (!auth) return;
    const response = await apiRequest(
      "/api/v1/auth/logout",
      { method: "POST" },
      { csrfToken: auth.csrfToken, onUnauthorized: handleSessionExpired },
    );
    await responseJson<void>(response);
    setAuth(null);
    setLoginNotice("");
    setBootstrapState("unauthenticated");
  }, [auth, handleSessionExpired]);

  if (bootstrapState === "loading") {
    return (
      <main className="grid min-h-screen place-items-center bg-surface px-5 text-ink">
        <p role="status" className="text-sm text-slate-600">Checking your session…</p>
      </main>
    );
  }

  if (bootstrapState === "error") {
    return (
      <main className="grid min-h-screen place-items-center bg-surface px-5 text-ink">
        <section className="w-full max-w-md rounded-lg border border-line bg-white p-8 shadow-sm" aria-labelledby="session-error-title">
          <h1 id="session-error-title" className="text-xl font-semibold">SwarVox AI</h1>
          <p className="mt-4 text-sm text-slate-600" role="alert">{bootstrapError}</p>
          <button type="button" onClick={() => void bootstrapSession()} className="mt-6 rounded bg-brand px-4 py-2 text-sm font-medium text-white hover:bg-teal-800">
            Retry
          </button>
        </section>
      </main>
    );
  }

  if (bootstrapState === "unauthenticated" || !auth) {
    return <LoginScreen notice={loginNotice} onLogin={handleLogin} />;
  }

  return (
    <Dashboard
      auth={auth}
      onLogout={handleLogout}
      onSessionExpired={handleSessionExpired}
    />
  );
}

function LoginScreen({
  notice,
  onLogin,
}: {
  notice: string;
  onLogin: (session: AuthResponse) => void;
}) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isSubmitting) return;
    setError("");
    setIsSubmitting(true);
    try {
      const response = await apiRequest("/api/v1/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
      });
      const session = await responseJson<AuthResponse>(response);
      setPassword("");
      onLogin(session);
    } catch {
      setError("Unable to sign in with those details. Please try again.");
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <main className="grid min-h-screen place-items-center bg-surface px-5 py-10 text-ink">
      <section className="w-full max-w-md rounded-lg border border-line bg-white p-8 shadow-sm" aria-labelledby="login-title">
        <div className="mb-7 flex items-center gap-3">
          <div className="grid h-10 w-10 place-items-center rounded bg-brand text-white" aria-hidden="true">
            <Bot size={22} />
          </div>
          <div>
            <p className="text-sm text-slate-500">Voice operations</p>
            <h1 id="login-title" className="text-xl font-semibold">Sign in to SwarVox AI</h1>
          </div>
        </div>
        {notice ? <p className="mb-4 text-sm text-slate-600" role="status">{notice}</p> : null}
        {error ? <p className="mb-4 text-sm text-red-700" role="alert">{error}</p> : null}
        <form onSubmit={submit} className="space-y-5">
          <div>
            <label htmlFor="login-email" className="mb-1 block text-sm font-medium">Email</label>
            <input id="login-email" name="email" type="email" autoComplete="username" required value={email} onChange={(event) => setEmail(event.target.value)} className="w-full rounded border border-line px-3 py-2 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-teal-100" />
          </div>
          <div>
            <label htmlFor="login-password" className="mb-1 block text-sm font-medium">Password</label>
            <input id="login-password" name="password" type="password" autoComplete="current-password" required value={password} onChange={(event) => setPassword(event.target.value)} className="w-full rounded border border-line px-3 py-2 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-teal-100" />
          </div>
          <button type="submit" disabled={isSubmitting} className="w-full rounded bg-brand px-4 py-2.5 text-sm font-medium text-white hover:bg-teal-800 disabled:cursor-wait disabled:opacity-60">
            {isSubmitting ? "Signing in…" : "Sign in"}
          </button>
        </form>
      </section>
    </main>
  );
}

function Dashboard({
  auth,
  onLogout,
  onSessionExpired,
}: {
  auth: AuthState;
  onLogout: () => Promise<void>;
  onSessionExpired: () => void;
}) {
  function dashboardRequest(
    path: string,
    init: RequestInit = {},
    withCsrf = false,
  ) {
    return apiRequest(path, init, {
      onUnauthorized: onSessionExpired,
      ...(withCsrf ? { csrfToken: auth.csrfToken } : {}),
    });
  }

  async function optionalDashboardList<T>(path: string): Promise<T[] | null> {
    try {
      const response = await dashboardRequest(path);
      if (!response.ok) return null;
      const data = await responseJson<unknown>(response);
      return Array.isArray(data) ? (data as T[]) : null;
    } catch {
      return null;
    }
  }

  const [activeSection, setActiveSection] = useState<Section>("Overview");
  const [health, setHealth] = useState<HealthState>("checking");
  const [callsToday, setCallsToday] = useState<string>("--");
  const [newLeads, setNewLeads] = useState<string>("--");
  const [siteVisits, setSiteVisits] = useState<string>("--");
  const [recentActivity, setRecentActivity] = useState<RecentActivityItem[]>([]);
  const [recentActivityState, setRecentActivityState] =
    useState<RecentActivityState>("loading");
  const [calls, setCalls] = useState<CallApiItem[]>([]);
  const [callsState, setCallsState] = useState<CallsState>("idle");
  const [callEvents, setCallEvents] = useState<EventApiItem[]>([]);
  const [callWorkflows, setCallWorkflows] = useState<WorkflowApiItem[]>([]);
  const [leads, setLeads] = useState<LeadEvent[]>([]);
  const [leadsState, setLeadsState] = useState<LeadsState>("idle");
  const [leadCalls, setLeadCalls] = useState<CallApiItem[] | null>(null);
  const [leadWorkflows, setLeadWorkflows] = useState<WorkflowApiItem[] | null>(null);
  const [agents, setAgents] = useState<AgentApiItem[]>([]);
  const [agentsState, setAgentsState] = useState<AgentsState>("idle");
  const [appointments, setAppointments] = useState<AppointmentEvent[]>([]);
  const [appointmentsState, setAppointmentsState] =
    useState<AppointmentsState>("idle");
  const [workflows, setWorkflows] = useState<WorkflowApiItem[]>([]);
const [workflowsState, setWorkflowsState] =
  useState<WorkflowsState>("idle");
  const [updatingWorkflowId, setUpdatingWorkflowId] = useState<string | null>(null);
const [workflowUpdateError, setWorkflowUpdateError] = useState<string | null>(null);
  const [isCreateWorkflowOpen, setIsCreateWorkflowOpen] = useState(false);
  const [isCreatingWorkflow, setIsCreatingWorkflow] = useState(false);
  const [createWorkflowFeedback, setCreateWorkflowFeedback] = useState<{
    kind: "success" | "error";
    message: string;
  } | null>(null);
  const [workflowAgents, setWorkflowAgents] = useState<AgentApiItem[]>([]);
  const [workflowAgentsState, setWorkflowAgentsState] =
    useState<AgentsState>("idle");
  const [businessProfile, setBusinessProfile] =
    useState<BusinessProfileApiItem | null>(null);
  const [businessProfileState, setBusinessProfileState] =
    useState<BusinessProfileState>("idle");
  const [isSavingBusinessProfile, setIsSavingBusinessProfile] = useState(false);
  const [businessProfileFeedback, setBusinessProfileFeedback] = useState<{
    kind: "success" | "error";
    message: string;
  } | null>(null);
  const [logoutError, setLogoutError] = useState("");
  const [isLoggingOut, setIsLoggingOut] = useState(false);

  useEffect(() => {
    let isCurrent = true;

    dashboardRequest(`${API_BASE_URL}/health`)
      .then((response) => {
        if (!response.ok) throw new Error("Health check failed");
        if (isCurrent) setHealth("online");
      })
      .catch(() => {
        if (isCurrent) setHealth("offline");
      });

    dashboardRequest(`${API_BASE_URL}/api/v1/calls/today/count`)
      .then((response) => {
        if (!response.ok) throw new Error("Calls count request failed");
        return response.json();
      })
      .then((data: { count: number }) => {
        if (isCurrent) setCallsToday(String(data.count));
      })
      .catch(() => {
        if (isCurrent) setCallsToday("--");
      });
    dashboardRequest(`${API_BASE_URL}/api/v1/events/leads/today/count`)
  .then((response) => {
    if (!response.ok) throw new Error("Leads count request failed");
    return response.json();
  })
  .then((data: { count: number }) => {
    if (isCurrent) setNewLeads(String(data.count));
  })
  .catch(() => {
    if (isCurrent) setNewLeads("--");
  });
  dashboardRequest(`${API_BASE_URL}/api/v1/events/appointments/today/count`)
  .then((response) => {
    if (!response.ok) throw new Error("Site visits count request failed");
    return response.json();
  })
  .then((data: { count: number }) => {
    if (isCurrent) setSiteVisits(String(data.count));
  })
  .catch(() => {
    if (isCurrent) setSiteVisits("--");
  });

    Promise.all([
      dashboardRequest(`${API_BASE_URL}/api/v1/events`).then((response) => {
        if (!response.ok) throw new Error("Events activity request failed");
        return response.json() as Promise<EventApiItem[]>;
      }),
      dashboardRequest(`${API_BASE_URL}/api/v1/calls`).then((response) => {
        if (!response.ok) throw new Error("Calls activity request failed");
        return response.json() as Promise<CallApiItem[]>;
      }),
    ])
      .then(([events, calls]) => {
        const activity = [...events.map(normalizeEvent), ...calls.map(normalizeCall)]
          .sort(
            (first, second) =>
              new Date(second.createdAt).getTime() -
              new Date(first.createdAt).getTime(),
          )
          .slice(0, 5);

        if (isCurrent) {
          setRecentActivity(activity);
          setRecentActivityState("ready");
        }
      })
      .catch(() => {
        if (isCurrent) setRecentActivityState("error");
      });

    return () => {
      isCurrent = false;
    };
  }, []);

  useEffect(() => {
    if (activeSection !== "Calls" || callsState !== "idle") return;

    let isCurrent = true;
    setCallsState("loading");

    async function loadCallTraceability() {
      try {
        const [callsResponse, events, availableWorkflows] = await Promise.all([
          dashboardRequest(`${API_BASE_URL}/api/v1/calls`),
          optionalDashboardList<EventApiItem>(`${API_BASE_URL}/api/v1/events`),
          optionalDashboardList<WorkflowApiItem>(`${API_BASE_URL}/api/v1/workflows`),
        ]);
        if (!callsResponse.ok) throw new Error("Calls request failed");
        const callData = await responseJson<unknown>(callsResponse);
        if (!Array.isArray(callData)) throw new Error("Invalid calls response");

        if (isCurrent) {
          setCalls(callData as CallApiItem[]);
          setCallEvents(events ?? []);
          setCallWorkflows(availableWorkflows ?? []);
          setCallsState("ready");
        }
      } catch {
        if (isCurrent) setCallsState("error");
      }
    }

    void loadCallTraceability();

    return () => {
      isCurrent = false;
    };
  }, [activeSection]);

  useEffect(() => {
    if (!isCreateWorkflowOpen) return;

    let isCurrent = true;
    setWorkflowAgentsState("loading");
    dashboardRequest(`${API_BASE_URL}/api/v1/agents`)
      .then((response) => {
        if (!response.ok) throw new Error("Agents request failed");
        return response.json() as Promise<unknown>;
      })
      .then((data) => {
        if (!Array.isArray(data)) throw new Error("Invalid agents response");
        if (isCurrent) {
          setWorkflowAgents(
            (data as AgentApiItem[]).filter((agent) => agent.is_active),
          );
          setWorkflowAgentsState("ready");
        }
      })
      .catch(() => {
        if (isCurrent) setWorkflowAgentsState("error");
      });

    return () => {
      isCurrent = false;
    };
  }, [isCreateWorkflowOpen]);

  useEffect(() => {
    if (activeSection !== "Appointments" || appointmentsState !== "idle") return;

    let isCurrent = true;
    setAppointmentsState("loading");

    dashboardRequest(`${API_BASE_URL}/api/v1/events`)
      .then((response) => {
        if (!response.ok) throw new Error("Appointments request failed");
        return response.json() as Promise<AppointmentEvent[]>;
      })
      .then((data) => {
        const appointmentEvents = data
          .filter((event) => event.event_type === "appointment.created")
          .sort(
            (first, second) =>
              new Date(second.created_at).getTime() -
              new Date(first.created_at).getTime(),
          );

        if (isCurrent) {
          setAppointments(appointmentEvents);
          setAppointmentsState("ready");
        }
      })
      .catch(() => {
        if (isCurrent) setAppointmentsState("error");
      });

    return () => {
      isCurrent = false;
    };
  }, [activeSection]);

  
  useEffect(() => {
    if (activeSection !== "Workflows" || workflowsState !== "idle") return;

    let isCurrent = true;
    setWorkflowsState("loading");

    dashboardRequest(`${API_BASE_URL}/api/v1/workflows`)
      .then((response) => {
        if (!response.ok) throw new Error("Workflows request failed");
        return response.json() as Promise<WorkflowApiItem[]>;
      })
      .then((data) => {
        if (isCurrent) {
          setWorkflows(data);
          setWorkflowsState("ready");
        }
      })
      .catch(() => {
        if (isCurrent) setWorkflowsState("error");
      });

    return () => {
      isCurrent = false;
    };
  }, [activeSection]);

  useEffect(() => {
    if (activeSection !== "Agents" || agentsState !== "idle") return;

    let isCurrent = true;
    setAgentsState("loading");

    dashboardRequest(`${API_BASE_URL}/api/v1/agents`)
      .then((response) => {
        if (!response.ok) throw new Error("Agents request failed");
        return response.json() as Promise<AgentApiItem[]>;
      })
      .then((data) => {
        if (isCurrent) {
          setAgents(data);
          setAgentsState("ready");
        }
      })
      .catch(() => {
        if (isCurrent) setAgentsState("error");
      });

    return () => {
      isCurrent = false;
    };
  }, [activeSection]);

  useEffect(() => {
    if (activeSection !== "Business Settings" || businessProfileState !== "idle") {
      return;
    }

    setBusinessProfileState("loading");
    dashboardRequest(`${API_BASE_URL}/api/v1/business/profile`)
      .then((response) => {
        if (!response.ok) throw new Error("Business profile request failed");
        return response.json() as Promise<BusinessProfileApiItem>;
      })
      .then((data) => {
        setBusinessProfile(data);
        setBusinessProfileState("ready");
      })
      .catch(() => {
        setBusinessProfileState("error");
      });
  }, [activeSection, businessProfileState]);

  useEffect(() => {
    if (activeSection !== "Leads" || leadsState !== "idle") return;

    let isCurrent = true;
    setLeadsState("loading");

    async function loadLeadTraceability() {
      try {
        const [eventsResponse, availableCalls, availableWorkflows] = await Promise.all([
          dashboardRequest(`${API_BASE_URL}/api/v1/events`),
          optionalDashboardList<CallApiItem>(`${API_BASE_URL}/api/v1/calls`),
          optionalDashboardList<WorkflowApiItem>(`${API_BASE_URL}/api/v1/workflows`),
        ]);
        if (!eventsResponse.ok) throw new Error("Leads request failed");
        const eventData = await responseJson<unknown>(eventsResponse);
        if (!Array.isArray(eventData)) throw new Error("Invalid events response");
        const leadEvents = (eventData as LeadEvent[])
          .filter((event) => event.event_type === "lead.created")
          .sort(
            (first, second) =>
              new Date(second.created_at).getTime() -
              new Date(first.created_at).getTime(),
          );

        if (isCurrent) {
          setLeads(leadEvents);
          setLeadCalls(availableCalls);
          setLeadWorkflows(availableWorkflows);
          setLeadsState("ready");
        }
      } catch {
        if (isCurrent) setLeadsState("error");
      }
    }

    void loadLeadTraceability();

    return () => {
      isCurrent = false;
    };
  }, [activeSection]);

  
  async function handleWorkflowEnabledChange(
    workflowId: string,
    enabled: boolean,
  ) {
    setUpdatingWorkflowId(workflowId);
    setWorkflowUpdateError(null);

    try {
      const response = await dashboardRequest(
        `${API_BASE_URL}/api/v1/workflows/${workflowId}/enabled`,
        {
          method: "PATCH",
          headers: {
            "Content-Type": "application/json",
          },
          body: JSON.stringify({ enabled }),
        },
        true,
      );

      const updatedWorkflow = await responseJson<WorkflowApiItem>(response);

      setWorkflows((currentWorkflows) =>
        currentWorkflows.map((workflow) =>
          workflow.id === updatedWorkflow.id
            ? updatedWorkflow
            : workflow,
        ),
      );
    } catch (error) {
      setWorkflowUpdateError(
        error instanceof ApiError && error.status === 403
          ? "The update was rejected by the security checks. Refresh your session and try again."
          : "Unable to update workflow status. Please try again.",
      );
    } finally {
      setUpdatingWorkflowId(null);
    }
  }

  async function handleWorkflowCreate(payload: WorkflowCreatePayload) {
    if (isCreatingWorkflow || !payload.name.trim()) return;

    setIsCreatingWorkflow(true);
    setCreateWorkflowFeedback(null);
    try {
    const response = await dashboardRequest(`${API_BASE_URL}/api/v1/workflows`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...payload, name: payload.name.trim() }),
      }, true);
      const createdWorkflow = await responseJson<WorkflowApiItem>(response);

      let refreshedWorkflows: WorkflowApiItem[];
      let refreshFailed = false;
      try {
        const refreshResponse = await dashboardRequest(`${API_BASE_URL}/api/v1/workflows`);
        if (!refreshResponse.ok) throw new Error("Workflow refresh failed");
        refreshedWorkflows = await responseJson<WorkflowApiItem[]>(refreshResponse);
      } catch {
        refreshFailed = true;
        refreshedWorkflows = [...workflows, createdWorkflow];
      }
      setWorkflows(refreshedWorkflows);
      setWorkflowsState("ready");
      setIsCreateWorkflowOpen(false);
      setCreateWorkflowFeedback({
        kind: "success",
        message: refreshFailed
          ? "Workflow created successfully. The list could not be refreshed, so the new workflow was added here."
          : "Workflow created successfully.",
      });
    } catch (error) {
      setCreateWorkflowFeedback({
        kind: "error",
        message:
          error instanceof ApiError && error.status === 403
            ? "The request was rejected by the security checks. Refresh your session and try again."
            : "Unable to create workflow. Please check the details and try again.",
      });
    } finally {
      setIsCreatingWorkflow(false);
    }
  }

  async function handleBusinessProfileSave(
    payload: BusinessProfileUpdatePayload,
  ) {
    if (isSavingBusinessProfile) return;

    setIsSavingBusinessProfile(true);
    setBusinessProfileFeedback(null);
    try {
      const response = await dashboardRequest(`${API_BASE_URL}/api/v1/business/profile`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      }, true);

      const updatedProfile = await responseJson<BusinessProfileApiItem>(response);
      setBusinessProfile(updatedProfile);
      setBusinessProfileState("ready");
      setBusinessProfileFeedback({
        kind: "success",
        message: "Business profile saved.",
      });
    } catch (error) {
      setBusinessProfileFeedback({
        kind: "error",
        message:
          error instanceof ApiError && error.status === 403
            ? "The update was rejected by the security checks. Refresh your session and try again."
            : "Unable to save business profile. Please check the fields and try again.",
      });
    } finally {
      setIsSavingBusinessProfile(false);
    }
  }

  async function handleLogoutClick() {
    if (isLoggingOut) return;
    setIsLoggingOut(true);
    setLogoutError("");
    try {
      await onLogout();
    } catch (error) {
      setLogoutError(
        error instanceof ApiError && error.status === 403
          ? "Sign out was rejected by the security checks. Please retry."
          : "Unable to sign out. Please retry.",
      );
    } finally {
      setIsLoggingOut(false);
    }
  }

  const statusLabel =
    health === "checking"
      ? "Checking platform"
      : health === "online"
        ? "Platform online"
        : "Platform unavailable";

  const statusColor =
    health === "online"
      ? "bg-emerald-500"
      : health === "offline"
        ? "bg-red-500"
        : "bg-amber-500";

  return (
    <main className="min-h-screen bg-surface text-ink">
      <div className="flex min-h-screen">
        <aside className="hidden w-64 border-r border-line bg-white px-5 py-6 lg:block">
          <div className="mb-8 flex items-center gap-3">
            <div
              className="grid h-10 w-10 place-items-center rounded bg-brand text-white"
              aria-hidden="true"
            >
              <Bot size={22} />
            </div>

            <div>
              <h1 className="text-lg font-semibold">SwarVox AI</h1>
              <p className="text-sm text-slate-500">Voice operations</p>
            </div>
          </div>

          <nav
            aria-label="Primary navigation"
            className="space-y-1 text-sm"
          >
            {navigation.map(([label, Icon], index) => (
              <button
                key={label}
                type="button"
                onClick={() => setActiveSection(label)}
                aria-current={activeSection === label ? "page" : undefined}
                className={`flex w-full items-center gap-3 rounded px-3 py-2 text-left ${
                  activeSection === label
                    ? "bg-teal-50 text-brand"
                    : "hover:bg-slate-100"
                }`}
              >
                <Icon size={17} />
                {label}
              </button>
            ))}
          </nav>
        </aside>

        <section className="flex-1 px-5 py-6 sm:px-8">
          <div className="mb-5 flex flex-wrap items-center justify-end gap-3 border-b border-line pb-4">
            {logoutError ? (
              <p className="text-sm text-red-700" role="alert">{logoutError}</p>
            ) : null}
            <span className="text-sm text-slate-600">{auth.user.full_name}</span>
            <button
              type="button"
              onClick={() => void handleLogoutClick()}
              disabled={isLoggingOut}
              className="rounded border border-line px-3 py-1.5 text-sm font-medium hover:bg-slate-50 disabled:opacity-60"
            >
              {isLoggingOut ? "Signing out…" : "Sign out"}
            </button>
          </div>
          {activeSection === "Voice Assistant" ? (
            <VoiceAssistantView csrfToken={auth.csrfToken} onUnauthorized={onSessionExpired} />
          ) : activeSection === "Calls" ? (
            <CallsView
              calls={calls}
              events={callEvents}
              workflows={callWorkflows}
              state={callsState}
            />
          ) : activeSection === "Leads" ? (
            <LeadsView
              leads={leads}
              calls={leadCalls}
              workflows={leadWorkflows}
              state={leadsState}
            />
          ) : activeSection === "Agents" ? (
            <AgentsView agents={agents} state={agentsState} />
          
) : activeSection === "Appointments" ? (
  <AppointmentsView
    appointments={appointments}
    state={appointmentsState}
  />
) : activeSection === "Workflows" ? (
  <WorkflowsView
  workflows={workflows}
  state={workflowsState}
  onCreate={() => {
    setCreateWorkflowFeedback(null);
    setIsCreateWorkflowOpen(true);
  }}
  onEnabledChange={handleWorkflowEnabledChange}
  updatingWorkflowId={updatingWorkflowId}
  updateError={workflowUpdateError}
  createFeedback={createWorkflowFeedback}
/>
) : activeSection === "Business Settings" ? (
  <BusinessSettingsView
    profile={businessProfile}
    state={businessProfileState}
    isSaving={isSavingBusinessProfile}
    feedback={businessProfileFeedback}
    onSave={handleBusinessProfileSave}
    onRetry={() => setBusinessProfileState("idle")}
  />
) : (
            <>
              <header className="flex flex-col gap-4 border-b border-line pb-5 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <p className="text-sm font-medium text-brand">Workspace</p>
                  <h2 className="mt-1 text-2xl font-semibold">
                    Operations overview
                  </h2>
                </div>

                <div className="flex items-center gap-2 text-sm" role="status">
                  <span
                    className={`h-2 w-2 rounded-full ${statusColor}`}
                  />
                  {statusLabel}
                </div>
              </header>

              <section
                className="mt-8 grid gap-4 md:grid-cols-3"
                aria-label="Operational metrics"
              >
                <Metric label="Calls today" value={callsToday} />
                <Metric label="New leads" value={newLeads} />
                <Metric label="Site visits" value={siteVisits} />
              </section>

              <section className="mt-8 border-t border-line pt-5">
                <h3 className="text-base font-semibold">Recent activity</h3>
                {recentActivityState === "loading" ? (
                  <p className="mt-2 text-sm text-slate-600">
                    Loading recent activity...
                  </p>
                ) : recentActivityState === "error" ? (
                  <p className="mt-2 text-sm text-slate-600">
                    Unable to load recent activity.
                  </p>
                ) : recentActivity.length === 0 ? (
                  <p className="mt-2 text-sm text-slate-600">
                    No operational activity yet.
                  </p>
                ) : (
                  <ul className="mt-3 divide-y divide-line border-y border-line">
                    {recentActivity.map((item) => (
                      <li
                        key={item.id}
                        className="flex flex-col gap-1 py-3 sm:flex-row sm:items-center sm:justify-between"
                      >
                        <div>
                          <p className="text-sm font-medium">{item.title}</p>
                          <p className="text-sm text-slate-600">{item.detail}</p>
                        </div>
                        <time
                          className="text-sm text-slate-500"
                          dateTime={item.createdAt}
                        >
                          {formatActivityTimestamp(item.createdAt)}
                        </time>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            </>
          )}
        </section>
      </div>
      {isCreateWorkflowOpen ? (
        <CreateWorkflowModal
          agents={workflowAgents}
          agentsState={workflowAgentsState}
          isSaving={isCreatingWorkflow}
          errorMessage={
            createWorkflowFeedback?.kind === "error"
              ? createWorkflowFeedback.message
              : null
          }
          onClose={() => setIsCreateWorkflowOpen(false)}
          onSubmit={handleWorkflowCreate}
        />
      ) : null}
    </main>
  );
}

function CallsView({
  calls,
  events,
  workflows,
  state,
}: {
  calls: CallApiItem[];
  events: EventApiItem[];
  workflows: WorkflowApiItem[];
  state: CallsState;
}) {
  const eventsById = new Map(events.map((event) => [event.id, event]));
  const workflowsById = new Map(workflows.map((workflow) => [workflow.id, workflow]));

  return (
    <>
      <header className="border-b border-line pb-5">
        <p className="text-sm font-medium text-brand">Workspace</p>
        <h2 className="mt-1 text-2xl font-semibold">Calls</h2>
        <p className="mt-1 text-sm text-slate-600">
          Recent calls (up to 100). Related lead and workflow details may be unavailable if their records are outside the recent event list.
        </p>
      </header>

      {state === "loading" ? (
        <p className="mt-6 text-sm text-slate-600">Loading calls...</p>
      ) : state === "error" ? (
        <p className="mt-6 text-sm text-slate-600">Unable to load calls.</p>
      ) : state === "ready" && calls.length === 0 ? (
        <p className="mt-6 text-sm text-slate-600">No calls yet.</p>
      ) : (
        <div className="mt-6 space-y-3">
          {calls.map((call) => {
            const isOutbound = call.direction === "OUTBOUND";
            const event = call.event_id ? eventsById.get(call.event_id) : undefined;
            const workflow = event?.workflow_id
              ? workflowsById.get(event.workflow_id)
              : undefined;
            const leadName = textValue(event?.customer_payload?.name);
            const leadPhone = textValue(event?.customer_payload?.phone);
            const phoneNumber =
              leadPhone || textValue(isOutbound ? call.to_number : call.from_number);
            const outcome = textValue(call.outcome);
            const summary = textValue(call.summary);
            const failureReason = textValue(call.failure_reason);
            const isSimulated = call.provider?.toLowerCase() === "mock";
            const workflowLabel = !event
              ? "Workflow details unavailable"
              : !event.workflow_id
                ? "No workflow linked"
                : workflow?.name || "Workflow details unavailable";

            return (
              <article key={call.id} className="rounded border border-line bg-white p-4">
                <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
                  <div>
                    <p className="text-sm font-medium">
                      {isOutbound ? "Outbound" : "Inbound"} call
                    </p>
                    <p className="mt-1 text-sm text-slate-600">
                      Lead: {leadName || "Lead details unavailable"}
                    </p>
                    <p className="mt-1 text-sm text-slate-600">
                      Phone: {phoneNumber || "Not available"}
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    {isSimulated ? (
                      <span className="rounded bg-amber-50 px-2 py-1 text-xs font-medium text-amber-800">
                        Simulated call
                      </span>
                    ) : null}
                    <span className="rounded bg-slate-100 px-2 py-1 text-xs font-medium text-slate-700">
                      {humanizeCallValue(call.status)}
                    </span>
                  </div>
                </div>

                {isSimulated ? (
                  <p className="mt-3 text-xs text-amber-800">
                    Simulation only. No real customer interaction occurred; outcome and summary are generated.
                  </p>
                ) : null}

                <dl className="mt-4 grid gap-3 text-sm sm:grid-cols-2 lg:grid-cols-4">
                  <div>
                    <dt className="text-slate-500">Workflow</dt>
                    <dd className="mt-1">{workflowLabel}</dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Provider</dt>
                    <dd className="mt-1">{call.provider || "Not available"}</dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">
                      {isSimulated ? "Duration (simulated)" : "Duration"}
                    </dt>
                    <dd className="mt-1">{formatCallDuration(call.duration_seconds)}</dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Created</dt>
                    <dd className="mt-1">
                      {formatActivityTimestamp(call.created_at)}
                    </dd>
                  </div>
                </dl>

                {outcome ? (
                  <p className="mt-4 text-sm text-slate-600">
                    {isSimulated ? "Simulated outcome" : "Outcome"}: {outcome}
                  </p>
                ) : null}
                {summary ? (
                  <p className="mt-2 text-sm text-slate-600">
                    {isSimulated ? "Simulated summary: " : ""}{summary}
                  </p>
                ) : null}
                {call.status === "FAILED" && failureReason ? (
                  <p className="mt-3 text-sm text-red-700">
                    Failure reason: {failureReason}
                  </p>
                ) : null}
              </article>
            );
          })}
        </div>
      )}
    </>
  );
}

function LeadsView({
  leads,
  calls,
  workflows,
  state,
}: {
  leads: LeadEvent[];
  calls: CallApiItem[] | null;
  workflows: WorkflowApiItem[] | null;
  state: LeadsState;
}) {
  const workflowsById = new Map((workflows ?? []).map((workflow) => [workflow.id, workflow]));

  return (
    <>
      <header className="border-b border-line pb-5">
        <p className="text-sm font-medium text-brand">Workspace</p>
        <h2 className="mt-1 text-2xl font-semibold">Leads</h2>
        <p className="mt-1 text-sm text-slate-600">
          Recent leads (up to 100); associated calls are limited to the latest 100 call records.
        </p>
      </header>

      {state === "loading" ? (
        <p className="mt-6 text-sm text-slate-600">Loading leads...</p>
      ) : state === "error" ? (
        <p className="mt-6 text-sm text-slate-600">Unable to load leads.</p>
      ) : state === "ready" && leads.length === 0 ? (
        <p className="mt-6 text-sm text-slate-600">No leads yet.</p>
      ) : (
        <div className="mt-6 space-y-3">
          {leads.map((lead) => {
            const email = textValue(lead.customer_payload?.email);
            const phone = textValue(lead.customer_payload?.phone);
            const linkedCalls = calls?.filter((call) => call.event_id === lead.id) ?? [];
            const workflow = lead.workflow_id
              ? workflowsById.get(lead.workflow_id)
              : undefined;
            const workflowLabel =
              lead.workflow_id === null
                ? linkedCalls.length > 0
                  ? "No workflow linked"
                  : "No matching workflow"
                : lead.workflow_id
                  ? workflow?.name || "Workflow details unavailable"
                  : "Workflow details unavailable";
            const canConfirmNoMatch =
              lead.workflow_id === null &&
              linkedCalls.length === 0 &&
              calls !== null &&
              calls.length < 100;
            const noCallMessage = canConfirmNoMatch
              ? "No matching workflow — No call initiated"
              : lead.workflow_id
                ? "Workflow matched — Call details unavailable"
                : "Call status unavailable";
            const payloadDetails: Array<[string, string | undefined]> = [
              ["Property type", payloadDisplayValue(lead.payload?.property_type)],
              ["Location", payloadDisplayValue(lead.payload?.location)],
              ["Budget", payloadDisplayValue(lead.payload?.budget)],
              ["Service", payloadDisplayValue(lead.payload?.service)],
              ["Preferred date", payloadDisplayValue(lead.payload?.preferred_date)],
              ["Preferred time", payloadDisplayValue(lead.payload?.preferred_time)],
            ];
            const availablePayloadDetails = payloadDetails.filter(
              (detail): detail is [string, string] => Boolean(detail[1]),
            );

            return (
              <article key={lead.id} className="rounded border border-line bg-white p-4">
                <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
                  <div>
                    <p className="text-sm font-medium">
                      {textValue(lead.customer_payload?.name) || "Lead details unavailable"}
                    </p>
                    {email ? (
                      <p className="mt-1 text-sm text-slate-600">{email}</p>
                    ) : null}
                    {phone ? (
                      <p className="mt-1 text-sm text-slate-600">{phone}</p>
                    ) : null}
                  </div>
                  <p className="text-sm text-slate-500">
                    Event status: {humanizeCallValue(lead.status)}
                  </p>
                </div>

                <dl className="mt-4 grid gap-3 text-sm sm:grid-cols-3">
                  <div>
                    <dt className="text-slate-500">Source</dt>
                    <dd className="mt-1">{lead.source}</dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Event status</dt>
                    <dd className="mt-1">{humanizeCallValue(lead.status)}</dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Created</dt>
                    <dd className="mt-1">
                      {formatActivityTimestamp(lead.created_at)}
                    </dd>
                  </div>
                </dl>

                <div className="mt-4 border-t border-line pt-4 text-sm">
                  <p>
                    <span className="text-slate-500">Workflow: </span>
                    {workflowLabel}
                  </p>
                  <p className="mt-2 font-medium text-slate-700">Call status</p>
                  {linkedCalls.length === 0 ? (
                    <p className="mt-1 text-slate-600">{noCallMessage}</p>
                  ) : (
                    <div className="mt-1 space-y-3">
                      {linkedCalls.map((call) => {
                        const isSimulated = call.provider?.toLowerCase() === "mock";
                        const callStatusLabel =
                          call.status === "COMPLETED"
                            ? isSimulated
                              ? "Call completed — Simulated"
                              : "Call completed"
                            : call.status === "FAILED"
                              ? "Call failed"
                              : call.status === "QUEUED"
                                ? "Call queued"
                                : call.status === "INITIATED"
                                  ? "Call initiated"
                                  : call.status === "RINGING"
                                    ? "Call ringing"
                                    : call.status === "IN_PROGRESS"
                                      ? "Call in progress"
                                      : call.status === "NO_ANSWER"
                                        ? "Call no answer"
                                        : call.status === "BUSY"
                                          ? "Call busy"
                                          : call.status === "CANCELLED"
                                            ? "Call cancelled"
                                            : "Call status unavailable";
                        const failureReason = textValue(call.failure_reason);

                        return (
                          <div key={call.id} className="rounded bg-slate-50 px-3 py-2">
                            <p className="font-medium text-slate-700">{callStatusLabel}</p>
                            {isSimulated ? (
                              <p className="mt-1 text-xs text-amber-800">
                                Simulated call. No real customer interaction occurred.
                              </p>
                            ) : null}
                            {call.status === "FAILED" && failureReason ? (
                              <p className="mt-1 text-red-700">
                                Failure reason: {failureReason}
                              </p>
                            ) : null}
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>

                {availablePayloadDetails.length > 0 ? (
                  <dl className="mt-4 grid gap-3 border-t border-line pt-4 text-sm sm:grid-cols-3">
                    {availablePayloadDetails.map(([label, value]) => (
                      <div key={label}>
                        <dt className="text-slate-500">{label}</dt>
                        <dd className="mt-1">{value}</dd>
                      </div>
                    ))}
                  </dl>
                ) : null}
              </article>
            );
          })}
        </div>
      )}
    </>
  );
}

function AgentsView({
  agents,
  state,
}: {
  agents: AgentApiItem[];
  state: AgentsState;
}) {
  return (
    <>
      <header className="border-b border-line pb-5">
        <p className="text-sm font-medium text-brand">Workspace</p>
        <h2 className="mt-1 text-2xl font-semibold">Agents</h2>
        <p className="mt-1 text-sm text-slate-600">AI voice agents</p>
      </header>

      {state === "loading" ? (
        <p className="mt-6 text-sm text-slate-600">Loading agents...</p>
      ) : state === "error" ? (
        <p className="mt-6 text-sm text-slate-600">Unable to load agents.</p>
      ) : state === "ready" && agents.length === 0 ? (
        <p className="mt-6 text-sm text-slate-600">No agents configured.</p>
      ) : (
        <div className="mt-6 space-y-3">
          {agents.map((agent) => {
            const voice = textValue(agent.voice);
            const personality = textValue(agent.personality);

            return (
              <article key={agent.id} className="rounded border border-line bg-white p-4">
                <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
                  <p className="text-sm font-medium">{agent.name}</p>
                  <span
                    className={`w-fit rounded px-2 py-1 text-xs font-medium ${
                      agent.is_active
                        ? "bg-emerald-50 text-emerald-700"
                        : "bg-slate-100 text-slate-600"
                    }`}
                  >
                    {agent.is_active ? "Active" : "Inactive"}
                  </span>
                </div>

                <dl className="mt-4 grid gap-3 text-sm sm:grid-cols-3">
                  <div>
                    <dt className="text-slate-500">Language</dt>
                    <dd className="mt-1">{agent.language}</dd>
                  </div>
                  {voice ? (
                    <div>
                      <dt className="text-slate-500">Voice</dt>
                      <dd className="mt-1">{voice}</dd>
                    </div>
                  ) : null}
                  <div>
                    <dt className="text-slate-500">Created</dt>
                    <dd className="mt-1">
                      {formatActivityTimestamp(agent.created_at)}
                    </dd>
                  </div>
                </dl>

                {personality ? (
                  <p className="mt-4 border-t border-line pt-4 text-sm text-slate-600">
                    {personality}
                  </p>
                ) : null}
              </article>
            );
          })}
        </div>
      )}
    </>
  );
}

function AppointmentsView({
  appointments,
  state,
}: {
  appointments: AppointmentEvent[];
  state: AppointmentsState;
}) {
  return (
    <>
      <header className="border-b border-line pb-5">
        <p className="text-sm font-medium text-brand">Workspace</p>
        <h2 className="mt-1 text-2xl font-semibold">Appointments</h2>
        <p className="mt-1 text-sm text-slate-600">
          Scheduled customer visits and appointments
        </p>
      </header>

      {state === "loading" ? (
        <p className="mt-6 text-sm text-slate-600">Loading appointments...</p>
      ) : state === "error" ? (
        <p className="mt-6 text-sm text-slate-600">Unable to load appointments.</p>
      ) : state === "ready" && appointments.length === 0 ? (
        <p className="mt-6 text-sm text-slate-600">No appointments scheduled.</p>
      ) : (
        <div className="mt-6 space-y-3">
          {appointments.map((appointment) => {
            const nestedAppointment = recordValue(appointment.payload?.appointment);
            const payloadValue = (field: string) =>
              nestedAppointment?.[field] ?? appointment.payload?.[field];
            const email = textValue(appointment.customer_payload?.email);
            const phone = textValue(appointment.customer_payload?.phone);
            const appointmentType = textValue(payloadValue("appointment_type"));
            const service = payloadDisplayValue(payloadValue("service"));
            const propertyType = payloadDisplayValue(payloadValue("property_type"));
            const location = payloadDisplayValue(payloadValue("location"));
            const date =
  payloadDisplayValue(payloadValue("scheduled_date")) ??
  payloadDisplayValue(payloadValue("date")) ??
  payloadDisplayValue(payloadValue("preferred_date"));

const time =
  payloadDisplayValue(payloadValue("scheduled_time")) ??
  payloadDisplayValue(payloadValue("time")) ??
  payloadDisplayValue(payloadValue("preferred_time"));
            const schedule = [date, time].filter(Boolean).join(" at ");
            const details: Array<[string, string | undefined]> = [
              ["Service", service],
              ["Property type", propertyType],
              ["Location", location],
            ];
            const availableDetails = details.filter(
              (detail): detail is [string, string] => Boolean(detail[1]),
            );

            return (
              <article
                key={appointment.id}
                className="rounded border border-line bg-white p-4"
              >
                <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
                  <div>
                    <p className="text-sm font-medium">
                      {textValue(appointment.customer_payload?.name) || "Customer details unavailable"}
                    </p>
                    {email ? (
                      <p className="mt-1 text-sm text-slate-600">{email}</p>
                    ) : null}
                    {phone ? (
                      <p className="mt-1 text-sm text-slate-600">{phone}</p>
                    ) : null}
                  </div>
                  <p className="text-sm text-slate-500">
                    {humanizeCallValue(appointment.status)}
                  </p>
                </div>

                <dl className="mt-4 grid gap-3 text-sm sm:grid-cols-3">
                  <div>
                    <dt className="text-slate-500">Type</dt>
                    <dd className="mt-1">
                      {appointmentType === "site_visit" ? "Site visit" : "Appointment"}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Scheduled</dt>
                    <dd className="mt-1">{schedule || "Not scheduled"}</dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Created</dt>
                    <dd className="mt-1">
                      {formatActivityTimestamp(appointment.created_at)}
                    </dd>
                  </div>
                </dl>

                {availableDetails.length > 0 ? (
                  <dl className="mt-4 grid gap-3 border-t border-line pt-4 text-sm sm:grid-cols-3">
                    {availableDetails.map(([label, value]) => (
                      <div key={label}>
                        <dt className="text-slate-500">{label}</dt>
                        <dd className="mt-1">{value}</dd>
                      </div>
                    ))}
                  </dl>
                ) : null}
              </article>
            );
          })}
        </div>
      )}
    </>
  );
}


function BusinessSettingsView({
  profile,
  state,
  isSaving,
  feedback,
  onSave,
  onRetry,
}: {
  profile: BusinessProfileApiItem | null;
  state: BusinessProfileState;
  isSaving: boolean;
  feedback: { kind: "success" | "error"; message: string } | null;
  onSave: (payload: BusinessProfileUpdatePayload) => Promise<void>;
  onRetry: () => void;
}) {
  const [name, setName] = useState("");
  const [timezone, setTimezone] = useState("");
  const [phoneNumber, setPhoneNumber] = useState("");

  useEffect(() => {
    if (!profile) return;
    setName(profile.name);
    setTimezone(profile.timezone);
    setPhoneNumber(profile.phone_number ?? "");
  }, [profile]);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isSaving || !name.trim() || !timezone.trim()) return;
    void onSave({
      name: name.trim(),
      timezone: timezone.trim(),
      phone_number: phoneNumber.trim() || null,
    });
  }

  return (
    <>
      <header className="border-b border-line pb-5">
        <p className="text-sm font-medium text-brand">Workspace</p>
        <h2 className="mt-1 text-2xl font-semibold">Business Settings</h2>
        <p className="mt-1 text-sm text-slate-600">
          Manage the business profile used by workflows and call introductions.
        </p>
        {profile ? (
          <p className="mt-3 text-sm font-medium text-slate-700">
            Current business: {profile.name}
          </p>
        ) : null}
      </header>

      {state === "loading" ? (
        <p className="mt-6 text-sm text-slate-600" role="status">
          Loading business profile...
        </p>
      ) : state === "error" ? (
        <div className="mt-6" role="alert">
          <p className="text-sm text-red-600">
            Unable to load the business profile.
          </p>
          <button
            type="button"
            onClick={onRetry}
            className="mt-3 rounded border border-line px-3 py-2 text-sm font-medium hover:bg-slate-50"
          >
            Try again
          </button>
        </div>
      ) : profile ? (
        <form
          onSubmit={submit}
          className="mt-6 max-w-2xl rounded border border-line bg-white p-4 sm:p-6"
        >
          {feedback ? (
            <p
              role={feedback.kind === "error" ? "alert" : "status"}
              className={`mb-4 text-sm ${feedback.kind === "error" ? "text-red-600" : "text-emerald-700"}`}
            >
              {feedback.message}
            </p>
          ) : null}

          <label className="mb-4 block text-sm font-medium">
            Business name
            <input
              required
              maxLength={255}
              value={name}
              onChange={(event) => setName(event.target.value)}
              className="mt-1 w-full rounded border border-line px-3 py-2 font-normal outline-none focus:border-brand focus:ring-2 focus:ring-teal-100"
            />
          </label>

          <label className="mb-4 block text-sm font-medium">
            Timezone
            <input
              required
              maxLength={64}
              value={timezone}
              onChange={(event) => setTimezone(event.target.value)}
              placeholder="Asia/Kolkata"
              className="mt-1 w-full rounded border border-line px-3 py-2 font-normal outline-none focus:border-brand focus:ring-2 focus:ring-teal-100"
            />
          </label>

          <label className="block text-sm font-medium">
            Phone number <span className="font-normal text-slate-500">(optional)</span>
            <input
              type="tel"
              maxLength={32}
              value={phoneNumber}
              onChange={(event) => setPhoneNumber(event.target.value)}
              className="mt-1 w-full rounded border border-line px-3 py-2 font-normal outline-none focus:border-brand focus:ring-2 focus:ring-teal-100"
            />
          </label>

          <div className="mt-6 border-t border-line pt-4">
            <button
              type="submit"
              disabled={isSaving || !name.trim() || !timezone.trim()}
              className="rounded bg-brand px-4 py-2 text-sm font-medium text-white hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {isSaving ? "Saving..." : "Save"}
            </button>
          </div>
        </form>
      ) : null}
    </>
  );
}

function WorkflowsView({
  workflows,
  state,
  onCreate,
  onEnabledChange,
  updatingWorkflowId,
  updateError,
  createFeedback,
}: {
  workflows: WorkflowApiItem[];
  state: WorkflowsState;
  onCreate: () => void;
  onEnabledChange: (workflowId: string, enabled: boolean) => Promise<void>;
  updatingWorkflowId: string | null;
  updateError: string | null;
  createFeedback: { kind: "success" | "error"; message: string } | null;
}) {
  return (
    <>
      <header className="flex flex-col gap-4 border-b border-line pb-5 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <p className="text-sm font-medium text-brand">Workspace</p>
          <h2 className="mt-1 text-2xl font-semibold">Workflows</h2>
          <p className="mt-1 text-sm text-slate-600">
            Automation rules for incoming leads and appointments
          </p>
        </div>
        <button
          type="button"
          onClick={onCreate}
          className="rounded bg-brand px-4 py-2 text-sm font-medium text-white hover:opacity-90"
        >
          Create Workflow
        </button>
      </header>
      {createFeedback ? (
        <p
          role={createFeedback.kind === "error" ? "alert" : "status"}
          className={`mt-4 text-sm ${createFeedback.kind === "error" ? "text-red-600" : "text-emerald-700"}`}
        >
          {createFeedback.message}
        </p>
      ) : null}
      {updateError ? (
  <p role="alert" className="mt-4 text-sm text-red-600">
    {updateError}
  </p>
) : null}

      {state === "loading" ? (
        <p className="mt-6 text-sm text-slate-600">Loading workflows...</p>
      ) : state === "error" ? (
        <p className="mt-6 text-sm text-slate-600">
          Unable to load workflows.
        </p>
      ) : state === "ready" && workflows.length === 0 ? (
        <p className="mt-6 text-sm text-slate-600">
          No workflows configured.
        </p>
      ) : (
        <div className="mt-6 space-y-3">
          {workflows.map((workflow) => {
            const objective = textValue(workflow.config.objective);

            return (
              <article
                key={workflow.id}
                className="rounded border border-line bg-white p-4"
              >
                <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
                  <div>
                    <p className="text-sm font-medium">{workflow.name}</p>
                    <p className="mt-1 text-sm text-slate-600">
                      {workflow.trigger.replace(/[._]/g, " ")}
                    </p>
                  </div>

                  
<div className="flex items-center gap-2">
  <span
    className={`w-fit rounded px-2 py-1 text-xs font-medium ${
      workflow.enabled
        ? "bg-emerald-50 text-emerald-700"
        : "bg-slate-100 text-slate-600"
    }`}
  >
    {workflow.enabled ? "Enabled" : "Disabled"}
  </span>

  <button
    type="button"
    onClick={() =>
      void onEnabledChange(workflow.id, !workflow.enabled)
    }
    disabled={updatingWorkflowId === workflow.id}
    className="rounded border border-line px-3 py-1 text-xs font-medium hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60"
  >
    {updatingWorkflowId === workflow.id
      ? "Updating..."
      : workflow.enabled
        ? "Disable"
        : "Enable"}
  </button>
</div>
                </div>

                <dl className="mt-4 grid gap-3 text-sm sm:grid-cols-3">
                  <div>
                    <dt className="text-slate-500">Action</dt>
                    <dd className="mt-1">
                      {humanizeCallValue(workflow.action)}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Timing</dt>
                    <dd className="mt-1">
                      {humanizeCallValue(workflow.timing)}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Created</dt>
                    <dd className="mt-1">
                      {formatActivityTimestamp(workflow.created_at)}
                    </dd>
                  </div>
                </dl>

                {objective ? (
                  <p className="mt-4 border-t border-line pt-4 text-sm text-slate-600">
                    Objective: {objective}
                  </p>
                ) : null}
              </article>
            );
          })}
        </div>
      )}
    </>
  );
}

function CreateWorkflowModal({
  agents,
  agentsState,
  isSaving,
  errorMessage,
  onClose,
  onSubmit,
}: {
  agents: AgentApiItem[];
  agentsState: AgentsState;
  isSaving: boolean;
  errorMessage: string | null;
  onClose: () => void;
  onSubmit: (payload: WorkflowCreatePayload) => Promise<void>;
}) {
  const [name, setName] = useState("");
  const [trigger, setTrigger] = useState<WorkflowCreatePayload["trigger"]>(
    "lead.created",
  );
  const [agentId, setAgentId] = useState("");
  const [objective, setObjective] = useState("");
  const [enabled, setEnabled] = useState(true);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isSaving || !name.trim()) return;
    void onSubmit({
      name: name.trim(),
      trigger,
      action: "outbound_call",
      ...(agentId ? { agent_id: agentId } : {}),
      timing: "immediate",
      config: objective.trim() ? { objective: objective.trim() } : {},
      enabled,
    });
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center overflow-y-auto bg-slate-900/40 p-4"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !isSaving) onClose();
      }}
    >
      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="create-workflow-title"
        className="my-auto w-full max-w-lg rounded-lg border border-line bg-white p-5 shadow-xl sm:p-6"
      >
        <div className="flex items-start justify-between gap-4">
          <div>
            <h3 id="create-workflow-title" className="text-lg font-semibold">
              Create Workflow
            </h3>
            <p className="mt-1 text-sm text-slate-600">
              Choose when the outbound call workflow should run.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={isSaving}
            aria-label="Close form"
            className="rounded px-2 py-1 text-slate-500 hover:bg-slate-100 disabled:opacity-50"
          >
            ✕
          </button>
        </div>

        <form onSubmit={submit} className="mt-5 space-y-4">
          {errorMessage ? (
            <p role="alert" className="rounded bg-red-50 px-3 py-2 text-sm text-red-700">
              {errorMessage}
            </p>
          ) : null}
          <label className="block text-sm font-medium">
            Workflow name
            <input
              autoFocus
              required
              maxLength={255}
              value={name}
              onChange={(event) => setName(event.target.value)}
              className="mt-1 w-full rounded border border-line px-3 py-2 font-normal outline-none focus:border-brand focus:ring-2 focus:ring-teal-100"
              placeholder="e.g. New lead follow-up"
            />
          </label>

          <label className="block text-sm font-medium">
            Trigger
            <select
              value={trigger}
              onChange={(event) =>
                setTrigger(event.target.value as WorkflowCreatePayload["trigger"])
              }
              className="mt-1 w-full rounded border border-line bg-white px-3 py-2 font-normal outline-none focus:border-brand focus:ring-2 focus:ring-teal-100"
            >
              <option value="lead.created">Lead created</option>
              <option value="appointment.created">Appointment created</option>
            </select>
          </label>

          <label className="block text-sm font-medium">
            Action
            <input
              value="Outbound call"
              readOnly
              className="mt-1 w-full rounded border border-line bg-slate-50 px-3 py-2 font-normal text-slate-600"
            />
          </label>

          <label className="block text-sm font-medium">
            Agent <span className="font-normal text-slate-500">(optional)</span>
            <select
              value={agentId}
              onChange={(event) => setAgentId(event.target.value)}
              disabled={agentsState === "loading" || agentsState === "error"}
              className="mt-1 w-full rounded border border-line bg-white px-3 py-2 font-normal outline-none focus:border-brand focus:ring-2 focus:ring-teal-100 disabled:bg-slate-50"
            >
              <option value="">
                {agentsState === "loading"
                  ? "Loading agents..."
                  : agentsState === "error"
                    ? "Agents unavailable"
                    : "No agent selected"}
              </option>
              {agents.map((agent) => (
                <option key={agent.id} value={agent.id}>
                  {agent.name}{agent.is_active ? "" : " (inactive)"}
                </option>
              ))}
            </select>
            {agentsState === "error" ? (
              <span className="mt-1 block text-xs font-normal text-amber-700">
                Agent list could not be loaded. You can still create the workflow without an agent.
              </span>
            ) : null}
          </label>

          <label className="block text-sm font-medium">
            Objective <span className="font-normal text-slate-500">(optional)</span>
            <textarea
              rows={3}
              value={objective}
              onChange={(event) => setObjective(event.target.value)}
              className="mt-1 w-full resize-y rounded border border-line px-3 py-2 font-normal outline-none focus:border-brand focus:ring-2 focus:ring-teal-100"
              placeholder="What should the call accomplish?"
            />
          </label>

          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={enabled}
              onChange={(event) => setEnabled(event.target.checked)}
              className="h-4 w-4 accent-teal-700"
            />
            Enabled
          </label>

          <div className="flex flex-col-reverse gap-2 border-t border-line pt-4 sm:flex-row sm:justify-end">
            <button
              type="button"
              onClick={onClose}
              disabled={isSaving}
              className="rounded border border-line px-4 py-2 text-sm font-medium hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSaving || !name.trim()}
              className="rounded bg-brand px-4 py-2 text-sm font-medium text-white hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {isSaving ? "Creating..." : "Create workflow"}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}

function Metric({
  label,
  value,
}: {
  label: string;
  value: string;
}) {
  return (
    <div className="rounded border border-line bg-white p-4">
      <p className="text-sm text-slate-500">{label}</p>
      <p className="mt-2 text-2xl font-semibold">{value}</p>
    </div>
  );
}
