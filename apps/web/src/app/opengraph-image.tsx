import { ImageResponse } from "next/og";

export const size = { width: 1200, height: 630 };
export const contentType = "image/png";
export const alt = "MissedCall AI — never lose a customer to a missed call again";

export default function OpengraphImage() {
  return new ImageResponse(
    (
      <div
        style={{
          width: "100%",
          height: "100%",
          display: "flex",
          flexDirection: "column",
          justifyContent: "center",
          padding: "80px",
          background: "linear-gradient(135deg, #0b1020 0%, #131a33 55%, #1e2748 100%)",
          fontFamily: "sans-serif",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 18 }}>
          <div
            style={{
              width: 64,
              height: 64,
              borderRadius: 18,
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              background: "linear-gradient(135deg, #4f46e5, #7c3aed)",
            }}
          >
            <svg width="34" height="34" viewBox="0 0 32 32" fill="none">
              <path
                d="M10.5 9.5h3l1.3 3.4-1.7 1.3a9 9 0 0 0 4.6 4.6l1.3-1.7 3.4 1.3v3a1.7 1.7 0 0 1-1.7 1.7A12.3 12.3 0 0 1 8.8 11.2a1.7 1.7 0 0 1 1.7-1.7Z"
                stroke="#fff"
                strokeWidth="1.8"
                strokeLinejoin="round"
              />
              <path d="M22.5 7.5l.7 1.9 1.9.7-1.9.7-.7 1.9-.7-1.9-1.9-.7 1.9-.7.7-1.9Z" fill="#fff" />
            </svg>
          </div>
          <div style={{ display: "flex", fontSize: 34, fontWeight: 600, color: "#fff", letterSpacing: -0.5 }}>
            MissedCall&nbsp;<span style={{ color: "#c4b5fd" }}>AI</span>
          </div>
        </div>

        <div
          style={{
            display: "flex",
            marginTop: 56,
            fontSize: 56,
            fontWeight: 700,
            lineHeight: 1.15,
            color: "#fff",
            letterSpacing: -1,
            maxWidth: 920,
          }}
        >
          Never lose a customer to a missed call again.
        </div>

        <div style={{ display: "flex", marginTop: 28, fontSize: 28, color: "#94a3b8", maxWidth: 820 }}>
          AI answers, replies on WhatsApp and by voice, and books appointments automatically.
        </div>
      </div>
    ),
    { ...size },
  );
}
