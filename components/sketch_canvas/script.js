const PEN = { color: "#111", width: 3.5 };
const ERASER = { color: "#fff", width: 26 };
const MAX_UNDO_STEPS = 30;
const AUTO_SEND_DELAY_MS = 700;

const HINT_EMPTY = "Boxes for sections, an X for pictures, wavy lines for text.";
const HINT_CLEARED = "Cleared. " + HINT_EMPTY;
const HINT_SAVED = "Got it. Keep drawing, or press Make it!";

const canvas = document.getElementById("pad");
const ctx = canvas.getContext("2d");
const hint = document.getElementById("hint");
const penBtn = document.getElementById("penBtn");
const eraserBtn = document.getElementById("eraserBtn");

let currentTool = PEN;
let isDrawing = false;
let hasUnsentChanges = false;
let sendTimer = null;
const undoStack = [];

function sendToStreamlit(type, data) {
  window.parent.postMessage({ isStreamlitMessage: true, type, ...data }, "*");
}

function sendDrawing(dataUrl) {
  sendToStreamlit("streamlit:setComponentValue", { value: dataUrl, dataType: "json" });
}

function fitFrameToContent() {
  sendToStreamlit("streamlit:setFrameHeight", { height: document.body.scrollHeight + 4 });
}

function fillWhite() {
  ctx.fillStyle = "#fff";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
}

function getCanvasPoint(event) {
  const rect = canvas.getBoundingClientRect();
  return [
    (event.clientX - rect.left) * canvas.width / rect.width,
    (event.clientY - rect.top) * canvas.height / rect.height,
  ];
}

function saveUndoSnapshot() {
  undoStack.push(ctx.getImageData(0, 0, canvas.width, canvas.height));
  if (undoStack.length > MAX_UNDO_STEPS) undoStack.shift();
}

function canvasHasInk() {
  const pixels = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
  const STEP = 16; 
  for (let i = 0; i < pixels.length; i += STEP) {
    if (pixels[i] < 128) return true;
  }
  return false;
}

function scheduleSend() {
  clearTimeout(sendTimer);
  sendTimer = setTimeout(sendIfChanged, AUTO_SEND_DELAY_MS);
}

function sendIfChanged() {
  if (!hasUnsentChanges) return;
  hasUnsentChanges = false;

  const hasInk = canvasHasInk();
  sendDrawing(hasInk ? canvas.toDataURL("image/png") : "");
  hint.textContent = hasInk ? HINT_SAVED : HINT_EMPTY;
}

function markChanged() {
  hasUnsentChanges = true;
  scheduleSend();
}

function startStroke(event) {
  saveUndoSnapshot();
  isDrawing = true;
  canvas.setPointerCapture(event.pointerId);
  ctx.beginPath();
  ctx.moveTo(...getCanvasPoint(event));
}

function continueStroke(event) {
  if (!isDrawing) return;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.strokeStyle = currentTool.color;
  ctx.lineWidth = currentTool.width;
  ctx.lineTo(...getCanvasPoint(event));
  ctx.stroke();
}

function endStroke() {
  if (!isDrawing) return;
  isDrawing = false;
  markChanged();
}

canvas.addEventListener("pointerdown", startStroke);
canvas.addEventListener("pointermove", continueStroke);
["pointerup", "pointerleave", "pointercancel"].forEach(name =>
  canvas.addEventListener(name, endStroke)
);

function selectTool(tool) {
  currentTool = tool;
  penBtn.classList.toggle("active", tool === PEN);
  eraserBtn.classList.toggle("active", tool === ERASER);
}

function undo() {
  if (undoStack.length === 0) return;
  ctx.putImageData(undoStack.pop(), 0, 0);
  markChanged();
}

function clearCanvas() {
  saveUndoSnapshot();
  fillWhite();
  hasUnsentChanges = false;
  clearTimeout(sendTimer);
  sendDrawing("");
  hint.textContent = HINT_CLEARED;
}

penBtn.onclick = () => selectTool(PEN);
eraserBtn.onclick = () => selectTool(ERASER);
document.getElementById("undoBtn").onclick = undo;
document.getElementById("clearBtn").onclick = clearCanvas;


fillWhite();
hint.textContent = HINT_EMPTY;

window.addEventListener("message", event => {
  if (event.data && event.data.type === "streamlit:render") fitFrameToContent();
});
window.addEventListener("resize", fitFrameToContent);

sendToStreamlit("streamlit:componentReady", { apiVersion: 1 });
setTimeout(fitFrameToContent, 50);
