// Pasif-güvenli gerçek kamera QR tarayıcı bileşeni (jsQR ile yerel çerçeve çözümü).

import { useCallback, useEffect, useRef, useState } from "react";
import jsQR from "jsqr";
import { Camera, CameraOff } from "lucide-react";

interface WebcamQrScannerProps {
  onDetected: (payload: string) => void;
  busy?: boolean;
}

type CameraState = "idle" | "starting" | "active" | "unavailable";

const FRAME_INTERVAL_MS = 250;
const DUPLICATE_DEBOUNCE_MS = 2500;

function hasCameraApi(): boolean {
  try {
    return (
      typeof navigator !== "undefined" &&
      Boolean(navigator.mediaDevices) &&
      typeof navigator.mediaDevices.getUserMedia === "function"
    );
  } catch {
    return false;
  }
}

export function WebcamQrScanner({ onDetected, busy = false }: WebcamQrScannerProps) {
  const [cameraState, setCameraState] = useState<CameraState>("idle");
  const [lastScannedPreview, setLastScannedPreview] = useState<string | null>(null);

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const rafRef = useRef<number | null>(null);
  const lastFrameAtRef = useRef<number>(0);
  const lastDecodedRef = useRef<{ value: string; at: number } | null>(null);
  const busyRef = useRef<boolean>(busy);
  const onDetectedRef = useRef(onDetected);

  busyRef.current = busy;
  onDetectedRef.current = onDetected;

  // [IS-MANTIGI] Tüm kamera akış izleri ve tarama döngüsü güvenle kapatılır
  const stopCamera = useCallback((nextState: CameraState = "idle") => {
    if (rafRef.current !== null) {
      window.cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
    if (streamRef.current) {
      for (const track of streamRef.current.getTracks()) {
        track.stop();
      }
      streamRef.current = null;
    }
    if (videoRef.current) {
      videoRef.current.srcObject = null;
    }
    setCameraState(nextState);
  }, []);

  useEffect(() => {
    return () => {
      stopCamera("idle");
    };
  }, [stopCamera]);

  const scheduleScanLoop = useCallback(() => {
    const tick = (now: number) => {
      if (!streamRef.current) {
        return;
      }

      if (now - lastFrameAtRef.current >= FRAME_INTERVAL_MS && !busyRef.current) {
        lastFrameAtRef.current = now;
        const video = videoRef.current;
        const canvas = canvasRef.current;

        if (video && canvas && video.readyState >= HTMLMediaElement.HAVE_CURRENT_DATA) {
          const width = video.videoWidth;
          const height = video.videoHeight;
          if (width > 0 && height > 0) {
            if (canvas.width !== width || canvas.height !== height) {
              canvas.width = width;
              canvas.height = height;
            }
            const context = canvas.getContext("2d", { willReadFrequently: true });
            if (context) {
              context.drawImage(video, 0, 0, width, height);
              const imageData = context.getImageData(0, 0, width, height);
              const decoded = jsQR(imageData.data, width, height, {
                inversionAttempts: "dontInvert",
              });

              if (decoded && decoded.data.trim().length > 0) {
                const payload = decoded.data.trim();
                const currentMs = Date.now();
                const previous = lastDecodedRef.current;
                const isDuplicate =
                  previous !== null &&
                  previous.value === payload &&
                  currentMs - previous.at < DUPLICATE_DEBOUNCE_MS;

                if (!isDuplicate) {
                  lastDecodedRef.current = { value: payload, at: currentMs };
                  setLastScannedPreview(payload);
                  onDetectedRef.current(payload);
                }
              }
            }
          }
        }
      }

      rafRef.current = window.requestAnimationFrame(tick);
    };

    rafRef.current = window.requestAnimationFrame(tick);
  }, []);

  // [IS-MANTIGI] Kamera yalnızca kullanıcı isteğiyle pasif-güvenli başlatılır
  async function handleStartCamera() {
    if (cameraState === "starting" || cameraState === "active") {
      return;
    }
    if (!hasCameraApi()) {
      setCameraState("unavailable");
      return;
    }

    setCameraState("starting");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "environment" },
        audio: false,
      });
      streamRef.current = stream;

      if (videoRef.current) {
        videoRef.current.srcObject = stream;
        await videoRef.current.play().catch(() => undefined);
      }
      setCameraState("active");
      scheduleScanLoop();
    } catch {
      stopCamera("unavailable");
    }
  }

  return (
    <section className="vp-card p-4 md:p-5" aria-label="Kamera QR tarayıcı">
      <div className="mb-3.5 flex items-center justify-between gap-3">
        <div>
          <h2 className="font-display text-lg font-bold leading-none">
            Kamera QR Tarayıcı
          </h2>
          <p className="mt-1 text-xs" style={{ color: "var(--text-secondary)" }}>
            {cameraState === "active"
              ? "Canlı kamera açık; QR kodu kadraja tutun."
              : "Kamera kapalı. İsteğe bağlı olarak açabilirsiniz."}
          </p>
        </div>

        {cameraState === "active" ? (
          <button
            type="button"
            onClick={() => stopCamera("idle")}
            className="vp-btn-secondary inline-flex shrink-0 items-center gap-1.5 px-3 py-1.5 text-xs font-medium"
          >
            <CameraOff className="h-3.5 w-3.5" aria-hidden="true" />
            Kamerayı Kapat
          </button>
        ) : (
          <button
            type="button"
            disabled={cameraState === "starting"}
            onClick={() => void handleStartCamera()}
            className="vp-btn-secondary inline-flex shrink-0 items-center gap-1.5 px-3 py-1.5 text-xs font-medium"
          >
            <Camera className="h-3.5 w-3.5" aria-hidden="true" />
            {cameraState === "starting" ? "Başlatılıyor..." : "Kamerayı Aç"}
          </button>
        )}
      </div>

      {/* [ARAYUZ] Kamera önizlemesi veya pasif durum bildirimi */}
      <div
        className="relative overflow-hidden rounded-[6px] border"
        style={{
          backgroundColor: "var(--bg-elevated)",
          borderColor: "var(--border-subtle)",
        }}
      >
        <video
          ref={videoRef}
          playsInline
          muted
          autoPlay
          className={
            cameraState === "active"
              ? "aspect-[16/9] w-full bg-[#0A0A0A] object-cover"
              : "hidden"
          }
        />
        <canvas ref={canvasRef} className="hidden" aria-hidden="true" />

        {cameraState !== "active" && (
          <div className="flex min-h-[120px] flex-col items-center justify-center gap-2 px-4 py-6 text-center">
            <CameraOff
              className="h-5 w-5"
              style={{ color: "var(--text-muted)" }}
              aria-hidden="true"
            />
            <p className="max-w-sm text-xs" style={{ color: "var(--text-secondary)" }}>
              {cameraState === "unavailable"
                ? "Kamera bulunamadı veya erişim izni verilmedi. Masaüstü doğrulama araçları aktif."
                : "Kamera kapalı"}
            </p>
          </div>
        )}
      </div>

      {lastScannedPreview && cameraState === "active" && (
        <div
          className="font-mono-num mt-2.5 truncate text-[11px]"
          style={{ color: "var(--text-muted)" }}
        >
          Son okunan: {lastScannedPreview}
        </div>
      )}
    </section>
  );
}
