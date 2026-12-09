import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

// The react plugin is here only for the JSX in component tests; tailwind is
// still left out, since no test asserts on styling. Most tests run in `node`
// and opt into jsdom with a `@vitest-environment` docblock, so a DOM is
// created only where one is actually needed.
export default defineConfig({
  plugins: [react()],
  test: {
    environment: "node",
    include: ["src/**/*.test.ts", "src/**/*.test.tsx"],
    restoreMocks: true,
  },
});
