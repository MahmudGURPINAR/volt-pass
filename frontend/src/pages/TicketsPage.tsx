// Oluşturulan dijital biletlerin listelendiği, filtrelendiği ve yönetildiği ekran.

import { useCallback, useEffect, useMemo, useState } from "react";
import { ArrowRight, Ticket } from "lucide-react";

import { ApiError, cancelTicket, listEvents, listTickets } from "../api";
import { TicketCard } from "../components/TicketCard";
import type {
  EventSummaryResponse,
  StreamEvent,
  TicketResponse,
  TicketStatus,
} from "../types";

interface TicketsPageProps {
  lastStreamEvent: StreamEvent | null;
  streamVersion: number;
  onSendToGate: (qrPayload: string) => void;
  onGoToEvents: () => void;
  onTicketsChanged?: (count: number) => void;
}

type StatusFilter = "ALL" | TicketStatus;

const STATUS_FILTERS: ReadonlyArray<{ value: StatusFilter; label: string }> = [
  { value: "ALL", label: "Tümü" },
  { value: "VALID", label: "Geçerli" },
  { value: "CHECKED_IN", label: "Giriş Yapıldı" },
  { value: "CANCELLED", label: "İptal" },
];

export function TicketsPage({
  lastStreamEvent,
  streamVersion,
  onSendToGate,
  onGoToEvents,
  onTicketsChanged,
}: TicketsPageProps) {
  const [tickets, setTickets] = useState<TicketResponse[]>([]);
  const [events, setEvents] = useState<EventSummaryResponse[]>([]);
  const [selectedEventId, setSelectedEventId] = useState<string>("ALL");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("ALL");

  const [loading, setLoading] = useState<boolean>(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [cancellingCode, setCancellingCode] = useState<string | null>(null);

  const loadData = useCallback(
    async (silent = false) => {
      if (!silent) {
        setLoading(true);
      }
      try {
        const [ticketList, eventList] = await Promise.all([listTickets(), listEvents()]);
        setTickets(ticketList);
        setEvents(eventList);
        setErrorMessage(null);
        onTicketsChanged?.(ticketList.length);
      } catch (err) {
        if (err instanceof ApiError) {
          setErrorMessage(err.detail);
        } else {
          setErrorMessage("Biletler yüklenirken bir hata oluştu.");
        }
      } finally {
        if (!silent) {
          setLoading(false);
        }
      }
    },
    [onTicketsChanged],
  );

  useEffect(() => {
    void loadData(false);
  }, [loadData]);

  // [IS-MANTIGI] Bilet, kapı ve sıfırlama olaylarında liste canlı yenilenir
  useEffect(() => {
    if (!lastStreamEvent || streamVersion === 0) {
      return;
    }
    if (
      lastStreamEvent.type === "tickets_updated" ||
      lastStreamEvent.type === "gate_scanned" ||
      lastStreamEvent.type === "demo_reset" ||
      lastStreamEvent.type === "event_deleted" ||
      lastStreamEvent.type === "event_created"
    ) {
      void loadData(true);
    }
  }, [lastStreamEvent, streamVersion, loadData]);

  const filteredTickets = useMemo(() => {
    return tickets.filter((ticket) => {
      if (selectedEventId !== "ALL" && String(ticket.event_id) !== selectedEventId) {
        return false;
      }
      if (statusFilter !== "ALL" && ticket.status !== statusFilter) {
        return false;
      }
      return true;
    });
  }, [tickets, selectedEventId, statusFilter]);

  async function handleCancelTicket(ticketCode: string) {
    setCancellingCode(ticketCode);
    setErrorMessage(null);
    try {
      await cancelTicket(ticketCode);
      await loadData(true);
    } catch (err) {
      if (err instanceof ApiError) {
        setErrorMessage(err.detail);
      } else {
        setErrorMessage("Bilet iptal edilirken bir hata oluştu.");
      }
    } finally {
      setCancellingCode(null);
    }
  }

  return (
    <div className="space-y-5">
      {/* [ARAYUZ] Etkinlik ve durum filtre çubuğu ile canlı bilet özeti */}
      <div className="vp-card flex flex-col gap-3 p-4 lg:flex-row lg:items-center lg:justify-between">
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 text-xs">
            <span className="font-medium" style={{ color: "var(--text-secondary)" }}>
              Etkinlik:
            </span>
            <select
              value={selectedEventId}
              onChange={(e) => setSelectedEventId(e.target.value)}
              className="vp-input px-2.5 py-1.5 text-xs"
              aria-label="Etkinlik filtresi"
            >
              <option value="ALL">Tüm Etkinlikler</option>
              {events.map((event) => (
                <option key={event.id} value={String(event.id)}>
                  {event.title}
                </option>
              ))}
            </select>
          </label>

          <div
            className="inline-flex flex-wrap rounded-[6px] border p-0.5"
            style={{
              backgroundColor: "var(--bg-canvas)",
              borderColor: "var(--border-subtle)",
            }}
            role="group"
            aria-label="Bilet durumu filtresi"
          >
            {STATUS_FILTERS.map((item) => {
              const active = statusFilter === item.value;
              return (
                <button
                  key={item.value}
                  type="button"
                  onClick={() => setStatusFilter(item.value)}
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

        <div className="font-mono-num text-xs" style={{ color: "var(--text-secondary)" }}>
          Gösterilen:{" "}
          <strong style={{ color: "var(--text-primary)" }}>{filteredTickets.length}</strong> /{" "}
          {tickets.length} bilet
        </div>
      </div>

      {errorMessage && (
        <div
          className="rounded-[6px] border px-3.5 py-2.5 text-xs font-medium"
          style={{
            backgroundColor: "var(--status-error-bg)",
            borderColor: "var(--status-error)",
            color: "var(--status-error)",
          }}
          role="alert"
        >
          {errorMessage}
        </div>
      )}

      {/* [ARAYUZ] Bilet kartı listesi veya boş durum */}
      {loading ? (
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
          {[1, 2].map((item) => (
            <div key={item} className="vp-card h-[240px] animate-pulse p-5" />
          ))}
        </div>
      ) : tickets.length === 0 ? (
        <div className="vp-card flex flex-col items-center justify-center gap-3 px-6 py-14 text-center">
          <span
            className="flex h-10 w-10 items-center justify-center rounded-[8px] border"
            style={{
              backgroundColor: "var(--bg-elevated)",
              borderColor: "var(--border-strong)",
              color: "var(--text-secondary)",
            }}
          >
            <Ticket className="h-5 w-5" aria-hidden="true" />
          </span>
          <h1 className="font-display text-2xl font-bold">Henüz oluşturulmuş bilet yok</h1>
          <p className="max-w-md text-xs" style={{ color: "var(--text-secondary)" }}>
            Etkinlikler ekranından koltuk kilitleyip ödeme tamamladığınızda imzalı SVG QR geçiş kartlarınız burada görünür.
          </p>
          <button
            type="button"
            onClick={onGoToEvents}
            className="vp-btn-accent mt-1 inline-flex items-center gap-1.5 px-4 py-2 text-sm"
          >
            Etkinlikler
            <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
      ) : filteredTickets.length === 0 ? (
        <div className="vp-card flex flex-col items-center justify-center gap-2.5 px-6 py-12 text-center">
          <p className="font-display text-xl font-bold">Filtreye uygun bilet bulunamadı</p>
          <button
            type="button"
            onClick={() => {
              setSelectedEventId("ALL");
              setStatusFilter("ALL");
            }}
            className="vp-btn-secondary px-3.5 py-1.5 text-xs font-medium"
          >
            Filtreleri Temizle
          </button>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
          {filteredTickets.map((ticket) => (
            <TicketCard
              key={ticket.ticket_code}
              ticket={ticket}
              cancelling={cancellingCode === ticket.ticket_code}
              onSendToGate={onSendToGate}
              onCancelTicket={handleCancelTicket}
            />
          ))}
        </div>
      )}
    </div>
  );
}
