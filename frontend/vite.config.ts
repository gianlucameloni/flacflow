import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const backend = process.env.FLACFLOW_BACKEND ?? "http://127.0.0.1:8000";

export default defineConfig({
  // relative asset URLs: the app works at the root of a (sub)domain or under a path
  base: "./",
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    proxy: { "/api": { target: backend, changeOrigin: true } },
  },
});
