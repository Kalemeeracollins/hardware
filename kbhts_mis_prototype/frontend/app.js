/**
 * KBHTS Management Information System — Frontend SPA (Tier 1 Presentation Layer)
 */
const state = {
  token: localStorage.getItem("kbhts_token") || "",
  user: null,
  activeTab: "overview",
  products: [],
  customers: [],
  suppliers: [],
  sales: [],
  purchaseOrders: [],
  movements: [],
  analytics: null,
  auditLogs: [],
  cart: [],
};

const ROLE_TABS = {
  director: ["overview", "pos", "inventory", "procurement", "credit", "strategy"],
  manager: ["overview", "pos", "inventory", "procurement", "credit", "strategy"],
  sales_clerk: ["overview", "pos", "inventory", "credit"],
  storekeeper: ["overview", "inventory", "procurement"],
  contractor: ["contractor_portal"],
};

const TAB_META = {
  overview: { label: "MIS Overview", title: "MIS Executive & Operational Overview", sub: "Live operational health, tactical reorder alerts, and sales momentum" },
  pos: { label: "POS & Billing", title: "Point of Sale, Proforma Quotes & Invoicing", sub: "Enforces live yard stock availability and contractor credit limits" },
  inventory: { label: "Inventory & Yard", title: "Timber Yard, Warehouse & Dispatch Control", sub: "Real-time SKU stock levels, yard dispatches, and audit adjustments" },
  procurement: { label: "Procurement & GRN", title: "Tactical Replenishment & Purchase Orders", sub: "Auto-reorder suggestions, supplier PO approvals, and yard GRN receiving" },
  credit: { label: "Credit & Debtors", title: "Contractor Credit Control & Aging Receivables", sub: "Track credit limits, aged balances, and Cash / Mobile Money / Bank repayments" },
  strategy: { label: "Strategic Analytics", title: "Strategic Decision Support & URA Compliance", sub: "Category profit margins, 6-month trend, expansion demand & audit logs" },
  contractor_portal: { label: "Contractor Portal", title: "Contractor Account, Quotes & Credit Status", sub: "View your credit limit headroom, tax invoices, and request proforma quotes" },
};

const ugx = (v) => `UGX ${Math.round(Number(v || 0)).toLocaleString("en-UG")}`;
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function toast(msg, type = "success") {
  const el = document.getElementById("toast-banner");
  el.textContent = msg;
  el.className = `toast ${type}`;
  setTimeout(() => el.classList.add("hidden"), 4200);
}

async function api(url, opts = {}) {
  const headers = { ...(opts.headers || {}) };
  if (state.token) headers["Authorization"] = `Bearer ${state.token}`;
  if (opts.body && typeof opts.body !== "string") {
    headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(opts.body);
  }
  const resp = await fetch(url, { ...opts, headers });
  if (resp.status === 401 && !url.includes("/auth/login")) {
    signOut(false);
    throw new Error("Session expired. Please sign in again.");
  }
  const contentType = resp.headers.get("Content-Type") || "";
  if (contentType.includes("text/csv")) return resp.text();
  const data = await resp.json();
  if (!resp.ok) throw new Error(data.error || `Request failed (${resp.status})`);
  return data;
}

// ---------------------------------------------------------------------------
// Auth & Bootstrapping
// ---------------------------------------------------------------------------
document.getElementById("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  await performLogin(
    document.getElementById("login-username").value.trim(),
    document.getElementById("login-password").value
  );
});

document.querySelectorAll(".demo-btn").forEach((btn) => {
  btn.addEventListener("click", async () => {
    document.getElementById("login-username").value = btn.dataset.user;
    document.getElementById("login-password").value = btn.dataset.pass;
    await performLogin(btn.dataset.user, btn.dataset.pass);
  });
});

async function performLogin(username, password) {
  const errBox = document.getElementById("login-error");
  errBox.classList.add("hidden");
  try {
    const res = await api("/api/auth/login", { method: "POST", body: { username, password } });
    state.token = res.token;
    state.user = res.user;
    localStorage.setItem("kbhts_token", res.token);
    await enterApp();
  } catch (err) {
    errBox.textContent = err.message;
    errBox.classList.remove("hidden");
  }
}

async function signOut(callApi = true) {
  if (callApi && state.token) {
    try { await api("/api/auth/logout", { method: "POST" }); } catch (_) {}
  }
  state.token = "";
  state.user = null;
  state.cart = [];
  localStorage.removeItem("kbhts_token");
  document.getElementById("app-shell").classList.add("hidden");
  document.getElementById("login-view").classList.remove("hidden");
}

document.getElementById("logout-btn").addEventListener("click", () => signOut(true));
document.getElementById("refresh-btn").addEventListener("click", async () => {
  await loadAllData();
  renderActiveTab();
  toast("Live MIS database refreshed.");
});

async function enterApp() {
  document.getElementById("login-view").classList.add("hidden");
  document.getElementById("app-shell").classList.remove("hidden");
  document.getElementById("user-name").textContent = state.user.full_name;
  document.getElementById("user-role-badge").textContent = state.user.role.replace("_", " ");
  document.getElementById("user-dept").textContent = state.user.department;

  const allowed = ROLE_TABS[state.user.role] || ["overview"];
  if (!allowed.includes(state.activeTab)) state.activeTab = allowed[0];

  renderSidebar(allowed);
  await loadAllData();
  renderActiveTab();
}

function renderSidebar(allowed) {
  const nav = document.getElementById("sidebar-nav");
  nav.innerHTML = allowed.map((t) =>
    `<button class="nav-item ${t === state.activeTab ? "active" : ""}" data-tab="${t}">${TAB_META[t].label}</button>`
  ).join("");
  nav.querySelectorAll(".nav-item").forEach((b) => {
    b.addEventListener("click", () => {
      state.activeTab = b.dataset.tab;
      renderSidebar(allowed);
      renderActiveTab();
    });
  });
}

async function loadAllData() {
  const role = state.user.role;
  const tasks = [
    api("/api/products").then((d) => (state.products = d.products)),
    api("/api/customers").then((d) => (state.customers = d.customers)),
    api("/api/sales").then((d) => (state.sales = d.sales)),
    api("/api/analytics").then((d) => (state.analytics = d)),
  ];
  if (role !== "contractor") {
    tasks.push(api("/api/suppliers").then((d) => (state.suppliers = d.suppliers)));
    tasks.push(api("/api/purchase-orders").then((d) => (state.purchaseOrders = d.purchase_orders)));
    tasks.push(api("/api/stock-movements").then((d) => (state.movements = d.movements)));
  }
  if (role === "director" || role === "manager") {
    tasks.push(api("/api/audit-logs").then((d) => (state.auditLogs = d.logs)));
  }
  await Promise.all(tasks);
}

function renderActiveTab() {
  const meta = TAB_META[state.activeTab];
  document.getElementById("page-title").textContent = meta.title;
  document.getElementById("page-subtitle").textContent = meta.sub;
  document.getElementById("topbar-actions").innerHTML = "";
  const container = document.getElementById("view-container");

  if (state.activeTab === "overview") renderOverview(container);
  else if (state.activeTab === "pos") renderPOS(container);
  else if (state.activeTab === "inventory") renderInventory(container);
  else if (state.activeTab === "procurement") renderProcurement(container);
  else if (state.activeTab === "credit") renderCredit(container);
  else if (state.activeTab === "strategy") renderStrategy(container);
  else if (state.activeTab === "contractor_portal") renderContractorPortal(container);
}

// ---------------------------------------------------------------------------
// 1. OVERVIEW DASHBOARD
// ---------------------------------------------------------------------------
function renderOverview(el) {
  const op = state.analytics.operational;
  const reorder = state.analytics.tactical.reorder_recommendations;
  const catMix = state.analytics.strategic.category_mix;
  const recentSales = state.sales.slice(0, 7);

  el.innerHTML = `
    <div class="kpi-grid">
      <div class="kpi-card green">
        <div class="kpi-label">Cumulative Confirmed Sales</div>
        <div class="kpi-val">${ugx(op.total_revenue_ugx)}</div>
        <div class="kpi-sub">Includes 18% VAT (${ugx(op.total_vat_ugx)})</div>
      </div>
      <div class="kpi-card amber">
        <div class="kpi-label">Yard Inventory Valuation</div>
        <div class="kpi-val">${ugx(op.inventory_valuation_ugx)}</div>
        <div class="kpi-sub">${state.products.length} Active SKUs across 5 zones</div>
      </div>
      <div class="kpi-card ${op.low_stock_count > 0 ? "red" : "teal"}">
        <div class="kpi-label">Low-Stock Reorder Alerts</div>
        <div class="kpi-val">${op.low_stock_count} SKUs</div>
        <div class="kpi-sub">${op.awaiting_grn_count} Approved PO(s) awaiting GRN</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Contractor Receivables</div>
        <div class="kpi-val">${ugx(op.total_receivables_ugx)}</div>
        <div class="kpi-sub">${op.pending_dispatch_count} order(s) pending yard dispatch</div>
      </div>
    </div>

    <div class="grid-2">
      <div class="panel">
        <div class="panel-hdr">
          <h3>Category Gross Profit &amp; Margin Mix (Strategic)</h3>
          <span class="badge badge-blue">Live DB Aggregation</span>
        </div>
        ${buildCategoryBarChartSVG(catMix)}
      </div>
      <div class="panel">
        <div class="panel-hdr">
          <h3>Tactical Low-Stock Watchlist</h3>
          <span class="badge ${reorder.length ? "badge-red" : "badge-green"}">${reorder.length} Triggered</span>
        </div>
        ${reorder.length === 0 ? `<p class="muted">All inventory items are currently above reorder thresholds.</p>` : `
        <div class="table-wrap"><table>
          <thead><tr><th>SKU</th><th>Product</th><th class="num">Stock</th><th class="num">Min</th><th>Preferred Supplier</th></tr></thead>
          <tbody>${reorder.map((r) => `
            <tr>
              <td class="mono">${esc(r.sku)}</td>
              <td>${esc(r.product_name)}</td>
              <td class="num"><span class="badge badge-red">${r.stock_qty}</span></td>
              <td class="num">${r.reorder_level}</td>
              <td>${esc(r.supplier_name)}</td>
            </tr>`).join("")}
          </tbody>
        </table></div>`}
      </div>
    </div>

    <div class="panel">
      <div class="panel-hdr"><h3>Recent Transactions &amp; Proforma Quotes</h3></div>
      <div class="table-wrap"><table>
        <thead><tr><th>Doc #</th><th>Date</th><th>Customer</th><th>Type</th><th>Method</th><th>Status</th><th>Dispatch</th><th class="num">Total</th><th></th></tr></thead>
        <tbody>${recentSales.map((s) => `
          <tr>
            <td class="mono"><strong>${esc(s.invoice_number)}</strong></td>
            <td>${esc(s.sale_date.slice(0, 10))}</td>
            <td>${esc(s.customer_name)}</td>
            <td>${esc(s.sale_type)}</td>
            <td>${esc(s.payment_method)}</td>
            <td>${statusBadge(s.payment_status)}</td>
            <td>${dispatchBadge(s.dispatch_status)}</td>
            <td class="num"><strong>${ugx(s.total_ugx)}</strong></td>
            <td><button class="btn btn-outline btn-sm" onclick="openInvoiceModal(${s.sale_id})">View / Print</button></td>
          </tr>`).join("")}
        </tbody>
      </table></div>
    </div>
  `;
}

// ---------------------------------------------------------------------------
// 2. POS & BILLING
// ---------------------------------------------------------------------------
function renderPOS(el) {
  const canPay = ["sales_clerk", "manager", "director"].includes(state.user.role);
  const canOverride = ["manager", "director"].includes(state.user.role);

  el.innerHTML = `
    <div class="pos-grid">
      <div class="panel">
        <div class="panel-hdr">
          <h3>Select Hardware &amp; Timber Materials</h3>
          <input type="text" id="pos-search" placeholder="Search SKU or product..." style="max-width:240px;margin:0;" />
        </div>
        <div id="pos-sku-grid" class="sku-grid"></div>
      </div>

      <div class="panel">
        <div class="panel-hdr"><h3>Current Order / Proforma Cart</h3><button class="btn btn-outline btn-sm" id="clear-cart-btn">Clear</button></div>
        <label>Customer / Building Contractor
          <select id="pos-customer">
            ${state.customers.map((c) => `<option value="${c.customer_id}">${esc(c.customer_name)} (${esc(c.customer_type)})</option>`).join("")}
          </select>
        </label>
        <div id="pos-credit-box" class="alert info"></div>

        <div id="pos-cart-items" class="table-wrap" style="margin-bottom:12px;"></div>

        <div class="grid-2" style="margin-bottom:8px;">
          <label>Transaction Type
            <select id="pos-sale-type">
              <option value="Sale">Confirmed Tax Sale</option>
              <option value="Proforma">Proforma Quote (No Stock Deduction)</option>
            </select>
          </label>
          <label>Payment Method
            <select id="pos-method">
              <option value="Cash">Cash (Counter)</option>
              <option value="MTN MoMo">MTN MoMo</option>
              <option value="Airtel Money">Airtel Money</option>
              <option value="Bank Transfer">Bank Transfer</option>
              <option value="Credit">Contractor Credit Account</option>
            </select>
          </label>
        </div>

        <div id="pos-deposit-wrap" class="hidden">
          <label>Initial Deposit Paid Now (UGX, optional for partial credit)
            <input type="number" id="pos-deposit" min="0" value="0" />
          </label>
        </div>

        ${canOverride ? `
          <label style="display:flex;align-items:center;gap:8px;font-weight:600;">
            <input type="checkbox" id="pos-override" style="width:auto;margin:0;" />
            Manager/Director Credit Limit Override (if headroom insufficient)
          </label>` : ""}

        <div id="pos-totals" class="panel" style="background:#f8fafc;padding:12px;margin-bottom:12px;"></div>
        <button id="submit-sale-btn" class="btn btn-amber btn-full" ${canPay ? "" : "disabled"}>Complete Transaction &amp; Print Invoice</button>
      </div>
    </div>
  `;

  const renderGrid = (q = "") => {
    const term = q.trim().toLowerCase();
    const list = state.products.filter((p) => !term || p.product_name.toLowerCase().includes(term) || p.sku.toLowerCase().includes(term));
    document.getElementById("pos-sku-grid").innerHTML = list.map((p) => `
      <div class="sku-card ${p.stock_qty === 0 ? "out" : ""}" onclick="addToCart(${p.product_id})">
        <div>
          <div class="mono" style="font-size:0.74rem;color:var(--muted);">${esc(p.sku)} • ${esc(p.yard_location)}</div>
          <strong style="font-size:0.88rem;color:var(--navy);">${esc(p.product_name)}</strong>
        </div>
        <div style="margin-top:8px;display:flex;justify-content:space-between;align-items:center;">
          <strong style="color:var(--amber);font-size:0.86rem;">${ugx(p.selling_price_ugx)}</strong>
          <span class="badge ${p.stock_qty <= p.reorder_level ? "badge-red" : "badge-green"}">${p.stock_qty} ${esc(p.unit_of_measure)}</span>
        </div>
      </div>`).join("");
  };

  renderGrid();
  document.getElementById("pos-search").addEventListener("input", (e) => renderGrid(e.target.value));
  document.getElementById("pos-customer").addEventListener("change", updatePosSummary);
  document.getElementById("pos-method").addEventListener("change", () => {
    const m = document.getElementById("pos-method").value;
    document.getElementById("pos-deposit-wrap").classList.toggle("hidden", m !== "Credit");
    updatePosSummary();
  });
  document.getElementById("clear-cart-btn").addEventListener("click", () => { state.cart = []; updatePosSummary(); });
  document.getElementById("submit-sale-btn").addEventListener("click", submitPosOrder);
  updatePosSummary();
}

window.addToCart = (productId) => {
  const prod = state.products.find((p) => p.product_id === productId);
  if (!prod) return;
  const existing = state.cart.find((c) => c.product_id === productId);
  if (existing) existing.quantity += 1;
  else state.cart.push({ product_id: productId, sku: prod.sku, product_name: prod.product_name, price: prod.selling_price_ugx, stock: prod.stock_qty, quantity: 1 });
  updatePosSummary();
};

window.updateCartQty = (idx, delta) => {
  state.cart[idx].quantity += delta;
  if (state.cart[idx].quantity <= 0) state.cart.splice(idx, 1);
  updatePosSummary();
};

function updatePosSummary() {
  const custEl = document.getElementById("pos-customer");
  if (!custEl) return;
  const cust = state.customers.find((c) => c.customer_id === Number(custEl.value));
  const cBox = document.getElementById("pos-credit-box");
  if (cust.customer_type === "Walk-in") {
    cBox.className = "alert info";
    cBox.textContent = "Walk-in Cash Customer: Immediate payment required (Cash, MTN MoMo, Airtel Money, or Bank).";
  } else {
    const head = Math.max(0, cust.credit_limit_ugx - cust.current_balance_ugx);
    cBox.className = head < 2000000 ? "alert warn" : "alert info";
    cBox.innerHTML = `<strong>${esc(cust.customer_name)}</strong> (${esc(cust.location)})<br/>
      Credit Limit: ${ugx(cust.credit_limit_ugx)} | Current Balance: ${ugx(cust.current_balance_ugx)} | <strong>Headroom: ${ugx(head)}</strong>`;
  }

  const cartBox = document.getElementById("pos-cart-items");
  if (state.cart.length === 0) {
    cartBox.innerHTML = `<p class="muted">Click products on the left to add them to the order.</p>`;
  } else {
    cartBox.innerHTML = `<table><thead><tr><th>Item</th><th class="num">Qty</th><th class="num">Line Total</th><th></th></tr></thead><tbody>
      ${state.cart.map((c, i) => `<tr>
        <td>${esc(c.product_name)}<div class="muted" style="font-size:0.75rem;">${ugx(c.price)} • Stock: ${c.stock}</div></td>
        <td class="num"><button class="btn btn-outline btn-sm" onclick="updateCartQty(${i},-1)">-</button> <strong>${c.quantity}</strong> <button class="btn btn-outline btn-sm" onclick="updateCartQty(${i},1)">+</button></td>
        <td class="num">${ugx(c.price * c.quantity)}</td>
        <td><button class="btn btn-danger-soft btn-sm" onclick="updateCartQty(${i},-${c.quantity})">x</button></td>
      </tr>`).join("")}
    </tbody></table>`;
  }

  const total = state.cart.reduce((acc, c) => acc + c.price * c.quantity, 0);
  const net = total / 1.18;
  const vat = total - net;
  document.getElementById("pos-totals").innerHTML = `
    <div style="display:flex;justify-content:space-between;"><span>Taxable Net Subtotal:</span><span>${ugx(net)}</span></div>
    <div style="display:flex;justify-content:space-between;"><span>URA Output VAT (18%):</span><span>${ugx(vat)}</span></div>
    <div style="display:flex;justify-content:space-between;font-size:1.1rem;font-weight:800;color:var(--navy);border-top:1px solid #cbd5e1;padding-top:6px;margin-top:6px;">
      <span>Grand Total:</span><span>${ugx(total)}</span>
    </div>`;
}

async function submitPosOrder() {
  if (state.cart.length === 0) return toast("Add at least one item to the cart.", "error");
  const payload = {
    customer_id: Number(document.getElementById("pos-customer").value),
    sale_type: document.getElementById("pos-sale-type").value,
    payment_method: document.getElementById("pos-method").value,
    amount_paid_ugx: Number(document.getElementById("pos-deposit")?.value || 0),
    manager_override: Boolean(document.getElementById("pos-override")?.checked),
    items: state.cart.map((c) => ({ product_id: c.product_id, quantity: c.quantity })),
  };
  try {
    const res = await api("/api/sales", { method: "POST", body: payload });
    state.cart = [];
    await loadAllData();
    renderActiveTab();
    toast(`${res.invoice_number} created (${res.payment_status})!`);
    if (res.low_stock_alerts && res.low_stock_alerts.length > 0) {
      toast(`Low-stock trigger: ${res.low_stock_alerts.map((a) => a.sku).join(", ")} dropped below reorder level!`, "error");
    }
    openInvoiceModal(res.sale_id);
  } catch (err) {
    toast(err.message, "error");
  }
}

// ---------------------------------------------------------------------------
// 3. INVENTORY & YARD DISPATCH
// ---------------------------------------------------------------------------
function renderInventory(el) {
  const canYard = ["storekeeper", "manager", "director"].includes(state.user.role);
  const pendingOrders = state.sales.filter((s) => s.sale_type === "Sale" && s.dispatch_status === "Pending");

  el.innerHTML = `
    <div class="panel">
      <div class="panel-hdr">
        <h3>Live Yard &amp; Warehouse Stock (16 Building Material SKUs)</h3>
        <input type="text" id="inv-filter" placeholder="Filter by SKU, name, or yard zone..." style="max-width:260px;margin:0;" />
      </div>
      <div class="table-wrap"><table id="inv-table">
        <thead><tr><th>SKU</th><th>Product Name</th><th>Category</th><th>Yard Zone</th><th class="num">Cost</th><th class="num">Price</th><th class="num">Stock</th><th class="num">Min</th><th>Status</th>${canYard ? "<th>Adjust</th>" : ""}</tr></thead>
        <tbody></tbody>
      </table></div>
    </div>

    <div class="grid-2">
      <div class="panel">
        <div class="panel-hdr"><h3>Pending Yard Dispatch Queue</h3><span class="badge badge-amber">${pendingOrders.length} Pending</span></div>
        ${pendingOrders.length === 0 ? `<p class="muted">No confirmed orders awaiting yard loading.</p>` : `
        <div class="table-wrap"><table>
          <thead><tr><th>Invoice #</th><th>Customer</th><th>Location</th><th class="num">Total</th><th>Action</th></tr></thead>
          <tbody>${pendingOrders.map((o) => `
            <tr>
              <td class="mono">${esc(o.invoice_number)}</td>
              <td>${esc(o.customer_name)}</td>
              <td>${esc(o.location)}</td>
              <td class="num">${ugx(o.total_ugx)}</td>
              <td>${canYard ? `<button class="btn btn-success btn-sm" onclick="dispatchOrder(${o.sale_id})">Mark Dispatched</button>` : `<span class="badge badge-amber">Pending</span>`}</td>
            </tr>`).join("")}
          </tbody>
        </table></div>`}
      </div>

      <div class="panel">
        <div class="panel-hdr"><h3>Recent Stock Movement Ledger</h3></div>
        <div class="table-wrap" style="max-height:300px;overflow-y:auto;"><table>
          <thead><tr><th>Date</th><th>SKU</th><th>Type</th><th class="num">Qty</th><th>Ref</th><th>Staff</th></tr></thead>
          <tbody>${state.movements.slice(0, 15).map((m) => `
            <tr>
              <td>${esc(m.movement_date.slice(0, 10))}</td>
              <td class="mono">${esc(m.sku)}</td>
              <td>${esc(m.movement_type)}</td>
              <td class="num"><strong>${m.qty_change > 0 ? `+${m.qty_change}` : m.qty_change}</strong></td>
              <td class="mono">${esc(m.reference_doc)}</td>
              <td>${esc(m.staff_name)}</td>
            </tr>`).join("")}
          </tbody>
        </table></div>
      </div>
    </div>
  `;

  const drawRows = (q = "") => {
    const t = q.trim().toLowerCase();
    const filtered = state.products.filter((p) => !t || p.sku.toLowerCase().includes(t) || p.product_name.toLowerCase().includes(t) || p.yard_location.toLowerCase().includes(t));
    document.querySelector("#inv-table tbody").innerHTML = filtered.map((p) => `
      <tr>
        <td class="mono">${esc(p.sku)}</td>
        <td><strong>${esc(p.product_name)}</strong></td>
        <td>${esc(p.category_name)}</td>
        <td>${esc(p.yard_location)}</td>
        <td class="num">${ugx(p.unit_cost_ugx)}</td>
        <td class="num">${ugx(p.selling_price_ugx)}</td>
        <td class="num"><strong>${p.stock_qty}</strong> ${esc(p.unit_of_measure)}</td>
        <td class="num">${p.reorder_level}</td>
        <td>${p.stock_status === "Healthy" ? `<span class="badge badge-green">Healthy</span>` : `<span class="badge badge-red">${esc(p.stock_status)}</span>`}</td>
        ${canYard ? `<td><button class="btn btn-outline btn-sm" onclick="openAdjustModal(${p.product_id})">Adjust</button></td>` : ""}
      </tr>`).join("");
  };
  drawRows();
  document.getElementById("inv-filter").addEventListener("input", (e) => drawRows(e.target.value));
}

window.dispatchOrder = async (saleId) => {
  try {
    const res = await api(`/api/sales/${saleId}/dispatch`, { method: "POST" });
    await loadAllData();
    renderActiveTab();
    toast(`${res.invoice_number} marked Dispatched from yard!`);
  } catch (err) { toast(err.message, "error"); }
};

window.openAdjustModal = (productId) => {
  const p = state.products.find((x) => x.product_id === productId);
  openModal(`Adjust Yard Stock — ${p.sku}`, `
    <p><strong>${esc(p.product_name)}</strong> (${esc(p.yard_location)}) — Current Stock: <strong>${p.stock_qty}</strong></p>
    <form id="adj-form">
      <label>Movement Type
        <select id="adj-type"><option value="Adjustment">Physical Audit Adjustment</option><option value="Damage/Offcut">Timber Offcut / Yard Damage</option></select>
      </label>
      <label>Quantity Change (use negative e.g. -3 for damage, positive e.g. +5 for audit found)
        <input type="number" id="adj-qty" required value="-1" />
      </label>
      <label>Remarks / Reason
        <input type="text" id="adj-remarks" required placeholder="e.g. Damaged cement bag during offloading" />
      </label>
      <button type="submit" class="btn btn-primary btn-full">Save Stock Adjustment</button>
    </form>`);
  document.getElementById("adj-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/stock/adjust", {
        method: "POST",
        body: { product_id: productId, movement_type: document.getElementById("adj-type").value, qty_change: Number(document.getElementById("adj-qty").value), remarks: document.getElementById("adj-remarks").value },
      });
      closeModal();
      await loadAllData();
      renderActiveTab();
      toast("Stock ledger adjusted & audit logged.");
    } catch (err) { toast(err.message, "error"); }
  });
};

// ---------------------------------------------------------------------------
// 4. PROCUREMENT & GRN (Tactical)
// ---------------------------------------------------------------------------
function renderProcurement(el) {
  const canManage = ["manager", "director"].includes(state.user.role);
  const canReceive = ["storekeeper", "manager", "director"].includes(state.user.role);
  const reorder = state.analytics.tactical.reorder_recommendations;

  el.innerHTML = `
    <div class="panel">
      <div class="panel-hdr">
        <h3>Tactical Reorder Suggestions (Stock &le; Reorder Threshold)</h3>
        <span class="badge badge-amber">Automated Lead-Time Sizing</span>
      </div>
      ${reorder.length === 0 ? `<p class="muted">No SKUs require immediate replenishment.</p>` : `
      <div class="table-wrap"><table>
        <thead><tr><th>SKU</th><th>Product</th><th class="num">In Stock</th><th class="num">Reorder Min</th><th>Preferred Supplier</th><th class="num">Lead Time</th><th class="num">Suggested Qty</th><th class="num">Est. PO Cost</th>${canManage ? "<th>Action</th>" : ""}</tr></thead>
        <tbody>${reorder.map((r) => `
          <tr>
            <td class="mono">${esc(r.sku)}</td>
            <td><strong>${esc(r.product_name)}</strong></td>
            <td class="num"><span class="badge badge-red">${r.stock_qty}</span></td>
            <td class="num">${r.reorder_level}</td>
            <td>${esc(r.supplier_name)}</td>
            <td class="num">${r.lead_time_days} days</td>
            <td class="num"><strong>${r.suggested_order_qty}</strong></td>
            <td class="num">${ugx(r.estimated_po_cost_ugx)}</td>
            ${canManage ? `<td><button class="btn btn-amber btn-sm" onclick="quickCreatePO(${r.preferred_supplier_id},${r.product_id},${r.suggested_order_qty})">Create Approved PO</button></td>` : ""}
          </tr>`).join("")}
        </tbody>
      </table></div>`}
    </div>

    <div class="panel">
      <div class="panel-hdr"><h3>Purchase Orders &amp; Goods Received Notes (GRN)</h3></div>
      <div class="table-wrap"><table>
        <thead><tr><th>PO #</th><th>Supplier</th><th>Order Date</th><th>Expected</th><th>Line Items</th><th class="num">Total Cost</th><th>Status</th><th>Workflow Action</th></tr></thead>
        <tbody>${state.purchaseOrders.map((po) => `
          <tr>
            <td class="mono"><strong>${esc(po.po_number)}</strong></td>
            <td>${esc(po.supplier_name)}</td>
            <td>${esc(po.order_date)}</td>
            <td>${esc(po.expected_date)}</td>
            <td>${po.items.map((i) => `${esc(i.product_name)} (${i.qty_ordered})`).join("<br/>")}</td>
            <td class="num">${ugx(po.total_cost_ugx)}</td>
            <td>${statusBadge(po.status)}</td>
            <td>
              ${po.status === "Draft" && canManage ? `<button class="btn btn-primary btn-sm" onclick="approvePO(${po.po_id})">Approve PO</button>` : ""}
              ${po.status === "Approved" && canReceive ? `<button class="btn btn-success btn-sm" onclick="receiveGRN(${po.po_id})">Receive GRN (+Stock)</button>` : ""}
              ${po.status === "Received" ? `<span class="muted">Received ${esc(po.received_date || "")}</span>` : ""}
            </td>
          </tr>`).join("")}
        </tbody>
      </table></div>
    </div>
  `;
}

window.quickCreatePO = async (supplierId, productId, qty) => {
  try {
    const res = await api("/api/purchase-orders", {
      method: "POST",
      body: { supplier_id: supplierId, approve_immediately: true, notes: "Created from Tactical MIS Reorder Alert", items: [{ product_id: productId, qty_ordered: qty }] },
    });
    await loadAllData();
    renderActiveTab();
    toast(`${res.po_number} created & approved! Storekeeper can now receive GRN.`);
  } catch (err) { toast(err.message, "error"); }
};

window.approvePO = async (poId) => {
  try {
    const res = await api(`/api/purchase-orders/${poId}/approve`, { method: "POST" });
    await loadAllData();
    renderActiveTab();
    toast(`${res.po_number} approved for supplier dispatch.`);
  } catch (err) { toast(err.message, "error"); }
};

window.receiveGRN = async (poId) => {
  try {
    const res = await api(`/api/purchase-orders/${poId}/receive`, { method: "POST" });
    await loadAllData();
    renderActiveTab();
    toast(`GRN completed for ${res.po_number}. Yard inventory updated!`);
  } catch (err) { toast(err.message, "error"); }
};

// ---------------------------------------------------------------------------
// 5. CREDIT CONTROL & DEBTORS AGING
// ---------------------------------------------------------------------------
function renderCredit(el) {
  const debtors = state.analytics.tactical.aged_debtors;
  const openInvoices = state.sales.filter((s) => s.sale_type === "Sale" && (s.payment_status === "Credit" || s.payment_status === "Partial"));
  const canCollect = ["sales_clerk", "manager", "director"].includes(state.user.role);

  el.innerHTML = `
    <div class="panel">
      <div class="panel-hdr"><h3>Tactical Aged Contractor Receivables (30 / 60 / 90+ Days)</h3></div>
      <div class="table-wrap"><table>
        <thead><tr><th>Contractor</th><th>Location</th><th class="num">Credit Limit</th><th class="num">Current Balance</th><th>Utilization</th><th class="num">Oldest Age</th><th>Risk Bucket</th></tr></thead>
        <tbody>${debtors.map((d) => {
          const pct = Math.min(100, d.utilization_pct || 0);
          const cls = pct > 80 ? "danger" : pct > 55 ? "warn" : "";
          return `<tr>
            <td><strong>${esc(d.customer_name)}</strong><div class="muted" style="font-size:0.76rem;">${esc(d.phone)}</div></td>
            <td>${esc(d.location)}</td>
            <td class="num">${ugx(d.credit_limit_ugx)}</td>
            <td class="num"><strong>${ugx(d.current_balance_ugx)}</strong></td>
            <td style="min-width:130px;">${pct}% <div class="progress-bar"><div class="progress-fill ${cls}" style="width:${pct}%"></div></div></td>
            <td class="num">${d.oldest_age_days} days</td>
            <td>${d.oldest_age_days > 60 ? `<span class="badge badge-red">${esc(d.aging_bucket)}</span>` : d.oldest_age_days > 30 ? `<span class="badge badge-amber">${esc(d.aging_bucket)}</span>` : `<span class="badge badge-green">${esc(d.aging_bucket)}</span>`}</td>
          </tr>`;
        }).join("")}</tbody>
      </table></div>
    </div>

    <div class="panel">
      <div class="panel-hdr"><h3>Unpaid / Partial Invoices — Record Repayments</h3></div>
      <div class="table-wrap"><table>
        <thead><tr><th>Invoice #</th><th>Date</th><th>Customer</th><th class="num">Invoice Total</th><th class="num">Paid</th><th class="num">Outstanding</th><th>Status</th>${canCollect ? "<th>Collect</th>" : ""}</tr></thead>
        <tbody>${openInvoices.map((s) => {
          const bal = Math.max(0, s.total_ugx - s.amount_paid_ugx);
          return `<tr>
            <td class="mono"><strong>${esc(s.invoice_number)}</strong></td>
            <td>${esc(s.sale_date.slice(0, 10))}</td>
            <td>${esc(s.customer_name)}</td>
            <td class="num">${ugx(s.total_ugx)}</td>
            <td class="num">${ugx(s.amount_paid_ugx)}</td>
            <td class="num"><strong style="color:var(--red);">${ugx(bal)}</strong></td>
            <td>${statusBadge(s.payment_status)}</td>
            ${canCollect ? `<td><button class="btn btn-success btn-sm" onclick="openPayModal(${s.sale_id}, '${esc(s.invoice_number)}', ${bal})">Record Payment</button></td>` : ""}
          </tr>`;
        }).join("")}</tbody>
      </table></div>
    </div>
  `;
}

window.openPayModal = (saleId, invNo, outstanding) => {
  openModal(`Record Credit Repayment — ${invNo}`, `
    <p>Outstanding Balance: <strong style="color:var(--red);">${ugx(outstanding)}</strong></p>
    <form id="pay-form">
      <label>Amount Received (UGX)
        <input type="number" id="pay-amt" min="1000" max="${Math.ceil(outstanding)}" value="${Math.round(outstanding)}" required />
      </label>
      <label>Payment Channel
        <select id="pay-method">
          <option value="MTN MoMo">MTN MoMo</option>
          <option value="Airtel Money">Airtel Money</option>
          <option value="Bank Transfer">Bank Transfer</option>
          <option value="Cash">Cash</option>
        </select>
      </label>
      <label>Transaction / Receipt Reference
        <input type="text" id="pay-ref" placeholder="e.g. MOMO-29384710" required />
      </label>
      <button type="submit" class="btn btn-success btn-full">Apply Payment &amp; Update Balance</button>
    </form>`);
  document.getElementById("pay-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await api("/api/payments", {
        method: "POST",
        body: { sale_id: saleId, amount_ugx: Number(document.getElementById("pay-amt").value), method: document.getElementById("pay-method").value, reference_code: document.getElementById("pay-ref").value },
      });
      closeModal();
      await loadAllData();
      renderActiveTab();
      toast(`Applied ${ugx(res.applied_ugx)} to ${res.invoice_number} (Status: ${res.new_status})`);
    } catch (err) { toast(err.message, "error"); }
  });
};

// ---------------------------------------------------------------------------
// 6. STRATEGIC ANALYTICS & URA COMPLIANCE
// ---------------------------------------------------------------------------
function renderStrategy(el) {
  const st = state.analytics.strategic;
  document.getElementById("topbar-actions").innerHTML =
    `<button class="btn btn-amber" id="dl-vat-btn">Export URA Output VAT (.csv)</button>`;
  document.getElementById("dl-vat-btn").addEventListener("click", downloadVatCsv);

  el.innerHTML = `
    <div class="grid-2">
      <div class="panel">
        <div class="panel-hdr"><h3>Strategic Decision 1: Regional Demand Concentration</h3><span class="badge badge-blue">Branch Expansion Support</span></div>
        <div class="table-wrap"><table>
          <thead><tr><th>Customer Corridor</th><th class="num">Orders</th><th class="num">Total Sales</th></tr></thead>
          <tbody>${st.regional_demand.map((r) => `
            <tr><td><strong>${esc(r.location)}</strong></td><td class="num">${r.orders_count}</td><td class="num"><strong>${ugx(r.total_sales_ugx)}</strong></td></tr>`).join("")}
          </tbody>
        </table></div>
        <div class="alert info" style="margin-top:12px;">
          <strong>Strategic Insight:</strong> High contractor volume along the Wakiso / Entebbe Rd and Kira corridors quantifies demand for a satellite pickup depot outside central Ndeeba.
        </div>
      </div>

      <div class="panel">
        <div class="panel-hdr"><h3>Strategic Decision 2: Product Portfolio Margin Analysis</h3><span class="badge badge-green">Capital Mix Support</span></div>
        <div class="table-wrap"><table>
          <thead><tr><th>Category</th><th class="num">Revenue</th><th class="num">Gross Profit</th><th class="num">Margin %</th></tr></thead>
          <tbody>${st.category_mix.map((c) => `
            <tr><td><strong>${esc(c.category_name)}</strong></td><td class="num">${ugx(c.revenue_ugx)}</td><td class="num"><strong>${ugx(c.gross_profit_ugx)}</strong></td><td class="num"><span class="badge ${c.margin_pct >= 20 ? "badge-green" : "badge-amber"}">${c.margin_pct}%</span></td></tr>`).join("")}
          </tbody>
        </table></div>
      </div>
    </div>

    <div class="panel">
      <div class="panel-hdr"><h3>6-Month Sales Revenue vs Cash Collected Trend</h3></div>
      ${buildMonthlyTrendSVG(st.monthly_trend)}
    </div>

    <div class="panel">
      <div class="panel-hdr"><h3>Immutable Security &amp; System Audit Trail (Regulator / Governance)</h3></div>
      <div class="table-wrap" style="max-height:280px;overflow-y:auto;"><table>
        <thead><tr><th>Timestamp</th><th>User</th><th>Role</th><th>Action</th><th>Entity</th><th>Details</th></tr></thead>
        <tbody>${state.auditLogs.map((a) => `
          <tr>
            <td class="mono" style="font-size:0.78rem;">${esc(a.created_at)}</td>
            <td>${esc(a.user_name)}</td>
            <td><span class="badge badge-gray">${esc(a.role)}</span></td>
            <td class="mono"><strong>${esc(a.action)}</strong></td>
            <td class="mono">${esc(a.entity_name)}</td>
            <td>${esc(a.details)}</td>
          </tr>`).join("")}
        </tbody>
      </table></div>
    </div>
  `;
}

async function downloadVatCsv() {
  try {
    const csvText = await api("/api/reports/ura-vat.csv");
    const blob = new Blob([csvText], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "kbhts_ura_vat_report.csv";
    a.click();
    URL.revokeObjectURL(url);
    toast("URA Output VAT CSV report downloaded & logged.");
  } catch (err) { toast(err.message, "error"); }
}

// ---------------------------------------------------------------------------
// 7. EXTERNAL CONTRACTOR PORTAL
// ---------------------------------------------------------------------------
function renderContractorPortal(el) {
  const c = state.customers[0];
  if (!c) { el.innerHTML = `<p class="muted">No contractor profile linked.</p>`; return; }
  const pct = c.credit_limit_ugx > 0 ? Math.min(100, Math.round((c.current_balance_ugx / c.credit_limit_ugx) * 100)) : 0;

  el.innerHTML = `
    <div class="kpi-grid">
      <div class="kpi-card"><div class="kpi-label">Approved Credit Limit</div><div class="kpi-val">${ugx(c.credit_limit_ugx)}</div></div>
      <div class="kpi-card amber"><div class="kpi-label">Current Outstanding Balance</div><div class="kpi-val">${ugx(c.current_balance_ugx)}</div></div>
      <div class="kpi-card green"><div class="kpi-label">Available Credit Headroom</div><div class="kpi-val">${ugx(c.available_headroom_ugx)}</div><div class="kpi-sub">${pct}% utilized</div></div>
    </div>

    <div class="grid-2">
      <div class="panel">
        <div class="panel-hdr"><h3>Request a New Proforma Quote</h3></div>
        <form id="quote-req-form">
          <label>Select Material / Product
            <select id="qt-prod">${state.products.map((p) => `<option value="${p.product_id}">${esc(p.product_name)} — ${ugx(p.selling_price_ugx)} (${p.stock_qty} avail)</option>`).join("")}</select>
          </label>
          <label>Quantity Needed
            <input type="number" id="qt-qty" min="1" value="20" required />
          </label>
          <label>Site Delivery Notes
            <input type="text" id="qt-notes" placeholder="e.g. Deliver to Wakiso site gate by Friday" />
          </label>
          <button type="submit" class="btn btn-amber btn-full">Submit Proforma Quote Request</button>
        </form>
      </div>

      <div class="panel">
        <div class="panel-hdr"><h3>Your Invoices &amp; Proforma Quotes</h3></div>
        <div class="table-wrap"><table>
          <thead><tr><th>Doc #</th><th>Date</th><th>Type</th><th>Status</th><th class="num">Total</th><th></th></tr></thead>
          <tbody>${state.sales.map((s) => `
            <tr>
              <td class="mono"><strong>${esc(s.invoice_number)}</strong></td>
              <td>${esc(s.sale_date.slice(0, 10))}</td>
              <td>${esc(s.sale_type)}</td>
              <td>${statusBadge(s.payment_status)}</td>
              <td class="num">${ugx(s.total_ugx)}</td>
              <td><button class="btn btn-outline btn-sm" onclick="openInvoiceModal(${s.sale_id})">View</button></td>
            </tr>`).join("")}
          </tbody>
        </table></div>
      </div>
    </div>
  `;

  document.getElementById("quote-req-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await api("/api/sales", {
        method: "POST",
        body: {
          customer_id: c.customer_id,
          sale_type: "Proforma",
          payment_method: "Quote",
          notes: document.getElementById("qt-notes").value,
          items: [{ product_id: Number(document.getElementById("qt-prod").value), quantity: Number(document.getElementById("qt-qty").value) }],
        },
      });
      await loadAllData();
      renderActiveTab();
      toast(`Proforma Quote ${res.invoice_number} created!`);
    } catch (err) { toast(err.message, "error"); }
  });
}

// ---------------------------------------------------------------------------
// Invoice / Proforma Modal + SVG Charts + Helpers
// ---------------------------------------------------------------------------
window.openInvoiceModal = async (saleId) => {
  try {
    const { sale } = await api(`/api/sales/${saleId}`);
    openModal(`${sale.sale_type === "Proforma" ? "PROFORMA QUOTATION" : "TAX INVOICE"} — ${sale.invoice_number}`, `
      <div style="border:1px solid #cbd5e1;padding:16px;border-radius:8px;">
        <div style="display:flex;justify-content:space-between;margin-bottom:12px;">
          <div>
            <strong style="font-size:1.1rem;color:var(--navy);">Kampala Builders Hardware &amp; Timber Supplies Ltd</strong><br/>
            <span class="muted">Plot 48, Ndeeba–Masaka Rd, Kampala | TIN: 1002948102</span>
          </div>
          <div style="text-align:right;">
            <strong class="mono">${esc(sale.invoice_number)}</strong><br/>
            <span class="muted">${esc(sale.sale_date)}</span>
          </div>
        </div>
        <p><strong>Customer:</strong> ${esc(sale.customer_name)} (${esc(sale.customer_location || "")}) | <strong>Status:</strong> ${esc(sale.payment_status)} | <strong>Dispatch:</strong> ${esc(sale.dispatch_status)}</p>
        <table>
          <thead><tr><th>SKU</th><th>Material</th><th>Yard Zone</th><th class="num">Qty</th><th class="num">Unit Price</th><th class="num">Line Total</th></tr></thead>
          <tbody>${sale.items.map((it) => `
            <tr><td class="mono">${esc(it.sku)}</td><td>${esc(it.product_name)}</td><td>${esc(it.yard_location)}</td><td class="num">${it.quantity}</td><td class="num">${ugx(it.unit_price_ugx)}</td><td class="num">${ugx(it.line_total_ugx)}</td></tr>`).join("")}
          </tbody>
        </table>
        <div style="margin-top:12px;text-align:right;">
          <div>Taxable Subtotal: <strong>${ugx(sale.subtotal_ugx)}</strong></div>
          <div>URA VAT (18%): <strong>${ugx(sale.vat_ugx)}</strong></div>
          <div style="font-size:1.15rem;color:var(--navy);margin-top:4px;">Grand Total: <strong>${ugx(sale.total_ugx)}</strong></div>
          <div>Amount Paid: <strong>${ugx(sale.amount_paid_ugx)}</strong> | Balance Due: <strong style="color:var(--red);">${ugx(Math.max(0, sale.total_ugx - sale.amount_paid_ugx))}</strong></div>
        </div>
      </div>
      <div class="no-print" style="margin-top:14px;display:flex;gap:10px;justify-content:flex-end;">
        <button class="btn btn-primary" onclick="window.print()">Print Invoice / Delivery Slip</button>
      </div>
    `);
  } catch (err) { toast(err.message, "error"); }
};

function openModal(title, html) {
  document.getElementById("modal-title").textContent = title;
  document.getElementById("modal-body").innerHTML = html;
  document.getElementById("modal-backdrop").classList.remove("hidden");
}
function closeModal() { document.getElementById("modal-backdrop").classList.add("hidden"); }
document.getElementById("modal-close").addEventListener("click", closeModal);
document.getElementById("modal-backdrop").addEventListener("click", (e) => { if (e.target.id === "modal-backdrop") closeModal(); });

function statusBadge(st) {
  if (st === "Paid" || st === "Received") return `<span class="badge badge-green">${esc(st)}</span>`;
  if (st === "Partial" || st === "Approved") return `<span class="badge badge-amber">${esc(st)}</span>`;
  if (st === "Credit") return `<span class="badge badge-red">${esc(st)}</span>`;
  return `<span class="badge badge-blue">${esc(st)}</span>`;
}
function dispatchBadge(st) {
  if (st === "Dispatched" || st === "Collected") return `<span class="badge badge-green">${esc(st)}</span>`;
  return `<span class="badge badge-amber">${esc(st)}</span>`;
}

function buildCategoryBarChartSVG(cats) {
  const maxVal = Math.max(1, ...cats.map((c) => c.revenue_ugx));
  const bars = cats.map((c, i) => {
    const y = 16 + i * 44;
    const wRev = Math.max(6, (c.revenue_ugx / maxVal) * 280);
    const wProf = Math.max(4, (c.gross_profit_ugx / maxVal) * 280);
    return `
      <text x="0" y="${y + 13}" font-size="11" font-weight="600" fill="#0f2942">${esc(c.category_name.slice(0, 22))}</text>
      <rect x="165" y="${y}" width="${wRev}" height="12" rx="3" fill="#1e4368"></rect>
      <rect x="165" y="${y + 15}" width="${wProf}" height="10" rx="3" fill="#d97706"></rect>
      <text x="${172 + wRev}" y="${y + 11}" font-size="10" fill="#334155">${c.margin_pct}% margin</text>`;
  }).join("");
  return `<svg viewBox="0 0 540 245" style="width:100%;height:auto;">
    ${bars}
    <rect x="165" y="232" width="10" height="8" fill="#1e4368"/><text x="180" y="240" font-size="10" fill="#475569">Revenue</text>
    <rect x="245" y="232" width="10" height="8" fill="#d97706"/><text x="260" y="240" font-size="10" fill="#475569">Gross Profit</text>
  </svg>`;
}

function buildMonthlyTrendSVG(rows) {
  if (!rows || rows.length === 0) return `<p class="muted">No trend records yet.</p>`;
  const maxVal = Math.max(1, ...rows.map((r) => r.revenue_ugx));
  const step = 620 / Math.max(1, rows.length);
  const bars = rows.map((r, idx) => {
    const x = 40 + idx * step;
    const hRev = Math.max(8, (r.revenue_ugx / maxVal) * 145);
    const hCash = Math.max(4, (r.cash_collected_ugx / maxVal) * 145);
    return `
      <rect x="${x}" y="${175 - hRev}" width="22" height="${hRev}" rx="3" fill="#0f2942"></rect>
      <rect x="${x + 25}" y="${175 - hCash}" width="22" height="${hCash}" rx="3" fill="#0d9488"></rect>
      <text x="${x + 23}" y="194" font-size="11" text-anchor="middle" fill="#334155">${esc(r.month)}</text>
      <text x="${x + 23}" y="${169 - hRev}" font-size="9" text-anchor="middle" fill="#0f2942">${Math.round(r.revenue_ugx / 1000000)}M</text>`;
  }).join("");
  return `<svg viewBox="0 0 700 220" style="width:100%;max-height:240px;">
    <line x1="25" y1="175" x2="680" y2="175" stroke="#cbd5e1" stroke-width="1.5"/>
    ${bars}
    <rect x="40" y="206" width="10" height="8" fill="#0f2942"/><text x="55" y="214" font-size="10" fill="#475569">Total Sales Revenue</text>
    <rect x="190" y="206" width="10" height="8" fill="#0d9488"/><text x="205" y="214" font-size="10" fill="#475569">Cash / MoMo Collected</text>
  </svg>`;
}

// Auto-restore session if token still valid
(async function init() {
  if (state.token) {
    try {
      const me = await api("/api/me");
      state.user = me.user;
      await enterApp();
    } catch (_) {
      signOut(false);
    }
  }
})();
