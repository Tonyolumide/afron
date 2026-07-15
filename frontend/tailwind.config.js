/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: {
          50: "#f7f8f9",
          100: "#eef0f2",
          200: "#d9dde3",
          300: "#b8c0cb",
          400: "#8b97a8",
          500: "#6b788c",
          600: "#556274",
          700: "#465060",
          800: "#3c4451",
          900: "#353b46",
          950: "#1a1e25",
        },
        accent: {
          DEFAULT: "#0f766e",
          soft: "#ccfbf1",
          dark: "#115e59",
        },
      },
      fontFamily: {
        sans: [
          "Inter",
          "ui-sans-serif",
          "system-ui",
          "-apple-system",
          "Segoe UI",
          "Roboto",
          "Helvetica Neue",
          "Arial",
          "sans-serif",
        ],
        display: [
          "Inter",
          "ui-sans-serif",
          "system-ui",
          "sans-serif",
        ],
      },
      boxShadow: {
        card: "0 1px 2px rgba(26, 30, 37, 0.04), 0 4px 16px rgba(26, 30, 37, 0.04)",
      },
    },
  },
  plugins: [],
};
