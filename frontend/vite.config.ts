import path from "node:path";
import babel from "@rolldown/plugin-babel";
import tailwindcss from "@tailwindcss/vite";
import { tanstackRouter } from "@tanstack/router-plugin/vite";
import react, { reactCompilerPreset } from "@vitejs/plugin-react";
import { visualizer } from "rollup-plugin-visualizer";
import { defineConfig } from "vite";

const isVitest = Boolean(process.env.VITEST);
const isStorybook = process.argv.some((arg) => arg.includes("storybook"));

export default defineConfig(({ mode }) => ({
  plugins: [
    ...(isVitest || isStorybook
      ? []
      : [
          tanstackRouter({
            target: "react",
            autoCodeSplitting: true,
            routesDirectory: "./src/routes",
            generatedRouteTree: "./src/routeTree.gen.ts",
          }),
        ]),
    react(),
    ...(isVitest || isStorybook ? [] : [babel({ presets: [reactCompilerPreset()] })]),
    tailwindcss(),
    ...(mode === "analyze"
      ? [
          visualizer({
            filename: "dist/stats.html",
            gzipSize: true,
            brotliSize: true,
            open: false,
          }),
        ]
      : []),
  ],
  resolve: {
    alias: {
      "@": path.resolve(import.meta.dirname, "./src"),
    },
  },
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          const normalized = id.replaceAll("\\", "/");
          if (
            normalized.includes("/node_modules/react/") ||
            normalized.includes("/node_modules/react-dom/") ||
            normalized.includes("/node_modules/scheduler/") ||
            normalized.includes("/node_modules/.pnpm/react@") ||
            normalized.includes("/node_modules/.pnpm/react-dom@")
          ) {
            return "vendor-react";
          }
          if (
            normalized.includes("/node_modules/@tanstack/react-router/") ||
            normalized.includes("/node_modules/@tanstack/router-core/") ||
            normalized.includes("/node_modules/@tanstack/react-query/") ||
            normalized.includes("/node_modules/@tanstack/query-core/")
          ) {
            return "vendor-tanstack";
          }
        },
      },
    },
  },
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
      },
    },
  },
}));
