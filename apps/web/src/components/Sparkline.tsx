export function Sparkline({
  points,
  width = 160,
  height = 36,
}: {
  points: [number, number][];
  width?: number;
  height?: number;
}) {
  if (points.length < 2) return null;
  const xs = points.map(([t]) => t);
  const ys = points.map(([, v]) => v);
  const [x0, x1] = [Math.min(...xs), Math.max(...xs)];
  const [y0, y1] = [Math.min(...ys), Math.max(...ys)];
  const sx = (t: number) => ((t - x0) / (x1 - x0 || 1)) * width;
  const sy = (v: number) => height - 2 - ((v - y0) / (y1 - y0 || 1)) * (height - 4);
  const d = points
    .map(([t, v], i) => `${i === 0 ? "M" : "L"}${sx(t).toFixed(1)},${sy(v).toFixed(1)}`)
    .join(" ");
  return (
    <svg className="sparkline" width={width} height={height} aria-hidden="true">
      <path d={d} />
    </svg>
  );
}
