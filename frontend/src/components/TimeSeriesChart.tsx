import { useEffect, useRef } from "react";
import uPlot from "uplot";
import "uplot/dist/uPlot.min.css";

export interface Series {
  label: string;
  colour: string;
  values: (number | null)[];
}

interface Props {
  title: string;
  unit: string;
  times: number[]; // seconds since epoch
  series: Series[];
  height?: number;
}

export function TimeSeriesChart({ title, unit, times, series, height = 220 }: Props) {
  const host = useRef<HTMLDivElement>(null);
  const plot = useRef<uPlot | null>(null);
  const labels = series.map((s) => s.label).join("|");

  useEffect(() => {
    const el = host.current;
    if (!el) return;
    const opts: uPlot.Options = {
      width: el.clientWidth || 600,
      height,
      legend: { show: true },
      cursor: { drag: { x: true, y: false } },
      scales: { x: { time: true } },
      axes: [
        { stroke: "#4d6f7a", grid: { stroke: "#e3eaec" } },
        { label: unit, stroke: "#4d6f7a", grid: { stroke: "#e3eaec" } },
      ],
      series: [
        {},
        ...series.map((s) => ({ label: `${s.label} (${unit})`, stroke: s.colour, width: 2 })),
      ],
    };
    const u = new uPlot(opts, [[], ...series.map(() => [])] as uPlot.AlignedData, el);
    plot.current = u;
    const ro = new ResizeObserver(() => u.setSize({ width: el.clientWidth, height }));
    ro.observe(el);
    return () => {
      ro.disconnect();
      u.destroy();
      plot.current = null;
    };
    // the plot is rebuilt only when the series set changes
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [labels, unit, height]);

  useEffect(() => {
    plot.current?.setData([times, ...series.map((s) => s.values)] as uPlot.AlignedData);
  }, [times, series]);

  return (
    <section className="panel chart" aria-label={title}>
      <h3>{title}</h3>
      <div ref={host} data-testid={`chart-${title}`} />
    </section>
  );
}
