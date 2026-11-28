import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    proxy: {
      "/v15": "http://127.0.0.1:8765",
      "/proposals": "http://127.0.0.1:8765",
      "/claims": "http://127.0.0.1:8765",
      "/health": "http://127.0.0.1:8765",
      "/l0-tree": "http://127.0.0.1:8765",
      "/uri": "http://127.0.0.1:8765",
      "/search": "http://127.0.0.1:8765",
      "/blast-radius": "http://127.0.0.1:8765",
      "/tasks": "http://127.0.0.1:8765"
    }
  }
});
