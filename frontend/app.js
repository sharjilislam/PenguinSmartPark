"use strict";
const get = id => document.getElementById(id);
const element = (tag, text, className) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
};
function button(text, action, className) {
  const node = element("button", text, className);
  node.type = "button";
  node.addEventListener("click", action);
  return node;
}
async function api(path, method = "GET", data) {
  const result = await fetch(path, {
    method, cache: "no-store",
    headers: data === undefined ? {} : {"Content-Type": "application/json"},
    body: data === undefined ? undefined : JSON.stringify(data)
  });
  const value = await result.json();
  if (!result.ok) {
    const error = new Error(typeof value.detail === "string" ? value.detail : "Check the values and try again.");
    error.status = result.status;
    throw error;
  }
  return value;
}

let campus;
let selectedId = null;
let parking;
let generation = 0;
let subscription;
let watchedUntil = 0;
const input = () => ({role: get("role").value, building: get("building").value, ada: get("ada").checked});
const count = lot => lot[input().ada ? "ada_available" : "regular_available"];
function flash(message) {
  get("notice").textContent = message;
  get("notice").hidden = !message;
}
function mapsLink(lot) {
  const link = element("a", lot.entrance_verified ? "Get directions" : "Directions near lot", "button");
  link.href = "https://www.google.com/maps/dir/?" + new URLSearchParams({api: "1", destination: lot.directions, travelmode: "driving"});
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  return link;
}
function spaces(lot) {
  return lot.regular_available + " regular · " + lot.ada_available + " ADA spaces open";
}
function alertLevel(lot) {
  return input().ada ? lot.ada_alert : lot.regular_alert;
}
function renderSelected() {
  if (subscription && Date.now() >= watchedUntil) subscription = null;
  const panel = get("selected");
  const lot = parking?.lots.find(item => item.id === selectedId);
  panel.hidden = !lot;
  if (!lot) return;
  const description = lot.status === "CLOSED" ? "Closed" : spaces(lot);
  const heading = element("h2", "Selected lot · " + lot.name);
  const actions = element("div", undefined, "actions");
  if (lot.status === "OPEN" && count(lot) > 0) actions.append(mapsLink(lot));
  if (campus.push_key && "PushManager" in window && "Notification" in window && "serviceWorker" in navigator) {
    actions.append(button(subscription ? "Stop alerts" : "Enable parking alerts", async () => {
      try {
        if (subscription) {
          await api("/api/watch", "DELETE", subscription);
          subscription = null;
          watchedUntil = 0;
          save();
          flash("Parking alerts stopped.");
        } else {
          await enableAlerts();
          flash("Alerts enabled for this lot. They can arrive after you close SmartPark.");
        }
        renderSelected();
      } catch (error) {
        flash(error.message);
      }
    }, "secondary"));
  }
  panel.replaceChildren(heading, element("p", description), actions);
}
async function enableAlerts() {
  const permission = await Notification.requestPermission();
  if (permission !== "granted") throw new Error("Allow notifications in your browser to receive parking alerts.");
  await navigator.serviceWorker.register("/sw.js");
  const registration = await navigator.serviceWorker.ready;
  const key = campus.push_key.replace(/-/g, "+").replace(/_/g, "/");
  const bytes = Uint8Array.from(atob(key.padEnd(Math.ceil(key.length / 4) * 4, "=")), x => x.charCodeAt(0));
  const browserSubscription = await registration.pushManager.getSubscription() ||
    await registration.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: bytes});
  const current = browserSubscription.toJSON();
  await api("/api/watch", "POST", {...input(), lot_id: selectedId, subscription: current});
  subscription = current;
  watchedUntil = Date.now() + 3600000;
  save();
}
function render() {
  const cards = parking.recommendations.map(lot => {
    const card = element("article", undefined, "card");
    const walk = lot.walk_minutes === null ? "Walking estimate unavailable" : "About " + lot.walk_minutes + " min walk";
    card.append(element("h3", lot.name), element("p", lot.structure + " · " + walk, "meta"),
      element("p", spaces(lot), alertLevel(lot) === 1 ? "count low" : "count"));
    if (lot.id === selectedId) card.append(element("p", "Selected", "meta"));
    else card.append(button("Select lot", async () => {
      selectedId = lot.id;
      if (subscription) {
        try {
          await api("/api/watch", "POST", {...input(), lot_id: selectedId, subscription});
          watchedUntil = Date.now() + 3600000;
        } catch (error) {
          flash(error.message);
        }
      }
      render();
      save();
      get("selected").scrollIntoView({block: "nearest"});
    }));
    return card;
  });
  get("results").replaceChildren(...(cards.length ? cards : [element("p", "No eligible lots have the selected spaces available.")]));
  const list = parking.lots.map(lot => {
    const row = element("div", undefined, "row");
    let status = lot.status === "CLOSED" ? "Closed" : spaces(lot);
    if (lot.reason) status += " · " + lot.reason;
    if (lot.reopen_at) status += " · Reopens " + new Date(lot.reopen_at * 1000).toLocaleString();
    row.append(element("strong", lot.name), element("div", status, "meta"));
    return row;
  });
  get("lots").replaceChildren(...list);
  get("availability").hidden = list.length === 0;
  const watched = parking.lots.find(lot => lot.id === selectedId);
  if (watched && alertLevel(watched) > 0) {
    const nextLot = parking.recommendations.find(lot => lot.id !== watched.id);
    flash(watched.name + (count(watched) === 0 ? " is full." : " is filling up.") +
      (nextLot ? " Next option: " + nextLot.name + "." : ""));
  } else if (watched && watched.status === "CLOSED") {
    flash(watched.name + " is closed. Choose another lot below.");
  } else {
    flash("");
  }
  renderSelected();
  get("updated").textContent = "Updated " + new Date().toLocaleTimeString([], {hour: "numeric", minute: "2-digit", second: "2-digit"});
}
async function refresh() {
  const current = ++generation;
  const values = input();
  get("visitor-info").hidden = values.role !== "VISITOR";
  if (!values.building) {
    get("results").replaceChildren(element("p", "Choose a destination to see parking options."));
    get("availability").hidden = true;
    get("selected").hidden = true;
    get("updated").textContent = "";
    return;
  }
  try {
    const result = await api("/api/parking?" + new URLSearchParams(values));
    if (current !== generation) return;
    parking = result;
    render();
  } catch (error) {
    if (current === generation) flash("Availability could not refresh. " + error.message);
  }
}
async function driver() {
  get("driver").hidden = false;
  campus = await api("/api/campus");
  const url = new URLSearchParams(location.search);
  let stored = {};
  try {
    stored = JSON.parse(localStorage.getItem("smartpark-preferences") || "{}") || {};
  } catch (_error) {
    // The driver page also works with browser storage disabled.
  }
  const building = get("building");
  for (const item of campus.buildings) building.add(new Option(item.name, item.id));
  const savedRole = url.get("role") || stored.role;
  const role = ["FACULTY", "STAFF"].includes(savedRole) ? "FACULTY_STAFF" : savedRole;
  if ([...get("role").options].some(option => option.value === role)) get("role").value = role;
  building.value = url.get("building") || stored.building || "";
  if (building.selectedIndex === -1) building.selectedIndex = 0;
  get("ada").checked = url.has("ada") ? url.get("ada") === "1" : !!stored.ada;
  try {
    if ("serviceWorker" in navigator && "PushManager" in window && Notification.permission === "granted") {
      const registration = await navigator.serviceWorker.getRegistration();
      const existing = await registration?.pushManager.getSubscription();
      if (existing && stored.selectedId && stored.watchedUntil > Date.now()) {
        subscription = existing.toJSON();
        watchedUntil = stored.watchedUntil;
        selectedId = stored.selectedId;
      }
    }
  } catch (_error) {
    // Parking recommendations still work when push is unavailable.
  }
  get("search").addEventListener("submit", event => event.preventDefault());
  get("search").addEventListener("change", async () => {
    selectedId = null;
    if (subscription) {
      try {
        await api("/api/watch", "DELETE", subscription);
        subscription = null;
        watchedUntil = 0;
      } catch (error) {
        flash(error.message);
      }
    }
    save();
    refresh();
  });
  refresh();
  setInterval(refresh, 15000);
}
function save() {
  try {
    localStorage.setItem("smartpark-preferences", JSON.stringify({...input(), selectedId, watchedUntil}));
  } catch (_error) {
    // Browser storage can be disabled.
  }
}

function field(form, text, type, value) {
  const label = element("label", text);
  const input = element("input");
  input.type = type;
  if (type === "checkbox") {
    input.checked = value;
    label.className = "check";
    label.prepend(input);
  } else {
    input.value = value;
    label.append(input);
  }
  form.append(label);
  return input;
}
function localDate(epoch) {
  if (!epoch) return "";
  const date = new Date(epoch * 1000);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}
function adminAvailability(lot) {
  return lot.status === "CLOSED" ? "Closed · " + spaces(lot) : spaces(lot);
}
function showAdmin(lots) {
  get("admin-panel").hidden = false;
  get("login").hidden = true;
  const cards = lots.map(lot => {
    const form = element("form", undefined, "card");
    const live = element("p", adminAvailability(lot), "meta");
    live.id = "admin-live-" + lot.id;
    form.append(element("h3", lot.name), live);
    const capacity = field(form, "Total spaces", "number", lot.capacity);
    const ada = field(form, "ADA spaces", "number", lot.ada);
    for (const input of [capacity, ada]) {
      input.required = true;
      input.min = 0;
      input.max = 50000;
    }
    const details = element("details");
    details.append(element("summary", "Permit access and directions"));
    const roleInputs = Array.from(get("role").options, option => ({
      value: option.value, field: field(details, option.value === "VISITOR" ? "Visitor parking allowed" : option.text + " permit", "checkbox", lot.roles.includes(option.value))
    }));
    const directions = field(details, "Vehicle entrance address or coordinates", "text", lot.directions);
    directions.maxLength = 200;
    directions.required = true;
    const verified = field(details, "Verified vehicle entrance", "checkbox", lot.entrance_verified);
    directions.addEventListener("input", () => { verified.checked = false; });
    form.append(details);
    const closed = field(form, "Close lot", "checkbox", lot.status === "CLOSED");
    const reason = field(form, "Closure reason", "text", lot.reason);
    reason.maxLength = 250;
    const reopen = field(form, "Estimated reopening (local time)", "datetime-local", localDate(lot.reopen_at));
    form.append(element("button", "Save lot"));
    const result = element("p", "");
    result.setAttribute("role", "status");
    form.append(result);
    form.addEventListener("submit", async event => {
      event.preventDefault();
      try {
        await api("/api/admin/lots/" + lot.id, "PUT", {
          capacity: Number(capacity.value), ada: Number(ada.value), closed: closed.checked,
          roles: roleInputs.filter(role => role.field.checked).map(role => role.value),
          directions: directions.value, entrance_verified: verified.checked,
          reason: reason.value, reopen_at: reopen.value ? Math.floor(new Date(reopen.value).getTime() / 1000) : null
        });
        result.textContent = "Saved.";
      } catch (error) {
        result.textContent = error.message;
      }
    });
    return form;
  });
  get("admin-lots").replaceChildren(...cards);
}
async function adminPage() {
  get("admin").hidden = false;
  get("nav").href = "/";
  get("nav").textContent = "Find parking";
  async function load() {
    try {
      showAdmin(await api("/api/admin/lots"));
    } catch (error) {
      if (error.status !== 401) get("admin-status").textContent = error.message;
      get("admin-panel").hidden = true;
      get("login").hidden = false;
    }
  }
  get("login").addEventListener("submit", async event => {
    event.preventDefault();
    try {
      await api("/api/admin/login", "POST", {password: get("password").value});
      get("password").value = "";
      get("admin-status").textContent = "";
      await load();
    } catch (error) {
      get("admin-status").textContent = error.message;
    }
  });
  get("logout").addEventListener("click", async () => {
    try {
      await api("/api/admin/logout", "POST");
      await load();
    } catch (error) {
      get("admin-status").textContent = error.message;
    }
  });
  await load();
  setInterval(async () => {
    if (get("admin-panel").hidden) return;
    try {
      for (const lot of await api("/api/admin/lots")) {
        const label = get("admin-live-" + lot.id);
        if (label) label.textContent = adminAvailability(lot);
      }
    } catch (error) {
      if (error.status === 401) await load();
    }
  }, 15000);
}
if (location.pathname === "/admin") adminPage();
else driver().catch(error => flash(error.message));
