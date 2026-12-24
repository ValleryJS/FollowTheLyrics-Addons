"use strict";
const stage = document.getElementById("stage");
const lyrics = document.getElementById("lyrics");
const current = document.getElementById("current");
const upcoming = document.getElementById("upcoming");
let previousStyle = "";
let previousWords = "";
let previousText = "";
let lastSuccess = 0;

function clear() {
  lyrics.hidden = true;
  current.replaceChildren();
  upcoming.textContent = "";
  previousWords = previousText = "";
}

function draw(frame) {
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

async function poll() {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 650);
  try {
    const response = await fetch("state", {cache: "no-store", signal: controller.signal});
    if (!response.ok) throw new Error("Source unavailable");
    draw(await response.json());
    lastSuccess = performance.now();
  } catch (_) {
    if (performance.now() - lastSuccess > 850) clear();
  } finally {
    clearTimeout(timeout);
    setTimeout(poll, 80);
  }
}
setInterval(() => {
  if (performance.now() - lastSuccess > 1000 && !lyrics.hidden) clear();
}, 200);
poll();
