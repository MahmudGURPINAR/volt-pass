// React kök bağlama noktası ve genel stil girişi.

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { App } from "./App";
import "./index.css";

const rootElement = document.getElementById("root");
if (!rootElement) {
  throw new Error("Kök HTML öğesi (#root) bulunamadı.");
}

// [ARAYUZ] Uygulama StrictMode içinde belgeye bağlanır
createRoot(rootElement).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
