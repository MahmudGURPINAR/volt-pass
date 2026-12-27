// Ana uygulama kabuğu, tema yönetimi, sekme geçişi ve paylaşılan canlı SSE bağlantısı.

import { useCallback, useEffect, useState } from "react";

import { listTickets, subscribeEventStream } from "./api";
import { Header } from "./components/Header";
import { EventsPage } from "./pages/EventsPage";
import { GatePage } from "./pages/GatePage";
import { TicketsPage } from "./pages/TicketsPage";
import type { StreamEvent, StreamStatus, TabId, ThemeMode } from "./types";

const THEME_STORAGE_KEY = "volt_pass_theme";

function readInitialTheme(): ThemeMode {
  try {
    const saved = window.localStorage.getItem(THEME_STORAGE_KEY);
    if (saved === "light" || saved === "dark") {
      return saved;
    }
  } catch {
    return "dark";
  }
  return "dark";
}

export function App() {
  const [theme, setTheme] = useState<ThemeMode>(readInitialTheme);
  const [activeTab, setActiveTab] = useState<TabId>("events");
  const [streamStatus, setStreamStatus] = useState<StreamStatus>("connecting");
  const [lastStreamEvent, setLastStreamEvent] = useState<StreamEvent | null>(null);
  const [streamVersion, setStreamVersion] = useState<number>(0);
  const [ticketsCount, setTicketsCount] = useState<number>(0);
  const [pendingGatePayload, setPendingGatePayload] = useState<string | null>(null);

  const refreshTicketsCount = useCallback(async () => {
    try {
      const items = await listTickets();
      setTicketsCount(items.length);
    } catch {
      // Başlangıç yüklemesi başarısızsa mevcut sayaç korunur
    }
  }, []);

  // [ARAYUZ] Tema seçimi belge köküne ve yerel depolamaya uygulanır
  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch {
      // Depolama kapalıysa bellek içi tema ile devam edilir
    }
  }, [theme]);

  // [IS-MANTIGI] Uygulama boyunca tek paylaşılan SSE akışı açık tutulur
  useEffect(() => {
    const unsubscribe = subscribeEventStream(
      (event) => {
        setLastStreamEvent(event);
        setStreamVersion((count) => count + 1);
      },
      (status) => {
        setStreamStatus(status);
      },
    );
    return unsubscribe;
  }, []);

  useEffect(() => {
    void refreshTicketsCount();
  }, [refreshTicketsCount]);

  // [IS-MANTIGI] Üst çubuktaki bilet sayacı SSE olaylarıyla eşzamanlı güncellenir
  useEffect(() => {
    if (!lastStreamEvent || streamVersion === 0) {
      return;
    }
    if (
      lastStreamEvent.type === "tickets_updated" ||
      lastStreamEvent.type === "demo_reset" ||
      lastStreamEvent.type === "event_deleted"
    ) {
      void refreshTicketsCount();
    }
  }, [lastStreamEvent, streamVersion, refreshTicketsCount]);

  function handleToggleTheme() {
    setTheme((prev) => (prev === "dark" ? "light" : "dark"));
  }

  // [IS-MANTIGI] Seçilen biletin QR metni kapı kontrol ekranına aktarılır
  const handleSendToGate = useCallback((qrPayload: string) => {
    setPendingGatePayload(qrPayload);
    setActiveTab("gate");
  }, []);

  const handleConsumePendingGatePayload = useCallback(() => {
    setPendingGatePayload(null);
  }, []);

  return (
    <div className="min-h-screen" style={{ backgroundColor: "var(--bg-canvas)" }}>
      <Header
        activeTab={activeTab}
        onSelectTab={setActiveTab}
        theme={theme}
        onToggleTheme={handleToggleTheme}
        streamStatus={streamStatus}
        ticketsCount={ticketsCount}
      />

      <main className="mx-auto max-w-[1400px] px-4 py-6 md:px-6">
        {activeTab === "events" && (
          <EventsPage
            lastStreamEvent={lastStreamEvent}
            streamVersion={streamVersion}
            onGoToTickets={() => setActiveTab("tickets")}
          />
        )}

        {activeTab === "tickets" && (
          <TicketsPage
            lastStreamEvent={lastStreamEvent}
            streamVersion={streamVersion}
            onSendToGate={handleSendToGate}
            onGoToEvents={() => setActiveTab("events")}
            onTicketsChanged={setTicketsCount}
          />
        )}

        {activeTab === "gate" && (
          <GatePage
            lastStreamEvent={lastStreamEvent}
            streamVersion={streamVersion}
            pendingPayload={pendingGatePayload}
            onConsumePendingPayload={handleConsumePendingGatePayload}
          />
        )}

        {activeTab === "operations" && (
          <section className="vp-card mx-auto max-w-2xl p-6 md:p-8">
            <h1 className="font-display text-2xl font-bold">Operasyon</h1>
            <p className="mt-2 text-sm" style={{ color: "var(--text-secondary)" }}>
              Canlı doluluk metrikleri, durum geçiş günlüğü ve paralel yarış testi bu sekmede açılacaktır.
            </p>
          </section>
        )}
      </main>
    </div>
  );
}
