import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The API's CORS setting only allows port 5173, so never move to another
// port: strictPort makes Vite stop with an error instead.
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, strictPort: true },
});
