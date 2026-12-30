import { calculateDocumentTotals } from "./demo.js";
import { createPagination } from "./pagination.js";
import { registerCheck, rateHints } from "./accountant.js";
import { draftStore, workingDate, partyPreview, previewPanel, saveWithWarning, quickExpense } from "./entry-tools.js";
import { lineDiscountAmount, lineDiscountPercentage, voucherLines, voucherLineTotal } from "./demo-accounting.js";
import { masterDefinitions, masterGroups, renderMaster } from "./masters.js";
import { feedbackSound, formatDateInput, parseDateInput, formatGroupedNumber, negativeMoney, parseGroupedNumber } from "./ui.js";
import {
  bilingual, button, enterAdvance, errors, field, findMatch, icon, listTable, makePage,
  optionList, printRecord, recordHistory, setupPicker, tabFields, textInput, urdu
} from "./entry-ui.js";

const journalTypes = {
  receipt: { title: "Cash receipt voucher", urdu: "کیش رسید", description: "Record money received in a cash or bank account.", icon: "arrow-down" },
  payment: { title: "Cash payment voucher", urdu: "کیش ادائیگی", description: "Record money paid from a cash or bank account.", icon: "arrow-up" },
  opening: { title: "Opening balance", urdu: "ابتدائی بیلنس", description: "Enter starting account balances or opening stock.", icon: "book-open" },
  journal: { title: "Journal voucher", urdu: "جرنل واؤچر", description: "Record a balanced debit and credit in the general ledger.", icon: "book-open" },
  transfer: { title: "Account transfer", urdu: "اکاؤنٹ منتقلی", description: "Move funds between cash or bank accounts.", icon: "repeat" }
};

const tradeTypes = {
  purchase: { title: "Purchase", urdu: "خریداری", description: "Enter a supplier invoice and receive stock.", icon: "truck", party: "suppliers", partyLabel: "Supplier account", rate: "purchase", payment: "Paid amount" },
  counter: { title: "Counter sale", urdu: "نقد فروخت", description: "Ring up a sale and record cash received at the counter.", icon: "shopping-cart", party: "customers", partyLabel: "Customer (optional for fully paid sales)", rate: "sale", payment: "Cash received" },
  sale: { title: "Sale credit", urdu: "ادھار فروخت", description: "Create a credit invoice and track what the customer owes.", icon: "receipt", party: "customers", partyLabel: "Party account", rate: "sale", payment: "Initial payment" },
  "purchase-return": { title: "Purchase return", urdu: "خریداری واپسی", description: "Record stock returned and the supplier adjustment.", icon: "undo", party: "suppliers", partyLabel: "Supplier account", rate: "purchase", payment: "Refund received", returnType: "Purchase invoice" },
  "sale-return": { title: "Sale return", urdu: "فروخت واپسی", description: "Receive returned stock and credit the customer’s account.", icon: "undo", party: "customers", partyLabel: "Customer (optional for a full walk-in refund)", rate: "sale", payment: "Refund paid", returnType: "Sale invoice" },
  "breakage-receive": { title: "Breakage receive", urdu: "ٹوٹا مال وصول", description: "Receive damaged goods into breakage stock.", icon: "package", party: "parties", partyLabel: "Party account", rate: "purchase", damaged: true },
  "breakage-dispatch": { title: "Breakage dispatch", urdu: "ٹوٹا مال روانگی", description: "Dispatch damaged goods and reduce breakage stock.", icon: "truck", party: "parties", partyLabel: "Party account", rate: "purchase", damaged: true }
};

const entryDefinitions = { coding: masterDefinitions, financial: journalTypes, inventory: tradeTypes };

export function entrySymbol(section, name) {
  return entryDefinitions[section]?.[name]?.icon;
}

const stockStep = 0.0001;
const openingTypes = ["Party", "Supplier", "Customer", "Cash", "Bank", "Inventory"];
const openingLists = { Party: "parties", Supplier: "suppliers", Customer: "customers", Cash: "cash", Bank: "banks" };
const financialDescription = "Post receipts, payments, journals, transfers and opening balances.";
const inventoryDescription = "Handle sales, purchases, returns and damaged stock in one workspace.";
let nextFieldId = 0;

function formatEntryDate(value) {
  return formatDateInput(value);
}

function parseEntryDate(value) {
  return parseDateInput(value);
}

function entryDateError(value, today) {
  if (!value) return "";
  const parsed = parseEntryDate(value);
  if (!parsed) return "Enter a valid date as DD-MM-YYYY, DD-MM-YY, DDMMYY, or DDMM-YY.";
  if (parsed > today) return "Date cannot be later than today.";
  return "";
}

function catalog(route, ui) {
  const catalogs = {
    coding: { title: "Coding", urdu: "بنیادی ریکارڈ", description: "Maintain the records used in transactions across the business.", defs: masterDefinitions, groups: masterGroups },
    financial: { title: "Financial transactions", urdu: "مالی لین دین", description: financialDescription, defs: journalTypes,
      groups: [{ name: "Vouchers and balances", keys: Object.keys(journalTypes) }] },
    inventory: { title: "Inventory", urdu: "اسٹاک", description: inventoryDescription, defs: tradeTypes, groups: [
      { name: "Sales and purchases", keys: ["sale", "counter", "purchase"] },
      { name: "Returns and breakage", keys: ["sale-return", "purchase-return", "breakage-receive", "breakage-dispatch"] }
    ] }
  };
  const { title, urdu: nameUrdu, description, defs, groups } = catalogs[route];
  const page = makePage(ui, { title, nameUrdu, description, section: "Workspace" });
  if (route === "financial") page.classList.add("entry-financial-page");
  if (route === "inventory") page.classList.add("entry-inventory-page");
  const content = document.createElement("div");
  content.className = route === "financial" ? "entry-catalog entry-catalog-financial"
    : route === "inventory" ? "entry-catalog entry-catalog-inventory" : "entry-catalog";
  const visibleGroups = groups.map(({ name, keys }) => ({ name, keys: keys.filter(key => ui.demo.can(route, "view", key)) }))
    .filter(group => group.keys.length);
  content.innerHTML = visibleGroups.map(group => `<section>
    <h2>${group.name}</h2>
    <div class="entry-module-grid">${group.keys.map(key => `
      <button class="card entry-module${["financial", "inventory"].includes(route) ? ` entry-module-${key}` : ""}" type="button" data-route="${route}.${key}">
        <span class="entry-module-icon">${icon(ui, defs[key].icon, 20)}</span>
        <span class="entry-module-text"><strong>${defs[key].title}</strong>
          ${["financial", "inventory"].includes(route) ? `<span class="entry-module-urdu">${urdu(defs[key].urdu, ui)}</span>` : ""}
          <span>${defs[key].description}</span></span>
        ${icon(ui, "chevron-right", 17)}
      </button>`).join("")}</div>
    </section>`).join("");
  page.append(content);
  content.addEventListener("click", event => {
    const target = event.target.closest("[data-route]");
    if (target) ui.go(target.dataset.route);
  });
  return page;
}

function entryField(ui, label, name, value, { type = "text", step, min, max, required = false, wide = false, hint = "", readOnly = false, inputmode, moneyInput = false } = {}) {
  const numeric = type === "number";
  const date = type === "date";
  const money = numeric && moneyInput;
  const hintId = hint ? `entry-hint-${++nextFieldId}` : "";
  const a11yHint = hint ? `aria-describedby="${hintId}"` : "";
  const extra = `type="${date || money ? "text" : type}" data-enter ${required ? "required" : ""} ${readOnly ? "readonly" : ""} ${a11yHint}
    ${money ? `data-money-input inputmode="decimal" ${min != null ? `data-money-min="${min}"` : ""} ${step != null ? `data-money-step="${step}"` : ""}${max != null ? `data-money-max="${max}"` : ""}`
      : numeric ? `inputmode="${inputmode ?? "decimal"}" step="${step ?? 0.01}" min="${min ?? 0}"${max != null ? ` max="${max}"` : ""}`
      : date ? 'inputmode="numeric" maxlength="10" placeholder="dd-mm-yyyy" autocomplete="off"'
        : 'maxlength="100" dir="auto"'}`;
  const initialValue = money ? formatGroupedNumber(value) : value;
  return field(label, `${textInput(name, initialValue, ui, extra)}${hint ? `<small id="${hintId}" class="entry-field-hint">${hint}</small>` : ""}`, { required, wide });
}

function noteField(ui, value) {
  return field("Narration", `<textarea name="narration" data-enter rows="2" dir="auto" maxlength="500" placeholder="Add a note for this transaction">${ui.escape(value || "")}</textarea>`, { wide: true });
}

function lookupControl(ui, label, name, value, rows, { required = false, placeholder, wide = false, title } = {}) {
  const current = rows.find(row => String(row.id) === String(value));
  const body = current ? bilingual(current, ui) : `<span class="muted">${ui.escape(placeholder || `Select ${label.toLowerCase()}`)}</span>`;
  const labelId = `entry-label-${++nextFieldId}`;
  return `
    <div class="field${wide ? " entry-field-wide" : ""} entry-lookup" data-lookup="${name}" ${required ? "data-required" : ""}>
      <span id="${labelId}">${label}${required ? ' <span class="entry-required" aria-hidden="true">*</span>' : ""}</span>
      <input type="hidden" name="${name}" value="${ui.escape(value || "")}">
      <button type="button" data-enter data-picker="${name}" data-title="${ui.escape(title || label)}" class="entry-select" aria-labelledby="${labelId}" aria-haspopup="dialog">
        <span data-selection>${body}</span>${icon(ui, "search", 16)}
      </button>
    </div>`;
}

function accountDescription(ui, row) {
  if (row.salesmanId) return "Salesman · سیلز مین";
  if (!ui.demo.can("accounting", "financial") || row.balance == null) return row.accountType || "";
  const value = row.balance < 0 ? negativeMoney(ui, row.balance) : ui.money(row.balance);
  return row.balance ? `${value} ${row.balance < 0 ? "Cr" : "Dr"}` : value;
}

function rowsFor(ui, collection, current) {
  if (!collection) return [];
  const lists = collection === "ledger" ? ["parties", "cash", "banks"]
    : collection === "settlement" ? ["cash", "banks"] : [collection];
  const rows = collection === "payees" ? ui.demo.paymentPayees() : lists.flatMap(key => ui.demo.lookup(key));
  return rows.filter(row => row.active || String(row.id) === String(current));
}

function openingFields(ui, type, record, step) {
  if (type === "Inventory") {
    return [
      lookupControl(ui, "Item", "itemId", record.itemId, rowsFor(ui, "items", record.itemId), { required: true }),
      lookupControl(ui, "Warehouse", "warehouseId", record.warehouseId, rowsFor(ui, "warehouses", record.warehouseId), { required: true }),
      entryField(ui, "Opening quantity", "quantity", record.quantity ?? "", { type: "number", step: stockStep, min: stockStep, required: true }),
      entryField(ui, "Opening rate", "rate", record.rate ?? "", { type: "number", step: stockStep, moneyInput: true, required: true })
    ].join("");
  }
  return [
    lookupControl(ui, `${type} account`, "accountId", record.accountId, rowsFor(ui, openingLists[type], record.accountId), { required: true }),
    field("Balance side", `<select name="openingType" data-enter required>${optionList(
      ["Debit", "Credit"].map(value => ({ id: value, name: value })),
      record.openingType ? (String(record.openingType).toLowerCase() === "credit" ? "Credit" : "Debit") : (type === "Supplier" ? "Credit" : "Debit"), ui
    )}</select>`, { required: true }),
    entryField(ui, "Opening amount", "amount", record.amount ?? "", { type: "number", step, min: step, moneyInput: true, required: true })
  ].join("");
}

function journalFields(ui, kind, record, step) {
  const lookup = (label, name, collection, { required = true, placeholder } = {}) => lookupControl(
    ui, label, name, record[name], rowsFor(ui, collection, record[name]), { required, placeholder }
  );
  const amount = entryField(ui, "Amount", "amount", record.amount ?? "", { type: "number", step, min: step, moneyInput: true, required: true });
  const reference = entryField(ui, "Reference number", "reference", record.reference);
  const payment = kind === "payment";
  switch (kind) {
    case "receipt":
    case "payment":
      return `${lookup(payment ? "Paid to" : "Received from", "partyId", payment ? "payees" : "parties", {
        placeholder: payment ? "Search party or salesman accounts" : "Search party accounts"
      })}${amount}
        ${lookup("Cash or bank account", "cashId", "settlement", { placeholder: "Select cash / bank" })}
        ${lookup("Payment method", "methodId", "methods", { placeholder: "Select method" })}${reference}${noteField(ui, record.narration)}${previewPanel(kind, record)}`;
    case "journal":
      return `${lookup("Debit account", "debitId", "ledger")}${lookup("Credit account", "creditId", "ledger")}${amount}${reference}${noteField(ui, record.narration)}`;
    case "transfer":
      return `${lookup("From account", "fromId", "settlement")}${lookup("To account", "toId", "settlement")}${amount}
        ${lookup("Payment method", "methodId", "methods", { required: false })}${reference}${noteField(ui, record.narration)}`;
    case "opening": {
      const type = openingTypes.find(value => value.toLowerCase() === String(record.openingKind).toLowerCase()) || "Party";
      return `${field("Opening balance for", `<select name="openingKind" data-enter required>${optionList(
        openingTypes.map(value => ({ id: value, name: value })), type, ui
      )}</select>`, { required: true })}<div class="entry-subfields" data-opening-fields>${openingFields(ui, type, record, step)}</div>
      ${noteField(ui, record.narration)}`;
    }
    default:
      return "";
  }
}

function documentParty(ui, record) {
  if (record.party) return { name: record.party, urdu: record.partyUr || "" };
  const id = record.partyId || record.accountId || record.debitId || record.fromId;
  if (!id) return null;
  if (record.printNames) return record.printNames[id];
  return rowsFor(ui, "ledger", id).find(row => String(row.id) === String(id));
}

function statusMarkup(record) {
  const cancelled = record.status === "cancelled";
  return `<span class="chip entry-status ${cancelled ? "entry-status-gray" : "entry-status-green"}">${cancelled ? "Cancelled" : "Posted"}</span>`;
}

function voucherLineMarkup(ui, record) {
  if (!record.voucherLines) return "";
  const labels = record.printNames;
  const payees = labels ? [] : record.kind === "payment" ? ui.demo.paymentPayees() : ui.demo.lookup("parties");
  const accounts = labels ? new Map(Object.entries(labels)) :
    new Map([...payees, ...ui.demo.lookup("cash"), ...ui.demo.lookup("banks")].map(row => [row.id, row]));
  const detailLists = {};
  const name = (id, collection) => {
    if (!id) return "";
    if (labels) return ui.escape(accounts.get(id)?.name || "");
    detailLists[collection] ??= new Map(ui.demo.lookup(collection).map(row => [row.id, row]));
    return ui.escape(detailLists[collection].get(id)?.name || "");
  };
  const account = id => accounts.has(id) ? bilingual(accounts.get(id), ui) : "—";
  const isCash = record.kind === "receipt" || record.kind === "payment";
  const headings = isCash ? [record.kind === "receipt" ? "Received from" : "Paid to", "Cash or bank account", "Payment method"]
    : record.kind === "journal" ? ["Debit account", "Credit account"]
      : record.kind === "transfer" ? ["From account", "To account", "Payment method"] : ["Account or item", "Opening details"];
  const cells = line => {
    if (isCash) return [account(line.partyId), account(line.cashId), name(line.methodId, "methods")];
    if (record.kind === "journal") return [account(line.debitId), account(line.creditId)];
    if (record.kind === "transfer") return [account(line.fromId), account(line.toId), name(line.methodId, "methods")];
    if (String(line.openingKind).toLowerCase() === "inventory") {
      return [name(line.itemId, "items"), `${name(line.warehouseId, "warehouses")} · ${ui.escape(line.quantity)} × ${ui.escape(ui.money(line.rate, record.precision))}`];
    }
    const side = String(line.openingType).toLowerCase() === "credit" ? "Credit" : "Debit";
    return [account(line.accountId || line.partyId || line.cashId), ui.escape(`${line.openingKind} · ${side}`)];
  };
  return `<div class="table-wrap"><table class="data-table entry-table entry-document-lines">
    <thead><tr>${headings.map(heading => `<th scope="col">${heading}</th>`).join("")}
      <th scope="col">Reference / narration</th><th scope="col">Amount</th></tr></thead>
    <tbody>${record.voucherLines.map(line => `<tr>${cells(line).map(cell => `<td>${cell || "—"}</td>`).join("")}
      <td dir="auto">${[line.reference, line.narration].filter(Boolean).map(ui.escape).join("<br>") || "—"}</td>
      <td class="entry-number">${ui.escape(ui.money(line.total, record.precision))}</td></tr>`).join("")}</tbody>
  </table></div>`;
}

const billPageSize = 19;

function documentPages(ui, record, def, options = {}) {
  const party = record.voucherLines ? null : documentParty(ui, record);
  const profile = ui.demo.profile();
  const thermalReceipt = options.thermalReceipt === true;
  const kindName = ui.escape(def.title);
  const money = (value, precision) => {
    const formatted = ui.money(value, precision);
    return ui.escape(thermalReceipt ? formatted.replace(/^[A-Z]{3}\s+/u, "") : formatted);
  };
  const amount = value => money(value, record.precision);
  const rate = value => {
    const decimals = String(value ?? "").split(".")[1]?.length ?? 0;
    return money(value, Math.max(record.precision ?? ui.demo.settings().decimalPrecision ?? 2, decimals));
  };
  const isInventoryDocument = Array.isArray(record.lines);
  const isBreakageDocument = ["breakage-receive", "breakage-dispatch"].includes(record.kind);
  const items = record.printNames ? new Map(Object.entries(record.printNames)) :
    record.lines?.length ? new Map(ui.demo.lookup("items").map(item => [String(item.id), item])) : new Map();
  const hasLineDiscount = record.lines?.some(line => Number(line.discount) > 0);
  const lineRows = record.lines?.map((line, index) => {
    const item = items.get(String(line.itemId));
    return `<tr><td class="entry-line-number"><span>${index + 1}</span></td>
      <td>${item ? bilingual(item, ui) : ui.escape(line.item || line.itemName || "Item")}</td>
      <td>${ui.escape(line.quantity)}</td><td>${rate(line.rate)}</td>
      ${hasLineDiscount ? `<td class="entry-line-discount-col">${line.discount > 0 ? `${lineDiscountPercentage(line)}%` : "—"}</td>` : ""}
      <td>${amount(line.total ?? (line.quantity * line.rate))}</td></tr>`;
  }) || [];
  const hasDiscount = hasLineDiscount || Number(record.discount) > 0;
  const actualTotal = record.subtotal ?? (record.lines || []).reduce((sum, line) =>
    sum + Number(line.gross ?? Number(line.quantity || 0) * Number(line.rate || 0)), 0);
  const lineDiscountTotal = record.lineDiscount ?? (record.lines || []).reduce((sum, line) => sum + Number(line.discount || 0), 0);
  const totalDiscount = Number(lineDiscountTotal) + Number(record.discount || 0);
  const warehouseField = isInventoryDocument && !thermalReceipt && record.warehouseId != null && record.warehouseId !== ""
    ? (() => {
      const row = record.printNames ? items.get(record.warehouseId) :
        rowsFor(ui, "warehouses", record.warehouseId).find(item => String(item.id) === String(record.warehouseId));
      return `<div><dt>Warehouse</dt><dd>${row ? bilingual(row, ui) : "—"}</dd></div>`;
    })()
    : "";
  const ledgerFields = [
    ["Debit account", record.debitId], ["Credit account", record.creditId], ["Cash or bank account", record.cashId],
    ["From account", record.fromId], ["To account", record.toId], ["Payment method", record.methodId, "methods"],
    ["Warehouse", record.warehouseId, "warehouses"], ["Item", record.itemId, "items"]
  ].filter(([label, id]) => id != null && id !== "" && !(isInventoryDocument && label === "Cash or bank account")
    && !(isInventoryDocument && label === "Warehouse")).map(([label, id, collection = "ledger"]) => {
    const row = record.printNames ? items.get(id) : rowsFor(ui, collection, id).find(item => String(item.id) === String(id));
    return `<div><dt>${label}</dt><dd>${row ? bilingual(row, ui) : "—"}</dd></div>`;
  }).join("");
  const header = `
    <header class="entry-document-header">
      <div><h2>${ui.escape(profile.name || "FM Solutions")}</h2><p>${kindName} ${urdu(def.urdu, ui)}</p></div>
      <div class="entry-document-ref"><strong>${ui.escape(record.number)}</strong>${statusMarkup(record)}</div>
    </header>
    <dl class="entry-details-grid entry-document-meta">
      <div><dt>Date</dt><dd>${ui.escape(ui.date(record.date))}</dd></div>
      ${warehouseField}
      ${party ? `<div><dt>Account</dt><dd>${bilingual(party, ui)}</dd></div>` : ""}
      ${record.reference ? `<div><dt>Reference</dt><dd dir="auto">${ui.escape(record.reference)}</dd></div>` : ""}
      ${record.dueDate && !isInventoryDocument ? `<div><dt>Due date</dt><dd>${ui.escape(ui.date(record.dueDate))}</dd></div>` : ""}
      ${ledgerFields}
      ${record.quantity ? `<div><dt>Quantity</dt><dd>${ui.escape(record.quantity)}</dd></div><div><dt>Rate</dt><dd>${rate(record.rate)}</dd></div>` : ""}
      ${record.openingType ? `<div><dt>Balance side</dt><dd>${ui.escape(record.openingType)}</dd></div>` : ""}
    </dl>
    ${voucherLineMarkup(ui, record)}`;
  const table = rows => rows.length ? `<div class="table-wrap"><table class="data-table entry-table entry-document-lines">
      <thead><tr><th scope="col">No.</th><th scope="col">Item</th><th scope="col">Qty</th><th scope="col">Rate</th>
        ${hasLineDiscount ? `<th scope="col" class="entry-line-discount-col">${isBreakageDocument ? "Commission" : "Discount"} %</th>` : ""}<th scope="col">Total</th></tr></thead>
      <tbody>${rows.join("")}</tbody></table></div>` : "";
  const totals = `
    <div class="entry-document-totals">
        ${thermalReceipt ? `
          ${hasDiscount ? `<div><span>Subtotal</span><strong>${amount(actualTotal)}</strong></div>
            <div><span>Discount</span><strong>-${amount(totalDiscount)}</strong></div>` : ""}
          ${Number(record.tax) > 0 ? `<div><span>Tax</span><strong>${amount(record.tax)}</strong></div>` : ""}
          <div class="entry-counter-total-line"><span>Total (${ui.escape(ui.demo.settings().currency || "PKR")})</span><strong>${amount(record.total ?? record.amount ?? 0)}</strong></div>
          ${Number(record.paid) > 0 && Number(record.paid) < Number(record.total) ? `<div><span>Paid</span><strong>${amount(record.paid)}</strong></div>` : ""}
          ${Number(record.balance) > 0 ? `<div><span>Balance</span><strong>${amount(record.balance)}</strong></div>` : ""}
        ` : isInventoryDocument ? `
        <div class="entry-document-total-secondary"><span class="entry-document-total-label"><strong>Total</strong></span><strong>${amount(actualTotal)}</strong></div>
          ${hasDiscount ? `<div class="entry-document-total-secondary"><span class="entry-document-total-label"><strong>${isBreakageDocument ? "Total commission" : "Total discount"}</strong></span><strong>${amount(totalDiscount)}</strong></div>` : ""}
        ${record.paid > 0 ? `<div><span>${def.returnType ? def.payment : "Paid"}</span><strong>${amount(record.paid)}</strong></div>` : ""}
        <div><span class="entry-document-total-label"><strong>Total bill</strong></span><strong>${amount(record.total ?? record.amount ?? 0)}</strong></div>
      ` : `
        <div><span>Grand total</span><strong>${amount(record.total ?? record.amount ?? 0)}</strong></div>
        ${record.paid > 0 ? `<div><span>Paid</span><strong>${amount(record.paid)}</strong></div>` : ""}
        ${record.balance > 0 ? `<div><span>Balance</span><strong>${amount(record.balance)}</strong></div>` : ""}
      `}
      ${record.change > 0 ? `<div><span>Cash received</span><strong>${amount(record.tendered)}</strong></div>
      <div><span>Change due</span><strong>${amount(record.change)}</strong></div>` : ""}
    </div>
    ${record.narration ? `<p class="entry-document-note"><strong>Narration</strong><br><span dir="auto">${ui.escape(record.narration)}</span></p>` : ""}`;
  if (!isInventoryDocument || thermalReceipt || record.kind === "counter") {
    return [header + table(lineRows) + totals];
  }
  const count = Math.max(1, Math.ceil(lineRows.length / billPageSize));
  return Array.from({length: count}, (_, index) => {
    const start = index * billPageSize;
    return `<section class="invoice-sheet">
      ${header}
      ${count > 1 ? `<div class="invoice-page-number">Page ${index + 1} of ${count}</div>` : ""}
      ${table(lineRows.slice(start, start + billPageSize))}
      ${index === count - 1 ? totals : ""}
    </section>`;
  });
}

function renderDocument(section, kind, ui) {
  const trade = tradeTypes[kind];
  const def = trade || journalTypes[kind];
  const allowed = action => ui.demo.can(section, action, kind);
  const page = makePage(ui, {
    title: def.title, nameUrdu: def.urdu, description: def.description, section: trade ? "Inventory" : "Financial transactions",
    actions: button(ui, "browse", "Saved records", "history", "secondary", "F2") +
      (["receipt", "payment"].includes(kind) && ui.demo.can("reports") ? button(ui, "cash-statement", "Cash statement", "file-text", "secondary") : "")
  });
  if (trade) page.classList.add("entry-inventory-page", `entry-inventory-${kind}`);
  else page.classList.add("entry-financial-page", `entry-financial-${kind}`);
  const entry = document.createElement("div");
  entry.className = "entry-document";
  page.append(entry);
  let editing = null;
  let lastSaved = null;
  let editor = {};
  let drafts;
  const register = ["receipt", "payment"].includes(kind);
  const fromLedger = record => ui.params?.fromLedger && record?.id === ui.params.id;

  const initialRows = record => Array.isArray(record.lines) ? record.lines : [];
  function printMarkup(record, body) {
    const profile = ui.demo.profile();
    const format = ui.demo.settings().invoiceFormat === "compact" ? "compact" : "standard";
    const printClass = kind === "counter"
      ? "entry-print-counter-thermal"
      : `entry-print-${format}${trade ? " entry-print-inventory" : ""}`;
    const contact = [profile.address, profile.phone].filter(Boolean).map(ui.escape).join(" · ");
    const hasLogo = /^data:image\/(?:png|jpe?g|webp);base64,[A-Za-z0-9+/=]+$/.test(profile.logo || "");
    return `<div class="${printClass}">${hasLogo ? `<img class="entry-print-logo" src="${ui.escape(profile.logo)}" alt="">` : ""}
      ${body || documentPages(ui, record, def, { thermalReceipt: kind === "counter" }).join("")}${contact ? `<p class="entry-print-contact">${contact}</p>` : ""}</div>`;
  }

  function print(record, prepared) {
    if (!record || !allowed("print")) return;
    printRecord(prepared || printMarkup(record));
  }

  async function cancel(record, onDone) {
    if (!record || record.status === "cancelled" || !allowed("delete")) return;
    const confirmed = await ui.confirm(`Cancel ${record.number}? This reverses its entries and keeps the voucher in the activity history.`, {
      title: "Cancel transaction", danger: true, confirmLabel: "Cancel transaction", cancelLabel: "Keep transaction"
    });
    if (!confirmed) return;
    try {
      await ui.demo.cancelDocument(record.id, record.updatedAt ?? null);
      if (lastSaved?.id === record.id) lastSaved = ui.demo.browse({kind, id:record.id}).rows[0];
      onDone?.();
      ui.toast(`${record.number} cancelled.`);
    } catch (error) {
      ui.toast(error.message, "error");
    }
  }

  function detail(record, parent) {
    const content = document.createElement("div");
    content.className = "entry-detail";
    const posted = record.status !== "cancelled";
    const thermal = kind === "counter";
    const pages = documentPages(ui, record, def, {thermalReceipt:thermal});
    const prepared = printMarkup(record, pages.join(""));
    content.innerHTML = `
      ${thermal ? `<div class="receipt-preview">${prepared}</div>` : pages[0]}
      ${recordHistory(ui, record)}
      <div class="entry-modal-actions">
        ${posted && allowed("delete") ? button(ui, "remove", "Cancel transaction", "trash", "ghost", "F8") : ""}
        <div>
          ${allowed("print") ? button(ui, "print", "Print", "printer", "print", "F7") : ""}
          ${posted && allowed("edit") ? button(ui, "edit", "Edit transaction", "edit", "primary", "F4") : ""}
        </div>
      </div>`;
    if (pages.length > 1) {
      const pagination = createPagination("Bill", index => {
        content.querySelector(".invoice-sheet").outerHTML = pages[index];
        pagination.update(index, pages.length);
        pagination.root.scrollIntoView({block: "nearest"});
      }, {exactPages: true});
      content.prepend(pagination.root);
      pagination.update(0, pages.length);
    }
    const modal = ui.modal({ title: thermal ? "Counter sale · 80 mm" : "Transaction details", content, wide: !thermal });
    modal.dialog.addEventListener("close", () => {
      if (!page.isConnected || entry.childElementCount) return;
      if (!fromLedger(record) || !ui.returnToLedger()) restoreEditor();
    }, {once:true});
    const actions = {
      remove: () => cancel(record, () => { modal.close(); parent?.render(); }),
      print: () => print(record, prepared),
      edit: async () => {
        if (!posted || !allowed("edit") || !await canReplaceDraft()) return;
        modal.close();
        parent?.close();
        renderEditor(record);
      }
    };
    content.addEventListener("click", event => actions[event.target.closest("[data-action]")?.dataset.action]?.());
    modal.dialog.addEventListener("keydown", event => {
      const action = { F4: "edit", F7: "print", F8: "remove" }[event.key];
      if (!action) return;
      event.preventDefault();
      event.stopPropagation();
      actions[action]();
    });
  }

  function browse() {
    const table = listTable(ui, {
      title: "Search saved transactions", searchPlaceholder: "Search by number, date, reference or party",
      columns: ["Number", "Date", "Account", "Amount", "Status", ""],
      loadPage: (search, page, size, root) => ui.demo.browsePage({kind, search, page, size, printNames:true,
        from: parseDateInput(root.querySelector('[name="date-from"]').value) || '',
        to: parseDateInput(root.querySelector('[name="date-to"]').value) || ''}), value: record => record.id,
      initialQuery: ui.params?.query || "",
      match: (query, record) => findMatch(query, [record.number, record.date, ui.date(record.date), ...voucherLines(record)
        .flatMap(line => [line.reference, line.party, line.partyUr, line.narration])]),
      extraToolbar: `<div class="entry-date-filters" aria-label="Filter saved transactions by date">
        <label class="entry-date-filter"><span>From date</span><input type="text" name="date-from" data-table-filter data-voucher-date-filter inputmode="numeric" maxlength="10" placeholder="DD-MM-YYYY" autocomplete="off"></label>
        <label class="entry-date-filter"><span>To date</span><input type="text" name="date-to" data-table-filter data-voucher-date-filter inputmode="numeric" maxlength="10" placeholder="DD-MM-YYYY" autocomplete="off"></label>
      </div>`,
      extraFilter: (root, record) => {
        const from = root.querySelector('[name="date-from"]').value.trim();
        const to = root.querySelector('[name="date-to"]').value.trim();
        const fromDate = from ? parseDateInput(from) : "";
        const toDate = to ? parseDateInput(to) : "";
        return (!from || (fromDate && record.date >= fromDate))
          && (!to || (toDate && record.date <= toDate))
          && (!fromDate || !toDate || fromDate <= toDate);
      },
      row: record => `
        <td><span class="entry-ref">${ui.escape(record.number)}</span></td>
        <td>${ui.escape(ui.date(record.date))}</td>
        <td>${bilingual(documentParty(ui, record), ui)}</td>
        <td class="entry-number">${ui.escape(ui.money(record.total ?? record.amount ?? 0))}</td>
        <td>${statusMarkup(record)}</td>
        <td><button type="button" class="btn btn-ghost btn-icon entry-open-record" data-view-record aria-label="View transaction">${icon(ui, "chevron-right")}</button></td>`,
      onOpen: record => detail(record, { close: modal.close, render: table.render }),
      empty: "No matching transactions. Saved entries will appear here.",
      pageSize: 8
    });
    table.root.classList.add("entry-list-modal");
    const fromDateInput = table.root.querySelector('[name="date-from"]');
    const toDateInput = table.root.querySelector('[name="date-to"]');
    const normalizeFilterDate = input => {
      const parsed = input.value.trim() ? parseDateInput(input.value) : "";
      if (parsed) input.value = formatDateInput(parsed);
      return parsed;
    };
    const validateDateFilters = () => {
      const fromDate = normalizeFilterDate(fromDateInput);
      const toDate = normalizeFilterDate(toDateInput);
      fromDateInput.setCustomValidity(fromDateInput.value.trim() && !fromDate ? "Enter a valid start date as DD-MM-YYYY or six-digit DDMMYY." : "");
      toDateInput.setCustomValidity(toDateInput.value.trim() && !toDate ? "Enter a valid end date as DD-MM-YYYY or six-digit DDMMYY." : "");
      if (fromDate && toDate && fromDate > toDate) toDateInput.setCustomValidity("End date must be on or after start date.");
      return [fromDateInput, toDateInput].find(input => !input.checkValidity());
    };
    table.root.addEventListener("change", event => {
      if (!event.target.matches("[data-voucher-date-filter]")) return;
      validateDateFilters()?.reportValidity();
    });
    table.root.addEventListener("keydown", event => {
      if (event.key !== "Enter" || event.isComposing || !event.target.matches("[data-voucher-date-filter]")) return;
      event.preventDefault();
      const invalid = validateDateFilters();
      if (invalid) {
        invalid.reportValidity();
        return;
      }
      if (event.target === fromDateInput) toDateInput.focus();
      else {
        table.render();
        toDateInput.focus();
      }
    });
    table.input.setAttribute("autofocus", "");
    const modal = ui.modal({ title: `Saved ${trade ? "inventory transactions" : "vouchers"}`, content: table.root, wide: true });
    modal.dialog.addEventListener("fm:sync", () => table.render());
    modal.dialog.addEventListener("keydown", async event => {
      if (event.key === "F2" || (event.ctrlKey && event.key.toLowerCase() === "f")) {
        event.preventDefault();
        event.stopPropagation();
        table.input.focus();
        table.input.select();
      }
      const record = table.selected();
      if (!record || !["F4", "F7", "F8"].includes(event.key)) return;
      event.preventDefault();
      event.stopPropagation();
      if (event.key === "F7") print(record);
      if (event.key === "F8") cancel(record, table.render);
      if (event.key === "F4" && allowed("edit") && record.status === "posted" && await canReplaceDraft()) {
        modal.close();
        renderEditor(record);
      }
    });
  }

  function renderEditor(existing = null, payeeId, draft = null, stale = false) {
    editing = existing;
    editor = {};
    ui.setDirty?.(false);
    if (!allowed(existing ? "edit" : "add")) {
      entry.innerHTML = `<div class="card empty entry-readonly"><p>Browse saved transactions for this section.</p>${button(ui, "browse", "Browse records", "history")}</div>`;
      return;
    }

    const record = draft || existing || {};
    const settings = ui.demo.settings();
    const precision = Math.max(0, Math.min(4, Number(existing?.precision ?? settings.decimalPrecision ?? 2)));
    const step = 1 / (10 ** precision);
    const walkIn = kind === "counter" || kind === "sale-return";
    const form = document.createElement("form");
    form.autocomplete = "off";
    form.className = register ? "entry-posting register-form" : "entry-posting";
    form.noValidate = !trade;
    const number = record.number || ui.demo.nextNumber(kind);
    const date = record.date || workingDate(ui);
    let submitting = false;

    const warehouses = trade ? rowsFor(ui, "warehouses", record.warehouseId) : [];
    const currentWarehouse = record.warehouseId || warehouses[0]?.id;
    const currentCash = trade ? record.cashId || rowsFor(ui, "settlement")[0]?.id : null;
    const receiptCash = kind === "receipt" ? rowsFor(ui, "cash")[0] : null;
    const cashMethod = register ? rowsFor(ui, "methods").find(row => row.name.trim().toLowerCase() === "cash") : null;
    const lookup = (label, name, collection, value, options = {}) => lookupControl(
      ui, label, name, value, rowsFor(ui, collection, value), options
    );
    const tradeHeader = trade ? [
      lookup(trade.partyLabel, "partyId", trade.party, record.partyId, { required: !walkIn, placeholder: walkIn ? "Walk-in customer" : "Search party accounts", title: trade.party === "suppliers" ? "Supplier accounts" : "Party accounts" }),
      warehouses.length === 1 && warehouses[0].id === currentWarehouse && warehouses[0].active
        ? `<input type="hidden" name="warehouseId" value="${ui.escape(currentWarehouse)}">`
        : lookup("Warehouse", "warehouseId", "warehouses", currentWarehouse, { required: true }),
      kind === "sale" ? entryField(ui, "Payment terms (days)", "terms", record.terms === null ? "" : record.terms ?? settings.paymentTerms ?? 30, { type: "number", step: 1, max: 3650 }) : "",
      trade.returnType ? entryField(ui, `${trade.returnType} reference`, "reference", record.reference, { hint: "Enter the original invoice number if available." })
        : entryField(ui, "Reference number", "reference", record.reference)
    ].join("") : "";
    const lineTable = trade ? `
      <section class="card entry-form-card entry-line-card">
        <header class="entry-form-card-header"><div><h2>Items</h2><small class="muted">${warehouses.length === 1 ? ui.escape(warehouses[0].name) : ""}</small></div>
          ${trade.damaged ? "" : '<label class="discount-toggle"><input type="checkbox" data-discounts> Discounts</label>'}
          ${button(ui, "line-add", "Add line", "plus", "secondary")}</header>
        <div class="table-wrap"><table class="data-table entry-table entry-lines">
          <thead><tr><th scope="col">SR</th><th scope="col">Item</th><th scope="col">Quantity</th><th scope="col">Rate</th>
            <th scope="col">${trade.damaged ? "Commission" : "Discount"} %</th><th scope="col">Value</th><th scope="col">${trade.damaged ? "After commission" : "Discounted total"}</th>
            <th scope="col"><span class="entry-visually-hidden">Remove line</span></th></tr></thead>
          <tbody data-lines></tbody></table></div>
      </section>` : `
      <section class="card entry-form-card entry-line-card">
        <header class="entry-form-card-header"><div><h2>${register ? "Roznamcha" : "Voucher lines"}</h2></div>
          ${button(ui, "line-add", "Add line", "plus", "secondary")}</header>
        ${register ? '<div data-register-check class="register-check"></div><div class="register-head"><span>#</span><span>Party / Account</span><span>Amount</span><span>Cash / Bank</span><span>Method</span><span>Reference</span><span>Narration</span></div>' : ''}
        <div class="entry-voucher-lines" data-lines></div>
      </section>`;
    const totals = trade ? `
      <section class="card entry-form-card entry-totals-card">
        <div class="entry-form-grid form-grid entry-settlement">
          ${trade.payment ? lookup("Cash or bank account", "cashId", "settlement", currentCash) : ""}
          ${trade.payment ? entryField(ui, trade.payment, "paid", record.tendered ?? record.paid ?? 0, { type: "number", min: 0, step, moneyInput: true }) : ""}
          ${trade.payment ? previewPanel(kind) : ""}
          ${noteField(ui, record.narration)}
          <p class="inline-error entry-field-wide" data-calculation-error role="alert" hidden></p>
        </div>
        <div class="entry-totals">
          <div><span>Subtotal</span><strong data-total="subtotal"></strong></div>
          ${trade.damaged ? `<div><span>Total commission</span><strong data-total="totalDiscount"></strong></div>` : `<div><label class="entry-totals-input"><span>Invoice discount</span>${textInput("discount", formatGroupedNumber(record.discount ?? 0), ui, `type="text" data-money-input data-money-min="0" data-money-step="${step}" data-enter inputmode="decimal"`)}</label></div>
            <div><span>Total discount</span><strong data-total="totalDiscount"></strong></div>`}
          <div class="entry-grand-total"><span>Grand total</span><strong data-total="total"></strong></div>
          ${trade.payment || kind === "sale" ? '<div><span data-balance-label>Remaining balance</span><strong data-total="balance"></strong></div>' : ""}
        </div>
      </section>` : "";
    form.innerHTML = `
      <section class="card entry-form-card">
        <header class="entry-form-card-header">
          <div><h2>${existing ? "Edit transaction" : trade ? "Invoice details" : "Voucher details"}</h2>
            ${existing ? `<p class="muted">Editing ${ui.escape(existing.number)}</p>${recordHistory(ui, existing)}` : ""}</div>
        </header>
        <div class="entry-tools">
          <span data-working></span>
          <button type="button" class="btn btn-secondary" data-action="working">Use this date for new entries</button>
          <button type="button" class="btn btn-ghost" data-action="today">Today</button>
          ${kind === "payment" ? '<button type="button" class="btn btn-secondary" data-action="expense">Quick expense</button>' : ""}
          <small role="status" data-draft-status></small>
          ${drafts.enabled ? '<button type="button" class="btn btn-secondary" data-action="draft" disabled>Save draft &amp; close</button>' : ""}
        </div>
        <div class="entry-form-grid form-grid entry-document-fields">
          ${entryField(ui, trade ? "Invoice number" : "Voucher number", "number", number, { readOnly: true })}
          ${entryField(ui, "Date", "date", formatEntryDate(date), { type: "date", required: true })}
          ${tradeHeader}
        </div>
        <div class="entry-existing" data-existing hidden></div>
      </section>
      ${lineTable}${totals}
      ${kind === "opening" ? '<p class="inline-error" data-opening-preview-error role="alert" hidden></p>' : ""}
      <p class="inline-error entry-posting-error" role="alert" hidden></p>
      <div class="entry-form-actions">
        ${existing ? button(ui, "add", "Cancel edit", "arrow-left", "ghost") : allowed("add") ? button(ui, "add", "New entry", "plus", "ghost", "F3") : ""}
        ${!trade ? `<section class="entry-voucher-summary entry-totals">
          ${kind === "journal" ? '<div><span>Debit</span><strong data-total="debit"></strong></div><div><span>Credit</span><strong data-total="credit"></strong></div>' : ""}
          <div class="entry-grand-total"><span>Voucher total</span><strong data-total="total"></strong></div>
        </section>` : ""}
        <div>
          ${allowed("print") ? button(ui, "save-print", "Save and print", "printer", "print") : ""}
          ${button(ui, "save", existing ? "Save changes" : (trade ? "Save invoice" : "Save voucher"), "check", "primary", "F6")}
        </div>
      </div>`;
    entry.replaceChildren(form);

    const get = name => form.elements.namedItem(name);
    const normalizeDateInput = input => {
      const parsed = parseEntryDate(input.value);
      if (parsed) input.value = formatEntryDate(parsed);
      input.setCustomValidity(entryDateError(input.value, ui.today()));
    };
    normalizeDateInput(get("date"));
    const lines = form.querySelector("[data-lines]");
    const errorLine = form.querySelector(".entry-posting-error");
    const selectLines = () => [...lines.children];
    const updateParty = partyPreview(ui, form, kind, existing?.id);
    const compare = register && registerCheck(ui, form, kind, existing?.id, precision);
    const rates = ["sale","counter","purchase"].includes(kind) && rateHints(ui, form, kind, existing?.id);
    const discounts = form.querySelector("[data-discounts]");
    function showDiscounts() {
      if (!discounts) return;
      const used = [get("discount"), ...form.querySelectorAll('[data-line-input="discountPercent"]')]
        .some(input => !input.validity.valid || Number(parseGroupedNumber(input.value)) !== 0);
      if (used) discounts.checked = true;
      discounts.disabled = used;
      form.classList.toggle("no-discounts", !discounts.checked);
    }
    const working = form.querySelector("[data-working]");
    const notice = form.querySelector("[data-existing]");
    let existingVoucher;
    let checked;
    function checkDay() {
      const day = parseEntryDate(get("date").value);
      const selected = workingDate(ui);
      working.textContent = `Working date  ${formatDateInput(selected)}`;
      working.classList.toggle("past", selected !== ui.today());
      const key = [day, ui.demo.revision()].join("/");
      if (checked === key) return;
      checked = key;
      notice.hidden = true;
      existingVoucher = null;
      if (trade || existing || !day || day > ui.today()) return;
      existingVoucher = ui.demo.browse({kind, from:day, to:day, postedOnly:true, size:1}).rows[0];
      if (existingVoucher) {
        notice.hidden = false;
        notice.innerHTML = `${ui.escape(existingVoucher.number)} already exists for ${formatDateInput(day)}.
          ${allowed("edit") ? button(ui, "append", "Open and add lines", "plus") : "Ask a user with edit access to add lines."}`;
      }
    }
    function appendVoucher() {
      if (!existingVoucher || !allowed("edit")) return;
      const lines = voucherRows().map(rowValues);
      renderEditor(existingVoucher, null, lines.length ? {
        ...existingVoucher, voucherLines: [...voucherLines(existingVoucher), ...lines]
      } : null);
      editor.form.querySelector("[data-lines] > :last-child [data-enter]")?.focus();
    }
    function setWorking(day) {
      if (!day || day > ui.today()) return get("date").reportValidity();
      workingDate(ui, day);
      if (!existing) {
        get("date").value = formatDateInput(day);
        normalizeDateInput(get("date"));
        if (editor.original) {
          const original = JSON.parse(editor.original);
          original[0] = get("date").value;
          editor.original = JSON.stringify(original);
        }
      }
      checkDay();
      updateTotals();
      trackDraft();
      ui.toast(`New entries will use ${formatDateInput(day)} until you change it or sign out.`);
    }
    function expense() {
      normalizeDateInput(get("date"));
      if (!get("date").reportValidity()) return;
      checkDay();
      if (existingVoucher && !allowed("edit")) return ui.toast("Edit access is required to add to today's payment voucher.", "error");
      quickExpense(ui, step, parseEntryDate(get("date").value), line => {
        if (existingVoucher && allowed("edit")) appendVoucher();
        editor.addExpense(line);
      });
    }
    const lineStart = trade ? "[data-line-item]" : "[data-enter]";
    const sources = {
      partyId: trade?.party || (kind === "payment" ? "payees" : "parties"), cashId: "settlement", methodId: "methods",
      debitId: "ledger", creditId: "ledger", fromId: "settlement", toId: "settlement",
      warehouseId: "warehouses", itemId: "items"
    };

    function setSelection(control, row) {
      const input = control.querySelector("input");
      input.value = row.id;
      control.title = [row.name, row.urdu].filter(Boolean).join(" · ");
      control.querySelector("[data-selection]").innerHTML = bilingual(row, ui);
      const button = control.querySelector("button");
      if (button.hasAttribute("aria-invalid")) {
        button.removeAttribute("aria-invalid");
        errors(errorLine, "");
      }
    }

    function pick(control) {
      const name = control.dataset.picker;
      const wrapper = control.closest("[data-lookup]");
      const input = wrapper.querySelector("input");
      const rowFields = control.closest("[data-voucher-line]");
      const source = name === "accountId" ? openingLists[rowFields.querySelector('[name="openingKind"]').value] : sources[name];
      const options = rowsFor(ui, source, input.value);
      if (walkIn && name === "partyId") {
        options.unshift({ id: "", code: "—", name: "Walk-in customer", urdu: "کاؤنٹر خریدار" });
      }
      if (kind === "transfer" && name === "methodId") {
        options.unshift({ id: "", code: "—", name: "None" });
      }
      setupPicker(ui, {
        title: control.dataset.title,
        origin: control, current: input.value, items: options,
        hint: row => row.salesmanId ? "Salesman سیلز مین" : row.barcode || row.phone,
        describe: row => source === "items" ? `${row.stock ?? 0} in stock` : accountDescription(ui, row),
        select: row => {
          setSelection(wrapper, row);
          if (register && name === "cashId") {
            const method = rowFields.querySelector('[data-lookup="methodId"]');
            if (row.accountType === "Cash" && cashMethod) setSelection(method, cashMethod);
            else if (method.querySelector("input").value === cashMethod?.id) {
              method.querySelector("input").value = "";
              method.removeAttribute("title");
              method.querySelector("[data-selection]").textContent = "Select method";
            }
          }
          if (name === "partyId" && kind === "sale") get("terms").value = row.paymentTerms ?? "";
          if (kind === "opening" && name === "itemId") {
            rowFields.querySelector('[name="rate"]').value = formatGroupedNumber(row.purchasePrice || 0);
          }
          if (kind === "receipt" && name === "partyId") rowFields.querySelector('[name="reference"]').value = "";
          updateTotals();
          trackDraft();
        },
        next: () => {
          if (name === "partyId" && kind === "sale") return selectLines()[0]?.querySelector("[data-line-item]");
          const controls = tabFields(form);
          return controls[controls.indexOf(control) + 1] || control;
        }
      });
    }

    function lineRows() {
      return selectLines().map(row => {
        const value = name => row.querySelector(`[data-line-input="${name}"]`)?.value ?? "";
        const quantity = Number(value("quantity"));
        const rate = Number(parseGroupedNumber(value("rate")));
        const percent = Number(parseGroupedNumber(value("discountPercent")));
        return {
          itemId: row.dataset.itemId || "",
          quantity, rate,
          discount: lineDiscountAmount(quantity, rate, percent, precision),
          tax: Number(row.dataset.tax || 0),
        };
      }).filter(row => row.itemId);
    }

    const rowValues = row => Object.fromEntries([...row.querySelectorAll("[name]")].map(input => [
      input.name, input.matches("[data-money-input]") ? parseGroupedNumber(input.value) : input.value
    ]));
    const emptyVoucherRow = row => !row.hasAttribute("data-saved-line") &&
      ![...row.querySelectorAll('input[type="number"]')].some(input => input.validity.badInput) &&
      JSON.stringify(rowValues(row)) === row.dataset.initialValues;
    const voucherRows = () => selectLines().filter(row => !emptyVoucherRow(row));

    function setTotal(name, value) {
      const target = form.querySelector(`[data-total="${name}"]`);
      if (target) target.textContent = ui.money(value || 0, precision);
    }

    let openingPreview;
    function updateOpeningTotal(lines, otherUnits) {
      const date = parseEntryDate(get("date").value);
      const warning = form.querySelector("[data-opening-preview-error]");
      if (!date || !lines.length) {
        clearTimeout(openingPreview?.timer);
        openingPreview = null;
        errors(warning, "");
        setTotal("total", otherUnits / 10000);
        return;
      }

      const draft = { date, id: existing?.id, lines };
      const key = JSON.stringify([ui.demo.revision(), draft]);
      if (openingPreview?.key === key) {
        openingPreview.otherUnits = otherUnits;
        if (openingPreview.inventoryUnits !== undefined) {
          setTotal("total", (openingPreview.inventoryUnits + otherUnits) / 10000);
        }
        return;
      }

      clearTimeout(openingPreview?.timer);
      const pending = { key, otherUnits };
      openingPreview = pending;
      const target = form.querySelector('[data-total="total"]');
      target.textContent = "Calculating…";
      errors(warning, "");
      pending.timer = setTimeout(async () => {
        if (!form.isConnected || openingPreview !== pending) return;
        try {
          pending.inventoryUnits = Math.round(await ui.demo.previewOpening(draft) * 10000);
          if (form.isConnected && openingPreview === pending) {
            setTotal("total", (pending.inventoryUnits + pending.otherUnits) / 10000);
          }
        } catch (error) {
          if (!form.isConnected || openingPreview !== pending) return;
          openingPreview = null;
          target.textContent = "—";
          errors(warning, error.message);
        }
      }, 120);
    }

    function updateTotals() {
      if (!trade) {
        updateParty();
        const inventory = [];
        const units = voucherRows().reduce((sum, row) => {
          const values = rowValues(row);
          if (kind === "opening" && values.openingKind === "Inventory") {
            const { itemId, warehouseId, quantity, rate } = values;
            if (itemId && warehouseId && Number(quantity) > 0 && rate !== "") {
              inventory.push({ itemId, warehouseId, quantity, rate });
            }
            return sum;
          }
          try {
            return sum + Math.round(voucherLineTotal(kind, values, precision) * 10000);
          } catch {
            return sum;
          }
        }, 0);
        if (kind === "opening") {
          updateOpeningTotal(inventory, units);
          return;
        }
        for (const name of ["total", "debit", "credit"]) setTotal(name, units / 10000);
        if (compare) compare(units);
        return;
      }
      showDiscounts();
      if (rates) rates();
      let sums;
      let problem = "";
      try {
        sums = calculateDocumentTotals({ lines: lineRows(), discount: Number(parseGroupedNumber(get("discount")?.value || 0)) }, precision);
      } catch (error) {
        problem = error.message;
        sums = { subtotal: 0, lineDiscount: 0, discount: 0, tax: 0, total: 0, lines: [] };
      }
      const paidControl = get("paid");
      if (kind === "counter" && !paidControl.dataset.manual && !problem) {
        paidControl.value = formatGroupedNumber(sums.total.toFixed(precision));
      }
      const remaining = sums.total - Number(parseGroupedNumber(paidControl?.value || 0));
      const changeDue = kind === "counter" && !problem && remaining < 0;
      const overpaid = kind !== "counter" && !problem && remaining < 0;
      updateParty(Math.max(0, remaining));
      if (overpaid) {
        const [payment, documentType] = trade.returnType ? ["refund", "return"] : ["payment", "invoice"];
        problem = `The ${payment} amount exceeds the ${documentType} total. Enter ${ui.money(sums.total, precision)} or less.`;
      }
      errors(form.querySelector("[data-calculation-error]"), problem);
      for (const name of ["subtotal", "total"]) setTotal(name, sums[name]);
      setTotal("totalDiscount", sums.lineDiscount + sums.discount);
      const balanceLabel = form.querySelector("[data-balance-label]");
      if (balanceLabel) {
        balanceLabel.textContent = changeDue ? "Change due · واپسی" : overpaid ? (trade.returnType ? "Excess refund" : "Overpayment") : "Remaining balance";
        balanceLabel.parentElement.classList.toggle("entry-change", changeDue);
        setTotal("balance", Math.abs(remaining));
      }
      let index = 0;
      for (const row of selectLines()) {
        const totalCell = row.querySelector("[data-line-total]");
        if (row.dataset.itemId) {
          const line = sums.lines[index];
          row.querySelector("[data-line-value]").textContent = ui.money(line?.gross || 0);
          totalCell.textContent = ui.money((line?.netAfterDiscount || 0) + (line?.taxAmount || 0));
          const discount = row.querySelector("[data-line-discount]");
          if (discount) {
            const amount = sums.lines[index]?.discount || 0;
            discount.textContent = amount > 0 ? `${ui.money(amount)} ${trade.damaged ? "commission" : "discount"}` : "";
            discount.hidden = amount <= 0;
          }
          index += 1;
        } else {
          row.querySelector("[data-line-value]").textContent = "—";
          totalCell.textContent = "—";
          const discount = row.querySelector("[data-line-discount]");
          if (discount) {
            discount.textContent = "";
            discount.hidden = true;
          }
        }
      }
      return !problem;
    }

    function addLine(line = {}, focus = false) {
      if (!trade) {
        const row = document.createElement("div");
        row.className = "entry-voucher-line";
        row.setAttribute("data-voucher-line", "");
        row.toggleAttribute("data-saved-line", Boolean(line.total != null || Object.keys(line).length));
        if (receiptCash && !row.hasAttribute("data-saved-line")) {
          line = {cashId:receiptCash.id, methodId:cashMethod?.id};
        }
        row.innerHTML = `<div class="entry-form-grid form-grid">${journalFields(ui, kind, line, step)}</div>
          <button type="button" class="btn btn-ghost btn-icon" data-action="line-remove" aria-label="Remove voucher line">${icon(ui, "x", 16)}</button>`;
        row.dataset.initialValues = JSON.stringify(rowValues(row));
        lines.append(row);
        if (focus) row.querySelector(lineStart).focus();
        return row;
      }
      const item = rowsFor(ui, "items", line.itemId).find(row => String(row.id) === String(line.itemId));
      const selected = Boolean(line.itemId);
      const row = document.createElement("tr");
      row.dataset.itemId = line.itemId || "";
      row.dataset.tax = String(line.tax ?? 0);
      const label = item ? bilingual(item, ui) : '<span class="muted">Search items</span>';
      const valueInput = (key, placeholder, step, min = 0, max, required = false) => {
        const money = key === "rate" || key === "discountPercent";
        const rawValue = key === "discountPercent" ? line.discountPercent ?? lineDiscountPercentage(line, 12) : line[key] ?? "";
        const value = money ? formatGroupedNumber(rawValue) : rawValue;
        const constraints = money
          ? `data-money-input data-money-min="${min}" data-money-step="${key === "discountPercent" ? "any" : step}" ${max != null ? `data-money-max="${max}"` : ""}`
          : `min="${min}" step="${step}" ${max != null ? `max="${max}"` : ""}`;
        return `<input type="${money ? "text" : "number"}" inputmode="decimal" ${constraints} data-enter data-line-input="${key}" aria-label="${placeholder}" ${required ? "required" : ""} ${selected ? "" : "disabled"}
          value="${ui.escape(value)}" placeholder="${placeholder === "Quantity" ? "0" : "0.00"}">`;
      };
      row.innerHTML = `<td class="entry-line-number"><span data-line-number></span></td>
        <td><button type="button" class="entry-select" data-enter data-line-item aria-label="Select item" aria-haspopup="dialog"><span data-selection>${label}</span>${icon(ui, "search", 16)}</button>
          <small data-rate-info hidden></small></td>
        <td>${valueInput("quantity", "Quantity", stockStep, stockStep, null, true)}</td>
        <td>${valueInput("rate", "Rate", stockStep, 0, null, true)}</td>
        <td>${valueInput("discountPercent", trade.damaged ? "Commission %" : "Discount %", 0.01, 0, 100)}<small class="entry-line-discount" data-line-discount hidden></small></td>
        <td class="entry-line-amount" data-line-value>—</td>
        <td class="entry-line-amount" data-line-total>—</td>
        <td><button type="button" class="btn btn-ghost btn-icon" data-action="line-remove" aria-label="Remove item line" ${selected ? "" : "disabled"}>${icon(ui, "x", 16)}</button></td>`;
      lines.append(row);
      updateLineNumbers();
      if (focus) row.querySelector("[data-line-item]").focus();
      return row;
    }

    function updateLineNumbers() {
      if (!trade) return;
      selectLines().forEach((row, index) => {
        row.querySelector("[data-line-number]").textContent = String(index + 1);
      });
    }

    function nextLine(row) {
      let next = row.nextElementSibling;
      if (!next) {
        next = addLine();
        if (!trade) feedbackSound("success");
      }
      const start = next.querySelector(lineStart);
      start.focus();
      requestAnimationFrame(() => {
        if (!next.isConnected || !next.contains(document.activeElement)) return;
        if (register) return next.scrollIntoView({block:"nearest"});
        const headerBottom = form.closest(".workspace-main")?.querySelector(".workspace-header")?.getBoundingClientRect().bottom ?? 0;
        const scrollBy = next.getBoundingClientRect().top - headerBottom - 12;
        if (scrollBy > 0) window.scrollBy({ top: scrollBy, behavior: "auto" });
      });
    }

    function moveLineFocus(event) {
      if (trade && (event.key === "ArrowLeft" || event.key === "ArrowRight")) {
        const control = event.target.closest("[data-line-item], [data-line-input]");
        const row = control?.closest("tr");
        if (!control || !row || !lines.contains(row)) return false;
        const controls = [...row.querySelectorAll("[data-line-item], [data-line-input]")].filter(input => !input.disabled);
        const index = controls.indexOf(control);
        const target = controls[index + (event.key === "ArrowRight" ? 1 : -1)];
        if (!target) return false;
        event.preventDefault();
        target.focus();
        return true;
      }
      if (!trade && (event.key === "ArrowLeft" || event.key === "ArrowRight")) {
        const control = event.target.closest("[data-picker], [data-enter]");
        const row = control?.closest("[data-voucher-line]");
        if (!control || !row || !lines.contains(row)) return false;
        if (control.matches("input:not([type='number']):not([type='hidden']), textarea")) {
          const start = control.selectionStart;
          const end = control.selectionEnd;
          const atBoundary = event.key === "ArrowLeft" ? start === 0 : end === control.value.length;
          if (!atBoundary) return false;
        }
        const controls = [...row.querySelectorAll("[data-picker], [data-enter]")].filter(input => !input.disabled);
        const index = controls.indexOf(control);
        const target = controls[index + (event.key === "ArrowRight" ? 1 : -1)];
        if (!target) return false;
        event.preventDefault();
        target.focus();
        if (target.matches("input:not([type='number']):not([type='hidden']), textarea")) target.select();
        return true;
      }
      const direction = event.key === "ArrowUp" ? -1 : event.key === "ArrowDown" ? 1 : 0;
      if (!direction) return false;
      const control = event.target.closest("[data-line-item], [data-line-input], [data-picker], [data-enter]");
      if (!control) return false;
      const row = control.closest("tr, [data-voucher-line]");
      if (!row || !lines.contains(row)) return false;
      if (!trade && !register) {
        const current = control.getBoundingClientRect();
        const currentCenterX = current.left + current.width / 2;
        const currentCenterY = current.top + current.height / 2;
        const candidates = [...row.querySelectorAll("[data-picker], [data-enter]")]
          .filter(candidate => candidate !== control && !candidate.disabled)
          .map(candidate => {
            const rect = candidate.getBoundingClientRect();
            return { candidate, rect, centerY: rect.top + rect.height / 2 };
          })
          .filter(({ centerY }) => direction < 0 ? centerY < currentCenterY - 2 : centerY > currentCenterY + 2)
          .sort((left, right) => {
            const distanceX = rect => currentCenterX < rect.left ? rect.left - currentCenterX
              : currentCenterX > rect.right ? currentCenterX - rect.right : 0;
            const horizontal = distanceX(left.rect) - distanceX(right.rect);
            if (horizontal) return horizontal;
            const vertical = Math.abs(left.centerY - currentCenterY) - Math.abs(right.centerY - currentCenterY);
            return vertical || distanceX(left.rect) - distanceX(right.rect);
          });
        if (candidates.length) {
          event.preventDefault();
          candidates[0].candidate.focus();
          return true;
        }
      }
      const adjacent = direction < 0 ? row.previousElementSibling : row.nextElementSibling;
      if (!adjacent) return false;

      let target;
      if (trade) {
        target = control.hasAttribute("data-line-item")
          ? adjacent.querySelector("[data-line-item]")
          : [...adjacent.querySelectorAll("[data-line-input]")].find(input => input.dataset.lineInput === control.dataset.lineInput);
      } else if (control.dataset.picker) {
        target = [...adjacent.querySelectorAll("[data-picker]")].find(input => input.dataset.picker === control.dataset.picker);
      } else if (control.name) {
        target = [...adjacent.querySelectorAll("[data-enter]")].find(input => input.name === control.name);
      }
      if (!target || target.disabled) return false;
      event.preventDefault();
      target.focus();
      return true;
    }

    function pickItem(control) {
      const row = control.closest("tr");
      const candidates = rowsFor(ui, "items", row.dataset.itemId);
      const quantity = row.querySelector('[data-line-input="quantity"]');
      const rate = row.querySelector('[data-line-input="rate"]');
      setupPicker(ui, {
        title: "Item list", nameUrdu: "اشیاء کی فہرست", origin: control, current: row.dataset.itemId, items: candidates,
        hint: item => item.barcode,
        describe: item => {
          const warehouse = get("warehouseId").value;
          const damaged = Boolean(trade.damaged);
          const stock = warehouse && ui.demo.stockFor
            ? ui.demo.stockFor(item.id, warehouse, damaged)
            : item.stock;
          return `${stock ?? 0} ${damaged ? "damaged" : "in stock"}`;
        },
        meta: item => ui.money(item[`${trade.rate}Price`] ?? 0),
        select: item => {
          const changed = row.dataset.itemId !== String(item.id);
          row.dataset.itemId = item.id;
          control.querySelector("[data-selection]").innerHTML = bilingual(item, ui);
          for (const input of row.querySelectorAll("[data-line-input], [data-action='line-remove']")) input.disabled = false;
          if (changed) {
            quantity.value = "1";
            const manual = settings[`${trade.rate}PriceDefault`] === "manual";
            rate.value = manual ? "" : formatGroupedNumber(item[`${trade.rate}Price`] ?? 0);
            row.dataset.tax = "0";
            const discount = row.querySelector('[data-line-input="discountPercent"]');
            if (discount) discount.value = "0";
          }
          updateTotals();
          trackDraft();
          requestAnimationFrame(() => quantity.select());
        },
        next: quantity
      });
    }

    async function save(withPrint = false) {
      if (submitting || stale) return;
      form.querySelector("[data-picker][aria-invalid]")?.removeAttribute("aria-invalid");
      errors(errorLine, "");
      const dateValue = parseEntryDate(get("date").value);
      normalizeDateInput(get("date"));
      const data = { date: dateValue, printNames: true };
      if (existing) Object.assign(data, {id:existing.id, expectedUpdatedAt:existing.updatedAt ?? null});
      function validLookups(container) {
        const missing = [...container.querySelectorAll("[data-required]")].find(wrapper => !wrapper.querySelector("input").value);
        if (!missing) return true;
        const control = missing.querySelector("button");
        control.setAttribute("aria-invalid", "true");
        control.focus();
        errors(errorLine, `Choose ${control.dataset.title.toLowerCase()} before saving.`);
        return false;
      }
      if (trade) {
        if (!form.reportValidity() || !updateTotals() || !validLookups(form)) return;
        for (const [key, value] of new FormData(form)) {
          if (key === "date" || key === "number") continue;
          data[key] = key === "terms" && value === "" ? null
            : ["paid", "discount", "terms"].includes(key) ? Number(parseGroupedNumber(value)) : value;
        }
        data.lines = lineRows();
        if (!data.lines.length) {
          errors(errorLine, "Add an item before saving this transaction.");
          selectLines()[0].querySelector("[data-line-item]").focus();
          return;
        }
      } else {
        if (!get("date").reportValidity()) return;
        checkDay();
        if (existingVoucher) {
          if (!allowed("edit")) return errors(errorLine, "This date has a voucher. Edit access is required to add lines.");
          if (await ui.confirm(`Open ${existingVoucher.number} with your new lines? Review the combined voucher and save it with F6.`, {
            title:"Voucher already exists", confirmLabel:"Open and add lines"
          })) appendVoucher();
          return;
        }
        const rows = voucherRows();
        if (!rows.length) {
          errors(errorLine, "Enter at least one voucher line before saving.");
          selectLines()[0].querySelector(lineStart).focus();
          return;
        }
        for (const row of rows) {
          const fields = [...row.querySelectorAll('input:not([type="hidden"]), select, textarea')];
          if (!validLookups(row) || !fields.every(control => control.reportValidity())) return;
        }
        data.voucherLines = rows.map(rowValues);
      }
      submitting = true;
      try {
        const version = await drafts.beforePost();
        if (version) data.draftVersion = version;
        const result = await saveWithWarning(ui, values => ui.demo.saveDocument(kind, values), data);
        if (!result) return;
        lastSaved = result;
        drafts.posted();
        ui.toast(`${lastSaved.number} saved.${result.change ? ' Change due ' + ui.money(result.change) : ''}`);
        if (withPrint) print(lastSaved);
        if (fromLedger(existing)) {
          ui.setDirty(false);
          if (ui.returnToLedger()) { editor = {}; return; }
        }
        renderEditor();
      } catch (error) {
        errors(errorLine, error.message);
      } finally {
        submitting = false;
        if (editor.form === form) trackDraft();
      }
    }

    if (trade) {
      for (const line of initialRows(record)) addLine(line);
      addLine();
      const paid = get("paid");
      if (paid && (draft ? draft.manualPaid : existing && (kind !== "counter" || record.paid !== record.total || record.change > 0))) {
        paid.dataset.manual = "true";
      }
    } else {
      if (existing || draft) {
        for (const line of voucherLines(record)) addLine({ ...line, accountId: line.accountId || (kind === "opening" ? line.partyId || line.cashId : "") });
      }
      const line = addLine();
      if (kind === "payment" && payeeId) {
        const payee = rowsFor(ui, "payees").find(row => row.id === payeeId);
        if (payee) setSelection(line.querySelector('[data-lookup="partyId"]'), payee);
      }
    }
    const handlers = {
      working: () => setWorking(parseEntryDate(get("date").value)),
      today: () => setWorking(ui.today()),
      expense, append: appendVoucher,
      add: () => newEntry(),
      "line-add": () => {
        const available = selectLines().find(row => trade ? !row.dataset.itemId : emptyVoucherRow(row));
        if (available) available.querySelector(lineStart).focus();
        else {
          addLine({}, true);
          if (!trade) feedbackSound("success");
        }
      },
      "line-remove": target => {
        const line = target.closest("tr, [data-voucher-line]");
        const next = line.nextElementSibling || line.previousElementSibling;
        line.remove();
        updateLineNumbers();
        if (!next) addLine({}, true);
        else next.querySelector(lineStart).focus();
        updateTotals();
        trackDraft();
      },
      save: () => save(),
      "save-print": () => save(true),
      draft: () => ui.closeAsDraft()
    };
    form.addEventListener("click", event => {
      const control = event.target.closest("[data-picker], [data-line-item], [data-action]");
      if (!control) return;
      if (control.hasAttribute("data-line-item")) pickItem(control);
      else if (control.hasAttribute("data-picker")) pick(control);
      else handlers[control.dataset.action]?.(control);
    });
    form.addEventListener("focusin", event => {
      const focusedRow = event.target.closest("[data-voucher-line]");
      if (register && focusedRow && !focusedRow.classList.contains("active-line")) {
        lines.querySelector(".active-line")?.classList.remove("active-line");
        focusedRow.classList.add("active-line");
        updateParty();
      }
      if (event.target.matches("[data-enter]")) {
        const target = event.target;
        requestAnimationFrame(() => {
          if (target.isConnected && document.activeElement === target) {
            target.scrollIntoView({ block: "nearest", behavior: "auto" });
          }
        });
      }
      if (event.target.matches('[data-line-input="rate"], [data-line-input="discountPercent"], [name="date"]')) event.target.select();
    });
    form.addEventListener("click", event => {
      if (event.target.matches('[data-line-input="rate"], [data-line-input="discountPercent"], [name="date"]')) event.target.select();
    });
    form.addEventListener("input", event => {
      if (event.target.matches("[data-bills]") || event.target.closest("[data-register-check]")) return;
      if (event.target.name === "paid") event.target.dataset.manual = "true";
      if (event.target.name === "date") normalizeDateInput(event.target);
      updateTotals();
      trackDraft();
    });
    form.addEventListener("blur", event => {
      if (event.target.name !== "date") return;
      normalizeDateInput(event.target);
      checkDay();
      trackDraft();
    }, true);
    form.addEventListener("change", event => {
      if (event.target.matches("[data-bills]")) {
        event.target.closest("[data-voucher-line]").querySelector('[name="reference"]').value = event.target.value;
        updateTotals();
      }
      if (event.target.name === "openingKind") {
        event.target.closest("[data-voucher-line]").querySelector("[data-opening-fields]").innerHTML = openingFields(ui, event.target.value, {}, step);
      }
      if (kind === "opening") updateTotals();
      trackDraft();
    });
    form.addEventListener("keydown", event => {
      if (event.target.closest("[data-register-check]") && event.key === "Enter") {
        event.preventDefault();
        if (event.target.reportValidity()) selectLines().find(emptyVoucherRow)?.querySelector(lineStart)?.focus();
        return;
      }
      if (moveLineFocus(event)) return;
      if (event.key !== "Enter" || event.isComposing || event.shiftKey) return;
      const input = event.target;
      if (register && input.name === "amount") {
        const row = input.closest("[data-voucher-line]");
        event.preventDefault();
        if (!input.reportValidity()) return;
        if (!row.querySelector('[name="cashId"]').value) return pick(row.querySelector('[data-picker="cashId"]'));
        if (!row.querySelector('[name="methodId"]').value) return pick(row.querySelector('[data-picker="methodId"]'));
        row.querySelector('[name="narration"]').focus();
        return;
      }
      if (trade && (input.matches('[data-line-input="discountPercent"]') || ((trade.damaged || !discounts?.checked) && input.matches('[data-line-input="rate"]')))) {
        event.preventDefault();
        if (input.reportValidity()) nextLine(input.closest("tr"));
        return;
      }
      if (!trade && (kind === "receipt" || kind === "payment") && input.name === "reference") {
        event.preventDefault();
        if (!input.reportValidity()) return;
        const row = input.closest("[data-voucher-line]");
        const narration = row.querySelector('[name="narration"]');
        const previousNarration = row.previousElementSibling?.querySelector('[name="narration"]');
        if (previousNarration && !narration.value) narration.value = previousNarration.value;
        narration.focus();
        if (previousNarration) narration.select();
        trackDraft();
        return;
      }
      if (!trade && input.name === "narration") {
        event.preventDefault();
        const row = input.closest("[data-voucher-line]");
        if (!emptyVoucherRow(row)) nextLine(row);
        return;
      }
      enterAdvance(event, form, save);
    });
    form.addEventListener("submit", event => { event.preventDefault(); save(); });
    if (draft?.dateText != null) {
      get("date").value = draft.dateText;
      normalizeDateInput(get("date"));
    }
    checkDay();
    updateTotals();
    function snapshot() {
      const base = {date:parseEntryDate(get("date").value), dateText:get("date").value,
        id:existing?.id, expectedUpdatedAt:existing?.updatedAt, precision};
      if (!trade) return {...base, voucherLines:voucherRows().map(rowValues)};
      const fields = Object.fromEntries([...form.querySelectorAll("[name]")].filter(input =>
        !["number","date"].includes(input.name)).map(input => [input.name,
        input.matches("[data-money-input]") ? parseGroupedNumber(input.value) : input.value]));
      return {...base, ...fields, manualPaid:!!get("paid")?.dataset.manual,
        lines:selectLines().filter(row => row.dataset.itemId).map(row => ({
          itemId:row.dataset.itemId, tax:row.dataset.tax,
          ...Object.fromEntries([...row.querySelectorAll("[data-line-input]")].map(input =>
            [input.dataset.lineInput,parseGroupedNumber(input.value)]))
        }))};
    }
    function markDirty(dirty) {
      const button = form.querySelector('[data-action="draft"]');
      if (button) button.disabled = !dirty;
      ui.setDirty?.(dirty);
    }
    function trackDraft() {
      if (editor.form !== form || submitting || stale || page.inert) return;
      const dirty = editor.original !== editor.data();
      markDirty(dirty);
      drafts.schedule(dirty ? snapshot : null);
    }

    editor = {
      form, save, updateTotals, checkDay, expense,
      busy: () => submitting,
      saveDraft: () => !submitting && !stale && drafts.saveNow(snapshot),
      addExpense(line) {
        const blank = selectLines().find(emptyVoucherRow);
        if (blank) blank.remove();
        addLine(line);
        addLine();
        updateTotals();
        trackDraft();
        form.querySelector('[data-action="save"]').focus();
        ui.toast("Expense added. Press F6 to save the voucher.");
      },
      data: () => JSON.stringify([
        get("date").value,
        trade ? [...new FormData(form)].filter(([key]) => !["date", "number"].includes(key)).map(([key, value]) => {
          if (!form.elements.namedItem(key)?.matches?.("[data-money-input]")) return [key, value];
          const amount = parseGroupedNumber(value);
          return [key, key === "paid" && /^(?:\d+(?:\.\d*)?|\.\d+)$/.test(amount) ? Number(amount) : amount];
        }) : voucherRows().map(rowValues),
        trade ? lineRows() : []
      ]),
      search: () => {
        const control = document.activeElement;
        if (form.contains(control) && control.matches("[data-line-item], [data-picker]")) control.click();
        else browse();
      }
    };
    editor.original = draft ? null : editor.data();
    if (stale) {
      notice.textContent = "This voucher was changed or cancelled elsewhere. Your draft is read-only. Use F3 to discard it.";
      notice.hidden = false;
      form.querySelectorAll("input, textarea, select, button:not([data-action=add])").forEach(field => field.disabled = true);
    } else if (draft && draft === drafts.recovered) {
      markDirty(true);
      ui.setDraftSaved?.(true);
      form.querySelector("[data-draft-status]").textContent = "Recovered draft · not posted";
    } else if (draft) trackDraft();
    requestAnimationFrame(() => {
      if (!form.isConnected || document.querySelector("dialog[open]")) return;
      get("date")?.focus({ preventScroll: true });
    });
  }

  async function canReplaceDraft() {
    if (!drafts) {
      drafts = draftStore(ui, kind, entry);
      if (drafts.recovered) restoreEditor();
    }
    if (editor.original === editor.data?.()) return true;
    return await ui.confirm("Discard the changes to the current transaction?", {
      title: "Discard changes", confirmLabel: "Discard changes", cancelLabel: "Keep editing"
    }) && await drafts.discard();
  }

  async function newEntry() {
    if ((editing || allowed("add")) && await canReplaceDraft()) {
      if (fromLedger(editing)) {
        ui.setDirty(false);
        if (ui.returnToLedger()) return;
      }
      renderEditor();
    }
  }

  const actions = {
    browse,
    preserveEntry: true,
    busy: () => editor.busy?.(),
    saveDraft: ui.demo.draftEnabled() ? () => editor.saveDraft?.() : null,
    discard: () => drafts?.discard() ?? true,
    search: () => editor.search ? editor.search() : browse(),
    add: newEntry,
    edit: async () => {
      if (lastSaved?.status === "posted" && allowed("edit")) {
        if (await canReplaceDraft()) renderEditor(lastSaved);
      } else browse();
    },
    refresh: () => { if (!drafts) restoreEditor(); else if (editor.original === editor.data?.()) renderEditor(editing); else updatePreviewNotice(); },
    save: () => editor.save?.(),
    print: () => lastSaved ? print(lastSaved) : ui.toast("Open a saved transaction to print it.", "info"),
    remove: () => lastSaved ? cancel(lastSaved) : browse()
  };
  function updatePreviewNotice() {
    ui.toast("Your entry is open. Save it or start a new entry to refresh its values.", "info");
  }
  page.addEventListener("click", event => {
    if (event.target.closest('[data-action="browse"]')) browse();
    if (event.target.closest('[data-action="cash-statement"]')) ui.go("reports.cash-statement", {});
  });
  if (kind === "opening" || register || trade) {
    page.addEventListener("fm:show", () => {
      editor.checkDay?.();
      editor.updateTotals?.();
    });
  }
  page.addEventListener("fm:sync", () => {
    // The server assigns the final number. Keep every editable value in place.
    if (!editing && editor.form) editor.form.elements.number.value = ui.demo.nextNumber(kind);
    editor.checkDay?.();
    editor.updateTotals?.();
  });
  ui.setActions(actions);
  const id = ui.params?.id || ui.params?.documentId;
  const selected = id || ui.params?.number ? ui.demo.browse({
    kind, printNames:true, ...(id ? {id} : {number:ui.params.number})
  }).rows[0] : null;
  // Opening a bill from a report does not require loading a draft or its editor.
  if (selected) {
    requestAnimationFrame(() => { if (page.isConnected) detail(selected); });
    return page;
  }
  function restoreEditor() {
    drafts ??= draftStore(ui, kind, entry);
    const recovered = drafts.recovered;
    const original = recovered?.id ? ui.demo.browse({kind, id:recovered.id}).rows[0] : null;
    const stale = recovered?.id && (!original || original.status !== "posted" || original.updatedAt !== recovered.expectedUpdatedAt);
    renderEditor(original || (stale ? {id:recovered.id} : null), ui.params?.payeeId, recovered, stale);
    if (recovered) {
      if (stale) {
        ui.toast("The saved voucher changed. The older draft cannot overwrite it.", "error");
      } else ui.toast("Unposted draft recovered. Check the date and amounts before saving.", "info");
    }
    if (kind === "payment" && ui.params?.expense && !recovered) requestAnimationFrame(() => editor.expense?.());
  }
  restoreEditor();
  if (ui.params?.query) {
    requestAnimationFrame(() => { if (page.isConnected) browse(); });
  }
  return page;
}

export function renderEntries(route, ui) {
  const [section, kind] = route.split(".");
  if (!kind) return catalog(section, ui);
  if (section === "coding" && masterDefinitions[kind]) return renderMaster(kind, ui);
  if (section === "financial" && journalTypes[kind] || section === "inventory" && tradeTypes[kind]) {
    return renderDocument(section, kind, ui);
  }
  return catalog(section, ui);
}
