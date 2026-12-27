// Sağ yapışkan sepet, sunucu UTC eşzamanlı geri sayım ve dört senaryolu ödeme çekmecesi.

import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { ArrowRight, CheckCircle2, Clock, Trash2, X, XCircle } from "lucide-react";

import { ApiError, checkoutOrder } from "../api";
import type { CheckoutResponse, CheckoutScenario, SeatResponse } from "../types";

export interface ActiveLockState {
  eventId: number;
  lockToken: string;
  expiresAt: string;
  serverTime: string;
  clockOffsetMs: number;
  seats: SeatResponse[];
}

interface CartDrawerProps {
  eventTitle: string;
  activeLock: ActiveLockState | null;
  maxSeats: number;
  busy: boolean;
  onRemoveSeat: (seatId: number) => void;
  onReleaseAll: () => void;
  onLockExpired: () => void;
  onCheckoutFinished: (result: CheckoutResponse) => void;
  onGoToTickets: () => void;
}

const SCENARIO_OPTIONS: ReadonlyArray<{
  value: CheckoutScenario;
  label: string;
  hint: string;
}> = [
  {
    value: "SUCCESS",
    label: "Başarılı Ödeme",
    hint: "Biletler ve imzalı SVG QR kodları üretilir.",
  },
  {
    value: "INSUFFICIENT_FUNDS",
    label: "Yetersiz Bakiye",
    hint: "Ödeme reddedilir, kilitli koltuklar hemen çözülür.",
  },
  {
    value: "TIMEOUT",
    label: "Ödeme Zaman Aşımı",
    hint: "İşlem zaman aşımına uğrar, kilit serbest bırakılır.",
  },
  {
    value: "USER_CANCELLED",
    label: "Kullanıcı İptali",
    hint: "İşlem iptal edilir ve koltuklar yeniden satışa açılır.",
  },
];

const CATEGORY_LABELS: Record<string, string> = {
  VIP: "VIP",
  STANDARD: "Standart",
  BALCONY: "Balkon",
};

function formatTL(amount: number): string {
  return `${new Intl.NumberFormat("tr-TR").format(amount)} TL`;
}

function formatCountdown(totalSeconds: number): string {
  const safe = Math.max(0, totalSeconds);
  const minutes = Math.floor(safe / 60);
  const seconds = safe % 60;
  return `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
}

export function CartDrawer({
  eventTitle,
  activeLock,
  maxSeats,
  busy,
  onRemoveSeat,
  onReleaseAll,
  onLockExpired,
  onCheckoutFinished,
  onGoToTickets,
}: CartDrawerProps) {
  const [buyerName, setBuyerName] = useState("");
  const [buyerEmail, setBuyerEmail] = useState("");
  const [scenario, setScenario] = useState<CheckoutScenario>("SUCCESS");
  const [submitting, setSubmitting] = useState(false);
  const [checkoutError, setCheckoutError] = useState<string | null>(null);
  const [lastResult, setLastResult] = useState<CheckoutResponse | null>(null);
  const [remainingSeconds, setRemainingSeconds] = useState<number>(0);

  const expiredHandledKeyRef = useRef<string | null>(null);
  const idempotencyRef = useRef<{ signature: string; key: string } | null>(null);

  const lockedSeats = activeLock?.seats ?? [];
  const totalAmount = lockedSeats.reduce((sum, seat) => sum + seat.price, 0);

  // [IS-MANTIGI] Sunucu UTC farkı korunarak canlı geri sayım işletilir
  useEffect(() => {
    if (!activeLock || activeLock.seats.length === 0) {
      setRemainingSeconds(0);
      expiredHandledKeyRef.current = null;
      return;
    }

    const lockKey = `${activeLock.lockToken}:${activeLock.expiresAt}`;
    const expiresMs = Date.parse(activeLock.expiresAt);

    const updateTick = () => {
      if (Number.isNaN(expiresMs)) {
        setRemainingSeconds(0);
        return;
      }
      const syncedNow = Date.now() + activeLock.clockOffsetMs;
      const diffMs = expiresMs - syncedNow;
      if (diffMs <= 0) {
        setRemainingSeconds(0);
        if (expiredHandledKeyRef.current !== lockKey) {
          expiredHandledKeyRef.current = lockKey;
          onLockExpired();
        }
        return;
      }
      setRemainingSeconds(Math.ceil(diffMs / 1000));
    };

    updateTick();
    const timer = window.setInterval(updateTick, 250);
    return () => window.clearInterval(timer);
  }, [activeLock, onLockExpired]);

  // Yeni koltuk kilidi alındığında önceki ödeme hatasını temizler
  useEffect(() => {
    if (activeLock && activeLock.seats.length > 0) {
      setCheckoutError(null);
    }
  }, [activeLock]);

  function getStableIdempotencyKey(lock: ActiveLockState): string {
    const seatKey = lock.seats.map((s) => s.id).join(",");
    const signature = `${lock.eventId}|${lock.lockToken}|${seatKey}|${scenario}`;
    if (idempotencyRef.current && idempotencyRef.current.signature === signature) {
      return idempotencyRef.current.key;
    }
    const freshKey = crypto.randomUUID();
    idempotencyRef.current = { signature, key: freshKey };
    return freshKey;
  }

  // [IS-MANTIGI] Kararlı Idempotency-Key ile dört senaryolu ödeme yürütülür
  async function handleCheckoutSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!activeLock || activeLock.seats.length === 0) {
      return;
    }

    setCheckoutError(null);
    const trimmedName = buyerName.trim();
    const trimmedEmail = buyerEmail.trim();

    if (trimmedName.length < 2) {
      setCheckoutError("Alıcı ad soyad en az 2 karakter olmalıdır.");
      return;
    }
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(trimmedEmail)) {
      setCheckoutError("Geçerli bir e-posta adresi girilmelidir.");
      return;
    }

    const idempotencyKey = getStableIdempotencyKey(activeLock);
    setSubmitting(true);
    try {
      const response = await checkoutOrder(
        {
          event_id: activeLock.eventId,
          lock_token: activeLock.lockToken,
          buyer_name: trimmedName,
          buyer_email: trimmedEmail,
          scenario,
        },
        idempotencyKey,
      );
      idempotencyRef.current = null;
      setLastResult(response);
      onCheckoutFinished(response);
    } catch (err) {
      if (err instanceof ApiError) {
        setCheckoutError(err.detail);
      } else {
        setCheckoutError("Ödeme işlemi sırasında beklenmeyen bir hata oluştu.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  const isLowTime = lockedSeats.length > 0 && remainingSeconds > 0 && remainingSeconds < 20;

  return (
    <aside className="vp-card p-4 md:p-5 lg:sticky lg:top-[84px]" aria-label="Sepet ve ödeme çekmecesi">
      <div
        className="flex items-center justify-between gap-2 border-b pb-3.5"
        style={{ borderColor: "var(--border-subtle)" }}
      >
        <div>
          <h3 className="font-display text-xl font-bold leading-none">
            Sepet ve Ödeme
          </h3>
          <p className="mt-1 truncate text-xs" style={{ color: "var(--text-secondary)" }}>
            {eventTitle}
          </p>
        </div>

        <span
          className="font-mono-num rounded-[6px] border px-2 py-1 text-xs font-semibold"
          style={{
            backgroundColor: "var(--bg-elevated)",
            borderColor: "var(--border-strong)",
            color: "var(--text-primary)",
          }}
        >
          {lockedSeats.length} / {maxSeats}
        </span>
      </div>

      {/* [ARAYUZ] Sunucu saatine bağlı kilit geri sayım çubuğu */}
      {lockedSeats.length > 0 && (
        <div
          className="mt-3.5 flex items-center justify-between rounded-[6px] border px-3 py-2"
          style={{
            backgroundColor: isLowTime ? "var(--status-warn-bg)" : "var(--bg-elevated)",
            borderColor: isLowTime ? "var(--status-warn)" : "var(--border-subtle)",
          }}
        >
          <span
            className="inline-flex items-center gap-1.5 text-xs font-medium"
            style={{ color: isLowTime ? "var(--status-warn)" : "var(--text-secondary)" }}
          >
            <Clock className="h-3.5 w-3.5" aria-hidden="true" />
            {isLowTime ? "Kilit süresi dolmak üzere" : "Kalan kilit süresi"}
          </span>
          <span
            className="font-mono-num text-base font-semibold"
            style={{ color: isLowTime ? "var(--status-warn)" : "var(--text-primary)" }}
          >
            {formatCountdown(remainingSeconds)}
          </span>
        </div>
      )}

      {/* [ARAYUZ] Seçili koltuk listesi veya boş sepet yönlendirmesi */}
      <div className="mt-4">
        {lockedSeats.length === 0 ? (
          <div
            className="rounded-[6px] border border-dashed px-4 py-6 text-center text-xs"
            style={{
              borderColor: "var(--border-strong)",
              color: "var(--text-secondary)",
            }}
          >
            Salon haritasından en çok {maxSeats} koltuk seçerek geçici kilit oluşturun.
          </div>
        ) : (
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium" style={{ color: "var(--text-secondary)" }}>
                Kilitli Koltuklar
              </span>
              <button
                type="button"
                disabled={busy || submitting}
                onClick={onReleaseAll}
                className="inline-flex items-center gap-1 text-xs font-medium transition-opacity hover:opacity-80 disabled:opacity-40"
                style={{ color: "var(--text-secondary)" }}
              >
                <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                Tümünü Bırak
              </button>
            </div>

            <ul className="divide-y rounded-[6px] border" style={{ borderColor: "var(--border-subtle)" }}>
              {lockedSeats.map((seat) => (
                <li
                  key={seat.id}
                  className="flex items-center justify-between gap-2 px-3 py-2 text-xs"
                  style={{ borderColor: "var(--border-subtle)" }}
                >
                  <div className="flex items-center gap-2">
                    <span
                      className="font-mono-num rounded-[4px] px-1.5 py-0.5 text-xs font-semibold"
                      style={{
                        backgroundColor: "var(--accent)",
                        color: "var(--accent-fg)",
                      }}
                    >
                      {seat.seat_code}
                    </span>
                    <span style={{ color: "var(--text-secondary)" }}>
                      {CATEGORY_LABELS[seat.category] ?? seat.category}
                    </span>
                  </div>

                  <div className="flex items-center gap-2">
                    <span className="font-mono-num font-medium">
                      {formatTL(seat.price)}
                    </span>
                    <button
                      type="button"
                      disabled={busy || submitting}
                      onClick={() => onRemoveSeat(seat.id)}
                      className="flex h-6 w-6 items-center justify-center rounded-[4px] border transition-colors hover:bg-[var(--bg-hover)] disabled:opacity-40"
                      style={{
                        borderColor: "var(--border-subtle)",
                        color: "var(--text-secondary)",
                      }}
                      aria-label={`${seat.seat_code} koltuğunu bırak`}
                      title={`${seat.seat_code} koltuğunu bırak`}
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </li>
              ))}
            </ul>

            <div
              className="flex items-center justify-between rounded-[6px] border px-3 py-2.5"
              style={{
                backgroundColor: "var(--bg-elevated)",
                borderColor: "var(--border-subtle)",
              }}
            >
              <span className="text-xs font-medium" style={{ color: "var(--text-secondary)" }}>
                Toplam Tutar
              </span>
              <span className="font-mono-num text-base font-semibold">
                {formatTL(totalAmount)}
              </span>
            </div>
          </div>
        )}
      </div>

      {/* [ARAYUZ] Alıcı bilgileri ve dört ödeme senaryosu formu */}
      <form onSubmit={handleCheckoutSubmit} className="mt-4 space-y-3.5 border-t pt-4" style={{ borderColor: "var(--border-subtle)" }}>
        <div className="space-y-2.5">
          <label className="block">
            <span className="mb-1 block text-xs font-medium" style={{ color: "var(--text-secondary)" }}>
              Ad Soyad
            </span>
            <input
              type="text"
              required
              minLength={2}
              maxLength={120}
              value={buyerName}
              onChange={(e) => setBuyerName(e.target.value)}
              placeholder="Örn. Deniz Kaya"
              className="vp-input w-full px-3 py-2 text-sm"
            />
          </label>

          <label className="block">
            <span className="mb-1 block text-xs font-medium" style={{ color: "var(--text-secondary)" }}>
              E-posta
            </span>
            <input
              type="email"
              required
              maxLength={160}
              value={buyerEmail}
              onChange={(e) => setBuyerEmail(e.target.value)}
              placeholder="deniz@ornek.com"
              className="vp-input w-full px-3 py-2 text-sm"
            />
          </label>
        </div>

        <fieldset className="space-y-1.5">
          <legend className="mb-1.5 text-xs font-medium" style={{ color: "var(--text-secondary)" }}>
            Ödeme Senaryosu
          </legend>
          {SCENARIO_OPTIONS.map((option) => {
            const selected = scenario === option.value;
            return (
              <label
                key={option.value}
                className="flex cursor-pointer items-start gap-2.5 rounded-[6px] border px-3 py-2 transition-colors"
                style={{
                  backgroundColor: selected ? "var(--bg-elevated)" : "transparent",
                  borderColor: selected ? "var(--border-strong)" : "var(--border-subtle)",
                }}
              >
                <input
                  type="radio"
                  name="checkout-scenario"
                  value={option.value}
                  checked={selected}
                  onChange={() => setScenario(option.value)}
                  className="mt-0.5 accent-[#171717]"
                />
                <span className="block leading-snug">
                  <span className="block text-xs font-semibold" style={{ color: "var(--text-primary)" }}>
                    {option.label}
                  </span>
                  <span className="block text-[11px]" style={{ color: "var(--text-muted)" }}>
                    {option.hint}
                  </span>
                </span>
              </label>
            );
          })}
        </fieldset>

        {checkoutError && (
          <div
            className="rounded-[6px] border px-3 py-2 text-xs font-medium"
            style={{
              backgroundColor: "var(--status-error-bg)",
              borderColor: "var(--status-error)",
              color: "var(--status-error)",
            }}
            role="alert"
          >
            {checkoutError}
          </div>
        )}

        <button
          type="submit"
          disabled={lockedSeats.length === 0 || busy || submitting}
          className="vp-btn-accent w-full px-4 py-2.5 text-sm"
        >
          {submitting
            ? "İşleniyor..."
            : lockedSeats.length > 0
              ? `Ödemeyi Tamamla (${formatTL(totalAmount)})`
              : "Ödemeyi Tamamla"}
        </button>
      </form>

      {/* [ARAYUZ] Son ödeme işlemi özet kartı */}
      {lastResult && (
        <div
          className="mt-4 rounded-[8px] border p-3.5 text-xs"
          style={{
            backgroundColor:
              lastResult.status === "PAID"
                ? "var(--status-valid-bg)"
                : "var(--status-error-bg)",
            borderColor:
              lastResult.status === "PAID"
                ? "var(--status-valid)"
                : "var(--status-error)",
          }}
          role="status"
        >
          <div className="flex items-start gap-2">
            {lastResult.status === "PAID" ? (
              <CheckCircle2
                className="mt-0.5 h-4 w-4 shrink-0"
                style={{ color: "var(--status-valid)" }}
                aria-hidden="true"
              />
            ) : (
              <XCircle
                className="mt-0.5 h-4 w-4 shrink-0"
                style={{ color: "var(--status-error)" }}
                aria-hidden="true"
              />
            )}
            <div className="min-w-0 flex-1 space-y-1.5">
              <div className="font-semibold" style={{ color: "var(--text-primary)" }}>
                {lastResult.message}
              </div>

              {lastResult.status === "PAID" && lastResult.tickets.length > 0 && (
                <>
                  <div className="font-mono-num text-[11px]" style={{ color: "var(--text-secondary)" }}>
                    Biletler: {lastResult.tickets.map((t) => `${t.seat_code} (${t.ticket_code})`).join(", ")}
                  </div>
                  <div className="pt-1">
                    <button
                      type="button"
                      onClick={onGoToTickets}
                      className="vp-btn-accent inline-flex items-center gap-1.5 px-3 py-1.5 text-xs"
                    >
                      Biletlerime Git
                      <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  </div>
                </>
              )}

              {lastResult.status !== "PAID" && lastResult.released_seat_codes.length > 0 && (
                <div className="font-mono-num text-[11px]" style={{ color: "var(--text-secondary)" }}>
                  Serbest bırakılan koltuklar: {lastResult.released_seat_codes.join(", ")}
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </aside>
  );
}
