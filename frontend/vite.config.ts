import { defineConfig } from "vite";

const upstream = "http://127.0.0.1:8000";
export default defineConfig({
  server: { proxy: { "/accounts": upstream, "/transfers": upstream, "/docs": upstream, "/openapi.json": upstream } },
});
