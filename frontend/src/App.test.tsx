import "@testing-library/jest-dom/vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";

const session = {
  user: {
    id: "user-1",
    business_id: "business-1",
    email: "owner@example.test",
    full_name: "SwarVox Owner",
    role: "owner",
  },
  csrf_token: "a".repeat(64),
};

const workflow = {
  id: "workflow-1",
  name: "Lead follow-up",
  trigger: "lead.created",
  action: "outbound_call",
  agent_id: null,
  timing: "immediate",
  config: { objective: "Follow up" },
  enabled: true,
  created_at: "2026-10-26T00:00:00Z",
};

const callEvent = {
  id: "event-1",
  event_type: "lead.created",
  source: "website",
  workflow_id: "workflow-1",
  customer_payload: { name: "Mira Patel", phone: "+10000000001" },
  payload: { service: "Consultation" },
  status: "COMPLETED",
  created_at: "2026-10-26T00:00:00Z",
};

const callRecord = {
  id: "call-1",
  business_id: "business-1",
  customer_id: "customer-1",
  event_id: "event-1",
  agent_id: "agent-1",
  direction: "OUTBOUND",
  status: "COMPLETED",
  provider: "mock",
  provider_call_id: "mock-call-1",
  from_number: "+10000000000",
  to_number: "+10000000001",
  duration_seconds: 42,
  outcome: "confirmed",
  summary: "Generated simulation summary.",
  failure_reason: null,
  created_at: "2026-10-26T00:00:00Z",
};

function response(payload?: unknown, status = 200, contentType = "application/json") {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: { get: (name: string) => name.toLowerCase() === "content-type" ? contentType : null },
    json: vi.fn().mockResolvedValue(payload),
  } as unknown as Response;
}

function installFetch(
  handler: (url: string, init?: RequestInit) => Response | Promise<Response>,
) {
  const mock = vi.fn((input: RequestInfo | URL, init?: RequestInit) =>
    Promise.resolve(handler(String(input), init)),
  );
  vi.stubGlobal("fetch", mock);
  return mock;
}

function defaultAuthedResponse(url: string) {
  const path = new URL(url).pathname;
  if (path.endsWith("/auth/me")) return response(session);
  if (path.endsWith("/health")) return response({ status: "ok" });
  if (path.includes("/today/count")) return response({ count: 0 });
  if (path.endsWith("/events") || path.endsWith("/calls") || path.endsWith("/agents") || path.endsWith("/workflows")) return response([]);
  return response({});
}

describe("App", () => {
  beforeEach(() => vi.unstubAllGlobals());

  it("bootstraps the session before requesting dashboard data", async () => {
    const fetchMock = installFetch((url) => defaultAuthedResponse(url));
    render(<App />);

    expect(await screen.findByRole("button", { name: "Sign out" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "SwarVox AI" })).toBeInTheDocument();
    expect(await screen.findByText("Platform online")).toBeInTheDocument();
    expect(screen.getByText("Calls today")).toBeInTheDocument();
    const paths = fetchMock.mock.calls.map(([url]) => new URL(String(url)).pathname);
    expect(paths[0]).toBe("/api/v1/auth/me");
    expect(paths.some((path) => path === "/api/v1/calls/today/count")).toBe(true);
  });

  it("shows login on an initial 401 without requesting protected data", async () => {
    const fetchMock = installFetch((url) =>
      new URL(url).pathname.endsWith("/auth/me")
        ? response({ detail: "Authentication required" }, 401)
        : defaultAuthedResponse(url),
    );
    render(<App />);

    expect(await screen.findByRole("heading", { name: "Sign in to SwarVox AI" })).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("opens the browser voice demo and sends text fallback to the real AI endpoint", async () => {
    const fetchMock = installFetch((url) => {
      if (new URL(url).pathname.endsWith("/voice-assistant/chat")) {
        return response({ reply: "SwarVox helps businesses automate voice workflows." });
      }
      return defaultAuthedResponse(url);
    });
    render(<App />);
    await screen.findByRole("button", { name: "Sign out" });
    fireEvent.click(screen.getByRole("button", { name: "Voice Assistant" }));
    expect(screen.getByText("Browser-based voice demo · No telephone call")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Type a message"), { target: { value: "What is SwarVox?" } });
    fireEvent.click(screen.getByRole("button", { name: "Send message" }));
    expect(await screen.findByText("SwarVox helps businesses automate voice workflows.")).toBeInTheDocument();
    const chatCall = fetchMock.mock.calls.find(([url]) => new URL(String(url)).pathname.endsWith("/voice-assistant/chat"));
    expect(JSON.parse(String(chatCall?.[1]?.body))).toEqual({ messages: [{ role: "user", content: "What is SwarVox?" }] });
    expect(new Headers(chatCall?.[1]?.headers).get("X-CSRF-Token")).toBe("a".repeat(64));
  });

  it("shows an actionable provider authentication error", async () => {
    installFetch((url) => new URL(url).pathname.endsWith("/voice-assistant/chat")
      ? response({ detail: { category: "authentication", message: "private provider diagnostic" } }, 502)
      : defaultAuthedResponse(url));
    render(<App />);
    await screen.findByRole("button", { name: "Sign out" });
    fireEvent.click(screen.getByRole("button", { name: "Voice Assistant" }));
    fireEvent.change(screen.getByLabelText("Type a message"), { target: { value: "Hello" } });
    fireEvent.click(screen.getByRole("button", { name: "Send message" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("AI provider authentication failed. Check the backend API key configuration.");
    expect(screen.queryByText("private provider diagnostic")).not.toBeInTheDocument();
  });

  it("shows the Gemini key name when backend configuration is missing", async () => {
    installFetch((url) => new URL(url).pathname.endsWith("/voice-assistant/chat")
      ? response({ detail: "Voice assistant AI is not configured. Add GEMINI_API_KEY to the backend environment." }, 503)
      : defaultAuthedResponse(url));
    render(<App />);
    await screen.findByRole("button", { name: "Sign out" });
    fireEvent.click(screen.getByRole("button", { name: "Voice Assistant" }));
    fireEvent.change(screen.getByLabelText("Type a message"), { target: { value: "Hello" } });
    fireEvent.click(screen.getByRole("button", { name: "Send message" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Add GEMINI_API_KEY to the backend environment.");
    expect(screen.queryByText(/OPENAI_API_KEY/)).not.toBeInTheDocument();
  });

  it("submits the expected login JSON with credentials and opens the dashboard", async () => {
    const fetchMock = installFetch((url, init) => {
      const path = new URL(url).pathname;
      if (path.endsWith("/auth/me")) return response({}, 401);
      if (path.endsWith("/auth/login")) return response(session);
      return defaultAuthedResponse(url);
    });
    render(<App />);
    await screen.findByRole("heading", { name: "Sign in to SwarVox AI" });
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "owner@example.test" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "private-password" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByRole("button", { name: "Sign out" })).toBeInTheDocument();
    const loginCall = fetchMock.mock.calls.find(([url]) => new URL(String(url)).pathname.endsWith("/auth/login"));
    expect(loginCall?.[1]?.credentials).toBe("include");
    expect(new Headers(loginCall?.[1]?.headers).get("Content-Type")).toBe("application/json");
    expect(JSON.parse(String(loginCall?.[1]?.body))).toEqual({ email: "owner@example.test", password: "private-password" });
    expect(screen.queryByLabelText("Password")).not.toBeInTheDocument();
  });

  it("shows a generic error for failed login", async () => {
    installFetch((url) => {
      const path = new URL(url).pathname;
      if (path.endsWith("/auth/me")) return response({}, 401);
      if (path.endsWith("/auth/login")) return response({ detail: "Invalid email or password" }, 401);
      return defaultAuthedResponse(url);
    });
    render(<App />);
    await screen.findByRole("heading", { name: "Sign in to SwarVox AI" });
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "unknown@example.test" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "wrong" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Unable to sign in with those details");
    expect(screen.getByRole("alert")).not.toHaveTextContent("unknown@example.test");
  });

  it("sends credentials and the in-memory CSRF token with dashboard mutations", async () => {
    const fetchMock = installFetch((url, init) => {
      const path = new URL(url).pathname;
      if (path.endsWith("/workflows") && init?.method === "POST") return response({ ...workflow, name: "New follow-up" }, 201);
      if (path.endsWith("/workflows/workflow-1/enabled")) return response({ ...workflow, enabled: false });
      if (path.endsWith("/workflows")) return response([workflow]);
      if (path.endsWith("/agents")) return response([]);
      if (path.endsWith("/business/profile") && init?.method === "PATCH") return response({ id: "business-1", name: "Updated", timezone: "Asia/Kolkata", phone_number: null, settings: {} });
      if (path.endsWith("/business/profile")) return response({ id: "business-1", name: "SwarVox Demo", timezone: "Asia/Kolkata", phone_number: null, settings: {} });
      return defaultAuthedResponse(url);
    });
    render(<App />);
    await screen.findByRole("button", { name: "Sign out" });

    fireEvent.click(screen.getByRole("button", { name: "Workflows" }));
    fireEvent.click(await screen.findByRole("button", { name: "Disable" }));
    await waitFor(() => expect(fetchMock.mock.calls.some(([url]) => new URL(String(url)).pathname.endsWith("/workflows/workflow-1/enabled"))).toBe(true));

    fireEvent.click(screen.getByRole("button", { name: "Create Workflow" }));
    fireEvent.change(screen.getByLabelText("Workflow name"), { target: { value: "New follow-up" } });
    fireEvent.click(screen.getByRole("button", { name: "Create workflow" }));
    await waitFor(() => expect(fetchMock.mock.calls.some(([url], index) => new URL(String(url)).pathname.endsWith("/workflows") && fetchMock.mock.calls[index][1]?.method === "POST")).toBe(true));

    fireEvent.click(screen.getByRole("button", { name: "Business Settings" }));
    await screen.findByText("Current business: SwarVox Demo");
    fireEvent.change(screen.getByLabelText(/Business name/), { target: { value: "Updated" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(fetchMock.mock.calls.some(([url], index) => new URL(String(url)).pathname.endsWith("/business/profile") && fetchMock.mock.calls[index][1]?.method === "PATCH")).toBe(true));

    const mutationCalls = fetchMock.mock.calls.filter(([, init]) => ["POST", "PATCH"].includes(init?.method ?? ""));
    expect(mutationCalls.length).toBe(3);
    for (const [, init] of mutationCalls) {
      expect(init?.credentials).toBe("include");
      expect(new Headers(init?.headers).get("X-CSRF-Token")).toBe(session.csrf_token);
    }
  });

  it("sends CSRF on logout and returns to login only after success", async () => {
    const fetchMock = installFetch((url, init) => {
      const path = new URL(url).pathname;
      if (path.endsWith("/auth/logout")) return response(undefined, 204, "");
      return defaultAuthedResponse(url);
    });
    render(<App />);
    await screen.findByRole("button", { name: "Sign out" });
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));

    expect(await screen.findByRole("heading", { name: "Sign in to SwarVox AI" })).toBeInTheDocument();
    const logoutCall = fetchMock.mock.calls.find(([url]) => new URL(String(url)).pathname.endsWith("/auth/logout"));
    expect(logoutCall?.[1]?.method).toBe("POST");
    expect(logoutCall?.[1]?.credentials).toBe("include");
    expect(new Headers(logoutCall?.[1]?.headers).get("X-CSRF-Token")).toBe(session.csrf_token);
  });

  it("returns to login when a protected request reports an expired session", async () => {
    let expired = false;
    installFetch((url) => {
      const path = new URL(url).pathname;
      if (path.endsWith("/auth/me")) return response(session);
      if (path.endsWith("/calls/today/count") && !expired) {
        expired = true;
        return response({ detail: "Authentication required" }, 401);
      }
      return defaultAuthedResponse(url);
    });
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Sign in to SwarVox AI" })).toBeInTheDocument();
    expect(screen.queryByText("Calls today")).not.toBeInTheDocument();
  });

  it("shows a retryable error for bootstrap server errors", async () => {
    let first = true;
    installFetch((url) => {
      if (new URL(url).pathname.endsWith("/auth/me")) {
        if (first) {
          first = false;
          return response({ detail: "Unavailable" }, 503);
        }
        return response({}, 401);
      }
      return defaultAuthedResponse(url);
    });
    render(<App />);
    expect(await screen.findByRole("alert")).toHaveTextContent("service is temporarily unavailable");
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("heading", { name: "Sign in to SwarVox AI" })).toBeInTheDocument();
  });

  it("shows a retryable error when bootstrap cannot reach the backend", async () => {
    let first = true;
    installFetch((url) => {
      if (new URL(url).pathname.endsWith("/auth/me")) {
        if (first) {
          first = false;
          throw new TypeError("Network error");
        }
        return response(session);
      }
      return defaultAuthedResponse(url);
    });
    render(<App />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Unable to verify your session");
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("button", { name: "Sign out" })).toBeInTheDocument();
  });

  it("shows the linked lead, workflow, call details, and simulated status", async () => {
    const fetchMock = installFetch((url) => {
      const path = new URL(url).pathname;
      if (path === "/api/v1/calls") return response([callRecord]);
      if (path === "/api/v1/events") return response([callEvent]);
      if (path === "/api/v1/workflows") return response([workflow]);
      return defaultAuthedResponse(url);
    });
    render(<App />);
    await screen.findByRole("button", { name: "Sign out" });
    fireEvent.click(screen.getByRole("button", { name: "Calls" }));

    expect(await screen.findByText("Lead: Mira Patel")).toBeInTheDocument();
    expect(screen.getByText("Phone: +10000000001")).toBeInTheDocument();
    expect(screen.getByText("Lead follow-up")).toBeInTheDocument();
    expect(screen.getByText("completed")).toBeInTheDocument();
    expect(screen.getByText("Simulated call")).toBeInTheDocument();
    expect(screen.getByText(/No real customer interaction occurred/)).toBeInTheDocument();
    expect(screen.getByText(/Simulated outcome/)).toHaveTextContent("confirmed");
    expect(screen.getByText(/Simulated summary/)).toHaveTextContent("Generated simulation summary.");

    const callRequest = fetchMock.mock.calls.find(([url]) => new URL(String(url)).pathname === "/api/v1/calls");
    expect(callRequest?.[1]?.credentials).toBe("include");
  });

  it("shows a failed call's available failure reason", async () => {
    const failedCall = {
      ...callRecord,
      status: "FAILED",
      failure_reason: "Provider invocation failed.",
      outcome: null,
      summary: null,
    };
    installFetch((url) => {
      const path = new URL(url).pathname;
      if (path === "/api/v1/calls") return response([failedCall]);
      if (path === "/api/v1/events") return response([callEvent]);
      if (path === "/api/v1/workflows") return response([workflow]);
      return defaultAuthedResponse(url);
    });
    render(<App />);
    await screen.findByRole("button", { name: "Sign out" });
    fireEvent.click(screen.getByRole("button", { name: "Calls" }));

    expect(await screen.findByText("failed")).toBeInTheDocument();
    expect(screen.getByText("Failure reason: Provider invocation failed.")).toBeInTheDocument();
  });

  it("shows clear fallbacks when event or workflow details are missing", async () => {
    installFetch((url) => {
      const path = new URL(url).pathname;
      if (path === "/api/v1/calls") return response([callRecord]);
      if (path === "/api/v1/events") return response([]);
      if (path === "/api/v1/workflows") return response([]);
      return defaultAuthedResponse(url);
    });
    render(<App />);
    await screen.findByRole("button", { name: "Sign out" });
    fireEvent.click(screen.getByRole("button", { name: "Calls" }));

    expect(await screen.findByText("Lead: Lead details unavailable")).toBeInTheDocument();
    expect(screen.getByText("Workflow details unavailable")).toBeInTheDocument();
  });

  it("handles absent and unresolved workflow relationships", async () => {
    installFetch((url) => {
      const path = new URL(url).pathname;
      if (path === "/api/v1/calls") {
        return response([
          callRecord,
          { ...callRecord, id: "call-2", event_id: "event-2" },
        ]);
      }
      if (path === "/api/v1/events") {
        return response([
          { ...callEvent, workflow_id: null },
          { ...callEvent, id: "event-2", workflow_id: "deleted-workflow-1" },
        ]);
      }
      if (path === "/api/v1/workflows") return response([]);
      return defaultAuthedResponse(url);
    });
    render(<App />);
    await screen.findByRole("button", { name: "Sign out" });
    fireEvent.click(screen.getByRole("button", { name: "Calls" }));

    expect(await screen.findByText("No workflow linked")).toBeInTheDocument();
    expect(screen.getByText("Workflow details unavailable")).toBeInTheDocument();
  });

  it("shows a loading state while the Calls request is pending", async () => {
    let callRequestCount = 0;
    let resolveCalls: ((value: Response) => void) | undefined;
    installFetch((url) => {
      const path = new URL(url).pathname;
      if (path === "/api/v1/calls") {
        callRequestCount += 1;
        if (callRequestCount === 1) return response([]);
        return new Promise<Response>((resolve) => {
          resolveCalls = resolve;
        });
      }
      return defaultAuthedResponse(url);
    });
    render(<App />);
    await screen.findByRole("button", { name: "Sign out" });
    await waitFor(() => expect(callRequestCount).toBe(1));
    fireEvent.click(screen.getByRole("button", { name: "Calls" }));

    expect(await screen.findByText("Loading calls...")).toBeInTheDocument();
    expect(resolveCalls).toBeDefined();
    resolveCalls?.(response([]));
    expect(await screen.findByText("No calls yet.")).toBeInTheDocument();
  });

  it("shows an error when the Calls endpoint fails", async () => {
    let callRequestCount = 0;
    installFetch((url) => {
      const path = new URL(url).pathname;
      if (path === "/api/v1/calls") {
        callRequestCount += 1;
        return callRequestCount === 1
          ? response([])
          : response({ detail: "Unavailable" }, 503);
      }
      return defaultAuthedResponse(url);
    });
    render(<App />);
    await screen.findByRole("button", { name: "Sign out" });
    await waitFor(() => expect(callRequestCount).toBe(1));
    fireEvent.click(screen.getByRole("button", { name: "Calls" }));

    expect(await screen.findByText("Unable to load calls.")).toBeInTheDocument();
  });

  it("shows a lead's completed simulated call separately from its event status", async () => {
    installFetch((url) => {
      const path = new URL(url).pathname;
      if (path === "/api/v1/events") return response([callEvent]);
      if (path === "/api/v1/calls") return response([callRecord]);
      if (path === "/api/v1/workflows") return response([workflow]);
      return defaultAuthedResponse(url);
    });
    render(<App />);
    await screen.findByRole("button", { name: "Sign out" });
    fireEvent.click(screen.getByRole("button", { name: "Leads" }));

    expect(await screen.findByText("Mira Patel")).toBeInTheDocument();
    expect(screen.getByText("+10000000001")).toBeInTheDocument();
    expect(screen.getByText("Source").parentElement).toHaveTextContent("website");
    expect(screen.getByText("Service").parentElement).toHaveTextContent("Consultation");
    expect(screen.getByText("Event status: completed")).toBeInTheDocument();
    expect(screen.getByText("Lead follow-up")).toBeInTheDocument();
    expect(screen.getByText("Call completed — Simulated")).toBeInTheDocument();
    expect(screen.getByText(/No real customer interaction occurred/)).toBeInTheDocument();
  });

  it("shows a failed call and its reason on the lead card", async () => {
    installFetch((url) => {
      const path = new URL(url).pathname;
      if (path === "/api/v1/events") return response([callEvent]);
      if (path === "/api/v1/calls") {
        return response([{
          ...callRecord,
          status: "FAILED",
          failure_reason: "Provider invocation failed.",
        }]);
      }
      if (path === "/api/v1/workflows") return response([workflow]);
      return defaultAuthedResponse(url);
    });
    render(<App />);
    await screen.findByRole("button", { name: "Sign out" });
    fireEvent.click(screen.getByRole("button", { name: "Leads" }));

    expect(await screen.findByText("Call failed")).toBeInTheDocument();
    expect(screen.getByText("Failure reason: Provider invocation failed.")).toBeInTheDocument();
    expect(screen.getByText("Event status: completed")).toBeInTheDocument();
  });

  it("explains when no workflow matched and the complete call list has no call", async () => {
    installFetch((url) => {
      const path = new URL(url).pathname;
      if (path === "/api/v1/events") return response([{ ...callEvent, workflow_id: null }]);
      if (path === "/api/v1/calls") return response([]);
      if (path === "/api/v1/workflows") return response([]);
      return defaultAuthedResponse(url);
    });
    render(<App />);
    await screen.findByRole("button", { name: "Sign out" });
    fireEvent.click(screen.getByRole("button", { name: "Leads" }));

    expect(await screen.findByText("No matching workflow — No call initiated")).toBeInTheDocument();
  });

  it("does not infer no call when the 100-call list may be truncated", async () => {
    const recentCalls = Array.from({ length: 100 }, (_, index) => ({
      ...callRecord,
      id: `recent-call-${index}`,
      event_id: `other-event-${index}`,
    }));
    installFetch((url) => {
      const path = new URL(url).pathname;
      if (path === "/api/v1/events") return response([{ ...callEvent, workflow_id: null }]);
      if (path === "/api/v1/calls") return response(recentCalls);
      if (path === "/api/v1/workflows") return response([]);
      return defaultAuthedResponse(url);
    });
    render(<App />);
    await screen.findByRole("button", { name: "Sign out" });
    fireEvent.click(screen.getByRole("button", { name: "Leads" }));

    expect(await screen.findByText("Call status unavailable")).toBeInTheDocument();
    expect(screen.queryByText("No matching workflow — No call initiated")).not.toBeInTheDocument();
  });

  it("uses a neutral call-details message when a workflow matched but no linked call is available", async () => {
    installFetch((url) => {
      const path = new URL(url).pathname;
      if (path === "/api/v1/events") return response([callEvent]);
      if (path === "/api/v1/calls") return response([]);
      if (path === "/api/v1/workflows") return response([workflow]);
      return defaultAuthedResponse(url);
    });
    render(<App />);
    await screen.findByRole("button", { name: "Sign out" });
    fireEvent.click(screen.getByRole("button", { name: "Leads" }));

    expect(await screen.findByText("Lead follow-up")).toBeInTheDocument();
    expect(screen.getByText("Workflow matched — Call details unavailable")).toBeInTheDocument();
  });

  it("shows an in-progress call without changing the event status", async () => {
    installFetch((url) => {
      const path = new URL(url).pathname;
      if (path === "/api/v1/events") return response([callEvent]);
      if (path === "/api/v1/calls") {
        return response([{ ...callRecord, status: "IN_PROGRESS", outcome: null, summary: null }]);
      }
      if (path === "/api/v1/workflows") return response([workflow]);
      return defaultAuthedResponse(url);
    });
    render(<App />);
    await screen.findByRole("button", { name: "Sign out" });
    fireEvent.click(screen.getByRole("button", { name: "Leads" }));

    expect(await screen.findByText("Call in progress")).toBeInTheDocument();
    expect(screen.getByText("Event status: completed")).toBeInTheDocument();
  });

  it("does not infer a no-match outcome when event or workflow linkage is missing", async () => {
    const { id, event_type, source, customer_payload, payload, status, created_at } = callEvent;
    const eventWithoutWorkflowField = {
      id,
      event_type,
      source,
      customer_payload,
      payload,
      status,
      created_at,
    };
    installFetch((url) => {
      const path = new URL(url).pathname;
      if (path === "/api/v1/events") return response([eventWithoutWorkflowField]);
      if (path === "/api/v1/calls") return response([{ ...callRecord, event_id: "unlinked-event" }]);
      if (path === "/api/v1/workflows") return response([]);
      return defaultAuthedResponse(url);
    });
    render(<App />);
    await screen.findByRole("button", { name: "Sign out" });
    fireEvent.click(screen.getByRole("button", { name: "Leads" }));

    expect(await screen.findByText("Workflow details unavailable")).toBeInTheDocument();
    expect(screen.getByText("Call status unavailable")).toBeInTheDocument();
    expect(screen.queryByText("No matching workflow — No call initiated")).not.toBeInTheDocument();
  });

  it("keeps leads loading until the event request completes", async () => {
    let eventRequestCount = 0;
    let resolveEvents: ((value: Response) => void) | undefined;
    installFetch((url) => {
      const path = new URL(url).pathname;
      if (path === "/api/v1/events") {
        eventRequestCount += 1;
        if (eventRequestCount === 1) return response([]);
        return new Promise<Response>((resolve) => {
          resolveEvents = resolve;
        });
      }
      return defaultAuthedResponse(url);
    });
    render(<App />);
    await screen.findByRole("button", { name: "Sign out" });
    await waitFor(() => expect(eventRequestCount).toBe(1));
    fireEvent.click(screen.getByRole("button", { name: "Leads" }));

    expect(await screen.findByText("Loading leads...")).toBeInTheDocument();
    expect(resolveEvents).toBeDefined();
    resolveEvents?.(response([]));
    expect(await screen.findByText("No leads yet.")).toBeInTheDocument();
  });

  it("shows an error when the lead event endpoint fails", async () => {
    let eventRequestCount = 0;
    installFetch((url) => {
      const path = new URL(url).pathname;
      if (path === "/api/v1/events") {
        eventRequestCount += 1;
        return eventRequestCount === 1
          ? response([])
          : response({ detail: "Unavailable" }, 503);
      }
      return defaultAuthedResponse(url);
    });
    render(<App />);
    await screen.findByRole("button", { name: "Sign out" });
    await waitFor(() => expect(eventRequestCount).toBe(1));
    fireEvent.click(screen.getByRole("button", { name: "Leads" }));

    expect(await screen.findByText("Unable to load leads.")).toBeInTheDocument();
  });
});
