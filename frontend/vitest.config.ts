import { defineConfig } from "vitest/config";

// A dedicated config so the test run does not pull in vite.config.ts's react
// and tailwind plugins. apiClient.ts is pure TypeScript — no DOM needed.
export default defineConfig({
  test: {
    environment: "node",
    include: ["src/**/*.test.ts"],
    restoreMocks: true,
  },
});
