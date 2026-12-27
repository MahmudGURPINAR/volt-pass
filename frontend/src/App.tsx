// Ana uygulama kabuğu, tema yönetimi, sekme geçişi ve paylaşılan canlı SSE bağlantısı.

import { useEffect, useState } from "react";

import { subscribeEventStream } from "./api";
import { Header } from "./components/Header";
import { EventsPage } from "./pages/EventsPage";
import type { StreamEvent, StreamStatus, TabId, ThemeMode } from "./types";

const THEME_STORAGE_KEY = "volt_pass_theme";

const UPCOMING_SCREENS: Record<Exclude<TabId, "events">, { title: string; description: string }> = {
  tickets: {
    title: "Biletlerim",
    description: "Dijital geçiş kartları, SVG QR indirme ve bilet iptal görünümü bu sekmede açılacaktır.",
  },
  gate: {
    title: "Kapı Kontrol",
    description: "QR doğrulama terminali ve canlı kapı denetim günlüğü bu sekmede açılacaktır.",
  },
  operations: {
    title: "Operasyon",
    description: "Canlı doluluk metrikleri, durum geçiş günlüğü ve paralel yarış testi bu sekmede açılacaktır.",
  },
};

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

  function handleToggleTheme() {
    setTheme((prev) => (prev === "dark" ? "light" : "dark"));
  }

  return (
    <div className="min-h-screen" style={{ backgroundColor: "var(--bg-canvas)" }}>
      <Header
        activeTab={activeTab}
        onSelectTab={setActiveTab}
        theme={theme}
        onToggleTheme={handleToggleTheme}
        streamStatus={streamStatus}
      />

      <main className="mx-auto max-w-[1400px] px-4 py-6 md:px-6">
        {activeTab === "events" ? (
          <EventsPage
            lastStreamEvent={lastStreamEvent}
            streamVersion={streamVersion}
            onGoToTickets={() => setActiveTab("tickets")}
          />
        ) : (
          <section className="vp-card mx-auto max-w-2xl p-6 md:p-8">
            <h1 className="font-display text-2xl font-bold">
              {UPCOMING_SCREENS[activeTab].title}
            </h1>
            <p className="mt-2 text-sm" style={{ color: "var(--text-secondary)" }}>
              {UPCOMING_SCREENS[activeTab].description}
            </p>
          </section>
        )}
      </main>
    </div>
  );
}
