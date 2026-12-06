import React from "react";

export interface SeriesPoint {
  x: number;
  y: number;
  label?: string;
}

export interface ChartSeries {
  name: string;
  color: string;
  points: SeriesPoint[];
  dashed?: boolean;
  mode?: "line" | "scatter";
}

interface DataChartProps {
  title: string;
  xLabel: string;
  yLabel: string;
  series: ChartSeries[];
  height?: number;
}

export const DataChart: React.FC<DataChartProps> = ({
  title,
  xLabel,
  yLabel,
  series,
  height = 220,
}) => {
  const width = 560;
  const padL = 56;
  const padR = 20;
  const padT = 20;
  const padB = 34;

  const allPoints = series.flatMap((s) => s.points);
  if (allPoints.length === 0) {
    return (
      <div className="rounded-lg border border-slate-800 bg-[#0b1324] p-4 text-xs text-slate-400">
        {title}: No chart observations returned from backend.
      </div>
    );
  }

  let minX = Math.min(...allPoints.map((p) => p.x));
  let maxX = Math.max(...allPoints.map((p) => p.x));
  let minY = Math.min(...allPoints.map((p) => p.y));
  let maxY = Math.max(...allPoints.map((p) => p.y));

  if (minX === maxX) {
    minX -= 1;
    maxX += 1;
  }
  if (minY === maxY) {
    minY -= 0.01;
    maxY += 0.01;
  }
  const yMargin = (maxY - minY) * 0.08;
  minY -= yMargin;
  maxY += yMargin;

  const plotW = width - padL - padR;
  const plotH = height - padT - padB;
  const mapX = (x: number) => padL + ((x - minX) / (maxX - minX)) * plotW;
  const mapY = (y: number) => padT + plotH - ((y - minY) / (maxY - minY)) * plotH;

  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((t) => minY + t * (maxY - minY));

  return (
    <div className="rounded-lg border border-slate-800 bg-[#0b1324] p-4">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-xs font-semibold tracking-wider text-slate-200 uppercase">
          {title}
        </h4>
        <div className="flex flex-wrap items-center gap-3 text-[11px] text-slate-300">
          {series.map((s) => (
            <span key={s.name} className="inline-flex items-center gap-1.5">
              <span
                className="inline-block h-2 w-3 rounded-xs"
                style={{ backgroundColor: s.color }}
                aria-hidden="true"
              />
              {s.name}
            </span>
          ))}
        </div>
      </div>

      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="w-full overflow-visible"
        role="img"
        aria-label={title}
      >
        {yTicks.map((tick, idx) => {
          const yPos = mapY(tick);
          return (
            <g key={idx}>
              <line
                x1={padL}
                x2={width - padR}
                y1={yPos}
                y2={yPos}
                stroke="#1e293b"
                strokeWidth="1"
              />
              <text
                x={padL - 8}
                y={yPos + 4}
                textAnchor="end"
                className="fill-slate-400 text-[10px] font-mono-num"
              >
                {tick.toFixed(4)}
              </text>
            </g>
          );
        })}

        <line x1={padL} x2={padL} y1={padT} y2={height - padB} stroke="#334155" strokeWidth="1" />
        <line
          x1={padL}
          x2={width - padR}
          y1={height - padB}
          y2={height - padB}
          stroke="#334155"
          strokeWidth="1"
        />

        {series.map((s) => {
          if (s.mode === "scatter") {
            return (
              <g key={s.name}>
                {s.points.map((pt, i) => (
                  <circle
                    key={i}
                    cx={mapX(pt.x)}
                    cy={mapY(pt.y)}
                    r={3.5}
                    fill={s.color}
                    stroke="#070c17"
                    strokeWidth={1}
                  />
                ))}
              </g>
            );
          }

          const pathD = s.points
            .map((pt, i) => `${i === 0 ? "M" : "L"}${mapX(pt.x).toFixed(2)},${mapY(pt.y).toFixed(2)}`)
            .join(" ");
          return (
            <g key={s.name}>
              <path
                d={pathD}
                fill="none"
                stroke={s.color}
                strokeWidth={2}
                strokeDasharray={s.dashed ? "5 4" : undefined}
              />
              {s.points.map((pt, i) => (
                <circle key={i} cx={mapX(pt.x)} cy={mapY(pt.y)} r={2.8} fill={s.color} />
              ))}
            </g>
          );
        })}

        <text
          x={padL + plotW / 2}
          y={height - 6}
          textAnchor="middle"
          className="fill-slate-400 text-[10px]"
        >
          {xLabel}
        </text>
        <text
          x={12}
          y={padT + plotH / 2}
          textAnchor="middle"
          transform={`rotate(-90 12 ${padT + plotH / 2})`}
          className="fill-slate-400 text-[10px]"
        >
          {yLabel}
        </text>
      </svg>
    </div>
  );
};
