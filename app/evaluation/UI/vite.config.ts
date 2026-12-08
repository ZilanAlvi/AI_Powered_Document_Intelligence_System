import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

const API_URL = process.env.EVAL_API_URL ?? "http://localhost:8100";
const proxy = {
  "/api": { target: API_URL, changeOrigin: true, rewrite: (path: string) => path.replace(/^\/api/, "") },
};

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { port: 3001, proxy },
  preview: { port: 3001, proxy },
});
