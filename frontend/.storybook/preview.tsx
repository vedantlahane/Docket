import "@fontsource-variable/geist";
import "@fontsource-variable/geist-mono";
import "../src/styles/tokens.css";

import type { Preview } from "@storybook/react-vite";
import { MotionConfig } from "motion/react";
import { useEffect } from "react";
import { TooltipProvider } from "@/ui/Tooltip";

const preview: Preview = {
  globalTypes: {
    theme: {
      description: "Paper theme",
      toolbar: {
        title: "Theme",
        items: [
          { value: "light", title: "Light paper" },
          { value: "dark", title: "Dark paper" },
        ],
        dynamicTitle: true,
      },
    },
  },
  initialGlobals: {
    theme: "light",
  },
  decorators: [
    (Story, context) => {
      const theme = context.globals.theme === "dark" ? "dark" : "light";

      useEffect(() => {
        document.documentElement.setAttribute("data-theme", theme);
      }, [theme]);

      return (
        <MotionConfig reducedMotion="user">
          <TooltipProvider>
            <div className="min-h-screen bg-paper p-8 text-ink">
              <Story />
            </div>
          </TooltipProvider>
        </MotionConfig>
      );
    },
  ],
};

export default preview;
