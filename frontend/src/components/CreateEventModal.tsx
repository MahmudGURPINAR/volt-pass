// Yeni etkinlik ve salon koltuk düzeni oluşturma modalı.

import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { X } from "lucide-react";

import { ApiError, createEvent } from "../api";
import type { EventDetailResponse } from "../types";

interface CreateEventModalProps {
  open: boolean;
  onClose: () => void;
  onCreated: (event: EventDetailResponse) => void;
}

interface FormState {
  title: string;
  category: string;
  venue: string;
  eventDate: string;
  rowsCount: string;
  colsCount: string;
  vipPrice: string;
  standardPrice: string;
  balconyPrice: string;
}

const INITIAL_FORM: FormState = {
  title: "",
  category: "Konser",
  venue: "",
  eventDate: "2026-06-20 20:30",
  rowsCount: "6",
  colsCount: "10",
  vipPrice: "2200",
  standardPrice: "1350",
  balconyPrice: "750",
};

const CATEGORY_PRESETS = [
  "Konser",
  "Teknoloji Zirvesi",
  "Tiyatro",
  "Stand-up",
  "Festival",
];

export function CreateEventModal({ open, onClose, onCreated }: CreateEventModalProps) {
  const [form, setForm] = useState<FormState>(INITIAL_FORM);
  const [submitting, setSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  useEffect(() => {
    if (!open) {
      return;
    }
    setForm(INITIAL_FORM);
    setErrorMessage(null);
  }, [open]);

  useEffect(() => {
    if (!open) {
      return;
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !submitting) {
        onClose();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, submitting, onClose]);

  if (!open) {
    return null;
  }

  const parsedRows = Number.parseInt(form.rowsCount, 10);
  const parsedCols = Number.parseInt(form.colsCount, 10);
  const previewSeats =
    Number.isFinite(parsedRows) &&
    Number.isFinite(parsedCols) &&
    parsedRows >= 1 &&
    parsedRows <= 26 &&
    parsedCols >= 1 &&
    parsedCols <= 20
      ? parsedRows * parsedCols
      : null;

  // [IS-MANTIGI] Form alanları doğrulanır ve yeni etkinlik kaydedilir
  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setErrorMessage(null);

    const rows = Number.parseInt(form.rowsCount, 10);
    const cols = Number.parseInt(form.colsCount, 10);
    const vipPrice = Number.parseInt(form.vipPrice, 10);
    const standardPrice = Number.parseInt(form.standardPrice, 10);
    const balconyPrice = Number.parseInt(form.balconyPrice, 10);

    if (form.title.trim().length < 2) {
      setErrorMessage("Etkinlik başlığı en az 2 karakter olmalıdır.");
      return;
    }
    if (form.category.trim().length < 2) {
      setErrorMessage("Kategori en az 2 karakter olmalıdır.");
      return;
    }
    if (form.venue.trim().length < 2) {
      setErrorMessage("Mekan adı en az 2 karakter olmalıdır.");
      return;
    }
    if (form.eventDate.trim().length < 4) {
      setErrorMessage("Geçerli bir tarih ve saat girilmelidir.");
      return;
    }
    if (!Number.isInteger(rows) || rows < 1 || rows > 26) {
      setErrorMessage("Sıra sayısı 1 ile 26 arasında olmalıdır.");
      return;
    }
    if (!Number.isInteger(cols) || cols < 1 || cols > 20) {
      setErrorMessage("Sütun sayısı 1 ile 20 arasında olmalıdır.");
      return;
    }
    if (
      !Number.isInteger(vipPrice) ||
      vipPrice <= 0 ||
      !Number.isInteger(standardPrice) ||
      standardPrice <= 0 ||
      !Number.isInteger(balconyPrice) ||
      balconyPrice <= 0
    ) {
      setErrorMessage("Tüm kategori fiyatları sıfırdan büyük tam sayı olmalıdır.");
      return;
    }

    setSubmitting(true);
    try {
      const created = await createEvent({
        title: form.title.trim(),
        category: form.category.trim(),
        venue: form.venue.trim(),
        event_date: form.eventDate.trim(),
        rows_count: rows,
        cols_count: cols,
        vip_price: vipPrice,
        standard_price: standardPrice,
        balcony_price: balconyPrice,
      });
      onCreated(created);
      onClose();
    } catch (err) {
      if (err instanceof ApiError) {
        setErrorMessage(err.detail);
      } else {
        setErrorMessage("Etkinlik oluşturulurken beklenmeyen bir hata oluştu.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4"
      style={{ backgroundColor: "var(--overlay-bg)" }}
      role="dialog"
      aria-modal="true"
      aria-labelledby="create-event-title"
      onClick={() => {
        if (!submitting) {
          onClose();
        }
      }}
    >
      <div
        className="w-full max-w-xl rounded-[12px] border p-5 md:p-6"
        style={{
          backgroundColor: "var(--bg-surface)",
          borderColor: "var(--border-strong)",
        }}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-5 flex items-start justify-between gap-4 border-b pb-4" style={{ borderColor: "var(--border-subtle)" }}>
          <div>
            <h2 id="create-event-title" className="font-display text-2xl font-bold leading-none">
              Yeni Etkinlik Ekle
            </h2>
            <p className="mt-1.5 text-xs" style={{ color: "var(--text-secondary)" }}>
              Salon boyutunu ve kademe fiyatlarını belirleyin; koltuk haritası otomatik üretilir.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={submitting}
            className="vp-btn-secondary flex h-8 w-8 items-center justify-center"
            aria-label="Kapat"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2">
            <label className="block sm:col-span-2">
              <span className="mb-1.5 block text-xs font-medium" style={{ color: "var(--text-secondary)" }}>
                Etkinlik Başlığı
              </span>
              <input
                type="text"
                required
                minLength={2}
                maxLength={120}
                value={form.title}
                onChange={(e) => setForm((prev) => ({ ...prev, title: e.target.value }))}
                placeholder="Örn. Boğaz Caz Gecesi"
                className="vp-input w-full px-3 py-2 text-sm"
              />
            </label>

            <label className="block">
              <span className="mb-1.5 block text-xs font-medium" style={{ color: "var(--text-secondary)" }}>
                Kategori
              </span>
              <input
                type="text"
                list="vp-category-presets"
                required
                minLength={2}
                maxLength={60}
                value={form.category}
                onChange={(e) => setForm((prev) => ({ ...prev, category: e.target.value }))}
                placeholder="Konser, Tiyatro..."
                className="vp-input w-full px-3 py-2 text-sm"
              />
              <datalist id="vp-category-presets">
                {CATEGORY_PRESETS.map((item) => (
                  <option key={item} value={item} />
                ))}
              </datalist>
            </label>

            <label className="block">
              <span className="mb-1.5 block text-xs font-medium" style={{ color: "var(--text-secondary)" }}>
                Tarih ve Saat
              </span>
              <input
                type="text"
                required
                minLength={4}
                maxLength={40}
                value={form.eventDate}
                onChange={(e) => setForm((prev) => ({ ...prev, eventDate: e.target.value }))}
                placeholder="2026-06-20 20:30"
                className="vp-input font-mono-num w-full px-3 py-2 text-sm"
              />
            </label>

            <label className="block sm:col-span-2">
              <span className="mb-1.5 block text-xs font-medium" style={{ color: "var(--text-secondary)" }}>
                Mekan
              </span>
              <input
                type="text"
                required
                minLength={2}
                maxLength={120}
                value={form.venue}
                onChange={(e) => setForm((prev) => ({ ...prev, venue: e.target.value }))}
                placeholder="Örn. Zorlu PSM Turkcell Sahnesi"
                className="vp-input w-full px-3 py-2 text-sm"
              />
            </label>
          </div>

          <div
            className="rounded-[8px] border p-3.5"
            style={{
              backgroundColor: "var(--bg-elevated)",
              borderColor: "var(--border-subtle)",
            }}
          >
            <div className="mb-3 flex items-center justify-between">
              <span className="text-xs font-medium" style={{ color: "var(--text-secondary)" }}>
                Salon Düzeni
              </span>
              <span className="font-mono-num text-xs" style={{ color: "var(--text-primary)" }}>
                {previewSeats !== null ? `Toplam ${previewSeats} koltuk` : "Geçersiz boyut"}
              </span>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <label className="block">
                <span className="mb-1 block text-xs" style={{ color: "var(--text-secondary)" }}>
                  Sıra Sayısı (1–26)
                </span>
                <input
                  type="number"
                  min={1}
                  max={26}
                  required
                  value={form.rowsCount}
                  onChange={(e) => setForm((prev) => ({ ...prev, rowsCount: e.target.value }))}
                  className="vp-input font-mono-num w-full px-3 py-2 text-sm"
                />
              </label>

              <label className="block">
                <span className="mb-1 block text-xs" style={{ color: "var(--text-secondary)" }}>
                  Sütun Sayısı (1–20)
                </span>
                <input
                  type="number"
                  min={1}
                  max={20}
                  required
                  value={form.colsCount}
                  onChange={(e) => setForm((prev) => ({ ...prev, colsCount: e.target.value }))}
                  className="vp-input font-mono-num w-full px-3 py-2 text-sm"
                />
              </label>
            </div>
          </div>

          <div className="grid grid-cols-3 gap-3">
            <label className="block">
              <span className="mb-1.5 block text-xs font-medium" style={{ color: "var(--text-secondary)" }}>
                VIP (TL)
              </span>
              <input
                type="number"
                min={1}
                required
                value={form.vipPrice}
                onChange={(e) => setForm((prev) => ({ ...prev, vipPrice: e.target.value }))}
                className="vp-input font-mono-num w-full px-3 py-2 text-sm"
              />
            </label>

            <label className="block">
              <span className="mb-1.5 block text-xs font-medium" style={{ color: "var(--text-secondary)" }}>
                Standart (TL)
              </span>
              <input
                type="number"
                min={1}
                required
                value={form.standardPrice}
                onChange={(e) => setForm((prev) => ({ ...prev, standardPrice: e.target.value }))}
                className="vp-input font-mono-num w-full px-3 py-2 text-sm"
              />
            </label>

            <label className="block">
              <span className="mb-1.5 block text-xs font-medium" style={{ color: "var(--text-secondary)" }}>
                Balkon (TL)
              </span>
              <input
                type="number"
                min={1}
                required
                value={form.balconyPrice}
                onChange={(e) => setForm((prev) => ({ ...prev, balconyPrice: e.target.value }))}
                className="vp-input font-mono-num w-full px-3 py-2 text-sm"
              />
            </label>
          </div>

          {errorMessage && (
            <div
              className="rounded-[6px] border px-3 py-2 text-xs font-medium"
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

          <div className="flex items-center justify-end gap-2.5 pt-2">
            <button
              type="button"
              onClick={onClose}
              disabled={submitting}
              className="vp-btn-secondary px-4 py-2 text-sm font-medium"
            >
              Vazgeç
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="vp-btn-accent px-4 py-2 text-sm"
            >
              {submitting ? "Oluşturuluyor..." : "Etkinliği Oluştur"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
