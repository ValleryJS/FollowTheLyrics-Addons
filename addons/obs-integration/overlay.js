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

// The versioned endpoint returns an explicit canvas envelope plus cropped PNG.
// Do not ever use bitmap dimensions as canvas dimensions: a crop describes only
// the visible pixels and must not be centred or scaled to fill the source.
let sequence = "";
async function drawNative(response) {
  const data = await response.arrayBuffer();
  if (data.byteLength <= 24) throw new Error("Missing frame envelope");
  const header = new DataView(data, 0, 24);
  if (header.getUint32(0) !== 0x46544c32) throw new Error("Invalid frame envelope");
  const seq = header.getUint32(4);
  const width = header.getUint32(8), height = header.getUint32(12);
  const x = header.getUint32(16), y = header.getUint32(20);
  if (!width || !height || width > 2560 || height > 1920 || x >= width || y >= height)
    throw new Error("Invalid canvas geometry");
  const bitmap = await createImageBitmap(new Blob([data.slice(24)], {type: "image/png"}));
  try {
    if (x + bitmap.width > width || y + bitmap.height > height)
      throw new Error("Crop exceeds canvas");
    if (!lyrics.hidden) clear();
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width;
      canvas.height = height;
    }
    ctx.clearRect(0, 0, width, height);
    ctx.drawImage(bitmap, x, y);
    canvas.hidden = false;
    return String(seq);
  } finally {
    bitmap.close();
  }
}

async function poll() {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 1200);
  let retry = 0;
  try {
    const response = await fetch("frame-v2" + (sequence ? "?after=" + sequence : ""),
      {cache: "no-store", signal: controller.signal});
    if (!response.ok) throw new Error("Source unavailable");
    if (response.status !== 204) {
      const type = response.headers.get("content-type") || "";
      if (type.startsWith("application/octet-stream")) {
        sequence = await drawNative(response);
      } else if (type.startsWith("application/json")) {
        const frame = await response.json();
        draw(frame);
        sequence = String(frame.sequence ?? "");
      } else {
        // Never stretch an unexpected bare image across the browser source.
        clear();
        throw new Error("Unsupported frame protocol");
      }
      if (!sequence) retry = 30;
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
