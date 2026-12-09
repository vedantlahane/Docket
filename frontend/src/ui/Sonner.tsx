import { Toaster as SonnerToaster } from "sonner";
import { useThemeStore } from "@/lib/theme";

export function Toaster() {
  const theme = useThemeStore((state) => state.theme);

  return (
    <SonnerToaster
      theme={theme}
      position="bottom-right"
      toastOptions={{
        className:
          "rounded-none border border-line bg-paper text-ink shadow-none font-sans text-body",
      }}
    />
  );
}
