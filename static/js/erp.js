/* Siwak-e-Tahoor ERP — small progressive enhancements (no build step). */
(function () {
  "use strict";

  // Mobile sidebar
  document.addEventListener("click", function (e) {
    if (e.target.closest("[data-sidebar-toggle]")) document.body.classList.toggle("sidebar-open");
    else if (e.target.classList.contains("sidebar-backdrop")) document.body.classList.remove("sidebar-open");
  });

  // Confirm dangerous actions: <form data-confirm="Are you sure?">
  document.addEventListener("submit", function (e) {
    var msg = e.target.getAttribute("data-confirm");
    if (msg && !window.confirm(msg)) e.preventDefault();
  });

  // PKR / USD toggle: buttons [data-cur-toggle] switch spans [data-cur] inside the same [data-cur-scope]
  document.querySelectorAll("[data-cur-scope]").forEach(function (scope) {
    scope.querySelectorAll("[data-cur-toggle]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var cur = btn.getAttribute("data-cur-toggle");
        scope.querySelectorAll("[data-cur-toggle]").forEach(function (b) {
          b.classList.toggle("btn-primary", b === btn);
          b.classList.toggle("btn-outline-secondary", b !== btn);
        });
        scope.querySelectorAll("[data-cur]").forEach(function (el) {
          el.hidden = el.getAttribute("data-cur") !== cur;
        });
      });
    });
  });

  // ---------- Header + lines editor (sales/purchase orders, BOM) ----------
  var editor = document.querySelector("[data-line-editor]");
  if (!editor) return;
  var prefix = editor.getAttribute("data-prefix");
  var body = editor.querySelector("tbody");
  var template = document.getElementById("empty-line-template");
  var totalForms = document.getElementById("id_" + prefix + "-TOTAL_FORMS");
  var pricesEl = document.getElementById("item-prices");
  var prices = pricesEl ? JSON.parse(pricesEl.textContent) : {};
  var priceMode = editor.getAttribute("data-price-mode");
  var currencySelect = document.getElementById("id_currency");
  var grandTotal = document.querySelector("[data-grand-total]");

  var ITEM_SELECT = "select[name$='-item'], select[name$='-component']";

  function num(v) { var n = parseFloat(v); return isNaN(n) ? 0 : n; }

  function recalc() {
    var total = 0;
    body.querySelectorAll("tr").forEach(function (row) {
      var qty = row.querySelector("input[name$='-quantity']");
      var price = row.querySelector("input[name$='-unit_price']");
      var del = row.querySelector("input[name$='-DELETE']");
      var out = row.querySelector("[data-line-total]");
      if (!qty || !price || !out) return;
      var line = (del && del.checked) ? 0 : num(qty.value) * num(price.value);
      out.textContent = line.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
      total += line;
    });
    if (grandTotal) {
      grandTotal.textContent = total.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    }
  }

  var ratesEl = document.getElementById("currency-rates");
  var rates = ratesEl ? JSON.parse(ratesEl.textContent) : {};

  // Price in the order currency: the item's own PKR/USD price, otherwise converted
  // from it with the latest rates (PKR per unit), e.g. a EUR price from the USD export price.
  function suggestedPrice(info, cur) {
    if (priceMode === "cost") {
      if (cur === "PKR") return info.cost;
      return rates[cur] ? (num(info.cost) / num(rates[cur])).toFixed(4) : null;
    }
    if (priceMode !== "sale") return null;
    if (cur === "PKR") return info.PKR;
    if (cur === "USD") return info.USD;
    if (!rates[cur]) return null;
    var pkr = num(info.USD) > 0 && rates.USD ? num(info.USD) * num(rates.USD) : num(info.PKR);
    return pkr > 0 ? (pkr / num(rates[cur])).toFixed(2) : null;
  }

  function fillPrice(select) {
    var row = select.closest("tr");
    var info = prices[select.value];
    var price = row.querySelector("input[name$='-unit_price']");
    var unit = row.querySelector("[data-unit]");
    if (unit) unit.textContent = info ? info.unit : "";
    if (!info || !price || num(price.value) > 0) return;
    var cur = currencySelect ? currencySelect.value : "PKR";
    var suggested = suggestedPrice(info, cur);
    if (suggested !== null) price.value = suggested;
    recalc();
  }

  editor.addEventListener("change", function (e) {
    if (e.target.matches(ITEM_SELECT)) fillPrice(e.target);
    recalc();
  });
  editor.addEventListener("input", recalc);

  document.querySelector("[data-add-line]").addEventListener("click", function () {
    var index = parseInt(totalForms.value, 10);
    var html = template.innerHTML.replace(/__prefix__/g, index);
    body.insertAdjacentHTML("beforeend", html);
    totalForms.value = index + 1;
  });

  body.querySelectorAll(ITEM_SELECT).forEach(function (s) {
    var unit = s.closest("tr").querySelector("[data-unit]");
    if (unit && prices[s.value]) unit.textContent = prices[s.value].unit;
  });
  recalc();
})();
