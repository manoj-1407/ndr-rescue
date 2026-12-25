import React, { useEffect, useRef } from "react";

// Normalized hubs representing an Indian last-mile delivery network
const HUBS = [
  { id: "DEL", name: "Delhi NCR", x: 0.44, y: 0.22 },
  { id: "JAI", name: "Jaipur", x: 0.34, y: 0.32 },
  { id: "AMD", name: "Ahmedabad", x: 0.24, y: 0.46 },
  { id: "BOM", name: "Mumbai", x: 0.28, y: 0.62 },
  { id: "PNQ", name: "Pune", x: 0.36, y: 0.67 },
  { id: "HYD", name: "Hyderabad", x: 0.52, y: 0.65 },
  { id: "BLR", name: "Bengaluru", x: 0.48, y: 0.80 },
  { id: "MAA", name: "Chennai", x: 0.61, y: 0.78 },
  { id: "CCU", name: "Kolkata", x: 0.78, y: 0.44 },
  { id: "LKO", name: "Lucknow", x: 0.58, y: 0.31 },
];

const ROUTES = [
  [0, 1], [1, 2], [2, 3], [3, 4], [4, 5], [5, 6], [6, 7],
  [0, 9], [9, 8], [8, 5], [0, 3], [3, 5], [5, 7], [9, 5],
];

export default function RouteCanvas({ theme = "light" }) {
  const ref = useRef(null);

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    let raf = 0;
    const mouse = { x: -999, y: -999, active: false };

    const packets = ROUTES.map(([a, b], i) => ({
      a,
      b,
      t: (i * 0.19) % 1,
      speed: 0.0022 + (i % 4) * 0.00055,
      rescued: i % 3 !== 0,
    }));

    const pulses = [];

    const resize = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const rect = canvas.getBoundingClientRect();
      canvas.width = Math.max(1, Math.floor(rect.width * dpr));
      canvas.height = Math.max(1, Math.floor(rect.height * dpr));
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    resize();
    window.addEventListener("resize", resize);

    const onMove = (e) => {
      const rect = canvas.getBoundingClientRect();
      mouse.x = e.clientX - rect.left;
      mouse.y = e.clientY - rect.top;
      mouse.active = true;
    };
    const onLeave = () => {
      mouse.active = false;
    };
    canvas.addEventListener("mousemove", onMove);
    canvas.addEventListener("mouseleave", onLeave);

    const quad = (p0, cp, p1, t) => {
      const mt = 1 - t;
      return {
        x: mt * mt * p0.x + 2 * mt * t * cp.x + t * t * p1.x,
        y: mt * mt * p0.y + 2 * mt * t * cp.y + t * t * p1.y,
      };
    };

    const draw = () => {
      const rect = canvas.getBoundingClientRect();
      const w = rect.width;
      const h = rect.height;
      ctx.clearRect(0, 0, w, h);

      const isDark = theme === "dark";
      const lineCol = isDark ? "rgba(250,250,249,0.12)" : "rgba(12,10,9,0.11)";
      const labelCol = isDark ? "rgba(212,212,216,0.72)" : "rgba(68,64,60,0.78)";

      const pts = HUBS.map((hub) => {
        let px = hub.x * w;
        let py = hub.y * h;
        if (mouse.active) {
          const dx = px - mouse.x;
          const dy = py - mouse.y;
          const dist = Math.hypot(dx, dy);
          if (dist < 130 && dist > 1) {
            const push = (1 - dist / 130) * 14;
            px += (dx / dist) * push;
            py += (dy / dist) * push;
          }
        }
        return { ...hub, x: px, y: py };
      });

      // Routes
      ROUTES.forEach(([a, b], idx) => {
        const p0 = pts[a];
        const p1 = pts[b];
        const mx = (p0.x + p1.x) / 2;
        const my = (p0.y + p1.y) / 2 - (idx % 2 === 0 ? 22 : -18);
        ctx.beginPath();
        ctx.moveTo(p0.x, p0.y);
        ctx.quadraticCurveTo(mx, my, p1.x, p1.y);
        ctx.strokeStyle = lineCol;
        ctx.lineWidth = 1.2;
        ctx.stroke();
      });

      // Animated parcel packets
      packets.forEach((pk, idx) => {
        pk.t += pk.speed;
        if (pk.t >= 1) {
          pk.t = 0;
          const target = pts[pk.b];
          pulses.push({ x: target.x, y: target.y, r: 4, a: 0.75, color: pk.rescued ? "#059669" : "#ea580c" });
        }
        const p0 = pts[pk.a];
        const p1 = pts[pk.b];
        const cp = { x: (p0.x + p1.x) / 2, y: (p0.y + p1.y) / 2 - (idx % 2 === 0 ? 22 : -18) };
        const pos = quad(p0, cp, p1, pk.t);

        ctx.beginPath();
        ctx.arc(pos.x, pos.y, 4.5, 0, Math.PI * 2);
        ctx.fillStyle = pk.rescued ? "rgba(5,150,105,0.2)" : "rgba(234,88,12,0.22)";
        ctx.fill();

        ctx.beginPath();
        ctx.arc(pos.x, pos.y, 2.5, 0, Math.PI * 2);
        ctx.fillStyle = pk.rescued ? "#10b981" : "#ea580c";
        ctx.fill();
      });

      // Arrival pulses
      for (let i = pulses.length - 1; i >= 0; i--) {
        const p = pulses[i];
        p.r += 0.6;
        p.a -= 0.018;
        if (p.a <= 0) {
          pulses.splice(i, 1);
          continue;
        }
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
        ctx.strokeStyle = p.color === "#059669" ? `rgba(16,185,129,${p.a})` : `rgba(234,88,12,${p.a})`;
        ctx.lineWidth = 1.5;
        ctx.stroke();
      }

      // Hubs
      pts.forEach((p) => {
        ctx.beginPath();
        ctx.arc(p.x, p.y, 5.5, 0, Math.PI * 2);
        ctx.fillStyle = isDark ? "#18181b" : "#ffffff";
        ctx.fill();
        ctx.lineWidth = 2;
        ctx.strokeStyle = p.id === "DEL" || p.id === "BLR" || p.id === "HYD" ? "#ea580c" : "#059669";
        ctx.stroke();

        ctx.font = "600 10px 'JetBrains Mono', monospace";
        ctx.fillStyle = labelCol;
        ctx.fillText(p.id, p.x + 9, p.y + 3.5);
      });

      raf = requestAnimationFrame(draw);
    };

    raf = requestAnimationFrame(draw);
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", resize);
      canvas.removeEventListener("mousemove", onMove);
      canvas.removeEventListener("mouseleave", onLeave);
    };
  }, [theme]);

  return <canvas ref={ref} className="route-canvas" aria-label="Interactive live India delivery rescue network visualization" />;
}
