// Global UI helpers: sidebar drawer, rail collapse, modals, confirmation dialogs,
// tactile ripple effects, pointer spotlight, sortable tables, count-up, loading states

(function () {
  "use strict";

  const appShell = document.getElementById("appShell");
  const railBtn = document.getElementById("railToggleBtn");
  if (appShell && railBtn) {
    if (localStorage.getItem("sidebarCollapsed") === "1") {
      appShell.classList.add("sidebar-collapsed");
    }
    railBtn.addEventListener("click", function () {
      appShell.classList.toggle("sidebar-collapsed");
      localStorage.setItem("sidebarCollapsed", appShell.classList.contains("sidebar-collapsed") ? "1" : "0");
    });
  }

  // Collapsible Sidebar Accordion Sub-Menus
  document.querySelectorAll(".nav-group > .nav-parent-btn").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const group = btn.parentElement;
      if (appShell && appShell.classList.contains("sidebar-collapsed")) {
        appShell.classList.remove("sidebar-collapsed");
        localStorage.setItem("sidebarCollapsed", "0");
        group.classList.add("is-open");
        btn.setAttribute("aria-expanded", "true");
        return;
      }
      const isOpen = group.classList.toggle("is-open");
      btn.setAttribute("aria-expanded", isOpen ? "true" : "false");
    });
  });

  // Mobile Sidebar Drawer (Topbar button & Bottom Navbar "Menu" button)
  const sidebar = document.getElementById("appSidebar");
  const backdrop = document.getElementById("sidebarBackdrop");
  const menuBtn = document.getElementById("mobileMenuBtn");
  const bottomMenuBtn = document.getElementById("mobileBottomMenuBtn");

  function syncMenuExpanded() {
    const isOpen = !!(sidebar && sidebar.classList.contains("open"));
    if (bottomMenuBtn) {
      bottomMenuBtn.setAttribute("aria-expanded", isOpen ? "true" : "false");
      bottomMenuBtn.classList.toggle("active", isOpen);
    }
  }

  function closeSidebar() {
    if (sidebar) sidebar.classList.remove("open");
    if (backdrop) backdrop.classList.remove("open");
    syncMenuExpanded();
  }

  function toggleSidebar() {
    if (!sidebar || !backdrop) return;
    sidebar.classList.toggle("open");
    backdrop.classList.toggle("open");
    syncMenuExpanded();
  }

  if (menuBtn && sidebar && backdrop) {
    menuBtn.addEventListener("click", toggleSidebar);
  }
  if (bottomMenuBtn && sidebar && backdrop) {
    bottomMenuBtn.addEventListener("click", toggleSidebar);
  }
  if (backdrop) {
    backdrop.addEventListener("click", closeSidebar);
  }

  // Modal Open/Close helpers
  window.openModal = function (id) {
    const el = document.getElementById(id);
    if (el) el.classList.add("open");
  };

  window.closeModal = function (id) {
    const el = document.getElementById(id);
    if (el) el.classList.remove("open");
  };

  document.querySelectorAll(".modal-overlay").forEach(function (overlay) {
    overlay.addEventListener("click", function (e) {
      if (e.target === overlay) {
        overlay.classList.remove("open");
      }
    });
  });

  // Esc closes modals and mobile drawer
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") {
      document.querySelectorAll(".modal-overlay.open").forEach(function (m) {
        m.classList.remove("open");
      });
      closeSidebar();
    }
  });

  // Confirmation Dialog for forms with data-confirm
  const confirmModal = document.getElementById("confirmModal");
  const confirmMsg = document.getElementById("confirmModalMessage");
  const confirmBtn = document.getElementById("confirmModalSubmit");
  let pendingForm = null;

  document.querySelectorAll("form[data-confirm]").forEach(function (form) {
    form.addEventListener("submit", function (e) {
      if (form.dataset.confirmed === "true") {
        return;
      }
      e.preventDefault();
      pendingForm = form;
      if (confirmMsg) {
        confirmMsg.textContent = form.getAttribute("data-confirm") || "Apakah Anda yakin ingin melanjutkan tindakan ini?";
      }
      if (confirmModal) {
        confirmModal.classList.add("open");
      } else if (window.confirm(confirmMsg ? confirmMsg.textContent : "Lanjutkan?")) {
        form.dataset.confirmed = "true";
        form.submit();
      }
    });
  });

  if (confirmBtn) {
    confirmBtn.addEventListener("click", function () {
      if (pendingForm) {
        pendingForm.dataset.confirmed = "true";
        pendingForm.submit();
      }
      if (confirmModal) confirmModal.classList.remove("open");
    });
  }

  // Prevent double submission & show loading indicator
  document.querySelectorAll("form").forEach(function (form) {
    form.addEventListener("submit", function () {
      if (form.hasAttribute("data-confirm") && form.dataset.confirmed !== "true") {
        return;
      }
      const submitBtn = form.querySelector('button[type="submit"]');
      if (submitBtn && !submitBtn.disabled && !form.hasAttribute("data-no-disable")) {
        submitBtn.dataset.originalText = submitBtn.innerHTML;
        submitBtn.disabled = true;
        submitBtn.innerHTML = "Memproses...";
      }
    });
  });

  // Auto-dismiss info/success alerts after 6 seconds
  setTimeout(function () {
    document.querySelectorAll(".alert[data-autoclose='true']").forEach(function (al) {
      al.style.opacity = "0";
      al.style.transition = "opacity 0.3s ease";
      setTimeout(function () {
        al.remove();
      }, 300);
    });
  }, 6000);

  // Tactile Ripple Effect on click / touch
  function spawnRipple(el, clientX, clientY) {
    const rect = el.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const size = Math.max(rect.width, rect.height);
    const wave = document.createElement("span");
    wave.className = "ripple-wave";
    wave.style.width = size + "px";
    wave.style.height = size + "px";
    const x = (clientX ? clientX - rect.left : rect.width / 2) - size / 2;
    const y = (clientY ? clientY - rect.top : rect.height / 2) - size / 2;
    wave.style.left = x + "px";
    wave.style.top = y + "px";
    el.appendChild(wave);
    setTimeout(function () {
      wave.remove();
    }, 600);
  }

  document.addEventListener("pointerdown", function (e) {
    const target = e.target.closest(".btn, .kpi-card.clickable, .topbar-pill, .tab-pill, .chart-mode-btn, .nav-parent-btn, .nav-sublink");
    if (target && !target.disabled) {
      spawnRipple(target, e.clientX, e.clientY);
    }
  });

  // Subtle Pointer Spotlight Glow on KPI & Frosted Cards
  document.querySelectorAll(".kpi-card, .card-frosted").forEach(function (card) {
    card.addEventListener("pointermove", function (e) {
      const rect = card.getBoundingClientRect();
      card.style.setProperty("--mx", (e.clientX - rect.left) + "px");
      card.style.setProperty("--my", (e.clientY - rect.top) + "px");
    });
  });

  // Sortable Data Tables (click any column header except Aksi)
  function parseCellValue(text) {
    const trimmed = (text || "").trim();
    if (/^-?Rp\s?[\d.]+$/i.test(trimmed)) {
      return parseInt(trimmed.replace(/[^0-9-]/g, ""), 10) || 0;
    }
    if (/^-?\d+(\.\d+)?$/.test(trimmed)) {
      return parseFloat(trimmed);
    }
    return trimmed.toLowerCase();
  }

  document.querySelectorAll("table.data-table").forEach(function (table) {
    if (table.id === "itemsTable") return; // skip editable form line-items table
    const headers = table.querySelectorAll("thead th");
    const tbody = table.querySelector("tbody");
    if (!tbody || tbody.rows.length <= 1) return;

    headers.forEach(function (th, colIdx) {
      const label = th.textContent.trim().toLowerCase();
      if (!label || label === "aksi") return;
      th.classList.add("sortable");
      th.title = "Klik untuk urutkan kolom";

      th.addEventListener("click", function () {
        const isAsc = !th.classList.contains("sort-asc");
        headers.forEach(function (h) {
          h.classList.remove("sort-asc", "sort-desc");
        });
        th.classList.add(isAsc ? "sort-asc" : "sort-desc");

        const rows = Array.from(tbody.querySelectorAll("tr"));
        rows.sort(function (a, b) {
          const aCell = a.cells[colIdx] ? a.cells[colIdx].textContent : "";
          const bCell = b.cells[colIdx] ? b.cells[colIdx].textContent : "";
          const aVal = parseCellValue(aCell);
          const bVal = parseCellValue(bCell);

          if (typeof aVal === "number" && typeof bVal === "number") {
            return isAsc ? aVal - bVal : bVal - aVal;
          }
          if (aVal < bVal) return isAsc ? -1 : 1;
          if (aVal > bVal) return isAsc ? 1 : -1;
          return 0;
        });

        rows.forEach(function (row) {
          tbody.appendChild(row);
        });
      });
    });
  });

  // Smooth Count-Up Animation for Dashboard Hero & KPI Numbers
  window.formatRupiah = function (num) {
    const val = Math.max(0, parseInt(num || 0, 10) || 0);
    return "Rp " + val.toString().replace(/\B(?=(\d{3})+(?!\d))/g, ".");
  };

  document.querySelectorAll("[data-countup]").forEach(function (el) {
    const target = parseInt(el.dataset.countup || "0", 10);
    if (!target || target <= 0) return;
    const isMoney = el.dataset.format === "money";
    const suffix = el.dataset.suffix || "";
    const duration = 520;
    const start = performance.now();

    function tick(now) {
      const t = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - t, 3);
      const current = Math.round(target * eased);
      el.textContent = (isMoney ? window.formatRupiah(current) : current) + suffix;
      if (t < 1) {
        requestAnimationFrame(tick);
      } else {
        el.textContent = (isMoney ? window.formatRupiah(target) : target) + suffix;
      }
    }
    requestAnimationFrame(tick);
  });

  // Auto Show/Hide (Eye) Toggle for every password input across the app
  const EYE_OPEN_SVG =
    '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
    '<path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/>' +
    '<circle cx="12" cy="12" r="3"/>' +
    '</svg>';
  const EYE_OFF_SVG =
    '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
    '<path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94"/>' +
    '<path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19"/>' +
    '<line x1="1" y1="1" x2="23" y2="23"/>' +
    '</svg>';

  document.querySelectorAll('input[type="password"]').forEach(function (inp) {
    if (inp.dataset.pwToggleInit === "1") return;
    inp.dataset.pwToggleInit = "1";

    const wrap = document.createElement("div");
    wrap.className = "password-field-wrap";
    inp.parentNode.insertBefore(wrap, inp);
    wrap.appendChild(inp);

    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "password-toggle-btn";
    btn.setAttribute("aria-label", "Tampilkan password");
    btn.setAttribute("title", "Tampilkan password");
    btn.innerHTML = EYE_OPEN_SVG;

    btn.addEventListener("click", function () {
      const showing = inp.type === "text";
      inp.type = showing ? "password" : "text";
      btn.innerHTML = showing ? EYE_OPEN_SVG : EYE_OFF_SVG;
      const lbl = showing ? "Tampilkan password" : "Sembunyikan password";
      btn.setAttribute("aria-label", lbl);
      btn.setAttribute("title", lbl);
      inp.focus();
    });
    wrap.appendChild(btn);
  });

  // Rupiah live auto-formatting helper (1000000 -> 1.000.000)
  window.parseMoneyInt = function (raw) {
    if (raw === null || raw === undefined) return 0;
    const digits = String(raw).replace(/[^0-9-]/g, "");
    const n = parseInt(digits, 10);
    return isNaN(n) ? 0 : n;
  };

  function formatDots(raw) {
    const digits = String(raw || "").replace(/[^0-9]/g, "");
    if (!digits) return "";
    return digits.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
  }

  window.bindMoneyInput = function (inp) {
    if (!inp || inp.dataset.moneyInit === "1") return;
    inp.dataset.moneyInit = "1";
    inp.type = "text";
    inp.inputMode = "numeric";
    inp.autocomplete = "off";
    if (inp.value !== "") {
      inp.value = formatDots(inp.value);
    }
    inp.addEventListener("input", function () {
      const selFromRight = inp.value.length - (inp.selectionStart || 0);
      const formatted = formatDots(inp.value);
      inp.value = formatted;
      const newPos = Math.max(0, formatted.length - selFromRight);
      try {
        inp.setSelectionRange(newPos, newPos);
      } catch (e) {}
    });
  };

  document.querySelectorAll('input[data-money="true"]').forEach(window.bindMoneyInput);

  // Strip dots before submit on any form containing data-money inputs
  document.querySelectorAll("form").forEach(function (form) {
    form.addEventListener("submit", function () {
      form.querySelectorAll('input[data-money="true"]').forEach(function (inp) {
        inp.value = inp.value.replace(/\./g, "");
      });
    });
  });

  // Reusable Custom Searchable Autocomplete Dropdown
  window.initAutocomplete = function (opts) {
    const input = opts.input;
    const hidden = opts.hidden;
    const onSelect = opts.onSelect || function () {};
    const getItems = opts.getItems;
    const emptyText = opts.emptyText || "Tidak ditemukan";
    if (!input || !hidden || typeof getItems !== "function") return null;

    let wrap = input.parentElement;
    if (!wrap.classList.contains("ac-wrap")) {
      wrap = document.createElement("div");
      wrap.className = "ac-wrap";
      input.parentNode.insertBefore(wrap, input);
      wrap.appendChild(input);
    }
    const menu = document.createElement("div");
    menu.className = "ac-dropdown";
    wrap.appendChild(menu);

    let activeIdx = -1;
    let currentMatches = [];

    function closeMenu() {
      menu.classList.remove("open");
      activeIdx = -1;
    }

    function pickItem(item) {
      input.value = item.label;
      hidden.value = String(item.id);
      closeMenu();
      onSelect(item);
    }

    function render(query) {
      const q = (query || "").trim().toLowerCase();
      const pool = getItems() || [];
      currentMatches = q
        ? pool.filter(function (it) {
            return (
              (it.label || "").toLowerCase().includes(q) ||
              (it.sub || "").toLowerCase().includes(q) ||
              (it.keywords || "").toLowerCase().includes(q)
            );
          })
        : pool;

      menu.innerHTML = "";
      activeIdx = -1;
      if (currentMatches.length === 0) {
        const em = document.createElement("div");
        em.className = "ac-empty";
        em.textContent = emptyText;
        menu.appendChild(em);
      } else {
        currentMatches.slice(0, 30).forEach(function (item, idx) {
          const el = document.createElement("div");
          el.className = "ac-item";
          const left = document.createElement("div");
          const main = document.createElement("div");
          main.className = "ac-item-main";
          main.textContent = item.label;
          left.appendChild(main);
          if (item.sub) {
            const sub = document.createElement("div");
            sub.className = "ac-item-sub";
            sub.textContent = item.sub;
            left.appendChild(sub);
          }
          el.appendChild(left);
          if (item.meta) {
            const meta = document.createElement("div");
            meta.className = "ac-item-meta";
            meta.textContent = item.meta;
            el.appendChild(meta);
          }
          el.addEventListener("mousedown", function (e) {
            e.preventDefault();
            pickItem(item);
          });
          menu.appendChild(el);
        });
      }
      menu.classList.add("open");
    }

    input.addEventListener("focus", function () {
      render(input.value);
    });
    input.addEventListener("input", function () {
      hidden.value = "";
      onSelect(null);
      render(input.value);
    });
    input.addEventListener("keydown", function (e) {
      const nodes = menu.querySelectorAll(".ac-item");
      if (e.key === "ArrowDown") {
        e.preventDefault();
        if (!menu.classList.contains("open")) render(input.value);
        activeIdx = Math.min(nodes.length - 1, activeIdx + 1);
        nodes.forEach(function (n, i) { n.classList.toggle("active", i === activeIdx); });
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        activeIdx = Math.max(0, activeIdx - 1);
        nodes.forEach(function (n, i) { n.classList.toggle("active", i === activeIdx); });
      } else if (e.key === "Enter" && activeIdx >= 0 && currentMatches[activeIdx]) {
        e.preventDefault();
        pickItem(currentMatches[activeIdx]);
      } else if (e.key === "Escape") {
        closeMenu();
      }
    });
    document.addEventListener("click", function (e) {
      if (!wrap.contains(e.target)) closeMenu();
    });

    return { render: render, close: closeMenu, pick: pickItem };
  };

  // Offline Indonesian date clarity hint below/beside <input type="date">
  const MONTHS_ID = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"];
  function formatIsoToId(iso) {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec((iso || "").trim());
    if (!m) return "";
    const month = MONTHS_ID[parseInt(m[2], 10) - 1];
    return month ? m[3] + " " + month + " " + m[1] : "";
  }
  document.querySelectorAll('input[type="date"]').forEach(function (inp) {
    if (inp.dataset.dateHintInit === "1") return;
    inp.dataset.dateHintInit = "1";
    const hint = document.createElement("span");
    hint.className = "date-id-hint";
    hint.setAttribute("aria-live", "polite");
    const updateHint = function () {
      const txt = formatIsoToId(inp.value);
      hint.textContent = txt ? txt : "";
      hint.style.display = txt ? "inline-block" : "none";
    };
    inp.insertAdjacentElement("afterend", hint);
    inp.addEventListener("input", updateHint);
    inp.addEventListener("change", updateHint);
    updateHint();
  });

  // Offline PCM WAV + Web Audio API sound engine (crisp & loud on mobile and desktop)
  const SOUND_ON_SVG =
    '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
    '<polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/>' +
    '<path d="M15.54 8.46a5 5 0 0 1 0 7.07"/><path d="M19.07 4.93a10 10 0 0 1 0 14.14"/></svg>';
  const SOUND_OFF_SVG =
    '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
    '<polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/>' +
    '<line x1="23" y1="9" x2="17" y2="15"/><line x1="17" y1="9" x2="23" y2="15"/></svg>';

  function buildWavDataUri(notes, totalSec) {
    const sr = 22050;
    const len = Math.floor(sr * totalSec);
    const buf = new ArrayBuffer(44 + len * 2);
    const view = new DataView(buf);
    const writeStr = function (off, s) {
      for (let i = 0; i < s.length; i++) view.setUint8(off + i, s.charCodeAt(i));
    };
    writeStr(0, "RIFF");
    view.setUint32(4, 36 + len * 2, true);
    writeStr(8, "WAVE");
    writeStr(12, "fmt ");
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true); // PCM
    view.setUint16(22, 1, true); // mono
    view.setUint32(24, sr, true);
    view.setUint32(28, sr * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    writeStr(36, "data");
    view.setUint32(40, len * 2, true);

    for (let i = 0; i < len; i++) {
      const t = i / sr;
      let sample = 0;
      for (let n = 0; n < notes.length; n++) {
        const note = notes[n];
        const dt = t - note.start;
        if (dt >= 0 && dt <= note.dur) {
          const attack = Math.min(1, dt / 0.01);
          const env = attack * Math.exp((-4.2 * dt) / note.dur);
          const phase = 2 * Math.PI * note.freq * dt;
          const wave = note.harmonic
            ? 0.72 * Math.sin(phase) + 0.28 * Math.sin(phase * 2)
            : Math.sin(phase);
          sample += wave * env * note.gain;
        }
      }
      const clamped = Math.max(-0.98, Math.min(0.98, sample));
      view.setInt16(44 + i * 2, Math.round(clamped * 32767), true);
    }

    const bytes = new Uint8Array(buf);
    let bin = "";
    const chunk = 0x8000;
    for (let i = 0; i < bytes.length; i += chunk) {
      bin += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
    }
    return "data:audio/wav;base64," + btoa(bin);
  }

  let wavCache = null;
  function getWavCache() {
    if (wavCache) return wavCache;
    wavCache = {
      // Warm ascending chime for new transaction recorded
      receivable: buildWavDataUri([
        { freq: 523.25, start: 0.00, dur: 0.22, gain: 0.55, harmonic: true },  // C5
        { freq: 659.25, start: 0.10, dur: 0.26, gain: 0.55, harmonic: true },  // E5
        { freq: 783.99, start: 0.20, dur: 0.42, gain: 0.62, harmonic: false }, // G5
      ], 0.68),
      // Crisp bright cash-register "ka-ching" bell for payment
      payment: buildWavDataUri([
        { freq: 1318.51, start: 0.00, dur: 0.18, gain: 0.50, harmonic: true },  // E6
        { freq: 1975.53, start: 0.08, dur: 0.48, gain: 0.62, harmonic: true },  // B6
        { freq: 2637.02, start: 0.12, dur: 0.54, gain: 0.34, harmonic: false }, // E7 shimmer
      ], 0.72),
    };
    return wavCache;
  }

  let sharedAudioCtx = null;
  function getAudioCtx() {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return null;
    if (!sharedAudioCtx) sharedAudioCtx = new Ctx();
    return sharedAudioCtx;
  }

  function isSoundEnabled() {
    return localStorage.getItem("soundEnabled") !== "0";
  }

  function playWebAudioFallback(kind) {
    try {
      const ctx = getAudioCtx();
      if (!ctx) return false;
      if (ctx.state === "suspended") ctx.resume().catch(function () {});
      const seq = kind === "payment"
        ? [{ f: 1318.51, s: 0, d: 0.18, g: 0.35 }, { f: 1975.53, s: 0.08, d: 0.45, g: 0.40 }]
        : [{ f: 523.25, s: 0, d: 0.18, g: 0.32 }, { f: 659.25, s: 0.10, d: 0.22, g: 0.32 }, { f: 783.99, s: 0.20, d: 0.36, g: 0.35 }];
      seq.forEach(function (n) {
        const now = ctx.currentTime + n.s;
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = "triangle";
        osc.frequency.setValueAtTime(n.f, now);
        gain.gain.setValueAtTime(0.0001, now);
        gain.gain.linearRampToValueAtTime(n.g, now + 0.015);
        gain.gain.exponentialRampToValueAtTime(0.0001, now + n.d);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(now);
        osc.stop(now + n.d + 0.02);
      });
      return true;
    } catch (e) {
      return false;
    }
  }

  // Returns a Promise<boolean> indicating whether audio actually started playing
  window.playAppSound = function (kind, force) {
    if (!force && !isSoundEnabled()) return Promise.resolve(false);
    const key = kind === "payment" ? "payment" : "receivable";
    try {
      const audio = new Audio(getWavCache()[key]);
      audio.volume = 0.95;
      audio.preload = "auto";
      const p = audio.play();
      if (p && typeof p.then === "function") {
        return p.then(function () {
          return true;
        }).catch(function () {
          return false;
        });
      }
      return Promise.resolve(true);
    } catch (e) {
      return Promise.resolve(playWebAudioFallback(key));
    }
  };

  // Speaker popover button + test buttons (so user can test sound anytime without accidentally muting!)
  const soundBtn = document.getElementById("soundToggleBtn");
  const soundPopover = document.getElementById("soundPopover");
  const soundSwitchBtn = document.getElementById("soundSwitchBtn");

  function syncSoundBtn() {
    const on = isSoundEnabled();
    if (soundBtn) {
      soundBtn.innerHTML = on ? SOUND_ON_SVG : SOUND_OFF_SVG;
      soundBtn.classList.toggle("is-muted", !on);
    }
    if (soundSwitchBtn) {
      soundSwitchBtn.textContent = on ? "Aktif" : "Bisukan";
      soundSwitchBtn.classList.toggle("is-off", !on);
    }
  }
  syncSoundBtn();

  if (soundBtn && soundPopover) {
    soundBtn.addEventListener("click", function (e) {
      e.stopPropagation();
      const open = soundPopover.classList.toggle("open");
      soundBtn.setAttribute("aria-expanded", open ? "true" : "false");
    });
    document.addEventListener("click", function (e) {
      if (!soundPopover.contains(e.target) && !soundBtn.contains(e.target)) {
        soundPopover.classList.remove("open");
        soundBtn.setAttribute("aria-expanded", "false");
      }
    });
  }
  if (soundSwitchBtn) {
    soundSwitchBtn.addEventListener("click", function () {
      const next = !isSoundEnabled();
      localStorage.setItem("soundEnabled", next ? "1" : "0");
      syncSoundBtn();
      if (next) window.playAppSound("receivable", true);
    });
  }
  document.querySelectorAll("[data-sound-test]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      window.playAppSound(btn.dataset.soundTest, true);
    });
  });

  // Trigger pending sound emitted by backend flash after redirect
  let pendingSound = (document.body && document.body.dataset.playSound) || "";
  if (pendingSound && isSoundEnabled()) {
    window.playAppSound(pendingSound).then(function (played) {
      if (played || !pendingSound) {
        pendingSound = "";
        return;
      }
      // Mobile autoplay blocked after HTTP redirect -> show clear tappable toast pill
      const toast = document.createElement("button");
      toast.type = "button";
      toast.className = "sound-unlock-toast no-print";
      toast.innerHTML = pendingSound === "payment"
        ? "🔊 Pembayaran masuk — ketuk untuk bunyikan"
        : "🔊 Transaksi tercatat — ketuk untuk bunyikan";
      const playAndClean = function () {
        const s = pendingSound;
        pendingSound = "";
        toast.remove();
        document.removeEventListener("pointerdown", playAndClean);
        document.removeEventListener("keydown", playAndClean);
        if (s) window.playAppSound(s, true);
      };
      toast.addEventListener("click", function (e) {
        e.stopPropagation();
        playAndClean();
      });
      document.body.appendChild(toast);
      document.addEventListener("pointerdown", playAndClean, { once: true });
      document.addEventListener("keydown", playAndClean, { once: true });
    });
  }

  // Cross-device real-time sound polling (PC, laptop, tablet, & HP — strictly scoped per company)
  function showLiveToast(title, url, kind) {
    const existing = document.getElementById("liveEventToast");
    if (existing) existing.remove();
    const el = document.createElement("a");
    el.id = "liveEventToast";
    el.href = url || "#";
    el.className = "sound-unlock-toast no-print";
    el.innerHTML = (kind === "payment" ? "💰 " : "📄 ") + title;
    document.body.appendChild(el);
    setTimeout(function () {
      if (el.parentNode) el.remove();
    }, 6500);
  }

  if (document.querySelector(".app-shell") && window.fetch) {
    const CURSOR_KEY = "liveSoundCursorV1";
    const loadCursor = function () {
      try {
        return JSON.parse(sessionStorage.getItem(CURSOR_KEY) || "null");
      } catch (e) {
        return null;
      }
    };
    const saveCursor = function (c) {
      try {
        sessionStorage.setItem(CURSOR_KEY, JSON.stringify(c));
      } catch (e) {}
    };

    let hadLocalSound = !!(document.body && document.body.dataset.playSound);

    const pollLiveEvents = function () {
      if (document.hidden) return;
      const cur = loadCursor();
      const qs = cur
        ? "?after_rec=" + cur.max_rec + "&after_pay=" + cur.max_pay + "&after_stl=" + cur.max_stl
        : "?init=1";
      fetch("/notifications/live-events" + qs, { credentials: "same-origin" })
        .then(function (res) {
          if (!res.ok) return null;
          return res.json();
        })
        .then(function (data) {
          if (!data) return;
          saveCursor({ max_rec: data.max_rec, max_pay: data.max_pay, max_stl: data.max_stl });
          if (cur && data.events && data.events.length > 0 && !hadLocalSound) {
            // Prioritaskan suara payment (ka-ching) jika ada pembayaran masuk
            const pick = data.events.find(function (ev) { return ev.kind === "payment"; }) || data.events[0];
            if (isSoundEnabled()) {
              window.playAppSound(pick.kind);
            }
            showLiveToast(pick.title, pick.url, pick.kind);
          }
          hadLocalSound = false;
        })
        .catch(function () {});
    };

    // Sinkronkan cursor awal segera, lalu cek setiap 6 detik
    pollLiveEvents();
    setInterval(pollLiveEvents, 6000);
  }
})();
