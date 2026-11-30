"""
Green Cert Registry: public explorer (Streamlit)

A read-only view of the deployed contracts that anyone can open in a browser,
without a wallet. It shows every reading, certificate, certificate history
(rebuilt from on-chain events) and registered member.

Run locally:
    streamlit run streamlit_app.py

Configuration (Streamlit secrets or environment variables, all optional):
    DEPLOYMENT_FILE  addresses + ABIs from scripts/deploy.js
                     (default: deployments/sepolia.json if present, else deployments/localhost.json)
    RPC_URL          blockchain endpoint (default: a public Sepolia node for
                     Sepolia, http://127.0.0.1:8545 for a local chain)

The app never holds a private key and cannot change anything on chain.
Actions (submit, approve, transfer, retire) are done with the web interface
in frontend/ (MetaMask) or the Python tools in data-checker/.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import streamlit as st
from web3 import Web3

ROOT = Path(__file__).resolve().parent
SEPOLIA_CHAIN_ID = 11155111
PUBLIC_SEPOLIA_RPC = "https://ethereum-sepolia-rpc.publicnode.com"
LOG_CHUNK = 10_000  # public nodes limit how many blocks one event search may cover

READING_STATUS = ["Pending", "Approved", "Flagged", "Rejected"]
CERT_STATUS = ["Active", "Retired"]
PRODUCER_STATUS = ["None", "Active", "Suspended"]
STATUS_ICON = {"Pending": "🕒", "Approved": "✅", "Flagged": "⚠️", "Rejected": "⛔", "Active": "🟢", "Retired": "🔒",
               "Suspended": "⏸️"}

st.set_page_config(page_title="Green Cert Registry", page_icon="🌱", layout="wide")


# ----------------------------------------------------------------------
# Configuration and connection
# ----------------------------------------------------------------------

def setting(name: str) -> str | None:
    """Reads a setting from Streamlit secrets first, then the environment."""
    try:
        if name in st.secrets:
            return str(st.secrets[name])
    except Exception:  # no secrets file: fine when running locally
        pass
    return os.getenv(name)


def deployment_path() -> Path:
    configured = setting("DEPLOYMENT_FILE")
    if configured:
        return ROOT / configured
    sepolia = ROOT / "deployments" / "sepolia.json"
    return sepolia if sepolia.exists() else ROOT / "deployments" / "localhost.json"


@st.cache_resource
def connect():
    path = deployment_path()
    if not path.exists():
        return None, None, None, f"No deployment file found at `{path.relative_to(ROOT)}`. Deploy the contracts first."
    deployment = json.loads(path.read_text())
    default_rpc = PUBLIC_SEPOLIA_RPC if deployment["chainId"] == SEPOLIA_CHAIN_ID else "http://127.0.0.1:8545"
    w3 = Web3(Web3.HTTPProvider(setting("RPC_URL") or default_rpc, request_kwargs={"timeout": 30}))
    if not w3.is_connected():
        return None, None, deployment, "Cannot reach the blockchain node. Check RPC_URL."
    if w3.eth.chain_id != deployment["chainId"]:
        return None, None, deployment, (f"The node is chain {w3.eth.chain_id} but the deployment file is for "
                                        f"chain {deployment['chainId']}.")
    c = deployment["contracts"]
    roles = w3.eth.contract(address=c["RoleRegistry"]["address"], abi=c["RoleRegistry"]["abi"])
    certs = w3.eth.contract(address=c["CertificateRegistry"]["address"], abi=c["CertificateRegistry"]["abi"])
    if not w3.eth.get_code(certs.address):
        return None, None, deployment, "The contracts in the deployment file do not exist on this chain (was it reset?)."
    return w3, (roles, certs), deployment, None


w3, contracts, deployment, error = connect()


# ----------------------------------------------------------------------
# Data loading (cached for 30 s so the public site stays fast)
# ----------------------------------------------------------------------

def get_events(event, from_block: int, **filters) -> list:
    """Event search split into chunks, because public RPC nodes cap the block range."""
    latest = w3.eth.block_number
    logs, start = [], from_block
    while start <= latest:
        end = min(start + LOG_CHUNK - 1, latest)
        logs += event.get_logs(from_block=start, to_block=end, argument_filters=filters or None)
        start = end + 1
    return logs


@st.cache_data(ttl=30, show_spinner="Reading the blockchain…")
def load_all():
    roles, certs = contracts
    start = int(deployment.get("deployBlock", 0))

    # Names of members, from registration events
    names = {deployment["regulator"].lower(): "Regulator"}
    producers, buyers = {}, {}
    for e in get_events(roles.events.ProducerRegistered, start):
        names[e.args.producer.lower()] = e.args.name
        producers[e.args.producer] = e.args.name
    for e in get_events(roles.events.BuyerRegistered, start):
        names[e.args.buyer.lower()] = e.args.name
        buyers[e.args.buyer] = e.args.name
    for e in get_events(roles.events.DataCheckerUpdated, start):
        names[e.args.newChecker.lower()] = "Data Checker"

    readings = []
    for i in range(1, certs.functions.totalReadings().call() + 1):
        r = certs.functions.getReading(i).call()
        readings.append({
            "id": r[0], "producer": r[1], "start": r[2], "end": r[3], "energy": r[4],
            "hash": "0x" + r[5].hex().removeprefix("0x"), "status": READING_STATUS[r[6]], "note": r[7],
        })

    certificates = []
    for i in range(1, min(certs.functions.totalCertificates().call(), 500) + 1):
        c = certs.functions.getCertificate(i).call()
        certificates.append({
            "id": c[0], "reading": c[1], "producer": c[2], "owner": c[3], "issued": c[4],
            "status": CERT_STATUS[c[5]], "retiredBy": c[6], "note": c[7],
        })

    member_rows = []
    for address, name in producers.items():
        p = roles.functions.getProducer(address).call()
        member_rows.append({"Name": name, "Role": "Producer", "Status": PRODUCER_STATUS[p[4]],
                            "Capacity (kW)": p[3], "Meter": p[1], "Location": p[2], "Address": address})
    for address, name in buyers.items():
        active = roles.functions.isBuyer(address).call()
        member_rows.append({"Name": name, "Role": "Buyer", "Status": "Active" if active else "Removed",
                            "Capacity (kW)": None, "Meter": "", "Location": "", "Address": address})

    return {
        "names": names, "readings": readings, "certificates": certificates, "members": member_rows,
        "paused": certs.functions.paused().call(), "checker": roles.functions.dataChecker().call(),
        "block": w3.eth.block_number,
    }


@st.cache_data(ttl=30, show_spinner="Loading history…")
def certificate_history(certificate_id: int) -> list[dict]:
    _, certs = contracts
    start = int(deployment.get("deployBlock", 0))
    events = (get_events(certs.events.CertificateIssued, start, certificateId=certificate_id)
              + get_events(certs.events.CertificateTransferred, start, certificateId=certificate_id)
              + get_events(certs.events.CertificateRetired, start, certificateId=certificate_id))
    events.sort(key=lambda e: (e.blockNumber, e.logIndex))
    history = []
    for e in events:
        when = w3.eth.get_block(e.blockNumber).timestamp
        history.append({"when": when, "event": e.event, "args": dict(e.args), "tx": e.transactionHash.hex()})
    return history


# ----------------------------------------------------------------------
# Formatting helpers
# ----------------------------------------------------------------------

def fmt_time(ts: int) -> str:
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def short(address: str) -> str:
    return f"{address[:6]}…{address[-4:]}"


def who(address: str, names: dict) -> str:
    if not address or int(address, 16) == 0:
        return "–"
    name = names.get(address.lower())
    return f"{name} ({short(address)})" if name else short(address)


def explorer(kind: str, value: str) -> str | None:
    if deployment and deployment["chainId"] == SEPOLIA_CHAIN_ID:
        value = value if value.startswith("0x") else "0x" + value
        return f"https://sepolia.etherscan.io/{kind}/{value}"
    return None


# ----------------------------------------------------------------------
# Page
# ----------------------------------------------------------------------

st.title("🌱 Green Cert Registry")
st.caption("Renewable energy certificates with an on-chain history and off-chain data checks · "
           "CSE 540 Team G3 · public read-only explorer")

if error:
    st.error(error)
    st.stop()

data = load_all()
names = data["names"]
readings, certificates = data["readings"], data["certificates"]
network = "Sepolia test network" if deployment["chainId"] == SEPOLIA_CHAIN_ID else f"local chain {deployment['chainId']}"

with st.sidebar:
    st.subheader("Network")
    st.write(f"**{network}**, block {data['block']:,}")
    for label, key in (("RoleRegistry", "RoleRegistry"), ("CertificateRegistry", "CertificateRegistry")):
        address = deployment["contracts"][key]["address"]
        link = explorer("address", address)
        st.markdown(f"{label}: [{short(address)}]({link})" if link else f"{label}: `{short(address)}`")
    st.write(f"Data Checker: {who(data['checker'], names)}")
    if data["paused"]:
        st.warning("Emergency stop is ON: all actions are paused.")
    if st.button("Refresh"):
        st.cache_data.clear()
        st.rerun()
    st.divider()
    st.caption("This page only reads the blockchain. To submit readings or trade certificates, use the "
               "web interface with MetaMask or the Python tools (see the project README).")

# Key numbers
approved_kwh = sum(r["energy"] for r in readings if r["status"] == "Approved")
cols = st.columns(5)
cols[0].metric("Certificates", len(certificates), help="Certificates issued; 1 certificate = 1 MWh")
cols[1].metric("Retired", sum(c["status"] == "Retired" for c in certificates), help="Used to claim clean energy")
cols[2].metric("Clean kWh", f"{approved_kwh:,}", help="Energy in approved readings")
cols[3].metric("Readings", len(readings), help="Readings submitted by producers")
cols[4].metric("Flagged", sum(r["status"] in ("Flagged", "Rejected") for r in readings),
               help="Flagged by the Data Checker or rejected by the regulator")

tab_readings, tab_certs, tab_members, tab_about = st.tabs(
    ["📊 Readings", "📜 Certificates", "👥 Members", "ℹ️ How it works"])

# --- Readings -----------------------------------------------------------
with tab_readings:
    if not readings:
        st.info("No readings have been submitted yet.")
    else:
        status_filter = st.multiselect("Status", READING_STATUS, default=READING_STATUS)
        rows = [{
            "#": r["id"], "Producer": who(r["producer"], names),
            "Period": f"{fmt_time(r['start'])} → {fmt_time(r['end'])}", "Energy (kWh)": r["energy"],
            "Status": f"{STATUS_ICON[r['status']]} {r['status']}", "Data Checker note": r["note"],
            "Data fingerprint": r["hash"],
        } for r in reversed(readings) if r["status"] in status_filter]
        st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)

        chart = pd.DataFrame([{"Reading": f"#{r['id']}", "Energy (kWh)": r["energy"], "Status": r["status"]}
                              for r in readings])
        st.bar_chart(chart, x="Reading", y="Energy (kWh)", color="Status")

# --- Certificates -------------------------------------------------------
with tab_certs:
    if not certificates:
        st.info("No certificates have been issued yet.")
    else:
        left, right = st.columns([3, 2])
        with left:
            st.subheader("All certificates")
            st.dataframe(pd.DataFrame([{
                "#": c["id"], "Producer": who(c["producer"], names), "Owner": who(c["owner"], names),
                "From reading": c["reading"], "Issued": fmt_time(c["issued"]),
                "Status": f"{STATUS_ICON[c['status']]} {c['status']}", "Claim note": c["note"],
            } for c in certificates]), hide_index=True, use_container_width=True)
        with right:
            st.subheader("Certificate history")
            cert_id = st.number_input("Certificate number", min_value=1, max_value=len(certificates), value=1, step=1)
            c = certificates[cert_id - 1]
            st.markdown(f"**Certificate #{c['id']}** · {STATUS_ICON[c['status']]} {c['status']}  \n"
                        f"Owner: {who(c['owner'], names)}  \nProduced by: {who(c['producer'], names)} "
                        f"(reading #{c['reading']})")
            for h in certificate_history(int(cert_id)):
                a = h["args"]
                if h["event"] == "CertificateIssued":
                    text = f"**Issued** to {who(a['producer'], names)} from reading #{a['readingId']}"
                elif h["event"] == "CertificateTransferred":
                    text = f"**Transferred** {who(a['from'], names)} → {who(a['to'], names)}"
                else:
                    text = f"**Retired** by {who(a['owner'], names)}: “{a['note']}”"
                link = explorer("tx", h["tx"])
                st.markdown(f"- {fmt_time(h['when'])} · {text}" + (f" · [tx]({link})" if link else ""))

# --- Members -------------------------------------------------------------
with tab_members:
    if data["members"]:
        st.dataframe(pd.DataFrame(data["members"]), hide_index=True, use_container_width=True)
    else:
        st.info("No members registered yet.")
    st.caption("Members are added by the regulator after checking their documents off chain. "
               "Nobody can give themselves a role.")

# --- About ---------------------------------------------------------------
with tab_about:
    st.markdown("""
**The problem.** Renewable Energy Certificates (1 certificate = 1 MWh of clean electricity) can be
**double counted** across registries, and **false generation data** can create certificates with no
real energy behind them.

**How this system works**

1. A **regulator** registers verified solar farms (producers) and companies (buyers).
2. A **producer** submits a generation reading with a fingerprint (keccak256 hash) of its raw meter data.
   The contract rejects impossible claims, e.g. more energy than the farm's capacity allows.
3. An off-chain **Data Checker** compares the raw data with sunlight measurements and either approves
   the reading (certificates are issued, 1 per 1000 kWh) or flags it for the regulator.
4. Certificates can be **sold** only to registered buyers and **retired** once to claim the clean energy.
   A retired certificate is locked forever, so it can never be counted twice.
5. **Everyone** can verify any certificate's full history, which is what this page shows.
""")
