"""Client-side JS for the smooth pointer drag-and-drop queue list (safe DOM, no innerHTML)."""

from __future__ import annotations

QUEUE_DND_JS = """
const SVG_NS = "http://www.w3.org/2000/svg";
const SAFE_HTTP_RE = /^https?:\\/\\//i;
const SAFE_IMG_DATA_RE = /^data:image\\/(jpeg|png|webp);base64,/i;
const COUNTDOWN_MS = 15000;
const AUTO_SCROLL_TOP_ZONE = 110;
const AUTO_SCROLL_BOTTOM_ZONE = 110;
const AUTO_SCROLL_MIN_SPEED = 4;
const AUTO_SCROLL_MAX_SPEED = 26;
const PENDING_ORDER_TTL_MS = 8000;
const FLIP_MS = 180;
const SETTLE_MS = 140;
const DRAG_EASE = "cubic-bezier(0.22, 1, 0.36, 1)";

function prefersReducedMotion() {
  return Boolean(
    window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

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
    if (el.nodeType === 1) {
      const style = window.getComputedStyle(el);
      if (
        (style.overflowY === "auto" || style.overflowY === "scroll") &&
        el.scrollHeight > el.clientHeight + 2
      ) {
        return el;
      }
    }
    const rootNode = typeof el.getRootNode === "function" ? el.getRootNode() : null;
    el = el.parentElement || (rootNode && rootNode.host) || null;
  }
  const fallbacks = [
    document.querySelector('[data-testid="stMain"]'),
    document.querySelector('[data-testid="stAppViewContainer"]'),
    document.querySelector("section.main"),
    document.scrollingElement,
    document.documentElement,
  ];
  for (let i = 0; i < fallbacks.length; i += 1) {
    const cand = fallbacks[i];
    if (cand && cand.scrollHeight > cand.clientHeight + 2) {
      return cand;
    }
  }
  return document.scrollingElement || document.documentElement;
}

function isDocScroller(scroller) {
  return (
    !scroller ||
    scroller === document.scrollingElement ||
    scroller === document.documentElement ||
    scroller === document.body
  );
}

function getScrollTop(scroller) {
  if (isDocScroller(scroller)) {
    return Number(window.scrollY || window.pageYOffset || 0);
  }
  return Number(scroller.scrollTop || 0);
}

function scrollContainerBy(scroller, dy) {
  if (!dy) return;
  if (isDocScroller(scroller)) {
    window.scrollBy(0, dy);
  } else {
    scroller.scrollTop += dy;
  }
}

function computeAutoScrollDy(clientY) {
  if (clientY < AUTO_SCROLL_TOP_ZONE) {
    const ratio = Math.min(1, Math.max(0, (AUTO_SCROLL_TOP_ZONE - clientY) / AUTO_SCROLL_TOP_ZONE));
    return -(AUTO_SCROLL_MIN_SPEED + (AUTO_SCROLL_MAX_SPEED - AUTO_SCROLL_MIN_SPEED) * ratio * ratio);
  }
  const vh = window.innerHeight || document.documentElement.clientHeight || 800;
  if (clientY > vh - AUTO_SCROLL_BOTTOM_ZONE) {
    const ratio = Math.min(
      1,
      Math.max(0, (clientY - (vh - AUTO_SCROLL_BOTTOM_ZONE)) / AUTO_SCROLL_BOTTOM_ZONE)
    );
    return AUTO_SCROLL_MIN_SPEED + (AUTO_SCROLL_MAX_SPEED - AUTO_SCROLL_MIN_SPEED) * ratio * ratio;
  }
  return 0;
}

function arraysEqual(a, b) {
  if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length) return false;
  for (let i = 0; i < a.length; i += 1) {
    if (a[i] !== b[i]) return false;
  }
  return true;
}

function getCards(root) {
  return Array.prototype.slice.call(root.querySelectorAll(":scope > .ytq-card:not(.ytq-card--floating)"));
}

function getOrderedIds(root) {
  const cards = getCards(root);
  const ids = [];
  for (let i = 0; i < cards.length; i += 1) {
    const id = cards[i].getAttribute("data-video-id");
    if (id) ids.push(id);
  }
  return ids;
}

function updateCardPositions(root) {
  const cards = getCards(root);
  for (let i = 0; i < cards.length; i += 1) {
    const card = cards[i];
    const isNext = i === 0;
    card.classList.toggle("ytq-card--next", isNext);
    const badge = card.querySelector(".ytq-badge");
    if (badge) {
      const nextText = isNext ? "#1 · NEXT" : "#" + String(i + 1);
      if (badge.textContent !== nextText) badge.textContent = nextText;
      badge.classList.toggle("ytq-badge--next", isNext);
    }
  }
}

function triggerBusyOverlay() {
  try {
    if (typeof window.__ytbotShowBusyOverlay === "function") {
      window.__ytbotShowBusyOverlay();
    }
  } catch (_) {}
}

function renderScheduleIntoElement(schedEl, slot, autoUploadEnabled, isNext) {
  if (!schedEl) return;
  schedEl.textContent = "";
  if (autoUploadEnabled && slot) {
    let urgency = String(slot.uploadUrgency || "");
    if (!urgency) {
      const baseText = String(slot.uploadBase || "");
      if (baseText.indexOf("Heute") === 0) urgency = "today";
      else if (baseText.indexOf("Morgen") === 0) urgency = "tomorrow";
    }
    let schedCls = "ytq-schedule";
    if (isNext && urgency === "today") schedCls += " ytq-schedule--today";
    else if (isNext && urgency === "tomorrow") schedCls += " ytq-schedule--tomorrow";
    schedEl.className = schedCls;
    const schedLabel = document.createElement("span");
    schedLabel.textContent = "Up: " + String(slot.uploadBase || "");
    schedEl.appendChild(schedLabel);
    if (slot.uploadCountdown && Number.isFinite(Number(slot.uploadTsMs))) {
      const timer = document.createElement("span");
      timer.className = "ytq-timer" + (slot.uploadCountdown === "fällig" ? " ytq-timer--due" : "");
      timer.setAttribute("data-upload-ts", String(slot.uploadTsMs));
      timer.textContent = "(" + String(slot.uploadCountdown) + ")";
      schedEl.appendChild(timer);
    }
  } else {
    schedEl.className = "ytq-schedule ytq-schedule--paused";
    schedEl.textContent = "Auto-Upload pausiert";
  }
}

function clearDeleteConfirm(root) {
  if (!root) return;
  if (root.__ytqConfirmTimeout) {
    window.clearTimeout(root.__ytqConfirmTimeout);
    root.__ytqConfirmTimeout = null;
  }
  const activeCards = root.querySelectorAll('.ytq-card[data-confirm-delete="1"]');
  for (let i = 0; i < activeCards.length; i += 1) {
    const c = activeCards[i];
    c.removeAttribute("data-confirm-delete");
    const grp = c.querySelector(".ytq-confirm-group");
    if (grp) grp.remove();
    const skipBtn = c.querySelector(".ytq-btn--skip");
    if (skipBtn) skipBtn.hidden = false;
    const delBtn = c.querySelector(".ytq-btn--danger");
    if (delBtn) delBtn.hidden = false;
  }
}

function openDeleteConfirm(root, card) {
  if (!root || !card) return;
  clearDeleteConfirm(root);
  const actions = card.querySelector(".ytq-actions");
  if (!actions) return;

  card.setAttribute("data-confirm-delete", "1");
  const skipBtn = actions.querySelector(".ytq-btn--skip");
  if (skipBtn) skipBtn.hidden = true;
  const delBtn = actions.querySelector(".ytq-btn--danger");
  if (delBtn) delBtn.hidden = true;

  const nameEl = card.querySelector(".ytq-filename");
  const filename = nameEl ? String(nameEl.textContent || "") : "";
  const group = document.createElement("div");
  group.className = "ytq-confirm-group";

  const confirmBtn = document.createElement("button");
  confirmBtn.type = "button";
  confirmBtn.className = "ytq-btn ytq-btn--danger-confirm";
  confirmBtn.textContent = "Ja, löschen";
  confirmBtn.setAttribute("aria-label", "Löschen bestätigen: " + filename);
  confirmBtn.addEventListener("click", (ev) => {
    ev.stopPropagation();
    const emit = root.__ytqEmitAction;
    clearDeleteConfirm(root);
    if (typeof emit !== "function") return;
    triggerBusyOverlay();
    emit({ type: "delete", videoId: String(card.getAttribute("data-video-id") || "") });
  });

  const cancelBtn = document.createElement("button");
  cancelBtn.type = "button";
  cancelBtn.className = "ytq-btn ytq-btn--icon ytq-btn--cancel";
  cancelBtn.textContent = "✕";
  cancelBtn.title = "Abbrechen";
  cancelBtn.setAttribute("aria-label", "Löschen abbrechen");
  cancelBtn.addEventListener("click", (ev) => {
    ev.stopPropagation();
    clearDeleteConfirm(root);
  });

  group.appendChild(confirmBtn);
  group.appendChild(cancelBtn);
  actions.appendChild(group);
}

function ensureSkipButton(card, shouldShow) {
  const actions = card.querySelector(".ytq-actions");
  if (!actions) return;
  let skipBtn = actions.querySelector(".ytq-btn--skip");
  if (shouldShow && !skipBtn) {
    skipBtn = document.createElement("button");
    skipBtn.type = "button";
    skipBtn.className = "ytq-btn ytq-btn--skip";
    skipBtn.title = "Diesen Tag überspringen";
    if (card.getAttribute("data-confirm-delete") === "1") {
      skipBtn.hidden = true;
    }
    skipBtn.appendChild(makeSkipIcon());
    const skipLbl = document.createElement("span");
    skipLbl.textContent = "Tag überspringen";
    skipBtn.appendChild(skipLbl);
    skipBtn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      const root = card.parentElement;
      const emit = root && root.__ytqEmitAction;
      if (typeof emit !== "function") return;
      triggerBusyOverlay();
      emit({
        type: "skip_day",
        videoId: String(card.getAttribute("data-video-id") || ""),
        dateIso: String(card.getAttribute("data-sched-date-iso") || ""),
      });
    });
    actions.insertBefore(skipBtn, actions.firstChild);
  } else if (!shouldShow && skipBtn) {
    skipBtn.remove();
  }
}

function applySlotScheduleToCard(card, slot, autoUploadEnabled, isNext) {
  const dateIso = slot && slot.schedDateIso ? String(slot.schedDateIso) : "";
  card.setAttribute("data-sched-date-iso", dateIso);
  renderScheduleIntoElement(card.querySelector(".ytq-schedule"), slot, autoUploadEnabled, isNext);
  ensureSkipButton(card, Boolean(autoUploadEnabled && dateIso));
}

function applySlotSchedules(root) {
  const slots = Array.isArray(root.__ytqSlotSchedules) ? root.__ytqSlotSchedules : [];
  const autoUploadEnabled = Boolean(root.__ytqAutoUploadEnabled);
  const cards = getCards(root);
  for (let i = 0; i < cards.length; i += 1) {
    applySlotScheduleToCard(cards[i], slots[i] || null, autoUploadEnabled, i === 0);
  }
  refreshCountdowns(root);
}

function buildThumbElement(item) {
  const rawUrl = String(item.driveUrl || "");
  const isSafeUrl = SAFE_HTTP_RE.test(rawUrl);
  const thumb = document.createElement(isSafeUrl ? "a" : "div");
  thumb.className = "ytq-thumb";
  thumb.setAttribute("data-drive-url", isSafeUrl ? rawUrl : "");
  if (isSafeUrl) {
    thumb.setAttribute("href", rawUrl);
    thumb.setAttribute("target", "_blank");
    thumb.setAttribute("rel", "noopener noreferrer");
    thumb.setAttribute("title", "Video in Google Drive öffnen");
    thumb.setAttribute("aria-label", "Video öffnen: " + String(item.filename || ""));
  }
  const rawThumb = String(item.thumbUri || "");
  const validThumb = SAFE_IMG_DATA_RE.test(rawThumb) ? rawThumb : "";
  thumb.setAttribute("data-thumb-uri", validThumb);
  if (validThumb) {
    const img = document.createElement("img");
    img.src = validThumb;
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
  return thumb;
}

function updateCardElement(card, item, position, autoUploadEnabled) {
  const isNext = position === 1;
  card.classList.toggle("ytq-card--next", isNext);
  const badge = card.querySelector(".ytq-badge");
  if (badge) {
    const badgeText = isNext ? "#1 · NEXT" : "#" + String(position);
    if (badge.textContent !== badgeText) badge.textContent = badgeText;
    badge.classList.toggle("ytq-badge--next", isNext);
  }
  const nameEl = card.querySelector(".ytq-filename");
  const filename = String(item.filename || "");
  if (nameEl && nameEl.textContent !== filename) {
    nameEl.textContent = filename;
    nameEl.title = filename;
  }
  const metaParts = [item.recordedText, item.resolutionText, item.durationText, item.sizeText];
  if (item.locationName) metaParts.push("📍 " + String(item.locationName));
  const metaText = metaParts.filter(Boolean).join(" • ");
  const meta = card.querySelector(".ytq-meta");
  if (meta && meta.textContent !== metaText) {
    meta.textContent = metaText;
  }

  const rawUrl = String(item.driveUrl || "");
  const isSafeUrl = SAFE_HTTP_RE.test(rawUrl);
  const nextUrl = isSafeUrl ? rawUrl : "";
  const rawThumb = String(item.thumbUri || "");
  const nextThumb = SAFE_IMG_DATA_RE.test(rawThumb) ? rawThumb : "";
  const existingThumb = card.querySelector(".ytq-thumb");
  if (existingThumb) {
    const prevUrl = existingThumb.getAttribute("data-drive-url") || "";
    const prevThumb = existingThumb.getAttribute("data-thumb-uri") || "";
    if (prevUrl !== nextUrl || prevThumb !== nextThumb) {
      const replacement = buildThumbElement(item);
      existingThumb.replaceWith(replacement);
    } else {
      const pill = existingThumb.querySelector(".ytq-format-pill");
      const fmtText = item.isShort ? "Short" : "Video";
      if (pill && pill.textContent !== fmtText) pill.textContent = fmtText;
      if (isSafeUrl) {
        existingThumb.setAttribute("aria-label", "Video öffnen: " + filename);
      }
    }
  }

  const delBtn = card.querySelector(".ytq-btn--danger");
  if (delBtn) delBtn.setAttribute("aria-label", "Video löschen: " + filename);

  applySlotScheduleToCard(card, item, autoUploadEnabled, isNext);
}

function buildCard(item, position, autoUploadEnabled) {
  const card = document.createElement("div");
  card.className = "ytq-card" + (position === 1 ? " ytq-card--next" : "");
  card.setAttribute("data-video-id", String(item.id || ""));
  card.setAttribute("data-sched-date-iso", String(item.schedDateIso || ""));

  const grip = document.createElement("div");
  grip.className = "ytq-grip";
  grip.setAttribute("role", "button");
  grip.setAttribute("aria-label", "Reihenfolge per Drag and Drop ändern");
  grip.setAttribute("title", "Ziehen zum Verschieben");
  grip.appendChild(makeGripIcon());
  card.appendChild(grip);

  card.appendChild(buildThumbElement(item));

  const info = document.createElement("div");
  info.className = "ytq-info";
  const titleRow = document.createElement("div");
  titleRow.className = "ytq-title-row";
  const badge = document.createElement("span");
  badge.className = "ytq-badge" + (position === 1 ? " ytq-badge--next" : "");
  badge.textContent = position === 1 ? "#1 · NEXT" : "#" + String(position);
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

  const sched = document.createElement("div");
  renderScheduleIntoElement(sched, item, autoUploadEnabled, position === 1);
  info.appendChild(sched);
  card.appendChild(info);

  const actions = document.createElement("div");
  actions.className = "ytq-actions";
  const delBtn = document.createElement("button");
  delBtn.type = "button";
  delBtn.className = "ytq-btn ytq-btn--icon ytq-btn--danger";
  delBtn.setAttribute("aria-label", "Video löschen: " + String(item.filename || ""));
  delBtn.title = "Aus Queue löschen";
  delBtn.appendChild(makeTrashIcon());
  delBtn.addEventListener("click", (ev) => {
    ev.stopPropagation();
    const root = card.parentElement;
    openDeleteConfirm(root, card);
  });
  actions.appendChild(delBtn);
  card.appendChild(actions);

  ensureSkipButton(card, Boolean(autoUploadEnabled && item.schedDateIso));
  return card;
}

function attachPointerDrag(root, card) {
  card.addEventListener("pointerdown", (ev) => {
    if (ev.pointerType === "mouse" && ev.button !== 0) return;
    if (root.__ytqDrag && root.__ytqDrag.active) return;
    const origin = ev.target;
    if (origin && origin.closest && origin.closest("a, button")) return;
    const onGrip = Boolean(origin && origin.closest && origin.closest(".ytq-grip"));
    if (ev.pointerType === "touch" && !onGrip) return;

    const threshold = onGrip ? 4 : 6;
    const pointerId = ev.pointerId;
    const startX = ev.clientX;
    const startY = ev.clientY;
    let begun = false;
    let drag = null;

    const restoreBodyStyles = (prevUserSelect, prevCursor) => {
      document.body.style.userSelect = prevUserSelect;
      document.body.style.cursor = prevCursor;
    };

    const syncGhostTop = () => {
      if (!drag || !drag.ghost) return;
      const rootRect = root.getBoundingClientRect();
      drag.ghost.style.top = (drag.currentClientY - drag.offsetY - rootRect.top) + "px";
    };

    const syncReorderUnderPointer = () => {
      if (!drag) return;
      const ghostCenterY = drag.currentClientY - drag.offsetY + drag.cardHeight / 2;
      const cards = getCards(root);
      let insertBeforeNode = null;
      let passedPlaceholder = false;
      for (let i = 0; i < cards.length; i += 1) {
        const c = cards[i];
        if (c === card) {
          passedPlaceholder = true;
          continue;
        }
        const r = c.getBoundingClientRect();
        const mid = r.top + r.height / 2;
        if (ghostCenterY < mid) {
          insertBeforeNode = c;
          break;
        }
      }
      const currentNext = card.nextElementSibling;
      const targetNext = insertBeforeNode;
      if (passedPlaceholder && targetNext === currentNext) return;
      if (targetNext === card || (!targetNext && card === cards[cards.length - 1])) return;

      const reduce = prefersReducedMotion();
      const beforeTops = new Map();
      if (!reduce) {
        for (let i = 0; i < cards.length; i += 1) {
          if (cards[i] !== card) beforeTops.set(cards[i], cards[i].getBoundingClientRect().top);
        }
      }

      root.insertBefore(card, targetNext);

      if (!reduce) {
        const moved = [];
        for (let i = 0; i < cards.length; i += 1) {
          const sib = cards[i];
          if (sib === card) continue;
          const prevTop = beforeTops.get(sib);
          const nextTop = sib.getBoundingClientRect().top;
          const dy = prevTop - nextTop;
          if (Math.abs(dy) > 0.5) {
            sib.style.transition = "none";
            sib.style.transform = "translate3d(0, " + dy + "px, 0)";
            moved.push(sib);
          }
        }
        if (moved.length > 0) {
          root.getBoundingClientRect();
          for (let i = 0; i < moved.length; i += 1) {
            moved[i].style.transition = "transform " + FLIP_MS + "ms " + DRAG_EASE;
            moved[i].style.transform = "";
          }
          window.setTimeout(() => {
            for (let i = 0; i < moved.length; i += 1) {
              moved[i].style.transition = "";
            }
          }, FLIP_MS + 30);
        }
      }

      updateCardPositions(root);
    };

    const tickAutoScroll = () => {
      if (!drag || !drag.active) return;
      const dy = computeAutoScrollDy(drag.currentClientY);
      if (dy !== 0) {
        const prevTop = getScrollTop(drag.scroller);
        scrollContainerBy(drag.scroller, dy);
        const nextTop = getScrollTop(drag.scroller);
        syncGhostTop();
        if (Math.abs(nextTop - prevTop) > 0.25) {
          syncReorderUnderPointer();
        }
      }
      drag.rafId = window.requestAnimationFrame(tickAutoScroll);
    };

    const beginDrag = (moveEv) => {
      begun = true;
      clearDeleteConfirm(root);
      const cardRect = card.getBoundingClientRect();
      const rootRect = root.getBoundingClientRect();
      const ghost = card.cloneNode(true);
      ghost.classList.add("ytq-card--floating");
      ghost.setAttribute("aria-hidden", "true");
      ghost.style.position = "absolute";
      ghost.style.left = (cardRect.left - rootRect.left) + "px";
      ghost.style.top = (cardRect.top - rootRect.top) + "px";
      ghost.style.width = cardRect.width + "px";
      ghost.style.height = cardRect.height + "px";
      ghost.style.margin = "0";
      ghost.style.zIndex = "9999";
      ghost.style.pointerEvents = "none";

      drag = {
        active: true,
        ghost,
        card,
        scroller: findScrollContainer(root),
        startOrder: getOrderedIds(root),
        offsetY: startY - cardRect.top,
        cardHeight: cardRect.height,
        currentClientY: moveEv.clientY,
        prevUserSelect: document.body.style.userSelect,
        prevCursor: document.body.style.cursor,
        rafId: 0,
        cancel: null,
      };
      drag.cancel = () => finishDrag(true);
      root.__ytqDrag = drag;

      document.body.style.userSelect = "none";
      document.body.style.cursor = "grabbing";
      card.classList.add("ytq-card--placeholder");
      root.appendChild(ghost);
      syncGhostTop();
      drag.rafId = window.requestAnimationFrame(tickAutoScroll);
    };

    const cleanupListeners = () => {
      window.removeEventListener("pointermove", onPointerMove);
      window.removeEventListener("pointerup", onPointerUp);
      window.removeEventListener("pointercancel", onPointerCancel);
    };

    const finishDrag = (aborted) => {
      cleanupListeners();
      if (!begun || !drag) return;
      if (drag.rafId) window.cancelAnimationFrame(drag.rafId);
      drag.active = false;
      restoreBodyStyles(drag.prevUserSelect, drag.prevCursor);
      root.__ytqDrag = null;

      const ghost = drag.ghost;
      const startOrder = drag.startOrder;
      const finalizeDom = () => {
        if (ghost && ghost.parentNode) ghost.remove();
        card.classList.remove("ytq-card--placeholder");
        updateCardPositions(root);
        applySlotSchedules(root);
        if (aborted) return;
        const nextOrder = getOrderedIds(root);
        if (!arraysEqual(startOrder, nextOrder)) {
          root.__ytqStartOrder = startOrder;
          root.__ytqPendingOrder = nextOrder;
          root.__ytqPendingUntil = Date.now() + PENDING_ORDER_TTL_MS;
          const emit = root.__ytqEmitAction;
          if (typeof emit === "function") {
            emit({ type: "reorder", order: nextOrder });
          }
        }
      };

      if (aborted || prefersReducedMotion() || !ghost) {
        finalizeDom();
        return;
      }

      const targetRect = card.getBoundingClientRect();
      const rootRect = root.getBoundingClientRect();
      const currentTop = parseFloat(ghost.style.top) || 0;
      const finalTop = targetRect.top - rootRect.top;
      const deltaY = finalTop - currentTop;
      let settled = false;
      const done = () => {
        if (settled) return;
        settled = true;
        finalizeDom();
      };
      ghost.style.transition = "transform " + SETTLE_MS + "ms " + DRAG_EASE + ", box-shadow " + SETTLE_MS + "ms ease";
      ghost.style.transform = "translate3d(0, " + deltaY + "px, 0) scale(1)";
      ghost.style.boxShadow = "0 4px 16px rgba(0, 0, 0, 0.22)";
      ghost.addEventListener("transitionend", done, { once: true });
      window.setTimeout(done, SETTLE_MS + 40);
    };

    const onPointerMove = (moveEv) => {
      if (moveEv.pointerId !== pointerId) return;
      if (!begun) {
        const dx = Math.abs(moveEv.clientX - startX);
        const dy = Math.abs(moveEv.clientY - startY);
        if (dx < threshold && dy < threshold) return;
        beginDrag(moveEv);
      }
      moveEv.preventDefault();
      drag.currentClientY = moveEv.clientY;
      syncGhostTop();
      syncReorderUnderPointer();
    };

    const onPointerUp = (upEv) => {
      if (upEv.pointerId !== pointerId) return;
      finishDrag(false);
    };

    const onPointerCancel = (cancelEv) => {
      if (cancelEv.pointerId !== pointerId) return;
      finishDrag(true);
    };

    window.addEventListener("pointermove", onPointerMove, { passive: false });
    window.addEventListener("pointerup", onPointerUp);
    window.addEventListener("pointercancel", onPointerCancel);
  });
}

export default function(component) {
  const { data, parentElement, setTriggerValue, setStateValue } = component;
  const root = parentElement.querySelector(".ytq-root");
  if (!root) return undefined;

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

  root.__ytqEmitAction = emitAction;
  root.__ytqAutoUploadEnabled = autoUploadEnabled;
  root.__ytqSlotSchedules = items.map((item) => ({
    uploadBase: item.uploadBase || "",
    uploadCountdown: item.uploadCountdown || "",
    uploadTsMs: item.uploadTsMs,
    uploadUrgency: item.uploadUrgency || "",
    schedDateIso: item.schedDateIso || "",
  }));

  const incomingIds = items.map((item) => String(item.id || ""));
  let keepExistingOrder = false;
  if (root.__ytqPendingOrder && Date.now() < (root.__ytqPendingUntil || 0)) {
    if (arraysEqual(incomingIds, root.__ytqPendingOrder)) {
      root.__ytqPendingOrder = null;
      root.__ytqStartOrder = null;
      root.__ytqPendingUntil = 0;
    } else if (root.__ytqStartOrder && arraysEqual(incomingIds, root.__ytqStartOrder)) {
      keepExistingOrder = true;
    }
  } else if (root.__ytqPendingOrder) {
    root.__ytqPendingOrder = null;
    root.__ytqStartOrder = null;
    root.__ytqPendingUntil = 0;
  }

  const children = Array.prototype.slice.call(root.children);
  const existingById = new Map();
  for (let i = 0; i < children.length; i += 1) {
    const child = children[i];
    if (!child.classList.contains("ytq-card") || child.classList.contains("ytq-card--floating")) {
      child.remove();
      continue;
    }
    const id = child.getAttribute("data-video-id") || "";
    if (id) existingById.set(id, child);
  }

  const itemById = new Map();
  for (let i = 0; i < items.length; i += 1) {
    itemById.set(String(items[i].id || ""), items[i]);
  }

  existingById.forEach((node, id) => {
    if (!itemById.has(id)) {
      node.remove();
      existingById.delete(id);
    }
  });

  if (keepExistingOrder) {
    const currentCards = getCards(root);
    for (let i = 0; i < currentCards.length; i += 1) {
      const card = currentCards[i];
      const id = card.getAttribute("data-video-id") || "";
      const item = itemById.get(id);
      if (item) {
        const slot = root.__ytqSlotSchedules[i] || item;
        updateCardElement(card, Object.assign({}, item, slot), i + 1, autoUploadEnabled);
      }
    }
  } else {
    for (let i = 0; i < items.length; i += 1) {
      const item = items[i];
      const id = String(item.id || "");
      let card = existingById.get(id);
      if (card) {
        updateCardElement(card, item, i + 1, autoUploadEnabled);
      } else {
        card = buildCard(item, i + 1, autoUploadEnabled);
        attachPointerDrag(root, card);
        existingById.set(id, card);
      }
      if (root.children[i] !== card) {
        root.insertBefore(card, root.children[i] || null);
      }
    }
  }

  refreshCountdowns(root);
  if (root.__ytqTimerId) clearInterval(root.__ytqTimerId);
  root.__ytqTimerId = setInterval(() => refreshCountdowns(root), COUNTDOWN_MS);

  if (root.__ytqDocClickHandler) {
    document.removeEventListener("click", root.__ytqDocClickHandler);
  }
  if (root.__ytqDocKeyHandler) {
    document.removeEventListener("keydown", root.__ytqDocKeyHandler);
  }
  root.__ytqDocClickHandler = (ev) => {
    if (!root.querySelector('.ytq-card[data-confirm-delete="1"]')) return;
    const path = typeof ev.composedPath === "function" ? ev.composedPath() : [];
    for (let i = 0; i < path.length; i += 1) {
      const node = path[i];
      if (node && node.classList && node.classList.contains("ytq-confirm-group")) return;
    }
    const target = ev.target;
    if (target && target.closest && target.closest(".ytq-confirm-group")) return;
    clearDeleteConfirm(root);
  };
  root.__ytqDocKeyHandler = (ev) => {
    if (ev.key === "Escape") clearDeleteConfirm(root);
  };
  document.addEventListener("click", root.__ytqDocClickHandler);
  document.addEventListener("keydown", root.__ytqDocKeyHandler);

  return () => {
    if (root.__ytqTimerId) {
      clearInterval(root.__ytqTimerId);
      root.__ytqTimerId = null;
    }
    if (root.__ytqDocClickHandler) {
      document.removeEventListener("click", root.__ytqDocClickHandler);
      root.__ytqDocClickHandler = null;
    }
    if (root.__ytqDocKeyHandler) {
      document.removeEventListener("keydown", root.__ytqDocKeyHandler);
      root.__ytqDocKeyHandler = null;
    }
    if (root.__ytqDrag && root.__ytqDrag.active && typeof root.__ytqDrag.cancel === "function") {
      root.__ytqDrag.cancel();
    }
  };
}
"""
