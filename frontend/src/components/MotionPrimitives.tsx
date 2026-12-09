import { motion, type HTMLMotionProps } from "framer-motion";
import type { ReactNode } from "react";

export const TAB_SPRING = {
  type: "spring" as const,
  stiffness: 450,
  damping: 36,
};

export function StaggerGrid({
  children,
  className = "",
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <motion.div
      initial="hidden"
      animate="visible"
      variants={{
        hidden: {},
        visible: {
          transition: { staggerChildren: 0.04 },
        },
      }}
      className={className}
    >
      {children}
    </motion.div>
  );
}

export function MotionCard({
  children,
  className = "",
  ...rest
}: HTMLMotionProps<"div">) {
  return (
    <motion.div
      variants={{
        hidden: { opacity: 0, y: 6 },
        visible: {
          opacity: 1,
          y: 0,
          transition: { duration: 0.2, ease: [0.16, 1, 0.3, 1] },
        },
      }}
      className={`card-flat rounded-xl ${className}`}
      {...rest}
    >
      {children}
    </motion.div>
  );
}
