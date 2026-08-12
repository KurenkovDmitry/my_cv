import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

const currentDirectory = dirname(fileURLToPath(import.meta.url));

export default defineConfig({
  resolve: {
    alias: {
      "@portfolio/shared-config": resolve(currentDirectory, "../../packages/shared-config/src/index.ts"),
      "@portfolio/shared-contracts": resolve(currentDirectory, "../../packages/shared-contracts/src/index.ts"),
      "@portfolio/shared-types": resolve(currentDirectory, "../../packages/shared-types/src/index.ts"),
    },
  },
  test: {
    environment: "node",
    include: ["./src/**/*.test.ts", "./src/**/*.test.tsx"],
    passWithNoTests: false,
  },
});
