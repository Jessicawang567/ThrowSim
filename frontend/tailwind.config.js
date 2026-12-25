/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        field: "#1f6f3a",
        endzone: "#174d29",
        // "Night game under stadium lights": deep pitch-green inks instead of
        // plain slate, a volt-yellow accent, chalk-white text.
        ink: {
          950: "#040d09",
          900: "#07140e",
          850: "#0a1b13",
          800: "#0e2419",
          700: "#163424",
          600: "#22493a",
          500: "#36614f",
        },
        chalk: "#e9f3ed",
        muted: "#8aa597",
        faint: "#5b7768",
        volt: { DEFAULT: "#c8f43c", 300: "#dcfa7a", 600: "#a4cf1c" },
        coral: { DEFAULT: "#ff6b57", 300: "#ff9a8a" },
        handler: "#ffd23f",
      },
      fontFamily: {
        sans: ["Inter", "system-ui", "sans-serif"],
        display: ['"Barlow Condensed"', "Inter", "system-ui", "sans-serif"],
      },
      keyframes: {
        // The "DISC IN" banner: sweeps in from the left, holds, sweeps out right.
        "banner-sweep": {
          "0%": { transform: "translateX(-120vw) skewX(-12deg)", opacity: "0" },
          "22%": { transform: "translateX(0) skewX(-12deg)", opacity: "1" },
          "72%": { transform: "translateX(0) skewX(-12deg)", opacity: "1" },
          "100%": { transform: "translateX(120vw) skewX(-12deg)", opacity: "0" },
        },
        "pop-in": {
          "0%": { transform: "scale(0.85)", opacity: "0" },
          "100%": { transform: "scale(1)", opacity: "1" },
        },
        "stall-pulse": {
          "0%, 100%": { boxShadow: "0 0 0 0 rgba(255,107,87,0.7)" },
          "50%": { boxShadow: "0 0 0 0.6rem rgba(255,107,87,0)" },
        },
      },
      animation: {
        "banner-sweep": "banner-sweep 1.1s cubic-bezier(0.22, 1, 0.36, 1) both",
        "pop-in": "pop-in 0.25s ease-out both",
        "stall-pulse": "stall-pulse 0.9s ease-in-out infinite",
      },
    },
  },
  plugins: [],
};
