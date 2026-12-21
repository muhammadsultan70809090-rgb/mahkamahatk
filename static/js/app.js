/* ==========================================================================
   MahkamahJanthoATK - Perilaku antarmuka (tanpa pustaka eksternal)
   ========================================================================== */
(function () {
  "use strict";

  const $ = (selector, root) => (root || document).querySelector(selector);
  const $$ = (selector, root) => Array.from((root || document).querySelectorAll(selector));

  /* ------------------------------------------------------------------------
     Modal (dialog)
     ------------------------------------------------------------------------ */
  function syncModalState() {
    document.body.classList.toggle("modal-open", $$("dialog[open]").length > 0);
  }

  function openModal(id) {
    const dialog = document.getElementById(id);
    if (!dialog) return null;
    if (typeof dialog.showModal === "function") {
      if (!dialog.open) dialog.showModal();
    } else {
      dialog.setAttribute("open", "");
    }
    syncModalState();
    return dialog;
  }

  function closeModal(dialog) {
    if (!dialog) return;
    if (typeof dialog.close === "function") dialog.close();
    else dialog.removeAttribute("open");
    syncModalState();
  }

  document.addEventListener("click", (event) => {
    const opener = event.target.closest("[data-open-modal]");
    if (opener) {
      openModal(opener.dataset.openModal);
      return;
    }
    const closer = event.target.closest("[data-modal-close]");
    if (closer) {
      closeModal(closer.closest("dialog"));
      return;
    }
    if (event.target instanceof HTMLDialogElement && event.target.open) {
      const rect = event.target.getBoundingClientRect();
      const inside = event.clientX >= rect.left && event.clientX <= rect.right &&
                     event.clientY >= rect.top && event.clientY <= rect.bottom;
      if (!inside) closeModal(event.target);
    }
  });

  $$("dialog").forEach((dialog) => {
    dialog.addEventListener("close", syncModalState);
    dialog.addEventListener("click", (event) => {
      if (event.target === dialog) closeModal(dialog);
    });
  });

  /* ------------------------------------------------------------------------
     Toast / notifikasi
     ------------------------------------------------------------------------ */
  function dismissToast(toast) {
    if (!toast || toast.classList.contains("hide")) return;
    toast.classList.add("hide");
    setTimeout(() => toast.remove(), 230);
  }

  $$(".toast").forEach((toast) => {
    const delay = toast.classList.contains("toast-error") || toast.classList.contains("toast-warning") ? 11000 : 6000;
    const timer = setTimeout(() => dismissToast(toast), delay);
    toast.addEventListener("mouseenter", () => clearTimeout(timer), { once: true });
    const button = $("[data-dismiss-toast]", toast);
    if (button) button.addEventListener("click", () => dismissToast(toast));
  });

  /* ------------------------------------------------------------------------
     Sidebar responsif
     ------------------------------------------------------------------------ */
  const menuToggle = $("#menuToggle");
  const sidebar = $("#sidebar");
  const sidebarOverlay = $("#sidebarOverlay");

  function setSidebar(open) {
    document.body.classList.toggle("sidebar-open", open);
    if (menuToggle) menuToggle.setAttribute("aria-expanded", open ? "true" : "false");
    if (sidebarOverlay) sidebarOverlay.hidden = !open;
  }

  if (menuToggle && sidebar) {
    menuToggle.addEventListener("click", () => setSidebar(!document.body.classList.contains("sidebar-open")));
  }
  if (sidebarOverlay) sidebarOverlay.addEventListener("click", () => setSidebar(false));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && document.body.classList.contains("sidebar-open")) setSidebar(false);
  });
  window.addEventListener("resize", () => {
    if (window.innerWidth > 900 && document.body.classList.contains("sidebar-open")) setSidebar(false);
  });

  /* ------------------------------------------------------------------------
     Konfirmasi dan pencegahan kirim ganda
     ------------------------------------------------------------------------ */
  document.addEventListener("submit", (event) => {
    const form = event.target;
    if (event.defaultPrevented) return;
    const message = form.dataset.confirm;
    if (message && !window.confirm(message)) {
      event.preventDefault();
      return;
    }
    const submitter = event.submitter || form.querySelector('button[type="submit"]');
    if (submitter && !submitter.dataset.noDisable) {
      setTimeout(() => {
        if (!submitter.disabled) {
          submitter.disabled = true;
          submitter.classList.add("js-disabled");
          if (!submitter.dataset.originalText) submitter.dataset.originalText = submitter.innerHTML;
          submitter.setAttribute("aria-busy", "true");
        }
      }, 0);
    }
  });

  window.addEventListener("pageshow", () => {
    $$("button.js-disabled").forEach((button) => {
      button.disabled = false;
      button.classList.remove("js-disabled");
      button.removeAttribute("aria-busy");
      if (button.dataset.originalText) button.innerHTML = button.dataset.originalText;
    });
  });

  // Form filter dengan atribut data-auto-submit langsung dikirim saat nilai berubah.
  $$("[data-auto-submit]").forEach((field) => {
    field.addEventListener("change", () => {
      const form = field.closest("form");
      if (form) form.requestSubmit ? form.requestSubmit() : form.submit();
    });
  });

  $$("[data-print]").forEach((button) => button.addEventListener("click", () => window.print()));

  /* ------------------------------------------------------------------------
     Helper status pill
     ------------------------------------------------------------------------ */
  const STATUS_CLASS = { "Tersedia": "green", "Aman": "green", "Menipis": "yellow", "Habis": "red", "Nonaktif": "gray", "Pending": "yellow", "Disetujui": "blue", "Ditolak": "red", "Diproses": "purple", "Selesai": "green", "IN": "green", "OUT": "blue" };
  function setPill(el, text) {
    if (!el) return;
    el.className = "pill " + (STATUS_CLASS[text] || "gray");
    el.innerHTML = "";
    const dot = document.createElement("span");
    dot.className = "pill-dot";
    el.appendChild(dot);
    el.appendChild(document.createTextNode(text || "-"));
  }

  /* ------------------------------------------------------------------------
     Katalog pegawai: modal detail barang
     ------------------------------------------------------------------------ */
  const itemDetailModal = $("#itemDetailModal");
  if (itemDetailModal) {
    $$(".js-item-detail").forEach((button) => {
      button.addEventListener("click", () => {
        const d = button.dataset;
        const set = (id, value) => { const el = document.getElementById(id); if (el) el.textContent = value || "-"; };
        set("detailCode", d.code);
        set("detailName", d.name);
        set("detailCategory", d.category);
        set("detailUnit", d.unit);
        set("detailStock", d.stock + " " + (d.unit || ""));
        set("detailMin", d.min + " " + (d.unit || ""));
        set("detailDesc", d.description || "Tidak ada keterangan tambahan.");
        set("detailUpdated", d.updated || "-");
        setPill($("#detailStatus"), d.status);
        openModal("itemDetailModal");
      });
    });
  }

  /* ------------------------------------------------------------------------
     Admin barang: tambah / edit melalui modal
     ------------------------------------------------------------------------ */
  const itemModal = $("#itemModal");
  if (itemModal) {
    const form = $("#itemForm");
    const stockGroup = $("#itemStockGroup");
    const stockInput = $("#itemStock");
    const currentStock = $("#itemStockCurrent");
    const title = $("#itemModalTitle");

    $("[data-item-add]")?.addEventListener("click", () => {
      form.reset();
      form.action = form.dataset.createUrl;
      title.textContent = "Tambah Barang";
      stockGroup.classList.remove("hidden");
      stockInput.required = true;
      stockInput.value = "0";
      currentStock.classList.add("hidden");
      const active = $("#itemActive");
      if (active) active.checked = true;
      openModal("itemModal");
      setTimeout(() => $("#itemCode")?.focus(), 60);
    });

    $$(".js-item-edit").forEach((button) => {
      button.addEventListener("click", () => {
        const d = button.dataset;
        form.reset();
        form.action = d.editUrl;
        title.textContent = "Edit Barang";
        const set = (id, value) => { const el = document.getElementById(id); if (el) el.value = value || ""; };
        set("itemCode", d.code);
        set("itemName", d.name);
        set("itemCategory", d.category);
        set("itemUnit", d.unit);
        set("itemMinStock", d.min);
        set("itemDescription", d.description);
        const active = $("#itemActive");
        if (active) active.checked = d.active === "1";
        stockGroup.classList.add("hidden");
        stockInput.required = false;
        currentStock.classList.remove("hidden");
        const label = $("#itemStockCurrentLabel");
        if (label) label.textContent = "Stok saat ini: " + d.stock + " " + d.unit + " (ubah lewat menu Manajemen Stok / transaksi)";
        openModal("itemModal");
        setTimeout(() => $("#itemCode")?.focus(), 60);
      });
    });
  }

  /* ------------------------------------------------------------------------
     Admin kategori dan unit kerja: modal tambah / edit
     ------------------------------------------------------------------------ */
  const categoryModal = $("#categoryModal");
  if (categoryModal) {
    const form = $("#categoryForm");
    const title = $("#categoryModalTitle");
    $("[data-cat-add]")?.addEventListener("click", () => {
      form.reset();
      form.action = form.dataset.createUrl;
      title.textContent = "Tambah Kategori";
      openModal("categoryModal");
      setTimeout(() => $("#catName")?.focus(), 60);
    });
    $$(".js-cat-edit").forEach((button) => {
      button.addEventListener("click", () => {
        const d = button.dataset;
        form.reset();
        form.action = d.editUrl;
        title.textContent = "Edit Kategori";
        $("#catName").value = d.name || "";
        $("#catDescription").value = d.description || "";
        openModal("categoryModal");
        setTimeout(() => $("#catName")?.focus(), 60);
      });
    });
  }

  const unitModal = $("#unitModal");
  if (unitModal) {
    const form = $("#unitForm");
    const title = $("#unitModalTitle");
    $("[data-unit-add]")?.addEventListener("click", () => {
      form.reset();
      form.action = form.dataset.createUrl;
      title.textContent = "Tambah Unit Kerja";
      openModal("unitModal");
      setTimeout(() => $("#unitName")?.focus(), 60);
    });
    $$(".js-unit-edit").forEach((button) => {
      button.addEventListener("click", () => {
        const d = button.dataset;
        form.reset();
        form.action = d.editUrl;
        title.textContent = "Edit Unit Kerja";
        $("#unitName").value = d.name || "";
        openModal("unitModal");
        setTimeout(() => $("#unitName")?.focus(), 60);
      });
    });
  }

  /* ------------------------------------------------------------------------
     Admin pengguna: modal tambah / edit
     ------------------------------------------------------------------------ */
  const userModal = $("#userModal");
  if (userModal) {
    const form = $("#userForm");
    const title = $("#userModalTitle");
    const password = $("#userPassword");
    const passwordLabel = $("#userPasswordLabel");
    const passwordHint = $("#userPasswordHint");
    const selfNote = $("#userSelfNote");

    $("[data-user-add]")?.addEventListener("click", () => {
      form.reset();
      form.action = form.dataset.createUrl;
      title.textContent = "Tambah Pengguna";
      password.required = true;
      passwordLabel.textContent = "Password";
      passwordHint.textContent = "Minimal 8 karakter.";
      selfNote.classList.add("hidden");
      const active = $("#userActive");
      if (active) active.checked = true;
      openModal("userModal");
      setTimeout(() => $("#userUsername")?.focus(), 60);
    });

    $$(".js-user-edit").forEach((button) => {
      button.addEventListener("click", () => {
        const d = button.dataset;
        form.reset();
        form.action = d.editUrl;
        title.textContent = "Edit Pengguna";
        const set = (id, value) => { const el = document.getElementById(id); if (el) el.value = value || ""; };
        set("userUsername", d.username);
        set("userFullName", d.fullName);
        set("userNip", d.nip);
        set("userUnit", d.unitId);
        set("userRole", d.roleId);
        set("userPassword", "");
        const active = $("#userActive");
        if (active) active.checked = d.active === "1";
        password.required = false;
        passwordLabel.textContent = "Password Baru (opsional)";
        passwordHint.textContent = "Kosongkan bila tidak ingin mengubah password. Minimal 8 karakter bila diisi.";
        selfNote.classList.toggle("hidden", d.self !== "1");
        openModal("userModal");
        setTimeout(() => $("#userFullName")?.focus(), 60);
      });
    });
  }

  /* ------------------------------------------------------------------------
     Formulir permintaan ATK multi-barang
     ------------------------------------------------------------------------ */
  const requestForm = $("#requestForm");
  if (requestForm) {
    const rows = $("#requestRows");
    const template = $("#requestRowTemplate");
    const addButton = $("#addRequestRow");
    const errorBox = $("#requestError");

    function updateRow(row) {
      const select = $(".req-item", row);
      const qty = $(".req-qty", row);
      const hint = $(".stock-hint", row);
      const option = select.options[select.selectedIndex];
      const stock = option ? parseInt(option.dataset.stock || "0", 10) : 0;
      const unit = option ? option.dataset.unit || "" : "";
      const min = option ? parseInt(option.dataset.min || "0", 10) : 0;
      qty.max = option ? String(stock) : "";
      if (!option || !option.value) {
        hint.textContent = "Pilih barang terlebih dahulu.";
        hint.classList.remove("warn");
        return;
      }
      if (stock <= 0) {
        hint.textContent = "Stok habis. Barang ini tidak dapat diminta.";
        hint.classList.add("warn");
        return;
      }
      const requested = parseInt(qty.value || "0", 10);
      hint.textContent = "Stok tersedia: " + stock + " " + unit + " (minimum " + min + " " + unit + ")";
      hint.classList.toggle("warn", requested > stock);
      if (requested > stock) hint.textContent = "Jumlah melebihi stok tersedia (" + stock + " " + unit + ").";
    }

    function updateRemoveButtons() {
      const all = $$(".request-row", rows);
      all.forEach((row) => {
        const remove = $(".row-remove", row);
        if (remove) remove.classList.toggle("hidden", all.length === 1);
      });
    }

    function bindRow(row) {
      const select = $(".req-item", row);
      const qty = $(".req-qty", row);
      const remove = $(".row-remove", row);
      select.addEventListener("change", () => updateRow(row));
      qty.addEventListener("input", () => updateRow(row));
      remove?.addEventListener("click", () => {
        if ($$(".request-row", rows).length > 1) {
          row.remove();
          updateRemoveButtons();
        }
      });
      updateRow(row);
    }

    $$(".request-row", rows).forEach(bindRow);
    updateRemoveButtons();

    addButton?.addEventListener("click", () => {
      if ($$(".request-row", rows).length >= 30) {
        window.alert("Maksimal 30 jenis barang dalam satu permintaan.");
        return;
      }
      const fragment = template.content.cloneNode(true);
      const row = fragment.querySelector(".request-row");
      rows.appendChild(fragment);
      const newRow = rows.lastElementChild;
      if (newRow) {
        bindRow(newRow);
        updateRemoveButtons();
        $(".req-item", newRow)?.focus();
      }
    });

    requestForm.addEventListener("submit", (event) => {
      const all = $$(".request-row", rows);
      const seen = new Set();
      let message = "";
      if (!all.length) message = "Tambahkan minimal satu barang yang diminta.";
      for (const row of all) {
        if (message) break;
        const select = $(".req-item", row);
        const qtyInput = $(".req-qty", row);
        const option = select.options[select.selectedIndex];
        if (!option || !option.value) {
          message = "Pilih barang pada setiap baris permintaan.";
          break;
        }
        if (seen.has(option.value)) {
          message = "Barang yang sama tidak boleh dipilih lebih dari sekali. Gabungkan jumlahnya dalam satu baris.";
          break;
        }
        seen.add(option.value);
        const qty = Number(qtyInput.value);
        const stock = parseInt(option.dataset.stock || "0", 10);
        if (!Number.isInteger(qty) || qty < 1) {
          message = "Jumlah untuk " + option.dataset.name + " minimal 1 dan harus bilangan bulat.";
          break;
        }
        if (qty > stock) {
          message = "Jumlah " + option.dataset.name + " (" + qty + ") melebihi stok tersedia (" + stock + ").";
          break;
        }
      }
      if (message) {
        event.preventDefault();
        errorBox.textContent = message;
        errorBox.classList.remove("hidden");
        errorBox.scrollIntoView({ behavior: "smooth", block: "center" });
        return;
      }
      errorBox.classList.add("hidden");
    });
  }

  /* ------------------------------------------------------------------------
     Detail permintaan: catatan penolakan wajib
     ------------------------------------------------------------------------ */
  const approvalForm = $("#approvalForm");
  if (approvalForm) {
    const note = $("#approvalNote");
    const hint = $("#approvalNoteHint");
    const radios = $$('input[name="decision"]', approvalForm);
    function syncNote() {
      const selected = radios.find((radio) => radio.checked);
      const reject = selected && selected.value === "Ditolak";
      note.required = !!reject;
      if (hint) hint.textContent = reject ? "Wajib diisi: jelaskan alasan penolakan kepada pemohon." : "Opsional untuk persetujuan. Tuliskan instruksi tambahan bila perlu.";
      const approveButton = $("#btnApprove");
      const rejectButton = $("#btnReject");
      const value = selected ? selected.value : "";
      approveButton?.classList.toggle("active-choice", value === "Disetujui");
      rejectButton?.classList.toggle("active-choice", value === "Ditolak");
    }
    radios.forEach((radio) => radio.addEventListener("change", syncNote));
    syncNote();
    approvalForm.addEventListener("submit", (event) => {
      const selected = radios.find((radio) => radio.checked);
      if (!selected) {
        event.preventDefault();
        window.alert("Pilih keputusan: Setujui atau Tolak.");
        return;
      }
      if (selected.value === "Ditolak" && !note.value.trim()) {
        event.preventDefault();
        note.focus();
        note.reportValidity();
        return;
      }
      const text = selected.value === "Disetujui"
        ? "Setujui permintaan ini? Keputusan tidak dapat diubah."
        : "Tolak permintaan ini? Keputusan tidak dapat diubah.";
      if (!window.confirm(text)) event.preventDefault();
    });
  }

  /* ------------------------------------------------------------------------
     Detail transaksi (riwayat transaksi)
     ------------------------------------------------------------------------ */
  const trxModal = $("#trxDetailModal");
  if (trxModal) {
    $$(".js-trx-detail").forEach((button) => {
      button.addEventListener("click", () => {
        const d = button.dataset;
        const set = (id, value) => { const el = document.getElementById(id); if (el) el.textContent = value || "-"; };
        set("trxCode", d.code);
        setPill($("#trxType"), d.type === "IN" ? "Masuk" : "Keluar");
        const typePill = $("#trxType");
        if (typePill) typePill.className = "pill " + (d.type === "IN" ? "green" : "blue");
        set("trxDate", d.date);
        set("trxAt", d.at);
        set("trxItem", d.item);
        set("trxQty", d.qty + " " + d.unit);
        set("trxStock", d.before + " → " + d.after + " " + d.unit);
        set("trxRequest", d.request);
        set("trxSource", d.source);
        set("trxRecipient", d.recipient);
        set("trxUnit", d.unitName);
        set("trxOfficer", d.officer);
        set("trxNotes", d.notes);
        $$("[data-only]", trxModal).forEach((row) => {
          row.classList.toggle("hidden", row.dataset.only !== d.type);
        });
        openModal("trxDetailModal");
      });
    });
  }

  /* ------------------------------------------------------------------------
     Pengaturan: pratinjau logo sebelum diunggah
     ------------------------------------------------------------------------ */
  const logoFile = $("#logoFile");
  if (logoFile) {
    const preview = $("#logoPreview");
    logoFile.addEventListener("change", () => {
      const file = logoFile.files && logoFile.files[0];
      if (!file || !preview) return;
      if (file.size > 2 * 1024 * 1024) {
        window.alert("Ukuran berkas melebihi 2 MB.");
        logoFile.value = "";
        return;
      }
      const url = URL.createObjectURL(file);
      preview.src = url;
      preview.onload = () => URL.revokeObjectURL(url);
    });
  }

  /* ------------------------------------------------------------------------
     Grafik SVG sederhana untuk dashboard admin
     ------------------------------------------------------------------------ */
  const chartSource = $("#adminChartData");
  if (chartSource) {
    let charts;
    try { charts = JSON.parse(chartSource.dataset.chart || "{}"); } catch (error) { charts = null; }
    const NS = "http://www.w3.org/2000/svg";
    const COLORS = { requests: "#087a45", in: "#d9bd36", out: "#3e7fae" };

    function svgEl(name, attrs, text) {
      const node = document.createElementNS(NS, name);
      Object.entries(attrs || {}).forEach(([key, value]) => node.setAttribute(key, String(value)));
      if (text !== undefined && text !== null) node.textContent = String(text);
      return node;
    }

    function niceMax(value) {
      if (value <= 4) return 4;
      const power = Math.pow(10, Math.floor(Math.log10(value)));
      const fraction = value / power;
      let nice;
      if (fraction <= 1) nice = 1;
      else if (fraction <= 2) nice = 2;
      else if (fraction <= 5) nice = 5;
      else nice = 10;
      return nice * power;
    }

    function showEmpty(container) {
      container.innerHTML = "";
      const empty = document.createElement("div");
      empty.className = "chart-empty";
      empty.textContent = "Belum ada data untuk ditampilkan pada grafik ini.";
      container.appendChild(empty);
    }

    function renderMonthly(container, data) {
      const labels = data.labels || [];
      const series = [
        { key: "requests", label: "Permintaan", color: COLORS.requests, values: data.requests || [] },
        { key: "in", label: "Barang masuk", color: COLORS.in, values: data.in || [] },
        { key: "out", label: "Barang keluar", color: COLORS.out, values: data.out || [] }
      ];
      const all = series.flatMap((s) => s.values);
      const maxValue = Math.max(0, ...all);
      if (!maxValue) { showEmpty(container); return; }
      const width = 660, height = 250, left = 38, right = 12, top = 18, bottom = 34;
      const plotW = width - left - right, plotH = height - top - bottom;
      const yMax = niceMax(maxValue);
      const svg = svgEl("svg", { viewBox: "0 0 " + width + " " + height, class: "chart-svg", role: "img", "aria-label": "Grafik permintaan dan arus barang enam bulan terakhir" });

      for (let i = 0; i <= 4; i += 1) {
        const y = top + plotH - (plotH * i) / 4;
        svg.appendChild(svgEl("line", { x1: left, y1: y, x2: width - right, y2: y, stroke: "#e4ebe6", "stroke-width": i === 0 ? 1.2 : 1 }));
        svg.appendChild(svgEl("text", { x: left - 8, y: y + 3.5, "text-anchor": "end", "font-size": 10, fill: "#7b8b82" }, Math.round((yMax * i) / 4)));
      }

      const groupW = plotW / Math.max(labels.length, 1);
      const barW = Math.min(13, Math.max(6, (groupW - 18) / series.length - 2));
      const innerW = series.length * barW + (series.length - 1) * 2.5;
      labels.forEach((label, index) => {
        const groupX = left + groupW * index + (groupW - innerW) / 2;
        svg.appendChild(svgEl("text", { x: left + groupW * index + groupW / 2, y: height - 12, "text-anchor": "middle", "font-size": 10.5, fill: "#66776d" }, label));
        series.forEach((s, sIndex) => {
          const value = Number(s.values[index] || 0);
          const barH = Math.max(value > 0 ? 3 : 0, (value / yMax) * plotH);
          const x = groupX + sIndex * (barW + 2.5);
          const y = top + plotH - barH;
          const rect = svgEl("rect", { x: x, y: y, width: barW, height: barH, rx: 2.5, fill: s.color });
          rect.appendChild(svgEl("title", {}, s.label + " " + label + ": " + value));
          svg.appendChild(rect);
          if (value > 0 && labels.length <= 6) {
            svg.appendChild(svgEl("text", { x: x + barW / 2, y: y - 4, "text-anchor": "middle", "font-size": 9, "font-weight": 700, fill: "#405448" }, value));
          }
        });
      });
      container.innerHTML = "";
      container.appendChild(svg);
    }

    function renderTop(container, data) {
      const labels = data.labels || [];
      const values = data.values || [];
      if (!labels.length) { showEmpty(container); return; }
      const width = 560, left = 178, right = 46, top = 8, rowH = 34, barH = 15;
      const height = Math.max(150, labels.length * rowH + 16);
      const plotW = width - left - right;
      const maxValue = Math.max(1, ...values.map(Number));
      const svg = svgEl("svg", { viewBox: "0 0 " + width + " " + height, class: "chart-svg", role: "img", "aria-label": "Grafik barang yang paling sering diminta" });
      labels.forEach((label, index) => {
        const value = Number(values[index] || 0);
        const y = top + index * rowH + 6;
        const short = label.length > 27 ? label.slice(0, 25) + "…" : label;
        const nameNode = svgEl("text", { x: left - 10, y: y + barH - 3, "text-anchor": "end", "font-size": 11, fill: "#30463a" }, short);
        nameNode.appendChild(svgEl("title", {}, label));
        svg.appendChild(nameNode);
        svg.appendChild(svgEl("rect", { x: left, y: y, width: plotW, height: barH, rx: 5, fill: "#edf3ef" }));
        const barW = Math.max(4, (value / maxValue) * plotW);
        const bar = svgEl("rect", { x: left, y: y, width: barW, height: barH, rx: 5, fill: index === 0 ? "#087a45" : "#3c9a6c" });
        bar.appendChild(svgEl("title", {}, label + ": " + value + " unit diminta"));
        svg.appendChild(bar);
        svg.appendChild(svgEl("text", { x: left + barW + 7, y: y + barH - 3, "font-size": 10.5, "font-weight": 700, fill: "#405448" }, value));
      });
      container.innerHTML = "";
      container.appendChild(svg);
    }

    if (charts && charts.months) {
      const monthly = $('.js-chart[data-chart="monthly"]');
      if (monthly) renderMonthly(monthly, charts.months);
    }
    if (charts && charts.topItems) {
      const top = $('.js-chart[data-chart="top"]');
      if (top) renderTop(top, charts.topItems);
    }
  }
})();
