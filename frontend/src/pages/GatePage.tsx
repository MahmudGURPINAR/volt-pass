// Kapı kontrol QR doğrulama terminali, masaüstü test araçları ve canlı denetim günlüğü.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { FormEvent } from "react";
import {
  CheckCircle2,
  ScanLine,
  ShieldAlert,
  ShieldX,
  TicketCheck,
  XCircle,
} from "lucide-react";

import { ApiError, listGateLogs, listTickets, verifyGateQr } from "../api";
import { WebcamQrScanner } from "../components/WebcamQrScanner";
import type {
  GateAuditLogResponse,
  GateVerifyResponse,
  GateVerifyResult,
  StreamEvent,
  TicketResponse,
} from "../types";

interface GatePageProps {
  lastStreamEvent: StreamEvent | null;
  streamVersion: number;
  pendingPayload: string | null;
  onConsumePendingPayload: () => void;
}

type LogFilter = "ALL" | GateVerifyResult;

const LOG_FILTERS: ReadonlyArray<{ value: LogFilter; label: string }> = [
  { value: "ALL", label: "Tümü" },
  { value: "VALID", label: "Geçerli" },
  { value: "ALREADY_USED", label: "Mükerrer" },
  { value: "INVALID_SIGNATURE", label: "Geçersiz İmza" },
  { value: "CANCELLED", label: "İptal" },
];

const TICKET_STATUS_LABELS: Record<string, string> = {
  VALID: "Geçerli",
  CHECKED_IN: "Giriş Yapıldı",
  CANCELLED: "İptal",
};

const RESULT_META: Record<
  GateVerifyResult,
  { heading: string; shortLabel: string; color: string; bg: string }
> = {
  VALID: {
    heading: "GİRİŞ ONAYLANDI",
    shortLabel: "Geçerli",
    color: "#22C55E",
    bg: "var(--status-valid-bg)",
  },
  ALREADY_USED: {
    heading: "MÜKERRER GİRİŞ REDDEDİLDİ",
    shortLabel: "Mükerrer",
    color: "#EF4444",
    bg: "var(--status-error-bg)",
  },
  INVALID_SIGNATURE: {
    heading: "GEÇERSİZ / KURCALANMIŞ İMZA",
    shortLabel: "Geçersiz İmza",
    color: "#EF4444",
    bg: "var(--status-error-bg)",
  },
  CANCELLED: {
    heading: "İPTAL / İADE EDİLMİŞ BİLET",
    shortLabel: "İptal",
    color: "#EF4444",
    bg: "var(--status-error-bg)",
  },
};

const FALLBACK_TAMPERED_PAYLOAD =
  "VP1|QR-9999-TR|1|A1|00000000000000000000000000000000";

function buildTamperedPayload(tickets: TicketResponse[]): string {
  if (tickets.length === 0) {
    return FALLBACK_TAMPERED_PAYLOAD;
  }
  const parts = tickets[0].qr_payload.split("|");
  if (parts.length !== 5 || parts[4].length < 2) {
    return FALLBACK_TAMPERED_PAYLOAD;
  }
  const sig = parts[4];
  const flippedSuffix = sig
    .slice(-2)
    .split("")
    .map((ch) => (ch.toLowerCase() === "a" ? "b" : "a"))
    .join("");
  return `${parts[0]}|${parts[1]}|${parts[2]}|${parts[3]}|${sig.slice(0, -2)}${flippedSuffix}`;
}

const EMBEDDED_UTC_ISO_RE =
  /\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})/g;

function formatDateTime(iso: string | null): string {
  if (!iso) {
    return "—";
  }
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return iso;
  }
  return new Intl.DateTimeFormat("tr-TR", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  }).format(date);
}

// [IS-MANTIGI] Denetim metinlerindeki gömülü UTC zaman damgaları yerel saate çevrilir
function formatAuditDetail(detail: string): string {
  return detail.replace(EMBEDDED_UTC_ISO_RE, (match) => formatDateTime(match));
}

export function GatePage({
  lastStreamEvent,
  streamVersion,
  pendingPayload,
  onConsumePendingPayload,
}: GatePageProps) {
  const [tickets, setTickets] = useState<TicketResponse[]>([]);
  const [selectedTicketCode, setSelectedTicketCode] = useState<string>("");
  const [manualPayload, setManualPayload] = useState<string>("");
  const [verifying, setVerifying] = useState<boolean>(false);
  const [verifyError, setVerifyError] = useState<string | null>(null);
  const [lastOutcome, setLastOutcome] = useState<GateVerifyResponse | null>(null);

  const [logs, setLogs] = useState<GateAuditLogResponse[]>([]);
  const [logFilter, setLogFilter] = useState<LogFilter>("ALL");
  const [loadingLogs, setLoadingLogs] = useState<boolean>(true);

  const consumedPendingRef = useRef<string | null>(null);

  const loadTicketsAndLogs = useCallback(async (silent = false) => {
    if (!silent) {
      setLoadingLogs(true);
    }
    try {
      const [ticketList, auditLogs] = await Promise.all([
        listTickets(),
        listGateLogs({ limit: 100 }),
      ]);
      setTickets(ticketList);
      setLogs(auditLogs);
      setSelectedTicketCode((current) => {
        if (current && ticketList.some((item) => item.ticket_code === current)) {
          return current;
        }
        return ticketList.length > 0 ? ticketList[0].ticket_code : "";
      });
    } catch (err) {
      if (err instanceof ApiError) {
        setVerifyError(err.detail);
      }
    } finally {
      if (!silent) {
        setLoadingLogs(false);
      }
    }
  }, []);

  useEffect(() => {
    void loadTicketsAndLogs(false);
  }, [loadTicketsAndLogs]);

  // [IS-MANTIGI] Kapı tarama ve bilet olaylarında günlüğü anlık tazeler
  useEffect(() => {
    if (!lastStreamEvent || streamVersion === 0) {
      return;
    }
    if (lastStreamEvent.type === "demo_reset") {
      setLastOutcome(null);
      setManualPayload("");
      setVerifyError(null);
      void loadTicketsAndLogs(true);
      return;
    }
    if (
      lastStreamEvent.type === "gate_scanned" ||
      lastStreamEvent.type === "tickets_updated" ||
      lastStreamEvent.type === "event_deleted"
    ) {
      void loadTicketsAndLogs(true);
    }
  }, [lastStreamEvent, streamVersion, loadTicketsAndLogs]);

  // [IS-MANTIGI] QR verisi kapı doğrulama ucuna gönderilir ve günlük güncellenir
  const executeVerification = useCallback(
    async (rawPayload: string) => {
      const cleaned = rawPayload.trim();
      if (!cleaned) {
        setVerifyError("Doğrulama için bir QR metni girilmelidir.");
        return;
      }

      setVerifying(true);
      setVerifyError(null);
      setManualPayload(cleaned);
      try {
        const outcome = await verifyGateQr({ qr_payload: cleaned });
        setLastOutcome(outcome);
        await loadTicketsAndLogs(true);
      } catch (err) {
        if (err instanceof ApiError) {
          setVerifyError(err.detail);
        } else {
          setVerifyError("Kapı doğrulaması sırasında beklenmeyen bir hata oluştu.");
        }
      } finally {
        setVerifying(false);
      }
    },
    [loadTicketsAndLogs],
  );

  // [IS-MANTIGI] Biletlerim ekranından gelen QR tek seferde doğrulanır
  useEffect(() => {
    if (!pendingPayload) {
      consumedPendingRef.current = null;
      return;
    }
    if (consumedPendingRef.current === pendingPayload) {
      return;
    }
    consumedPendingRef.current = pendingPayload;
    onConsumePendingPayload();
    void executeVerification(pendingPayload);
  }, [pendingPayload, onConsumePendingPayload, executeVerification]);

  function handleSelectedTicketVerify() {
    const target = tickets.find((item) => item.ticket_code === selectedTicketCode);
    if (!target) {
      return;
    }
    void executeVerification(target.qr_payload);
  }

  function handleManualSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void executeVerification(manualPayload);
  }

  function handleTamperedTest() {
    const forgedPayload = buildTamperedPayload(tickets);
    void executeVerification(forgedPayload);
  }

  const filteredLogs = useMemo(() => {
    if (logFilter === "ALL") {
      return logs;
    }
    return logs.filter((entry) => entry.result === logFilter);
  }, [logs, logFilter]);

  const outcomeStyle = lastOutcome ? RESULT_META[lastOutcome.result] : null;

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-1 items-start gap-5 lg:grid-cols-2">
        {/* [ARAYUZ] Sol sütun: pasif kamera tarayıcı ve masaüstü test araçları */}
        <div className="space-y-5">
          <WebcamQrScanner
            onDetected={(payload) => void executeVerification(payload)}
            busy={verifying}
          />

          <section className="vp-card space-y-4 p-4 md:p-5" aria-label="Masaüstü hızlı doğrulama">
            <div className="border-b pb-3" style={{ borderColor: "var(--border-subtle)" }}>
              <h2 className="font-display text-lg font-bold leading-none">
                Masaüstü Hızlı Doğrulama
              </h2>
              <p className="mt-1 text-xs" style={{ color: "var(--text-secondary)" }}>
                Kayıtlı bilet seçerek, imzalı QR metni yapıştırarak veya kurcalanmış imza ile kapı geçişini test edin.
              </p>
            </div>

            {/* 1. Kayıtlı Biletten Seç */}
            <div className="space-y-1.5">
              <label
                htmlFor="gate-ticket-select"
                className="block text-xs font-medium"
                style={{ color: "var(--text-secondary)" }}
              >
                Kayıtlı Biletten Seç
              </label>
              <div className="flex flex-col gap-2 sm:flex-row">
                <select
                  id="gate-ticket-select"
                  value={selectedTicketCode}
                  onChange={(e) => setSelectedTicketCode(e.target.value)}
                  disabled={tickets.length === 0 || verifying}
                  className="vp-input font-mono-num min-w-0 flex-1 px-3 py-2 text-xs"
                >
                  {tickets.length === 0 ? (
                    <option value="">Henüz kayıtlı bilet yok</option>
                  ) : (
                    tickets.map((ticket) => (
                      <option key={ticket.ticket_code} value={ticket.ticket_code}>
                        {ticket.ticket_code} · {ticket.event_title} · {ticket.seat_code} ·{" "}
                        {TICKET_STATUS_LABELS[ticket.status] ?? ticket.status}
                      </option>
                    ))
                  )}
                </select>
                <button
                  type="button"
                  disabled={tickets.length === 0 || !selectedTicketCode || verifying}
                  onClick={handleSelectedTicketVerify}
                  className="vp-btn-secondary inline-flex shrink-0 items-center justify-center gap-1.5 px-3.5 py-2 text-xs font-medium"
                >
                  <TicketCheck className="h-3.5 w-3.5" aria-hidden="true" />
                  Seçili Bileti Doğrula
                </button>
              </div>
            </div>

            {/* 2. QR Metni Yapıştır */}
            <form onSubmit={handleManualSubmit} className="space-y-2">
              <label
                htmlFor="gate-manual-payload"
                className="block text-xs font-medium"
                style={{ color: "var(--text-secondary)" }}
              >
                QR Metni Yapıştır
              </label>
              <textarea
                id="gate-manual-payload"
                rows={2}
                value={manualPayload}
                onChange={(e) => setManualPayload(e.target.value)}
                placeholder="VP1|QR-1042-TR|1|A1|..."
                className="vp-input font-mono-num w-full resize-none px-3 py-2 text-xs"
              />
              <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5">
                <button
                  type="button"
                  disabled={verifying}
                  onClick={handleTamperedTest}
                  className="vp-btn-secondary inline-flex items-center gap-1.5 px-3 py-2 text-xs font-medium"
                >
                  <ShieldAlert className="h-3.5 w-3.5" aria-hidden="true" />
                  Sahte İmzalı QR Dene
                </button>

                <button
                  type="submit"
                  disabled={verifying || manualPayload.trim().length === 0}
                  className="vp-btn-accent inline-flex items-center gap-1.5 px-4 py-2 text-xs"
                >
                  <ScanLine className="h-3.5 w-3.5" aria-hidden="true" />
                  {verifying ? "Doğrulanıyor..." : "Doğrula"}
                </button>
              </div>
            </form>

            {verifyError && (
              <div
                className="rounded-[6px] border px-3 py-2 text-xs font-medium"
                style={{
                  backgroundColor: "var(--status-error-bg)",
                  borderColor: "var(--status-error)",
                  color: "var(--status-error)",
                }}
                role="alert"
              >
                {verifyError}
              </div>
            )}
          </section>
        </div>

        {/* [ARAYUZ] Sağ sütun: dört durumlu kapı doğrulama sonuç kartı */}
        <section
          className="vp-card overflow-hidden"
          style={
            outcomeStyle
              ? { borderColor: outcomeStyle.color }
              : undefined
          }
          aria-label="Kapı doğrulama sonucu"
          aria-live="polite"
        >
          {!lastOutcome || !outcomeStyle ? (
            <div className="flex min-h-[296px] flex-col items-center justify-center gap-2.5 p-8 text-center">
              <span
                className="flex h-11 w-11 items-center justify-center rounded-[8px] border"
                style={{
                  backgroundColor: "var(--bg-elevated)",
                  borderColor: "var(--border-strong)",
                  color: "var(--text-secondary)",
                }}
              >
                <ScanLine className="h-5 w-5" aria-hidden="true" />
              </span>
              <h2 className="font-display text-2xl font-bold">Tarama bekleniyor</h2>
              <p className="max-w-sm text-xs" style={{ color: "var(--text-secondary)" }}>
                Biletlerim ekranından bilet gönderebilir, kamerayla okutabilir veya sol paneldeki hızlı test araçlarıyla doğrulama yapabilirsiniz.
              </p>
            </div>
          ) : (
            <div className="p-5">
              <div
                className="flex items-start gap-3 border-b pb-4"
                style={{ borderColor: "var(--border-subtle)" }}
              >
                <span
                  className="flex h-10 w-10 shrink-0 items-center justify-center rounded-[6px] border"
                  style={{
                    backgroundColor: outcomeStyle.bg,
                    borderColor: outcomeStyle.color,
                    color: outcomeStyle.color,
                  }}
                >
                  {lastOutcome.result === "VALID" ? (
                    <CheckCircle2 className="h-5 w-5" aria-hidden="true" />
                  ) : lastOutcome.result === "INVALID_SIGNATURE" ? (
                    <ShieldX className="h-5 w-5" aria-hidden="true" />
                  ) : (
                    <XCircle className="h-5 w-5" aria-hidden="true" />
                  )}
                </span>

                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span
                      className="font-mono-num inline-flex items-center gap-1.5 rounded-[4px] border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider"
                      style={{
                        backgroundColor: outcomeStyle.bg,
                        borderColor: outcomeStyle.color,
                        color: outcomeStyle.color,
                      }}
                    >
                      {outcomeStyle.shortLabel}
                    </span>
                    <span
                      className="font-mono-num text-[11px]"
                      style={{ color: "var(--text-muted)" }}
                    >
                      {lastOutcome.result}
                    </span>
                  </div>
                  <h2 className="font-display mt-1.5 text-2xl font-bold leading-tight">
                    {outcomeStyle.heading}
                  </h2>
                  <p className="mt-1 text-xs" style={{ color: "var(--text-secondary)" }}>
                    {formatAuditDetail(lastOutcome.detail)}
                  </p>
                </div>
              </div>

              {/* Mükerrer girişte önceki giriş zamanı öne çıkarılır */}
              {lastOutcome.result === "ALREADY_USED" && lastOutcome.previous_checked_in_at && (
                <div
                  className="mt-4 rounded-[6px] border px-3.5 py-2.5"
                  style={{
                    backgroundColor: "var(--status-error-bg)",
                    borderColor: "var(--status-error)",
                  }}
                >
                  <div
                    className="font-mono-num text-[10px] uppercase tracking-wider"
                    style={{ color: "var(--status-error)" }}
                  >
                    Önceki Giriş Zamanı
                  </div>
                  <div className="font-mono-num mt-0.5 text-sm font-semibold">
                    {formatDateTime(lastOutcome.previous_checked_in_at)}
                  </div>
                </div>
              )}

              {lastOutcome.result === "CANCELLED" && lastOutcome.cancelled_at && (
                <div
                  className="mt-4 rounded-[6px] border px-3.5 py-2.5"
                  style={{
                    backgroundColor: "var(--status-error-bg)",
                    borderColor: "var(--status-error)",
                  }}
                >
                  <div
                    className="font-mono-num text-[10px] uppercase tracking-wider"
                    style={{ color: "var(--status-error)" }}
                  >
                    İptal Zamanı
                  </div>
                  <div className="font-mono-num mt-0.5 text-sm font-semibold">
                    {formatDateTime(lastOutcome.cancelled_at)}
                  </div>
                </div>
              )}

              <dl className="mt-4 grid grid-cols-2 gap-x-4 gap-y-3 text-xs">
                <div>
                  <dt
                    className="font-mono-num text-[10px] uppercase tracking-wider"
                    style={{ color: "var(--text-muted)" }}
                  >
                    Bilet Kodu
                  </dt>
                  <dd className="font-mono-num mt-0.5 font-semibold">
                    {lastOutcome.ticket_code ?? "—"}
                  </dd>
                </div>

                <div>
                  <dt
                    className="font-mono-num text-[10px] uppercase tracking-wider"
                    style={{ color: "var(--text-muted)" }}
                  >
                    Tarama Zamanı
                  </dt>
                  <dd className="font-mono-num mt-0.5 font-medium">
                    {formatDateTime(lastOutcome.scanned_at)}
                  </dd>
                </div>

                {lastOutcome.event_title && (
                  <div className="col-span-2">
                    <dt
                      className="font-mono-num text-[10px] uppercase tracking-wider"
                      style={{ color: "var(--text-muted)" }}
                    >
                      Etkinlik / Mekan
                    </dt>
                    <dd className="mt-0.5 font-medium">
                      {lastOutcome.event_title}
                      {lastOutcome.venue ? (
                        <span style={{ color: "var(--text-secondary)" }}>
                          {" "}
                          · {lastOutcome.venue}
                        </span>
                      ) : null}
                    </dd>
                  </div>
                )}

                {lastOutcome.seat_code && (
                  <div>
                    <dt
                      className="font-mono-num text-[10px] uppercase tracking-wider"
                      style={{ color: "var(--text-muted)" }}
                    >
                      Koltuk / Kategori
                    </dt>
                    <dd className="font-mono-num mt-0.5 font-semibold">
                      {lastOutcome.seat_code}
                      {lastOutcome.category ? ` · ${lastOutcome.category}` : ""}
                    </dd>
                  </div>
                )}

                {lastOutcome.checked_in_at && (
                  <div>
                    <dt
                      className="font-mono-num text-[10px] uppercase tracking-wider"
                      style={{ color: "var(--text-muted)" }}
                    >
                      Onaylanan Giriş
                    </dt>
                    <dd className="font-mono-num mt-0.5 font-semibold">
                      {formatDateTime(lastOutcome.checked_in_at)}
                    </dd>
                  </div>
                )}

                {lastOutcome.buyer_name && (
                  <div className="col-span-2">
                    <dt
                      className="font-mono-num text-[10px] uppercase tracking-wider"
                      style={{ color: "var(--text-muted)" }}
                    >
                      Alıcı
                    </dt>
                    <dd className="mt-0.5">
                      <span className="font-medium">{lastOutcome.buyer_name}</span>
                      {lastOutcome.buyer_email ? (
                        <span className="ml-2" style={{ color: "var(--text-secondary)" }}>
                          {lastOutcome.buyer_email}
                        </span>
                      ) : null}
                    </dd>
                  </div>
                )}
              </dl>
            </div>
          )}
        </section>
      </div>

      {/* [ARAYUZ] Canlı giriş denetim günlüğü tablosu */}
      <section className="vp-card overflow-hidden" aria-label="Canlı giriş denetim günlüğü">
        <div
          className="flex flex-col gap-3 border-b px-4 py-3.5 sm:flex-row sm:items-center sm:justify-between md:px-5"
          style={{ borderColor: "var(--border-subtle)" }}
        >
          <div>
            <h2 className="font-display text-xl font-bold leading-none">
              Canlı Giriş Denetim Günlüğü
            </h2>
            <p className="mt-1 font-mono-num text-[11px]" style={{ color: "var(--text-muted)" }}>
              {filteredLogs.length} / {logs.length} kayıt
            </p>
          </div>

          <div
            className="inline-flex flex-wrap rounded-[6px] border p-0.5"
            style={{
              backgroundColor: "var(--bg-canvas)",
              borderColor: "var(--border-subtle)",
            }}
            role="group"
            aria-label="Denetim kaydı sonuç filtresi"
          >
            {LOG_FILTERS.map((item) => {
              const active = logFilter === item.value;
              return (
                <button
                  key={item.value}
                  type="button"
                  onClick={() => setLogFilter(item.value)}
                  className="rounded-[5px] px-2.5 py-1 text-xs font-medium transition-colors"
                  style={{
                    backgroundColor: active ? "var(--bg-elevated)" : "transparent",
                    color: active ? "var(--text-primary)" : "var(--text-secondary)",
                    border: active
                      ? "1px solid var(--border-strong)"
                      : "1px solid transparent",
                  }}
                >
                  {item.label}
                </button>
              );
            })}
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr
                className="border-b"
                style={{
                  backgroundColor: "var(--bg-elevated)",
                  borderColor: "var(--border-subtle)",
                }}
              >
                <th className="font-mono-num px-4 py-2.5 text-[10px] font-semibold uppercase tracking-wider" style={{ color: "var(--text-muted)" }}>
                  Zaman
                </th>
                <th className="font-mono-num px-4 py-2.5 text-[10px] font-semibold uppercase tracking-wider" style={{ color: "var(--text-muted)" }}>
                  Sonuç
                </th>
                <th className="font-mono-num px-4 py-2.5 text-[10px] font-semibold uppercase tracking-wider" style={{ color: "var(--text-muted)" }}>
                  Bilet Kodu
                </th>
                <th className="font-mono-num px-4 py-2.5 text-[10px] font-semibold uppercase tracking-wider" style={{ color: "var(--text-muted)" }}>
                  Etkinlik
                </th>
                <th className="font-mono-num px-4 py-2.5 text-[10px] font-semibold uppercase tracking-wider" style={{ color: "var(--text-muted)" }}>
                  Koltuk
                </th>
                <th className="font-mono-num px-4 py-2.5 text-[10px] font-semibold uppercase tracking-wider" style={{ color: "var(--text-muted)" }}>
                  Detay
                </th>
              </tr>
            </thead>
            <tbody>
              {loadingLogs ? (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center" style={{ color: "var(--text-muted)" }}>
                    Denetim kayıtları yükleniyor...
                  </td>
                </tr>
              ) : filteredLogs.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center" style={{ color: "var(--text-secondary)" }}>
                    Henüz kapı doğrulama kaydı bulunmuyor.
                  </td>
                </tr>
              ) : (
                filteredLogs.map((entry) => {
                  const meta = RESULT_META[entry.result as GateVerifyResult] ?? {
                    shortLabel: entry.result,
                    color: "#737373",
                  };
                  return (
                    <tr
                      key={entry.id}
                      className="border-b last:border-b-0"
                      style={{ borderColor: "var(--border-subtle)" }}
                    >
                      <td className="font-mono-num whitespace-nowrap px-4 py-2.5" style={{ color: "var(--text-secondary)" }}>
                        {formatDateTime(entry.scanned_at)}
                      </td>
                      <td className="whitespace-nowrap px-4 py-2.5 font-medium">
                        <span className="inline-flex items-center gap-2">
                          <span
                            className="h-2 w-2 rounded-full"
                            style={{ backgroundColor: meta.color }}
                            aria-hidden="true"
                          />
                          <span>{meta.shortLabel}</span>
                        </span>
                      </td>
                      <td className="font-mono-num whitespace-nowrap px-4 py-2.5 font-medium">
                        {entry.ticket_code ?? "—"}
                      </td>
                      <td className="max-w-[220px] truncate px-4 py-2.5" style={{ color: "var(--text-secondary)" }}>
                        {entry.event_title ?? "—"}
                      </td>
                      <td className="font-mono-num whitespace-nowrap px-4 py-2.5">
                        {entry.seat_code ?? "—"}
                      </td>
                      <td className="px-4 py-2.5" style={{ color: "var(--text-secondary)" }}>
                        {formatAuditDetail(entry.detail)}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
