import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

/**
 * The dev server proxies `/api` to the FastAPI backend so that the browser
 * sees a single origin (http://localhost:5173). That keeps the httpOnly
 * refresh cookie first-party and avoids SameSite friction.
 *
 * Always open the app as `localhost`, never `127.0.0.1`: the two are distinct
 * cookie hosts, so mixing them silently drops the refresh cookie.
 */
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: "localhost",
    port: 5173,
    strictPort: true,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        // Keep the Host header as localhost:5173 so cookies stay host-only
        // for the origin the browser actually uses. It also keeps the Origin
        // header at the app's own origin, which the chat socket checks by
        // hand -- CORS middleware does not run for WebSockets.
        changeOrigin: false,
        ws: true,
      },
    },
  },
});
