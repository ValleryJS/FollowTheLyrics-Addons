"use strict";
const stage = document.getElementById("stage");
const lyrics = document.getElementById("lyrics");
const current = document.getElementById("current");
const canvas = document.getElementById("native");
const ctx = canvas.getContext("2d");
const upcoming = document.getElementById("upcoming");
let previousStyle = "";
let previousWords = "";
let previousText = "";
let lastSuccess = 0;

function clear() {
  canvas.hidden = true;
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  lyrics.hidden = true;
  current.replaceChildren();
  upcoming.textContent = "";
  previousWords = previousText = "";
}

function draw(frame) {
  if (!canvas.hidden) clear();
  const s = frame.style || {};
  const styleKey = JSON.stringify(s);
  if (styleKey !== previousStyle) {
    previousStyle = styleKey;
    const css = document.documentElement.style;
    css.setProperty("--text", s.text_color || "#FFFFFF");
    css.setProperty("--highlight", s.highlight_color || "#8EE8FF");
    css.setProperty("--size", (s.font_size || 64) + "px");
    css.setProperty("--margin", (s.margin ?? 24) + "px");
    css.setProperty("--shadow", s.outline ? "0 2px 6px #000b, 0 0 2px #000, 0 0 12px #0008" : "none");
    lyrics.style.fontFamily = JSON.stringify(s.font || "Segoe UI") + ", Arial, sans-serif";
    lyrics.style.textAlign = s.alignment || "center";
    stage.style.justifyContent = ({top: "flex-start", center: "center", bottom: "flex-end"})[s.position] || "flex-end";
  }
  if (!frame.text) { if (!lyrics.hidden) clear(); return; }
  const parts = Array.isArray(frame.words) ? frame.words : [];
  const wordKey = JSON.stringify(parts.map(p => p.text));
  if (wordKey !== previousWords || frame.text !== previousText) {
    previousWords = wordKey;
    previousText = frame.text;
    current.replaceChildren();
    if (parts.length) {
      for (const part of parts) {
        const word = document.createElement("span");
        word.className = "word";
        word.textContent = part.text;
        current.appendChild(word);
      }
    } else current.textContent = frame.text;
  }
  for (let i = 0; i < parts.length; ++i) {
    const word = current.children[i];
    const pct = Math.max(0, Math.min(100, Number(parts[i].fill) || 0));
    word.classList.toggle("sung", pct === 100);
    word.classList.toggle("partial", pct > 0 && pct < 100);
    word.style.setProperty("--fill", pct + "%");
  }
  upcoming.textContent = frame.next || "";
  upcoming.hidden = !frame.next;
  lyrics.hidden = false;
}

// A request waits for the next new sequence, with no fixed post-frame sleep.
// The browser keeps a full-sized transparent canvas and applies the crop offset.
let sequence = "";
async function poll() {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 1200);
  let retry = 0;
  try {
    const response = await fetch("frame" + (sequence ? "?after=" + sequence : ""),
      {cache: "no-store", signal: controller.signal});
    if (!response.ok) throw new Error("Source unavailable");
    if (response.status !== 204) {
      if ((response.headers.get("content-type") || "").startsWith("image/png")) {
        const bitmap = await createImageBitmap(await response.blob());
        const dimensions = response.headers.get("X-FTL-Canvas");
        const offset = response.headers.get("X-FTL-Offset");
        const [width, height] = dimensions ? dimensions.split(",").map(Number) : [bitmap.width, bitmap.height];
        const [x, y] = offset ? offset.split(",").map(Number) : [0, 0];
        if (!lyrics.hidden) clear();
        if (canvas.width !== width || canvas.height !== height) {
          canvas.width = width;
          canvas.height = height;
        }
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        ctx.drawImage(bitmap, x, y);
        bitmap.close();
        canvas.hidden = false;
      } else {
        draw(await response.json());
      }
      sequence = response.headers.get("X-FTL-Sequence") || "";
      if (!sequence) retry = 30; // Old source compatibility.
    }
    lastSuccess = performance.now();
  } catch (_) {
    sequence = "";
    retry = 100;
    if (performance.now() - lastSuccess > 850) clear();
  } finally {
    clearTimeout(timeout);
    if (retry) setTimeout(poll, retry);
    else poll();
  }
}
setInterval(() => {
  if (performance.now() - lastSuccess > 1000 && (!lyrics.hidden || !canvas.hidden)) clear();
}, 200);
poll();
