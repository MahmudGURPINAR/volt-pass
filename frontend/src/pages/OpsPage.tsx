// Canlı operasyon metrikleri, etkinlik kırılımı, 20 paralel yarış testi ve durum geçiş günlüğü ekranı.

import { useCallback, useEffect, useMemo, useState } from "react";
import { Play, RotateCcw, Unlock } from "lucide-react";

import {
  ApiError,
  formatEventDate,
  getEventDetail,
  getOperationsMetrics,
  listStateTransitions,
  releaseLock,
  resetDemo,
  runSingleLockProbe,
} from "../api";
import type { LockProbeResult } from "../api";
import type {
  EventDetailResponse,
  OperationsMetricsResponse,
  StateTransitionResponse,
  StreamEvent,
} from "../types";

interface OpsPageProps {
  lastStreamEvent: StreamEvent | null;
  streamVersion: number;
  onDemoResetCompleted?: () => void;
}

interface RaceTestRun {
  eventTitle: string;
  seatCode: string;
  results: LockProbeResult[];
  winnerToken: string | null;
  winnerReleased: boolean;
}

const CONCURRENCY_REQUEST_COUNT = 20;

const CATEGORY_LABELS: Record<string, string> = {
  VIP: "VIP",
  STANDARD: "Standart",
  BALCONY: "Balkon",
};

const STATE_LABELS: Record<string, string> = {
  AVAILABLE: "BOŞ",
  LOCKED: "KİLİTLİ",
  SOLD: "SATILDI",
  CHECKED_IN: "GİRİŞ YAPILDI",
  CANCELLED: "İPTAL",
  EXPIRED: "SÜRESİ DOLDU",
};

const ACTOR_LABELS: Record<string, string> = {
  USER: "Kullanıcı",
  PAYMENT: "Ödeme",
  GATE: "Kapı",
  SYSTEM: "Sistem",
};

function formatPrice(amount: number): string {
  return `${new Intl.NumberFormat("tr-TR").format(amount)} TL`;
}

function formatDateTime(iso: string): string {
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

function formatTransitionLabel(fromState: string, toState: string): string {
  const fromLabel = STATE_LABELS[fromState] ?? fromState;
  const toLabel = STATE_LABELS[toState] ?? toState;
  return `${fromLabel} → ${toLabel}`;
}

export function OpsPage({
  lastStreamEvent,
  streamVersion,
  onDemoResetCompleted,
}: OpsPageProps) {
  const [metrics, setMetrics] = useState<OperationsMetricsResponse | null>(null);
  const [transitions, setTransitions] = useState<StateTransitionResponse[]>([]);
  const [transitionEventFilter, setTransitionEventFilter] = useState<string>("ALL");

  const [loading, setLoading] = useState<boolean>(true);
  const [pageError, setPageError] = useState<string | null>(null);

  const [confirmReset, setConfirmReset] = useState<boolean>(false);
  const [resetting, setResetting] = useState<boolean>(false);
  const [resetNotice, setResetNotice] = useState<string | null>(null);

  const [raceEventId, setRaceEventId] = useState<number | null>(null);
  const [raceEventDetail, setRaceEventDetail] = useState<EventDetailResponse | null>(null);
  const [raceSeatId, setRaceSeatId] = useState<number | null>(null);
  const [runningRace, setRunningRace] = useState<boolean>(false);
  const [releasingWinner, setReleasingWinner] = useState<boolean>(false);
  const [raceRun, setRaceRun] = useState<RaceTestRun | null>(null);

  const loadMetricsAndTransitions = useCallback(async (silent = false) => {
    if (!silent) {
      setLoading(true);
    }
    try {
      const [metricsData, transitionsData] = await Promise.all([
        getOperationsMetrics(),
        listStateTransitions({ limit: 150 }),
      ]);
      setMetrics(metricsData);
      setTransitions(transitionsData);
      setPageError(null);

      setRaceEventId((current) => {
        if (current !== null && metricsData.events.some((ev) => ev.event_id === current)) {
          return current;
        }
        return metricsData.events.length > 0 ? metricsData.events[0].event_id : null;
      });
    } catch (err) {
      if (err instanceof ApiError) {
        setPageError(err.detail);
      } else {
        setPageError("Operasyon verileri yüklenirken bir hata oluştu.");
      }
    } finally {
      if (!silent) {
        setLoading(false);
      }
    }
  }, []);

  const loadRaceEventDetail = useCallback(async (eventId: number) => {
    try {
      const detail = await getEventDetail(eventId);
      setRaceEventDetail(detail);
      const availableSeats = detail.seats.filter((seat) => seat.status === "AVAILABLE");
      setRaceSeatId((current) => {
        if (current !== null && availableSeats.some((seat) => seat.id === current)) {
          return current;
        }
        return availableSeats.length > 0 ? availableSeats[0].id : null;
      });
    } catch {
      setRaceEventDetail(null);
      setRaceSeatId(null);
    }
  }, []);

  useEffect(() => {
    void loadMetricsAndTransitions(false);
  }, [loadMetricsAndTransitions]);

  useEffect(() => {
    if (raceEventId === null) {
      setRaceEventDetail(null);
      setRaceSeatId(null);
      return;
    }
    void loadRaceEventDetail(raceEventId);
  }, [raceEventId, loadRaceEventDetail]);

  // [IS-MANTIGI] Tüm canlı SSE olaylarında metrikler, geçişler ve koltuk listesi güncellenir
  useEffect(() => {
    if (!lastStreamEvent || streamVersion === 0) {
      return;
    }
    if (lastStreamEvent.type === "demo_reset") {
      setRaceRun(null);
      setTransitionEventFilter("ALL");
      void loadMetricsAndTransitions(true);
      if (raceEventId !== null) {
        void loadRaceEventDetail(raceEventId);
      }
      return;
    }
    if (
      lastStreamEvent.type === "seats_updated" ||
      lastStreamEvent.type === "tickets_updated" ||
      lastStreamEvent.type === "gate_scanned" ||
      lastStreamEvent.type === "event_created" ||
      lastStreamEvent.type === "event_deleted"
    ) {
      void loadMetricsAndTransitions(true);
      if (raceEventId !== null) {
        void loadRaceEventDetail(raceEventId);
      }
    }
  }, [lastStreamEvent, streamVersion, loadMetricsAndTransitions, loadRaceEventDetail, raceEventId]);

  const availableRaceSeats = useMemo(() => {
    if (!raceEventDetail) {
      return [];
    }
    return raceEventDetail.seats.filter((seat) => seat.status === "AVAILABLE");
  }, [raceEventDetail]);

  const filteredTransitions = useMemo(() => {
    if (transitionEventFilter === "ALL") {
      return transitions;
    }
    return transitions.filter((entry) => String(entry.event_id) === transitionEventFilter);
  }, [transitions, transitionEventFilter]);

  // [KOMUT] Demo verisi sıfırlanır ve üç başlangıç etkinliği geri yüklenir
  async function handleConfirmDemoReset() {
    setResetting(true);
    setPageError(null);
    setResetNotice(null);
    try {
      const response = await resetDemo();
      setConfirmReset(false);
      setRaceRun(null);
      setTransitionEventFilter("ALL");
      setResetNotice(
        `Demo sıfırlandı: ${response.events_count} etkinlik ve ${response.seats_count} boş koltuk hazırlandı (kilit süresi ${response.lock_ttl_seconds} sn).`,
      );
      onDemoResetCompleted?.();
      await loadMetricsAndTransitions(true);
    } catch (err) {
      if (err instanceof ApiError) {
        setPageError(err.detail);
      } else {
        setPageError("Demo sıfırlanırken bir hata oluştu.");
      }
    } finally {
      setResetting(false);
    }
  }

  // [IS-MANTIGI] Aynı koltuk için 20 gerçek paralel kilit isteği eşzamanlı gönderilir
  async function handleRunConcurrencyTest() {
    if (raceEventId === null || raceSeatId === null || !raceEventDetail || runningRace) {
      return;
    }
    const targetSeat = availableRaceSeats.find((seat) => seat.id === raceSeatId);
    if (!targetSeat) {
      return;
    }

    setRunningRace(true);
    setPageError(null);
    setResetNotice(null);
    try {
      const probes = Array.from({ length: CONCURRENCY_REQUEST_COUNT }, (_, idx) =>
        runSingleLockProbe(raceEventId, raceSeatId, idx + 1),
      );
      const results = await Promise.all(probes);
      const winner = results.find((item) => item.status === 201 && item.lockToken !== null);

      setRaceRun({
        eventTitle: raceEventDetail.title,
        seatCode: targetSeat.seat_code,
        results,
        winnerToken: winner?.lockToken ?? null,
        winnerReleased: false,
      });

      await Promise.all([loadMetricsAndTransitions(true), loadRaceEventDetail(raceEventId)]);
    } finally {
      setRunningRace(false);
    }
  }

  // [KOMUT] Yarış testini kazanan geçici kilit tek tıkla bırakılır
  async function handleReleaseWinnerLock() {
    if (!raceRun?.winnerToken || raceRun.winnerReleased || releasingWinner) {
      return;
    }
    setReleasingWinner(true);
    setPageError(null);
    try {
      await releaseLock(raceRun.winnerToken);
      setRaceRun((prev) => (prev ? { ...prev, winnerReleased: true } : null));
      await Promise.all([
        loadMetricsAndTransitions(true),
        raceEventId !== null ? loadRaceEventDetail(raceEventId) : Promise.resolve(),
      ]);
    } catch (err) {
      if (err instanceof ApiError) {
        setPageError(err.detail);
      } else {
        setPageError("Kazanan kilit bırakılamadı.");
      }
    } finally {
      setReleasingWinner(false);
    }
  }

  const raceSummary = useMemo(() => {
    if (!raceRun) {
      return null;
    }
    let createdCount = 0;
    let conflictCount = 0;
    let otherCount = 0;
    let totalMs = 0;
    let maxMs = 0;

    for (const item of raceRun.results) {
      if (item.status === 201) {
        createdCount += 1;
      } else if (item.status === 409) {
        conflictCount += 1;
      } else {
        otherCount += 1;
      }
      totalMs += item.durationMs;
      if (item.durationMs > maxMs) {
        maxMs = item.durationMs;
      }
    }

    const avgMs =
      raceRun.results.length > 0 ? Math.round(totalMs / raceRun.results.length) : 0;
    return { createdCount, conflictCount, otherCount, avgMs, maxMs };
  }, [raceRun]);

  return (
    <div className="space-y-5">
      {/* [ARAYUZ] Operasyon başlığı ve çift onaylı Demo Sıfırla kontrolü */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="font-display text-2xl font-bold leading-none md:text-[28px]">
            Operasyon ve Yarış Testi
          </h1>
          <p className="mt-1 text-xs" style={{ color: "var(--text-secondary)" }}>
            Canlı doluluk, gelir, durum geçiş günlüğü ve 20 eşzamanlı kilit çakışma testi.
          </p>
        </div>

        <div className="flex shrink-0 items-center gap-2">
          {!confirmReset ? (
            <button
              type="button"
              onClick={() => {
                setResetNotice(null);
                setConfirmReset(true);
              }}
              className="vp-btn-secondary inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-medium"
            >
              <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
              Demo Sıfırla
            </button>
          ) : (
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                disabled={resetting}
                onClick={() => void handleConfirmDemoReset()}
                className="rounded-[6px] border px-3 py-2 text-xs font-semibold transition-opacity disabled:opacity-50"
                style={{
                  backgroundColor: "var(--status-error)",
                  borderColor: "var(--status-error)",
                  color: "#FFFFFF",
                }}
              >
                {resetting ? "Sıfırlanıyor..." : "Sıfırlamayı Onayla"}
              </button>
              <button
                type="button"
                disabled={resetting}
                onClick={() => setConfirmReset(false)}
                className="vp-btn-secondary px-3 py-2 text-xs font-medium"
              >
                Vazgeç
              </button>
            </div>
          )}
        </div>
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

      {resetNotice && (
        <div
          className="rounded-[6px] border px-3.5 py-2.5 text-xs font-medium"
          style={{
            backgroundColor: "var(--status-valid-bg)",
            borderColor: "var(--status-valid)",
            color: "var(--text-primary)",
          }}
          role="status"
        >
          {resetNotice}
        </div>
      )}

      {/* [ARAYUZ] Dört canlı operasyon metrik kartı */}
      {loading && !metrics ? (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {[1, 2, 3, 4].map((item) => (
            <div key={item} className="vp-card h-[106px] animate-pulse p-4" />
          ))}
        </div>
      ) : metrics ? (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <div className="vp-card p-4">
            <div
              className="font-mono-num text-[11px] uppercase tracking-wider"
              style={{ color: "var(--text-muted)" }}
            >
              Doluluk Oranı
            </div>
            <div className="font-display font-mono-num mt-1.5 text-3xl font-bold leading-none">
              {metrics.occupancy_rate}%
            </div>
            <div className="font-mono-num mt-2 text-xs" style={{ color: "var(--text-secondary)" }}>
              {metrics.sold_seats} / {metrics.total_seats} koltuk · {metrics.locked_seats} kilitli
            </div>
          </div>

          <div className="vp-card p-4">
            <div
              className="font-mono-num text-[11px] uppercase tracking-wider"
              style={{ color: "var(--text-muted)" }}
            >
              Toplam Gelir
            </div>
            <div className="font-display font-mono-num mt-1.5 text-3xl font-bold leading-none">
              {formatPrice(metrics.total_revenue_tl)}
            </div>
            <div className="font-mono-num mt-2 text-xs" style={{ color: "var(--text-secondary)" }}>
              {metrics.sold_seats} aktif satış
            </div>
          </div>

          <div className="vp-card p-4">
            <div
              className="font-mono-num text-[11px] uppercase tracking-wider"
              style={{ color: "var(--text-muted)" }}
            >
              Kapı Girişleri
            </div>
            <div className="mt-1.5 flex items-baseline gap-2">
              <span className="font-display font-mono-num text-3xl font-bold leading-none">
                {metrics.checked_in_count}
              </span>
              <span className="font-mono-num text-xs" style={{ color: "var(--text-secondary)" }}>
                (%{metrics.checkin_rate} giriş)
              </span>
            </div>
            <div className="font-mono-num mt-2 text-xs" style={{ color: "var(--text-secondary)" }}>
              {metrics.gate_valid_count} onay · {metrics.gate_rejected_count} red
            </div>
          </div>

          <div className="vp-card p-4">
            <div
              className="font-mono-num text-[11px] uppercase tracking-wider"
              style={{ color: "var(--text-muted)" }}
            >
              İptal / Etkinlik
            </div>
            <div className="font-display font-mono-num mt-1.5 text-3xl font-bold leading-none">
              {metrics.cancelled_tickets_count} iptal
            </div>
            <div className="font-mono-num mt-2 text-xs" style={{ color: "var(--text-secondary)" }}>
              {metrics.total_events} etkinlik · {metrics.available_seats} boş koltuk
            </div>
          </div>
        </div>
      ) : null}

      {/* [ARAYUZ] Etkinlik bazlı canlı doluluk ve gelir kırılım tablosu */}
      <section className="vp-card overflow-hidden" aria-label="Etkinlik bazlı durum">
        <div
          className="border-b px-4 py-3.5 md:px-5"
          style={{ borderColor: "var(--border-subtle)" }}
        >
          <h2 className="font-display text-xl font-bold leading-none">
            Etkinlik Bazlı Durum
          </h2>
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
                  Etkinlik
                </th>
                <th className="font-mono-num px-4 py-2.5 text-right text-[10px] font-semibold uppercase tracking-wider" style={{ color: "var(--text-muted)" }}>
                  Boş
                </th>
                <th className="font-mono-num px-4 py-2.5 text-right text-[10px] font-semibold uppercase tracking-wider" style={{ color: "var(--text-muted)" }}>
                  Kilitli
                </th>
                <th className="font-mono-num px-4 py-2.5 text-right text-[10px] font-semibold uppercase tracking-wider" style={{ color: "var(--text-muted)" }}>
                  Satıldı
                </th>
                <th className="font-mono-num px-4 py-2.5 text-right text-[10px] font-semibold uppercase tracking-wider" style={{ color: "var(--text-muted)" }}>
                  Giriş
                </th>
                <th className="font-mono-num px-4 py-2.5 text-[10px] font-semibold uppercase tracking-wider" style={{ color: "var(--text-muted)" }}>
                  Doluluk
                </th>
                <th className="font-mono-num px-4 py-2.5 text-right text-[10px] font-semibold uppercase tracking-wider" style={{ color: "var(--text-muted)" }}>
                  Gelir (TL)
                </th>
              </tr>
            </thead>
            <tbody>
              {!metrics || metrics.events.length === 0 ? (
                <tr>
                  <td colSpan={7} className="px-4 py-8 text-center" style={{ color: "var(--text-secondary)" }}>
                    Görüntülenecek etkinlik bulunmuyor.
                  </td>
                </tr>
              ) : (
                metrics.events.map((ev) => {
                  const widthPct = Math.min(100, Math.max(0, ev.occupancy_rate));
                  return (
                    <tr
                      key={ev.event_id}
                      className="border-b last:border-b-0"
                      style={{ borderColor: "var(--border-subtle)" }}
                    >
                      <td className="px-4 py-3">
                        <div className="font-semibold">{ev.title}</div>
                        <div className="mt-0.5 text-[11px]" style={{ color: "var(--text-muted)" }}>
                          {ev.venue} ·{" "}
                          <span className="font-mono-num">{formatEventDate(ev.event_date)}</span>
                        </div>
                      </td>
                      <td className="font-mono-num whitespace-nowrap px-4 py-3 text-right">
                        {ev.available_seats}
                      </td>
                      <td
                        className="font-mono-num whitespace-nowrap px-4 py-3 text-right"
                        style={{
                          color: ev.locked_seats > 0 ? "var(--status-warn)" : "var(--text-secondary)",
                        }}
                      >
                        {ev.locked_seats}
                      </td>
                      <td className="font-mono-num whitespace-nowrap px-4 py-3 text-right font-semibold">
                        {ev.sold_seats}
                      </td>
                      <td className="font-mono-num whitespace-nowrap px-4 py-3 text-right">
                        {ev.checked_in_count}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3">
                        <div className="flex items-center gap-2.5">
                          <div
                            className="h-1 w-20 overflow-hidden rounded-full"
                            style={{ backgroundColor: "var(--border-subtle)" }}
                          >
                            <div
                              className="h-full rounded-full"
                              style={{
                                width: `${widthPct}%`,
                                backgroundColor: "var(--text-primary)",
                              }}
                            />
                          </div>
                          <span className="font-mono-num text-[11px]" style={{ color: "var(--text-secondary)" }}>
                            {ev.occupancy_rate}%
                          </span>
                        </div>
                      </td>
                      <td className="font-mono-num whitespace-nowrap px-4 py-3 text-right font-semibold">
                        {formatPrice(ev.revenue_tl)}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </section>

      {/* [ARAYUZ] 20 paralel gerçek HTTP istekli yarış durumu laboratuvarı */}
      <section className="vp-card p-4 md:p-5" aria-label="Yarış durumu laboratuvarı">
        <div
          className="mb-4 flex flex-col gap-2 border-b pb-3.5 sm:flex-row sm:items-end sm:justify-between"
          style={{ borderColor: "var(--border-subtle)" }}
        >
          <div>
            <h2 className="font-display text-xl font-bold leading-none">
              Yarış Durumu Laboratuvarı — 20 Paralel İstek
            </h2>
            <p className="mt-1 text-xs" style={{ color: "var(--text-secondary)" }}>
              Tek bir müsait koltuğa aynı anda 20 bağımsız <span className="font-mono-num">POST /api/locks</span> isteği gönderir; yalnızca 1 istek <span className="font-mono-num">201 Created</span>, diğer 19 istek <span className="font-mono-num">409 Conflict</span> alır.
            </p>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-3 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] md:items-end">
          <label className="block">
            <span className="mb-1 block text-xs font-medium" style={{ color: "var(--text-secondary)" }}>
              Hedef Etkinlik
            </span>
            <select
              value={raceEventId !== null ? String(raceEventId) : ""}
              onChange={(e) => {
                const parsed = Number.parseInt(e.target.value, 10);
                setRaceEventId(Number.isNaN(parsed) ? null : parsed);
              }}
              disabled={!metrics || metrics.events.length === 0 || runningRace}
              className="vp-input w-full px-3 py-2 text-xs"
            >
              {!metrics || metrics.events.length === 0 ? (
                <option value="">Etkinlik yok</option>
              ) : (
                metrics.events.map((ev) => (
                  <option key={ev.event_id} value={String(ev.event_id)}>
                    {ev.title} ({ev.available_seats} boş)
                  </option>
                ))
              )}
            </select>
          </label>

          <label className="block">
            <span className="mb-1 block text-xs font-medium" style={{ color: "var(--text-secondary)" }}>
              Hedef Müsait Koltuk
            </span>
            <select
              value={raceSeatId !== null ? String(raceSeatId) : ""}
              onChange={(e) => {
                const parsed = Number.parseInt(e.target.value, 10);
                setRaceSeatId(Number.isNaN(parsed) ? null : parsed);
              }}
              disabled={availableRaceSeats.length === 0 || runningRace}
              className="vp-input font-mono-num w-full px-3 py-2 text-xs"
            >
              {availableRaceSeats.length === 0 ? (
                <option value="">Bu etkinlikte boş koltuk yok</option>
              ) : (
                availableRaceSeats.map((seat) => (
                  <option key={seat.id} value={String(seat.id)}>
                    {seat.seat_code} · {CATEGORY_LABELS[seat.category] ?? seat.category} ·{" "}
                    {formatPrice(seat.price)}
                  </option>
                ))
              )}
            </select>
          </label>

          <button
            type="button"
            disabled={raceEventId === null || raceSeatId === null || runningRace}
            onClick={() => void handleRunConcurrencyTest()}
            className="vp-btn-accent inline-flex h-[34px] items-center justify-center gap-1.5 px-4 text-xs"
          >
            <Play className="h-3.5 w-3.5" aria-hidden="true" />
            {runningRace ? "20 İstek Gönderiliyor..." : "20 Eşzamanlı İstek Gönder"}
          </button>
        </div>

        {raceRun && raceSummary && (
          <div className="mt-4 space-y-3.5">
            <div
              className="flex flex-wrap items-center justify-between gap-3 rounded-[6px] border px-3.5 py-2.5 text-xs"
              style={{
                backgroundColor: "var(--bg-elevated)",
                borderColor: "var(--border-strong)",
              }}
            >
              <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5">
                <span className="font-mono-num font-semibold">
                  Hedef: {raceRun.eventTitle} · {raceRun.seatCode}
                </span>
                <span className="font-mono-num font-semibold" style={{ color: "var(--status-valid)" }}>
                  201 Created: {raceSummary.createdCount}
                </span>
                <span className="font-mono-num font-semibold" style={{ color: "var(--status-warn)" }}>
                  409 Conflict: {raceSummary.conflictCount}
                </span>
                <span className="font-mono-num" style={{ color: "var(--text-secondary)" }}>
                  Diğer: {raceSummary.otherCount}
                </span>
                <span className="font-mono-num" style={{ color: "var(--text-muted)" }}>
                  Ort: {raceSummary.avgMs} ms · Maks: {raceSummary.maxMs} ms
                </span>
              </div>

              {raceRun.winnerToken && !raceRun.winnerReleased && (
                <button
                  type="button"
                  disabled={releasingWinner}
                  onClick={() => void handleReleaseWinnerLock()}
                  className="vp-btn-secondary inline-flex items-center gap-1.5 px-2.5 py-1 text-xs font-medium"
                >
                  <Unlock className="h-3.5 w-3.5" aria-hidden="true" />
                  {releasingWinner ? "Bırakılıyor..." : "Kazanan Kilidi Bırak"}
                </button>
              )}

              {raceRun.winnerReleased && (
                <span className="font-mono-num text-[11px]" style={{ color: "var(--status-valid)" }}>
                  Kazanan kilit serbest bırakıldı
                </span>
              )}
            </div>

            <div
              className="overflow-x-auto rounded-[6px] border"
              style={{ borderColor: "var(--border-subtle)" }}
            >
              <table className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr
                    className="border-b"
                    style={{
                      backgroundColor: "var(--bg-elevated)",
                      borderColor: "var(--border-subtle)",
                    }}
                  >
                    <th className="font-mono-num px-3.5 py-2 text-[10px] font-semibold uppercase tracking-wider" style={{ color: "var(--text-muted)" }}>
                      İstek
                    </th>
                    <th className="font-mono-num px-3.5 py-2 text-[10px] font-semibold uppercase tracking-wider" style={{ color: "var(--text-muted)" }}>
                      HTTP Durum
                    </th>
                    <th className="font-mono-num px-3.5 py-2 text-right text-[10px] font-semibold uppercase tracking-wider" style={{ color: "var(--text-muted)" }}>
                      Süre (ms)
                    </th>
                    <th className="font-mono-num px-3.5 py-2 text-[10px] font-semibold uppercase tracking-wider" style={{ color: "var(--text-muted)" }}>
                      Sonuç
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {raceRun.results.map((item) => {
                    const isCreated = item.status === 201;
                    const isConflict = item.status === 409;
                    const dotColor = isCreated
                      ? "var(--status-valid)"
                      : isConflict
                        ? "var(--status-warn)"
                        : "var(--status-error)";

                    return (
                      <tr
                        key={item.requestIndex}
                        className="border-b last:border-b-0"
                        style={{ borderColor: "var(--border-subtle)" }}
                      >
                        <td className="font-mono-num whitespace-nowrap px-3.5 py-2 font-medium">
                          #{String(item.requestIndex).padStart(2, "0")}
                        </td>
                        <td className="font-mono-num whitespace-nowrap px-3.5 py-2 font-semibold">
                          <span className="inline-flex items-center gap-2">
                            <span
                              className="h-2 w-2 rounded-full"
                              style={{ backgroundColor: dotColor }}
                              aria-hidden="true"
                            />
                            <span style={{ color: dotColor }}>
                              {isCreated
                                ? "201 Created"
                                : isConflict
                                  ? "409 Conflict"
                                  : `HTTP ${item.status}`}
                            </span>
                          </span>
                        </td>
                        <td className="font-mono-num whitespace-nowrap px-3.5 py-2 text-right" style={{ color: "var(--text-secondary)" }}>
                          {item.durationMs} ms
                        </td>
                        <td className="px-3.5 py-2" style={{ color: "var(--text-secondary)" }}>
                          {isCreated && item.lockToken ? (
                            <span>
                              {item.detail}{" "}
                              <span className="font-mono-num text-[11px]" style={{ color: "var(--text-muted)" }}>
                                ({item.lockToken.slice(0, 8)}…)
                              </span>
                            </span>
                          ) : (
                            item.detail
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </section>

      {/* [ARAYUZ] Koltuk ve bilet yaşam döngüsü durum geçiş günlüğü */}
      <section className="vp-card overflow-hidden" aria-label="Durum geçiş günlüğü">
        <div
          className="flex flex-col gap-3 border-b px-4 py-3.5 sm:flex-row sm:items-center sm:justify-between md:px-5"
          style={{ borderColor: "var(--border-subtle)" }}
        >
          <div>
            <h2 className="font-display text-xl font-bold leading-none">
              Durum Geçiş Günlüğü
            </h2>
            <p className="font-mono-num mt-1 text-[11px]" style={{ color: "var(--text-muted)" }}>
              {filteredTransitions.length} / {transitions.length} kayıt
            </p>
          </div>

          <label className="flex items-center gap-2 text-xs">
            <span className="font-medium" style={{ color: "var(--text-secondary)" }}>
              Etkinlik:
            </span>
            <select
              value={transitionEventFilter}
              onChange={(e) => setTransitionEventFilter(e.target.value)}
              className="vp-input px-2.5 py-1.5 text-xs"
              aria-label="Durum geçişi etkinlik filtresi"
            >
              <option value="ALL">Tüm Etkinlikler</option>
              {metrics?.events.map((ev) => (
                <option key={ev.event_id} value={String(ev.event_id)}>
                  {ev.title}
                </option>
              ))}
            </select>
          </label>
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
                  Etkinlik
                </th>
                <th className="font-mono-num px-4 py-2.5 text-[10px] font-semibold uppercase tracking-wider" style={{ color: "var(--text-muted)" }}>
                  Koltuk / Bilet
                </th>
                <th className="font-mono-num px-4 py-2.5 text-[10px] font-semibold uppercase tracking-wider" style={{ color: "var(--text-muted)" }}>
                  Durum Geçişi
                </th>
                <th className="font-mono-num px-4 py-2.5 text-[10px] font-semibold uppercase tracking-wider" style={{ color: "var(--text-muted)" }}>
                  Kaynak
                </th>
                <th className="font-mono-num px-4 py-2.5 text-[10px] font-semibold uppercase tracking-wider" style={{ color: "var(--text-muted)" }}>
                  Detay
                </th>
              </tr>
            </thead>
            <tbody>
              {loading && transitions.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center" style={{ color: "var(--text-muted)" }}>
                    Durum geçişleri yükleniyor...
                  </td>
                </tr>
              ) : filteredTransitions.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center" style={{ color: "var(--text-secondary)" }}>
                    Henüz durum geçişi kaydedilmedi
                  </td>
                </tr>
              ) : (
                filteredTransitions.map((entry) => {
                  const seatAndTicket = [entry.seat_code, entry.ticket_code]
                    .filter(Boolean)
                    .join(" · ");
                  return (
                    <tr
                      key={entry.id}
                      className="border-b last:border-b-0"
                      style={{ borderColor: "var(--border-subtle)" }}
                    >
                      <td className="font-mono-num whitespace-nowrap px-4 py-2.5" style={{ color: "var(--text-secondary)" }}>
                        {formatDateTime(entry.created_at)}
                      </td>
                      <td className="max-w-[200px] truncate px-4 py-2.5 font-medium">
                        {entry.event_title}
                      </td>
                      <td className="font-mono-num whitespace-nowrap px-4 py-2.5">
                        {seatAndTicket || "—"}
                      </td>
                      <td className="font-mono-num whitespace-nowrap px-4 py-2.5 font-semibold">
                        {formatTransitionLabel(entry.from_state, entry.to_state)}
                      </td>
                      <td className="whitespace-nowrap px-4 py-2.5" style={{ color: "var(--text-secondary)" }}>
                        {ACTOR_LABELS[entry.actor] ?? entry.actor}
                      </td>
                      <td className="px-4 py-2.5" style={{ color: "var(--text-secondary)" }}>
                        {entry.detail}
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
