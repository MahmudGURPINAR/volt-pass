// Etkinlik seçici kartları, kilit süresi ayarı, salon koltuk haritası ve ödeme akışı sayfası.

import { useCallback, useEffect, useRef, useState } from "react";
import { Plus, Timer, Trash2 } from "lucide-react";

import {
  ApiError,
  deleteEvent,
  formatEventDate,
  getEventDetail,
  getSettings,
  listEvents,
  lockSeats,
  releaseLock,
  updateLockTTL,
} from "../api";
import { CartDrawer } from "../components/CartDrawer";
import type { ActiveLockState } from "../components/CartDrawer";
import { CreateEventModal } from "../components/CreateEventModal";
import { SeatGrid } from "../components/SeatGrid";
import type { GridFeedback } from "../components/SeatGrid";
import type {
  CheckoutResponse,
  EventDetailResponse,
  EventSummaryResponse,
  LockTTLOption,
  SeatResponse,
  StreamEvent,
} from "../types";

interface EventsPageProps {
  lastStreamEvent: StreamEvent | null;
  streamVersion: number;
  onGoToTickets: () => void;
}

const MAX_SEATS_FALLBACK = 4;

function reconcileLockWithSeats(
  existing: ActiveLockState | undefined,
  seats: SeatResponse[],
): ActiveLockState | undefined {
  if (!existing) {
    return undefined;
  }
  const stillLocked = seats.filter(
    (seat) => seat.status === "LOCKED" && seat.lock_token === existing.lockToken,
  );
  if (stillLocked.length === 0) {
    return undefined;
  }
  const latestExpiry = stillLocked[0].lock_expires_at ?? existing.expiresAt;
  return {
    ...existing,
    expiresAt: latestExpiry,
    seats: stillLocked,
  };
}

export function EventsPage({
  lastStreamEvent,
  streamVersion,
  onGoToTickets,
}: EventsPageProps) {
  const [events, setEvents] = useState<EventSummaryResponse[]>([]);
  const [selectedEventId, setSelectedEventId] = useState<number | null>(null);
  const [eventDetail, setEventDetail] = useState<EventDetailResponse | null>(null);
  const [lockTtl, setLockTtl] = useState<number>(120);
  const [maxSeats, setMaxSeats] = useState<number>(MAX_SEATS_FALLBACK);

  const [loadingEvents, setLoadingEvents] = useState<boolean>(true);
  const [loadingDetail, setLoadingDetail] = useState<boolean>(false);
  const [pageError, setPageError] = useState<string | null>(null);
  const [ttlUpdating, setTtlUpdating] = useState<boolean>(false);

  const [createModalOpen, setCreateModalOpen] = useState<boolean>(false);
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
  const [deletingEventId, setDeletingEventId] = useState<number | null>(null);

  const [locksByEvent, setLocksByEvent] = useState<Record<number, ActiveLockState>>({});
  const [pendingSeatId, setPendingSeatId] = useState<number | null>(null);
  const [cartBusy, setCartBusy] = useState<boolean>(false);
  const [gridFeedback, setGridFeedback] = useState<GridFeedback | null>(null);

  const selectedEventIdRef = useRef<number | null>(null);
  selectedEventIdRef.current = selectedEventId;

  const loadEventsAndSettings = useCallback(async (preferredEventId?: number | null) => {
    try {
      const [eventList, settings] = await Promise.all([listEvents(), getSettings()]);
      setEvents(eventList);
      setLockTtl(settings.lock_ttl_seconds);
      setMaxSeats(settings.max_seats_per_lock);
      setPageError(null);

      setSelectedEventId((current) => {
        const candidate = preferredEventId !== undefined ? preferredEventId : current;
        if (candidate !== null && eventList.some((item) => item.id === candidate)) {
          return candidate;
        }
        return eventList.length > 0 ? eventList[0].id : null;
      });
    } catch (err) {
      if (err instanceof ApiError) {
        setPageError(err.detail);
      } else {
        setPageError("Etkinlikler yüklenirken bir hata oluştu.");
      }
    } finally {
      setLoadingEvents(false);
    }
  }, []);

  const loadEventDetail = useCallback(async (eventId: number, silent = false) => {
    if (!silent) {
      setLoadingDetail(true);
    }
    try {
      const detail = await getEventDetail(eventId);
      if (selectedEventIdRef.current !== eventId) {
        return;
      }
      setEventDetail(detail);
      setLocksByEvent((prev) => {
        const reconciled = reconcileLockWithSeats(prev[eventId], detail.seats);
        if (!reconciled && !prev[eventId]) {
          return prev;
        }
        const next = { ...prev };
        if (reconciled) {
          next[eventId] = reconciled;
        } else {
          delete next[eventId];
        }
        return next;
      });
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        setEventDetail(null);
      } else if (err instanceof ApiError) {
        setPageError(err.detail);
      }
    } finally {
      if (!silent) {
        setLoadingDetail(false);
      }
    }
  }, []);

  useEffect(() => {
    void loadEventsAndSettings();
  }, [loadEventsAndSettings]);

  useEffect(() => {
    if (selectedEventId === null) {
      setEventDetail(null);
      return;
    }
    setGridFeedback(null);
    void loadEventDetail(selectedEventId, false);
  }, [selectedEventId, loadEventDetail]);

  // [IS-MANTIGI] Canlı SSE olayları etkinlikleri, koltukları ve ayarları senkronlar
  useEffect(() => {
    if (!lastStreamEvent || streamVersion === 0) {
      return;
    }

    if (lastStreamEvent.type === "demo_reset") {
      setLocksByEvent({});
      setGridFeedback(null);
      void loadEventsAndSettings(null);
      return;
    }

    if (lastStreamEvent.type === "settings_updated") {
      if (typeof lastStreamEvent.lock_ttl_seconds === "number") {
        setLockTtl(lastStreamEvent.lock_ttl_seconds);
      } else {
        void getSettings().then((s) => {
          setLockTtl(s.lock_ttl_seconds);
          setMaxSeats(s.max_seats_per_lock);
        });
      }
      return;
    }

    if (
      lastStreamEvent.type === "event_created" ||
      lastStreamEvent.type === "event_deleted" ||
      lastStreamEvent.type === "seats_updated" ||
      lastStreamEvent.type === "tickets_updated"
    ) {
      void loadEventsAndSettings();
      const activeId = selectedEventIdRef.current;
      if (activeId !== null) {
        if (
          lastStreamEvent.type === "event_deleted" &&
          lastStreamEvent.event_id === activeId
        ) {
          setLocksByEvent((prev) => {
            const next = { ...prev };
            delete next[activeId];
            return next;
          });
          return;
        }
        void loadEventDetail(activeId, true);
      }
    }
  }, [lastStreamEvent, streamVersion, loadEventsAndSettings, loadEventDetail]);

  const activeLock =
    selectedEventId !== null ? (locksByEvent[selectedEventId] ?? null) : null;

  async function handleChangeLockTTL(nextTtl: LockTTLOption) {
    if (nextTtl === lockTtl || ttlUpdating) {
      return;
    }
    setTtlUpdating(true);
    setPageError(null);
    try {
      const updated = await updateLockTTL(nextTtl);
      setLockTtl(updated.lock_ttl_seconds);
      setMaxSeats(updated.max_seats_per_lock);
    } catch (err) {
      if (err instanceof ApiError) {
        setPageError(err.detail);
      } else {
        setPageError("Kilit süresi güncellenemedi.");
      }
    } finally {
      setTtlUpdating(false);
    }
  }

  async function handleConfirmDeleteEvent(eventId: number) {
    setDeletingEventId(eventId);
    setPageError(null);
    try {
      await deleteEvent(eventId);
      setConfirmDeleteId(null);
      setLocksByEvent((prev) => {
        const next = { ...prev };
        delete next[eventId];
        return next;
      });
      await loadEventsAndSettings();
    } catch (err) {
      if (err instanceof ApiError) {
        setPageError(err.detail);
      } else {
        setPageError("Etkinlik silinirken bir hata oluştu.");
      }
    } finally {
      setDeletingEventId(null);
    }
  }

  // [IS-MANTIGI] Boş koltuk atomik kilitlenir, kendi kilitli koltuğu çözülür
  async function handleSeatClick(seat: SeatResponse) {
    if (!eventDetail) {
      return;
    }

    const currentLock = locksByEvent[eventDetail.id];
    const isOwnLocked =
      seat.status === "LOCKED" &&
      currentLock !== undefined &&
      seat.lock_token === currentLock.lockToken;

    setGridFeedback(null);

    if (isOwnLocked && currentLock) {
      setPendingSeatId(seat.id);
      try {
        await releaseLock(currentLock.lockToken, seat.id);
        setLocksByEvent((prev) => {
          const entry = prev[eventDetail.id];
          if (!entry) {
            return prev;
          }
          const remaining = entry.seats.filter((item) => item.id !== seat.id);
          const next = { ...prev };
          if (remaining.length === 0) {
            delete next[eventDetail.id];
          } else {
            next[eventDetail.id] = { ...entry, seats: remaining };
          }
          return next;
        });
        await Promise.all([loadEventDetail(eventDetail.id, true), loadEventsAndSettings()]);
      } catch (err) {
        const msg = err instanceof ApiError ? err.detail : "Koltuk kilidi çözülemedi.";
        setGridFeedback({ tone: "error", text: msg });
      } finally {
        setPendingSeatId(null);
      }
      return;
    }

    if (seat.status !== "AVAILABLE") {
      return;
    }

    if (currentLock && currentLock.seats.length >= maxSeats) {
      setGridFeedback({
        tone: "warn",
        text: `Bir sepette en çok ${maxSeats} koltuk kilitleyebilirsiniz.`,
      });
      return;
    }

    setPendingSeatId(seat.id);
    try {
      const locked = await lockSeats({
        event_id: eventDetail.id,
        seat_ids: [seat.id],
        lock_token: currentLock?.lockToken,
      });
      const serverMs = Date.parse(locked.server_time);
      const clockOffsetMs = Number.isNaN(serverMs) ? 0 : serverMs - Date.now();

      setLocksByEvent((prev) => ({
        ...prev,
        [eventDetail.id]: {
          eventId: locked.event_id,
          lockToken: locked.lock_token,
          expiresAt: locked.expires_at,
          serverTime: locked.server_time,
          clockOffsetMs,
          seats: locked.seats,
        },
      }));
      await Promise.all([loadEventDetail(eventDetail.id, true), loadEventsAndSettings()]);
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 409) {
          const suffix =
            err.conflictingSeatCodes.length > 0
              ? ` (${err.conflictingSeatCodes.join(", ")})`
              : "";
          setGridFeedback({
            tone: "error",
            text: `${err.detail}${suffix}`,
          });
          await Promise.all([loadEventDetail(eventDetail.id, true), loadEventsAndSettings()]);
        } else {
          setGridFeedback({ tone: "warn", text: err.detail });
        }
      } else {
        setGridFeedback({ tone: "error", text: "Koltuk kilitlenemedi." });
      }
    } finally {
      setPendingSeatId(null);
    }
  }

  async function handleRemoveSeatFromCart(seatId: number) {
    if (!eventDetail || !activeLock) {
      return;
    }
    setCartBusy(true);
    setGridFeedback(null);
    try {
      await releaseLock(activeLock.lockToken, seatId);
      setLocksByEvent((prev) => {
        const entry = prev[eventDetail.id];
        if (!entry) {
          return prev;
        }
        const remaining = entry.seats.filter((s) => s.id !== seatId);
        const next = { ...prev };
        if (remaining.length === 0) {
          delete next[eventDetail.id];
        } else {
          next[eventDetail.id] = { ...entry, seats: remaining };
        }
        return next;
      });
      await Promise.all([loadEventDetail(eventDetail.id, true), loadEventsAndSettings()]);
    } catch (err) {
      const msg = err instanceof ApiError ? err.detail : "Koltuk sepetten çıkarılamadı.";
      setGridFeedback({ tone: "error", text: msg });
    } finally {
      setCartBusy(false);
    }
  }

  async function handleReleaseAllFromCart() {
    if (!eventDetail || !activeLock) {
      return;
    }
    setCartBusy(true);
    setGridFeedback(null);
    try {
      await releaseLock(activeLock.lockToken);
      setLocksByEvent((prev) => {
        const next = { ...prev };
        delete next[eventDetail.id];
        return next;
      });
      await Promise.all([loadEventDetail(eventDetail.id, true), loadEventsAndSettings()]);
    } catch (err) {
      const msg = err instanceof ApiError ? err.detail : "Koltuk kilitleri bırakılamadı.";
      setGridFeedback({ tone: "error", text: msg });
    } finally {
      setCartBusy(false);
    }
  }

  const handleLockExpired = useCallback(() => {
    const activeId = selectedEventIdRef.current;
    if (activeId === null) {
      return;
    }
    setLocksByEvent((prev) => {
      const next = { ...prev };
      delete next[activeId];
      return next;
    });
    setGridFeedback({
      tone: "warn",
      text: "Koltuk kilidi süresi doldu; koltuklar yeniden satışa açıldı.",
    });
    void Promise.all([loadEventDetail(activeId, true), loadEventsAndSettings()]);
  }, [loadEventDetail, loadEventsAndSettings]);

  function handleCheckoutFinished(result: CheckoutResponse) {
    setLocksByEvent((prev) => {
      const next = { ...prev };
      delete next[result.event_id];
      return next;
    });
    setGridFeedback(null);
    void Promise.all([loadEventDetail(result.event_id, true), loadEventsAndSettings()]);
  }

  function handleEventCreated(created: EventDetailResponse) {
    setEventDetail(created);
    setSelectedEventId(created.id);
    void loadEventsAndSettings(created.id);
  }

  return (
    <div className="space-y-5">
      {/* [ARAYUZ] Kilit süresi kontrolü ve yeni etkinlik aksiyonu */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="inline-flex items-center gap-1.5 text-xs font-medium" style={{ color: "var(--text-secondary)" }}>
            <Timer className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Kilit Süresi:</span>
          </div>

          <div
            className="inline-flex rounded-[6px] border p-0.5"
            style={{
              backgroundColor: "var(--bg-surface)",
              borderColor: "var(--border-subtle)",
            }}
            role="group"
            aria-label="Koltuk kilit süresi seçimi"
          >
            {([120, 15] as const).map((option) => {
              const active = lockTtl === option;
              return (
                <button
                  key={option}
                  type="button"
                  disabled={ttlUpdating}
                  onClick={() => void handleChangeLockTTL(option)}
                  className="font-mono-num rounded-[5px] px-2.5 py-1 text-xs font-medium transition-colors"
                  style={{
                    backgroundColor: active ? "var(--bg-elevated)" : "transparent",
                    color: active ? "var(--text-primary)" : "var(--text-secondary)",
                    border: active
                      ? "1px solid var(--border-strong)"
                      : "1px solid transparent",
                  }}
                >
                  {option === 120 ? "120 sn (Normal)" : "15 sn (Hızlı Test)"}
                </button>
              );
            })}
          </div>
        </div>

        <button
          type="button"
          onClick={() => setCreateModalOpen(true)}
          className="vp-btn-accent inline-flex items-center justify-center gap-1.5 px-3.5 py-2 text-sm"
        >
          <Plus className="h-4 w-4" aria-hidden="true" />
          Yeni Etkinlik Ekle
        </button>
      </div>

      {pageError && (
        <div
          className="rounded-[6px] border px-3.5 py-2.5 text-xs font-medium"
          style={{
            backgroundColor: "var(--status-error-bg)",
            borderColor: "var(--status-error)",
            color: "var(--status-error)",
          }}
          role="alert"
        >
          {pageError}
        </div>
      )}

      {/* [ARAYUZ] Etkinlik seçici kart ızgarası */}
      {loadingEvents ? (
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
          {[1, 2, 3].map((item) => (
            <div
              key={item}
              className="vp-card h-[112px] animate-pulse p-4"
              style={{ backgroundColor: "var(--bg-surface)" }}
            />
          ))}
        </div>
      ) : events.length === 0 ? (
        <div className="vp-card flex flex-col items-center justify-center gap-3 px-6 py-12 text-center">
          <p className="font-display text-xl font-bold">Henüz Etkinlik Bulunmuyor</p>
          <p className="max-w-md text-xs" style={{ color: "var(--text-secondary)" }}>
            Yeni bir etkinlik oluşturarak salon koltuk haritasını ve canlı bilet satış akışını başlatabilirsiniz.
          </p>
          <button
            type="button"
            onClick={() => setCreateModalOpen(true)}
            className="vp-btn-accent inline-flex items-center gap-1.5 px-4 py-2 text-sm"
          >
            <Plus className="h-4 w-4" aria-hidden="true" />
            Yeni Etkinlik Ekle
          </button>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
          {events.map((item) => {
            const isSelected = item.id === selectedEventId;
            const isConfirming = confirmDeleteId === item.id;
            const isDeleting = deletingEventId === item.id;

            return (
              <div
                key={item.id}
                className="relative overflow-hidden rounded-[8px] border transition-colors"
                style={{
                  backgroundColor: isSelected ? "var(--bg-elevated)" : "var(--bg-surface)",
                  borderColor: isSelected
                    ? "var(--selected-card-border)"
                    : "var(--border-subtle)",
                }}
              >
                <div className="p-3.5">
                  <div className="flex items-start justify-between gap-2">
                    <button
                      type="button"
                      onClick={() => {
                        setConfirmDeleteId(null);
                        setSelectedEventId(item.id);
                      }}
                      className="min-w-0 flex-1 text-left"
                    >
                      <span
                        className="font-mono-num inline-flex items-center gap-1.5 text-[11px] uppercase tracking-wider"
                        style={{ color: "var(--text-muted)" }}
                      >
                        {isSelected && (
                          <span
                            className="h-1.5 w-1.5 rounded-full"
                            style={{ backgroundColor: "var(--selected-card-border)" }}
                            aria-hidden="true"
                          />
                        )}
                        {item.category}
                      </span>
                      <span className="font-display mt-0.5 block truncate text-lg font-bold leading-snug">
                        {item.title}
                      </span>
                      <span
                        className="mt-1 block truncate text-xs"
                        style={{ color: "var(--text-secondary)" }}
                      >
                        {item.venue} •{" "}
                        <span className="font-mono-num">{formatEventDate(item.event_date)}</span>
                      </span>
                    </button>

                    {!isConfirming ? (
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          setConfirmDeleteId(item.id);
                        }}
                        className="flex h-7 w-7 shrink-0 items-center justify-center rounded-[6px] border transition-colors hover:border-[var(--status-error)] hover:text-[var(--status-error)]"
                        style={{
                          borderColor: "var(--border-subtle)",
                          color: "var(--text-muted)",
                        }}
                        aria-label={`${item.title} etkinliğini sil`}
                        title="Etkinliği sil"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    ) : (
                      <div className="flex shrink-0 items-center gap-1">
                        <button
                          type="button"
                          disabled={isDeleting}
                          onClick={(e) => {
                            e.stopPropagation();
                            void handleConfirmDeleteEvent(item.id);
                          }}
                          className="rounded-[5px] border px-2 py-1 text-[11px] font-semibold"
                          style={{
                            backgroundColor: "var(--status-error)",
                            borderColor: "var(--status-error)",
                            color: "#FFFFFF",
                          }}
                        >
                          {isDeleting ? "..." : "Sil"}
                        </button>
                        <button
                          type="button"
                          disabled={isDeleting}
                          onClick={(e) => {
                            e.stopPropagation();
                            setConfirmDeleteId(null);
                          }}
                          className="vp-btn-secondary px-2 py-1 text-[11px]"
                        >
                          Vazgeç
                        </button>
                      </div>
                    )}
                  </div>

                  <div
                    className="mt-3 flex items-center justify-between border-t pt-2.5 text-xs"
                    style={{ borderColor: "var(--border-subtle)" }}
                  >
                    <span style={{ color: "var(--text-secondary)" }}>
                      Müsait:{" "}
                      <strong className="font-mono-num" style={{ color: "var(--text-primary)" }}>
                        {item.available_seats} / {item.total_seats}
                      </strong>
                    </span>
                    <span className="font-mono-num text-[11px]" style={{ color: "var(--text-muted)" }}>
                      Kilitli {item.locked_seats} • Satılan {item.sold_seats}
                    </span>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* [ARAYUZ] Salon koltuk ızgarası ve sağ yapışkan sepet yerleşimi */}
      {selectedEventId !== null && (
        <div className="grid grid-cols-1 items-start gap-5 lg:grid-cols-[minmax(0,1fr)_380px]">
          {loadingDetail && !eventDetail ? (
            <div className="vp-card h-[420px] animate-pulse p-5" />
          ) : eventDetail ? (
            <SeatGrid
              event={eventDetail}
              activeLockToken={activeLock?.lockToken ?? null}
              lockedSeatCount={activeLock?.seats.length ?? 0}
              maxSeats={maxSeats}
              pendingSeatId={pendingSeatId}
              feedback={gridFeedback}
              onSeatClick={(seat) => void handleSeatClick(seat)}
            />
          ) : null}

          {eventDetail && (
            <CartDrawer
              eventTitle={eventDetail.title}
              activeLock={activeLock}
              maxSeats={maxSeats}
              busy={cartBusy || pendingSeatId !== null}
              onRemoveSeat={(seatId) => void handleRemoveSeatFromCart(seatId)}
              onReleaseAll={() => void handleReleaseAllFromCart()}
              onLockExpired={handleLockExpired}
              onCheckoutFinished={handleCheckoutFinished}
              onGoToTickets={onGoToTickets}
            />
          )}
        </div>
      )}

      <CreateEventModal
        open={createModalOpen}
        onClose={() => setCreateModalOpen(false)}
        onCreated={handleEventCreated}
      />
    </div>
  );
}
