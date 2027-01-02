(() => {
  const tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;
  if (tg) {
    tg.ready();
    tg.expand();
  }

  const state = {
    user: null,
    initData: tg ? tg.initData || "" : "",
    sessionToken: localStorage.getItem("sohiqchiurgut_session") || "",
    adminToken: localStorage.getItem("sohiqchiurgut_admin_token") || "",
    products: [],
    adminProducts: [],
    adminProdTab: "available",
    categories: [],
    sizes: [],
    selectedCategory: "all",
    selectedSize: "all",
    selectedSort: "newest",
    search: "",
    selectedVariantByProduct: {},
    selectedColorByProduct: {},
    cart: loadCart(),
    favIds: [],
    stockAlertIds: [],
    myOrdersCache: [],
    adminOrdersCache: [],
    adminOrdersTab: "active",
    adminCustomersCache: [],
    adminProdSearch: "",
    adminProdCategory: "all",
    existingEditImages: [],
    selectedNewFiles: [],
    paymentInfo: { card_number: "8600 0000 0000 0000", card_holder: "Sochiqchi Urgut" },
    location: null,
  };

  const STATUS_LABELS = {
    pending_review: "Ko‘rib chiqilmoqda",
    paid_demo: "Kutilmoqda",
    accepted: "Qabul qilindi",
    rejected: "Rad etildi",
    completed: "Yakunlandi",
  };

  const PAYMENT_LABELS = {
    naqd: "💵 Naqd",
    karta: "💳 Karta",
    demo_card: "Karta",
  };

  const PLACEHOLDER_SVG =
    "data:image/svg+xml;charset=UTF-8," +
    encodeURIComponent(
      `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 240">
        <rect width="320" height="240" fill="#e6f4f2"/>
        <rect x="65" y="70" width="190" height="32" rx="12" fill="#14b8a6" opacity="0.85"/>
        <rect x="75" y="106" width="170" height="28" rx="10" fill="#0f766e" opacity="0.8"/>
        <rect x="85" y="138" width="150" height="26" rx="10" fill="#0d5d57" opacity="0.7"/>
        <text x="160" y="196" text-anchor="middle" font-family="sans-serif" font-size="14" font-weight="700" fill="#0f766e">Sochiqchi Urgut</text>
      </svg>`
    );

  // ---------- Helpers ----------
  function formatUZS(amount) {
    return Number(amount || 0).toLocaleString("ru-RU").replace(/,/g, " ") + " so‘m";
  }

  function formatStockHtml(stock) {
    if (stock === null || stock === undefined) return "";
    if (Number(stock) <= 0) {
      return `<span style="color:#f87171;font-weight:700;">❌ Qolmagan (0 dona)</span>`;
    }
    return `<span style="color:#34d399;font-weight:600;">📦 Qolgan: ${Number(stock)} dona</span>`;
  }

  function isProductOutOfStock(p) {
    const vars = (p && p.variants) || [];
    if (!vars.length) return false;
    return vars.every((v) => v.stock !== null && v.stock !== undefined && Number(v.stock) <= 0);
  }

  function hasAnyOutVariant(p) {
    const vars = (p && p.variants) || [];
    return vars.some((v) => v.stock !== null && v.stock !== undefined && Number(v.stock) <= 0);
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function loadCart() {
    try {
      const raw = localStorage.getItem("sohiqchiurgut_cart");
      return raw ? JSON.parse(raw) : [];
    } catch {
      return [];
    }
  }

  function saveCart() {
    try {
      localStorage.setItem("sohiqchiurgut_cart", JSON.stringify(state.cart));
    } catch {
      // ignore
    }
    updateCartBadge();
  }

  let toastTimer = null;
  function showToast(msg) {
    const el = document.getElementById("toast");
    el.textContent = msg;
    el.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), 2600);
  }

  async function apiFetch(url, options = {}) {
    const headers = Object.assign({}, options.headers || {});
    if (state.initData) headers["X-Telegram-Init-Data"] = state.initData;
    if (state.sessionToken) headers["X-Session-Token"] = state.sessionToken;
    if (state.adminToken) headers["X-Admin-Token"] = state.adminToken;
    if (options.body && !(options.body instanceof FormData) && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }
    const resp = await fetch(url, Object.assign({}, options, { headers }));
    let data = null;
    const text = await resp.text();
    try {
      data = text ? JSON.parse(text) : null;
    } catch {
      data = { detail: text };
    }
    if (!resp.ok) {
      throw new Error((data && data.detail) || `Xatolik (${resp.status})`);
    }
    return data;
  }

  function formatDate(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleString("uz-UZ", {
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  // ---------- Role Mode Switching ----------
  function applyAdminMode() {
    document.getElementById("customer-nav").classList.add("hidden");
    document.getElementById("admin-nav").classList.remove("hidden");
    document.getElementById("admin-mode-pill").classList.remove("hidden");
    document.getElementById("open-admin-login-btn").classList.add("hidden");
    document.getElementById("header-subtitle").textContent = "Admin boshqaruv paneli";
    document.getElementById("register-modal").classList.add("hidden");
    document.getElementById("auth-error").classList.add("hidden");
    switchTab("adm-orders");
  }

  function switchTab(tab) {
    document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
    document.querySelectorAll(".nav-item").forEach((b) => b.classList.remove("active"));

    document.getElementById(`view-${tab}`)?.classList.add("active");
    document.querySelector(`.nav-item[data-tab="${tab}"]`)?.classList.add("active");

    if (tab === "cart") renderCart();
    if (tab === "orders") loadMyOrders();
    if (tab === "profile") loadProfile();
    if (tab === "adm-orders") loadAdminOrders();
    if (tab === "adm-products") loadAdminProducts();
    if (tab === "adm-customers") {
      loadAdminCustomers();
    }
    if (tab === "adm-info") {
      loadAdminStats();
      loadAdminSettings();
      loadAdminChannels();
      loadAdminHistory();
    }
    if (tab === "adm-reminders") {
      renderReminderTemplates();
      loadAdminReminders();
    }
  }

  function loadProfile() {
    const meta = document.getElementById("profile-meta");
    if (state.user) {
      document.getElementById("prof-name").value = state.user.full_name || "";
      document.getElementById("prof-phone").value = state.user.phone || "";
      meta.innerHTML =
        (state.user.username ? `@${escapeHtml(state.user.username)} · ` : "") +
        `ID: <code>${state.user.telegram_id}</code>`;
    } else {
      meta.textContent = "Ma’lumotlaringizni kiriting va saqlang.";
    }
  }

  async function loadAdminSettings() {
    try {
      const s = await apiFetch("/api/admin/settings");
      document.getElementById("adm-card-number").value = s.card_number || "";
      document.getElementById("adm-card-holder").value = s.card_holder || "";
      const igEl = document.getElementById("adm-instagram-url");
      const tgEl = document.getElementById("adm-telegram-url");
      const noteEl = document.getElementById("adm-social-note");
      if (igEl) igEl.value = s.instagram_url || "";
      if (tgEl) tgEl.value = s.telegram_url || "";
      if (noteEl) noteEl.value = s.social_note || "";
    } catch {
      // ignore
    }
  }

  // ---------- Auth ----------
  async function initAuth() {
    const errEl = document.getElementById("auth-error");
    errEl.classList.add("hidden");

    const urlParams = new URLSearchParams(window.location.search);
    const admParam = urlParams.get("adm_t");
    if (admParam) {
      urlParams.delete("adm_t");
      const cleanQs = urlParams.toString();
      window.history.replaceState({}, "", window.location.pathname + (cleanQs ? "?" + cleanQs : ""));
    }

    // 1. If opened inside Telegram with initData, ALWAYS verify who the actual user is first!
    if (state.initData) {
      try {
        state.user = await apiFetch("/api/auth/me");
        if (state.user && state.user.is_admin) {
          if (admParam) {
            state.adminToken = admParam;
            localStorage.setItem("sohiqchiurgut_admin_token", admParam);
          }
          applyAdminMode();
          return true;
        }
        // Strictly a regular customer -> ALWAYS wipe any cached admin token!
        state.adminToken = "";
        localStorage.removeItem("sohiqchiurgut_admin_token");
        if (state.user && !state.user.is_registered) {
          document.getElementById("reg-name").value = state.user.full_name || "";
          document.getElementById("reg-phone").value = state.user.phone || "";
          document.getElementById("register-modal").classList.remove("hidden");
        }
        return false;
      } catch {
        // fall through only if initData check fails
      }
    }

    // 2. Fallback: personal signed ?adm_t= token from Bot Admin button (strictly verified on backend)
    if (admParam) {
      state.adminToken = admParam;
      localStorage.setItem("sohiqchiurgut_admin_token", admParam);
      try {
        await apiFetch("/api/admin/stats");
        applyAdminMode();
        return true;
      } catch {
        state.adminToken = "";
        localStorage.removeItem("sohiqchiurgut_admin_token");
      }
    }

    // 3. Regular customer session in browser (never auto-admin without explicit token)
    state.adminToken = "";
    localStorage.removeItem("sohiqchiurgut_admin_token");

    if (state.sessionToken) {
      try {
        state.user = await apiFetch("/api/auth/me");
        if (state.user && state.user.is_admin) {
          applyAdminMode();
          return true;
        }
      } catch {
        state.sessionToken = "";
        localStorage.removeItem("sohiqchiurgut_session");
      }
    }
    return false;
  }

  // ---------- Customer Favorites & Catalog ----------
  async function loadFavorites() {
    if (!state.initData && !state.sessionToken) {
      state.favIds = [];
      return;
    }
    try {
      const res = await apiFetch("/api/favorites");
      state.favIds = Array.isArray(res) ? res : (res && Array.isArray(res.favorites) ? res.favorites : []);
    } catch {
      state.favIds = [];
    }
  }

  async function loadStockAlerts() {
    if (!state.initData && !state.sessionToken) {
      state.stockAlertIds = [];
      return;
    }
    try {
      const res = await apiFetch("/api/stock-alerts");
      state.stockAlertIds = res && Array.isArray(res.alerts) ? res.alerts : [];
    } catch {
      state.stockAlertIds = [];
    }
  }

  function renderCustomerSocial() {
    const card = document.getElementById("customer-social-card");
    const noteEl = document.getElementById("cust-social-note");
    const linksEl = document.getElementById("cust-social-links");
    if (!card || !noteEl || !linksEl) return;
    const ig = (state.paymentInfo && state.paymentInfo.instagram_url) || "";
    const tgu = (state.paymentInfo && state.paymentInfo.telegram_url) || "";
    const note = (state.paymentInfo && state.paymentInfo.social_note) || "";
    if (!ig && !tgu && !note) {
      card.classList.add("hidden");
      return;
    }
    card.classList.remove("hidden");
    noteEl.textContent = note;
    noteEl.classList.toggle("hidden", !note);
    const pills = [];
    if (ig) pills.push(`<a class="contact-pill" href="${escapeHtml(ig)}" target="_blank" rel="noopener">📸 Instagram</a>`);
    if (tgu) pills.push(`<a class="contact-pill" href="${escapeHtml(tgu)}" target="_blank" rel="noopener">✈️ Telegram</a>`);
    linksEl.innerHTML = pills.join("");
  }

  async function loadPaymentInfo() {
    try {
      state.paymentInfo = await apiFetch("/api/meta/payment-info");
      document.getElementById("card-number-display").textContent = state.paymentInfo.card_number;
      document.getElementById("card-holder-display").textContent = state.paymentInfo.card_holder;
      renderCustomerSocial();
    } catch {
      // keep default
    }
  }

  async function loadFilters() {
    try {
      const meta = await apiFetch("/api/meta/filters");
      state.categories = meta.categories || [];
      state.sizes = meta.sizes || [];

      const chipsEl = document.getElementById("category-chips");
      chipsEl.innerHTML = [
        `<button type="button" class="chip ${state.selectedCategory === "all" ? "active" : ""}" data-cat="all">Barchasi</button>`,
        `<button type="button" class="chip ${state.selectedCategory === "__favs__" ? "active" : ""}" data-cat="__favs__">❤️ Sevimlilar</button>`,
        ...state.categories.map(
          (cat) =>
            `<button type="button" class="chip ${state.selectedCategory === cat ? "active" : ""}" data-cat="${escapeHtml(cat)}">${escapeHtml(cat)}</button>`
        ),
      ].join("");

      const sizeSel = document.getElementById("size-filter");
      sizeSel.innerHTML = [
        `<option value="all">Barchasi</option>`,
        ...state.sizes.map(
          (s) => `<option value="${escapeHtml(s)}" ${state.selectedSize === s ? "selected" : ""}>${escapeHtml(s)}</option>`
        ),
      ].join("");
    } catch {
      // ignore
    }
  }

  async function loadCatalog() {
    const grid = document.getElementById("catalog-grid");
    if (grid && !state.products.length) {
      grid.innerHTML = `<div class="skeleton-card"></div><div class="skeleton-card"></div><div class="skeleton-card"></div><div class="skeleton-card"></div>`;
    }
    const params = new URLSearchParams();
    if (state.search) params.set("search", state.search);
    if (state.selectedCategory !== "all" && state.selectedCategory !== "__favs__") {
      params.set("category", state.selectedCategory);
    }
    if (state.selectedSize !== "all") params.set("size", state.selectedSize);
    if (state.selectedSort && state.selectedSort !== "newest") params.set("sort", state.selectedSort);
    try {
      const qs = params.toString();
      state.products = await apiFetch(`/api/products${qs ? "?" + qs : ""}`);
      renderCatalog();
    } catch (err) {
      showToast(err.message);
    }
  }

  function renderCatalog() {
    const grid = document.getElementById("catalog-grid");
    const empty = document.getElementById("catalog-empty");
    let items = state.products;
    if (state.selectedCategory === "__favs__") {
      items = items.filter((p) => state.favIds.includes(p.id));
    }
    if (!items.length) {
      grid.innerHTML = "";
      empty.classList.remove("hidden");
      return;
    }
    empty.classList.add("hidden");

    const getProductColors = (variants) => {
      const hasAny = variants.some((v) => (v.color || "").trim());
      if (!hasAny) return [];
      const seen = new Set();
      const list = [];
      variants.forEach((v) => {
        const c = (v.color || "").trim() || "Boshqa";
        if (!seen.has(c)) {
          seen.add(c);
          list.push(c);
        }
      });
      return list;
    };

    if (window._catalogSlideTimer) {
      clearInterval(window._catalogSlideTimer);
      window._catalogSlideTimer = null;
    }
    window._catalogSlides = {};

    grid.innerHTML = items
      .map((p) => {
        const variants = (p.variants || []).filter((v) => v.is_available);
        if (!variants.length) return "";
        const colors = getProductColors(variants);
        const prices = variants.map((v) => Number(v.price || 0)).filter((x) => x > 0);
        const minPrice = prices.length ? Math.min(...prices) : 0;
        const maxPrice = prices.length ? Math.max(...prices) : 0;
        const priceText = minPrice !== maxPrice ? `${formatUZS(minPrice)} dan` : formatUZS(minPrice);
        const uniqueSizes = Array.from(new Set(variants.map((v) => v.size)));

        const imgs = (p.images && p.images.length) ? p.images : (p.image_url ? [p.image_url] : []);
        const imgSrc = imgs.length ? escapeHtml(imgs[0]) : PLACEHOLDER_SVG;
        if (imgs.length > 1) {
          window._catalogSlides[p.id] = { imgs, idx: 0 };
        }
        const countBadge = imgs.length > 1 ? `<span class="img-count-badge" id="slide-badge-${p.id}">1/${imgs.length}</span>` : "";
        const isFav = state.favIds.includes(p.id);
        const prodOut = isProductOutOfStock(p);
        const outBadge = prodOut ? `<span class="out-badge">Qolmagan</span>` : "";

        const previewHtml = colors.length > 0
          ? `<div class="card-color-dots">
              ${colors.slice(0, 2).map((c) => {
                const dot = c !== "Boshqa" ? renderColorDot(c) : "";
                return `<span class="card-color-chip">${dot}<span>${escapeHtml(formatColorName(c))}</span></span>`;
              }).join("")}
              ${colors.length > 2 ? `<span class="card-color-chip">+${colors.length - 2}</span>` : ""}
            </div>`
          : `<div class="card-size-hint">${uniqueSizes.length} xil razmer</div>`;

        return `
          <article class="product-card ${prodOut ? "out-of-stock" : ""}" data-product-id="${p.id}">
            <div class="product-img-wrap" data-open-prod="${p.id}">
              <img class="slide-img" id="slide-img-${p.id}" src="${imgSrc}" alt="${escapeHtml(p.name)}" loading="lazy"
                onerror="this.onerror=null;this.src='${PLACEHOLDER_SVG}'" />
              <button type="button" class="fav-btn" data-fav-prod="${p.id}" aria-label="Sevimli">${isFav ? "❤️" : "🤍"}</button>
              ${countBadge}
              ${outBadge}
            </div>
            <div class="product-body">
              <div class="product-cat">${escapeHtml(p.category)}</div>
              <h3 class="product-name" data-open-prod="${p.id}">${escapeHtml(p.name)}</h3>
              ${p.description ? `<p class="product-desc">${escapeHtml(p.description)}</p>` : ""}
              ${previewHtml}
              <div class="product-footer">
                <div class="product-price" id="price-${p.id}">${priceText}</div>
                ${
                  prodOut
                    ? `<button type="button" class="btn ${state.stockAlertIds.includes(p.id) ? "btn-ghost" : "btn-danger"} btn-sm btn-block" data-notify-prod="${p.id}">
                        ${state.stockAlertIds.includes(p.id) ? "🔕 Xabar bekor" : "🔔 Kelganda xabar ber"}
                      </button>`
                    : `<button type="button" class="btn btn-primary btn-sm btn-block" data-open-prod="${p.id}">
                        🛒 Savatchaga qo‘shish
                      </button>`
                }
              </div>
            </div>
          </article>
        `;
      })
      .join("");

    // Start automatic slideshow for products with multiple images
    const slideIds = Object.keys(window._catalogSlides || {});
    if (slideIds.length > 0) {
      window._catalogSlideTimer = setInterval(() => {
        if (!document.getElementById("view-catalog")?.classList.contains("active")) return;
        slideIds.forEach((pid) => {
          const info = window._catalogSlides[pid];
          if (!info || !info.imgs || info.imgs.length < 2) return;
          const imgEl = document.getElementById(`slide-img-${pid}`);
          if (!imgEl) return;
          info.idx = (info.idx + 1) % info.imgs.length;
          const nextSrc = info.imgs[info.idx];
          imgEl.classList.add("fading");
          setTimeout(() => {
            imgEl.src = nextSrc;
            const badge = document.getElementById(`slide-badge-${pid}`);
            if (badge) badge.textContent = `${info.idx + 1}/${info.imgs.length}`;
            imgEl.classList.remove("fading");
          }, 180);
        });
      }, 3200);
    }
  }

  function addToCart(productId) {
    const product = state.products.find((p) => p.id === productId);
    if (!product) return;
    const varId = state.selectedVariantByProduct[productId];
    const variant = (product.variants || []).find((v) => v.id === varId) || product.variants[0];
    if (!variant) return;

    const existing = state.cart.find((c) => c.product_id === product.id && c.variant_id === variant.id);
    const nextQty = (existing ? existing.quantity : 0) + 1;
    if (variant.stock !== null && variant.stock !== undefined) {
      if (variant.stock <= 0) {
        showToast("Bu mahsulot hozircha tugagan.");
        return;
      }
      if (nextQty > variant.stock) {
        showToast(`Omborda faqat ${variant.stock} dona qolgan.`);
        return;
      }
    }

    if (existing) {
      existing.quantity = nextQty;
    } else {
      state.cart.push({
        product_id: product.id,
        variant_id: variant.id,
        product_name: product.name,
        size: variant.size,
        color: variant.color || "",
        price: variant.price,
        quantity: 1,
      });
    }
    saveCart();
    showToast(`Savatchaga qo‘shildi: ${product.name}`);
  }

  function updateCartBadge() {
    const qty = state.cart.reduce((sum, i) => sum + i.quantity, 0);
    const badge = document.getElementById("cart-badge");
    if (!badge) return;
    if (qty > 0) {
      badge.textContent = qty;
      badge.classList.remove("hidden");
    } else {
      badge.classList.add("hidden");
    }
  }

  function renderCart() {
    const list = document.getElementById("cart-items");
    const empty = document.getElementById("cart-empty");
    const summary = document.getElementById("cart-summary");
    const clearBtn = document.getElementById("clear-cart-btn");

    if (!state.cart.length) {
      list.innerHTML = "";
      empty.classList.remove("hidden");
      summary.classList.add("hidden");
      clearBtn?.classList.add("hidden");
      return;
    }
    empty.classList.add("hidden");
    summary.classList.remove("hidden");
    clearBtn?.classList.remove("hidden");

    list.innerHTML = state.cart
      .map(
        (item, idx) => `
        <div class="cart-item">
          <div class="cart-item-info">
            <div class="cart-item-title">${escapeHtml(item.product_name)}</div>
            <div class="cart-item-meta">Razmer: ${escapeHtml(item.size)}${item.color ? ` · Rang: <strong>${escapeHtml(item.color)}</strong>` : ""} · ${formatUZS(item.price)}</div>
            <div class="cart-item-price">${formatUZS(item.price * item.quantity)}</div>
          </div>
          <div class="qty-control">
            <button type="button" class="qty-btn" data-qty-idx="${idx}" data-delta="-1">−</button>
            <strong>${item.quantity}</strong>
            <button type="button" class="qty-btn" data-qty-idx="${idx}" data-delta="1">+</button>
          </div>
        </div>
      `
      )
      .join("");

    const totalQty = state.cart.reduce((s, i) => s + i.quantity, 0);
    const totalPrice = state.cart.reduce((s, i) => s + i.price * i.quantity, 0);
    document.getElementById("cart-total-qty").textContent = `${totalQty} dona`;
    document.getElementById("cart-total-price").textContent = formatUZS(totalPrice);
  }

  // ---------- Orders Rendering ----------
  async function loadMyOrders() {
    const list = document.getElementById("my-orders-list");
    const empty = document.getElementById("my-orders-empty");
    if (!state.initData && !state.sessionToken) {
      list.innerHTML = "";
      empty.innerHTML = `<p>Buyurtmalaringizni ko‘rish uchun avval ro‘yxatdan o‘ting.</p>
        <button type="button" class="btn btn-primary" id="open-reg-from-orders">Ro‘yxatdan o‘tish</button>`;
      empty.classList.remove("hidden");
      document.getElementById("open-reg-from-orders")?.addEventListener("click", () => {
        document.getElementById("register-modal").classList.remove("hidden");
      });
      return;
    }

    try {
      const orders = await apiFetch("/api/orders/my");
      state.myOrdersCache = orders || [];
      if (!orders.length) {
        list.innerHTML = "";
        empty.innerHTML = `<p>Sizda hali buyurtmalar mavjud emas.</p>`;
        empty.classList.remove("hidden");
        return;
      }
      empty.classList.add("hidden");
      list.innerHTML = orders.map((o) => renderOrderCard(o, false)).join("");
    } catch (err) {
      list.innerHTML = `<div class="alert alert-warning">${escapeHtml(err.message)}</div>`;
      empty.classList.add("hidden");
    }
  }

  function renderOrderCard(o, isAdmin) {
    const statusLabel = STATUS_LABELS[o.status] || o.status;
    const payLabel = PAYMENT_LABELS[o.payment_method] || o.payment_method;
    const mapHtml =
      isAdmin && o.latitude != null && o.longitude != null
        ? `<div style="margin-top:4px;">
             <a href="https://maps.google.com/?q=${encodeURIComponent(o.latitude)},${encodeURIComponent(o.longitude)}"
                target="_blank" rel="noopener" style="font-size:12px;color:var(--primary);font-weight:700;">
               🗺 Xaritada ko‘rish
             </a>
           </div>`
        : "";
    const receiptHtml =
      isAdmin && o.receipt_url
        ? `<div style="margin-top:4px;">
             <a href="${escapeHtml(o.receipt_url)}" target="_blank" rel="noopener"
                style="font-size:12px;color:var(--primary);font-weight:700;">
               📎 To‘lov chekini ko‘rish
             </a>
           </div>`
        : "";
    const adminNoteHtml = o.admin_note
      ? `<div class="cart-item-meta" style="margin-top:6px;padding:6px 8px;border-radius:8px;background:rgba(16,185,129,0.12);border:1px solid rgba(52,211,153,0.3);color:#d1fae5;">
           🚚 <strong>Admin izohi:</strong> ${escapeHtml(o.admin_note)}
         </div>`
      : "";
    const handledByHtml =
      isAdmin && o.handled_by_name
        ? `<div class="cart-item-meta" style="margin-top:6px;color:#fbbf24;">
             👮 Mas’ul admin: <strong>${escapeHtml(o.handled_by_name)}</strong>${o.handled_by_username ? ` (@${escapeHtml(o.handled_by_username)})` : ""}
           </div>`
        : "";
    return `
      <div class="order-card">
        <div class="order-card-top">
          <div>
            <span class="order-id">Buyurtma #${o.id}</span>
            <div class="order-date">${formatDate(o.created_at)} · ${escapeHtml(payLabel)}</div>
          </div>
          <span class="status-badge status-${escapeHtml(o.status)}">${escapeHtml(statusLabel)}</span>
        </div>
        <div class="cart-item-meta">
          ${isAdmin ? `👤 <strong>${escapeHtml(o.customer_name)}</strong> · 📞 ${escapeHtml(o.customer_phone)}<br/>` : ""}
          📍 Manzil: <strong>${escapeHtml(o.delivery_address || "-")}</strong>
          ${o.note ? `<br/>📝 ${escapeHtml(o.note)}` : ""}
        </div>
        <div style="display:flex;flex-direction:column;gap:6px;margin:8px 0;">
          ${(o.items || [])
            .map((it) => {
              const imgSrc = it.product_image_url ? escapeHtml(it.product_image_url) : PLACEHOLDER_SVG;
              return `
                <div style="display:flex;align-items:center;gap:8px;">
                  <img src="${imgSrc}" alt="${escapeHtml(it.product_name)}" data-zoom-img="${imgSrc}"
                    onerror="this.onerror=null;this.src='${PLACEHOLDER_SVG}'"
                    style="width:44px;height:44px;object-fit:cover;border-radius:8px;flex-shrink:0;border:1px solid var(--border);cursor:zoom-in;" />
                  <div style="font-size:12px;line-height:1.3;min-width:0;">
                    <strong>${escapeHtml(it.product_name)}</strong> (${escapeHtml(it.size)}${it.color ? ` · ${escapeHtml(it.color)}` : ""}) × ${it.quantity}<br/>
                    <span style="color:#34d399;font-weight:700;">${formatUZS(it.subtotal)}</span>
                  </div>
                </div>`;
            })
            .join("")}
        </div>
        ${mapHtml}
        ${receiptHtml}
        ${adminNoteHtml}
        ${handledByHtml}
        <div class="order-footer">
          <strong>Jami: ${formatUZS(o.total_amount)}</strong>
          ${
            isAdmin
              ? `<div class="order-actions">
                  <button type="button" class="btn btn-primary btn-sm" data-view-receipt="${o.id}" data-receipt-admin="1">🧾 Chekni ko‘rish</button>
                  <button type="button" class="btn btn-ghost btn-sm" data-edit-order="${o.id}">✏️ Tahrirlash</button>
                  <button type="button" class="btn btn-ghost btn-sm" data-note-order="${o.id}">📝 Izoh</button>
                  ${o.status !== "accepted" && o.status !== "completed" ? `<button type="button" class="btn btn-primary btn-sm" data-order-status="accepted" data-order-id="${o.id}">Qabul qilish</button>` : ""}
                  ${o.status === "accepted" ? `<button type="button" class="btn btn-success btn-sm" data-order-status="completed" data-order-id="${o.id}">Yakunlash</button>` : ""}
                  ${o.status !== "rejected" && o.status !== "completed" ? `<button type="button" class="btn btn-danger btn-sm" data-order-status="rejected" data-order-id="${o.id}">Rad etish</button>` : ""}
                </div>`
              : `<div class="order-actions">
                  <button type="button" class="btn btn-primary btn-sm" data-view-receipt="${o.id}" data-receipt-admin="0">🧾 Chekni ko‘rish</button>
                  <button type="button" class="btn btn-ghost btn-sm" data-reorder-id="${o.id}">🔄 Qayta buyurtma</button>
                </div>`
          }
        </div>
      </div>
    `;
  }

  // ---------- Checkout ----------
  function openCheckout() {
    if (!state.cart.length) return;
    if (!state.initData && !state.sessionToken) {
      document.getElementById("register-modal").classList.remove("hidden");
      showToast("Avval ism va telefon raqamingizni kiriting!");
      return;
    }
    state.location = null;
    const locStatus = document.getElementById("location-status");
    locStatus.classList.add("hidden");
    locStatus.textContent = "";

    document.getElementById("checkout-form").classList.remove("hidden");
    document.getElementById("checkout-success").classList.add("hidden");
    document.getElementById("co-name").value = (state.user && state.user.full_name) || "";
    document.getElementById("co-phone").value = (state.user && state.user.phone) || "";
    const addrEl = document.getElementById("co-address");
    if (addrEl && !addrEl.value.trim() && state.user && state.user.last_address) {
      addrEl.value = state.user.last_address;
    }
    if (state.user && state.user.last_latitude != null && state.user.last_longitude != null) {
      state.location = { lat: state.user.last_latitude, lng: state.user.last_longitude };
      locStatus.innerHTML = `✅ Saqlangan lokatsiya: <a href="https://maps.google.com/?q=${state.location.lat},${state.location.lng}" target="_blank" rel="noopener" style="color:var(--primary);font-weight:700;">${Number(state.location.lat).toFixed(5)}, ${Number(state.location.lng).toFixed(5)}</a>`;
      locStatus.classList.remove("hidden");
    }
    document.getElementById("co-receipt").value = "";
    const total = state.cart.reduce((s, i) => s + i.price * i.quantity, 0);
    document.getElementById("co-total-price").textContent = formatUZS(total);
    toggleCardBox();
    document.getElementById("checkout-modal").classList.remove("hidden");
  }

  function toggleCardBox() {
    const method = document.querySelector('input[name="payment_method"]:checked')?.value || "naqd";
    const box = document.getElementById("card-payment-box");
    const receiptInput = document.getElementById("co-receipt");
    if (method === "karta") {
      box.classList.remove("hidden");
      receiptInput.required = true;
    } else {
      box.classList.add("hidden");
      receiptInput.required = false;
    }
  }

  // ---------- Admin Panel ----------
  async function loadAdminStats() {
    const grid = document.getElementById("admin-stats-grid");
    try {
      const s = await apiFetch("/api/admin/stats");
      grid.innerHTML = `
        <div class="stat-card wide" id="open-sales-history-btn" style="background:var(--accent-soft);border-color:var(--primary);cursor:pointer;">
          <div class="order-card-top" style="margin-bottom:2px;">
            <span class="stat-label">Bugungi tushum (${s.today_orders} ta buyurtma)</span>
            <span style="font-size:11px;color:#34d399;font-weight:700;">📅 Savdo tarixi ›</span>
          </div>
          <div class="stat-value">${formatUZS(s.today_revenue)}</div>
          <div class="cart-item-meta" style="margin-top:6px;">
            💳 Karta: <strong>${formatUZS(s.today_card_revenue)}</strong> · 💵 Naqd: <strong>${formatUZS(s.today_cash_revenue)}</strong>
          </div>
        </div>
        <div class="stat-card">
          <div class="stat-label">Jami Karta</div>
          <div class="stat-value" style="font-size:16px;">${formatUZS(s.card_revenue)}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">Jami Naqd</div>
          <div class="stat-value" style="font-size:16px;">${formatUZS(s.cash_revenue)}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">Jami mijozlar</div>
          <div class="stat-value">${s.total_customers}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">Ro‘yxatdan o‘tganlar</div>
          <div class="stat-value">${s.registered_customers}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">Jami buyurtmalar</div>
          <div class="stat-value">${s.total_orders}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">Kutilmoqda</div>
          <div class="stat-value">${s.pending_orders}</div>
        </div>
      `;
    } catch (err) {
      grid.innerHTML = `<div class="alert alert-warning">${escapeHtml(err.message)}</div>`;
    }
  }

  function updateAdminOrdersBadge(count) {
    const badge = document.getElementById("admin-orders-badge");
    if (!badge) return;
    if (count > 0) {
      badge.textContent = count;
      badge.classList.remove("hidden");
    } else {
      badge.classList.add("hidden");
    }
  }

  function renderAdminCustomers() {
    const list = document.getElementById("admin-customers-list");
    const empty = document.getElementById("admin-customers-empty");
    const q = (document.getElementById("admin-customer-search")?.value || "").trim().toLowerCase();
    const items = state.adminCustomersCache.filter((c) => {
      if (!q) return true;
      return (
        (c.full_name || "").toLowerCase().includes(q) ||
        (c.phone || "").toLowerCase().includes(q) ||
        (c.username || "").toLowerCase().includes(q) ||
        String(c.telegram_id).includes(q)
      );
    });
    if (!items.length) {
      list.innerHTML = "";
      empty.classList.remove("hidden");
      return;
    }
    empty.classList.add("hidden");
    list.innerHTML = items
      .map((c) => {
        const phoneClean = (c.phone || "").replace(/[^\d+]/g, "");
        const telPill = phoneClean
          ? `<a class="contact-pill" href="tel:${escapeHtml(phoneClean)}">📞 Qo‘ng‘iroq</a>`
          : "";
        const tgPill = c.username
          ? `<a class="contact-pill" href="https://t.me/${escapeHtml(c.username)}" target="_blank" rel="noopener">💬 Telegram</a>`
          : "";
        const unameLow = (c.username || "").trim().toLowerCase();
        const isAdm = c.role === "admin" || ["irw77", "ir0100", "abdurohman_007", "ahmadxon022"].includes(unameLow);
        const badgeHtml = isAdm
          ? `<span class="status-badge" style="background:rgba(251,191,36,0.16);color:#fbbf24;border:1px solid rgba(251,191,36,0.4);">👑 Admin</span>`
          : `<span class="status-badge ${c.is_registered ? "status-completed" : "status-pending_review"}">${c.is_registered ? "Mijoz" : "Yangi"}</span>`;
        const msgPill = c.telegram_id > 0
          ? `<button type="button" class="contact-pill" data-msg-user="${c.id}" data-msg-name="${escapeHtml(c.full_name || "Mijoz")}">✉️ Xabar</button>`
          : "";
        return `
          <div class="card">
            <div class="order-card-top">
              <strong>${escapeHtml(c.full_name || "Noma’lum")}</strong>
              ${badgeHtml}
            </div>
            <div class="cart-item-meta">
              📞 ${escapeHtml(c.phone || "Kiritilmagan")}<br/>
              ${c.username ? `@${escapeHtml(c.username)} · ` : ""}ID: <code>${c.telegram_id}</code><br/>
              ${isAdm ? "🛡️ <strong>Boshqaruvchi (Admin)</strong>" : `📦 Buyurtmalar: <strong>${c.orders_count}</strong> · 💰 ${formatUZS(c.total_spent)}`}
            </div>
            ${telPill || tgPill || msgPill ? `<div class="contact-pills">${telPill}${tgPill}${msgPill}</div>` : ""}
          </div>
        `;
      })
      .join("");
  }

  async function loadAdminCustomers() {
    const list = document.getElementById("admin-customers-list");
    const empty = document.getElementById("admin-customers-empty");
    try {
      state.adminCustomersCache = await apiFetch("/api/admin/customers");
      renderAdminCustomers();
    } catch (err) {
      list.innerHTML = `<div class="alert alert-warning">${escapeHtml(err.message)}</div>`;
      empty.classList.add("hidden");
    }
  }

  async function loadAdminHistory() {
    const list = document.getElementById("admin-history-list");
    const empty = document.getElementById("admin-history-empty");
    if (!list || !empty) return;
    try {
      const logs = await apiFetch("/api/admin/history");
      if (!logs.length) {
        list.innerHTML = "";
        empty.classList.remove("hidden");
        return;
      }
      empty.classList.add("hidden");
      list.innerHTML = logs
        .map(
          (l) => `
          <div class="card">
            <div class="order-card-top">
              <strong style="font-size:13px;">👮 ${escapeHtml(l.admin_name)}${l.admin_username ? ` (@${escapeHtml(l.admin_username)})` : ""}</strong>
              <span class="order-date">${formatDate(l.created_at)}</span>
            </div>
            <div class="cart-item-meta">
              ${escapeHtml(l.details)}
              ${l.customer_name ? `<br/>👤 Mijoz: <strong>${escapeHtml(l.customer_name)}</strong>${l.customer_phone ? ` · 📞 ${escapeHtml(l.customer_phone)}` : ""}` : ""}
            </div>
          </div>
        `
        )
        .join("");
    } catch (err) {
      list.innerHTML = `<div class="alert alert-warning">${escapeHtml(err.message)}</div>`;
      empty.classList.add("hidden");
    }
  }

  async function loadAdminChannels() {
    const list = document.getElementById("admin-channels-list");
    const empty = document.getElementById("admin-channels-empty");
    if (!list || !empty) return;
    try {
      const channels = await apiFetch("/api/admin/channels");
      if (!channels.length) {
        list.innerHTML = "";
        empty.classList.remove("hidden");
        return;
      }
      empty.classList.add("hidden");
      list.innerHTML = channels
        .map(
          (ch) => `
          <div class="card">
            <div class="order-card-top">
              <strong>📢 ${escapeHtml(ch.title || ch.username || ch.chat_id)}</strong>
              <span class="status-badge ${ch.is_active ? "status-completed" : "status-rejected"}">
                ${ch.is_active ? "Faol" : "O‘chirilgan"}
              </span>
            </div>
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-top:4px;">
              <div class="cart-item-meta">
                ${ch.username ? `@${escapeHtml(ch.username)} · ` : ""}ID: <code>${escapeHtml(ch.chat_id)}</code>
              </div>
              <button type="button" class="btn btn-danger btn-sm" data-delete-channel="${ch.chat_id}">Uzish</button>
            </div>
          </div>
        `
        )
        .join("");
    } catch (err) {
      list.innerHTML = `<div class="alert alert-warning">${escapeHtml(err.message)}</div>`;
      empty.classList.add("hidden");
    }
  }

  const REMINDER_TEMPLATES = [
    {
      label: "⚠️ Buyurtmalarga qaralmayapti",
      title: "Buyurtmalarni tekshirish",
      message: "2 kundan beri buyurtmalarga qaralmayapti! Iltimos, Admin Panelga kirib buyurtmalarni ko‘rib chiqing.",
      target: "admins",
      send_time: "10:00",
      repeat_days: 2,
    },
    {
      label: "📦 Ombor qoldig‘ini tekshirish",
      title: "Ombor qoldig‘i",
      message: "Qolmagan yoki kam qolgan mahsulotlar sonini tekshirib yangilang.",
      target: "admins",
      send_time: "09:00",
      repeat_days: 3,
    },
    {
      label: "🧺 Yangi mahsulotlar (mijozlarga)",
      title: "Yangi mahsulotlar",
      message: "Sochiqchi Urgut'da sifatli paxta sochiqlar mavjud! Buyurtma berish uchun Mini App'ni oching.",
      target: "customers",
      send_time: "11:00",
      repeat_days: 3,
    },
    {
      label: "✨ Haftalik taklif (mijozlarga)",
      title: "Sochiqchi Urgut taklifi",
      message: "Sochiqchi Urgut bilan hamkorligingiz uchun rahmat! Yangi buyurtmalaringizni kutib qolamiz.",
      target: "customers",
      send_time: "14:00",
      repeat_days: 7,
    },
  ];

  function renderReminderTemplates() {
    const box = document.getElementById("reminder-templates");
    if (!box) return;
    box.innerHTML = REMINDER_TEMPLATES.map(
      (t, i) => `<button type="button" class="chip" data-rem-tpl="${i}">${escapeHtml(t.label)}</button>`
    ).join("");
  }

  async function loadAdminReminders() {
    const list = document.getElementById("admin-reminders-list");
    const empty = document.getElementById("admin-reminders-empty");
    if (!list || !empty) return;
    try {
      const items = await apiFetch("/api/admin/reminders");
      if (!items.length) {
        list.innerHTML = "";
        empty.classList.remove("hidden");
        return;
      }
      empty.classList.add("hidden");
      const targetLabels = { admins: "👮 Adminlar", customers: "👥 Mijozlar", both: "📢 Hammaga" };
      list.innerHTML = items
        .map(
          (r) => `
          <div class="card" style="${r.is_active ? "" : "opacity:0.6;"}">
            <div class="order-card-top">
              <strong>⏰ ${escapeHtml(r.title)}</strong>
              <span class="status-badge ${r.is_active ? "status-completed" : "status-pending_review"}">
                ${r.is_active ? "Faol" : "To‘xtatilgan"}
              </span>
            </div>
            <div class="cart-item-meta" style="margin:4px 0 6px;">
              ${escapeHtml(r.message)}<br/>
              <strong>${targetLabels[r.target] || r.target}</strong> · 🕒 ${escapeHtml(r.send_time)} · Har <strong>${r.repeat_days}</strong> kunda
              ${r.last_sent_at ? `<br/>Oxirgi yuborilgan: ${formatDate(r.last_sent_at)}` : ""}
            </div>
            <div class="order-actions">
              <button type="button" class="btn btn-primary btn-sm" data-rem-send="${r.id}">▶️ Hozir yuborish</button>
              <button type="button" class="btn btn-ghost btn-sm" data-rem-toggle="${r.id}">${r.is_active ? "⏸ To‘xtatish" : "▶️ Yoqish"}</button>
              <button type="button" class="btn btn-danger btn-sm" data-rem-del="${r.id}">O‘chirish</button>
            </div>
          </div>
        `
        )
        .join("");
    } catch (err) {
      list.innerHTML = `<div class="alert alert-warning">${escapeHtml(err.message)}</div>`;
      empty.classList.add("hidden");
    }
  }

  function renderAdminOrders() {
    const list = document.getElementById("admin-orders-list");
    const empty = document.getElementById("admin-orders-empty");
    const activeCountEl = document.getElementById("adm-active-orders-count");
    const doneCountEl = document.getElementById("adm-done-orders-count");
    const q = (document.getElementById("admin-order-search")?.value || "").trim().toLowerCase();

    const searchMatched = state.adminOrdersCache.filter((o) => {
      if (!q) return true;
      return (
        String(o.id).includes(q) ||
        (o.customer_name || "").toLowerCase().includes(q) ||
        (o.customer_phone || "").toLowerCase().includes(q) ||
        (o.delivery_address || "").toLowerCase().includes(q)
      );
    });

    const doneItems = searchMatched.filter((o) => o.status === "completed");
    const activeItems = searchMatched.filter((o) => o.status !== "completed");

    if (activeCountEl) activeCountEl.textContent = String(activeItems.length);
    if (doneCountEl) doneCountEl.textContent = String(doneItems.length);

    document.querySelectorAll("[data-adm-order-tab]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.admOrderTab === state.adminOrdersTab);
    });

    const items = state.adminOrdersTab === "completed" ? doneItems : activeItems;
    if (!items.length) {
      list.innerHTML = "";
      empty.innerHTML = `<p>${
        state.adminOrdersTab === "completed"
          ? "Hozircha tugallangan buyurtmalar yo‘q."
          : "Faol buyurtmalar topilmadi."
      }</p>`;
      empty.classList.remove("hidden");
      return;
    }
    empty.classList.add("hidden");
    list.innerHTML = items.map((o) => renderOrderCard(o, true)).join("");
  }

  async function loadAdminOrders() {
    const filter = document.getElementById("admin-order-filter").value;
    const list = document.getElementById("admin-orders-list");
    const empty = document.getElementById("admin-orders-empty");
    try {
      state.adminOrdersCache = await apiFetch(`/api/admin/orders?status=${encodeURIComponent(filter)}`);
      const pending = state.adminOrdersCache.filter(
        (o) => o.status === "pending_review" || o.status === "paid_demo"
      ).length;
      if (filter === "all" || filter === "pending") updateAdminOrdersBadge(pending);
      renderAdminOrders();
    } catch (err) {
      list.innerHTML = `<div class="alert alert-warning">${escapeHtml(err.message)}</div>`;
      empty.classList.add("hidden");
    }
  }

  const COLOR_PRESETS = [
    { name: "Oq", hex: "#FFFFFF", darkCheck: true },
    { name: "Qora", hex: "#111827" },
    { name: "Kulrang", hex: "#6B7280" },
    { name: "Krem", hex: "#F5E6CA", darkCheck: true },
    { name: "Bej", hex: "#D6B89C", darkCheck: true },
    { name: "Jigarrang", hex: "#7C4A2D" },
    { name: "Qizil", hex: "#DC2626" },
    { name: "Bordo", hex: "#7F1D1D" },
    { name: "Pushti", hex: "#EC4899" },
    { name: "Shaftoli", hex: "#FFCBA4", darkCheck: true },
    { name: "Sariq", hex: "#EAB308", darkCheck: true },
    { name: "Zarg‘aldoq", hex: "#F97316" },
    { name: "Yashil", hex: "#16A34A" },
    { name: "Zaytun", hex: "#4D7C0F" },
    { name: "Feruza", hex: "#14B8A6" },
    { name: "Havorang", hex: "#38BDF8", darkCheck: true },
    { name: "Ko‘k", hex: "#2563EB" },
    { name: "To‘q ko‘k", hex: "#1E3A8A" },
    { name: "Binafsha", hex: "#9333EA" },
  ];

  function normalizeColorKey(s) {
    return String(s || "").trim().toLowerCase().replace(/[‘’'`ʻʼ]/g, "");
  }

  function formatColorName(raw) {
    const cleaned = String(raw || "").replace(/\s*#[0-9a-fA-F]{6}\b/g, "").trim();
    return cleaned || String(raw || "").trim();
  }

  function getColorHex(name) {
    const raw = String(name || "").trim();
    if (!raw) return null;
    const hexMatch = raw.match(/#[0-9a-fA-F]{6}\b/);
    if (hexMatch) return hexMatch[0];
    const key = normalizeColorKey(raw);
    const found = COLOR_PRESETS.find((c) => normalizeColorKey(c.name) === key);
    if (found) return found.hex;
    if (key.includes("shaftoli") || key.includes("persik")) return "#FFCBA4";
    if (key.includes("kok") && key.includes("toq")) return "#1E3A8A";
    if (key.includes("kok")) return "#2563EB";
    if (key.includes("oq")) return "#FFFFFF";
    if (key.includes("qora")) return "#111827";
    if (key.includes("qizil")) return "#DC2626";
    if (key.includes("yashil")) return "#16A34A";
    if (key.includes("sariq")) return "#EAB308";
    if (key.includes("pushti")) return "#EC4899";
    if (key.includes("kulrang") || key.includes("seriy")) return "#6B7280";
    if (key.includes("jigarrang")) return "#7C4A2D";
    if (key.includes("bej")) return "#D6B89C";
    if (key.includes("krem")) return "#F5E6CA";
    if (key.includes("binafsha")) return "#9333EA";
    if (key.includes("feruza") || key.includes("biryuza")) return "#14B8A6";
    if (key.includes("havorang")) return "#38BDF8";
    if (key.includes("bordo")) return "#7F1D1D";
    if (key.includes("oltin")) return "#D4AF37";
    return "#94A3B8";
  }

  function renderColorDot(name) {
    const hex = getColorHex(name);
    if (!hex) return "";
    return `<span class="color-dot" style="background:${hex};"></span>`;
  }

  let activeColorGroup = null;

  function setGroupColor(groupEl, color) {
    if (!groupEl) return;
    const val = String(color || "").trim();
    const hidden = groupEl.querySelector(".cg-color");
    if (hidden) hidden.value = val;
    const btn = groupEl.querySelector(".color-pick-btn");
    if (btn) {
      if (val) {
        btn.innerHTML = `${renderColorDot(val)}<span class="cpb-label">${escapeHtml(formatColorName(val))}</span>`;
      } else {
        btn.innerHTML = `<span>🎨</span><span class="cpb-label" style="opacity:0.75;">Rangni tanlang</span>`;
      }
    }
  }

  function openColorPicker(groupEl) {
    activeColorGroup = groupEl;
    const modal = document.getElementById("color-picker-modal");
    const grid = document.getElementById("cp-grid");
    const customInput = document.getElementById("cp-custom-input");
    const wheelInput = document.getElementById("cp-wheel-input");
    const wheelPreview = document.getElementById("cp-wheel-preview");
    if (!modal || !grid) return;
    const current = (groupEl?.querySelector(".cg-color")?.value || "").trim();
    const currentKey = normalizeColorKey(formatColorName(current));
    const currentHex = getColorHex(current) || "#FFCBA4";
    if (wheelInput) wheelInput.value = currentHex;
    if (wheelPreview) wheelPreview.style.background = currentHex;
    grid.innerHTML = COLOR_PRESETS.map((c) => {
      const selected = currentKey && normalizeColorKey(c.name) === currentKey;
      const checkColor = c.darkCheck ? "#0F172A" : "#FFFFFF";
      return `
        <button type="button" class="color-swatch-item ${selected ? "selected" : ""}" data-cp-color="${escapeHtml(c.name)}">
          <span class="color-swatch-circle" style="background:${c.hex};color:${checkColor};">${selected ? "✓" : ""}</span>
          <span>${escapeHtml(c.name)}</span>
        </button>`;
    }).join("");
    if (customInput) {
      const isPreset = COLOR_PRESETS.some((c) => normalizeColorKey(c.name) === currentKey);
      customInput.value = isPreset ? "" : current;
    }
    modal.classList.remove("hidden");
  }

  function addSizeRowToGroup(groupEl, size = "", price = "", stock = "") {
    const rowsWrap = groupEl.querySelector(".cg-rows");
    const row = document.createElement("div");
    row.className = "variant-row cg-row";
    const stockVal = stock === null || stock === undefined ? "" : String(stock);
    row.innerHTML = `
      <input type="text" class="var-size" placeholder="50x90 sm" value="${escapeHtml(size)}" required />
      <input type="number" class="var-price" placeholder="Narx" min="1" value="${escapeHtml(price)}" required />
      <input type="number" class="var-stock" placeholder="Soni" min="0" value="${escapeHtml(stockVal)}" />
      <button type="button" class="btn btn-danger btn-sm remove-var-btn" aria-label="O‘chirish">✕</button>
    `;
    row.querySelector(".remove-var-btn").addEventListener("click", () => {
      if (rowsWrap.children.length > 1) row.remove();
    });
    rowsWrap.appendChild(row);
    return row;
  }

  function addColorGroup(color = "", initialRows = null) {
    const container = document.getElementById("variants-container");
    const groupEl = document.createElement("div");
    groupEl.className = "color-group-card";
    groupEl.innerHTML = `
      <div class="color-group-header">
        <input type="hidden" class="cg-color" value="${escapeHtml(color || "")}" />
        <button type="button" class="color-pick-btn" title="Rangni tanlash"></button>
        <button type="button" class="btn btn-ghost btn-sm cg-add-size-btn">+ Razmer</button>
        <button type="button" class="btn btn-danger btn-sm cg-remove-btn" aria-label="Rangni o‘chirish">✕</button>
      </div>
      <div class="cg-labels">
        <span>Razmer</span>
        <span>Narx (so‘m)</span>
        <span>Soni</span>
        <span></span>
      </div>
      <div class="cg-rows"></div>
    `;
    setGroupColor(groupEl, color || "");
    groupEl.querySelector(".color-pick-btn").addEventListener("click", () => openColorPicker(groupEl));
    groupEl.querySelector(".cg-add-size-btn").addEventListener("click", () => {
      const lastPrice = groupEl.querySelector(".cg-rows .variant-row:last-child .var-price")?.value || "";
      const r = addSizeRowToGroup(groupEl, "", lastPrice, "");
      r.querySelector(".var-size")?.focus();
    });
    groupEl.querySelector(".cg-remove-btn").addEventListener("click", () => {
      if (container.children.length > 1) groupEl.remove();
    });

    if (Array.isArray(initialRows) && initialRows.length) {
      initialRows.forEach((v) => addSizeRowToGroup(groupEl, v.size || "", v.price ?? "", v.stock ?? ""));
    } else {
      addSizeRowToGroup(groupEl, "", "", "");
    }
    container.appendChild(groupEl);
    return groupEl;
  }

  function renderProductImagesPreview() {
    const grid = document.getElementById("prod-images-preview");
    if (!grid) return;
    const existing = state.existingEditImages || [];
    const newFiles = state.selectedNewFiles || [];
    if (!existing.length && !newFiles.length) {
      grid.innerHTML = "";
      grid.classList.add("hidden");
      return;
    }
    grid.classList.remove("hidden");
    const existingHtml = existing
      .map(
        (url, idx) => `
        <div class="prod-img-thumb">
          <img src="${escapeHtml(url)}" alt="Rasm ${idx + 1}"
            onerror="this.onerror=null;this.src='${PLACEHOLDER_SVG}'" data-zoom-img="${escapeHtml(url)}" />
          <button type="button" class="prod-img-del-btn" data-del-existing-img="${escapeHtml(url)}" title="O‘chirish" aria-label="O‘chirish">🗑</button>
        </div>`
      )
      .join("");
    const newHtml = newFiles
      .map(
        (entry, idx) => `
        <div class="prod-img-thumb">
          <img src="${escapeHtml(entry.previewUrl)}" alt="Yangi rasm ${idx + 1}" data-zoom-img="${escapeHtml(entry.previewUrl)}" />
          <span class="prod-img-tag">Yangi</span>
          <button type="button" class="prod-img-del-btn" data-del-new-img="${idx}" title="O‘chirish" aria-label="O‘chirish">🗑</button>
        </div>`
      )
      .join("");
    grid.innerHTML = existingHtml + newHtml;
  }

  function clearSelectedNewFiles() {
    (state.selectedNewFiles || []).forEach((entry) => {
      try {
        URL.revokeObjectURL(entry.previewUrl);
      } catch {
        // ignore
      }
    });
    state.selectedNewFiles = [];
  }

  function resetProductForm() {
    document.getElementById("prod-edit-id").value = "";
    document.getElementById("product-form-title").textContent = "Yangi mahsulot qo‘shish";
    document.getElementById("prod-name").value = "";
    document.getElementById("prod-category").value = "Sochiqlar";
    document.getElementById("prod-desc").value = "";
    document.getElementById("prod-image").value = "";
    state.existingEditImages = [];
    clearSelectedNewFiles();
    renderProductImagesPreview();
    const lowEl = document.getElementById("prod-low-stock");
    if (lowEl) lowEl.value = "";
    document.getElementById("prod-cancel-edit").classList.add("hidden");
    const statusBox = document.getElementById("prod-form-status");
    if (statusBox) {
      statusBox.textContent = "";
      statusBox.classList.add("hidden");
    }
    const container = document.getElementById("variants-container");
    container.innerHTML = "";
    addColorGroup("", [
      { size: "50x90 sm", price: "45000", stock: "" },
      { size: "70x140 sm", price: "95000", stock: "" },
    ]);
  }

  function renderAdminProducts() {
    const list = document.getElementById("admin-products-list");
    const empty = document.getElementById("admin-products-empty");
    const countEl = document.getElementById("admin-products-count");
    const inCountEl = document.getElementById("adm-in-stock-count");
    const outCountEl = document.getElementById("adm-out-stock-count");

    const all = state.adminProducts || [];
    // Populate category dropdown dynamically
    const catSel = document.getElementById("admin-prod-cat-filter");
    if (catSel) {
      const cats = Array.from(new Set(all.map((p) => (p.category || "").trim()).filter(Boolean))).sort();
      const prev = state.adminProdCategory || "all";
      catSel.innerHTML = [
        `<option value="all">Barchasi</option>`,
        ...cats.map((c) => `<option value="${escapeHtml(c)}" ${c === prev ? "selected" : ""}>${escapeHtml(c)}</option>`),
      ].join("");
    }

    const q = (state.adminProdSearch || "").trim().toLowerCase();
    const cat = state.adminProdCategory || "all";
    const filtered = all.filter((p) => {
      if (cat !== "all" && (p.category || "") !== cat) return false;
      if (q && !(p.name || "").toLowerCase().includes(q) && !(p.description || "").toLowerCase().includes(q)) return false;
      return true;
    });

    const outItems = filtered.filter((p) => hasAnyOutVariant(p));
    const inItems = filtered.filter((p) => !isProductOutOfStock(p));

    if (countEl) countEl.textContent = String(all.length);
    if (inCountEl) inCountEl.textContent = String(inItems.length);
    if (outCountEl) outCountEl.textContent = String(outItems.length);

    document.querySelectorAll("[data-adm-prod-tab]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.admProdTab === state.adminProdTab);
    });

    const items = state.adminProdTab === "out" ? outItems : inItems;

    if (!all.length) {
      list.innerHTML = "";
      empty.classList.remove("hidden");
      return;
    }
    empty.classList.add("hidden");

    if (!items.length) {
      list.innerHTML = `<div class="empty-state"><p>${
        state.adminProdTab === "out"
          ? "Qolmagan mahsulotlar yo‘q ✅"
          : "Mos mahsulot topilmadi."
      }</p></div>`;
      return;
    }

    list.innerHTML = items
      .map((p) => {
        const imgs = p.images && p.images.length ? p.images : p.image_url ? [p.image_url] : [];
        const src = imgs.length ? escapeHtml(imgs[0]) : PLACEHOLDER_SVG;
        const prodOut = isProductOutOfStock(p);
        const anyOut = hasAnyOutVariant(p);
        const outSizes = (p.variants || [])
          .filter((v) => v.stock !== null && v.stock !== undefined && Number(v.stock) <= 0)
          .map((v) => v.size);
        const threshold = p.low_stock_threshold !== null && p.low_stock_threshold !== undefined
          ? Number(p.low_stock_threshold)
          : 5;
        const lowVar = !prodOut && threshold > 0 && (p.variants || []).some(
          (v) => v.stock !== null && v.stock !== undefined && Number(v.stock) > 0 && Number(v.stock) < threshold
        );
        const showKeldi = anyOut || lowVar;
        const pVars = p.variants || [];
        const pColors = Array.from(new Set(pVars.map((v) => formatColorName(v.color)).filter(Boolean)));
        const pSizes = Array.from(new Set(pVars.map((v) => v.size).filter(Boolean)));
        const pPrices = pVars.map((v) => Number(v.price || 0)).filter((x) => x > 0);
        const pMinPrice = pPrices.length ? Math.min(...pPrices) : 0;
        const pMaxPrice = pPrices.length ? Math.max(...pPrices) : 0;
        const pPriceTxt = pMinPrice ? (pMinPrice === pMaxPrice ? formatUZS(pMinPrice) : `${formatUZS(pMinPrice)} dan`) : "";
        const summaryParts = [];
        if (pColors.length) summaryParts.push(`🎨 ${pColors.length} rang`);
        if (pSizes.length) summaryParts.push(`📏 ${pSizes.length} razmer`);
        if (pPriceTxt) summaryParts.push(pPriceTxt);
        const missingLine = anyOut
          ? `<div style="color:#fca5a5;font-size:11px;font-weight:700;margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">❌ Qolmagan: ${escapeHtml(outSizes.slice(0, 3).join(", "))}${outSizes.length > 3 ? ` +${outSizes.length - 3}` : ""}</div>`
          : "";
        return `
          <div class="admin-product-item ${p.is_active ? "" : "inactive"} ${anyOut ? "out-of-stock" : ""}">
            <div style="display:flex;gap:10px;align-items:center;flex:1;min-width:0;" data-open-admin-prod="${p.id}">
              <img src="${src}" alt="${escapeHtml(p.name)}"
                onerror="this.onerror=null;this.src='${PLACEHOLDER_SVG}'"
                style="width:56px;height:56px;object-fit:cover;border-radius:10px;flex-shrink:0;cursor:pointer;" />
              <div style="min-width:0;cursor:pointer;">
                <strong class="adm-prod-summary" style="display:block;${anyOut ? "color:#fca5a5;" : ""}">${escapeHtml(p.name)}</strong>
                ${prodOut ? ` <span class="status-badge status-rejected" style="font-size:10px;padding:1px 6px;">Qolmagan</span>` : anyOut ? ` <span class="status-badge status-rejected" style="font-size:10px;padding:1px 6px;">Ba’zi razmer yo‘q</span>` : lowVar ? ` <span class="status-badge status-pending_review" style="font-size:10px;padding:1px 6px;">⚠️ Kam qoldi</span>` : ""}
                <div class="cart-item-meta adm-prod-summary">
                  ${escapeHtml(p.category)} · ${p.is_active ? "Faol" : "Nofaol"}${imgs.length > 1 ? ` · 🖼 ${imgs.length}` : ""}
                </div>
                <div class="cart-item-meta adm-prod-summary" style="font-weight:600;">
                  ${summaryParts.join(" · ") || "Varianti yo‘q"}
                </div>
                ${missingLine}
              </div>
            </div>
            <div class="order-actions" style="flex-direction:column;align-items:stretch;">
              ${showKeldi ? `<button type="button" class="btn btn-primary btn-sm" data-restock-prod="${p.id}">📦 Keldi</button>` : ""}
              <button type="button" class="btn btn-ghost btn-sm" data-broadcast-prod="${p.id}">📢 Kanalga</button>
              <button type="button" class="btn btn-ghost btn-sm" data-edit-prod="${p.id}">Tahrirlash</button>
              <button type="button" class="btn btn-danger btn-sm" data-delete-prod="${p.id}">O‘chirish</button>
            </div>
          </div>
        `;
      })
      .join("");
  }

  async function loadAdminProducts() {
    const list = document.getElementById("admin-products-list");
    const empty = document.getElementById("admin-products-empty");
    try {
      state.adminProducts = await apiFetch("/api/admin/products");
      renderAdminProducts();
    } catch (err) {
      list.innerHTML = `<div class="alert alert-warning">${escapeHtml(err.message)}</div>`;
      empty.classList.add("hidden");
    }
  }

  // ---------- Event Bindings ----------
  function bindEvents() {
    document.querySelectorAll(".nav-item, .nav-fab").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.tab));
    });
    document.getElementById("empty-add-product-btn")?.addEventListener("click", () => {
      resetProductForm();
      switchTab("adm-add");
    });
    document.querySelectorAll("[data-go-tab]").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.goTab));
    });

    // Search
    let searchTimer = null;
    document.getElementById("search-input").addEventListener("input", (e) => {
      state.search = e.target.value.trim();
      clearTimeout(searchTimer);
      searchTimer = setTimeout(loadCatalog, 220);
    });

    // Categories
    document.getElementById("category-chips").addEventListener("click", (e) => {
      const chip = e.target.closest(".chip");
      if (!chip) return;
      state.selectedCategory = chip.dataset.cat;
      document.querySelectorAll("#category-chips .chip").forEach((c) => c.classList.remove("active"));
      chip.classList.add("active");
      loadCatalog();
    });

    // Size filter
    document.getElementById("size-filter").addEventListener("change", (e) => {
      state.selectedSize = e.target.value;
      loadCatalog();
    });

    // Catalog grid
    document.getElementById("catalog-grid").addEventListener("click", (e) => {
      const colorPill = e.target.closest(".color-pill");
      if (colorPill) {
        const prodId = Number(colorPill.dataset.colorProd);
        const colorVal = colorPill.dataset.colorVal;
        state.selectedColorByProduct[prodId] = colorVal;
        const product = state.products.find((p) => p.id === prodId);
        if (!product) return;
        const variants = (product.variants || []).filter((v) => v.is_available);
        const colorVars = variants.filter((v) => ((v.color || "").trim() || "Boshqa") === colorVal);
        const nextVar = colorVars.find((v) => v.stock === null || v.stock === undefined || Number(v.stock) > 0) || colorVars[0];
        if (!nextVar) return;
        state.selectedVariantByProduct[prodId] = nextVar.id;

        const colorsWrap = document.getElementById(`colors-${prodId}`);
        if (colorsWrap) {
          colorsWrap.querySelectorAll(".color-pill").forEach((x) => x.classList.remove("active"));
          colorPill.classList.add("active");
        }
        const sizesWrap = document.getElementById(`sizes-${prodId}`);
        if (sizesWrap) {
          sizesWrap.innerHTML = colorVars
            .map((v) => {
              const vOut = v.stock !== null && v.stock !== undefined && Number(v.stock) <= 0;
              return `<button type="button" class="size-pill ${v.id === nextVar.id ? "active" : ""} ${vOut ? "out-of-stock" : ""}" data-prod="${prodId}" data-var="${v.id}"><span>${escapeHtml(v.size)}</span></button>`;
            })
            .join("");
        }
        document.getElementById(`price-${prodId}`).textContent = formatUZS(nextVar.price);
        const stockEl = document.getElementById(`stock-${prodId}`);
        if (stockEl) stockEl.innerHTML = formatStockHtml(nextVar.stock);
        const addBtn = document.getElementById(`add-btn-${prodId}`);
        if (addBtn) {
          const out = nextVar.stock !== null && nextVar.stock !== undefined && Number(nextVar.stock) <= 0;
          addBtn.disabled = out;
          addBtn.textContent = out ? "Tugagan" : "Savatchaga qo‘shish";
        }
        return;
      }
      const pill = e.target.closest(".size-pill");
      if (pill) {
        const prodId = Number(pill.dataset.prod);
        const varId = Number(pill.dataset.var);
        state.selectedVariantByProduct[prodId] = varId;
        const product = state.products.find((p) => p.id === prodId);
        const variant = product?.variants.find((v) => v.id === varId);
        if (variant) {
          document.getElementById(`price-${prodId}`).textContent = formatUZS(variant.price);
          const stockEl = document.getElementById(`stock-${prodId}`);
          if (stockEl) stockEl.innerHTML = formatStockHtml(variant.stock);
          const addBtn = document.getElementById(`add-btn-${prodId}`);
          if (addBtn) {
            const out = variant.stock !== null && variant.stock !== undefined && Number(variant.stock) <= 0;
            addBtn.disabled = out;
            addBtn.textContent = out ? "Tugagan" : "Savatchaga qo‘shish";
          }
        }
        pill.parentElement.querySelectorAll(".size-pill").forEach((x) => x.classList.remove("active"));
        pill.classList.add("active");
        return;
      }
      const addBtn = e.target.closest("[data-add-prod]");
      if (addBtn) addToCart(Number(addBtn.dataset.addProd));
    });

    // Cart qty
    document.getElementById("cart-items").addEventListener("click", (e) => {
      const btn = e.target.closest(".qty-btn");
      if (!btn) return;
      const idx = Number(btn.dataset.qtyIdx);
      const delta = Number(btn.dataset.delta);
      const item = state.cart[idx];
      if (!item) return;
      item.quantity += delta;
      if (item.quantity <= 0) state.cart.splice(idx, 1);
      saveCart();
      renderCart();
    });

    // Register modal
    document.getElementById("register-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const res = await apiFetch("/api/auth/register", {
          method: "POST",
          body: JSON.stringify({
            full_name: document.getElementById("reg-name").value.trim(),
            phone: document.getElementById("reg-phone").value.trim(),
          }),
        });
        state.user = res;
        if (res.session_token) {
          state.sessionToken = res.session_token;
          localStorage.setItem("sohiqchiurgut_session", res.session_token);
        }
        document.getElementById("register-modal").classList.add("hidden");
        await loadFavorites();
        renderCatalog();
        showToast("Muvaffaqiyatli ro‘yxatdan o‘tdingiz!");
      } catch (err) {
        showToast(err.message);
      }
    });

    // GPS location button
    document.getElementById("get-location-btn").addEventListener("click", () => {
      const statusEl = document.getElementById("location-status");
      if (!navigator.geolocation) {
        showToast("Qurilmangiz GPS ni qo‘llab-quvvatlamaydi.");
        return;
      }
      statusEl.textContent = "Lokatsiya aniqlanmoqda...";
      statusEl.classList.remove("hidden");
      navigator.geolocation.getCurrentPosition(
        (pos) => {
          const lat = pos.coords.latitude;
          const lng = pos.coords.longitude;
          state.location = { lat, lng };
          statusEl.innerHTML = `✅ Belgilandi: <a href="https://maps.google.com/?q=${lat},${lng}" target="_blank" rel="noopener" style="color:var(--primary);font-weight:700;">${lat.toFixed(5)}, ${lng.toFixed(5)}</a>`;
          const addrInput = document.getElementById("co-address");
          if (!addrInput.value.trim()) {
            addrInput.value = `Lokatsiya (${lat.toFixed(5)}, ${lng.toFixed(5)})`;
          }
        },
        () => {
          statusEl.textContent = "Lokatsiya olinmadi. Manzilni qo‘lda yozing.";
        },
        { enableHighAccuracy: true, timeout: 10000 }
      );
    });

    // Checkout modal
    document.getElementById("open-checkout-btn").addEventListener("click", openCheckout);
    document.getElementById("close-checkout-btn").addEventListener("click", () => {
      document.getElementById("checkout-modal").classList.add("hidden");
    });
    document.getElementById("co-done-btn").addEventListener("click", () => {
      document.getElementById("checkout-modal").classList.add("hidden");
      switchTab("orders");
    });
    document.querySelectorAll('input[name="payment_method"]').forEach((r) => {
      r.addEventListener("change", toggleCardBox);
    });
    document.getElementById("copy-card-btn").addEventListener("click", () => {
      const num = document.getElementById("card-number-display").textContent.replace(/\s+/g, "");
      if (navigator.clipboard) {
        navigator.clipboard.writeText(num).then(() => showToast("Karta raqami nusxalandi!"));
      } else {
        showToast(num);
      }
    });

    document.getElementById("checkout-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const submitBtn = document.getElementById("co-submit-btn");
      submitBtn.disabled = true;
      submitBtn.textContent = "Yuborilmoqda...";

      try {
        const paymentMethod =
          document.querySelector('input[name="payment_method"]:checked')?.value || "naqd";
        const address = document.getElementById("co-address").value.trim();
        if (address.length < 3) {
          throw new Error("Manzilni kiritish majburiy!");
        }

        let receiptUrl = null;
        if (paymentMethod === "karta") {
          const receiptInput = document.getElementById("co-receipt");
          if (!receiptInput.files || !receiptInput.files[0]) {
            throw new Error("Iltimos, to‘lov cheki rasmini yuklang!");
          }
          const fd = new FormData();
          fd.append("file", receiptInput.files[0]);
          const uploaded = await apiFetch("/api/orders/upload-receipt", { method: "POST", body: fd });
          receiptUrl = uploaded.receipt_url;
        }

        const order = await apiFetch("/api/orders", {
          method: "POST",
          body: JSON.stringify({
            items: state.cart.map((c) => ({
              product_id: c.product_id,
              variant_id: c.variant_id,
              quantity: c.quantity,
            })),
            customer_name: document.getElementById("co-name").value.trim(),
            customer_phone: document.getElementById("co-phone").value.trim(),
            delivery_address: address,
            latitude: state.location ? state.location.lat : null,
            longitude: state.location ? state.location.lng : null,
            note: document.getElementById("co-note").value.trim(),
            payment_method: paymentMethod,
            receipt_url: receiptUrl,
          }),
        });

        state.cart = [];
        state.location = null;
        saveCart();
        renderCart();

        document.getElementById("checkout-form").classList.add("hidden");
        document.getElementById("checkout-success-text").textContent =
          `Buyurtma #${order.id} qabul qilindi (${formatUZS(order.total_amount)}). ${
            paymentMethod === "karta" ? "Chekingiz adminga yuborildi." : "Tez orada siz bilan bog‘lanamiz."
          }`;
        document.getElementById("checkout-success").classList.remove("hidden");
      } catch (err) {
        showToast(err.message);
      } finally {
        submitBtn.disabled = false;
        submitBtn.textContent = "Buyurtmani yuborish";
      }
    });

    // Admin password login modal (works everywhere: Telegram & browser)
    document.getElementById("open-admin-login-btn").addEventListener("click", () => {
      document.getElementById("admin-password-input").value = "";
      document.getElementById("admin-login-modal").classList.remove("hidden");
    });
    document.getElementById("close-admin-login-btn").addEventListener("click", () => {
      document.getElementById("admin-login-modal").classList.add("hidden");
    });
    document.getElementById("admin-login-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = document.getElementById("admin-login-submit");
      btn.disabled = true;
      try {
        const res = await apiFetch("/api/admin/login", {
          method: "POST",
          body: JSON.stringify({ password: document.getElementById("admin-password-input").value }),
        });
        if (res.admin_token) {
          state.adminToken = res.admin_token;
          localStorage.setItem("sohiqchiurgut_admin_token", res.admin_token);
        }
        if (state.user) {
          state.user.is_admin = true;
          state.user.role = "admin";
        }
        document.getElementById("admin-login-modal").classList.add("hidden");
        showToast("Admin Panel ochildi!");
        applyAdminMode();
      } catch (err) {
        showToast(err.message);
      } finally {
        btn.disabled = false;
      }
    });

    // Refresh buttons
    document.getElementById("refresh-orders-btn").addEventListener("click", loadMyOrders);
    document.getElementById("admin-refresh-orders").addEventListener("click", loadAdminOrders);
    document.getElementById("admin-refresh-products").addEventListener("click", loadAdminProducts);
    document.getElementById("admin-refresh-customers").addEventListener("click", loadAdminCustomers);
    document.getElementById("admin-refresh-info")?.addEventListener("click", () => {
      loadAdminStats();
      loadAdminSettings();
      loadAdminChannels();
      loadAdminHistory();
    });

    // Admin orders filter & status actions
    let pendingCompleteOrderId = null;
    const closeCompleteModal = () => {
      pendingCompleteOrderId = null;
      document.getElementById("complete-confirm-modal")?.classList.add("hidden");
    };
    const finishCompleteOrder = async (openReceipt) => {
      if (!pendingCompleteOrderId) return;
      const oid = pendingCompleteOrderId;
      const yesBtn = document.getElementById("cc-yes-btn");
      const noBtn = document.getElementById("cc-no-btn");
      if (yesBtn) yesBtn.disabled = true;
      if (noBtn) noBtn.disabled = true;
      try {
        await apiFetch(`/api/admin/orders/${oid}/status`, {
          method: "PATCH",
          body: JSON.stringify({ status: "completed" }),
        });
        closeCompleteModal();
        showToast(`✅ Buyurtma #${oid} yakunlandi!`);
        await loadAdminOrders();
        if (openReceipt) {
          openReceiptPreview(oid);
        }
      } catch (err) {
        showToast(err.message);
      } finally {
        if (yesBtn) yesBtn.disabled = false;
        if (noBtn) noBtn.disabled = false;
      }
    };
    document.getElementById("cc-yes-btn")?.addEventListener("click", () => finishCompleteOrder(true));
    document.getElementById("cc-no-btn")?.addEventListener("click", () => finishCompleteOrder(false));

    document.getElementById("admin-order-filter").addEventListener("change", loadAdminOrders);
    document.getElementById("admin-orders-list").addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-order-status]");
      if (!btn) return;
      if (btn.dataset.orderStatus === "completed") {
        pendingCompleteOrderId = Number(btn.dataset.orderId);
        document.getElementById("cc-text").innerHTML =
          `Buyurtma <strong>#${pendingCompleteOrderId}</strong> yakunlanadi. <strong>Chekni chiqarasizmi?</strong>`;
        document.getElementById("complete-confirm-modal")?.classList.remove("hidden");
        return;
      }
      try {
        await apiFetch(`/api/admin/orders/${btn.dataset.orderId}/status`, {
          method: "PATCH",
          body: JSON.stringify({ status: btn.dataset.orderStatus }),
        });
        showToast(`Buyurtma #${btn.dataset.orderId} holati yangilandi`);
        loadAdminOrders();
      } catch (err) {
        showToast(err.message);
      }
    });

    // Admin product form (add / edit)
    document.getElementById("add-color-btn")?.addEventListener("click", () => {
      const firstGroup = document.querySelector("#variants-container .color-group-card");
      let copiedRows = null;
      if (firstGroup) {
        const rows = Array.from(firstGroup.querySelectorAll(".variant-row"))
          .map((r) => ({
            size: (r.querySelector(".var-size")?.value || "").trim(),
            price: (r.querySelector(".var-price")?.value || "").trim(),
            stock: "",
          }))
          .filter((v) => v.size || v.price);
        if (rows.length) copiedRows = rows;
      }
      const group = addColorGroup("", copiedRows);
      if (copiedRows && copiedRows.length) {
        showToast(`1-rangdagi ${copiedRows.length} ta razmer va narx nusxalandi!`);
      }
      group.scrollIntoView({ behavior: "smooth", block: "center" });
      openColorPicker(group);
    });

    const focusNextFieldInGroup = (targetGroup) => {
      const firstEmptySize = Array.from(targetGroup.querySelectorAll(".var-size")).find((el) => !el.value.trim());
      if (firstEmptySize) {
        firstEmptySize.focus();
        return;
      }
      const firstEmptyStock = Array.from(targetGroup.querySelectorAll(".var-stock")).find((el) => !el.value.trim());
      if (firstEmptyStock) {
        firstEmptyStock.focus();
        return;
      }
      targetGroup.querySelector(".var-size")?.focus();
    };

    // Color picker modal handlers
    const closeColorPicker = () => {
      activeColorGroup = null;
      document.getElementById("color-picker-modal")?.classList.add("hidden");
    };
    document.getElementById("close-cp-btn")?.addEventListener("click", closeColorPicker);
    document.getElementById("color-picker-modal")?.addEventListener("click", (e) => {
      if (e.target.id === "color-picker-modal") closeColorPicker();
    });
    document.getElementById("cp-grid")?.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-cp-color]");
      if (!btn || !activeColorGroup) return;
      const targetGroup = activeColorGroup;
      setGroupColor(targetGroup, btn.dataset.cpColor);
      closeColorPicker();
      focusNextFieldInGroup(targetGroup);
    });
    document.getElementById("cp-wheel-input")?.addEventListener("input", (e) => {
      const hex = e.target.value;
      const preview = document.getElementById("cp-wheel-preview");
      if (preview) preview.style.background = hex;
    });
    document.getElementById("cp-custom-btn")?.addEventListener("click", () => {
      const val = (document.getElementById("cp-custom-input")?.value || "").trim();
      const wheelHex = (document.getElementById("cp-wheel-input")?.value || "").trim();
      if (!activeColorGroup) return;
      if (!val && !wheelHex) {
        showToast("Rang nomini kiriting yoki dumaloq rangdan tanlang.");
        return;
      }
      const savedColor = val
        ? (wheelHex ? `${val} ${wheelHex.toUpperCase()}` : val)
        : wheelHex.toUpperCase();
      const targetGroup = activeColorGroup;
      setGroupColor(targetGroup, savedColor);
      closeColorPicker();
      focusNextFieldInGroup(targetGroup);
    });
    document.getElementById("cp-clear-btn")?.addEventListener("click", () => {
      if (activeColorGroup) setGroupColor(activeColorGroup, "");
      closeColorPicker();
    });

    document.getElementById("prod-cancel-edit").addEventListener("click", () => {
      resetProductForm();
      switchTab("adm-products");
    });

    // Live thumbnail preview when selecting product images (Add & Edit)
    document.getElementById("prod-image")?.addEventListener("change", (e) => {
      const files = Array.from(e.target.files || []);
      if (!files.length) return;
      const existingCount = (state.existingEditImages || []).length;
      const currentNewCount = (state.selectedNewFiles || []).length;
      const slots = Math.max(0, 10 - existingCount - currentNewCount);
      if (slots <= 0) {
        showToast("Maksimal 10 ta rasm bo‘lishi mumkin! Avval biror rasmni o‘chiring.");
        e.target.value = "";
        return;
      }
      files.slice(0, slots).forEach((file) => {
        state.selectedNewFiles.push({ file, previewUrl: URL.createObjectURL(file) });
      });
      if (files.length > slots) {
        showToast(`Faqat ${slots} ta rasm qo‘shildi (maksimal 10 ta).`);
      }
      e.target.value = "";
      renderProductImagesPreview();
    });

    // Single product image delete modal (trash icon -> Ha / Yo'q)
    let pendingDeleteImage = null; // { type: 'existing'|'new', url?: string, index?: number }
    const closeDelImgModal = () => {
      pendingDeleteImage = null;
      document.getElementById("delete-image-modal")?.classList.add("hidden");
    };
    document.getElementById("di-no-btn")?.addEventListener("click", closeDelImgModal);
    document.getElementById("prod-images-preview")?.addEventListener("click", (e) => {
      const exBtn = e.target.closest("[data-del-existing-img]");
      if (exBtn) {
        e.stopPropagation();
        pendingDeleteImage = { type: "existing", url: exBtn.dataset.delExistingImg };
        document.getElementById("delete-image-modal")?.classList.remove("hidden");
        return;
      }
      const newBtn = e.target.closest("[data-del-new-img]");
      if (newBtn) {
        e.stopPropagation();
        pendingDeleteImage = { type: "new", index: Number(newBtn.dataset.delNewImg) };
        document.getElementById("delete-image-modal")?.classList.remove("hidden");
      }
    });
    document.getElementById("di-yes-btn")?.addEventListener("click", async () => {
      if (!pendingDeleteImage) return;
      const target = pendingDeleteImage;
      const yesBtn = document.getElementById("di-yes-btn");
      if (target.type === "new") {
        const entry = state.selectedNewFiles[target.index];
        if (entry) {
          try { URL.revokeObjectURL(entry.previewUrl); } catch { /* ignore */ }
          state.selectedNewFiles.splice(target.index, 1);
        }
        closeDelImgModal();
        renderProductImagesPreview();
        showToast("Rasm olib tashlandi.");
        return;
      }
      const editId = document.getElementById("prod-edit-id").value;
      if (!editId) {
        closeDelImgModal();
        return;
      }
      if (yesBtn) yesBtn.disabled = true;
      try {
        const updated = await apiFetch(`/api/admin/products/${editId}/images/delete`, {
          method: "POST",
          body: JSON.stringify({ image_url: target.url }),
        });
        state.existingEditImages = (updated.images && updated.images.length)
          ? updated.images
          : (updated.image_url ? [updated.image_url] : []);
        const idx = state.adminProducts.findIndex((p) => p.id === updated.id);
        if (idx >= 0) state.adminProducts[idx] = updated;
        closeDelImgModal();
        renderProductImagesPreview();
        showToast("🗑 Rasm o‘chirildi!");
      } catch (err) {
        showToast(err.message || "Rasmni o‘chirib bo‘lmadi.");
      } finally {
        if (yesBtn) yesBtn.disabled = false;
      }
    });

    document.getElementById("admin-product-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const submitBtn = document.getElementById("prod-submit-btn");
      const statusBox = document.getElementById("prod-form-status");
      const showFormErr = (msg) => {
        if (statusBox) {
          statusBox.textContent = msg;
          statusBox.classList.remove("hidden");
        }
        showToast(msg);
      };
      if (statusBox) {
        statusBox.textContent = "";
        statusBox.classList.add("hidden");
      }

      const editId = document.getElementById("prod-edit-id").value;
      const nameVal = document.getElementById("prod-name").value.trim();
      if (nameVal.length < 2) {
        showFormErr("Mahsulot nomi kamida 2 ta belgidan iborat bo‘lishi kerak.");
        return;
      }

      const variants = [];
      document.querySelectorAll("#variants-container .color-group-card").forEach((groupEl) => {
        const rawColor = (groupEl.querySelector(".cg-color")?.value || "").trim();
        groupEl.querySelectorAll(".variant-row").forEach((r) => {
          const sizeVal = (r.querySelector(".var-size")?.value || "").trim();
          const priceVal = Number(r.querySelector(".var-price")?.value || 0);
          const rawStock = (r.querySelector(".var-stock")?.value || "").trim();
          if (sizeVal && priceVal > 0) {
            variants.push({
              size: sizeVal,
              color: rawColor || null,
              price: priceVal,
              stock: rawStock === "" ? null : Number(rawStock),
              is_available: true,
            });
          }
        });
      });

      if (!variants.length) {
        showFormErr("Kamida bitta razmer va 0 dan katta narx kiriting.");
        return;
      }

      const fd = new FormData();
      fd.append("name", nameVal);
      fd.append("category", document.getElementById("prod-category").value.trim() || "Sochiqlar");
      fd.append("description", document.getElementById("prod-desc").value.trim());
      fd.append("low_stock_threshold", (document.getElementById("prod-low-stock")?.value || "").trim());
      fd.append("variants", JSON.stringify(variants));
      if (state.selectedNewFiles && state.selectedNewFiles.length) {
        state.selectedNewFiles.slice(0, 5).forEach((entry) => fd.append("images", entry.file));
      }

      if (submitBtn) {
        submitBtn.disabled = true;
        submitBtn.textContent = "Saqlanmoqda...";
      }

      try {
        if (editId) {
          await apiFetch(`/api/admin/products/${editId}`, { method: "PUT", body: fd });
          const msg = "✅ Mahsulot yangilandi!";
          showToast(msg);
          if (tg && typeof tg.showAlert === "function") tg.showAlert(msg);
        } else {
          await apiFetch("/api/admin/products", { method: "POST", body: fd });
          const msg = "✅ Mahsulot qo‘shildi!";
          showToast(msg);
          if (tg && typeof tg.showAlert === "function") tg.showAlert(msg);
        }
        resetProductForm();
        switchTab("adm-products");
        await loadAdminProducts();
      } catch (err) {
        showFormErr(err.message || "Saqlashda xatolik yuz berdi.");
      } finally {
        if (submitBtn) {
          submitBtn.disabled = false;
          submitBtn.textContent = "Saqlash";
        }
      }
    });

    // Admin product list: broadcast, edit & delete
    document.getElementById("admin-products-list").addEventListener("click", async (e) => {
      const bcBtn = e.target.closest("[data-broadcast-prod]");
      if (bcBtn) {
        const id = Number(bcBtn.dataset.broadcastProd);
        bcBtn.disabled = true;
        try {
          const res = await apiFetch(`/api/admin/products/${id}/broadcast`, { method: "POST" });
          showToast(`📢 ${res.channels_count || 1} ta kanalga yuborildi!`);
        } catch (err) {
          showToast(err.message);
        } finally {
          bcBtn.disabled = false;
        }
        return;
      }

      const editBtn = e.target.closest("[data-edit-prod]");
      if (editBtn) {
        const prod = state.adminProducts.find((p) => p.id === Number(editBtn.dataset.editProd));
        if (!prod) return;
        document.getElementById("prod-edit-id").value = String(prod.id);
        document.getElementById("product-form-title").textContent = `Tahrirlash: ${prod.name}`;
        document.getElementById("prod-name").value = prod.name;
        document.getElementById("prod-category").value = prod.category;
        document.getElementById("prod-desc").value = prod.description || "";
        const lowEl = document.getElementById("prod-low-stock");
        if (lowEl) lowEl.value = prod.low_stock_threshold === null || prod.low_stock_threshold === undefined ? "" : String(prod.low_stock_threshold);
        document.getElementById("prod-image").value = "";
        state.existingEditImages = (prod.images && prod.images.length)
          ? [...prod.images]
          : (prod.image_url ? [prod.image_url] : []);
        clearSelectedNewFiles();
        renderProductImagesPreview();
        document.getElementById("prod-cancel-edit").classList.remove("hidden");

        const container = document.getElementById("variants-container");
        container.innerHTML = "";
        const groupsMap = new Map();
        (prod.variants || []).forEach((v) => {
          const cKey = (v.color || "").trim();
          if (!groupsMap.has(cKey)) groupsMap.set(cKey, []);
          groupsMap.get(cKey).push(v);
        });
        if (groupsMap.size === 0) {
          addColorGroup("", null);
        } else {
          groupsMap.forEach((rows, colorName) => addColorGroup(colorName, rows));
        }
        switchTab("adm-add");
        return;
      }

      const restockBtn = e.target.closest("[data-restock-prod]");
      if (restockBtn) {
        const prod = state.adminProducts.find((p) => p.id === Number(restockBtn.dataset.restockProd));
        if (!prod) return;
        document.getElementById("restock-prod-id").value = String(prod.id);
        document.getElementById("restock-prod-name").textContent = prod.name;
        const listEl = document.getElementById("restock-variants-list");
        listEl.innerHTML = (prod.variants || [])
          .map((v) => {
            const cur =
              v.stock === null || v.stock === undefined
                ? "cheksiz"
                : `${v.stock} dona`;
            return `
              <div class="restock-row" data-var-id="${v.id}">
                <div>
                  <strong style="font-size:13px;">${escapeHtml(v.size)}</strong>
                  <div class="cart-item-meta">Hozir: ${cur}</div>
                </div>
                <input type="number" class="restock-qty-input" min="0" placeholder="+ soni" value="" />
              </div>`;
          })
          .join("");
        document.getElementById("restock-modal").classList.remove("hidden");
        return;
      }

      const delBtn = e.target.closest("[data-delete-prod]");
      if (delBtn) {
        const id = Number(delBtn.dataset.deleteProd);
        const prod = state.adminProducts.find((p) => p.id === id);
        if (!prod) return;
        pendingDeleteProductId = id;
        document.getElementById("del-confirm-text").textContent =
          `Haqiqatdan ham "${prod.name}"ni o‘chirmoqchimisiz?`;
        document.getElementById("delete-confirm-modal").classList.remove("hidden");
      }
    });

    // Admin product Bor / Qolmaganlar tabs
    document.querySelectorAll("[data-adm-prod-tab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.adminProdTab = btn.dataset.admProdTab || "available";
        renderAdminProducts();
      });
    });

    // Delete confirmation modal (Ha / Yo'q)
    let pendingDeleteProductId = null;
    const closeDeleteModal = () => {
      pendingDeleteProductId = null;
      document.getElementById("delete-confirm-modal")?.classList.add("hidden");
    };
    document.getElementById("del-confirm-no")?.addEventListener("click", closeDeleteModal);
    document.getElementById("del-confirm-yes")?.addEventListener("click", async () => {
      if (!pendingDeleteProductId) return;
      const id = pendingDeleteProductId;
      const yesBtn = document.getElementById("del-confirm-yes");
      if (yesBtn) yesBtn.disabled = true;
      try {
        await apiFetch(`/api/admin/products/${id}`, { method: "DELETE" });
        closeDeleteModal();
        showToast("🗑 Mahsulot o‘chirildi!");
        await loadAdminProducts();
      } catch (err) {
        showToast(err.message);
      } finally {
        if (yesBtn) yesBtn.disabled = false;
      }
    });

    // Restock (Keldi) modal -> asks "Kanalga xabar berilsinmi? Ha / Yo'q"
    let pendingRestock = null;
    const closeRestockModal = () => {
      document.getElementById("restock-modal")?.classList.add("hidden");
    };
    const closeRestockConfirmModal = () => {
      pendingRestock = null;
      document.getElementById("restock-confirm-modal")?.classList.add("hidden");
    };
    const executeRestock = async (notifyChannels) => {
      if (!pendingRestock) return;
      const { prodId, items } = pendingRestock;
      const yesBtn = document.getElementById("rc-yes-btn");
      const noBtn = document.getElementById("rc-no-btn");
      if (yesBtn) yesBtn.disabled = true;
      if (noBtn) noBtn.disabled = true;
      try {
        await apiFetch(`/api/admin/products/${prodId}/restock`, {
          method: "POST",
          body: JSON.stringify({ items, notify_channels: notifyChannels }),
        });
        closeRestockConfirmModal();
        closeRestockModal();
        const msg = notifyChannels
          ? "✅ Mahsulot soni yangilandi va kanalga xabar yuborildi!"
          : "✅ Mahsulot soni yangilandi!";
        showToast(msg);
        if (tg && typeof tg.showAlert === "function") tg.showAlert(msg);
        await loadAdminProducts();
      } catch (err) {
        showToast(err.message);
      } finally {
        if (yesBtn) yesBtn.disabled = false;
        if (noBtn) noBtn.disabled = false;
      }
    };
    document.getElementById("close-restock-btn")?.addEventListener("click", closeRestockModal);
    document.getElementById("cancel-restock-btn")?.addEventListener("click", closeRestockModal);
    document.getElementById("rc-yes-btn")?.addEventListener("click", () => executeRestock(true));
    document.getElementById("rc-no-btn")?.addEventListener("click", () => executeRestock(false));
    document.getElementById("restock-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      const prodId = Number(document.getElementById("restock-prod-id").value);
      const items = Array.from(document.querySelectorAll("#restock-variants-list .restock-row"))
        .map((row) => ({
          variant_id: Number(row.dataset.varId),
          add_qty: Number(row.querySelector(".restock-qty-input")?.value || 0),
        }))
        .filter((it) => it.variant_id > 0 && it.add_qty > 0);
      if (!items.length) {
        showToast("Kamida bitta razmer uchun kelgan sonni kiriting.");
        return;
      }
      pendingRestock = { prodId, items };
      closeRestockModal();
      document.getElementById("restock-confirm-modal")?.classList.remove("hidden");
    });

    // Customer profile save
    document.getElementById("profile-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const res = await apiFetch("/api/auth/register", {
          method: "POST",
          body: JSON.stringify({
            full_name: document.getElementById("prof-name").value.trim(),
            phone: document.getElementById("prof-phone").value.trim(),
          }),
        });
        state.user = res;
        if (res.session_token) {
          state.sessionToken = res.session_token;
          localStorage.setItem("sohiqchiurgut_session", res.session_token);
        }
        loadProfile();
        showToast("Profil saqlandi!");
      } catch (err) {
        showToast(err.message);
      }
    });

    // Admin card settings save
    document.getElementById("admin-card-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const res = await apiFetch("/api/admin/settings", {
          method: "PUT",
          body: JSON.stringify({
            card_number: document.getElementById("adm-card-number").value.trim(),
            card_holder: document.getElementById("adm-card-holder").value.trim() || "Sohiqchiurgut",
          }),
        });
        state.paymentInfo = Object.assign({}, state.paymentInfo, { card_number: res.card_number, card_holder: res.card_holder });
        showToast("Karta ma’lumotlari yangilandi!");
      } catch (err) {
        showToast(err.message);
      }
    });

    // Admin Instagram / Telegram / social note settings save
    document.getElementById("admin-social-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const res = await apiFetch("/api/admin/settings", {
          method: "PUT",
          body: JSON.stringify({
            instagram_url: document.getElementById("adm-instagram-url").value.trim(),
            telegram_url: document.getElementById("adm-telegram-url").value.trim(),
            social_note: document.getElementById("adm-social-note").value.trim(),
          }),
        });
        state.paymentInfo = Object.assign({}, state.paymentInfo, {
          instagram_url: res.instagram_url,
          telegram_url: res.telegram_url,
          social_note: res.social_note,
        });
        renderCustomerSocial();
        showToast("🌐 Instagram va Telegram ma’lumotlari saqlandi!");
      } catch (err) {
        showToast(err.message);
      }
    });

    // Admin manual channel connect & disconnect
    document.getElementById("admin-channel-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const input = document.getElementById("adm-channel-input");
      const val = (input?.value || "").trim();
      if (!val) return;
      try {
        const res = await apiFetch("/api/admin/channels", {
          method: "POST",
          body: JSON.stringify({ chat: val }),
        });
        input.value = "";
        showToast(`✅ Kanal ulandi: ${res.title || res.username || res.chat_id}`);
        loadAdminChannels();
      } catch (err) {
        showToast(err.message);
      }
    });

    document.getElementById("admin-channels-list")?.addEventListener("click", async (e) => {
      const delBtn = e.target.closest("[data-delete-channel]");
      if (!delBtn) return;
      try {
        await apiFetch(`/api/admin/channels/${delBtn.dataset.deleteChannel}`, { method: "DELETE" });
        showToast("Kanal uzildi.");
        loadAdminChannels();
      } catch (err) {
        showToast(err.message);
      }
    });

    // Product detail carousel & zoom lightbox
    let pdProduct = null;
    let pdImages = [];
    let pdIndex = 0;

    function renderPdSlide() {
      const imgEl = document.getElementById("pd-img");
      imgEl.classList.remove("zoomed");
      imgEl.src = pdImages[pdIndex] || PLACEHOLDER_SVG;

      const prevBtn = document.getElementById("pd-prev");
      const nextBtn = document.getElementById("pd-next");
      const dotsEl = document.getElementById("pd-dots");
      if (pdImages.length > 1) {
        prevBtn.classList.remove("hidden");
        nextBtn.classList.remove("hidden");
        dotsEl.classList.remove("hidden");
        dotsEl.innerHTML = pdImages
          .map(
            (_, i) =>
              `<button type="button" class="carousel-dot ${i === pdIndex ? "active" : ""}" data-pd-dot="${i}" aria-label="${i + 1}"></button>`
          )
          .join("");
      } else {
        prevBtn.classList.add("hidden");
        nextBtn.classList.add("hidden");
        dotsEl.classList.add("hidden");
      }
    }

    function openProductModal(productId, isAdminView = false) {
      const sourceList = isAdminView ? state.adminProducts : state.products;
      const p = sourceList.find((x) => x.id === productId);
      if (!p) return;
      pdProduct = p;
      pdImages = (p.images && p.images.length) ? p.images : (p.image_url ? [p.image_url] : [PLACEHOLDER_SVG]);
      pdIndex = 0;

      document.getElementById("pd-title").textContent = p.name;
      document.getElementById("pd-desc").textContent = p.description || "";
      renderPdSlide();

      const addBtn = document.getElementById("pd-add-btn");
      if (addBtn) {
        if (isAdminView) addBtn.classList.add("hidden");
        else addBtn.classList.remove("hidden");
      }

      let pdIsAdminView = false;

      const renderPdVariants = () => {
        const variants = (pdProduct.variants || []).filter((v) => v.is_available);
        const colorsWrap = document.getElementById("pd-colors-wrap");
        const colorsEl = document.getElementById("pd-colors");
        const sizesLabel = document.getElementById("pd-sizes-label");
        const sizesEl = document.getElementById("pd-sizes");

        const hasAnyColor = variants.some((v) => (v.color || "").trim());
        const colors = [];
        if (hasAnyColor) {
          const seen = new Set();
          variants.forEach((v) => {
            const c = (v.color || "").trim() || "Boshqa";
            if (!seen.has(c)) {
              seen.add(c);
              colors.push(c);
            }
          });
        }

        let visibleVariants = variants;
        let activeVar = variants.find((v) => v.id === state.selectedVariantByProduct[pdProduct.id]) || variants[0];

        if (colors.length > 0) {
          const savedColor = state.selectedColorByProduct[pdProduct.id];
          const fallbackColor = (activeVar && (activeVar.color || "").trim()) || "Boshqa";
          const activeColor = colors.includes(savedColor) ? savedColor : (colors.includes(fallbackColor) ? fallbackColor : colors[0]);
          state.selectedColorByProduct[pdProduct.id] = activeColor;
          visibleVariants = variants.filter((v) => ((v.color || "").trim() || "Boshqa") === activeColor);
          if (!visibleVariants.some((v) => activeVar && v.id === activeVar.id)) {
            activeVar = visibleVariants.find((v) => v.stock === null || v.stock === undefined || Number(v.stock) > 0) || visibleVariants[0];
          }
          if (colorsWrap) colorsWrap.classList.remove("hidden");
          if (sizesLabel) sizesLabel.classList.remove("hidden");
          if (colorsEl) {
            colorsEl.innerHTML = colors
              .map((c) => {
                const cVars = variants.filter((v) => ((v.color || "").trim() || "Boshqa") === c);
                const cOut = cVars.every((v) => v.stock !== null && v.stock !== undefined && Number(v.stock) <= 0);
                const dot = c !== "Boshqa" ? renderColorDot(c) : "";
                return `<button type="button" class="color-pill ${c === activeColor ? "active" : ""} ${cOut ? "out-of-stock" : ""}" data-pd-color="${escapeHtml(c)}">${dot}<span>${escapeHtml(formatColorName(c))}</span></button>`;
              })
              .join("");
          }
        } else {
          if (colorsWrap) colorsWrap.classList.add("hidden");
          if (sizesLabel) sizesLabel.classList.add("hidden");
        }

        if (activeVar) {
          state.selectedVariantByProduct[pdProduct.id] = activeVar.id;
          document.getElementById("pd-price").textContent = formatUZS(activeVar.price);
          const pdStock = document.getElementById("pd-stock");
          if (pdStock) pdStock.innerHTML = formatStockHtml(activeVar.stock);
          if (addBtn && !pdIsAdminView) {
            const out = activeVar.stock !== null && activeVar.stock !== undefined && Number(activeVar.stock) <= 0;
            addBtn.disabled = out;
            addBtn.textContent = out ? "Tugagan" : "Savatchaga qo‘shish";
          }
        }

        sizesEl.innerHTML = visibleVariants
          .map((v) => {
            const vOut = v.stock !== null && v.stock !== undefined && Number(v.stock) <= 0;
            return `<button type="button" class="size-pill ${activeVar && v.id === activeVar.id ? "active" : ""} ${vOut ? "out-of-stock" : ""}" data-pd-var="${v.id}"><span>${escapeHtml(v.size)}</span></button>`;
          })
          .join("");
      };

      pdIsAdminView = isAdminView;
      window._renderPdVariants = renderPdVariants;
      renderPdVariants();

      document.getElementById("product-detail-modal").classList.remove("hidden");
    }

    document.getElementById("catalog-grid").addEventListener("click", (e) => {
      const openEl = e.target.closest("[data-open-prod]");
      if (openEl) {
        openProductModal(Number(openEl.dataset.openProd), false);
      }
    });

    document.getElementById("admin-products-list").addEventListener("click", (e) => {
      const openEl = e.target.closest("[data-open-admin-prod]");
      if (openEl) {
        openProductModal(Number(openEl.dataset.openAdminProd), true);
      }
    });

    document.getElementById("close-pd-btn").addEventListener("click", () => {
      document.getElementById("product-detail-modal").classList.add("hidden");
    });

    document.getElementById("pd-img").addEventListener("click", (e) => {
      e.target.classList.toggle("zoomed");
    });

    document.getElementById("pd-prev").addEventListener("click", () => {
      if (!pdImages.length) return;
      pdIndex = (pdIndex - 1 + pdImages.length) % pdImages.length;
      renderPdSlide();
    });

    document.getElementById("pd-next").addEventListener("click", () => {
      if (!pdImages.length) return;
      pdIndex = (pdIndex + 1) % pdImages.length;
      renderPdSlide();
    });

    document.getElementById("pd-dots").addEventListener("click", (e) => {
      const dot = e.target.closest("[data-pd-dot]");
      if (!dot) return;
      pdIndex = Number(dot.dataset.pdDot);
      renderPdSlide();
    });

    // Touch swipe support on carousel
    let touchStartX = 0;
    document.getElementById("pd-carousel").addEventListener("touchstart", (e) => {
      touchStartX = e.changedTouches[0].screenX;
    }, { passive: true });
    document.getElementById("pd-carousel").addEventListener("touchend", (e) => {
      if (pdImages.length <= 1) return;
      const diff = e.changedTouches[0].screenX - touchStartX;
      if (Math.abs(diff) > 40) {
        pdIndex = diff < 0
          ? (pdIndex + 1) % pdImages.length
          : (pdIndex - 1 + pdImages.length) % pdImages.length;
        renderPdSlide();
      }
    }, { passive: true });

    document.getElementById("pd-colors")?.addEventListener("click", (e) => {
      const pill = e.target.closest("[data-pd-color]");
      if (!pill || !pdProduct) return;
      const colorVal = pill.dataset.pdColor;
      state.selectedColorByProduct[pdProduct.id] = colorVal;
      const variants = (pdProduct.variants || []).filter((v) => v.is_available);
      const colorVars = variants.filter((v) => ((v.color || "").trim() || "Boshqa") === colorVal);
      const nextVar = colorVars.find((v) => v.stock === null || v.stock === undefined || Number(v.stock) > 0) || colorVars[0];
      if (nextVar) state.selectedVariantByProduct[pdProduct.id] = nextVar.id;
      if (typeof window._renderPdVariants === "function") window._renderPdVariants();
    });

    document.getElementById("pd-sizes").addEventListener("click", (e) => {
      const pill = e.target.closest("[data-pd-var]");
      if (!pill || !pdProduct) return;
      const varId = Number(pill.dataset.pdVar);
      state.selectedVariantByProduct[pdProduct.id] = varId;
      const variant = (pdProduct.variants || []).find((v) => v.id === varId);
      if (variant) {
        document.getElementById("pd-price").textContent = formatUZS(variant.price);
        const pdStock = document.getElementById("pd-stock");
        if (pdStock) pdStock.innerHTML = formatStockHtml(variant.stock);
        const addBtn = document.getElementById("pd-add-btn");
        if (addBtn && !addBtn.classList.contains("hidden")) {
          const out = variant.stock !== null && variant.stock !== undefined && Number(variant.stock) <= 0;
          addBtn.disabled = out;
          addBtn.textContent = out ? "Tugagan" : "Savatchaga qo‘shish";
        }
      }
      document.querySelectorAll("#pd-sizes .size-pill").forEach((x) => x.classList.remove("active"));
      pill.classList.add("active");
    });

    document.getElementById("pd-add-btn").addEventListener("click", () => {
      if (!pdProduct) return;
      addToCart(pdProduct.id);
      document.getElementById("product-detail-modal").classList.add("hidden");
    });

    // Favorites heart toggle (per-user via backend DB)
    document.getElementById("catalog-grid").addEventListener("click", async (e) => {
      const favBtn = e.target.closest("[data-fav-prod]");
      if (!favBtn) return;
      e.stopPropagation();
      if (!state.initData && !state.sessionToken) {
        showToast("Sevimlilarga qo‘shish uchun avval ro‘yxatdan o‘ting.");
        document.getElementById("register-modal").classList.remove("hidden");
        return;
      }
      const pid = Number(favBtn.dataset.favProd);
      try {
        const res = await apiFetch(`/api/favorites/${pid}/toggle`, { method: "POST" });
        state.favIds = Array.isArray(res.favorites) ? res.favorites : state.favIds;
        showToast(res.is_favorite ? "❤️ Sevimlilarga qo‘shildi!" : "Sevimlilardan olib tashlandi");
        renderCatalog();
      } catch (err) {
        showToast(err.message);
      }
    });

    // Clear cart button
    document.getElementById("clear-cart-btn")?.addEventListener("click", () => {
      if (!state.cart.length) return;
      state.cart = [];
      saveCart();
      renderCart();
      showToast("Savatcha tozalandi");
    });

    // Admin live search
    document.getElementById("admin-order-search")?.addEventListener("input", renderAdminOrders);
    document.getElementById("admin-customer-search")?.addEventListener("input", renderAdminCustomers);

    // Product share button
    document.getElementById("pd-share-btn")?.addEventListener("click", async () => {
      if (!pdProduct) return;
      const variantsText = (pdProduct.variants || [])
        .map((v) => `• ${v.size}: ${formatUZS(v.price)}`)
        .join("\n");
      const shareText = `🧺 ${pdProduct.name} — Sochiqchi Urgut\n${variantsText}\n\nBuyurtma: https://t.me/Sochiqchiurgutbot`;
      if (navigator.share) {
        try {
          await navigator.share({ title: pdProduct.name, text: shareText });
          return;
        } catch {
          // fallback to clipboard
        }
      }
      if (navigator.clipboard) {
        await navigator.clipboard.writeText(shareText);
        showToast("Mahsulot ma’lumotlari nusxalandi!");
      } else {
        showToast("Ulashish nusxalandi");
      }
    });

    // Customer logout
    document.getElementById("customer-logout-btn")?.addEventListener("click", () => {
      state.sessionToken = "";
      state.adminToken = "";
      state.user = null;
      state.cart = [];
      state.favIds = [];
      localStorage.removeItem("sohiqchiurgut_session");
      localStorage.removeItem("sohiqchiurgut_admin_token");
      localStorage.removeItem("sohiqchiurgut_cart");
      updateCartBadge();
      showToast("Akkauntdan chiqildi");
      switchTab("catalog");
      renderCatalog();
      document.getElementById("register-modal").classList.remove("hidden");
    });

    // Admin logout (switches back to customer view cleanly)
    document.getElementById("admin-logout-btn")?.addEventListener("click", () => {
      state.adminToken = "";
      localStorage.removeItem("sohiqchiurgut_admin_token");
      document.getElementById("admin-nav").classList.add("hidden");
      document.getElementById("customer-nav").classList.remove("hidden");
      document.getElementById("admin-mode-pill").classList.add("hidden");
      document.getElementById("header-subtitle").textContent = "Sifatli o‘zbek paxta sochiqlari";
      showToast("Admin paneldan chiqildi");
      switchTab("catalog");
      loadFilters();
      loadCatalog();
    });
    // Sales history modal (opened by clicking Bugungi tushum)
    document.getElementById("admin-stats-grid")?.addEventListener("click", async (e) => {
      if (!e.target.closest("#open-sales-history-btn")) return;
      const modal = document.getElementById("sales-history-modal");
      const list = document.getElementById("sales-history-list");
      const empty = document.getElementById("sales-history-empty");
      modal.classList.remove("hidden");
      list.innerHTML = `<div class="cart-item-meta" style="text-align:center;padding:16px;">Yuklanmoqda...</div>`;
      empty.classList.add("hidden");
      try {
        const days = await apiFetch("/api/admin/sales-history");
        if (!days.length) {
          list.innerHTML = "";
          empty.classList.remove("hidden");
          return;
        }
        empty.classList.add("hidden");
        list.innerHTML = days
          .map(
            (d) => `
            <div class="card">
              <div class="order-card-top">
                <strong style="font-size:14px;">📅 ${escapeHtml(d.date)}</strong>
                <span class="status-badge status-completed">${d.orders_count} ta</span>
              </div>
              <div style="font-size:17px;font-weight:800;color:#34d399;margin:2px 0 4px;">
                ${formatUZS(d.total_revenue)}
              </div>
              <div class="cart-item-meta" style="margin-bottom:6px;">
                💳 Karta: <strong>${formatUZS(d.card_revenue)}</strong> · 💵 Naqd: <strong>${formatUZS(d.cash_revenue)}</strong>
              </div>
              <div style="border-top:1px solid var(--border);padding-top:6px;display:flex;flex-direction:column;gap:4px;">
                ${(d.orders || [])
                  .map(
                    (o) => `
                    <div style="display:flex;justify-content:space-between;font-size:12px;">
                      <span>#${o.id} · ${escapeHtml(o.customer_name)} (${escapeHtml(o.time)})${o.handled_by_name ? ` · 👮 ${escapeHtml(o.handled_by_name)}` : ""}</span>
                      <strong>${formatUZS(o.total_amount)}</strong>
                    </div>`
                  )
                  .join("")}
              </div>
            </div>
          `
          )
          .join("");
      } catch (err) {
        list.innerHTML = `<div class="alert alert-warning">${escapeHtml(err.message)}</div>`;
      }
    });

    document.getElementById("close-sh-btn")?.addEventListener("click", () => {
      document.getElementById("sales-history-modal").classList.add("hidden");
    });

    // Structured PDF Report Downloader
    async function downloadPdf(endpoint, filename, btn) {
      if (btn) btn.disabled = true;
      try {
        const headers = {};
        if (state.initData) headers["X-Telegram-Init-Data"] = state.initData;
        if (state.adminToken) headers["X-Admin-Token"] = state.adminToken;
        if (state.sessionToken) headers["X-Session-Token"] = state.sessionToken;
        const resp = await fetch(endpoint, { headers });
        if (!resp.ok) throw new Error("PDF hisobotni yuklab bo‘lmadi.");
        const blob = await resp.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
        showToast("📄 PDF hisobot yuklab olindi!");
      } catch (err) {
        showToast(err.message);
      } finally {
        if (btn) btn.disabled = false;
      }
    }

    document.getElementById("export-sales-btn")?.addEventListener("click", (e) => {
      downloadPdf("/api/admin/reports/full-pdf", "sochiqchi_toliq_hisobot.pdf", e.currentTarget);
    });
    document.getElementById("export-orders-pdf-btn")?.addEventListener("click", (e) => {
      downloadPdf("/api/admin/reports/orders-pdf", "sochiqchi_buyurtmalar.pdf", e.currentTarget);
    });
    document.getElementById("export-daily-pdf-btn")?.addEventListener("click", (e) => {
      downloadPdf("/api/admin/reports/daily-pdf", "sochiqchi_kunlik_hisobot.pdf", e.currentTarget);
    });
    document.getElementById("export-full-pdf-btn")?.addEventListener("click", (e) => {
      downloadPdf("/api/admin/reports/full-pdf", "sochiqchi_toliq_malumotlar.pdf", e.currentTarget);
    });

    // Inline Receipt Preview Modal (native HTML — works cleanly on iPhone, Android & Desktop!)
    let currentReceiptMeta = null;
    async function openReceiptPreview(orderId, isAdminView = true) {
      const modal = document.getElementById("receipt-preview-modal");
      const body = document.getElementById("rp-native-body");
      const titleEl = document.getElementById("rp-title");
      if (!modal || !body) return;
      if (titleEl) titleEl.textContent = `🧾 Buyurtma cheki #${orderId}`;
      body.innerHTML = `<div style="text-align:center;padding:24px;color:#475569;">Yuklanmoqda...</div>`;
      modal.classList.remove("hidden");
      try {
        const endpoint = isAdminView
          ? `/api/admin/orders/${orderId}/receipt-link`
          : `/api/orders/${orderId}/receipt-link`;
        const res = await apiFetch(endpoint);
        currentReceiptMeta = res;
        const r = res.receipt || {};
        const payMap = { naqd: "💵 Naqd (yetkazib berishda)", karta: "💳 Karta", demo_card: "💳 Karta" };
        const payTxt = payMap[(r.payment_method || "").toLowerCase()] || r.payment_method || "-";
        const rowsHtml = (r.items || [])
          .map(
            (it) => `
            <tr>
              <td style="padding:6px 4px;border-bottom:1px solid #e2e8f0;">
                <strong>${escapeHtml(it.product_name)}</strong><br/>
                <span style="color:#64748b;font-size:11px;">${escapeHtml(it.size)}</span>
              </td>
              <td style="padding:6px 4px;text-align:center;border-bottom:1px solid #e2e8f0;">${it.quantity}</td>
              <td style="padding:6px 4px;text-align:right;border-bottom:1px solid #e2e8f0;">${formatUZS(it.unit_price)}</td>
              <td style="padding:6px 4px;text-align:right;border-bottom:1px solid #e2e8f0;font-weight:700;">${formatUZS(it.subtotal)}</td>
            </tr>`
          )
          .join("");
        const mapBtn =
          r.latitude != null && r.longitude != null
            ? `<div style="margin-top:8px;text-align:center;">
                 <a href="https://maps.google.com/?q=${encodeURIComponent(r.latitude)},${encodeURIComponent(r.longitude)}"
                    target="_blank" rel="noopener" style="color:#0f766e;font-weight:700;font-size:12px;">
                   🗺 Xaritada lokatsiyani ochish
                 </a>
               </div>`
            : "";

        body.innerHTML = `
          <div style="text-align:center;border-bottom:2px dashed #cbd5e1;padding-bottom:10px;margin-bottom:10px;">
            <div style="font-size:20px;font-weight:800;color:#0f766e;">Sochiqchi Urgut</div>
            <div style="font-size:11px;color:#475569;font-weight:600;">BUYURTMA CHEKI #${r.id} · ${escapeHtml(r.created_at || "")}</div>
          </div>
          <div style="font-size:12px;line-height:1.5;background:#f8fafc;border:1px solid #e2e8f0;border-radius:10px;padding:8px 10px;margin-bottom:10px;">
            <div><strong>Mijoz:</strong> ${escapeHtml(r.customer_name || "-")}</div>
            <div><strong>Telefon:</strong> ${escapeHtml(r.customer_phone || "-")}</div>
            <div><strong>Manzil:</strong> ${escapeHtml(r.delivery_address || "-")}</div>
            <div><strong>To‘lov:</strong> ${escapeHtml(payTxt)}</div>
            ${r.note ? `<div><strong>Izoh:</strong> ${escapeHtml(r.note)}</div>` : ""}
            ${r.admin_note ? `<div><strong>Admin/kuryer:</strong> ${escapeHtml(r.admin_note)}</div>` : ""}
          </div>
          <table style="width:100%;border-collapse:collapse;font-size:11px;margin-bottom:10px;">
            <thead>
              <tr style="background:#0f766e;color:#fff;">
                <th style="padding:6px 4px;text-align:left;">Mahsulot</th>
                <th style="padding:6px 4px;text-align:center;">Soni</th>
                <th style="padding:6px 4px;text-align:right;">Narxi</th>
                <th style="padding:6px 4px;text-align:right;">Jami</th>
              </tr>
            </thead>
            <tbody>${rowsHtml}</tbody>
          </table>
          <div style="display:flex;justify-content:space-between;align-items:center;background:#e6f4f2;border:1.5px solid #0f766e;border-radius:10px;padding:8px 10px;font-size:15px;font-weight:800;color:#0f766e;margin-bottom:10px;">
            <span>JAMI:</span>
            <span>${formatUZS(r.total_amount)}</span>
          </div>
          <div style="display:flex;align-items:center;gap:10px;border:1px solid #cbd5e1;border-radius:10px;padding:8px;">
            <img src="${escapeHtml(res.qr_svg_url)}" alt="QR kod" style="width:92px;height:92px;flex-shrink:0;" />
            <div style="font-size:11px;color:#475569;line-height:1.4;">
              <strong>QR kod</strong><br/>
              Skaner qilganda aynan shu chek va lokatsiya ochiladi.<br/>
              <em>Xaridingiz uchun rahmat!</em>
            </div>
          </div>
          ${mapBtn}
        `;
      } catch (err) {
        modal.classList.add("hidden");
        showToast(err.message || "Chekni ochib bo‘lmadi.");
      }
    }

    document.getElementById("close-rp-btn")?.addEventListener("click", () => {
      document.getElementById("receipt-preview-modal")?.classList.add("hidden");
    });
    document.getElementById("rp-download-pdf-btn")?.addEventListener("click", (e) => {
      if (!currentReceiptMeta) return;
      const fullPdf = currentReceiptMeta.full_pdf_url || (window.location.origin + currentReceiptMeta.pdf_url);
      if (tg && typeof tg.openLink === "function") {
        tg.openLink(fullPdf);
        return;
      }
      downloadPdf(
        currentReceiptMeta.pdf_url,
        `Sochiqchi_chek_${currentReceiptMeta.order_id}.pdf`,
        e.currentTarget
      );
    });
    document.getElementById("rp-open-tab-btn")?.addEventListener("click", () => {
      if (!currentReceiptMeta) return;
      const fullUrl = currentReceiptMeta.full_url || (window.location.origin + currentReceiptMeta.url);
      if (tg && typeof tg.openLink === "function") {
        tg.openLink(fullUrl);
      } else {
        window.open(fullUrl, "_blank", "noopener");
      }
    });

    document.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-view-receipt]");
      if (!btn) return;
      const oid = Number(btn.dataset.viewReceipt);
      if (!oid) return;
      const isAdm = btn.dataset.receiptAdmin === "1";
      openReceiptPreview(oid, isAdm);
    });

    // Fullscreen image zoom lightbox (order thumbnails)
    const imgZoomModal = document.getElementById("img-zoom-modal");
    const imgZoomEl = document.getElementById("img-zoom-el");
    const closeImgZoom = () => imgZoomModal?.classList.add("hidden");
    document.getElementById("close-img-zoom-btn")?.addEventListener("click", closeImgZoom);
    imgZoomModal?.addEventListener("click", (e) => {
      if (e.target === imgZoomModal) closeImgZoom();
    });
    document.addEventListener("click", (e) => {
      const img = e.target.closest("[data-zoom-img]");
      if (!img || !imgZoomModal || !imgZoomEl) return;
      imgZoomEl.src = img.dataset.zoomImg || img.src;
      imgZoomModal.classList.remove("hidden");
    });

    // Broadcast message to ALL customers modal
    const closeBcModal = () => document.getElementById("broadcast-modal")?.classList.add("hidden");
    document.getElementById("open-broadcast-btn")?.addEventListener("click", () => {
      document.getElementById("bc-text").value = "";
      document.getElementById("broadcast-modal")?.classList.remove("hidden");
    });
    document.getElementById("close-bc-btn")?.addEventListener("click", closeBcModal);
    document.getElementById("cancel-bc-btn")?.addEventListener("click", closeBcModal);
    document.getElementById("broadcast-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const msg = (document.getElementById("bc-text")?.value || "").trim();
      if (!msg) return;
      const btn = document.getElementById("bc-submit-btn");
      if (btn) {
        btn.disabled = true;
        btn.textContent = "Yuborilmoqda...";
      }
      try {
        const res = await apiFetch("/api/admin/customers/broadcast-message", {
          method: "POST",
          body: JSON.stringify({ message: msg }),
        });
        closeBcModal();
        const info = `📢 Xabar ${res.sent || 0} ta foydalanuvchiga yuborildi!${res.failed ? ` (${res.failed} ta yetib bormadi)` : ""}`;
        showToast(info);
        if (tg && typeof tg.showAlert === "function") tg.showAlert(info);
      } catch (err) {
        showToast(err.message);
      } finally {
        if (btn) {
          btn.disabled = false;
          btn.textContent = "Hammaga yuborish";
        }
      }
    });

    // Customer catalog sort dropdown
    document.getElementById("sort-select")?.addEventListener("change", (e) => {
      state.selectedSort = e.target.value || "newest";
      loadCatalog();
    });

    // Customer stock-alert (Kelganda xabar ber) toggle
    document.getElementById("catalog-grid")?.addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-notify-prod]");
      if (!btn) return;
      if (!state.initData && !state.sessionToken) {
        showToast("Xabar olish uchun avval ro‘yxatdan o‘ting.");
        document.getElementById("register-modal").classList.remove("hidden");
        return;
      }
      const pid = Number(btn.dataset.notifyProd);
      btn.disabled = true;
      try {
        const res = await apiFetch(`/api/products/${pid}/notify-stock`, { method: "POST" });
        state.stockAlertIds = Array.isArray(res.alerts) ? res.alerts : [];
        showToast(res.subscribed ? "🔔 Mahsulot kelganda sizga xabar beramiz!" : "🔕 Xabar bekor qilindi.");
        renderCatalog();
      } catch (err) {
        showToast(err.message);
      } finally {
        btn.disabled = false;
      }
    });

    // Customer one-tap reorder
    document.getElementById("my-orders-list")?.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-reorder-id]");
      if (!btn) return;
      const oid = Number(btn.dataset.reorderId);
      const order = (state.myOrdersCache || []).find((o) => o.id === oid);
      if (!order || !order.items || !order.items.length) return;
      let added = 0;
      order.items.forEach((it) => {
        if (!it.product_id || !it.variant_id) return;
        const existing = state.cart.find((c) => c.product_id === it.product_id && c.variant_id === it.variant_id);
        if (existing) {
          existing.quantity += Number(it.quantity || 1);
        } else {
          state.cart.push({
            product_id: it.product_id,
            variant_id: it.variant_id,
            product_name: it.product_name,
            size: it.size,
            price: it.unit_price,
            quantity: Number(it.quantity || 1),
          });
        }
        added += 1;
      });
      if (!added) {
        showToast("Qayta qo‘shish uchun mahsulot topilmadi.");
        return;
      }
      saveCart();
      showToast("🔄 Buyurtma savatchaga qo‘shildi!");
      switchTab("cart");
    });

    // Admin products search & category filter
    document.getElementById("admin-prod-search")?.addEventListener("input", (e) => {
      state.adminProdSearch = e.target.value;
      renderAdminProducts();
    });
    document.getElementById("admin-prod-cat-filter")?.addEventListener("change", (e) => {
      state.adminProdCategory = e.target.value || "all";
      renderAdminProducts();
    });

    // Admin order note modal
    const closeOrderNoteModal = () => document.getElementById("order-note-modal")?.classList.add("hidden");
    document.getElementById("close-on-btn")?.addEventListener("click", closeOrderNoteModal);
    document.getElementById("cancel-on-btn")?.addEventListener("click", closeOrderNoteModal);
    document.getElementById("admin-orders-list")?.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-note-order]");
      if (!btn) return;
      const oid = Number(btn.dataset.noteOrder);
      const ord = (state.adminOrdersCache || []).find((o) => o.id === oid);
      document.getElementById("on-order-id").value = String(oid);
      document.getElementById("on-note-text").value = (ord && ord.admin_note) || "";
      document.getElementById("order-note-modal").classList.remove("hidden");
    });
    document.getElementById("order-note-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const oid = Number(document.getElementById("on-order-id").value);
      const note = document.getElementById("on-note-text").value.trim();
      const notify = !!document.getElementById("on-notify-customer")?.checked;
      const btn = document.getElementById("on-submit-btn");
      if (btn) btn.disabled = true;
      try {
        await apiFetch(`/api/admin/orders/${oid}/note`, {
          method: "PATCH",
          body: JSON.stringify({ admin_note: note, notify_customer: notify }),
        });
        closeOrderNoteModal();
        showToast("📝 Buyurtma izohi saqlandi!");
        loadAdminOrders();
      } catch (err) {
        showToast(err.message);
      } finally {
        if (btn) btn.disabled = false;
      }
    });

    // Admin direct message to customer modal
    const closeCmModal = () => document.getElementById("customer-msg-modal")?.classList.add("hidden");
    document.getElementById("close-cm-btn")?.addEventListener("click", closeCmModal);
    document.getElementById("cancel-cm-btn")?.addEventListener("click", closeCmModal);
    document.getElementById("admin-customers-list")?.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-msg-user]");
      if (!btn) return;
      document.getElementById("cm-user-id").value = String(btn.dataset.msgUser);
      document.getElementById("cm-customer-name").textContent = `Qabul qiluvchi: ${btn.dataset.msgName || "Mijoz"}`;
      document.getElementById("cm-text").value = "";
      document.getElementById("customer-msg-modal").classList.remove("hidden");
    });
    document.getElementById("customer-msg-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const uid = Number(document.getElementById("cm-user-id").value);
      const msg = document.getElementById("cm-text").value.trim();
      if (!msg) return;
      const btn = document.getElementById("cm-submit-btn");
      if (btn) {
        btn.disabled = true;
        btn.textContent = "Yuborilmoqda...";
      }
      try {
        await apiFetch(`/api/admin/customers/${uid}/message`, {
          method: "POST",
          body: JSON.stringify({ message: msg }),
        });
        closeCmModal();
        showToast("✉️ Xabar mijozga yuborildi!");
      } catch (err) {
        showToast(err.message);
      } finally {
        if (btn) {
          btn.disabled = false;
          btn.textContent = "Yuborish";
        }
      }
    });
    // Admin orders Faol / Tugallanganlar tabs
    document.querySelectorAll("[data-adm-order-tab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.adminOrdersTab = btn.dataset.admOrderTab || "active";
        renderAdminOrders();
      });
    });

    // Admin order edit modal (mandatory reason)
    const closeOrderEditModal = () => {
      document.getElementById("order-edit-modal")?.classList.add("hidden");
    };
    document.getElementById("close-oe-btn")?.addEventListener("click", closeOrderEditModal);
    document.getElementById("cancel-oe-btn")?.addEventListener("click", closeOrderEditModal);
    document.getElementById("admin-orders-list")?.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-edit-order]");
      if (!btn) return;
      const oid = Number(btn.dataset.editOrder);
      const ord = (state.adminOrdersCache || []).find((o) => o.id === oid);
      if (!ord) return;
      document.getElementById("oe-order-id").value = String(ord.id);
      document.getElementById("oe-name").value = ord.customer_name || "";
      document.getElementById("oe-phone").value = ord.customer_phone || "";
      document.getElementById("oe-address").value = ord.delivery_address || "";
      document.getElementById("oe-payment").value = (ord.payment_method || "naqd").toLowerCase() === "karta" ? "karta" : "naqd";
      document.getElementById("oe-reason").value = "";
      const errEl = document.getElementById("oe-error");
      if (errEl) {
        errEl.textContent = "";
        errEl.classList.add("hidden");
      }
      const itemsBox = document.getElementById("oe-items-list");
      itemsBox.innerHTML = (ord.items || [])
        .map(
          (it) => `
          <div class="restock-row" data-oe-item-id="${it.id}">
            <div>
              <strong style="font-size:12px;">${escapeHtml(it.product_name)} (${escapeHtml(it.size)})</strong>
              <div class="cart-item-meta">${formatUZS(it.unit_price)}</div>
            </div>
            <input type="number" class="oe-item-qty" min="0" max="500" value="${it.quantity}" />
          </div>`
        )
        .join("");
      document.getElementById("order-edit-modal").classList.remove("hidden");
    });

    document.getElementById("order-edit-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const errEl = document.getElementById("oe-error");
      const showOeErr = (msg) => {
        if (errEl) {
          errEl.textContent = msg;
          errEl.classList.remove("hidden");
        }
        showToast(msg);
      };
      if (errEl) {
        errEl.textContent = "";
        errEl.classList.add("hidden");
      }

      const oid = Number(document.getElementById("oe-order-id").value);
      const reason = (document.getElementById("oe-reason").value || "").trim();
      if (reason.length < 3) {
        showOeErr("Tahrirlash sababi (izoh) kiritilishi majburiy (kamida 3 belgi).");
        return;
      }

      const items = Array.from(document.querySelectorAll("#oe-items-list .restock-row")).map((row) => ({
        item_id: Number(row.dataset.oeItemId),
        quantity: Number(row.querySelector(".oe-item-qty")?.value || 0),
      }));

      const btn = document.getElementById("oe-submit-btn");
      if (btn) {
        btn.disabled = true;
        btn.textContent = "Saqlanmoqda...";
      }
      try {
        await apiFetch(`/api/admin/orders/${oid}/edit`, {
          method: "PATCH",
          body: JSON.stringify({
            reason,
            customer_name: document.getElementById("oe-name").value.trim(),
            customer_phone: document.getElementById("oe-phone").value.trim(),
            delivery_address: document.getElementById("oe-address").value.trim(),
            payment_method: document.getElementById("oe-payment").value,
            items,
          }),
        });
        closeOrderEditModal();
        const msg = `✅ Buyurtma #${oid} tahrirlandi va mijozga xabar yuborildi!`;
        showToast(msg);
        if (tg && typeof tg.showAlert === "function") tg.showAlert(msg);
        await loadAdminOrders();
      } catch (err) {
        showOeErr(err.message || "Tahrirlashda xatolik yuz berdi.");
      } finally {
        if (btn) {
          btn.disabled = false;
          btn.textContent = "Saqlash";
        }
      }
    });
    // Admin Reminders (Eslatmalar) navigation & actions
    document.getElementById("open-reminders-btn")?.addEventListener("click", () => switchTab("adm-reminders"));
    document.getElementById("back-from-reminders-btn")?.addEventListener("click", () => switchTab("adm-info"));
    document.getElementById("admin-refresh-reminders")?.addEventListener("click", loadAdminReminders);

    document.getElementById("reminder-templates")?.addEventListener("click", (e) => {
      const chip = e.target.closest("[data-rem-tpl]");
      if (!chip) return;
      const tpl = REMINDER_TEMPLATES[Number(chip.dataset.remTpl)];
      if (!tpl) return;
      document.getElementById("rem-title").value = tpl.title;
      document.getElementById("rem-message").value = tpl.message;
      document.getElementById("rem-target").value = tpl.target;
      document.getElementById("rem-time").value = tpl.send_time;
      document.getElementById("rem-days").value = String(tpl.repeat_days);
      showToast(`✨ Namuna to‘ldirildi: ${tpl.title}`);
    });

    document.getElementById("reminder-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = document.getElementById("rem-submit-btn");
      if (btn) {
        btn.disabled = true;
        btn.textContent = "Saqlanmoqda...";
      }
      try {
        await apiFetch("/api/admin/reminders", {
          method: "POST",
          body: JSON.stringify({
            title: document.getElementById("rem-title").value.trim(),
            message: document.getElementById("rem-message").value.trim(),
            target: document.getElementById("rem-target").value,
            send_time: document.getElementById("rem-time").value,
            repeat_days: Number(document.getElementById("rem-days").value || 1),
          }),
        });
        document.getElementById("rem-title").value = "";
        document.getElementById("rem-message").value = "";
        showToast("⏰ Eslatma saqlandi!");
        await loadAdminReminders();
      } catch (err) {
        showToast(err.message);
      } finally {
        if (btn) {
          btn.disabled = false;
          btn.textContent = "⏰ Eslatmani saqlash";
        }
      }
    });

    document.getElementById("admin-reminders-list")?.addEventListener("click", async (e) => {
      const sendBtn = e.target.closest("[data-rem-send]");
      if (sendBtn) {
        sendBtn.disabled = true;
        try {
          const res = await apiFetch(`/api/admin/reminders/${sendBtn.dataset.remSend}/send-now`, { method: "POST" });
          showToast(`✅ Eslatma ${res.sent || 0} ta foydalanuvchiga yuborildi!`);
          loadAdminReminders();
        } catch (err) {
          showToast(err.message);
        } finally {
          sendBtn.disabled = false;
        }
        return;
      }

      const togBtn = e.target.closest("[data-rem-toggle]");
      if (togBtn) {
        try {
          await apiFetch(`/api/admin/reminders/${togBtn.dataset.remToggle}/toggle`, { method: "PATCH" });
          showToast("Eslatma holati yangilandi!");
          loadAdminReminders();
        } catch (err) {
          showToast(err.message);
        }
        return;
      }

      const delBtn = e.target.closest("[data-rem-del]");
      if (delBtn) {
        try {
          await apiFetch(`/api/admin/reminders/${delBtn.dataset.remDel}`, { method: "DELETE" });
          showToast("🗑 Eslatma o‘chirildi!");
          loadAdminReminders();
        } catch (err) {
          showToast(err.message);
        }
      }
    });

    // Reset revenue only (requires secret code, keeps all orders/products/customers untouched)
    const closeRrModal = () => document.getElementById("reset-revenue-modal")?.classList.add("hidden");
    document.getElementById("open-reset-revenue-btn")?.addEventListener("click", () => {
      document.getElementById("reset-code-input").value = "";
      const errEl = document.getElementById("rr-error");
      if (errEl) {
        errEl.textContent = "";
        errEl.classList.add("hidden");
      }
      document.getElementById("reset-revenue-modal")?.classList.remove("hidden");
    });
    document.getElementById("close-rr-btn")?.addEventListener("click", closeRrModal);
    document.getElementById("cancel-rr-btn")?.addEventListener("click", closeRrModal);
    document.getElementById("reset-revenue-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const errEl = document.getElementById("rr-error");
      const btn = document.getElementById("rr-submit-btn");
      if (errEl) {
        errEl.textContent = "";
        errEl.classList.add("hidden");
      }
      if (btn) {
        btn.disabled = true;
        btn.textContent = "Tekshirilmoqda...";
      }
      try {
        await apiFetch("/api/admin/stats/reset-revenue", {
          method: "POST",
          body: JSON.stringify({ code: document.getElementById("reset-code-input").value.trim() }),
        });
        closeRrModal();
        const msg = "✅ Tushumlar (karta va naqd) 0 qilindi!";
        showToast(msg);
        if (tg && typeof tg.showAlert === "function") tg.showAlert(msg);
        await Promise.all([loadAdminStats(), loadAdminHistory()]);
      } catch (err) {
        if (errEl) {
          errEl.textContent = err.message || "Kod noto‘g‘ri!";
          errEl.classList.remove("hidden");
        }
        showToast(err.message || "Kod noto‘g‘ri!");
      } finally {
        if (btn) {
          btn.disabled = false;
          btn.textContent = "0 qilish";
        }
      }
    });
  }

  // ---------- Bootstrap ----------
  async function start() {
    updateCartBadge();
    resetProductForm();
    bindEvents();

    const [isAdmin] = await Promise.all([initAuth(), loadPaymentInfo()]);
    if (!isAdmin) {
      await Promise.all([loadFavorites(), loadStockAlerts(), loadFilters(), loadCatalog()]);
    }
  }

  start();
})();
