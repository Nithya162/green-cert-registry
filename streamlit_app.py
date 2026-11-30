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

import sys
import warnings
from pathlib import Path

import pandas as pd
import streamlit as st

warnings.filterwarnings("ignore", category=DeprecationWarning)
sys.path.insert(0, str(Path(__file__).resolve().parent / "app"))

from demo_chain import (FAKE_TYPES, ROLE_OF, SAMPLE_DAYS, DemoChain, Outcome,  # noqa: E402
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

with st.sidebar:
    st.markdown("### About this demo")
    st.write("You are using a **private blockchain** that runs the project's real smart contracts. "
             "It is yours alone: nothing you do affects other visitors.")
    st.markdown("**Demo members**")
    st.markdown("- **Regulator**: energy authority\n- **Sunny Farm**, **Windy Farm**: solar farms (500 kW)\n"
                "- **Company X**, **Company Y**: buyers\n- **Data Checker**: checks meter data\n"
                "- **Shady Farm**: not registered")
    st.divider()
    if st.button("Restart the demo", use_container_width=True, help="Start again with a fresh blockchain"):
        reset()
        st.rerun()
    st.caption("Source code and documentation: github.com/Nithya162/green-cert-registry")

tab_tour, tab_try, tab_registry, tab_how = st.tabs(
    ["Guided demo", "Try it yourself", "Registry", "How it works"])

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
                                use_container_width=True)
        with cols[1]:
            if not enabled and not done:
                st.caption("Complete the previous step first.")
        show_flash(key, sticky=True)
        return clicked


with tab_tour:
    st.markdown("#### Follow the life of one certificate in six steps")
    st.caption("Each button performs a real blockchain transaction. Read the explanation, click, and see what happens.")

    if step(1, "A solar farm reports its energy", "Sunny Farm",
            "Sunny Farm sends one day of hourly meter readings. Only a fingerprint (hash) of the raw data is "
            "stored on the blockchain, so the data can never be secretly edited later.",
            tour.get(1, False), True, "Submit meter data", "t1"):
        day = c.next_free_day("Sunny Farm")
        outcome = c.submit_reading("Sunny Farm", day, None) if day else Outcome(False, "No sample days left.")
        tour[1] = outcome.ok
        flash("t1", outcome)

    if step(2, "The Data Checker verifies it", "Data Checker",
            "An independent checker compares the data with sunlight measurements and the farm's capacity. "
            "Valid data is approved and certificates are created: one for every 1,000 kWh.",
            tour.get(2, False), tour.get(1, False), "Run the Data Checker", "t2"):
        results = c.run_data_checker()
        tour[2] = True
        flash("t2", results)

    if step(3, "The farm sells a certificate", "Sunny Farm → Company X",
            "Certificates can only be sold to buyers the regulator has registered. Ownership moves on the "
            "blockchain and the sale becomes part of the certificate's history.",
            tour.get(3, False), tour.get(2, False), "Sell to Company X", "t3"):
        mine = [x for x in c.certificates_of("Sunny Farm") if x["status"] == "Active"]
        if mine:
            cert_id = mine[-1]["id"]
            outcome = c.act("Sunny Farm", c.certs.functions.transferCertificate(cert_id, c.address["Company X"]),
                            f"Certificate #{cert_id} now belongs to Company X.")
            tour["cert"], tour[3] = cert_id, outcome.ok
        else:
            outcome = Outcome(False, "Sunny Farm has no certificates to sell.")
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

    if step(5, "Someone tries to cheat", "Company X, Sunny Farm",
            "Company X tries to claim the same certificate a second time, and Sunny Farm submits fake data "
            "(power at 2 am, when there is no sunlight). Watch both get stopped.",
            tour.get(5, False), tour.get(4, False), "Attempt both", "t5"):
        double = c.act("Company X", c.certs.functions.retireCertificate(cert_id, "Claiming it again"), "")
        day = c.next_free_day("Sunny Farm")
        fake = c.submit_reading("Sunny Farm", day, "night") if day else Outcome(False, "No sample days left.")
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

with tab_try:
    left, right = st.columns([1, 2.2], gap="large")
    with left:
        actor = st.selectbox("Act as", list(ROLE_HELP), index=1)
        st.markdown(f"**Role:** {ROLE_OF[actor]}")
        st.caption(ROLE_HELP[actor])
        if ROLE_OF[actor] == "Producer":
            st.markdown(f"**Status:** {c.producer_status(actor)}")
            pending = c.certs.functions.getPendingEnergyKWh(c.address[actor]).call()
            st.caption(f"Energy waiting for the next certificate: {pending:,} kWh "
                       "(less than 1 MWh is carried forward).")

    with right:
        # Registered buyers first, then accounts that will be refused (to show the check)
        others = [n for n in ("Company X", "Company Y", "Windy Farm", "Sunny Farm", "Shady Farm") if n != actor]

        def certificate_actions(owner: str):
            mine = c.certificates_of(owner)
            st.markdown("##### Certificates you own")
            if not mine:
                st.info("You own no certificates yet.")
                return
            st.dataframe(styled(pd.DataFrame([{
                "Certificate": f"#{x['id']}", "From": c.label(x["producer"]), "Reading": f"#{x['reading']}",
                "Status": x["status"], "Claim note": x["note"]} for x in mine])),
                hide_index=True, use_container_width=True)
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

        role = ROLE_OF[actor]
        if role == "Producer" or actor == "Shady Farm":
            st.markdown("##### Submit a meter reading")
            with st.form(f"submit_{actor}", border=True):
                days = sorted(SAMPLE_DAYS)
                default = c.next_free_day(actor) if actor != "Shady Farm" else days[0]
                cols = st.columns(2)
                day = cols[0].selectbox("Day of data", days, index=days.index(default) if default else 0,
                                        format_func=lambda d: fmt_day(pd.Timestamp(d).timestamp()),
                                        help="Readings must be in time order: a day already reported is refused.")
                kind = cols[1].selectbox("Data to send", list(FAKE_TYPES),
                                         help="Choose a fake to see how the Data Checker catches it.")
                if st.form_submit_button("Submit reading", type="primary"):
                    flash("submit", c.submit_reading(actor, day, FAKE_TYPES[kind]))
            show_flash("submit")
            if actor != "Shady Farm":
                mine = [r for r in c.readings() if r["producer"].lower() == c.address[actor].lower()]
                if mine:
                    st.markdown("##### Your readings")
                    st.dataframe(styled(pd.DataFrame([{
                        "Reading": f"#{r['id']}", "Day": fmt_day(r["start"]), "Energy (kWh)": f"{r['energy']:,}",
                        "Status": r["status"], "Data Checker note": r["note"]} for r in reversed(mine)])),
                        hide_index=True, use_container_width=True)
                    st.caption("Pending readings are decided when the Data Checker runs (act as Data Checker).")
                certificate_actions(actor)

        elif role == "Buyer":
            certificate_actions(actor)

        elif role == "Data Checker":
            pending = [r for r in c.readings() if r["status"] == "Pending"]
            st.markdown("##### Readings waiting for a decision")
            if pending:
                st.dataframe(pd.DataFrame([{
                    "Reading": f"#{r['id']}", "Farm": c.label(r["producer"]), "Day": fmt_day(r["start"]),
                    "Energy (kWh)": f"{r['energy']:,}"} for r in pending]), hide_index=True, use_container_width=True)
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
                for x in certificates])), hide_index=True, use_container_width=True)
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
        hide_index=True, use_container_width=True)

    st.markdown("##### Members")
    st.dataframe(styled(pd.DataFrame(c.members())), hide_index=True, use_container_width=True)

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
        ]), hide_index=True, use_container_width=True)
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
