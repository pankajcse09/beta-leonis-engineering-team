import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// Frontend tests only. The API is never contacted: each test stubs fetch.
export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.tsx"],
    restoreMocks: true,
  },
});
