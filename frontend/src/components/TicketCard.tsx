// Koyu ve açık temada yüksek kontrastlı beyaz dijital geçiş kartı bileşeni.

import { useState } from "react";
import { Download, RotateCcw, ScanLine } from "lucide-react";

import { formatEventDate, resolveApiUrl } from "../api";
import type { TicketResponse } from "../types";

interface TicketCardProps {
  ticket: TicketResponse;
  cancelling: boolean;
  onSendToGate: (qrPayload: string) => void;
  onCancelTicket: (ticketCode: string) => Promise<void>;
}

const CATEGORY_META: Record<string, { label: string; gate: string }> = {
  VIP: { label: "VIP", gate: "Kapı A" },
  STANDARD: { label: "Standart", gate: "Kapı B" },
  BALCONY: { label: "Balkon", gate: "Kapı C" },
};

const STATUS_META: Record<string, { label: string; dotColor: string }> = {
  VALID: { label: "GEÇERLİ", dotColor: "#22C55E" },
  CHECKED_IN: { label: "GİRİŞ YAPILDI", dotColor: "#22C55E" },
  CANCELLED: { label: "İPTAL EDİLDİ", dotColor: "#EF4444" },
};

function formatTL(amount: number): string {
  return `${new Intl.NumberFormat("tr-TR").format(amount)} TL`;
}

function formatTimestamp(iso: string | null): string | null {
  if (!iso) {
    return null;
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

export function TicketCard({
  ticket,
  cancelling,
  onSendToGate,
  onCancelTicket,
}: TicketCardProps) {
  const [confirmingCancel, setConfirmingCancel] = useState(false);

  const categoryInfo = CATEGORY_META[ticket.category] ?? {
    label: ticket.category,
    gate: "Ana Kapı",
  };
  const statusInfo = STATUS_META[ticket.status] ?? {
    label: ticket.status,
    dotColor: "#737373",
  };
  const isCancelDisabled =
    cancelling || ticket.status === "CANCELLED" || ticket.status === "CHECKED_IN";
  const qrSvgUrl = resolveApiUrl(ticket.qr_svg_url);
  const checkedInFormatted = formatTimestamp(ticket.checked_in_at);
  const cancelledFormatted = formatTimestamp(ticket.cancelled_at);

  async function handleDownloadSvg() {
    try {
      const response = await fetch(qrSvgUrl);
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }
      const blob = await response.blob();
      const objectUrl = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = objectUrl;
      link.download = `${ticket.ticket_code}.svg`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(objectUrl);
    } catch {
      const link = document.createElement("a");
      link.href = qrSvgUrl;
      link.download = `${ticket.ticket_code}.svg`;
      document.body.appendChild(link);
      link.click();
      link.remove();
    }
  }

  async function handleConfirmCancel() {
    await onCancelTicket(ticket.ticket_code);
    setConfirmingCancel(false);
  }

  return (
    <article
      className="flex overflow-hidden rounded-[8px] border border-[#E5E5E5] bg-[#FFFFFF] text-[#0A0A0A]"
      aria-label={`Dijital bilet ${ticket.ticket_code}`}
    >
      <div className="w-2 shrink-0 bg-[#DDFC1A]" aria-hidden="true" />

      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[#E5E5E5] px-4 py-3.5 md:px-5">
          <div className="min-w-0 flex-1">
            <div className="font-mono-num text-[11px] uppercase tracking-wider text-[#525252]">
              {ticket.event_category}
            </div>
            <h2 className="font-display mt-0.5 truncate text-2xl font-bold leading-tight text-[#0A0A0A]">
              {ticket.event_title}
            </h2>
            <p className="mt-1 text-xs text-[#525252]">
              {ticket.venue} •{" "}
              <span className="font-mono-num">{formatEventDate(ticket.event_date)}</span>
            </p>
          </div>

          <div className="inline-flex shrink-0 items-center gap-2 rounded-[6px] border border-[#E5E5E5] bg-[#FAFAFA] px-2.5 py-1 text-[11px] font-semibold text-[#0A0A0A]">
            <span
              className="h-2 w-2 rounded-full"
              style={{ backgroundColor: statusInfo.dotColor }}
              aria-hidden="true"
            />
            <span className="font-mono-num tracking-wide">{statusInfo.label}</span>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-4 px-4 py-4 sm:grid-cols-[minmax(0,1fr)_156px] md:px-5">
          <dl className="grid grid-cols-2 gap-x-4 gap-y-3 text-xs">
            <div>
              <dt className="font-mono-num text-[10px] uppercase tracking-wider text-[#737373]">
                Bölüm / Kapı
              </dt>
              <dd className="mt-0.5 font-semibold text-[#0A0A0A]">
                {categoryInfo.label} · {categoryInfo.gate}
              </dd>
            </div>

            <div>
              <dt className="font-mono-num text-[10px] uppercase tracking-wider text-[#737373]">
                Sıra / Koltuk
              </dt>
              <dd className="font-mono-num mt-0.5 font-semibold text-[#0A0A0A]">
                Sıra {ticket.row_label} · {ticket.seat_code}
              </dd>
            </div>

            <div>
              <dt className="font-mono-num text-[10px] uppercase tracking-wider text-[#737373]">
                Bilet Kodu
              </dt>
              <dd className="font-mono-num mt-0.5 font-semibold text-[#0A0A0A]">
                {ticket.ticket_code}
              </dd>
            </div>

            <div>
              <dt className="font-mono-num text-[10px] uppercase tracking-wider text-[#737373]">
                Ücret (TL)
              </dt>
              <dd className="font-mono-num mt-0.5 font-semibold text-[#0A0A0A]">
                {formatTL(ticket.price)}
              </dd>
            </div>

            <div className="col-span-2">
              <dt className="font-mono-num text-[10px] uppercase tracking-wider text-[#737373]">
                Alıcı
              </dt>
              <dd className="mt-0.5 truncate text-[#0A0A0A]">
                <span className="font-semibold">{ticket.buyer_name}</span>
                <span className="ml-2 text-[#525252]">{ticket.buyer_email}</span>
              </dd>
            </div>

            {checkedInFormatted && (
              <div className="col-span-2">
                <dt className="font-mono-num text-[10px] uppercase tracking-wider text-[#737373]">
                  Kapı Giriş Zamanı
                </dt>
                <dd className="font-mono-num mt-0.5 font-medium text-[#15803D]">
                  {checkedInFormatted}
                </dd>
              </div>
            )}

            {cancelledFormatted && (
              <div className="col-span-2">
                <dt className="font-mono-num text-[10px] uppercase tracking-wider text-[#737373]">
                  İptal Zamanı
                </dt>
                <dd className="font-mono-num mt-0.5 font-medium text-[#DC2626]">
                  {cancelledFormatted}
                </dd>
              </div>
            )}
          </dl>

          <div className="flex flex-col items-center justify-center rounded-[6px] border border-[#E5E5E5] bg-[#FFFFFF] p-2.5">
            <img
              src={qrSvgUrl}
              alt={`QR ${ticket.ticket_code}`}
              loading="lazy"
              className={`h-32 w-32 object-contain ${
                ticket.status === "CANCELLED" ? "opacity-40" : ""
              }`}
            />
            <span className="font-mono-num mt-1.5 text-[10px] tracking-wider text-[#525252]">
              {ticket.ticket_code}
            </span>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#E5E5E5] bg-[#FAFAFA] px-4 py-3 md:px-5">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void handleDownloadSvg()}
              className="inline-flex items-center gap-1.5 rounded-[6px] border border-[#D4D4D4] bg-[#FFFFFF] px-3 py-1.5 text-xs font-medium text-[#0A0A0A] transition-colors hover:bg-[#F5F5F5]"
            >
              <Download className="h-3.5 w-3.5" aria-hidden="true" />
              QR İndir (SVG)
            </button>

            <button
              type="button"
              onClick={() => onSendToGate(ticket.qr_payload)}
              className="inline-flex items-center gap-1.5 rounded-[6px] border border-[#DDFC1A] bg-[#DDFC1A] px-3 py-1.5 text-xs font-semibold text-[#0A0A0A] transition-colors hover:bg-[#cde914]"
            >
              <ScanLine className="h-3.5 w-3.5" aria-hidden="true" />
              Kapı Kontrolüne Gönder
            </button>
          </div>

          {!confirmingCancel ? (
            <button
              type="button"
              disabled={isCancelDisabled}
              onClick={() => setConfirmingCancel(true)}
              className="inline-flex items-center gap-1.5 rounded-[6px] border border-[#D4D4D4] bg-[#FFFFFF] px-3 py-1.5 text-xs font-medium text-[#525252] transition-colors hover:border-[#EF4444] hover:text-[#DC2626] disabled:cursor-not-allowed disabled:opacity-45"
            >
              <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
              Bileti İptal/İade Et
            </button>
          ) : (
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                disabled={cancelling}
                onClick={() => void handleConfirmCancel()}
                className="rounded-[6px] border border-[#EF4444] bg-[#EF4444] px-2.5 py-1.5 text-xs font-semibold text-[#FFFFFF] transition-opacity disabled:opacity-50"
              >
                {cancelling ? "İptal ediliyor..." : "İptali Onayla"}
              </button>
              <button
                type="button"
                disabled={cancelling}
                onClick={() => setConfirmingCancel(false)}
                className="rounded-[6px] border border-[#D4D4D4] bg-[#FFFFFF] px-2.5 py-1.5 text-xs font-medium text-[#0A0A0A]"
              >
                Vazgeç
              </button>
            </div>
          )}
        </div>
      </div>
    </article>
  );
}
