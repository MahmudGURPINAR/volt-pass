// Yapışkan üst gezinme çubuğu, marka logosu, SSE bağlantı göstergesi ve tema anahtarı.

import { Moon, Sun } from "lucide-react";

import type { StreamStatus, TabId, ThemeMode } from "../types";

interface HeaderProps {
  activeTab: TabId;
  onSelectTab: (tab: TabId) => void;
  theme: ThemeMode;
  onToggleTheme: () => void;
  streamStatus: StreamStatus;
  ticketsCount: number;
}

const NAV_TABS: ReadonlyArray<{ id: TabId; label: string }> = [
  { id: "events", label: "Etkinlikler" },
  { id: "tickets", label: "Biletlerim" },
  { id: "gate", label: "Kapı Kontrol" },
  { id: "operations", label: "Operasyon" },
];

export function Header({
  activeTab,
  onSelectTab,
  theme,
  onToggleTheme,
  streamStatus,
  ticketsCount,
}: HeaderProps) {
  const isLive = streamStatus === "connected";

  return (
    <header
      className="sticky top-0 z-30 border-b"
      style={{
        backgroundColor: "var(--bg-canvas)",
        borderColor: "var(--border-subtle)",
      }}
    >
      <div className="mx-auto flex h-16 max-w-[1400px] items-center justify-between gap-4 px-4 md:px-6">
        {/* [ARAYUZ] Marka logosu ve başlık alanı */}
        <button
          type="button"
          onClick={() => onSelectTab("events")}
          className="flex shrink-0 items-center gap-2.5 text-left"
          aria-label="VOLT PASS ana ekran"
        >
          <span
            className="flex h-8 w-8 items-center justify-center rounded-[6px]"
            style={{ backgroundColor: "var(--accent)", color: "var(--accent-fg)" }}
          >
            <svg
              width="20"
              height="20"
              viewBox="0 0 24 24"
              fill="none"
              xmlns="http://www.w3.org/2000/svg"
              aria-hidden="true"
            >
              <path
                d="M 20 7.5 V 6.5 A 1.5 1.5 0 0 0 18.5 5 H 4.5 A 1.5 1.5 0 0 0 3 6.5 V 9.8 A 2.2 2.2 0 0 1 3 14.2 V 17.5 A 1.5 1.5 0 0 0 4.5 19 H 18.5 A 1.5 1.5 0 0 0 20 17.5 V 16.5"
                stroke="currentColor"
                strokeWidth="1.8"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
              <path
                d="M 12.6 8.4 L 9.8 12.2 H 13.2 L 10.4 15.6"
                stroke="currentColor"
                strokeWidth="1.8"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
              <circle cx="20" cy="12" r="2" fill="currentColor" />
            </svg>
          </span>
          <span className="font-display text-[22px] font-bold leading-none tracking-tight">
            VOLT PASS
          </span>
        </button>

        {/* [ARAYUZ] Dört ana ekran sekmesi */}
        <nav
          aria-label="Ana gezinme"
          className="hidden items-center gap-1 md:flex"
        >
          {NAV_TABS.map((tab) => {
            const isActive = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => onSelectTab(tab.id)}
                className="relative inline-flex items-center gap-2 rounded-[6px] px-3.5 py-2 text-sm font-medium transition-colors"
                style={{
                  backgroundColor: isActive ? "var(--bg-elevated)" : "transparent",
                  color: isActive ? "var(--text-primary)" : "var(--text-secondary)",
                  border: isActive
                    ? "1px solid var(--border-strong)"
                    : "1px solid transparent",
                }}
              >
                <span>{tab.label}</span>
                {tab.id === "tickets" && ticketsCount > 0 && (
                  <span
                    className="font-mono-num rounded-[4px] border px-1.5 py-0.5 text-[11px] leading-none"
                    style={{
                      backgroundColor: "var(--bg-canvas)",
                      borderColor: "var(--border-strong)",
                      color: "var(--text-primary)",
                    }}
                  >
                    {ticketsCount}
                  </span>
                )}
              </button>
            );
          })}
        </nav>

        {/* [ARAYUZ] Canlı SSE durumu ve tek tıkla tema anahtarı */}
        <div className="flex shrink-0 items-center gap-2.5">
          <div
            className="flex items-center gap-2 rounded-[6px] border px-2.5 py-1.5 text-xs font-medium"
            style={{
              backgroundColor: "var(--bg-surface)",
              borderColor: "var(--border-subtle)",
              color: "var(--text-secondary)",
            }}
            title={isLive ? "Canlı SSE akışı bağlı" : "Canlı SSE bağlantısı kuruluyor"}
          >
            <span
              className="h-2 w-2 rounded-full"
              style={{
                backgroundColor: isLive ? "var(--status-valid)" : "var(--status-warn)",
              }}
              aria-hidden="true"
            />
            <span className="font-mono-num">
              {isLive ? "Canlı" : "Bağlanıyor"}
            </span>
          </div>

          <button
            type="button"
            onClick={onToggleTheme}
            className="vp-btn-secondary flex h-9 w-9 items-center justify-center"
            aria-label={theme === "dark" ? "Açık temaya geç" : "Koyu temaya geç"}
            title={theme === "dark" ? "Açık temaya geç" : "Koyu temaya geç"}
          >
            {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
          </button>
        </div>
      </div>

      {/* [ARAYUZ] Mobil ekranlar için yatay taşmasız dört sütunlu sekme şeridi */}
      <nav
        aria-label="Mobil gezinme"
        className="grid grid-cols-4 gap-1 border-t px-2 py-1.5 md:hidden"
        style={{ borderColor: "var(--border-subtle)" }}
      >
        {NAV_TABS.map((tab) => {
          const isActive = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => onSelectTab(tab.id)}
              className="flex min-w-0 items-center justify-center gap-1 rounded-[6px] px-1 py-1.5 text-xs font-medium"
              style={{
                backgroundColor: isActive ? "var(--bg-elevated)" : "transparent",
                color: isActive ? "var(--text-primary)" : "var(--text-secondary)",
                border: isActive
                  ? "1px solid var(--border-strong)"
                  : "1px solid transparent",
              }}
            >
              <span className="truncate">{tab.label}</span>
              {tab.id === "tickets" && ticketsCount > 0 && (
                <span
                  className="font-mono-num shrink-0 rounded-[4px] border px-1 py-0.5 text-[10px] leading-none"
                  style={{
                    backgroundColor: "var(--bg-canvas)",
                    borderColor: "var(--border-strong)",
                    color: "var(--text-primary)",
                  }}
                >
                  {ticketsCount}
                </span>
              )}
            </button>
          );
        })}
      </nav>
    </header>
  );
}
