import { salesmanAccountId } from "./demo-accounting.js";
import { saveWithWarning } from "./entry-tools.js";
import {
  bilingual, button, enterAdvance, errors, field, findMatch, icon, listTable,
  makePage, optionList, printRecord, recordHistory, textInput, urdu
} from "./entry-ui.js";
import { formatGroupedNumber, negativeMoney, parseGroupedNumber } from "./ui.js";
import { paginateView } from "./pagination.js";

export const masterGroups = [
  {
    name: "Accounts and parties",
    keys: ["parties", "groups", "cash", "banks", "methods", "salesmen"]
  },
  {
    name: "Items and locations",
    keys: ["items", "categories", "units", "warehouses", "cities"]
  }
];

export const masterDefinitions = {
  parties: { title: "Party accounts", singular: "party account", urdu: "پارٹی اکاؤنٹس", icon: "users", description: "Manage customers, suppliers and ledger accounts.", type: "party" },
  items: { title: "Items", singular: "item", urdu: "اشیاء", icon: "package", description: "Maintain products, rates, barcodes and minimum stock levels.", type: "item" },
  cities: { title: "Cities", singular: "city", urdu: "شہر", icon: "map-pin", description: "Link parties to bilingual city records by city code.", type: "city" },
  categories: { title: "Item categories", singular: "item category", urdu: "اشیاء کی اقسام", icon: "layers", description: "Group related items for inventory entry and review." },
  units: { title: "Units of measurement", singular: "unit", urdu: "پیمائش کی اکائیاں", icon: "box", description: "Set the units your staff use for buying, counting and selling." },
  groups: { title: "Account groups", singular: "account group", urdu: "اکاؤنٹ گروپس", icon: "layers", description: "Group accounts for ledger review and trial balances." },
  warehouses: { title: "Warehouses", singular: "warehouse", urdu: "گودام", icon: "building", description: "Manage locations where your business holds stock." },
  cash: { title: "Cash accounts", singular: "cash account", urdu: "نقد اکاؤنٹس", icon: "wallet", description: "Manage the cash accounts available for vouchers." },
  banks: { title: "Banks", singular: "bank", urdu: "بینک", icon: "building", description: "Manage bank accounts for receipts, payments and transfers." },
  methods: { title: "Payment methods", singular: "payment method", urdu: "ادائیگی کے طریقے", icon: "credit-card", description: "Maintain the payment methods available on vouchers." },
  salesmen: { title: "Salesmen", singular: "salesman", urdu: "سیلز مین", icon: "users", description: "Manage sales staff and view their cash payment voucher history." }
};

const accountTypes = ["Customer", "Supplier", "Expense", "Income", "Asset", "Liability", "Equity", "Other"];
const balanceTypes = ["Debit", "Credit"];

function choices(values) {
  return values.map(value => ({ id: value, name: value }));
}

function lookup(ui, kind, current) {
  return ui.demo.lookup(kind).filter(row => row.active || String(row.id) === String(current));
}

function defaultPartyGroupId(ui, accountType) {
  const defaultGroups = {
    Customer: "Trade Receivables", Supplier: "Trade Payables",
    Expense: "Operating Expenses", Income: "Other Income"
  };
  const name = defaultGroups[accountType];
  return name ? ui.demo.lookup("groups").find(group => group.name === name)?.id || "" : "";
}

function controlsFor(ui, kind, record = {}) {
  const def = masterDefinitions[kind];
  const settings = ui.demo.settings();
  const step = 1 / (10 ** Number(settings.decimalPrecision ?? 2));
  const input = (label, name, options = {}) => ({
    name, label, ...options,
    html: textInput(name, options.moneyInput ? formatGroupedNumber(record[name] ?? options.value) : record[name] ?? options.value, ui,
      `data-enter ${options.required ? "required" : ""} ${options.extra || ""}`)
  });
  const select = (label, name, options, extra = {}) => ({
    name, label, ...extra, options,
    html: `<select name="${name}" data-enter${extra.required ? " required" : ""}>${optionList(options, record[name] ?? extra.value, ui, extra.placeholder)}</select>`
  });
  const notes = (label, name) => ({
    name, label, wide: true,
    html: `<textarea rows="2" name="${name}" data-enter maxlength="500">${ui.escape(record[name] ?? "")}</textarea>`
  });
  const money = (label, name, value = 0) => input(label, name, {
    value, number: true, moneyInput: true, extra: `type="text" inputmode="decimal" data-money-input data-money-min="0" data-money-step="${step}"`
  });
  const quantity = (label, name) => input(label, name, {
    value: 0, number: true, extra: 'type="number" min="0" step="1" inputmode="numeric"'
  });

  const name = input("English name", "name", { extra: 'maxlength="100" dir="auto"', required: true });
  const nameUrdu = input("Urdu name", "urdu", { extra: 'class="urdu" lang="ur" dir="rtl" maxlength="100"' });
  const status = {
    name: "active", label: "Status",
    html: `<select name="active" data-enter><option value="true"${record.active !== false ? " selected" : ""}>Active</option><option value="false"${record.active === false ? " selected" : ""}>Inactive</option></select>`
  };

  if (def.type === "party") {
    const accountType = kind === "suppliers" ? "Supplier" : record.accountType || "Customer";
    return [
      name, nameUrdu,
      input("Country", "country", { value: ui.demo.profile().country || "Pakistan", extra: 'maxlength="60"' }),
      input("Phone number", "phone", { extra: 'type="tel" maxlength="40" autocomplete="off"' }),
      {
        name: "cityCode", label: "City code",
        html: `${textInput("cityCode", record.cityCode, ui, 'data-enter list="entry-city-codes" maxlength="30" aria-describedby="entry-city-caption"')}
          <datalist id="entry-city-codes">${ui.demo.lookup("cities").filter(city => city.active || city.code === record.cityCode).map(city => `<option value="${ui.escape(city.code)}">${ui.escape(city.name)}${city.urdu ? ` · ${ui.escape(city.urdu)}` : ""}</option>`).join("")}</datalist>
          <small class="entry-field-hint" id="entry-city-caption"></small>`
      },
      input("Complete address", "address", { extra: 'maxlength="200" dir="auto"' }),
      select("Account type", "accountType", choices(accountTypes), { required: true, value: accountType }),
      select("Account group", "groupId", lookup(ui, "groups", record.groupId), {
        value: record.groupId || defaultPartyGroupId(ui, accountType)
      }),
      money("Opening balance", "openingBalance"),
      select("Opening balance type", "openingType", choices(balanceTypes), { value: "Debit", required: true }),
      money("Credit limit", "creditLimit", settings.creditLimit ?? 0),
      (() => {
        const terms = record.paymentTerms === null ? null : record.paymentTerms ?? settings.paymentTerms ?? 30;
        return {
          name: "paymentTerms", label: "Payment terms", number: true,
          html: `<div class="entry-payment-terms">
            <select name="paymentTermsMode" data-enter aria-label="Payment terms option">
              <option value="days"${terms === null ? "" : " selected"}>Set days</option>
              <option value="none"${terms === null ? " selected" : ""}>None</option>
            </select>
            <input name="paymentTerms" type="number" min="0" max="3650" step="1" inputmode="numeric" required
              value="${ui.escape(terms ?? "")}"${terms === null ? " disabled" : ""}>
          </div>`
        };
      })(),
      notes("Remarks", "remarks"), status
    ];
  }
  if (def.type === "item") {
    return [
      name, nameUrdu,
      select("Category", "category", lookup(ui, "categories", record.category), { required: true }),
      select("Unit", "unit", lookup(ui, "units", record.unit), { required: true }),
      money("Purchase price", "purchasePrice"),
      money("Sale price", "salePrice"),
      quantity("Opening stock", "openingStock"), quantity("Minimum stock level", "minimumStock"),
      input("Barcode (optional)", "barcode", { extra: 'maxlength="60"' }), status,
      notes("Description", "description")
    ];
  }
  if (def.type === "city") {
    return [name, nameUrdu, input("Country", "country", {
      value: ui.demo.profile().country || "Pakistan", extra: 'maxlength="60"', required: true
    }), status];
  }
  if (kind === "salesmen") {
    return [name, nameUrdu, input("Phone number", "phone", { extra: 'type="tel" maxlength="40" autocomplete="off"' }),
      status, notes("Remarks", "remarks")];
  }
  return [name, nameUrdu, status];
}

function masterColumns(kind, ui) {
  const def = masterDefinitions[kind];
  const status = item => `<span class="chip entry-status ${item.active ? "entry-status-green" : "entry-status-gray"}">${item.active ? "Active" : "Inactive"}</span>`;
  const related = (section, id) => ui.demo.lookup(section).find(record => String(record.id) === String(id))?.name;
  const balance = value => value
    ? `${value < 0 ? negativeMoney(ui, value) : ui.money(value)} ${value < 0 ? "Cr" : "Dr"}`
    : ui.money(0);
  const columns = [
    { label: "Code", cell: item => `<span class="entry-ref">${ui.escape(item.code)}</span>` },
    { label: "Name", cell: item => bilingual(item, ui) }
  ];
  if (def.type === "party") {
    columns.push(
      { label: "Type", cell: item => ui.escape(item.accountType) },
      { label: "Phone", cell: item => ui.escape(item.phone || "—") }
    );
    if (ui.demo.can("coding", "financial", kind)) {
      columns.push({ label: "Balance", cell: item => `<span class="entry-number">${ui.escape(balance(item.balance))}</span>` });
    }
  } else if (def.type === "item") {
    columns.push(
      { label: "Category", cell: item => ui.escape(related("categories", item.category) || "—") },
      { label: "Stock", cell: item => `<span class="entry-number${item.stock < item.minimumStock ? " entry-low" : ""}">${ui.escape(item.stock ?? item.openingStock ?? 0)} ${ui.escape(related("units", item.unit) || "")}</span>` },
      { label: "Sale price", cell: item => `<span class="entry-number">${ui.escape(ui.money(item.salePrice))}</span>` }
    );
  } else if (def.type === "city") {
    columns.push({ label: "Country", cell: item => ui.escape(item.country || "—") });
  } else if (kind === "salesmen") {
    columns.push({ label: "Phone", cell: item => ui.escape(item.phone || "—") });
    if (ui.demo.canViewSalesmanPayments()) {
      columns.push(
        { label: "Total paid", cell: item => `<strong class="entry-number">${ui.escape(ui.money(item.totalPaid))}</strong>` },
        { label: "Last payment", cell: item => ui.escape(ui.date(item.lastPaymentDate)) }
      );
    }
  }
  columns.push(
    { label: "Status", cell: status },
    { label: "", cell: () => `<button type="button" class="btn btn-ghost btn-icon entry-open-record" data-view-record aria-label="View record">${icon(ui, "chevron-right")}</button>` }
  );
  return columns;
}

function salesmanPaymentMarkup(ui, record, linkVouchers = false) {
  if (!ui.demo.canViewSalesmanPayments()) return "";
  const { rows, totalPaid } = ui.demo.salesmanPayments(record.id);
  const columns = [["Date", "تاریخ"], ["Voucher no.", "واؤچر نمبر"], ["Paid from", "ادائیگی کا کھاتہ"],
    ["Method", "طریقہ"], ["Reference / Narration", "حوالہ / تفصیل"], ["Amount paid", "ادا شدہ رقم"]];
  const rowsMarkup = rows.map(row => `<tr data-record-row>
    <td>${ui.escape(ui.date(row.date))}</td>
    <td>${linkVouchers ? `<button type="button" class="sp-text-link entry-ref" data-action="payment-voucher" data-document-id="${ui.escape(row.id)}">${ui.escape(row.number)}</button>`
      : `<span class="entry-ref">${ui.escape(row.number)}</span>`}</td>
    <td>${bilingual({ name: row.account, urdu: row.accountUr }, ui)}</td>
    <td>${bilingual(row.method && { name: row.method, urdu: row.methodUr }, ui)}</td>
    <td dir="auto">${ui.escape(row.reference || row.narration || "—")}${row.reference && row.narration ? `<br>${ui.escape(row.narration)}` : ""}</td>
    <td class="entry-number">${ui.escape(ui.money(row.amount))}</td>
  </tr>`).join("");
  return `<section class="entry-salesman-payments">
    <header><h3>Payment history ${urdu("ادائیگیوں کی تفصیل", ui)}</h3>
      <div class="entry-salesman-total"><span>Total paid ${urdu("کل ادائیگی", ui)}</span><strong class="entry-number">${ui.escape(ui.money(totalPaid))}</strong></div></header>
    <div class="table-wrap"><table class="data-table entry-table">
      <thead><tr>${columns.map(([name, nameUrdu]) => `<th scope="col">${name}${urdu(nameUrdu, ui)}</th>`).join("")}</tr></thead>
      <tbody>${rowsMarkup || `<tr><td class="entry-empty-cell" colspan="6">No posted payment vouchers for this salesman.
        ${urdu("اس سیلز مین کی کوئی ادائیگی درج نہیں ہوئی۔", ui)}</td></tr>`}</tbody>
    </table></div>
  </section>`;
}

function connectCityField(form, ui) {
  const city = form.elements.namedItem("cityCode");
  if (!city) return;
  const caption = form.querySelector("#entry-city-caption");
  const cities = ui.demo.lookup("cities");
  function update() {
    const code = city.value.trim().toLocaleUpperCase();
    const found = cities.find(row => code === row.code.toLocaleUpperCase() && (row.active || row.code === city.defaultValue));
    caption.innerHTML = found ? `${ui.escape(found.name)} ${urdu(found.urdu, ui)}` : code ? "Choose an existing city code." : "";
    city.setCustomValidity(code && !found ? "Choose a city code from the list." : "");
    return found;
  }
  city.addEventListener("input", update);
  city.addEventListener("change", () => {
    const found = update();
    if (found) city.value = found.code;
  });
  update();
}

export function renderMaster(kind, ui) {
  const def = masterDefinitions[kind];
  const allowed = action => ui.demo.can("coding", action, kind);
  const page = makePage(ui, {
    title: def.title, nameUrdu: def.urdu, section: "Coding", description: def.description,
    actions: allowed("add") ? button(ui, "add", `Add ${def.singular}`, "plus", "primary", "F3") : ""
  });
  let selected = null;
  let opened = null;
  const cols = masterColumns(kind, ui);
  const showLowStock = kind === "items";
  const editButton = allowed("edit") ? button(ui, "edit", "Edit", "edit", "ghost", "F4") : "";
  const table = listTable(ui, {
    columns: cols.map(col => col.label), rows: () => ui.demo.list(kind).slice().sort((left, right) =>
      String(left.code).localeCompare(String(right.code), undefined, { numeric: true, sensitivity: "base" })), value: row => row.id,
    initialQuery: ui.params?.query || ui.params?.code || "",
    searchPlaceholder: "Search by code, English or Urdu name",
    match: (query, row) => findMatch(query, [row.code, row.name, row.urdu, row.phone, row.country, row.barcode, row.accountType]),
    row: row => cols.map(col => `<td>${col.cell(row)}</td>`).join(""),
    extraToolbar: `<label class="entry-filter"><span class="entry-visually-hidden">Status</span><select name="status" data-table-filter>
        <option value="">All statuses</option><option value="active">Active</option><option value="inactive">Inactive</option>
      </select></label>
      ${kind === "parties" ? `<label class="entry-filter"><span class="entry-visually-hidden">Account type</span><select name="accountType" data-table-filter>
        ${optionList(choices(accountTypes), "", ui, "All account types")}</select></label>` : ""}
      ${showLowStock ? `<label class="entry-filter"><span class="entry-visually-hidden">Stock level</span><select name="stock" data-table-filter>
        <option value="">All stock levels</option><option value="low"${ui.params?.lowStock ? " selected" : ""}>Low stock</option>
      </select></label>` : ""}
      <div class="entry-table-actions">${button(ui, "view", "View", "eye", "ghost")}${editButton}</div>`,
    extraFilter: (root, row) => {
      const status = root.querySelector('[name="status"]').value;
      const stock = root.querySelector('[name="stock"]')?.value;
      const type = root.querySelector('[name="accountType"]')?.value;
      return (!status || row.active === (status === "active")) && (!stock || row.stock < row.minimumStock)
        && (!type || row.accountType === type);
    },
    onSelect: record => {
      selected = record;
      for (const control of page.querySelectorAll('[data-action="view"], [data-action="edit"]')) control.disabled = !record;
    },
    onOpen: record => open(record, "view")
  });
  page.append(table.root);
  for (const control of table.root.querySelectorAll("[data-action]")) control.disabled = true;

  function print(record) {
    if (!record || !allowed("print")) return;
    const attributes = visibleAttributes(record);
    printRecord(`<header><h1>${ui.escape(ui.demo.profile().name || "FM Solutions")}</h1><p>${ui.escape(def.title)}</p></header>
      <h2>${ui.escape(record.code)} · ${bilingual(record, ui)}</h2><dl>
      ${attributes.map(attribute => `<div><dt>${attribute.label}</dt><dd>${valueMarkup(attribute, record)}</dd></div>`).join("")}</dl>
      ${kind === "salesmen" ? salesmanPaymentMarkup(ui, record) : ""}`);
  }

  function valueMarkup(attribute, record) {
    const value = record[attribute.name];
    if (attribute.name === "active") return record.active ? "Active" : "Inactive";
    if (attribute.name === "urdu") return urdu(value, ui) || "—";
    if (attribute.name === "paymentTerms") return value == null ? "None" : `${ui.escape(value)} days`;
    if (["openingBalance", "creditLimit", "purchasePrice", "salePrice"].includes(attribute.name)) {
      return ui.escape(ui.money(value || 0));
    }
    return ui.escape(attribute.options?.find(option => option.id === value)?.name || value || (value === 0 ? "0" : "—"));
  }

  function visibleAttributes(record) {
    const attributes = controlsFor(ui, kind, record);
    if (allowed("financial")) return attributes;
    const confidential = new Set(["openingBalance", "openingType", "creditLimit", "purchasePrice"]);
    return attributes.filter(attribute => !confidential.has(attribute.name));
  }

  async function remove(record) {
    if (!record || !allowed("delete")) return;
    const confirmed = await ui.confirm(`Delete ${record.name} (${record.code})?`, { title: "Delete master record", danger: true, confirmLabel: "Delete record" });
    if (!confirmed) return;
    try {
      await ui.demo.removeMaster(kind, record.id, record.updatedAt ?? null);
      opened?.close();
      table.render();
      ui.toast(`${record.name} deleted.`);
    } catch (error) {
      ui.toast(error.message, "error");
    }
  }

  function open(record, mode) {
    if (mode === "create" && !allowed("add")) return;
    if (mode === "edit" && (!record || !allowed("edit"))) return;
    if (mode === "view" && !record) return;
    const view = mode === "view";
    const title = view ? record.name : mode === "edit" ? `Edit ${def.singular}` : `Add ${def.singular}`;
    const content = document.createElement(view ? "div" : "form");
    if (!view) content.autocomplete = "off";
    content.className = view ? "entry-detail" : "entry-editor";
    const attributes = view ? visibleAttributes(record) : controlsFor(ui, kind, record ?? {});
    if (view) {
      const salesman = kind === "salesmen";
      content.innerHTML = `<div class="entry-detail-top"><span class="entry-ref">${ui.escape(record.code)}</span>${urdu(record.urdu, ui)}</div>
        <dl class="entry-details-grid">
          ${attributes.filter(attribute => !["name", "urdu"].includes(attribute.name)).map(attribute => `
            <div${attribute.wide ? ' class="entry-field-wide"' : ""}><dt>${attribute.label}</dt><dd dir="auto">${valueMarkup(attribute, record)}</dd></div>`).join("")}
        </dl>
        ${recordHistory(ui, record)}
        ${salesman ? salesmanPaymentMarkup(ui, record, ui.demo.can("financial", "view", "payment")) : ""}
        <div class="entry-modal-actions">
          ${allowed("delete") ? button(ui, "remove", "Delete", "trash", "ghost", "F8") : ""}
          <div>
            ${salesman && record.active && ui.demo.can("financial", "add", "payment") ? button(ui, "new-payment", "Record payment", "wallet", "primary") : ""}
            ${allowed("print") ? button(ui, "print", "Print", "printer", "print", "F7") : ""}
            ${allowed("edit") ? button(ui, "edit", "Edit record", "edit", "primary", "F4") : ""}
          </div>
        </div>`;
      const payments = content.querySelector(".entry-salesman-payments .table-wrap");
      if (payments) paginateView(payments, {
        label: "Salesman payment history", selector: "[data-record-row]",
      });
    } else {
      const defaultAccountType = kind === "parties" ? (record?.accountType || "Customer") : undefined;
      const recordCode = record?.code || ui.demo.nextCode(kind, defaultAccountType);
      const code = field("Code", textInput("code", recordCode, ui, record ? "readonly" : 'required maxlength="30" aria-describedby="entry-code-caption"'), { required: true });
      content.innerHTML = `<div class="entry-editor-code">${code}${record ? "" : '<small id="entry-code-caption" class="muted">Use the suggested code or enter your own.</small>'}</div>
        ${record ? recordHistory(ui, record) : ""}
        <div class="form-grid entry-form-grid">${attributes.map(attribute => field(attribute.label, attribute.html, attribute)).join("")}</div>
        <p class="inline-error" role="alert" hidden></p>
        <div class="entry-modal-actions">
          ${button(ui, "close", "Cancel", "", "secondary")}
          ${button(ui, "save", "Save record", "check", "primary", "F6")}
        </div>`;
      connectCityField(content, ui);
      content.elements.namedItem("name").setAttribute("autofocus", "");
    }

    const modal = ui.modal({ title, content, wide: true });
    opened = modal;
    modal.dialog.addEventListener("close", () => { if (opened === modal) opened = null; }, { once: true });
    const nameField = content.querySelector('[name="name"]');
    const urduField = content.querySelector('[name="urdu"]');
    const codeField = content.querySelector('[name="code"]');
    let previousAccountType = content.querySelector('[name="accountType"]')?.value || "";
    const groupField = content.querySelector('[name="groupId"]');
    let suggestedCode = record ? "" : (codeField?.value || "");
    const duplicateScope = ["customers", "suppliers"].includes(kind) ? "parties" : kind;
    const otherRecords = view ? [] : ui.demo.list(duplicateScope)
      .filter(item => String(item.id) !== String(record?.id));
    const duplicateKey = value => String(value ?? "").trim().normalize("NFC").toLocaleLowerCase();
    function validateDuplicates() {
      const duplicateName = otherRecords.find(item => duplicateKey(item.name) === duplicateKey(nameField.value));
      const duplicateUrdu = duplicateKey(urduField.value)
        && otherRecords.find(item => duplicateKey(item.urdu) === duplicateKey(urduField.value));
      const duplicateCode = otherRecords.find(item => duplicateKey(item.code) === duplicateKey(codeField.value));
      nameField.setCustomValidity(duplicateName ? `A record named ${nameField.value.trim()} already exists.` : "");
      urduField.setCustomValidity(duplicateUrdu ? `A record with Urdu name ${urduField.value.trim()} already exists.` : "");
      codeField.setCustomValidity(duplicateCode ? `Code ${codeField.value.trim()} is already in use.` : "");
      const message = nameField.validationMessage || urduField.validationMessage || codeField.validationMessage;
      errors(content.querySelector(".inline-error"), message);
      return !message;
    }

    async function save() {
      const name = content.elements.namedItem("name");
      name.value = name.value.trim();
      if (!view) {
        validateDuplicates();
        trackDraft();
      }
      if (!content.reportValidity()) return;
      const values = Object.fromEntries(new FormData(content));
      values.code = values.code.trim();
      for (const attr of attributes) {
        if (attr.name === "paymentTerms") {
          values.paymentTerms = values.paymentTermsMode === "none" ? null : Number(values.paymentTerms);
          delete values.paymentTermsMode;
        } else if (attr.moneyInput) {
          values[attr.name] = Number(parseGroupedNumber(values[attr.name]));
        } else {
          values[attr.name] = attr.number ? Number(values[attr.name]) : values[attr.name]?.trim();
        }
      }
      values.active = values.active === "true";
      if (record) Object.assign(values, {id: record.id, expectedUpdatedAt: record.updatedAt ?? null});
      try {
        if (!await saveWithWarning(ui, data => ui.demo.saveMaster(kind, data), values)) return;
        ui.setDirty?.(false);
        modal.close();
        table.render();
        ui.toast(`${values.name} saved.`);
      } catch (error) {
        errors(content.querySelector(".inline-error"), error.message);
      }
    }

    const values = () => JSON.stringify([...new FormData(content)].map(([name, value]) => [
      name, content.elements.namedItem(name)?.matches?.("[data-money-input]") ? parseGroupedNumber(value) : value
    ]));
    const original = view ? null : values();
    const trackDraft = () => ui.setDirty?.(original !== values());
    async function closeEditor() {
      if (!view && original !== values()) {
        const confirmed = await ui.confirm("Discard the changes to this master record?", {
          title: "Discard changes", confirmLabel: "Discard changes", cancelLabel: "Keep editing"
        });
        if (!confirmed) return;
      }
      if (!view) ui.setDirty?.(false);
      modal.close();
    }

    const actions = {
      close: closeEditor,
      edit: () => { modal.close(); open(record, "edit"); },
      remove: () => remove(record),
      print: () => print(record),
      "new-payment": () => { modal.close(); ui.go("financial.payment", { payeeId: salesmanAccountId(record.id), fresh: true }); },
      "payment-voucher": control => { modal.close(); ui.go("financial.payment", { id: control.dataset.documentId, fresh: true }); },
      save
    };
    content.addEventListener("click", event => {
      if (!view && event.target.matches('input[type="number"], input[data-money-input]')) event.target.select();
      const control = event.target.closest("[data-action]");
      actions[control?.dataset.action]?.(control);
    });
    if (!view) {
      content.addEventListener("submit", event => { event.preventDefault(); save(); });
      content.addEventListener("keydown", event => enterAdvance(event, content, save));
      content.addEventListener("focusin", event => {
        if (event.target.matches('input[type="number"], input[data-money-input]')) event.target.select();
      });
      content.addEventListener("change", event => {
        if (event.target.name === "paymentTermsMode") {
          content.elements.namedItem("paymentTerms").disabled = event.target.value === "none";
        } else if (!record && kind === "parties" && event.target.name === "accountType") {
          if (!groupField.value || groupField.value === defaultPartyGroupId(ui, previousAccountType)) {
            groupField.value = defaultPartyGroupId(ui, event.target.value);
          }
          previousAccountType = event.target.value;
          if (codeField.value.trim() === "" || codeField.value === suggestedCode) {
            suggestedCode = ui.demo.nextCode(kind, event.target.value);
            codeField.value = suggestedCode;
            validateDuplicates();
          }
        }
        trackDraft();
      });
      content.addEventListener("input", event => {
        if (event.target === nameField || event.target === urduField || event.target === codeField) validateDuplicates();
        trackDraft();
      });
      modal.dialog.addEventListener("cancel", event => {
        event.preventDefault();
        closeEditor();
      });
      modal.dialog.querySelector(".dialog-header button")?.addEventListener("click", event => {
        event.stopImmediatePropagation();
        closeEditor();
      }, true);
    }
    modal.dialog.addEventListener("keydown", event => {
      const saveKey = event.key === "F6" || (event.ctrlKey && event.key.toLowerCase() === "s");
      const handler = view
        ? { F4: actions.edit, F7: actions.print, F8: actions.remove }[event.key]
        : saveKey ? save : null;
      if (!handler) return;
      event.preventDefault();
      event.stopPropagation();
      handler();
    });
  }

  const actions = {
    add: () => open(null, "create"),
    view: () => open(selected, "view"),
    edit: () => open(selected, "edit"),
    search: () => { table.input.focus(); table.input.select(); },
    refresh: () => table.render(),
    print: () => print(selected),
    remove: () => remove(selected)
  };
  page.addEventListener("click", event => actions[event.target.closest("[data-action]")?.dataset.action]?.());
  page.addEventListener("fm:show", () => table.render());
  ui.setActions(actions);
  if (ui.params?.id) {
    const target = ui.demo.list(kind).find(record => String(record.id) === String(ui.params.id));
    if (target) requestAnimationFrame(() => { if (page.isConnected) open(target, "view"); });
  }
  if (ui.params?.mode === "add" || ui.params?.fresh) {
    requestAnimationFrame(() => { if (page.isConnected) open(null, "create"); });
  }
  return page;
}
