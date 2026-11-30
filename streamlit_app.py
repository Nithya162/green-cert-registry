"""
Green Certificate Registry: interactive demo (Streamlit)

Anyone can open this app and try the whole system: no wallet, keys or test
ETH. Each visitor gets a private blockchain running the real smart contracts
(see app/demo_chain.py), with demo members already registered.

    streamlit run streamlit_app.py

Pages
    Guided demo       six one-click steps that tell the full story
    Try it yourself   act as any stakeholder and do anything that role may do
    Registry          public view of every reading, certificate and member
    How it works      the problem, the design, and what is checked where
"""

from __future__ import annotations

import io
import sys
import warnings
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import streamlit as st

warnings.filterwarnings("ignore", category=DeprecationWarning)
sys.path.insert(0, str(Path(__file__).resolve().parent / "app"))

from demo_chain import (FAKE_TYPES, SAMPLE_DAYS, DemoChain, Outcome,  # noqa: E402
                        fmt_day, fmt_time)

st.set_page_config(page_title="Green Certificate Registry", page_icon="🌱", layout="wide")

# ----------------------------------------------------------------------
# Styling: light, professional, ASU maroon accents
# ----------------------------------------------------------------------
MAROON, MAROON_LIGHT, MAROON_TINT, GOLD = "#8C1D40", "#F3E3E8", "#FBF4F6", "#FFC627"

st.markdown(f"""
<style>
  .block-container {{ padding-top: 2rem; max-width: 1200px; }}
  h1, h2, h3 {{ color: #2B2B2B; letter-spacing: -0.01em; }}
  .gc-hero {{
    background: linear-gradient(135deg, {MAROON_TINT} 0%, #FFFFFF 70%);
    border: 1px solid {MAROON_LIGHT}; border-left: 6px solid {MAROON};
    border-radius: 12px; padding: 22px 26px; margin-bottom: 18px;
  }}
  .gc-hero .eyebrow {{ color: {MAROON}; font-size: 0.8rem; font-weight: 700;
    letter-spacing: .08em; text-transform: uppercase; }}
  .gc-hero h1 {{ margin: 4px 0 6px; font-size: 2rem; }}
  .gc-hero p {{ margin: 0; color: #555; font-size: 1.02rem; max-width: 820px; }}
  .gc-gold {{ display:inline-block; width:44px; height:4px; background:{GOLD}; border-radius:2px; margin:10px 0 2px; }}
  .gc-stats {{ display:flex; flex-wrap:wrap; gap:12px; margin: 4px 0 18px; }}
  .gc-stat {{ flex: 1 1 150px; background:#FFFFFF; border:1px solid {MAROON_LIGHT}; border-radius:10px;
    padding:12px 16px; }}
  .gc-stat .v {{ color:{MAROON}; font-size:1.7rem; font-weight:700; line-height:1.2; }}
  .gc-stat .l {{ font-weight:600; font-size:.9rem; color:#2B2B2B; }}
  .gc-stat .h {{ color:#777; font-size:.78rem; }}
  .gc-step-num {{ display:inline-flex; align-items:center; justify-content:center; width:28px; height:28px;
    border-radius:50%; background:{MAROON}; color:#fff; font-weight:700; margin-right:10px; font-size:.9rem; }}
  .gc-step-num.done {{ background:#2E7D4F; }}
  .gc-who {{ display:inline-block; background:{MAROON_LIGHT}; color:{MAROON}; border-radius:999px;
    padding:1px 10px; font-size:.78rem; font-weight:600; margin-left:6px; }}
  .gc-muted {{ color:#666; font-size:.92rem; }}
  .gc-timeline {{ border-left: 3px solid {MAROON_LIGHT}; margin: 6px 0 0 6px; padding-left: 14px; }}
  .gc-timeline div {{ margin-bottom: 8px; }}
  .gc-timeline b {{ color: {MAROON}; }}
  button[data-baseweb="tab"] p {{ font-size: 1rem; font-weight: 600; }}
  .gc-newhere {{ font-size: 1.12rem; font-weight: 600; color: #2B2B2B; margin: 2px 0 16px; }}
  .gc-newhere b {{ color: {MAROON}; }}
  .gc-side-intro {{ font-size: 1rem; line-height: 1.5; color: #3D3D3D; margin-bottom: 14px; }}
  .gc-flow {{ display:flex; flex-wrap:wrap; align-items:stretch; gap:8px; margin: 0 0 12px; }}
  .gc-flow-step {{ flex:1 1 220px; display:flex; gap:10px; align-items:flex-start; background:{MAROON_TINT};
    border:1px solid {MAROON_LIGHT}; border-radius:10px; padding:10px 12px; }}
  .gc-flow-step span {{ flex:none; width:24px; height:24px; border-radius:50%; background:{MAROON}; color:#fff;
    display:inline-flex; align-items:center; justify-content:center; font-weight:700; font-size:.8rem; }}
  .gc-flow-step b {{ display:block; font-size:.92rem; }}
  .gc-flow-step small {{ color:#666; }}
  .gc-flow-arrow {{ align-self:center; color:{MAROON}; font-weight:700; }}
  @media (max-width: 700px) {{ .gc-flow-arrow {{ display:none; }} }}
  .gc-kv {{ background:#FFFFFF; border:1px solid {MAROON_LIGHT}; border-radius:10px; padding:10px 12px;
    margin-bottom:12px; font-size:.84rem; }}
  .gc-kv-title {{ color:{MAROON}; font-weight:700; font-size:.78rem; letter-spacing:.06em;
    text-transform:uppercase; margin-bottom:6px; }}
  .gc-kv-row {{ display:flex; justify-content:space-between; gap:10px; padding:4px 0;
    border-top:1px solid #F4ECEF; }}
  .gc-kv-row:first-of-type {{ border-top:none; }}
  .gc-kv-row span:first-child {{ color:#555; }}
  .gc-kv-row span:last-child {{ text-align:right; }}
  .gc-kv small {{ color:#999; }}
  .gc-kv code {{ font-size:.78rem; color:{MAROON}; background:{MAROON_TINT}; }}
</style>
""", unsafe_allow_html=True)

STATUS_COLORS = {
    "Approved": ("#1E6B40", "#E4F3EA"), "Active": ("#1E6B40", "#E4F3EA"),
    "Pending": ("#5B5B5B", "#EFEFEF"), "Flagged": ("#8A5A00", "#FFF4D6"),
    "Rejected": (MAROON, MAROON_LIGHT), "Retired": ("#4A4A4A", "#E9E9E9"),
    "Suspended": ("#8A5A00", "#FFF4D6"), "Removed": ("#4A4A4A", "#E9E9E9"),
}


def styled(df: pd.DataFrame, column: str = "Status"):
    """Colours the status column like small badges."""
    def colour(value):
        fg, bg = STATUS_COLORS.get(value, ("#2B2B2B", "transparent"))
        return f"color: {fg}; background-color: {bg}; font-weight: 600"
    return df.style.map(colour, subset=[column]) if column in df else df


# ----------------------------------------------------------------------
# Session: one private blockchain per visitor
# ----------------------------------------------------------------------

def chain() -> DemoChain:
    if "chain" not in st.session_state:
        with st.spinner("Starting your private blockchain and deploying the smart contracts…"):
            st.session_state.chain = DemoChain()
            st.session_state.tour = {}
    return st.session_state.chain


def reset():
    for key in ("chain", "tour", "results", "last"):
        st.session_state.pop(key, None)


def flash(key: str, outcome):
    """Remembers a result and reruns so every number on the page is fresh."""
    st.session_state.setdefault("results", {})[key] = outcome
    st.session_state.last = key
    st.rerun()


def show_flash(key: str, sticky: bool = False):
    """Shows the result stored under `key`. Guided steps are sticky (stay visible);
    other results only show right after their own action."""
    if not sticky and st.session_state.get("last") != key:
        return
    outcome = st.session_state.get("results", {}).get(key)
    if outcome is None:
        return
    if isinstance(outcome, tuple):  # step 5: double claim + fake reading
        double, fake, results = outcome
        st.error(f"**Double claim blocked.** {double.message}")
        if double.detail:
            st.caption(f"Smart contract response: `{double.detail}`")
        if fake.ok:
            st.info("Fake reading submitted (power at 2 am), then checked by the Data Checker:")
            show_checker_results(results)
        return
    if isinstance(outcome, Outcome):
        if outcome.ok:
            st.success(outcome.message)
            if outcome.tx_line:
                st.caption(outcome.tx_line)
        else:
            st.error(f"**Blocked.** {outcome.message}")
            if outcome.detail:
                st.caption(f"Smart contract response: `{outcome.detail}`")
    elif isinstance(outcome, list):
        show_checker_results(outcome)


def show_checker_results(results: list):
    if not results:
        st.info("There were no readings waiting for the Data Checker.")
    for r in results:
        if r["approved"]:
            st.success(f"Reading #{r['reading']} ({r['farm']}): **{r['result']}**. The data is consistent with "
                       f"the sunlight measurements and the farm's capacity.")
        else:
            st.warning(f"Reading #{r['reading']} ({r['farm']}): **{r['result']}**")
            for reason in r["reasons"][:3]:
                st.markdown(f"- {reason}")
            if len(r["reasons"]) > 3:
                st.caption(f"…and {len(r['reasons']) - 3} more issue(s)")


c = chain()
tour = st.session_state.tour
TODAY_DATE = datetime.now(timezone.utc).date()
TODAY = TODAY_DATE.isoformat()

# ----------------------------------------------------------------------
# Header and key numbers
# ----------------------------------------------------------------------
st.markdown("""
<div class="gc-hero">
  <div class="eyebrow">CSE 540 · Engineering Blockchain Applications · Team G3</div>
  <h1>Green Certificate Registry</h1>
  <p>Renewable Energy Certificates (1 certificate = 1 MWh of clean electricity) on a blockchain.
  Every certificate has one owner and a permanent history, so it can never be sold or claimed twice,
  and meter data is checked before any certificate is created.</p>
  <div class="gc-gold"></div>
</div>
""", unsafe_allow_html=True)

st.markdown("""
<div class="gc-flow">
  <div class="gc-flow-step"><span>1</span><div><b>A solar farm reports its energy</b>
    <small>Hourly meter data; only its fingerprint goes on the blockchain</small></div></div>
  <div class="gc-flow-arrow">→</div>
  <div class="gc-flow-step"><span>2</span><div><b>An independent checker verifies it</b>
    <small>Sunlight, capacity and consistency checks catch fake data</small></div></div>
  <div class="gc-flow-arrow">→</div>
  <div class="gc-flow-step"><span>3</span><div><b>Certificates are issued, sold and used once</b>
    <small>1 per MWh; a used certificate is locked forever</small></div></div>
</div>
<p class="gc-newhere">New here? Start with the <b>Guided demo</b>, then try your own data.</p>
""", unsafe_allow_html=True)

s = c.stats()
stats_cards = [
    (s["certificates"], "Certificates issued", "1 certificate = 1 MWh"),
    (s["retired"], "Certificates retired", "claimed, locked forever"),
    (f"{s['kwh']:,}", "Verified kWh", "approved by the Data Checker"),
    (s["readings"], "Meter readings", "submitted by farms"),
    (s["flagged"], "Flagged / rejected", "suspicious data stopped"),
]
st.markdown('<div class="gc-stats">' + "".join(
    f'<div class="gc-stat"><div class="v">{v}</div><div class="l">{label}</div><div class="h">{hint}</div></div>'
    for v, label, hint in stats_cards) + "</div>", unsafe_allow_html=True)
if s["paused"]:
    st.warning("The regulator has paused the registry (emergency stop). Unpause it under "
               "**Try it yourself → Regulator**.")

def short(address: str) -> str:
    return f"{address[:6]}…{address[-4:]}"


with st.sidebar:
    info = c.info()
    st.markdown("### System overview")
    st.markdown('<p class="gc-side-intro">Each session runs its own private blockchain with the project\'s '
                'compiled contracts. State is isolated per visitor and resets on restart.</p>',
                unsafe_allow_html=True)


    def kv(rows, title):
        items = "".join(f'<div class="gc-kv-row"><span>{k}</span><span>{v}</span></div>' for k, v in rows)
        st.markdown(f'<div class="gc-kv"><div class="gc-kv-title">{title}</div>{items}</div>',
                    unsafe_allow_html=True)

    kv([("Runtime", "Private EVM (py-evm)"), ("Chain ID", f"<code>{info['chain_id']}</code>"),
        ("Latest block", f"<code>#{info['block']}</code>")], "Network")
    kv([("RoleRegistry", f"<code>{short(info['roles'])}</code>"),
        ("CertificateRegistry", f"<code>{short(info['certs'])}</code>"),
        ("Compiler", "Solidity 0.8.24"), ("Libraries", "OpenZeppelin 5: AccessControl, Pausable")],
       "Smart contracts")
    kv([("Data Checker", "Python rule engine"), ("Integrity", "keccak256 data fingerprint"),
        ("Rules", "night output, output vs. sunlight, capacity, spikes")], "Off-chain oracle")

    accounts = ["Regulator", "Data Checker", "Sunny Farm", "Windy Farm", *c.custom_farms,
                "Company X", "Company Y", "Shady Farm"]
    kv([(f"{n}<br><small>{c.role_of[n]}</small>", f"<code>{short(c.address[n])}</code>") for n in accounts],
       "Accounts")

    if c.last_tx:
        kv([("Hash", f"<code>{c.last_tx.tx[:10]}…{c.last_tx.tx[-4:]}</code>"), ("Block", f"#{c.last_tx.block}"),
            ("Gas used", f"{c.last_tx.gas:,}")], "Last transaction")
    st.divider()
    if st.button("Restart the demo", width="stretch", help="Start again with a fresh blockchain"):
        reset()
        st.rerun()
    st.caption("CSE 540 · Team G3 · Arizona State University")

tab_tour, tab_own, tab_try, tab_registry, tab_how = st.tabs(
    ["Guided demo", "Process your own data", "Try it yourself", "Registry", "How it works"])

# ----------------------------------------------------------------------
# Guided demo
# ----------------------------------------------------------------------

def step(number: int, title: str, who: str, text: str, done: bool, enabled: bool, button: str, key: str):
    """Renders one guided step; returns True when its button is clicked."""
    with st.container(border=True):
        badge = "done" if done else ""
        st.markdown(f'<span class="gc-step-num {badge}">{"✓" if done else number}</span>'
                    f'<b style="font-size:1.08rem">{title}</b><span class="gc-who">{who}</span>',
                    unsafe_allow_html=True)
        st.markdown(f'<div class="gc-muted" style="margin:6px 0 10px 38px">{text}</div>', unsafe_allow_html=True)
        clicked = False
        cols = st.columns([1, 3])
        with cols[0]:
            clicked = st.button(button, key=f"btn_{key}", disabled=not enabled or done, type="primary",
                                width="stretch")
        with cols[1]:
            if not enabled and not done:
                st.caption("Complete the previous step first.")
        show_flash(key, sticky=True)
        return clicked


with tab_tour:
    st.markdown("#### Follow the life of one certificate in six steps")
    st.caption("Each button performs a real blockchain transaction. Read the explanation, click, and see what happens.")

    def free_day(name: str):
        """A day this farm can still report (a sample day, else today), or None."""
        if c.producer_status(name) != "Active":
            return None
        today_start = int(datetime.combine(TODAY_DATE, datetime.min.time(), timezone.utc).timestamp())
        return c.next_free_day(name) or (TODAY if c.last_period_end(name) <= today_start else None)

    def tour_farm() -> tuple[str, str]:
        """Farm and day for the tour: the first farm that can still report a day."""
        if "farm" in tour:
            return tour["farm"], tour["day"]
        for name in ("Sunny Farm", "Windy Farm", *c.custom_farms):
            if free_day(name):
                return name, free_day(name)
        return "Sunny Farm", TODAY

    farm_t, _ = tour_farm()
    if step(1, "A solar farm reports its energy", farm_t,
            f"{farm_t} sends one day of hourly meter readings. Only a fingerprint (hash) of the raw data is "
            "stored on the blockchain, so the data can never be secretly edited later.",
            tour.get(1, False), True, "Submit meter data", "t1"):
        farm_t, day = tour_farm()
        outcome = c.submit_reading(farm_t, day, None)
        if outcome.ok:
            tour["farm"], tour["day"] = farm_t, day
        tour[1] = outcome.ok
        flash("t1", outcome)

    if step(2, "The Data Checker verifies it", "Data Checker",
            "An independent checker compares the data with sunlight measurements and the farm's capacity. "
            "Valid data is approved and certificates are created: one for every 1,000 kWh.",
            tour.get(2, False), tour.get(1, False), "Run the Data Checker", "t2"):
        results = c.run_data_checker()
        tour[2] = True
        flash("t2", results)

    if step(3, "The farm sells a certificate", f"{farm_t} → Company X",
            "Certificates can only be sold to buyers the regulator has registered. Ownership moves on the "
            "blockchain and the sale becomes part of the certificate's history.",
            tour.get(3, False), tour.get(2, False), "Sell to Company X", "t3"):
        mine = [x for x in c.certificates_of(farm_t) if x["status"] == "Active"]
        if mine:
            cert_id = mine[-1]["id"]
            outcome = c.act(farm_t, c.certs.functions.transferCertificate(cert_id, c.address["Company X"]),
                            f"Certificate #{cert_id} now belongs to Company X.")
            tour["cert"], tour[3] = cert_id, outcome.ok
        else:
            outcome = Outcome(False, f"{farm_t} has no certificates to sell.")
        flash("t3", outcome)

    cert_id = tour.get("cert")
    if step(4, "The company uses it", "Company X",
            "Company X retires the certificate to back its clean-energy claim in a sustainability report. "
            "A retired certificate is locked forever.",
            tour.get(4, False), tour.get(3, False), "Retire the certificate", "t4"):
        outcome = c.act("Company X", c.certs.functions.retireCertificate(cert_id, "FY2026 sustainability report"),
                        f"Certificate #{cert_id} is retired. Its clean energy has been claimed by Company X.")
        tour[4] = outcome.ok
        flash("t4", outcome)

    if step(5, "Someone tries to cheat", "Company X, another farm",
            "Company X tries to claim the same certificate a second time, and another farm submits fake data "
            "(power at 2 am, when there is no sunlight). Watch both get stopped.",
            tour.get(5, False), tour.get(4, False), "Attempt both", "t5"):
        double = c.act("Company X", c.certs.functions.retireCertificate(cert_id, "Claiming it again"), "")
        # The fake goes to another farm (the tour farm has already reported its day)
        candidates = [n for n in ("Windy Farm", "Sunny Farm", *c.custom_farms) if n != farm_t] + [farm_t]
        fake = Outcome(False, "Every farm has already reported today. Restart the demo to try again.")
        for other in candidates:
            if free_day(other):
                fake = c.submit_reading(other, free_day(other), "night")
                if fake.ok:
                    break
        results = c.run_data_checker()
        tour[5] = True
        flash("t5", (double, fake, results))

    if step(6, "The regulator makes the final call", "Regulator",
            "Flagged readings never create certificates. The regulator reviews them and rejects the fake one, "
            "so it can never earn certificates.",
            tour.get(6, False), tour.get(5, False), "Reject flagged reading", "t6"):
        flagged = [r for r in c.readings() if r["status"] == "Flagged"]
        if flagged:
            rid = flagged[-1]["id"]
            outcome = c.act("Regulator", c.certs.functions.reviewFlaggedReading(rid, False),
                            f"Reading #{rid} is rejected for good. No certificates were created for it.")
        else:
            outcome = Outcome(False, "There is no flagged reading to review.")
        tour[6] = outcome.ok
        flash("t6", outcome)

    if tour.get(6):
        st.success("**Tour complete.** Open the **Registry** tab to see the full public record, including "
                   f"certificate #{cert_id}'s history, or explore freely under **Try it yourself**.")


# ----------------------------------------------------------------------
# Process your own data
# ----------------------------------------------------------------------
CHECK_OF_ERROR = {
    "Unauthorized": "Farm is registered and active",
    "ProducerNotActive": "Farm is registered and active",
    "InvalidPeriod": "Period has ended and is valid",
    "PeriodTooLong": "Period has ended and is valid",
    "OverlappingPeriod": "No overlap with the farm's previous reading",
    "ZeroEnergy": "Claimed energy is within physical capacity",
    "EnergyAboveLimit": "Claimed energy is within physical capacity",
    "ExceedsCapacity": "Claimed energy is within physical capacity",
    "DuplicateDataHash": "Data fingerprint has never been used",
    "InvalidDataHash": "Data fingerprint has never been used",
    "EnforcedPause": "Registry is not paused",
}
ONCHAIN_CHECKS = ["Registry is not paused", "Farm is registered and active", "Period has ended and is valid",
                  "Claimed energy is within physical capacity", "Data fingerprint has never been used",
                  "No overlap with the farm's previous reading"]
PRESETS = {"Typical sunny day": "2026-01-05", "Cloudy day": "2026-01-02", "Empty (all zeros)": None}


def preset_table(preset: str, capacity: int) -> pd.DataFrame:
    """24 hourly rows from the sample profile, scaled to the farm's capacity."""
    day = PRESETS[preset]
    if day is None:
        return pd.DataFrame({"Hour": [f"{h:02d}:00" for h in range(24)], "Energy (kWh)": 0.0,
                             "Sunlight (kW/m²)": 0.0})
    scale = capacity / 500
    rows = SAMPLE_DAYS[day]
    return pd.DataFrame({"Hour": [r.timestamp[11:16] for r in rows],
                         "Energy (kWh)": [round(r.energy_kwh * scale, 1) for r in rows],
                         "Sunlight (kW/m²)": [r.irradiance for r in rows]})


def table_from_csv(upload) -> pd.DataFrame:
    df = pd.read_csv(upload)
    cols = {c.lower().strip(): c for c in df.columns}
    energy = next((cols[k] for k in cols if "energy" in k or "kwh" in k), None)
    sun = next((cols[k] for k in cols if "sun" in k or "irr" in k), None)
    if energy is None or sun is None or len(df) != 24:
        raise ValueError("The CSV needs 24 rows and two columns: energy (kWh) and sunlight / irradiance (kW/m²).")
    return pd.DataFrame({"Hour": [f"{h:02d}:00" for h in range(24)],
                         "Energy (kWh)": pd.to_numeric(df[energy], errors="coerce").fillna(0).astype(float),
                         "Sunlight (kW/m²)": pd.to_numeric(df[sun], errors="coerce").fillna(0).astype(float)})


def tick(ok: bool) -> str:
    return "✓ Pass" if ok else "✗ Fail"


def show_pipeline(result: dict):
    st.markdown("#### Processing result")

    with st.container(border=True):
        st.markdown('<span class="gc-step-num done">1</span><b>Data fingerprint</b>'
                    '<span class="gc-who">off chain · producer</span>', unsafe_allow_html=True)
        st.caption("The hourly data is written in a fixed text format and hashed with keccak256. Only this "
                   "32-byte fingerprint goes on chain; any later edit to the data changes it.")
        text = result["canonical"]
        st.code(text if len(text) < 180 else text[:180] + " …", language=None)
        st.markdown(f"Fingerprint (dataHash): `{result['hash']}`")
        st.markdown(f"Metered total: **{result['metered']:,} kWh** · claimed on chain: **{result['claimed']:,} kWh**")

    submit = result["submit"]
    with st.container(border=True):
        st.markdown(f'<span class="gc-step-num {"done" if submit.ok else ""}">2</span><b>Smart contract checks</b>'
                    '<span class="gc-who">on chain · CertificateRegistry.submitReading</span>', unsafe_allow_html=True)
        failed_check = CHECK_OF_ERROR.get(submit.detail.split("(")[0]) if not submit.ok else None
        rows, seen_fail = [], False
        for check in ONCHAIN_CHECKS:
            if submit.ok:
                status = "✓ Pass"
            elif check == failed_check:
                status, seen_fail = "✗ Fail", True
            else:
                status = "· Not reached" if seen_fail else "✓ Pass"
            rows.append({"Check": check, "Result": status})
        st.dataframe(pd.DataFrame(rows).style.map(
            lambda v: "color:#1E6B40;font-weight:600" if v.startswith("✓") else
            ("color:#8C1D40;font-weight:600" if v.startswith("✗") else "color:#888"), subset=["Result"]),
            hide_index=True, width="stretch")
        st.caption(f"Capacity limit for this reading: {result['capacity']:,} kW × {result['hours_used']} h × 105% = "
                   f"{result['max_possible']:,} kWh.")
        if submit.ok:
            st.success(submit.message)
            st.caption(submit.tx_line)
        else:
            st.error(f"**Rejected on chain.** {submit.message}")
            st.caption(f"Smart contract response: `{submit.detail}`")
            st.info("Nothing was recorded. Change the inputs and process again.")
            return

    check = result["check"]
    with st.container(border=True):
        st.markdown(f'<span class="gc-step-num {"done" if check["approved"] else ""}">3</span>'
                    '<b>Data Checker review</b><span class="gc-who">off chain · oracle</span>', unsafe_allow_html=True)
        st.markdown(f"- Fingerprint of the raw data matches the chain: **✓ Pass**\n"
                    f"- Claimed energy equals metered total: **{tick(result['claimed'] == result['metered'])}**")
        hours = pd.DataFrame([{
            "Hour": h["hour"], "Energy (kWh)": round(h["kwh"], 1), "Sunlight": h["sun"],
            "Sunlight explains (kWh)": round(h["expected"], 0),
            "Night output": tick(h["night"]), "Output vs. sunlight": tick(h["sunlight"]),
            "Capacity": tick(h["capacity"]), "Spike": tick(h["spike"])} for h in check["hours"]])
        rule_cols = ["Night output", "Output vs. sunlight", "Capacity", "Spike"]
        st.dataframe(hours.style.format({"Energy (kWh)": "{:,.1f}", "Sunlight": "{:.3f}",
                                         "Sunlight explains (kWh)": "{:,.0f}"}).map(
            lambda v: "color:#1E6B40" if v.startswith("✓") else "color:#8C1D40;font-weight:700;background:#F3E3E8",
            subset=rule_cols), hide_index=True, width="stretch", height=320)
        st.caption("Spike checks compare each hour with this farm's approved output at the same hour "
                   "(active once three days are approved).")

    with st.container(border=True):
        st.markdown(f'<span class="gc-step-num {"done" if check["approved"] else ""}">4</span><b>Outcome</b>'
                    '<span class="gc-who">on chain · approveReading / flagReading</span>', unsafe_allow_html=True)
        if check["approved"]:
            st.success(f"**Approved.** {check['issued']} certificate(s) issued to {check['farm']} "
                       f"(1 per 1,000 kWh). {result['pending_after']:,} kWh carried forward to the next reading.")
        else:
            st.warning("**Flagged.** No certificates were issued. The regulator can approve or reject it under "
                       "**Try it yourself → Regulator**.")
            for reason in check["reasons"][:4]:
                st.markdown(f"- {reason}")
        if check["outcome"].tx_line:
            st.caption(check["outcome"].tx_line)


with tab_own:
    st.markdown("#### Process your own meter data")
    st.caption("Enter a farm and one day of hourly data. The system processes it exactly as it would in "
               "production: data fingerprint → smart contract checks → Data Checker → certificates.")

    col_a, col_b = st.columns([1, 1.6], gap="large")
    with col_a:
        st.markdown("##### 1 · Farm")
        mode = st.radio("Farm", ["Use an existing farm", "Register a new farm"], horizontal=True,
                        label_visibility="collapsed")
        if mode == "Register a new farm":
            with st.form("new_farm", border=True):
                name = st.text_input("Farm name", "Tempe Solar")
                location = st.text_input("Location", "Tempe, AZ")
                capacity_in = st.number_input("Installed capacity (kW)", min_value=10, max_value=100_000,
                                              value=1_000, step=50)
                st.caption("The regulator registers the farm on chain after checking its documents.")
                if st.form_submit_button("Register farm", type="primary"):
                    flash("own_farm", c.add_farm(name, location, int(capacity_in)))
            show_flash("own_farm")
        farms = ["Sunny Farm", "Windy Farm", *c.custom_farms]
        farm = st.selectbox("Farm submitting the reading", farms, index=len(farms) - 1)
        capacity = c.capacity(farm)
        last_end = c.last_period_end(farm)
        st.markdown(f"**{farm}** · {capacity:,} kW · status **{c.producer_status(farm)}**")
        st.caption("Last reported day: " + (fmt_day(last_end - 86400) if last_end else "none yet"))

        st.markdown("##### 2 · Day")
        if last_end > int(datetime.combine(TODAY_DATE, datetime.min.time(), timezone.utc).timestamp()):
            st.info(f"{farm} has already reported today. Register a new farm to submit again, "
                    "or submit anyway to see the overlap check.")
        day = st.date_input("Day of the reading", value=TODAY_DATE, min_value=date(2025, 1, 1),
                            max_value=TODAY_DATE, format="DD/MM/YYYY",
                            help="Defaults to today. Each farm reports each day once, in time order.")
        hours_done = c.completed_hours(day.isoformat())
        if day == TODAY_DATE:
            st.caption(f"Today only hours 00:00–{hours_done:02d}:00 UTC have finished; later rows are ignored.")

        st.markdown("##### 4 · Claim")
        custom_claim = st.checkbox("Claim a custom amount",
                                   help="Claim more (or less) than the meter total, to test over-claiming.")

    with col_b:
        st.markdown("##### 3 · Hourly data")
        p1, p2 = st.columns([1, 1])
        preset = p1.selectbox("Start from", list(PRESETS), help="Profile scaled to the farm's capacity")
        upload = p2.file_uploader("…or upload a CSV (24 rows: energy, sunlight)", type="csv")
        try:
            base = table_from_csv(upload) if upload else preset_table(preset, capacity)
        except ValueError as err:
            st.error(str(err))
            base = preset_table(preset, capacity)
        table = st.data_editor(
            base, key=f"editor_{farm}_{preset}_{upload.name if upload else ''}", hide_index=True,
            width="stretch", height=330, disabled=["Hour"],
            column_config={
                "Energy (kWh)": st.column_config.NumberColumn(min_value=0.0, step=1.0, format="%.1f",
                                                              help="Energy produced in this hour"),
                "Sunlight (kW/m²)": st.column_config.NumberColumn(min_value=0.0, max_value=1.5, step=0.01,
                                                                  format="%.3f",
                                                                  help="Irradiance from the weather sensor; 1.0 = full sun"),
            })
        energy = pd.to_numeric(table["Energy (kWh)"], errors="coerce").fillna(0.0)
        sun = pd.to_numeric(table["Sunlight (kW/m²)"], errors="coerce").fillna(0.0)
        metered = int(round(energy.iloc[:hours_done].sum() * 1000)) // 1000
        st.caption(f"Metered total **{metered:,} kWh** → about **{metered // 1000}** certificate(s). "
                   "Try 100 kWh at 02:00, or double the midday values, to see the checks react.")
        st.download_button("Download as CSV template", table.to_csv(index=False).encode(),
                           file_name="hourly_reading.csv", mime="text/csv")

    claimed = None
    if custom_claim:
        claimed = st.number_input("Energy to claim on chain (kWh)", min_value=1, value=max(metered + 500, 1), step=100)

    if st.button("Process my reading", type="primary", width="stretch"):
        if (energy < 0).any() or (sun < 0).any():
            st.error("Energy and sunlight cannot be negative.")
        elif metered <= 0 and not claimed:
            st.error("The day has no energy. Enter some hourly values first.")
        else:
            hours = [(h, float(energy.iloc[h]), float(sun.iloc[h])) for h in range(24)]
            st.session_state.setdefault("results", {})["own"] = c.process_custom(
                farm, day.isoformat(), hours, claimed)
            st.session_state.last = "own"
            st.rerun()

    own_result = st.session_state.get("results", {}).get("own")
    if own_result and st.session_state.get("last") == "own":
        show_pipeline(own_result)

# ----------------------------------------------------------------------
# Try it yourself
# ----------------------------------------------------------------------
ROLE_HELP = {
    "Regulator": "Registers and suspends members, reviews flagged readings, and can pause the whole registry.",
    "Sunny Farm": "A registered solar farm. Submits meter readings and sells or uses its certificates.",
    "Windy Farm": "A second registered solar farm.",
    "Data Checker": "The independent checker. Approves valid readings (creating certificates) or flags them.",
    "Company X": "A registered buyer. Receives, resells and retires certificates.",
    "Company Y": "A second registered buyer.",
    "Shady Farm": "Not registered. Try anything: the smart contracts will refuse.",
}


THINGS_TO_TRY = {
    "Producer": ["Submit today's honest data, then act as **Data Checker** and run it",
                 "Choose a fake (e.g. *power at night*) and watch it get flagged",
                 "Submit the same day twice: the second is refused",
                 "Sell a certificate to **Company X**, then try **Shady Farm** (refused)"],
    "Buyer": ["Retire a certificate you own with a claim note",
              "Try to retire it again: it is locked forever",
              "Resell an active certificate to the other company"],
    "Data Checker": ["Run the checker on pending readings and read the reasons",
                     "Submit a fake as a farm first to see a flag"],
    "Regulator": ["Reject or approve a flagged reading",
                  "Suspend **Sunny Farm**, then try submitting as Sunny Farm",
                  "Pause the registry, then try selling a certificate"],
    "Not registered": ["Try to submit a reading", "Try to approve a reading", "Try to register yourself"],
}

with tab_try:
    left, right = st.columns([1, 2.2], gap="large")
    with left:
        actors = list(ROLE_HELP)[:3] + c.custom_farms + list(ROLE_HELP)[3:]
        actor = st.selectbox("Act as", actors, index=1)
        st.markdown(f"**Role:** {c.role_of[actor]}")
        st.caption(ROLE_HELP.get(actor, "A farm you registered under “Process your own data”."))
        with st.container(border=True):
            st.markdown("**Things to try**")
            st.markdown("\n".join(f"- {t}" for t in THINGS_TO_TRY[c.role_of[actor]]))
        if c.role_of[actor] == "Producer":
            st.markdown(f"**Status:** {c.producer_status(actor)}")
            pending = c.certs.functions.getPendingEnergyKWh(c.address[actor]).call()
            st.caption(f"Energy waiting for the next certificate: {pending:,} kWh "
                       "(less than 1 MWh is carried forward).")

    with right:
        # Registered buyers first, then accounts that will be refused (to show the check)
        others = [n for n in ("Company X", "Company Y", "Windy Farm", "Sunny Farm", *c.custom_farms, "Shady Farm")
                  if n != actor]

        def certificate_actions(owner: str):
            mine = c.certificates_of(owner)
            st.markdown("##### Certificates you own")
            if not mine:
                st.info("You own no certificates yet.")
                return
            st.dataframe(styled(pd.DataFrame([{
                "Certificate": f"#{x['id']}", "From": c.label(x["producer"]), "Reading": f"#{x['reading']}",
                "Status": x["status"], "Claim note": x["note"]} for x in mine])),
                hide_index=True, width="stretch")
            with st.form(f"cert_{owner}", border=True):
                cols = st.columns([1, 1, 2])
                cert = cols[0].selectbox("Certificate", [x["id"] for x in mine], format_func=lambda i: f"#{i}")
                action = cols[1].radio("Action", ["Sell", "Retire"], horizontal=True)
                to = cols[2].selectbox("Sell to", others, help="Only registered buyers can receive certificates. "
                                       "Try someone else to see it blocked.")
                note = st.text_input("Claim note (for Retire)", "FY2026 sustainability report")
                if st.form_submit_button("Confirm", type="primary"):
                    if action == "Sell":
                        outcome = c.act(owner, c.certs.functions.transferCertificate(cert, c.address[to]),
                                        f"Certificate #{cert} sold to {to}.")
                    else:
                        outcome = c.act(owner, c.certs.functions.retireCertificate(cert, note),
                                        f"Certificate #{cert} retired: “{note}”.")
                    flash("certs", outcome)
            show_flash("certs")

        role = c.role_of[actor]
        if role == "Producer" or actor == "Shady Farm":
            st.markdown("##### Submit a meter reading")
            with st.form(f"submit_{actor}", border=True):
                cols = st.columns(2)
                day = cols[0].date_input("Day of the reading", value=TODAY_DATE, min_value=date(2025, 1, 1),
                                         max_value=TODAY_DATE, format="DD/MM/YYYY",
                                         help="Defaults to today. Each farm reports each day once, in time order.")
                kind = cols[1].selectbox("Data to send", list(FAKE_TYPES),
                                         help="Choose a fake to see how the Data Checker catches it.")
                hours_done = c.completed_hours(day.isoformat())
                if day == TODAY_DATE:
                    st.caption(f"Today's reading covers the hours finished so far: 00:00–{hours_done:02d}:00 UTC. "
                               "The blockchain refuses readings for time that has not happened yet.")
                if st.form_submit_button("Submit reading", type="primary"):
                    flash("submit", c.submit_reading(actor, day.isoformat(), FAKE_TYPES[kind]))
            show_flash("submit")
            if actor != "Shady Farm":
                mine = [r for r in c.readings() if r["producer"].lower() == c.address[actor].lower()]
                if mine:
                    st.markdown("##### Your readings")
                    st.dataframe(styled(pd.DataFrame([{
                        "Reading": f"#{r['id']}", "Day": fmt_day(r["start"]), "Energy (kWh)": f"{r['energy']:,}",
                        "Status": r["status"], "Data Checker note": r["note"]} for r in reversed(mine)])),
                        hide_index=True, width="stretch")
                    waiting = [r for r in mine if r["status"] == "Pending"]
                    if waiting:
                        with st.container(border=True):
                            st.markdown(f"**Next step: Data Checker** · {len(waiting)} reading(s) waiting")
                            st.caption("The independent Data Checker reviews the raw data (fingerprint, claimed "
                                       "total, and every hour against the four rules), then approves the reading "
                                       "and issues certificates, or flags it for the regulator. It signs with its "
                                       "own account, not the farm's.")
                            if st.button("Run the Data Checker now", type="primary", key=f"inline_check_{actor}"):
                                flash("inline_check", c.run_data_checker())
                    show_flash("inline_check")
                certificate_actions(actor)

        elif role == "Buyer":
            certificate_actions(actor)

        elif role == "Data Checker":
            pending = [r for r in c.readings() if r["status"] == "Pending"]
            st.markdown("##### Readings waiting for a decision")
            if pending:
                st.dataframe(pd.DataFrame([{
                    "Reading": f"#{r['id']}", "Farm": c.label(r["producer"]), "Day": fmt_day(r["start"]),
                    "Energy (kWh)": f"{r['energy']:,}"} for r in pending]), hide_index=True, width="stretch")
            else:
                st.info("Nothing to check. Submit a reading as Sunny Farm or Windy Farm first.")
            st.caption("The checker re-computes the data fingerprint, confirms the claimed energy matches the "
                       "meter total, and tests every hour for power at night, output above the sunlight, "
                       "output above capacity, and sudden spikes.")
            if st.button("Run the Data Checker", type="primary", disabled=not pending):
                flash("checker", c.run_data_checker())
            show_flash("checker")

        elif role == "Regulator":
            flagged = [r for r in c.readings() if r["status"] == "Flagged"]
            st.markdown("##### Flagged readings to review")
            if flagged:
                for r in flagged:
                    with st.container(border=True):
                        st.markdown(f"**Reading #{r['id']}** · {c.label(r['producer'])} · {fmt_day(r['start'])} · "
                                    f"{r['energy']:,} kWh")
                        st.caption(f"Data Checker: {r['note']}")
                        a, b, _ = st.columns([1, 1, 3])
                        if a.button("Approve", key=f"ap{r['id']}"):
                            flash("review", c.act("Regulator", c.certs.functions.reviewFlaggedReading(r["id"], True),
                                                  f"Reading #{r['id']} approved after review; certificates issued."))
                        if b.button("Reject", key=f"rj{r['id']}", type="primary"):
                            flash("review", c.act("Regulator", c.certs.functions.reviewFlaggedReading(r["id"], False),
                                                  f"Reading #{r['id']} rejected. It will never earn certificates."))
            else:
                st.info("No flagged readings. Submit fake data as a farm, then run the Data Checker.")
            show_flash("review")

            st.markdown("##### Manage members")
            with st.form("members", border=True):
                cols = st.columns([1.4, 1.4, 2])
                member = cols[0].selectbox("Member", ["Sunny Farm", "Windy Farm", "Company X", "Company Y",
                                                      "Shady Farm"])
                action = cols[1].selectbox("Action", ["Suspend farm", "Reinstate farm", "Remove buyer",
                                                      "Register as buyer", "Register as farm"])
                reason = cols[2].text_input("Reason", "Submitted implausible data")
                if st.form_submit_button("Apply", type="primary"):
                    addr, fn = c.address[member], c.roles.functions
                    call = {
                        "Suspend farm": (fn.suspendProducer(addr, reason), f"{member} is suspended."),
                        "Reinstate farm": (fn.reinstateProducer(addr), f"{member} is active again."),
                        "Remove buyer": (fn.removeBuyer(addr, reason), f"{member} can no longer receive certificates."),
                        "Register as buyer": (fn.registerBuyer(addr, member), f"{member} is now a registered buyer."),
                        "Register as farm": (fn.registerProducer(addr, member, "MTR-NEW", "Tempe, AZ", 500),
                                             f"{member} is now a registered farm."),
                    }[action]
                    flash("members", c.act("Regulator", *call))
            show_flash("members")

            st.markdown("##### Emergency stop")
            paused = c.stats()["paused"]
            st.caption("Pausing freezes every change (readings, sales, retirements) until it is lifted. "
                       "Looking things up still works.")
            if st.button("Unpause the registry" if paused else "Pause the registry", type="secondary"):
                fn = c.certs.functions.unpause() if paused else c.certs.functions.pause()
                flash("pause", c.act("Regulator", fn, "Registry unpaused." if paused else "Registry paused."))
            show_flash("pause")

        if actor == "Shady Farm":
            st.markdown("##### Other things an outsider might try")
            a, b = st.columns(2)
            if a.button("Approve reading #1 myself"):
                flash("shady", c.act("Shady Farm", c.certs.functions.approveReading(1), ""))
            if b.button("Register myself as a buyer"):
                flash("shady", c.act("Shady Farm", c.roles.functions.registerBuyer(c.address["Shady Farm"], "Me"), ""))
            show_flash("shady")

# ----------------------------------------------------------------------
# Registry (public view)
# ----------------------------------------------------------------------
with tab_registry:
    st.caption("Everything on this page is public: anyone can verify any certificate without trusting the farm "
               "or the buyer.")
    certificates = c.certificates()
    left, right = st.columns([1.6, 1], gap="large")
    with left:
        st.markdown("##### Certificates")
        if certificates:
            st.dataframe(styled(pd.DataFrame([{
                "Certificate": f"#{x['id']}", "Produced by": c.label(x["producer"]), "Owner": c.label(x["owner"]),
                "From reading": f"#{x['reading']}", "Status": x["status"], "Claim note": x["note"]}
                for x in certificates])), hide_index=True, width="stretch")
        else:
            st.info("No certificates yet.")
    with right:
        st.markdown("##### Certificate history")
        if certificates:
            pick = st.selectbox("Certificate", [x["id"] for x in certificates], format_func=lambda i: f"#{i}",
                                index=(tour.get("cert", 1) - 1) if tour.get("cert") else 0)
            x = certificates[pick - 1]
            st.markdown(f"Owner **{c.label(x['owner'])}** · status **{x['status']}**")
            lines = "".join(f"<div><b>{event}</b> {text}<br><span class='gc-muted'>{when}</span></div>"
                            for when, event, text in c.history(pick))
            st.markdown(f"<div class='gc-timeline'>{lines}</div>", unsafe_allow_html=True)

    st.markdown("##### Meter readings")
    readings = c.readings()
    st.dataframe(styled(pd.DataFrame([{
        "Reading": f"#{r['id']}", "Farm": c.label(r["producer"]), "Day": fmt_day(r["start"]),
        "Energy (kWh)": f"{r['energy']:,}", "Status": r["status"], "Data Checker note": r["note"],
        "Data fingerprint": r["hash"][:18] + "…"} for r in reversed(readings)])),
        hide_index=True, width="stretch")

    st.markdown("##### Members")
    st.dataframe(styled(pd.DataFrame(c.members())), hide_index=True, width="stretch")

# ----------------------------------------------------------------------
# How it works
# ----------------------------------------------------------------------
with tab_how:
    a, b = st.columns(2, gap="large")
    with a:
        st.markdown("##### The problem")
        st.markdown("""
- **Double counting.** Certificates live in separate registries, so one certificate can be sold or claimed twice.
- **False claims.** Few checks confirm meter data, so a farm can over-report and get certificates for energy
  it never produced.
""")
        st.markdown("##### Who does what")
        st.dataframe(pd.DataFrame([
            {"Stakeholder": "Regulator", "Can": "Register, suspend and remove members; review flagged readings; pause"},
            {"Stakeholder": "Solar farm", "Can": "Submit its own meter readings; sell or retire its certificates"},
            {"Stakeholder": "Data Checker", "Can": "Approve readings (creates certificates) or flag them"},
            {"Stakeholder": "Buyer", "Can": "Receive, resell and retire certificates"},
            {"Stakeholder": "Public", "Can": "Verify any reading, certificate or member"},
        ]), hide_index=True, width="stretch")
    with b:
        st.markdown("##### What is checked, and where")
        st.markdown("""
**On the blockchain (smart contracts)**
- Every action needs the right role; nobody can give themselves a role
- One account cannot hold two roles (a farm cannot approve its own data)
- A farm cannot claim more energy than its panels can produce
- The same meter data, or the same hours, cannot be submitted twice
- A retired certificate can never move or be claimed again

**Off the blockchain (Data Checker)**
- Raw data matches its on-chain fingerprint
- Claimed energy equals the meter total
- No power at night, no output above what the sunlight explains, no sudden spikes
""")
    st.caption("Built with Solidity smart contracts (OpenZeppelin AccessControl and Pausable), "
               "a Python Data Checker, and Streamlit. Demo data is a synthetic 14-day profile of a 500 kW solar farm.")
