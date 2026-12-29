// Backend API ve SSE sözleşmeleri için TypeScript veri tipleri.

export type ThemeMode = "dark" | "light";
export type TabId = "events" | "tickets" | "gate" | "operations";
export type LockTTLOption = 15 | 120;
export type SeatCategory = "VIP" | "STANDARD" | "BALCONY";
export type SeatStatus = "AVAILABLE" | "LOCKED" | "SOLD";
export type CheckoutScenario =
  | "SUCCESS"
  | "INSUFFICIENT_FUNDS"
  | "TIMEOUT"
  | "USER_CANCELLED";
export type OrderStatus = "PAID" | "FAILED" | "CANCELLED";
export type TicketStatus = "VALID" | "CHECKED_IN" | "CANCELLED";
export type GateVerifyResult =
  | "VALID"
  | "ALREADY_USED"
  | "INVALID_SIGNATURE"
  | "CANCELLED";

export interface HealthResponse {
  status: string;
  service: string;
  db_mode: string;
  events_count: number;
  lock_ttl_seconds: number;
}

export interface SettingsResponse {
  lock_ttl_seconds: number;
  max_seats_per_lock: number;
}

export interface UpdateLockTTLRequest {
  lock_ttl_seconds: LockTTLOption;
}

export interface DemoResetResponse {
  status: string;
  events_count: number;
  seats_count: number;
  lock_ttl_seconds: number;
}

export interface SeatResponse {
  id: number;
  event_id: number;
  row_label: string;
  seat_number: number;
  seat_code: string;
  category: SeatCategory | string;
  price: number;
  status: SeatStatus | string;
  lock_token: string | null;
  lock_expires_at: string | null;
}

export interface EventCreateRequest {
  title: string;
  category: string;
  venue: string;
  event_date: string;
  rows_count: number;
  cols_count: number;
  vip_price: number;
  standard_price: number;
  balcony_price: number;
}

export interface EventSummaryResponse {
  id: number;
  title: string;
  category: string;
  venue: string;
  event_date: string;
  rows_count: number;
  cols_count: number;
  vip_price: number;
  standard_price: number;
  balcony_price: number;
  created_at: string;
  total_seats: number;
  available_seats: number;
  locked_seats: number;
  sold_seats: number;
  checked_in_count: number;
  revenue_tl: number;
}

export interface EventDetailResponse extends EventSummaryResponse {
  seats: SeatResponse[];
}

export interface EventDeleteResponse {
  deleted: boolean;
  event_id: number;
}

export interface LockRequest {
  event_id: number;
  seat_ids: number[];
  lock_token?: string | null;
}

export interface LockResponse {
  lock_token: string;
  event_id: number;
  expires_at: string;
  ttl_seconds: number;
  server_time: string;
  seats: SeatResponse[];
}

export interface LockReleaseResponse {
  lock_token: string;
  released_count: number;
  released_seat_codes: string[];
}

export interface CheckoutRequest {
  event_id: number;
  lock_token: string;
  buyer_name: string;
  buyer_email: string;
  scenario: CheckoutScenario;
}

export interface TicketResponse {
  id: number;
  ticket_code: string;
  order_id: number;
  event_id: number;
  event_title: string;
  event_category: string;
  venue: string;
  event_date: string;
  seat_id: number;
  seat_code: string;
  row_label: string;
  seat_number: number;
  category: SeatCategory | string;
  price: number;
  buyer_name: string;
  buyer_email: string;
  qr_payload: string;
  qr_svg?: string | null;
  qr_svg_url: string;
  status: TicketStatus | string;
  checked_in_at: string | null;
  cancelled_at: string | null;
  created_at: string;
}

export interface CheckoutResponse {
  order_id: number;
  idempotency_key: string;
  event_id: number;
  scenario: CheckoutScenario | string;
  status: OrderStatus | string;
  message: string;
  total_amount: number;
  seat_codes: string[];
  released_seat_codes: string[];
  tickets: TicketResponse[];
  created_at: string;
}

export interface GateVerifyRequest {
  qr_payload: string;
}

export interface GateVerifyResponse {
  result: GateVerifyResult;
  valid: boolean;
  detail: string;
  scanned_at: string;
  ticket_code: string | null;
  event_id: number | null;
  event_title: string | null;
  venue: string | null;
  seat_code: string | null;
  category: string | null;
  buyer_name: string | null;
  buyer_email: string | null;
  checked_in_at: string | null;
  previous_checked_in_at: string | null;
  cancelled_at: string | null;
}

export interface GateAuditLogResponse {
  id: number;
  ticket_code: string | null;
  event_id: number | null;
  event_title: string | null;
  seat_code: string | null;
  result: GateVerifyResult | string;
  detail: string;
  scanned_payload: string;
  scanned_at: string;
}

export interface StateTransitionResponse {
  id: number;
  event_id: number | null;
  event_title: string;
  seat_code: string | null;
  ticket_code: string | null;
  from_state: string;
  to_state: string;
  actor: string;
  detail: string;
  created_at: string;
}

export interface EventMetricsResponse {
  event_id: number;
  title: string;
  category: string;
  venue: string;
  event_date: string;
  total_seats: number;
  available_seats: number;
  locked_seats: number;
  sold_seats: number;
  checked_in_count: number;
  cancelled_tickets_count: number;
  revenue_tl: number;
  occupancy_rate: number;
  checkin_rate: number;
}

export interface OperationsMetricsResponse {
  total_events: number;
  total_seats: number;
  available_seats: number;
  locked_seats: number;
  sold_seats: number;
  checked_in_count: number;
  cancelled_tickets_count: number;
  total_revenue_tl: number;
  occupancy_rate: number;
  checkin_rate: number;
  gate_scans_total: number;
  gate_valid_count: number;
  gate_rejected_count: number;
  events: EventMetricsResponse[];
}

export type StreamEventType =
  | "connected"
  | "seats_updated"
  | "tickets_updated"
  | "gate_scanned"
  | "event_created"
  | "event_deleted"
  | "settings_updated"
  | "demo_reset";

export interface StreamEvent {
  type: StreamEventType;
  timestamp?: string;
  event_id?: number;
  action?: string;
  seat_codes?: string[];
  ticket_code?: string;
  ticket_codes?: string[];
  lock_ttl_seconds?: number;
  expired_count?: number;
  result?: string;
  status?: string;
  title?: string;
  events_count?: number;
}

export type StreamStatus = "connecting" | "connected" | "disconnected";
