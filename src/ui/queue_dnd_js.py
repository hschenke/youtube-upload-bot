"""Client-side JS for the drag-and-drop queue component (safe DOM construction, no innerHTML)."""

from __future__ import annotations

QUEUE_DND_JS = """
const SVG_NS = "http://www.w3.org/2000/svg";
const SAFE_HTTP_RE = /^https?:\\/\\//i;
const SAFE_IMG_DATA_RE = /^data:image\\/(jpeg|png|webp);base64,/i;
const COUNTDOWN_MS = 15000;

function createSvgIcon(viewBox, width, height, nodes) {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", viewBox);
  svg.setAttribute("width", String(width));
  svg.setAttribute("height", String(height));
  svg.setAttribute("fill", "none");
  svg.setAttribute("aria-hidden", "true");
  for (let i = 0; i < nodes.length; i += 1) {
    const spec = nodes[i];
    const el = document.createElementNS(SVG_NS, spec.tag);
    const keys = Object.keys(spec.attrs);
    for (let j = 0; j < keys.length; j += 1) {
      el.setAttribute(keys[j], String(spec.attrs[keys[j]]));
    }
    svg.appendChild(el);
  }
  return svg;
}

function makeGripIcon() {
  return createSvgIcon("0 0 16 16", 14, 16, [
    { tag: "circle", attrs: { cx: 5.5, cy: 3.5, r: 1.3, fill: "currentColor" } },
    { tag: "circle", attrs: { cx: 10.5, cy: 3.5, r: 1.3, fill: "currentColor" } },
    { tag: "circle", attrs: { cx: 5.5, cy: 8, r: 1.3, fill: "currentColor" } },
    { tag: "circle", attrs: { cx: 10.5, cy: 8, r: 1.3, fill: "currentColor" } },
    { tag: "circle", attrs: { cx: 5.5, cy: 12.5, r: 1.3, fill: "currentColor" } },
    { tag: "circle", attrs: { cx: 10.5, cy: 12.5, r: 1.3, fill: "currentColor" } },
  ]);
}

function makePlayIcon() {
  return createSvgIcon("0 0 16 16", 12, 12, [
    { tag: "path", attrs: { d: "M4 2.75L13 8L4 13.25V2.75Z", fill: "currentColor" } },
  ]);
}

function makeSkipIcon() {
  return createSvgIcon("0 0 16 16", 13, 13, [
    { tag: "path", attrs: { d: "M3 3.5L9.5 8L3 12.5V3.5Z", fill: "currentColor" } },
    { tag: "rect", attrs: { x: 11, y: 3.5, width: 2, height: 9, rx: 1, fill: "currentColor" } },
  ]);
}

function makeTrashIcon() {
  return createSvgIcon("0 0 16 16", 14, 14, [
    {
      tag: "path",
      attrs: {
        d: "M2.5 4.2h11M6 4.2V2.8c0-.4.3-.8.8-.8h2.4c.4 0 .8.4.8.8v1.4M4.2 4.2l.6 8.5c0 .7.6 1.3 1.3 1.3h3.8c.7 0 1.3-.6 1.3-1.3l.6-8.5",
        stroke: "currentColor",
        "stroke-width": 1.35,
        "stroke-linecap": "round",
        "stroke-linejoin": "round",
      },
    },
  ]);
}

function formatCountdown(targetMs) {
  const deltaSec = Math.floor((targetMs - Date.now()) / 1000);
  if (deltaSec <= 0) return "(fällig)";
  const totalMins = Math.ceil(deltaSec / 60);
  const hours = Math.floor(totalMins / 60);
  const mins = totalMins % 60;
  return "(in " + String(hours).padStart(2, "0") + ":" + String(mins).padStart(2, "0") + ")";
}

function refreshCountdowns(root) {
  if (!root || document.hidden) return;
  const nodes = root.querySelectorAll(".ytq-timer[data-upload-ts]");
  const nowMs = Date.now();
  for (let i = 0; i < nodes.length; i += 1) {
    const node = nodes[i];
    const targetMs = Number(node.getAttribute("data-upload-ts"));
    if (!Number.isFinite(targetMs)) continue;
    const text = formatCountdown(targetMs);
    if (node.textContent !== text) node.textContent = text;
    node.classList.toggle("ytq-timer--due", targetMs <= nowMs);
  }
}

function findScrollContainer(startEl) {
  let el = startEl;
  while (el && el !== document.body && el !== document.documentElement) {
    const style = window.getComputedStyle(el);
    if ((style.overflowY === "auto" || style.overflowY === "scroll") && el.scrollHeight > el.clientHeight) {
      return el;
    }
    el = el.parentElement;
  }
  return document.querySelector('[data-testid="stMain"]') || document.scrollingElement || document.documentElement;
}

function updateCardPositions(root) {
  const cards = root.querySelectorAll(".ytq-card");
  for (let i = 0; i < cards.length; i += 1) {
    const card = cards[i];
    const isNext = i === 0;
    card.classList.toggle("ytq-card--next", isNext);
    const badge = card.querySelector(".ytq-badge");
    if (badge) {
      badge.textContent = isNext ? "#1 · NEXT" : "#" + String(i + 1);
      badge.classList.toggle("ytq-badge--next", isNext);
    }
  }
}

function getOrderedIds(root) {
  const cards = root.querySelectorAll(".ytq-card");
  const ids = [];
  for (let i = 0; i < cards.length; i += 1) {
    const id = cards[i].getAttribute("data-video-id");
    if (id) ids.push(id);
  }
  return ids;
}

function clearDropHints(root) {
  const hints = root.querySelectorAll(".ytq-drop-before, .ytq-drop-after");
  for (let i = 0; i < hints.length; i += 1) {
    hints[i].classList.remove("ytq-drop-before", "ytq-drop-after");
  }
}

function placeCardRelative(root, dragged, target, insertAfter) {
  if (!dragged || !target || dragged === target) return;
  if (insertAfter) {
    root.insertBefore(dragged, target.nextSibling);
  } else {
    root.insertBefore(dragged, target);
  }
}

function triggerBusyOverlay() {
  try {
    if (typeof window.__ytbotShowBusyOverlay === "function") {
      window.__ytbotShowBusyOverlay();
    }
  } catch (_) {}
}

function buildCard(item, autoUploadEnabled, emitAction) {
  const card = document.createElement("div");
  card.className = "ytq-card" + (item.position === 1 ? " ytq-card--next" : "");
  card.setAttribute("data-video-id", String(item.id || ""));
  card.setAttribute("draggable", "true");

  const grip = document.createElement("div");
  grip.className = "ytq-grip";
  grip.setAttribute("role", "button");
  grip.setAttribute("aria-label", "Reihenfolge per Drag and Drop ändern");
  grip.setAttribute("title", "Ziehen zum Verschieben");
  grip.appendChild(makeGripIcon());
  card.appendChild(grip);

  const rawUrl = String(item.driveUrl || "");
  const isSafeUrl = SAFE_HTTP_RE.test(rawUrl);
  const thumb = document.createElement(isSafeUrl ? "a" : "div");
  thumb.className = "ytq-thumb";
  if (isSafeUrl) {
    thumb.setAttribute("href", rawUrl);
    thumb.setAttribute("target", "_blank");
    thumb.setAttribute("rel", "noopener noreferrer");
    thumb.setAttribute("title", "Video in Google Drive öffnen");
    thumb.setAttribute("aria-label", "Video öffnen: " + String(item.filename || ""));
  }
  const rawThumb = String(item.thumbUri || "");
  if (SAFE_IMG_DATA_RE.test(rawThumb)) {
    const img = document.createElement("img");
    img.src = rawThumb;
    img.alt = "";
    img.loading = "lazy";
    img.decoding = "async";
    img.draggable = false;
    thumb.appendChild(img);
  } else {
    const empty = document.createElement("span");
    empty.className = "ytq-thumb-empty";
    empty.textContent = "🎬";
    thumb.appendChild(empty);
  }
  const pill = document.createElement("span");
  pill.className = "ytq-format-pill";
  pill.textContent = item.isShort ? "Short" : "Video";
  thumb.appendChild(pill);
  if (isSafeUrl) {
    const play = document.createElement("span");
    play.className = "ytq-play";
    const playDot = document.createElement("span");
    playDot.className = "ytq-play-dot";
    playDot.appendChild(makePlayIcon());
    play.appendChild(playDot);
    thumb.appendChild(play);
  }
  card.appendChild(thumb);

  const info = document.createElement("div");
  info.className = "ytq-info";
  const titleRow = document.createElement("div");
  titleRow.className = "ytq-title-row";
  const badge = document.createElement("span");
  badge.className = "ytq-badge" + (item.position === 1 ? " ytq-badge--next" : "");
  badge.textContent = item.position === 1 ? "#1 · NEXT" : "#" + String(item.position || "");
  titleRow.appendChild(badge);
  const nameEl = document.createElement("span");
  nameEl.className = "ytq-filename";
  nameEl.textContent = String(item.filename || "");
  nameEl.title = String(item.filename || "");
  titleRow.appendChild(nameEl);
  info.appendChild(titleRow);

  const metaParts = [item.recordedText, item.resolutionText, item.durationText, item.sizeText];
  if (item.locationName) metaParts.push("📍 " + String(item.locationName));
  const meta = document.createElement("div");
  meta.className = "ytq-meta";
  meta.textContent = metaParts.filter(Boolean).join(" • ");
  info.appendChild(meta);

  if (autoUploadEnabled) {
    const sched = document.createElement("div");
    sched.className = "ytq-schedule";
    const schedLabel = document.createElement("span");
    schedLabel.textContent = "Up: " + String(item.uploadBase || "");
    sched.appendChild(schedLabel);
    if (item.uploadCountdown && Number.isFinite(Number(item.uploadTsMs))) {
      const timer = document.createElement("span");
      timer.className = "ytq-timer" + (item.uploadCountdown === "fällig" ? " ytq-timer--due" : "");
      timer.setAttribute("data-upload-ts", String(item.uploadTsMs));
      timer.textContent = "(" + String(item.uploadCountdown) + ")";
      sched.appendChild(timer);
    }
    info.appendChild(sched);
  } else {
    const paused = document.createElement("div");
    paused.className = "ytq-schedule ytq-schedule--paused";
    paused.textContent = "Auto-Upload pausiert";
    info.appendChild(paused);
  }
  card.appendChild(info);

  const actions = document.createElement("div");
  actions.className = "ytq-actions";
  if (autoUploadEnabled && item.schedDateIso) {
    const skipBtn = document.createElement("button");
    skipBtn.type = "button";
    skipBtn.className = "ytq-btn";
    skipBtn.title = "Diesen Tag überspringen";
    skipBtn.appendChild(makeSkipIcon());
    const skipLbl = document.createElement("span");
    skipLbl.textContent = "Tag überspringen";
    skipBtn.appendChild(skipLbl);
    skipBtn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      triggerBusyOverlay();
      emitAction({ type: "skip_day", videoId: String(item.id || ""), dateIso: String(item.schedDateIso || "") });
    });
    actions.appendChild(skipBtn);
  }

  const delBtn = document.createElement("button");
  delBtn.type = "button";
  delBtn.className = "ytq-btn ytq-btn--icon ytq-btn--danger";
  delBtn.setAttribute("aria-label", "Video löschen: " + String(item.filename || ""));
  delBtn.title = "Aus Queue löschen";
  delBtn.appendChild(makeTrashIcon());
  delBtn.addEventListener("click", (ev) => {
    ev.stopPropagation();
    triggerBusyOverlay();
    emitAction({ type: "delete", videoId: String(item.id || "") });
  });
  actions.appendChild(delBtn);
  card.appendChild(actions);

  return card;
}

export default function(component) {
  const { data, parentElement, setTriggerValue, setStateValue } = component;
  const root = parentElement.querySelector(".ytq-root");
  if (!root) return;

  const payload = data && typeof data === "object" ? data : {};
  const items = Array.isArray(payload.items) ? payload.items : [];
  const autoUploadEnabled = Boolean(payload.autoUploadEnabled);

  const emitAction = (actionPayload) => {
    const enriched = Object.assign({}, actionPayload, {
      eventId: String(Date.now()) + "-" + Math.random().toString(36).slice(2, 9),
    });
    if (typeof setTriggerValue === "function") {
      setTriggerValue("action", enriched);
    } else if (typeof setStateValue === "function") {
      setStateValue("action", enriched);
    }
  };

  root.textContent = "";
  root.classList.remove("is-saving");

  const savingBadge = document.createElement("div");
  savingBadge.className = "ytq-saving";
  savingBadge.textContent = "Reihenfolge wird gespeichert…";
  root.appendChild(savingBadge);

  const dragState = { draggedCard: null, startOrder: [], pointerActive: false, targetCard: null, insertAfter: false };

  const commitOrderIfChanged = () => {
    const nextOrder = getOrderedIds(root);
    const changed =
      nextOrder.length === dragState.startOrder.length &&
      nextOrder.some((id, idx) => id !== dragState.startOrder[idx]);
    updateCardPositions(root);
    if (changed) {
      root.classList.add("is-saving");
      emitAction({ type: "reorder", order: nextOrder });
    }
  };

  const attachDesktopDrag = (card) => {
    card.addEventListener("dragstart", (ev) => {
      const origin = ev.target;
      if (origin && origin.closest && origin.closest("a, button")) {
        ev.preventDefault();
        return;
      }
      dragState.draggedCard = card;
      dragState.startOrder = getOrderedIds(root);
      card.classList.add("ytq-card--dragging");
      if (ev.dataTransfer) {
        ev.dataTransfer.effectAllowed = "move";
        ev.dataTransfer.setData("text/plain", String(card.getAttribute("data-video-id") || ""));
      }
    });

    card.addEventListener("dragend", () => {
      card.classList.remove("ytq-card--dragging");
      clearDropHints(root);
      dragState.draggedCard = null;
      dragState.targetCard = null;
    });

    card.addEventListener("dragover", (ev) => {
      if (!dragState.draggedCard || dragState.draggedCard === card) return;
      ev.preventDefault();
      if (ev.dataTransfer) ev.dataTransfer.dropEffect = "move";
      const rect = card.getBoundingClientRect();
      const insertAfter = ev.clientY > rect.top + rect.height / 2;
      clearDropHints(root);
      card.classList.add(insertAfter ? "ytq-drop-after" : "ytq-drop-before");
      dragState.targetCard = card;
      dragState.insertAfter = insertAfter;
    });

    card.addEventListener("drop", (ev) => {
      if (!dragState.draggedCard) return;
      ev.preventDefault();
      const target = dragState.targetCard || card;
      placeCardRelative(root, dragState.draggedCard, target, dragState.insertAfter);
      clearDropHints(root);
      dragState.draggedCard.classList.remove("ytq-card--dragging");
      commitOrderIfChanged();
      dragState.draggedCard = null;
      dragState.targetCard = null;
    });

    const grip = card.querySelector(".ytq-grip");
    if (grip) {
      grip.addEventListener("pointerdown", (ev) => {
        if (ev.pointerType === "mouse") return;
        ev.preventDefault();
        dragState.pointerActive = true;
        dragState.draggedCard = card;
        dragState.startOrder = getOrderedIds(root);
        card.classList.add("ytq-card--dragging");
        try { grip.setPointerCapture(ev.pointerId); } catch (_) {}
      });

      grip.addEventListener("pointermove", (ev) => {
        if (!dragState.pointerActive || !dragState.draggedCard) return;
        ev.preventDefault();
        const scroller = findScrollContainer(root);
        if (scroller && scroller.scrollBy) {
          if (ev.clientY < 90) scroller.scrollBy(0, -14);
          else if (ev.clientY > window.innerHeight - 90) scroller.scrollBy(0, 14);
        }
        const cards = root.querySelectorAll(".ytq-card");
        let matched = null;
        let after = false;
        for (let i = 0; i < cards.length; i += 1) {
          const c = cards[i];
          if (c === dragState.draggedCard) continue;
          const r = c.getBoundingClientRect();
          if (ev.clientY >= r.top && ev.clientY <= r.bottom) {
            matched = c;
            after = ev.clientY > r.top + r.height / 2;
            break;
          }
        }
        clearDropHints(root);
        if (matched) {
          matched.classList.add(after ? "ytq-drop-after" : "ytq-drop-before");
          dragState.targetCard = matched;
          dragState.insertAfter = after;
        }
      });

      const endTouchDrag = (ev) => {
        if (!dragState.pointerActive) return;
        dragState.pointerActive = false;
        try { grip.releasePointerCapture(ev.pointerId); } catch (_) {}
        if (dragState.draggedCard && dragState.targetCard) {
          placeCardRelative(root, dragState.draggedCard, dragState.targetCard, dragState.insertAfter);
        }
        clearDropHints(root);
        if (dragState.draggedCard) dragState.draggedCard.classList.remove("ytq-card--dragging");
        commitOrderIfChanged();
        dragState.draggedCard = null;
        dragState.targetCard = null;
      };

      grip.addEventListener("pointerup", endTouchDrag);
      grip.addEventListener("pointercancel", endTouchDrag);
    }
  };

  for (let i = 0; i < items.length; i += 1) {
    const card = buildCard(items[i], autoUploadEnabled, emitAction);
    attachDesktopDrag(card);
    root.appendChild(card);
  }

  refreshCountdowns(root);
  if (root.__ytqTimerId) clearInterval(root.__ytqTimerId);
  root.__ytqTimerId = setInterval(() => refreshCountdowns(root), COUNTDOWN_MS);
}
"""
