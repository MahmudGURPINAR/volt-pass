// Kategorili salon koltuk ızgarası, sahne göstergesi ve dört durumlu seçim etkileşimi.

import { useMemo } from "react";
import { AlertTriangle, Calendar, MapPin } from "lucide-react";

import { formatEventDate } from "../api";
import type { EventDetailResponse, SeatResponse } from "../types";

export interface GridFeedback {
  tone: "error" | "warn" | "info";
  text: string;
}

interface SeatGridProps {
  event: EventDetailResponse;
  activeLockToken: string | null;
  lockedSeatCount: number;
  maxSeats: number;
  pendingSeatId: number | null;
  feedback: GridFeedback | null;
  onSeatClick: (seat: SeatResponse) => void;
}

interface SeatRowGroup {
  rowLabel: string;
  category: string;
  price: number;
  seats: SeatResponse[];
}

interface CategorySection {
  category: string;
  label: string;
  price: number;
  rows: SeatRowGroup[];
}

const CATEGORY_LABELS: Record<string, string> = {
  VIP: "VIP",
  STANDARD: "Standart",
  BALCONY: "Balkon",
};

function formatTL(amount: number): string {
  return `${new Intl.NumberFormat("tr-TR").format(amount)} TL`;
}

export function SeatGrid({
  event,
  activeLockToken,
  lockedSeatCount,
  maxSeats,
  pendingSeatId,
  feedback,
  onSeatClick,
}: SeatGridProps) {
  // [IS-MANTIGI] Koltuklar kategori ve sıra etiketi düzeninde gruplanır
  const sections = useMemo<CategorySection[]>(() => {
    const rowMap = new Map<string, SeatRowGroup>();

    for (const seat of event.seats) {
      const existing = rowMap.get(seat.row_label);
      if (existing) {
        existing.seats.push(seat);
      } else {
        rowMap.set(seat.row_label, {
          rowLabel: seat.row_label,
          category: seat.category,
          price: seat.price,
          seats: [seat],
        });
      }
    }

    const sortedRows = Array.from(rowMap.values()).sort((a, b) =>
      a.rowLabel.localeCompare(b.rowLabel, "en"),
    );
    for (const row of sortedRows) {
      row.seats.sort((a, b) => a.seat_number - b.seat_number);
    }

    const grouped: CategorySection[] = [];
    for (const row of sortedRows) {
      const last = grouped[grouped.length - 1];
      if (last && last.category === row.category) {
        last.rows.push(row);
      } else {
        grouped.push({
          category: row.category,
          label: CATEGORY_LABELS[row.category] ?? row.category,
          price: row.price,
          rows: [row],
        });
      }
    }

    return grouped;
  }, [event.seats]);

  return (
    <section className="vp-card p-4 md:p-5" aria-label="Salon koltuk haritası">
      {/* [ARAYUZ] Etkinlik üst bilgisi ve dört durumlu koltuk açıklaması */}
      <div
        className="mb-4 flex flex-col gap-3 border-b pb-4 sm:flex-row sm:items-end sm:justify-between"
        style={{ borderColor: "var(--border-subtle)" }}
      >
        <div>
          <div className="font-mono-num text-[11px] uppercase tracking-wider" style={{ color: "var(--text-muted)" }}>
            {event.category}
          </div>
          <h2 className="font-display mt-0.5 text-2xl font-bold leading-tight md:text-[28px]">
            {event.title}
          </h2>
          <div className="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs" style={{ color: "var(--text-secondary)" }}>
            <span className="inline-flex items-center gap-1.5">
              <MapPin className="h-3.5 w-3.5" aria-hidden="true" />
              {event.venue}
            </span>
            <span className="font-mono-num inline-flex items-center gap-1.5">
              <Calendar className="h-3.5 w-3.5" aria-hidden="true" />
              {formatEventDate(event.event_date)}
            </span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3 text-xs" style={{ color: "var(--text-secondary)" }}>
          <span className="inline-flex items-center gap-1.5">
            <span
              className="h-3.5 w-3.5 rounded-[4px] border"
              style={{
                backgroundColor: "var(--bg-elevated)",
                borderColor: "var(--border-strong)",
              }}
              aria-hidden="true"
            />
            Boş
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span
              className="h-3.5 w-3.5 rounded-[4px] border"
              style={{
                backgroundColor: "var(--accent)",
                borderColor: "var(--accent)",
              }}
              aria-hidden="true"
            />
            Seçili
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span
              className="h-3.5 w-3.5 rounded-[4px] border"
              style={{
                backgroundColor: "var(--status-warn-bg)",
                borderColor: "var(--status-warn)",
              }}
              aria-hidden="true"
            />
            Kilitli
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span
              className="h-3.5 w-3.5 rounded-[4px] border"
              style={{
                backgroundColor: "var(--seat-sold-bg)",
                borderColor: "var(--border-subtle)",
              }}
              aria-hidden="true"
            />
            Satıldı
          </span>
        </div>
      </div>

      {feedback && (
        <div
          className="mb-4 flex items-start gap-2 rounded-[6px] border px-3 py-2.5 text-xs font-medium"
          style={{
            backgroundColor:
              feedback.tone === "error"
                ? "var(--status-error-bg)"
                : feedback.tone === "warn"
                  ? "var(--status-warn-bg)"
                  : "var(--bg-elevated)",
            borderColor:
              feedback.tone === "error"
                ? "var(--status-error)"
                : feedback.tone === "warn"
                  ? "var(--status-warn)"
                  : "var(--border-strong)",
            color:
              feedback.tone === "error"
                ? "var(--status-error)"
                : feedback.tone === "warn"
                  ? "var(--status-warn)"
                  : "var(--text-primary)",
          }}
          role="status"
        >
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span>{feedback.text}</span>
        </div>
      )}

      {/* [ARAYUZ] Sahne konum şeridi */}
      <div
        className="mb-5 flex h-9 items-center justify-center rounded-[6px] border"
        style={{
          backgroundColor: "var(--bg-elevated)",
          borderColor: "var(--border-strong)",
        }}
      >
        <span
          className="font-mono-num text-[11px] font-semibold tracking-[0.28em]"
          style={{ color: "var(--text-secondary)" }}
        >
          SAHNE
        </span>
      </div>

      {/* [ARAYUZ] Kademeli sıra ve sütun koltuk haritası */}
      <div className="space-y-5 overflow-x-auto pb-1">
        {sections.map((section) => (
          <div key={section.category}>
            <div className="mb-2 flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="font-display text-sm font-bold tracking-wide">
                  {section.label}
                </span>
                <span
                  className="font-mono-num text-xs"
                  style={{ color: "var(--text-secondary)" }}
                >
                  {formatTL(section.price)}
                </span>
              </div>
              <span
                className="font-mono-num text-[11px]"
                style={{ color: "var(--text-muted)" }}
              >
                {section.rows.length} sıra
              </span>
            </div>

            <div className="space-y-1.5">
              {section.rows.map((row) => (
                <div key={row.rowLabel} className="flex items-center gap-2">
                  <span
                    className="font-mono-num w-6 shrink-0 text-center text-xs font-semibold"
                    style={{ color: "var(--text-muted)" }}
                  >
                    {row.rowLabel}
                  </span>

                  <div
                    className="grid flex-1 gap-1.5"
                    style={{
                      gridTemplateColumns: `repeat(${event.cols_count}, minmax(40px, 1fr))`,
                    }}
                  >
                    {row.seats.map((seat) => {
                      const isOwnLocked =
                        seat.status === "LOCKED" &&
                        activeLockToken !== null &&
                        seat.lock_token === activeLockToken;
                      const isOtherLocked = seat.status === "LOCKED" && !isOwnLocked;
                      const isSold = seat.status === "SOLD";
                      const isPending = pendingSeatId === seat.id;
                      const isDisabled = isSold || isOtherLocked || isPending;

                      let backgroundColor = "var(--bg-elevated)";
                      let borderColor = "var(--border-subtle)";
                      let textColor = "var(--text-primary)";

                      if (isOwnLocked) {
                        backgroundColor = "var(--accent)";
                        borderColor = "var(--accent)";
                        textColor = "var(--accent-fg)";
                      } else if (isOtherLocked) {
                        backgroundColor = "var(--status-warn-bg)";
                        borderColor = "var(--status-warn)";
                        textColor = "var(--status-warn)";
                      } else if (isSold) {
                        backgroundColor = "var(--seat-sold-bg)";
                        borderColor = "var(--border-subtle)";
                        textColor = "var(--seat-sold-text)";
                      }

                      const stateLabel = isOwnLocked
                        ? "Seçili (Bırakmak için tıklayın)"
                        : isOtherLocked
                          ? "Başka kullanıcı tarafından kilitli"
                          : isSold
                            ? "Satıldı"
                            : lockedSeatCount >= maxSeats
                              ? `Boş (Sepet üst sınırı ${maxSeats} koltuk)`
                              : `Boş (${formatTL(seat.price)})`;

                      return (
                        <button
                          key={seat.id}
                          type="button"
                          disabled={isDisabled}
                          onClick={() => onSeatClick(seat)}
                          title={`${seat.seat_code} • ${CATEGORY_LABELS[seat.category] ?? seat.category} • ${stateLabel}`}
                          aria-label={`${seat.seat_code} ${stateLabel}`}
                          aria-pressed={isOwnLocked}
                          className={`font-mono-num flex h-9 items-center justify-center rounded-[6px] border text-xs transition-colors ${
                            isOwnLocked ? "font-semibold" : "font-medium"
                          } ${isSold ? "line-through" : ""} ${
                            !isDisabled && !isOwnLocked
                              ? "hover:border-[var(--border-strong)] hover:bg-[var(--bg-hover)]"
                              : ""
                          }`}
                          style={{
                            backgroundColor,
                            borderColor,
                            color: textColor,
                            opacity: isPending ? 0.6 : 1,
                            cursor: isDisabled ? "not-allowed" : "pointer",
                          }}
                        >
                          {seat.seat_code}
                        </button>
                      );
                    })}
                  </div>
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
