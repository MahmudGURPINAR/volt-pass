// Backend REST istekleri, yapısal hata çözümleme ve canlı SSE akış istemcisi.

import type {
  CheckoutRequest,
  CheckoutResponse,
  DemoResetResponse,
  EventCreateRequest,
  EventDeleteResponse,
  EventDetailResponse,
  EventSummaryResponse,
  GateAuditLogResponse,
  GateVerifyRequest,
  GateVerifyResponse,
  GateVerifyResult,
  HealthResponse,
  LockReleaseResponse,
  LockRequest,
  LockResponse,
  LockTTLOption,
  OperationsMetricsResponse,
  SettingsResponse,
  StateTransitionResponse,
  StreamEvent,
  StreamEventType,
  StreamStatus,
  TicketResponse,
  TicketStatus,
} from "./types";

function resolveApiBase(): string {
  const configured = import.meta.env.VITE_API_BASE;
  if (typeof configured === "string") {
    return configured.trim().replace(/\/+$/, "");
  }
  return import.meta.env.DEV ? "http://127.0.0.1:8020" : "";
}

export const API_BASE = resolveApiBase();

export function resolveApiUrl(path: string): string {
  if (/^https?:\/\//i.test(path)) {
    return path;
  }
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  return `${API_BASE}${normalizedPath}`;
}

const ISO_EVENT_DATE_RE =
  /^(\d{4})-(\d{2})-(\d{2})(?:[T\s](\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?(Z|[+-]\d{2}:\d{2})?)?$/;

export function formatEventDate(raw: string): string {
  const trimmed = raw.trim();
  const match = ISO_EVENT_DATE_RE.exec(trimmed);
  if (!match) {
    return raw;
  }
  const [, year, month, day, hour, minute, , tz] = match;
  if (tz) {
    const parsed = new Date(trimmed);
    if (!Number.isNaN(parsed.getTime())) {
      return new Intl.DateTimeFormat("tr-TR", {
        day: "2-digit",
        month: "2-digit",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      }).format(parsed);
    }
  }
  if (hour !== undefined && minute !== undefined) {
    return `${day}.${month}.${year} ${hour}:${minute}`;
  }
  return `${day}.${month}.${year}`;
}

const STREAM_EVENT_TYPES: readonly StreamEventType[] = [
  "connected",
  "seats_updated",
  "tickets_updated",
  "gate_scanned",
  "event_created",
  "event_deleted",
  "settings_updated",
  "demo_reset",
];

export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;
  readonly conflictingSeatCodes: string[];

  constructor(status: number, detail: string, conflictingSeatCodes: string[] = []) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
    this.conflictingSeatCodes = conflictingSeatCodes;
  }
}

function extractErrorDetails(payload: unknown, fallbackMessage: string): {
  detail: string;
  conflictingSeatCodes: string[];
} {
  if (!payload || typeof payload !== "object") {
    return { detail: fallbackMessage, conflictingSeatCodes: [] };
  }

  const record = payload as Record<string, unknown>;
  const conflictingSeatCodes = Array.isArray(record.conflicting_seat_codes)
    ? record.conflicting_seat_codes.filter((item): item is string => typeof item === "string")
    : [];

  if (typeof record.detail === "string" && record.detail.trim().length > 0) {
    return { detail: record.detail.trim(), conflictingSeatCodes };
  }

  if (Array.isArray(record.detail) && record.detail.length > 0) {
    const messages = record.detail
      .map((entry) => {
        if (entry && typeof entry === "object" && "msg" in entry) {
          const msg = (entry as { msg?: unknown }).msg;
          if (typeof msg === "string") {
            return msg.replace(/^Value error,\s*/i, "");
          }
        }
        return null;
      })
      .filter((msg): msg is string => Boolean(msg));
    if (messages.length > 0) {
      return { detail: messages.join(" "), conflictingSeatCodes };
    }
  }

  return { detail: fallbackMessage, conflictingSeatCodes };
}

async function apiRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body !== undefined && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, { ...init, headers });
  } catch {
    throw new ApiError(0, "Sunucuya bağlanılamadı. Backend servisinin çalıştığından emin olun.");
  }

  const contentType = response.headers.get("content-type") ?? "";
  const isJson = contentType.includes("application/json");
  const parsedBody: unknown = isJson ? await response.json().catch(() => null) : null;

  if (!response.ok) {
    const fallback = `İstek başarısız oldu (HTTP ${response.status}).`;
    const { detail, conflictingSeatCodes } = extractErrorDetails(parsedBody, fallback);
    throw new ApiError(response.status, detail, conflictingSeatCodes);
  }

  return parsedBody as T;
}

export function getHealth(): Promise<HealthResponse> {
  return apiRequest<HealthResponse>("/api/health");
}

export function getSettings(): Promise<SettingsResponse> {
  return apiRequest<SettingsResponse>("/api/settings");
}

export function updateLockTTL(lockTtlSeconds: LockTTLOption): Promise<SettingsResponse> {
  return apiRequest<SettingsResponse>("/api/settings/lock-ttl", {
    method: "PATCH",
    body: JSON.stringify({ lock_ttl_seconds: lockTtlSeconds }),
  });
}

export function resetDemo(): Promise<DemoResetResponse> {
  return apiRequest<DemoResetResponse>("/api/demo/reset", {
    method: "POST",
  });
}

export function listEvents(): Promise<EventSummaryResponse[]> {
  return apiRequest<EventSummaryResponse[]>("/api/events");
}

export function getEventDetail(eventId: number): Promise<EventDetailResponse> {
  return apiRequest<EventDetailResponse>(`/api/events/${eventId}`);
}

export function createEvent(payload: EventCreateRequest): Promise<EventDetailResponse> {
  return apiRequest<EventDetailResponse>("/api/events", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function deleteEvent(eventId: number): Promise<EventDeleteResponse> {
  return apiRequest<EventDeleteResponse>(`/api/events/${eventId}`, {
    method: "DELETE",
  });
}

export function lockSeats(payload: LockRequest): Promise<LockResponse> {
  return apiRequest<LockResponse>("/api/locks", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function releaseLock(lockToken: string, seatId?: number): Promise<LockReleaseResponse> {
  const query = seatId !== undefined ? `?seat_id=${encodeURIComponent(String(seatId))}` : "";
  return apiRequest<LockReleaseResponse>(`/api/locks/${encodeURIComponent(lockToken)}${query}`, {
    method: "DELETE",
  });
}

export interface LockProbeResult {
  requestIndex: number;
  status: number;
  durationMs: number;
  lockToken: string | null;
  detail: string;
}

export async function runSingleLockProbe(
  eventId: number,
  seatId: number,
  requestIndex: number,
): Promise<LockProbeResult> {
  const startedAt = performance.now();
  try {
    const response = await fetch(`${API_BASE}/api/locks`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ event_id: eventId, seat_ids: [seatId] }),
    });
    const durationMs = Math.max(0, Math.round(performance.now() - startedAt));
    const parsed: unknown = await response.json().catch(() => null);

    if (response.status === 201 && parsed && typeof parsed === "object") {
      const record = parsed as Record<string, unknown>;
      const token = typeof record.lock_token === "string" ? record.lock_token : null;
      return {
        requestIndex,
        status: response.status,
        durationMs,
        lockToken: token,
        detail: "Kilit kazanıldı",
      };
    }

    const fallback = `HTTP ${response.status}`;
    const { detail, conflictingSeatCodes } = extractErrorDetails(parsed, fallback);
    const suffix =
      conflictingSeatCodes.length > 0 ? ` (${conflictingSeatCodes.join(", ")})` : "";
    return {
      requestIndex,
      status: response.status,
      durationMs,
      lockToken: null,
      detail: `${detail}${suffix}`,
    };
  } catch {
    const durationMs = Math.max(0, Math.round(performance.now() - startedAt));
    return {
      requestIndex,
      status: 0,
      durationMs,
      lockToken: null,
      detail: "Sunucuya bağlanılamadı",
    };
  }
}

export function checkoutOrder(
  payload: CheckoutRequest,
  idempotencyKey: string,
): Promise<CheckoutResponse> {
  return apiRequest<CheckoutResponse>("/api/checkout", {
    method: "POST",
    headers: {
      "Idempotency-Key": idempotencyKey,
    },
    body: JSON.stringify(payload),
  });
}

export function listTickets(params?: {
  eventId?: number;
  status?: TicketStatus;
  limit?: number;
  offset?: number;
  includeQrSvg?: boolean;
}): Promise<TicketResponse[]> {
  const search = new URLSearchParams();
  if (params?.eventId !== undefined) {
    search.set("event_id", String(params.eventId));
  }
  if (params?.status !== undefined) {
    search.set("status", params.status);
  }
  if (params?.limit !== undefined) {
    search.set("limit", String(params.limit));
  }
  if (params?.offset !== undefined) {
    search.set("offset", String(params.offset));
  }
  if (params?.includeQrSvg !== undefined) {
    search.set("include_qr_svg", String(params.includeQrSvg));
  }
  const suffix = search.toString() ? `?${search.toString()}` : "";
  return apiRequest<TicketResponse[]>(`/api/tickets${suffix}`);
}

export function getTicketQrSvgUrl(ticketCode: string): string {
  return resolveApiUrl(`/api/tickets/${encodeURIComponent(ticketCode)}/qr.svg`);
}

export function cancelTicket(ticketCode: string): Promise<TicketResponse> {
  return apiRequest<TicketResponse>(`/api/tickets/${encodeURIComponent(ticketCode)}/cancel`, {
    method: "POST",
  });
}

export function verifyGateQr(payload: GateVerifyRequest): Promise<GateVerifyResponse> {
  return apiRequest<GateVerifyResponse>("/api/gate/verify", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function listGateLogs(params?: {
  limit?: number;
  eventId?: number;
  result?: GateVerifyResult;
}): Promise<GateAuditLogResponse[]> {
  const search = new URLSearchParams();
  if (params?.limit !== undefined) {
    search.set("limit", String(params.limit));
  }
  if (params?.eventId !== undefined) {
    search.set("event_id", String(params.eventId));
  }
  if (params?.result !== undefined) {
    search.set("result", params.result);
  }
  const suffix = search.toString() ? `?${search.toString()}` : "";
  return apiRequest<GateAuditLogResponse[]>(`/api/gate/logs${suffix}`);
}

export function getOperationsMetrics(eventId?: number): Promise<OperationsMetricsResponse> {
  const suffix = eventId !== undefined ? `?event_id=${encodeURIComponent(String(eventId))}` : "";
  return apiRequest<OperationsMetricsResponse>(`/api/operations/metrics${suffix}`);
}

export function listStateTransitions(params?: {
  limit?: number;
  eventId?: number;
}): Promise<StateTransitionResponse[]> {
  const search = new URLSearchParams();
  if (params?.limit !== undefined) {
    search.set("limit", String(params.limit));
  }
  if (params?.eventId !== undefined) {
    search.set("event_id", String(params.eventId));
  }
  const suffix = search.toString() ? `?${search.toString()}` : "";
  return apiRequest<StateTransitionResponse[]>(`/api/operations/transitions${suffix}`);
}

export function subscribeEventStream(
  onEvent: (event: StreamEvent) => void,
  onStatus: (status: StreamStatus) => void,
): () => void {
  onStatus("connecting");
  const source = new EventSource(`${API_BASE}/api/stream`);

  const handleOpen = () => {
    onStatus("connected");
  };

  const handleError = () => {
    onStatus(source.readyState === EventSource.CLOSED ? "disconnected" : "connecting");
  };

  source.addEventListener("open", handleOpen);
  source.addEventListener("error", handleError);

  const listeners = new Map<StreamEventType, EventListener>();
  for (const eventType of STREAM_EVENT_TYPES) {
    const listener: EventListener = (rawEvent) => {
      const messageEvent = rawEvent as MessageEvent<string>;
      let parsed: Record<string, unknown> = {};
      if (typeof messageEvent.data === "string" && messageEvent.data.length > 0) {
        try {
          const candidate: unknown = JSON.parse(messageEvent.data);
          if (candidate && typeof candidate === "object") {
            parsed = candidate as Record<string, unknown>;
          }
        } catch {
          parsed = {};
        }
      }
      if (eventType === "connected") {
        onStatus("connected");
      }
      onEvent({
        ...(parsed as Partial<StreamEvent>),
        type: eventType,
      });
    };
    listeners.set(eventType, listener);
    source.addEventListener(eventType, listener);
  }

  return () => {
    source.removeEventListener("open", handleOpen);
    source.removeEventListener("error", handleError);
    for (const [eventType, listener] of listeners.entries()) {
      source.removeEventListener(eventType, listener);
    }
    source.close();
    onStatus("disconnected");
  };
}
