/* Edvanta — Zero-dependency Interactive SVG Charting Library */

window.EVCharts = (function () {
  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function ensureTooltip(container) {
    let tip = container.querySelector(".chart-tooltip");
    if (!tip) {
      tip = document.createElement("div");
      tip.className = "chart-tooltip";
      container.appendChild(tip);
    }
    return tip;
  }

  function showTip(container, tip, x, y, html) {
    tip.innerHTML = html;
    tip.style.left = `${x}px`;
    tip.style.top = `${y}px`;
    tip.classList.add("visible");
  }

  function hideTip(tip) {
    tip.classList.remove("visible");
  }

  function renderReadinessRing(container, pct, size = 118, stroke = 11) {
    const r = (size - stroke) / 2;
    const cx = size / 2;
    const cy = size / 2;
    const circ = 2 * Math.PI * r;
    const clamped = Math.max(0, Math.min(100, Number(pct) || 0));
    const offset = circ * (1 - clamped / 100);
    const col = clamped < 56 ? "#C44230" : clamped < 74 ? "#D98A1C" : "#1F8A5B";

    container.innerHTML = `
      <svg width="${size}" height="${size}" viewBox="0 0 ${size} ${size}" role="img" aria-label="Readiness score ${clamped}%">
        <circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="#ECE9DF" stroke-width="${stroke}" />
        <circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="${col}" stroke-width="${stroke}"
          stroke-linecap="round"
          stroke-dasharray="${circ.toFixed(2)}"
          stroke-dashoffset="${offset.toFixed(2)}"
          transform="rotate(-90 ${cx} ${cy})"
          style="transition: stroke-dashoffset 0.45s ease, stroke 0.3s ease;" />
        <text x="${cx}" y="${cy + 3}" text-anchor="middle" font-family="JetBrains Mono, monospace" font-size="${size > 90 ? 25 : 14}" font-weight="700" fill="#141E24">${Math.round(clamped)}%</text>
        ${size > 90 ? `<text x="${cx}" y="${cy + 20}" text-anchor="middle" font-family="Plus Jakarta Sans, sans-serif" font-size="10.5" font-weight="600" fill="#6B7880">MASTERY</text>` : ""}
      </svg>`;
  }

  function renderRadar(container, subjects, simulatedMap, targetScore) {
    if (!subjects || subjects.length < 3) {
      container.innerHTML = `<div class="muted-xs" style="padding:40px 0;">Add scores across subjects to visualize your mastery radar.</div>`;
      return;
    }

    const size = 340;
    const cx = size / 2;
    const cy = size / 2;
    const maxR = 114;
    const n = subjects.length;

    const pt = (idx, val) => {
      const angle = (Math.PI * 2 * idx) / n - Math.PI / 2;
      const dist = (Math.max(0, Math.min(100, val)) / 100) * maxR;
      return [cx + Math.cos(angle) * dist, cy + Math.sin(angle) * dist];
    };

    const polyStr = (vals) => vals.map((v, i) => pt(i, v).map((c) => c.toFixed(1)).join(",")).join(" ");

    // Concentric rings
    const rings = [25, 50, 75, 100]
      .map((lv) => {
        const d = polyStr(Array(n).fill(lv));
        return `<polygon points="${d}" fill="none" stroke="${lv === 50 ? "#DCD7C8" : "#ECE9DF"}" stroke-width="1" />`;
      })
      .join("");

    // Spokes + labels
    const spokes = subjects
      .map((s, i) => {
        const [ex, ey] = pt(i, 100);
        const [lx, ly] = pt(i, 121);
        const curVal = Number(s.avg_score || 0);
        const simVal = simulatedMap && simulatedMap[s.short_name] != null ? simulatedMap[s.short_name] : curVal;
        const lblColor = simVal < 56 ? "#C44230" : simVal < 74 ? "#B86E10" : "#1F8A5B";
        return `
          <line x1="${cx}" y1="${cy}" x2="${ex.toFixed(1)}" y2="${ey.toFixed(1)}" stroke="#E6E2D7" stroke-width="1" />
          <text x="${lx.toFixed(1)}" y="${(ly - 2).toFixed(1)}" text-anchor="middle" font-family="Plus Jakarta Sans, sans-serif" font-size="11.5" font-weight="700" fill="#141E24">${esc(s.short_name)}</text>
          <text x="${lx.toFixed(1)}" y="${(ly + 12).toFixed(1)}" text-anchor="middle" font-family="JetBrains Mono, monospace" font-size="10.5" font-weight="600" fill="${lblColor}">${Math.round(simVal)}%</text>`;
      })
      .join("");

    const curVals = subjects.map((s) => Number(s.avg_score || 0));
    const simVals = subjects.map((s) => (simulatedMap && simulatedMap[s.short_name] != null ? simulatedMap[s.short_name] : Number(s.avg_score || 0)));
    const tgtVals = Array(n).fill(Number(targetScore || 80));
    const hasDiff = simVals.some((v, i) => Math.abs(v - curVals[i]) > 0.4);

    const targetPoly = `<polygon points="${polyStr(tgtVals)}" fill="none" stroke="#6B7880" stroke-width="1.4" stroke-dasharray="4 4" />`;
    const simPoly = hasDiff
      ? `<polygon points="${polyStr(simVals)}" fill="rgba(37,99,235,0.16)" stroke="#2563EB" stroke-width="2.1" style="transition:all 0.2s ease;" />`
      : "";
    const curPoly = `<polygon points="${polyStr(curVals)}" fill="rgba(13,92,84,0.22)" stroke="#0D5C54" stroke-width="2.2" />`;

    const curDots = curVals
      .map((v, i) => {
        const [dx, dy] = pt(i, v);
        return `<circle cx="${dx.toFixed(1)}" cy="${dy.toFixed(1)}" r="4" fill="#0D5C54" stroke="#fff" stroke-width="1.5" />`;
      })
      .join("");

    const simDots = hasDiff
      ? simVals
          .map((v, i) => {
            const [dx, dy] = pt(i, v);
            return `<circle cx="${dx.toFixed(1)}" cy="${dy.toFixed(1)}" r="3.8" fill="#2563EB" stroke="#fff" stroke-width="1.4" />`;
          })
          .join("")
      : "";

    container.innerHTML = `
      <svg viewBox="0 0 ${size} ${size}" style="width:100%;max-width:350px;height:auto;display:block;" role="img" aria-label="Subject mastery radar chart">
        ${rings}
        ${spokes}
        ${targetPoly}
        ${simPoly}
        ${curPoly}
        ${curDots}
        ${simDots}
      </svg>`;
  }

  function renderTrajectoryLine(container, points, targetScore) {
    if (!points || !points.length) {
      container.innerHTML = `<div class="muted-xs" style="padding:36px 0;text-align:center;">No assessments recorded yet for this subject. Log a score or take a quick diagnostic!</div>`;
      return;
    }
    const w = 680;
    const h = 250;
    const padL = 44;
    const padR = 20;
    const padT = 18;
    const padB = 34;
    const plotW = w - padL - padR;
    const plotH = h - padT - padB;

    const sx = (i) => (points.length === 1 ? padL + plotW / 2 : padL + (i / (points.length - 1)) * plotW);
    const sy = (v) => padT + plotH - (Math.max(0, Math.min(100, v)) / 100) * plotH;

    const yGrid = [0, 25, 50, 75, 100]
      .map(
        (v) => `
      <line x1="${padL}" y1="${sy(v)}" x2="${w - padR}" y2="${sy(v)}" stroke="#ECE9DF" />
      <text x="${padL - 8}" y="${sy(v) + 4}" text-anchor="end" font-family="JetBrains Mono, monospace" font-size="10.5" fill="#6B7880">${v}%</text>`
      )
      .join("");

    const pathD = points.map((p, i) => `${i === 0 ? "M" : "L"}${sx(i).toFixed(1)},${sy(p.percentage).toFixed(1)}`).join(" ");
    const areaD = `${pathD} L${sx(points.length - 1).toFixed(1)},${(padT + plotH).toFixed(1)} L${sx(0).toFixed(1)},${(padT + plotH).toFixed(1)} Z`;

    const targetY = sy(targetScore).toFixed(1);
    const targetLine = `
      <line x1="${padL}" y1="${targetY}" x2="${w - padR}" y2="${targetY}" stroke="#0D5C54" stroke-width="1.4" stroke-dasharray="5 4" opacity="0.65" />
      <text x="${w - padR - 2}" y="${Number(targetY) - 5}" text-anchor="end" font-family="JetBrains Mono, monospace" font-size="10" fill="#0D5C54">Target ${targetScore}%</text>`;

    const dots = points
      .map((p, i) => {
        const col = p.percentage < 56 ? "#C44230" : p.percentage < 74 ? "#D98A1C" : "#1F8A5B";
        return `<circle class="traj-dot" data-idx="${i}" cx="${sx(i).toFixed(1)}" cy="${sy(p.percentage).toFixed(1)}" r="4.6" fill="${col}" stroke="#fff" stroke-width="1.6" style="cursor:pointer" />`;
      })
      .join("");

    const firstDate = points[0].date;
    const lastDate = points[points.length - 1].date;
    const midDate = points[Math.floor(points.length / 2)].date;

    container.innerHTML = `
      <svg viewBox="0 0 ${w} ${h}" style="width:100%;height:auto;display:block;" role="img" aria-label="Student score trajectory over time">
        <defs>
          <linearGradient id="evAreaGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="#0D5C54" stop-opacity="0.18" />
            <stop offset="100%" stop-color="#0D5C54" stop-opacity="0.01" />
          </linearGradient>
        </defs>
        ${yGrid}
        ${targetLine}
        <path d="${areaD}" fill="url(#evAreaGrad)" />
        <path d="${pathD}" fill="none" stroke="#0D5C54" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round" />
        ${dots}
        <text x="${padL}" y="${h - 10}" font-family="JetBrains Mono, monospace" font-size="10" fill="#6B7880">${esc(firstDate)}</text>
        <text x="${padL + plotW / 2}" y="${h - 10}" text-anchor="middle" font-family="JetBrains Mono, monospace" font-size="10" fill="#6B7880">${esc(midDate)}</text>
        <text x="${w - padR}" y="${h - 10}" text-anchor="end" font-family="JetBrains Mono, monospace" font-size="10" fill="#6B7880">${esc(lastDate)}</text>
      </svg>`;

    const tip = ensureTooltip(container);
    container.querySelectorAll(".traj-dot").forEach((dot) => {
      const p = points[Number(dot.dataset.idx)];
      dot.addEventListener("mouseenter", () => {
        const rect = container.getBoundingClientRect();
        const dr = dot.getBoundingClientRect();
        showTip(
          container,
          tip,
          dr.left - rect.left + dr.width / 2,
          dr.top - rect.top,
          `<strong>${esc(p.subject_short)} · ${p.percentage}%</strong> (${p.score}/${p.max_score})<br/>${esc(p.topic_name)}<br/><span style="opacity:.75">${esc(p.date)} · ${esc(p.assessment_type)}</span>`
        );
      });
      dot.addEventListener("mouseleave", () => hideTip(tip));
    });
  }

  return { renderReadinessRing, renderRadar, renderTrajectoryLine };
})();
