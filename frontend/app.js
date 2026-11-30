// Green Cert Registry web interface.
//
// One page for every stakeholder. It reads addresses and ABIs from
// deployment.json (written by scripts/deploy.js) and talks to the contracts
// with ethers v6.
//
// Accounts:
//   - MetaMask: any network the contracts are deployed on (e.g. Sepolia)
//   - Local test accounts: on a local Hardhat node (chainId 31337) the page
//     can also sign with the node's unlocked test accounts, so the demo works
//     without a browser wallet.
//
// Every contract call goes through run(), which waits for the transaction and
// turns reverts into the Solidity custom error name (e.g. ReceiverNotBuyer).
/* global ethers */

const READING_STATUS = ["Pending", "Approved", "Flagged", "Rejected"];
const CERT_STATUS = ["Active", "Retired"];
const PRODUCER_STATUS = ["None", "Active", "Suspended"];
const LOCAL_CHAIN_ID = 31337;
const LOCAL_RPC = "http://127.0.0.1:8545";

const state = {
  deployment: null,
  readProvider: null,   // used for all reads
  signer: null,         // used for transactions (null = read-only)
  roles: null,          // RoleRegistry (read)
  certs: null,          // CertificateRegistry (read)
  names: new Map(),     // address (lowercase) -> display name
  me: { regulator: false, producer: false, producerStatus: 0, buyer: false, checker: false },
};

// ------------------------------------------------------------------ helpers
const $ = (sel) => document.querySelector(sel);
const esc = (v) => String(v).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const short = (a) => (a && a.length > 12 ? `${a.slice(0, 6)}…${a.slice(-4)}` : a);
const chip = (s) => `<span class="chip ${esc(s)}">${esc(s)}</span>`;
const fmtTime = (secs) => new Date(Number(secs) * 1000).toISOString().replace("T", " ").slice(0, 16) + " UTC";

function who(address) {
  if (!address || address === ethers.ZeroAddress) return "–";
  const name = state.names.get(address.toLowerCase());
  return `<span title="${esc(address)}">${name ? `${esc(name)} <span class="muted mono">${short(address)}</span>` : `<span class="mono">${short(address)}</span>`}</span>`;
}

function table(headers, rows, empty = "Nothing here yet.") {
  if (!rows.length) return `<p class="muted">${empty}</p>`;
  return `<div class="table-wrap"><table><thead><tr>${headers.map((h) => `<th>${h}</th>`).join("")}</tr></thead>
    <tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}

function toast(message, kind = "") {
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = message;
  $("#log").appendChild(el);
  setTimeout(() => el.remove(), kind === "err" ? 9000 : 5000);
}

/** Turns an ethers error into "ErrorName(args)" using both contracts' ABIs. */
function decodeError(err) {
  if (err?.code === "ACTION_REJECTED") return "Transaction rejected in wallet";
  if (err?.revert) return `${err.revert.name}(${err.revert.args.map(String).join(", ")})`;
  const data = err?.data || err?.info?.error?.data || err?.error?.data;
  for (const c of [state.certs, state.roles]) {
    try {
      const parsed = c.interface.parseError(data);
      if (parsed) return `${parsed.name}(${parsed.args.map(String).join(", ")})`;
    } catch (_) { /* not this contract */ }
  }
  return err?.shortMessage || err?.reason || err?.message || String(err);
}

/** Sends a transaction with the connected signer and refreshes the page. */
async function run(label, send, button) {
  if (!state.signer) return toast("Choose an account or connect MetaMask first.", "err");
  if (button) button.disabled = true;
  try {
    const tx = await send(state.certs.connect(state.signer), state.roles.connect(state.signer));
    toast(`${label}: sent, waiting for confirmation…`);
    await tx.wait();
    toast(`${label}: confirmed`, "ok");
    await refresh();
  } catch (err) {
    toast(`${label} failed: ${decodeError(err)}`, "err");
  } finally {
    if (button) button.disabled = false;
  }
}

function requireAddress(value, field = "address") {
  const v = value.trim();
  if (!ethers.isAddress(v)) throw new Error(`Invalid ${field}: ${v || "(empty)"}`);
  return ethers.getAddress(v);
}

/** Wraps a form handler: prevents reload and shows validation errors. */
function onSubmit(selector, handler) {
  $(selector).addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await handler(new FormData(e.target), e.submitter, e.target);
    } catch (err) {
      toast(err.message, "err");
    }
  });
}

// ------------------------------------------------------------------ fingerprint
// Same canonical text as data-checker/checker.py canonical_text():
//   "<producer lowercase>|<periodStart>|<periodEnd>|<t>,<wh>,<irr>;..."
function canonicalText(sub) {
  const rows = sub.rows.map((r) => `${r.t},${Math.trunc(r.wh)},${Math.trunc(r.irr)}`).join(";");
  return `${sub.producer.toLowerCase()}|${Math.trunc(sub.periodStart)}|${Math.trunc(sub.periodEnd)}|${rows}`;
}
const hashSubmission = (sub) => ethers.keccak256(ethers.toUtf8Bytes(canonicalText(sub)));
const totalKWh = (sub) => Math.floor(sub.rows.reduce((s, r) => s + Math.trunc(r.wh), 0) / 1000);

// ------------------------------------------------------------------ setup
async function init() {
  try {
    const res = await fetch("deployment.json", { cache: "no-store" });
    if (!res.ok) throw new Error();
    state.deployment = await res.json();
  } catch (_) {
    banner("No <span class=\"mono\">deployment.json</span> found. Run <span class=\"mono\">npm run deploy:local</span> (or deploy:sepolia) first, then reload.");
    return;
  }

  const d = state.deployment;
  // Local chain: read straight from the node. Elsewhere: read through MetaMask.
  if (d.chainId === LOCAL_CHAIN_ID) {
    state.readProvider = new ethers.JsonRpcProvider(LOCAL_RPC, undefined, { staticNetwork: true });
  } else if (window.ethereum) {
    state.readProvider = new ethers.BrowserProvider(window.ethereum);
  } else {
    banner(`Contracts are on chain ${d.chainId}. Install MetaMask to use this network.`);
    return;
  }

  try {
    await state.readProvider.getBlockNumber();
  } catch (_) {
    banner("Cannot reach the local blockchain. Start it with <span class=\"mono\">npx hardhat node</span>, redeploy, then reload.");
    return;
  }

  state.roles = new ethers.Contract(d.contracts.RoleRegistry.address, d.contracts.RoleRegistry.abi, state.readProvider);
  state.certs = new ethers.Contract(d.contracts.CertificateRegistry.address, d.contracts.CertificateRegistry.abi, state.readProvider);
  if (!(await state.readProvider.getCode(d.contracts.CertificateRegistry.address)).slice(2)) {
    banner("Contracts in deployment.json are not on this chain (was the node restarted?). Run <span class=\"mono\">npm run deploy:local</span> again.");
    return;
  }

  await loadNames();
  await setupAccounts();
  bindTabs();
  bindForms();
  await refresh();
}

function banner(html) {
  const el = $("#banner");
  el.innerHTML = html;
  el.classList.remove("hidden");
}

/** Builds the address -> name map from registration events. */
async function loadNames() {
  const d = state.deployment;
  state.names.set(d.regulator.toLowerCase(), "Regulator");
  const [producers, buyers, checkers] = await Promise.all([
    state.roles.queryFilter(state.roles.filters.ProducerRegistered()),
    state.roles.queryFilter(state.roles.filters.BuyerRegistered()),
    state.roles.queryFilter(state.roles.filters.DataCheckerUpdated()),
  ]);
  for (const e of [...producers, ...buyers]) state.names.set(e.args[0].toLowerCase(), e.args[1]);
  for (const e of checkers) state.names.set(e.args.newChecker.toLowerCase(), "Data Checker");
}

async function setupAccounts() {
  const select = $("#accountSelect");
  select.innerHTML = `<option value="">Read-only</option>`;
  if (state.deployment.chainId === LOCAL_CHAIN_ID) {
    const accounts = await state.readProvider.listAccounts();
    for (const [i, acc] of accounts.slice(0, 8).entries()) {
      const name = state.names.get(acc.address.toLowerCase()) || `Test account #${i}`;
      select.insertAdjacentHTML("beforeend", `<option value="${acc.address}">${esc(name)} (${short(acc.address)})</option>`);
    }
    select.addEventListener("change", async () => {
      state.signer = select.value ? await state.readProvider.getSigner(select.value) : null;
      await refresh();
    });
  } else {
    select.classList.add("hidden");
  }

  $("#connectBtn").addEventListener("click", connectMetaMask);
  if (!window.ethereum) $("#connectBtn").classList.add("hidden");
}

async function connectMetaMask() {
  try {
    const provider = new ethers.BrowserProvider(window.ethereum);
    await provider.send("eth_requestAccounts", []);
    const { chainId } = await provider.getNetwork();
    if (Number(chainId) !== state.deployment.chainId) {
      return toast(`MetaMask is on chain ${chainId}; switch it to chain ${state.deployment.chainId}.`, "err");
    }
    state.signer = await provider.getSigner();
    $("#accountSelect").value = "";
    window.ethereum.on?.("accountsChanged", () => connectMetaMask());
    await refresh();
  } catch (err) {
    toast(`MetaMask: ${decodeError(err)}`, "err");
  }
}

function bindTabs() {
  document.querySelectorAll("#tabs button").forEach((btn) =>
    btn.addEventListener("click", () => {
      document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("active", b === btn));
      document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("hidden", t.id !== `tab-${btn.dataset.tab}`));
    })
  );
}

// ------------------------------------------------------------------ forms
function bindForms() {
  // Regulator ------------------------------------------------------
  onSubmit("#registerProducer", (f, btn, form) => {
    const address = requireAddress(f.get("address"));
    const capacity = BigInt(f.get("capacity"));
    return run("Register producer", (c, r) =>
      r.registerProducer(address, f.get("name").trim(), f.get("meterId").trim(), f.get("location").trim(), capacity), btn)
      .then(() => { form.reset(); return loadNames(); });
  });

  onSubmit("#registerBuyer", (f, btn, form) => {
    const address = requireAddress(f.get("address"));
    return run("Register buyer", (c, r) => r.registerBuyer(address, f.get("name").trim()), btn)
      .then(() => { form.reset(); return loadNames(); });
  });

  $("#removeBuyerBtn").addEventListener("click", (e) => {
    try {
      const form = $("#registerBuyer");
      const address = requireAddress(form.removeAddress.value, "buyer address");
      run("Remove buyer", (c, r) => r.removeBuyer(address, form.removeReason.value.trim()), e.target);
    } catch (err) { toast(err.message, "err"); }
  });

  onSubmit("#suspendProducer", (f, btn) => {
    const address = requireAddress(f.get("address"));
    return run("Suspend producer", (c, r) => r.suspendProducer(address, f.get("reason").trim()), btn);
  });

  $("#reinstateBtn").addEventListener("click", (e) => {
    try {
      const address = requireAddress($("#suspendProducer").address.value);
      run("Reinstate producer", (c, r) => r.reinstateProducer(address), e.target);
    } catch (err) { toast(err.message, "err"); }
  });

  onSubmit("#setChecker", (f, btn) => {
    const address = requireAddress(f.get("address"));
    return run("Set Data Checker", (c, r) => r.setDataChecker(address), btn).then(loadNames);
  });

  $("#pauseBtn").addEventListener("click", (e) => run("Pause", (c) => c.pause(), e.target));
  $("#unpauseBtn").addEventListener("click", (e) => run("Unpause", (c) => c.unpause(), e.target));

  // Producer -------------------------------------------------------
  const fileInput = $("#submitFile input[type=file]");
  fileInput.addEventListener("change", async () => {
    try {
      const sub = await readSubmission(fileInput.files[0]);
      $("#filePreview").innerHTML = `${sub.rows.length} hourly rows, ${totalKWh(sub)} kWh,
        ${fmtTime(sub.periodStart)} → ${fmtTime(sub.periodEnd)}<br>dataHash <span class="mono">${hashSubmission(sub)}</span>`;
    } catch (err) {
      $("#filePreview").textContent = err.message;
    }
  });

  onSubmit("#submitFile", async (f, btn) => {
    const sub = await readSubmission(fileInput.files[0]);
    const me = await state.signer?.getAddress();
    if (me && sub.producer.toLowerCase() !== me.toLowerCase()) {
      throw new Error(`This file belongs to ${short(sub.producer)}, not the connected account.`);
    }
    const hash = hashSubmission(sub);
    await run("Submit reading", (c) => c.submitReading(sub.periodStart, sub.periodEnd, totalKWh(sub), hash), btn);
    toast(`Give the Data Checker this file as data/submissions/${hash}.json`);
  });

  onSubmit("#submitManual", (f, btn) => {
    const start = Math.floor(new Date(f.get("start") + "Z").getTime() / 1000);
    const end = Math.floor(new Date(f.get("end") + "Z").getTime() / 1000);
    if (!(end > start)) throw new Error("Period end must be after period start.");
    const hash = ethers.keccak256(ethers.toUtf8Bytes(f.get("raw")));
    return run("Submit reading", (c) => c.submitReading(start, end, BigInt(f.get("energy")), hash), btn);
  });

  // Delegated buttons inside the generated tables ------------------
  document.body.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-action]");
    if (!btn) return;
    const id = BigInt(btn.dataset.id);
    const field = (name) => btn.closest("tr").querySelector(`[name=${name}]`)?.value.trim() ?? "";
    try {
      switch (btn.dataset.action) {
        case "approve": return run(`Approve reading #${id}`, (c) => c.approveReading(id), btn);
        case "flag": return run(`Flag reading #${id}`, (c) => c.flagReading(id, field("reason")), btn);
        case "review-approve": return run(`Approve flagged #${id}`, (c) => c.reviewFlaggedReading(id, true), btn);
        case "review-reject": return run(`Reject flagged #${id}`, (c) => c.reviewFlaggedReading(id, false), btn);
        case "transfer": {
          const to = requireAddress(field("to"), "receiver");
          return run(`Transfer certificate #${id}`, (c) => c.transferCertificate(id, to), btn);
        }
        case "retire": return run(`Retire certificate #${id}`, (c) => c.retireCertificate(id, field("note")), btn);
        case "show-cert": {
          $("#certLookup").id.value = String(id);
          document.querySelector('#tabs button[data-tab="public"]').click();
          return showCertificate(id);
        }
      }
    } catch (err) { toast(err.message, "err"); }
  });

  // Public ---------------------------------------------------------
  onSubmit("#certLookup", (f) => showCertificate(BigInt(f.get("id"))));
  onSubmit("#producerLookup", (f) => showProducer(requireAddress(f.get("address"))));
}

async function readSubmission(file) {
  if (!file) throw new Error("Choose a submission file.");
  let sub;
  try { sub = JSON.parse(await file.text()); } catch (_) { throw new Error("File is not valid JSON."); }
  if (!ethers.isAddress(sub.producer) || !Array.isArray(sub.rows) || !sub.periodStart || !sub.periodEnd) {
    throw new Error("Not a submission file (needs producer, periodStart, periodEnd, rows).");
  }
  return sub;
}

// ------------------------------------------------------------------ rendering
async function allReadings() {
  const total = Number(await state.certs.totalReadings());
  const ids = Array.from({ length: total }, (_, i) => i + 1);
  return Promise.all(ids.map((id) => state.certs.getReading(id)));
}

let refreshToken = 0;

/**
 * Reloads everything from the chain and redraws the page. All data is fetched
 * first and only the newest refresh is drawn, so switching accounts quickly
 * can never show one account's data under another account's name.
 */
async function refresh() {
  const token = ++refreshToken;
  const me = state.signer ? await state.signer.getAddress() : null;

  const [roles, readings, totalCerts, paused, checker, retiredEvents, pendingKWh, owned] = await Promise.all([
    detectRoles(me),
    allReadings(),
    state.certs.totalCertificates(),
    state.certs.paused(),
    state.roles.dataChecker(),
    state.certs.queryFilter(state.certs.filters.CertificateRetired()),
    me ? state.certs.getPendingEnergyKWh(me) : 0n,
    me ? state.certs.getCertificatesOf(me).then((ids) => Promise.all(ids.map((id) => state.certs.getCertificate(id)))) : [],
  ]);
  if (token !== refreshToken) return; // a newer refresh has started
  renderRoles(me, roles);

  // Stats
  const count = (s) => readings.filter((r) => Number(r.status) === s).length;
  const approvedKWh = readings.filter((r) => Number(r.status) === 1).reduce((s, r) => s + r.energyKWh, 0n);
  const retired = retiredEvents.length;
  $("#stats").innerHTML = [
    [totalCerts, "certificates issued (1 MWh each)"],
    [retired, "certificates retired"],
    [`${approvedKWh.toLocaleString()} kWh`, "verified clean energy"],
    [readings.length, "readings submitted"],
    [count(2) + count(3), "readings flagged or rejected"],
  ].map(([v, l]) => `<div class="stat"><div class="value">${esc(v)}</div><div class="label">${l}</div></div>`).join("")
    + (paused ? `<div class="stat"><div class="value">Paused</div><div class="label">emergency stop is on</div></div>` : "");

  // Public readings table
  $("#readingsTable").innerHTML = table(
    ["#", "Producer", "Period", "Energy", "Status", "Note"],
    readings.slice().reverse().map((r) => [
      r.id, who(r.producer), `${fmtTime(r.periodStart)}<br>${fmtTime(r.periodEnd)}`,
      `${r.energyKWh.toLocaleString()} kWh`, chip(READING_STATUS[Number(r.status)]), esc(r.flagReason),
    ])
  );

  // Regulator
  $("#currentChecker").innerHTML = who(checker);
  $("#pausedState").textContent = paused ? "PAUSED" : "running";
  $("#flaggedTable").innerHTML = table(
    ["#", "Producer", "Energy", "Reason", "Decision"],
    readings.filter((r) => Number(r.status) === 2).map((r) => [
      r.id, who(r.producer), `${r.energyKWh.toLocaleString()} kWh`, esc(r.flagReason),
      `<div class="inline-form"><button class="small" data-action="review-approve" data-id="${r.id}">Approve</button>
       <button class="small danger" data-action="review-reject" data-id="${r.id}">Reject</button></div>`,
    ]),
    "No flagged readings."
  );

  // Data Checker
  $("#pendingTable").innerHTML = table(
    ["#", "Producer", "Energy", "dataHash", "Decision"],
    readings.filter((r) => Number(r.status) === 0).map((r) => [
      r.id, who(r.producer), `${r.energyKWh.toLocaleString()} kWh`, `<span class="mono">${short(r.dataHash)}</span>`,
      `<div class="inline-form"><button class="small" data-action="approve" data-id="${r.id}">Approve</button>
       <input name="reason" placeholder="Flag reason"><button class="small secondary" data-action="flag" data-id="${r.id}">Flag</button></div>`,
    ]),
    "No pending readings."
  );

  // Producer
  $("#myReadings").innerHTML = me
    ? table(["#", "Period", "Energy", "Status", "Note"],
      readings.filter((r) => r.producer.toLowerCase() === me.toLowerCase()).reverse().map((r) => [
        r.id, `${fmtTime(r.periodStart)} → ${fmtTime(r.periodEnd)}`, `${r.energyKWh.toLocaleString()} kWh`,
        chip(READING_STATUS[Number(r.status)]), esc(r.flagReason),
      ]))
      + `<p class="muted">Energy carried forward (below 1 MWh): ${pendingKWh.toLocaleString()} kWh</p>`
    : `<p class="muted">Choose an account to see its readings.</p>`;

  // Owner
  if (me) {
    $("#ownedTable").innerHTML = table(
      ["#", "From", "Reading", "Issued", "Status", "Actions"],
      owned.map((c) => [
        `<button class="small secondary" data-action="show-cert" data-id="${c.id}">#${c.id}</button>`,
        who(c.producer), `#${c.readingId}`, fmtTime(c.issuedAt), chip(CERT_STATUS[Number(c.status)]),
        Number(c.status) === 0
          ? `<div class="inline-form"><input name="to" placeholder="Buyer 0x..."><button class="small" data-action="transfer" data-id="${c.id}">Transfer</button></div>
             <div class="inline-form"><input name="note" placeholder="Claim note, e.g. FY2026 Scope 2"><button class="small secondary" data-action="retire" data-id="${c.id}">Retire</button></div>`
          : `<span class="muted">Retired: ${esc(c.retirementNote)}</span>`,
      ]),
      "This account owns no certificates."
    );
  } else {
    $("#ownedTable").innerHTML = `<p class="muted">Choose an account to see its certificates.</p>`;
  }
}

async function detectRoles(me) {
  const m = { regulator: false, producer: false, producerStatus: 0, buyer: false, checker: false };
  if (me) {
    const [regulator, producer, buyer, checker] = await Promise.all([
      state.roles.isRegulator(me), state.roles.getProducer(me), state.roles.isBuyer(me), state.roles.isDataChecker(me),
    ]);
    Object.assign(m, { regulator, buyer, checker, producerStatus: Number(producer.status), producer: Number(producer.status) === 1 });
  }
  return m;
}

function renderRoles(me, m) {
  state.me = m;

  const roles = [m.regulator && "Regulator", m.producerStatus && `Producer (${PRODUCER_STATUS[m.producerStatus]})`,
    m.buyer && "Buyer", m.checker && "Data Checker"].filter(Boolean);
  $("#whoami").innerHTML = me
    ? `${who(me)} · role: <strong>${roles.join(", ") || "none (public)"}</strong>`
    : "Not connected (read-only)";

  const notes = { regulator: m.regulator, producer: m.producer, checker: m.checker };
  document.querySelectorAll(".role-note[data-role]").forEach((el) => {
    const ok = notes[el.dataset.role];
    el.classList.toggle("ok", !!ok);
  });
}

async function showCertificate(id) {
  const out = $("#certResult");
  try {
    const c = await state.certs.getCertificate(id);
    const [issued, transfers, retired] = await Promise.all([
      state.certs.queryFilter(state.certs.filters.CertificateIssued(id)),
      state.certs.queryFilter(state.certs.filters.CertificateTransferred(id)),
      state.certs.queryFilter(state.certs.filters.CertificateRetired(id)),
    ]);
    const events = [...issued, ...transfers, ...retired].sort((a, b) => a.blockNumber - b.blockNumber || a.index - b.index);
    const items = await Promise.all(events.map(async (e) => {
      const block = await e.getBlock();
      const when = fmtTime(block.timestamp);
      if (e.fragment.name === "CertificateIssued") return `<li>${when} · <strong>Issued</strong> to ${who(e.args.producer)} from reading #${e.args.readingId}</li>`;
      if (e.fragment.name === "CertificateTransferred") return `<li>${when} · <strong>Transferred</strong> ${who(e.args.from)} → ${who(e.args.to)}</li>`;
      return `<li>${when} · <strong>Retired</strong> by ${who(e.args.owner)}: “${esc(e.args.note)}”</li>`;
    }));
    out.innerHTML = `<p>Certificate #${c.id} ${chip(CERT_STATUS[Number(c.status)])} · owner ${who(c.owner)} · produced by ${who(c.producer)}</p>
      <ul class="timeline">${items.join("")}</ul>`;
  } catch (err) {
    out.innerHTML = `<p class="muted">${esc(decodeError(err))}</p>`;
  }
}

async function showProducer(address) {
  const p = await state.roles.getProducer(address);
  const status = PRODUCER_STATUS[Number(p.status)];
  $("#producerResult").innerHTML = Number(p.status) === 0
    ? `<p class="muted">Not a registered producer.</p>`
    : `<p><strong>${esc(p.name)}</strong> ${chip(status)}<br>Meter ${esc(p.meterId)} · ${esc(p.location)} · ${p.capacityKW} kW<br>
       <span class="muted">Registered ${fmtTime(p.registeredAt)}</span></p>`;
}

init();
