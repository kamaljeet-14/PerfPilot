import streamlit as st
import pandas as pd
import plotly.graph_objects as go

# ==================================================
# PAGE CONFIGURATION
# ==================================================

st.set_page_config(
    page_title="PerfPilot",
    page_icon="🚀",
    layout="wide"
)


# ==================================================
# CUSTOM DASHBOARD STYLING
# ==================================================

st.markdown("""
<style>

.stApp {
    background-color: #0B1120;
    color: #E2E8F0;
}

section[data-testid="stSidebar"] {
    background-color: #111827;
}

div[data-testid="stMetric"] {
    background-color: #172033;
    border: 1px solid #293953;
    border-radius: 14px;
    padding: 20px;
}

div[data-testid="stMetricValue"] {
    color: #38BDF8;
}

h1, h2, h3 {
    color: #F1F5F9;
}

.stDownloadButton button {
    background-color: #0284C7;
    color: white;
    border-radius: 8px;
}

</style>
""", unsafe_allow_html=True)


# ==================================================
# LOAD PERFORMANCE DATA
# ==================================================

def parse_jtl(file):
    file.seek(0)
    fields = ['timeStamp','elapsed','success','label']
    df = pd.read_csv(file, usecols=fields, dtype=str, keep_default_na=False)
    df['success'] = df.success.str.strip().str.lower()
    if df.empty or not df.success.isin(['true','false']).all() or df.label.str.strip().eq('').any():
        raise ValueError("Missing labels, invalid success flags or empty file")
    for key in ['elapsed','timeStamp']:
        df[key] = pd.to_numeric(df[key], errors='coerce')
        if not df[key].between(0, 1e15).all():
            raise ValueError("Invalid timing")
    result = {}
    for label, group in df.groupby('label'):
        times = group.elapsed
        seconds = ((group.timeStamp + times).max() - group.timeStamp.min()) / 1000
        result[label] = {
            'Samples': len(group), 'Average': float(times.mean()),
            'Min': times.min(), 'Max': times.max(),
            **{f'P{p}': float(times.quantile(p/100)) for p in (90,95,99)},
            'TPS': len(group)/seconds if seconds else None,
            'Error%': float(group.success.eq('false').mean()*100)
        }
    return result


def evaluate(runs, limit, errors, threshold):
    analysis, evidence = {}, {}
    for label in set().union(*runs.values()):
        checks = {}
        for name in ('Baseline','Current','Recovery'):
            row = runs.get(name, {}).get(label)
            violations = []
            if row:
                if row['P95'] > limit:
                    violations.append(f'P95 exceeds {limit:g} ms')
                if row['Error%'] > errors:
                    violations.append(f'Errors exceed {errors:g}%')
            checks[name] = dict(status=('INCOMPLETE' if not row else
                                       'FAIL' if violations else 'PASS'),
                                violations=violations)
        evidence[label] = {'runs':checks}
        b,c,r = [runs.get(n,{}).get(label,{}).get('P95')
                 for n in ('Baseline','Current','Recovery')]
        def change(x):
            return (x-b)*100/b if b and x is not None else None
        delta, gap = change(c), change(r)
        status = 'INCOMPLETE'
        if delta is not None:
            if delta > threshold:
                status = 'RECOVERED' if gap is not None and gap <= threshold else 'REGRESSION'
            else:
                status = 'IMPROVED' if delta < -threshold else 'STABLE'
        analysis[label] = dict(baseline_p95=b,current_p95=c,recovery_p95=r,
                               regression_percent=delta,recovery_gap_percent=gap,status=status)
    return analysis,evidence


import json, re, http.client
def report(label):
    lines = []
    if mode == "Upload JTL files":
        lines.append(f"SLA limits: P95 {limit:g} ms, errors {errors:g}%. P95 tolerance {threshold:g}%.")
    base = runs.get('Baseline',{}).get(label,{})
    for role, data in runs.items():
        row = data.get(label)
        if not row:
            lines.append(role + " missing")
            continue
        parts = []
        for metric in ['Samples','Average','P90','P95','P99','Min','Max','TPS','Error%']:
            value = row.get(metric)
            if value is None:
                continue
            unit = '' if metric in ('TPS','Samples','Error%') else ' ms'
            field = f"{metric} {float(value):.3f}".rstrip('0').rstrip('.') + unit
            if role!='Baseline' and base.get(metric) and metric in ('Average','P95','P99','TPS'):
                change = (value-base[metric])*100/base[metric]
                field += f" ({change:+.2f}%)"
            parts.append(field)
        verdict = evidence[label]['runs'][role]['status']
        lines.append(f"{role} • SLA {verdict} • " + ', '.join(parts))
    delta = analysis[label].get("regression_percent")
    if mode == "Upload JTL files" and delta is not None and delta > threshold:
        lines.append("Current P95 regression exceeds tolerance.")
    lines.append("P95 assessment: "+analysis[label]["status"]+". Changes are relative to Baseline.")
    return "\n".join(lines)


import time

def stream_chat(model, messages, quick):
    payload = dict(model=model, messages=messages, stream=True, keep_alive="5m",
                   options=dict(num_ctx=2048 if quick else 4096,
                                num_predict=200 if quick else 650, temperature=0.1))
    output = st.empty()
    timing = st.empty()
    start = time.perf_counter()
    first = None
    reply = ""
    conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=180)
    try:
        conn.request("POST","/api/chat",json.dumps(payload),{"Content-Type":"application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError()
        for line in response:
            if not line.strip():
                continue
            event = json.loads(line)
            if event.get("error"):
                raise ValueError()
            chunk = event.get("message",{}).get("content","")
            if chunk:
                reply += chunk
                if first is None and reply.strip():
                    first = time.perf_counter()-start
                output.text(reply)
            if event.get("done"):
                if not reply.strip():
                    raise ValueError()
                if event.get("done_reason")=="length":
                    reply += "\n[Reply limit reached. Try Detailed mode or ask a shorter question.]"
                output.text(reply)
                stats = f"First text {first:.2f}s • Total {time.perf_counter()-start:.2f}s"
                if event.get("load_duration"):
                    stats += f" • Load {event['load_duration']/1e9:.2f}s"
                if event.get("eval_duration") and event.get("eval_count"):
                    stats += f" • {event['eval_count']*1e9/event['eval_duration']:.1f} tokens/s"
                timing.caption(stats)
                return reply,stats
        raise ValueError()
    finally:
        conn.close()

def chat(labels):
    st.subheader("Ask PerfPilot")
    scope = st.radio("Chat mode",["Transaction","General"] if labels else ["General"],horizontal=True)
    facts, focus = "", ""
    if scope=="Transaction":
        if "next_chat_label" in st.session_state:
            st.session_state.chat_focus = st.session_state.pop("next_chat_label")
        focus = st.selectbox("Chat transaction",labels,key="chat_focus")
        facts = report(focus)
        st.caption("Calculated from all loaded runs • verify model answers against these figures")
        st.text(facts)
    else:
        st.caption("General chat sends no test results.")
    model = st.session_state.get("chosen_model")
    if not model:
        st.info("Click Connect / refresh local models in the sidebar to start chatting.")
    context = (scope,focus,facts,model)
    state = st.session_state
    clear = st.button("Clear chat")
    if clear or state.get("conversation_key") != context:
        state.conversation_key = context
        state.turns = []
    quick = st.radio("Reply length",["Quick","Detailed"],horizontal=True)=="Quick"
    st.caption("Quick uses one prior exchange and 200 output tokens. Detailed uses up to three exchanges and 650 tokens. Avoid sensitive information. Changing context resets chat.")
    for turn in state.turns:
        with st.chat_message(turn["role"]):
            st.text(turn["content"])
            if turn.get("stats"):
                st.caption(turn["stats"])
    if not model:
        return
    question = st.chat_input("Ask a question or follow up…",max_chars=1200)
    question=st.session_state.pop("next_chat_question",question)
    if facts and st.button("Explain these results"):
        question = "Explain the measured changes, SLA outcomes and recovery. Suggest two checks without claiming a root cause."
    if not question or not question.strip():
        return
    user = dict(role="user",content=question)
    with st.chat_message("user"):
        st.text(question)
    if facts:
        named = [n for n in transactions if re.search(r"(?<!\w)"+re.escape(n)+r"(?!\w)",question,re.I)]
        if len(named)>1:
            st.info("Ask about one transaction at a time.")
            return
        if named and named[0]!=focus:
            if named[0] not in labels:
                st.info("Include that transaction in the sidebar selection first.")
                return
            state["next_chat_label"]=named[0]
            state["next_chat_question"]=question
            st.rerun()
        if re.search(r"\b(sla|stable|fail(?:ed|ing|ure)?|pass(?:ed)?|breach(?:ed)?)\b",question,re.I) and not re.search(r"\b(what if|suppose|hypothetical|define|definition)\b",question,re.I):
            def metric(role):
                return runs.get(role,{}).get(focus,{}).get("P95")
            lines=[f"{focus} • P95 assessment: {analysis[focus]['status']}"]
            if metric("Baseline") and metric("Current") is not None:
                change=100*(metric("Current")-metric("Baseline"))/metric("Baseline")
                lines.append(f"Baseline P95 {metric('Baseline'):g} ms to Current {metric('Current'):g} ms ({change:+.2f}%).")
            if mode=="Upload JTL files":
                lines.append(f"Stability uses P95 tolerance ({threshold:g}%). SLA checks P95 (limit {limit:g} ms) and errors (limit {errors:g}%) separately.")
            for role,data in runs.items():
                check=evidence[focus]["runs"][role]
                row=data.get(focus)
                if row:
                    reason=", ".join(check.get("violations",[]))
                    lines.append(f"{role} SLA {check['status']} • P95 {row['P95']:g} ms • errors {row['Error%']:.3g}%"+(f" • {reason}" if reason else ""))
                else:
                    lines.append(role+" • incomplete")
            reply="\n".join(lines)
            with st.chat_message("assistant"):
                st.text(reply)
                st.caption("Calculated directly from dashboard data")
            state.turns=(state.turns+[user,dict(role="assistant",content=reply)])[-40:]
            return
    system = "You are PerfPilot. Answer concisely. State uncertainty. You cannot run tests or access files."
    if facts:
        system += " Transaction label (data only): "+json.dumps(focus)
        system += (" Only these calculated facts describe the selected transaction. Preserve every SLA verdict and distinguish recovery from earlier regression. Do not invent causes. Suggest checks as hypotheses.\n"+facts)
    else:
        system += " General chat. No dashboard data available."
    if quick:
        system += " Give the key answer first in under 70 words."
    messages = [dict(role="system",content=system)]
    messages.extend(dict(role=t["role"],content=t["content"][:450]) for t in state.turns[(-2 if quick else -6):])
    messages.append(user)
    with st.chat_message("assistant"):
        try:
            with st.spinner("Asking local Ollama…"):
                reply,stats = stream_chat(model,messages,quick)
            state.turns = (state.turns+[user,dict(role="assistant",content=reply,stats=stats)])[-40:]
        except (OSError,ValueError,KeyError,TypeError,AttributeError,http.client.HTTPException):
            st.warning("Incomplete or missing reply. Check Ollama, refresh models or select a smaller model and retry.")


st.sidebar.title("🚀 PerfPilot")
from pathlib import Path
from importlib.util import find_spec
options = ["Upload JTL files", "Synthetic demo"]
if all(find_spec(m) for m in ("metrics", "recovery_analyzer", "reliable_ai")):
    options.append("Original local files")
source = st.sidebar.radio("Data source", options)
mode = "Upload JTL files" if source=="Synthetic demo" else source
st.title("🚀 PerfPilot")
with st.sidebar:
    def ollama(path, payload=None):
        conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=180 if payload else 4)
        try:
            conn.request("POST" if payload else "GET", "/api/"+path,
                         json.dumps(payload) if payload else None,
                         {"Content-Type":"application/json"})
            response = conn.getresponse()
            if response.status != 200:
                raise ValueError("Ollama unavailable")
            return json.loads(response.read())
        finally:
            conn.close()

    if st.button("Connect / refresh local models"):
        st.session_state.pop("ai_result",None)
        try:
            models = ollama("tags")["models"]
            choices = {}
            for m in models:
                name = m["name"]
                if m.get("remote_host") or m.get("remote_model") or "cloud" in name.lower():
                    continue
                size = m.get("details",{}).get("parameter_size","")
                choices[name] = size
            st.session_state.local_models = sorted(choices,key=lambda n: (
                not bool(re.search(r'(?<![\d.])3(?:\.\d+)?b\b', choices[n]+' '+n,re.I)),n))
            if not choices:
                st.info("No local models found.")
        except (OSError, ValueError, KeyError, http.client.HTTPException):
            st.session_state.local_models = []
            st.warning("Open Ollama on this computer and try connecting again.")


    if st.session_state.get("local_models"):
        st.selectbox("Local model",st.session_state.local_models,key="chosen_model")
    else:
        st.session_state.pop("chosen_model",None)
if mode == "Upload JTL files":
    if source=="Synthetic demo":
        st.caption("Synthetic demo   /   300,000 samples across three runs")
        runs={}
        for role in ("Baseline","Current","Recovery"):
            with (Path(__file__).parent/"sample_data"/(role.lower()+".jtl")).open("rb") as f:
                runs[role]=parse_jtl(f)
    else:
        st.subheader("Upload JMeter results")
        st.caption("Comma-separated JTL or CSV • timeStamp (start in ms), elapsed, label, success. Each label uses its own sample window for TPS.")
        runs = {}
        for col, role in zip(st.columns(3), ['Baseline','Current','Recovery']):
            file = col.file_uploader(role + (' (optional)' if role == 'Recovery' else ''),
                                     type=['jtl','csv'], key='upload_'+role)
            if file is not None:
                try:
                    runs[role] = parse_jtl(file)
                except (ValueError, TypeError, OverflowError):
                    col.error("Check the required CSV headers, numeric times and true/false success values.")
                    st.stop()
    if not runs:
        st.info("Start with baseline.jtl. Add candidate.jtl under Current for a comparison.")
        chat([])
        st.stop()
    if len({frozenset(data) for data in runs.values()}) > 1:
        st.warning("Transaction labels differ across runs. Missing comparisons are incomplete.")
    st.sidebar.subheader("Upload rules")
    limit = st.sidebar.number_input("Maximum P95 (ms)", 0.0, value=600.0)
    errors = st.sidebar.number_input("Maximum error rate (%)", 0.0, 100.0, 1.0)
    threshold = st.sidebar.number_input("P95 tolerance (%)", 0.0, value=10.0)
    analysis,evidence = evaluate(runs,limit,errors,threshold)
    transactions = sorted(analysis)
else:
    try:
        from metrics import calculate_metrics
        from recovery_analyzer import analyze_recovery
        from reliable_ai import collect_evidence
        runs = {name: calculate_metrics(name.lower()+'.jtl')
                for name in ['Baseline','Current','Recovery']}
        analysis = analyze_recovery()
        evidence = collect_evidence()
        transactions = sorted(set().union(*runs.values()))
    except Exception as error:
        st.error(f"Original mode requires your project modules and three local JTL files. {error}")
        st.stop()

st.sidebar.caption("Performance Engineering Platform")

st.sidebar.divider()

selected_metric = st.sidebar.selectbox(
    "Select Performance Metric",
    [
        "P95",
        "P99",
        "P90",
        "Average",
        "Min",
        "Max",
        "TPS",
        "Error%",
        "Samples"
    ]
)

selected_transactions = st.sidebar.multiselect(
    "Select Transactions",
    transactions,
    default=transactions
)

selected_runs = st.sidebar.multiselect(
    "Select Executions",
    list(runs.keys()),
    default=list(runs.keys())
)

st.sidebar.divider()

st.sidebar.success("Performance data loaded")

st.sidebar.caption("Version 4.6 | Local Edition")

if not selected_transactions or not selected_runs:

    st.warning("Select at least one transaction and execution.")
    st.stop()


# ==================================================
# HEADER
# ==================================================

st.caption(
    "Intelligent Performance Analysis | "
    "Regression Detection | SLA Validation"
)

st.divider()


# ==================================================
# EXECUTIVE KPI CARDS
# ==================================================

current_failures = sum(
    details["runs"]["Current"]["status"] == "FAIL"
    for details in evidence.values()
)

recovered_count = sum(
    details.get("status") == "RECOVERED"
    for details in analysis.values()
)

stable_count = sum(
    details.get("status") == "STABLE"
    for details in analysis.values()
)

recovery_passed = sum(
    details["runs"]["Recovery"]["status"] == "PASS"
    for details in evidence.values()
)

st.subheader("Executive Overview")

st.caption("Summary across all transactions and executions")

col1, col2, col3, col4, col5 = st.columns(5)

col1.metric(
    "Transactions",
    len(transactions)
)

col2.metric(
    "Current SLA Failures",
    current_failures if "Current" in runs else "N/A"
)

col3.metric(
    "Recovered",
    recovered_count if len(runs)==3 else "N/A"
)

col4.metric(
    "Stable",
    stable_count if {"Baseline","Current"} <= runs.keys() else "N/A"
)

col5.metric(
    "Recovery SLA Passed",
    f"{recovery_passed}/{len(runs['Recovery'])}" if "Recovery" in runs else "N/A"
)

st.divider()


# ==================================================
# DASHBOARD TABS
# ==================================================

tab1, tab2, tab3, tab4, tab5, tab6, tab7 = st.tabs([
    "📊 Performance Overview",
    "📈 Regression & Recovery",
    "🎯 SLA Validation",
    "📋 Detailed Metrics", "AI Performance Insights", "Ask PerfPilot", "Report Center"
])


# ==================================================
# TAB 1 - PERFORMANCE COMPARISON
# ==================================================

with tab1:

    st.subheader(
        f"{selected_metric} Performance Comparison"
    )

    colors = {
        "Baseline": "#38BDF8",
        "Current": "#F87171",
        "Recovery": "#34D399"
    }

    fig = go.Figure()

    for run_name in selected_runs:

        data = runs[run_name]

        values = [
            data.get(label, {}).get(selected_metric)
            for label in selected_transactions
        ]

        fig.add_trace(
            go.Bar(
                name=run_name,
                x=selected_transactions,
                y=values,
                marker_color=colors[run_name],
                text=values,
                textposition="auto"
            )
        )

    if selected_metric == "TPS":
        unit = "Transactions / Second"

    elif selected_metric == "Error%":
        unit = "Error Percentage"

    elif selected_metric == "Samples":
        unit = "Sample Count"

    else:
        unit = "Response Time (ms)"

    fig.update_layout(
        template="plotly_dark",
        barmode="group",
        height=450,
        xaxis_title="Transaction",
        yaxis_title=unit,
        paper_bgcolor="#111827",
        plot_bgcolor="#111827",
        font_color="#E2E8F0",
        legend=dict(
            orientation="h",
            y=1.12
        )
    )

    st.plotly_chart(fig, width="stretch")

    comparison_rows = []

    for label in selected_transactions:

        row = {"Transaction": label}

        for run_name in selected_runs:

            row[run_name] = (
                runs[run_name]
                .get(label, {})
                .get(selected_metric)
            )

        comparison_rows.append(row)

    comparison_df = pd.DataFrame(comparison_rows)

    st.dataframe(
        comparison_df,
        width="stretch",
        hide_index=True
    )


# ==================================================
# TAB 2 - REGRESSION AND RECOVERY
# ==================================================

with tab2:

    st.subheader("P95 Regression and Recovery")

    st.caption(
        "Changes are relative to Baseline. Missing or zero baselines cannot yield a percentage."
    )

    if not {"Baseline","Current"} <= runs.keys():
        st.info("Load Baseline and Current to compare P95.")
    if mode == "Upload JTL files":
        st.caption(f"Current P95 increases above {threshold:g}% are regressions. Recovery within that upper limit clears the regression. SLA checks are separate.")
    regression_rows = []

    for label in selected_transactions:

        values = analysis.get(label, {})

        regression_rows.append({
            "Transaction": label,
            "Baseline P95": values.get("baseline_p95"),
            "Current P95": values.get("current_p95"),
            "Recovery P95": values.get("recovery_p95"),
            "Regression %": values.get("regression_percent"),
            "Recovery Gap %": values.get("recovery_gap_percent"),
            "Status": values.get("status", "UNKNOWN")
        })

    regression_df = pd.DataFrame(regression_rows)

    st.dataframe(
        regression_df,
        width="stretch",
        hide_index=True
    )

    regression_fig = go.Figure()

    regression_fig.add_trace(
        go.Bar(
            x=regression_df["Transaction"],
            y=regression_df["Regression %"],
            name="Regression %",
            marker_color="#F87171"
        )
    )

    regression_fig.add_trace(
        go.Bar(
            x=regression_df["Transaction"],
            y=regression_df["Recovery Gap %"],
            name="Recovery Gap %",
            marker_color="#34D399"
        )
    )

    regression_fig.update_layout(
        template="plotly_dark",
        height=400,
        barmode="group",
        paper_bgcolor="#111827",
        plot_bgcolor="#111827",
        yaxis_title="Percentage Change"
    )

    st.plotly_chart(
        regression_fig,
        width="stretch"
    )

    st.subheader("Automated Observations")

    for label in selected_transactions:

        details = analysis.get(label, {})
        status = details.get("status", "UNKNOWN")

        if status == "RECOVERED":

            st.success(
                f"{label} recovered successfully. "
                f"Recovery gap: "
                f"{details['recovery_gap_percent']}%"
            )

        elif status == "IMPROVED":
            st.success(f"{label} improved by {abs(details['regression_percent']):.2f}%.")
        elif status == "STABLE":

            st.info(
                f"{label} remained stable under "
                "the configured P95 rules."
            )

        else:

            st.warning(f"{label}: {status}")


# ==================================================
# TAB 3 - SLA VALIDATION
# ==================================================

with tab3:

    st.subheader("SLA Compliance Dashboard")

    sla_rows = []

    for run_name in selected_runs:

        for label in selected_transactions:

            result = evidence[label]["runs"][run_name]

            sla_rows.append({
                "Execution": run_name,
                "Transaction": label,
                "Status": result["status"],
                "Violations": ", ".join(
                    result.get("violations", [])
                )
            })

    sla_df = pd.DataFrame(sla_rows)

    passed = int((sla_df["Status"] == "PASS").sum())
    failed = int((sla_df["Status"] == "FAIL").sum())
    incomplete = len(sla_df) - passed - failed

    c1, c2, c3 = st.columns(3)

    c1.metric("Passed", passed)
    c2.metric("Failed", failed)
    c3.metric("Incomplete", incomplete)

    sla_fig = go.Figure(
        data=[
            go.Pie(
                labels=["Passed", "Failed", "Incomplete"],
                values=[passed, failed, incomplete],
                hole=0.65,
                marker=dict(
                    colors=[
                        "#34D399",
                        "#F87171",
                        "#FBBF24"
                    ]
                )
            )
        ]
    )

    sla_fig.update_layout(
        template="plotly_dark",
        height=350,
        paper_bgcolor="#111827"
    )

    st.plotly_chart(
        sla_fig,
        width="stretch"
    )

    st.dataframe(
        sla_df,
        width="stretch",
        hide_index=True
    )

    if failed > 0:

        st.error(
            f"{failed} SLA violations detected "
            "in the selected executions."
        )

    elif incomplete > 0:

        st.warning("Some SLA results are incomplete.")

    else:

        st.success("All selected SLA checks passed.")


# ==================================================
# TAB 4 - DETAILED METRICS
# ==================================================

with tab4:

    st.subheader("Detailed Performance Metrics")

    detailed_rows = []

    for run_name in selected_runs:

        data = runs[run_name]

        for label in selected_transactions:

            if label not in data:
                continue

            row = {
                "Execution": run_name,
                "Transaction": label
            }

            row.update(data[label])

            detailed_rows.append(row)

    detailed_df = pd.DataFrame(detailed_rows)

    st.dataframe(
        detailed_df,
        width="stretch",
        hide_index=True
    )

    export = detailed_df.copy()
    if "Transaction" in export:
        export["Transaction"] = export["Transaction"].map(
            lambda x: "'" + x if x.lstrip().startswith(("=", "+", "-", "@")) else x)
    csv_data = export.to_csv(index=False)

    st.download_button(
        label="Download Performance Report CSV",
        data=csv_data,
        file_name="PerfPilot_Performance_Report.csv",
        mime="text/csv"
    )


# ==================================================
with tab5:
    st.subheader("AI Performance Insights")
    label = st.selectbox("Transaction for analysis", selected_transactions)
    st.caption("Calculated review • all loaded runs • use Ask PerfPilot for AI follow-ups")
    st.text(report(label))

with tab6:
    chat(selected_transactions)

def build_pdf(labels, rules, note):
    from io import BytesIO
    from html import escape
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, Spacer, KeepTogether
    from reportlab.graphics.shapes import Drawing, Rect, String
    from reportlab.lib.pagesizes import A4
    from datetime import datetime
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=38,rightMargin=38,
                            topMargin=68,bottomMargin=48,title="PerfPilot performance review")
    navy = colors.HexColor("#122B46")
    teal = colors.HexColor("#00796C")
    styles = getSampleStyleSheet()
    def p(s, style="BodyText"):
        return Paragraph(escape(str(s)),styles[style])
    def header(c,d):
        c.saveState()
        c.setFillColor(navy)
        c.rect(0,792,596,50,fill=1,stroke=0)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold",14)
        c.drawString(44,812,"PerfPilot   /   Performance review")
        c.setFont("Helvetica",9)
        c.drawRightString(550,813,datetime.now().strftime("%d %b %Y"))
        c.setFillColor(navy)
        c.drawString(44,25,"JMeter    /    Response times in milliseconds")
        c.drawRightString(550,25,f"Page {d.page}")
        c.restoreState()
    checks=[evidence[l]["runs"][k]["status"] for l in labels for k in runs]
    passed,failed=checks.count("PASS"),checks.count("FAIL")
    recovered=sum(analysis[l]["status"]=="RECOVERED" for l in labels)
    story=[p("Executive summary","Heading1"),
           p(f"Transactions: {len(labels)}. Runs: {len(runs)}. SLA checks passed {passed}, failed {failed}, incomplete {len(checks)-passed-failed}. Recovered transactions {recovered}."),
           p(rules),p("Bars show P95 within each transaction. Percentage changes use the baseline. A recovered retest does not erase a previous SLA failure.","Italic")]
    if note:
        story.extend([p("Suggested checks from Ollama","Heading2"),p(note)])
    for label in labels:
        rows=[["Run","Samples","Mean","P90","P95","P99","TPS","Error %","SLA"]]
        chart=Drawing(500,20*len(runs)+8)
        peak=max([1]+[data[label]["P95"] for data in runs.values() if label in data])
        info=[]
        for i,(role,data) in enumerate(runs.items()):
            v=data.get(label,{})
            check=evidence[label]["runs"][role]
            def fmt(key):
                x=v.get(key)
                return "-" if x is None else str(x) if key=="Samples" else f"{x:.3f}".rstrip("0").rstrip(".")
            rows.append([role]+[fmt(k) for k in ["Samples","Average","P90","P95","P99","TPS","Error%"]]+[check["status"]])
            y=chart.height-18-20*i
            chart.add(String(0,y,role,fontSize=9,fillColor=navy))
            if v:
                chart.add(Rect(65,y-1,330*v["P95"]/peak,10,fillColor=teal if check["status"]=="PASS" else navy,strokeColor=None))
                chart.add(String(405,y,fmt("P95")+" ms",fontSize=9))
            else:
                chart.add(String(65,y,"Missing transaction",fontSize=9))
            if check.get("violations"):
                info.append(role+" - "+", ".join(check["violations"]))
        table=Table(rows,colWidths=[60,54,56,50,50,50,52,48,78],style=[
            ('BACKGROUND',(0,0),(-1,0),navy),('TEXTCOLOR',(0,0),(-1,0),colors.white),
            ('FONTSIZE',(0,0),(-1,-1),8),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.HexColor("#EDF5F7"),colors.white])])
        a=analysis[label]
        def pct(key):
            return "N/A" if a.get(key) is None else f"{a[key]:+.2f}%"
        summary=f"P95 assessment: {a['status']}   |   Current {pct('regression_percent')}   |   Recovery {pct('recovery_gap_percent')}"
        story.append(KeepTogether([p(label,"Heading2"),p(summary),Spacer(1,8),chart,table]+[p(t) for t in info]+[Spacer(1,12)]))
    doc.build(story,onFirstPage=header,onLaterPages=header)
    return buf.getvalue()


with tab7:
    import hashlib
    st.subheader("Report Center")
    st.caption("Includes selected transactions across all loaded executions. Check labels before sharing.")
    rules = (f"P95 limit {limit:g} ms. Maximum errors {errors:g}%. P95 regression tolerance {threshold:g}%."
             if mode=="Upload JTL files" else "SLA rules supplied by local project modules.")
    st.write(rules)
    model = st.session_state.get("chosen_model")
    ai = st.checkbox("Add suggested checks from local Ollama",disabled=not model)
    if not model:
        st.caption("Ollama is optional. Connect in the sidebar to include suggestions.")
    key = hashlib.sha256(repr((selected_transactions,runs,analysis,evidence,rules,ai,model)).encode()).hexdigest()
    if st.session_state.get("pdf_key") != key:
        st.session_state.pop("pdf_bytes",None)
    if st.button("Generate PDF",type="primary"):
        st.session_state.pop("pdf_bytes",None)
        note = ""
        if ai and model:
            try:
                data = [report(l) for l in selected_transactions[:2]]
                with st.spinner("Requesting diagnostic suggestions…"):
                    answer = ollama("generate",dict(model=model,stream=False,
                        prompt="Give two short diagnostic checks only. No numbers, verdicts or claims of cause. "+' '.join(data),
                        options=dict(num_predict=250,temperature=0.1)))
                    if answer.get("done_reason")=="length" or not answer["response"].strip():
                        raise ValueError()
                    note = f"Review before use. Based on the first {len(data)} selected transaction(s). "+answer["response"].strip()
            except (OSError,ValueError,KeyError,TypeError,AttributeError,http.client.HTTPException):
                st.warning("Ollama did not return complete suggestions. Generating the metrics report only.")
        try:
            st.session_state.pdf_bytes=build_pdf(selected_transactions,rules,note)
            st.session_state.pdf_key=key
        except ImportError:
            st.error("Install ReportLab in this environment with python -m pip install reportlab")
        except Exception as exc:
            st.error(f"PDF generation failed: {exc}")
    if st.session_state.get("pdf_bytes"):
        st.download_button("Download PDF",st.session_state.pdf_bytes,"PerfPilot_Report.pdf","application/pdf")


# FOOTER
# ==================================================

st.divider()

st.caption(
    "PerfPilot V4.6 | "
    "JMeter Performance Engineering | "
    "Developed by Kamaljeet Sahu"
)