import { max } from "d3-array";
import { scaleLinear, scalePoint } from "d3-scale";
import { line } from "d3-shape";
import { useState } from "react";
import type { FlaggedSeriesPoint } from "@/api/schemas";
import { formatConfidence, formatShortDate } from "@/lib/format";

export interface FlaggedRateChartProps {
  series: FlaggedSeriesPoint[];
}

const WIDTH = 640;
const HEIGHT = 220;
const MARGIN = { top: 28, right: 28, bottom: 36, left: 40 };

export default function FlaggedRateChart({ series }: FlaggedRateChartProps) {
  const [activeDate, setActiveDate] = useState<string | null>(null);

  if (series.length === 0) {
    return <p className="text-body text-ink-2">No historical flagged-rate series available yet.</p>;
  }

  const innerWidth = WIDTH - MARGIN.left - MARGIN.right;
  const innerHeight = HEIGHT - MARGIN.top - MARGIN.bottom;

  const dates = series.map((pt) => pt.date);
  const maxRate = Math.max(0.5, Math.min(1, (max(series, (d) => d.flaggedRate) ?? 0.5) + 0.1));

  const xScale = scalePoint<string>()
    .domain(dates)
    .range([MARGIN.left, MARGIN.left + innerWidth])
    .padding(0.2);

  const yScale = scaleLinear()
    .domain([0, maxRate])
    .range([MARGIN.top + innerHeight, MARGIN.top]);

  const pathGenerator = line<FlaggedSeriesPoint>()
    .x((d) => xScale(d.date) ?? MARGIN.left)
    .y((d) => yScale(d.flaggedRate));

  const pathD = pathGenerator(series) ?? "";
  const yTicks = [0, maxRate / 2, maxRate];
  const labelStride = series.length > 7 ? Math.ceil(series.length / 6) : 1;
  const activePoint = series.find((pt) => pt.date === activeDate) ?? null;

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-baseline justify-between gap-4">
        <p className="font-mono text-meta uppercase tracking-wider text-ink-2">
          Flagged rate over time
        </p>
        {activePoint ? (
          <p className="font-mono text-meta text-ink tabular-nums">
            {formatShortDate(activePoint.date)}: {formatConfidence(activePoint.flaggedRate)} flagged
            ({activePoint.totalClaims} claims)
          </p>
        ) : null}
      </div>

      <div className="relative w-full">
        <svg
          viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
          role="img"
          aria-label="Flagged claim rate over time"
          className="block w-full overflow-visible"
        >
          {/* Hairline Y and X axes (no gridlines, no legend) */}
          <line
            x1={MARGIN.left}
            y1={MARGIN.top}
            x2={MARGIN.left}
            y2={MARGIN.top + innerHeight}
            stroke="var(--color-line)"
            strokeWidth="1"
          />
          <line
            x1={MARGIN.left}
            y1={MARGIN.top + innerHeight}
            x2={MARGIN.left + innerWidth}
            y2={MARGIN.top + innerHeight}
            stroke="var(--color-line)"
            strokeWidth="1"
          />

          {yTicks.map((tick) => {
            const yPos = yScale(tick);
            return (
              <g key={tick}>
                <line
                  x1={MARGIN.left - 4}
                  y1={yPos}
                  x2={MARGIN.left}
                  y2={yPos}
                  stroke="var(--color-line)"
                  strokeWidth="1"
                />
                <text
                  x={MARGIN.left - 8}
                  y={yPos + 4}
                  textAnchor="end"
                  fill="var(--color-ink-2)"
                  fontSize="11"
                  fontFamily="var(--font-mono)"
                >
                  {`${Math.round(tick * 100)}%`}
                </text>
              </g>
            );
          })}

          <path d={pathD} fill="none" stroke="var(--color-ink)" strokeWidth="1.5" />

          {series.map((point, index) => {
            const cx = xScale(point.date) ?? MARGIN.left;
            const cy = yScale(point.flaggedRate);
            const isActive = point.date === activeDate;
            const showPointLabel = isActive || series.length <= 7;
            const showXTick =
              isActive || index === 0 || index === series.length - 1 || index % labelStride === 0;

            return (
              <g key={point.date}>
                <circle cx={cx} cy={cy} r={isActive ? "5" : "3"} fill="var(--color-ink)" />
                {showPointLabel ? (
                  <text
                    x={cx}
                    y={cy - 10}
                    textAnchor="middle"
                    fill="var(--color-ink)"
                    fontSize="11"
                    fontFamily="var(--font-mono)"
                  >
                    {formatConfidence(point.flaggedRate)}
                  </text>
                ) : null}
                {showXTick ? (
                  <text
                    x={cx}
                    y={MARGIN.top + innerHeight + 20}
                    textAnchor="middle"
                    fill="var(--color-ink-2)"
                    fontSize="11"
                    fontFamily="var(--font-mono)"
                  >
                    {point.date.slice(5)}
                  </text>
                ) : null}
              </g>
            );
          })}
        </svg>

        {series.map((point) => {
          const cx = xScale(point.date) ?? MARGIN.left;
          const cy = yScale(point.flaggedRate);
          return (
            <button
              key={`point-trigger-${point.date}`}
              type="button"
              aria-label={`${formatShortDate(point.date)}: ${formatConfidence(point.flaggedRate)} flagged (${point.totalClaims} claims)`}
              onMouseEnter={() => setActiveDate(point.date)}
              onMouseLeave={() => setActiveDate((prev) => (prev === point.date ? null : prev))}
              onFocus={() => setActiveDate(point.date)}
              onBlur={() => setActiveDate((prev) => (prev === point.date ? null : prev))}
              onClick={() => setActiveDate(point.date)}
              style={{
                left: `${(cx / WIDTH) * 100}%`,
                top: `${(cy / HEIGHT) * 100}%`,
                transform: "translate(-50%, -50%)",
              }}
              className="absolute h-6 w-6 cursor-pointer bg-transparent focus-visible:outline-2 focus-visible:outline-ink"
            />
          );
        })}
      </div>

      <ol className="sr-only">
        {series.map((point) => (
          <li key={point.date}>
            {formatShortDate(point.date)}: {formatConfidence(point.flaggedRate)} flagged (
            {point.totalClaims} claims)
          </li>
        ))}
      </ol>
    </div>
  );
}
