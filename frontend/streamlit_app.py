import os

import httpx
import streamlit as st


API_URL = os.getenv("CLOUDPILOT_API_URL", "http://localhost:8000").rstrip("/")
APP_ENV = os.getenv("APP_ENV", "development").lower()
TIMEOUT = httpx.Timeout(45.0, connect=5.0)

st.set_page_config(
    page_title="CloudPilot AI",
    layout="wide",
)


def api_request(
    path: str,
    method: str = "GET",
    *,
    params: dict | None = None,
    payload: dict | None = None,
):
    headers = {}
    operator_token = st.session_state.get("operator_token")
    if operator_token:
        headers["Authorization"] = f"Bearer {operator_token}"

    try:
        response = httpx.request(
            method,
            f"{API_URL}{path}",
            params=params,
            json=payload,
            headers=headers,
            timeout=TIMEOUT,
        )
    except httpx.RequestError as error:
        st.error(f"Backend connection failed: {error}")
        return None

    if not response.is_success:
        try:
            detail = response.json().get("detail", response.text)
        except ValueError:
            detail = response.text
        st.error(f"Backend returned {response.status_code}: {detail}")
        return None

    if not response.content:
        return {}
    try:
        return response.json()
    except ValueError:
        st.error("Backend returned an invalid JSON response.")
        return None


def validate_operator_token(token: str) -> bool:
    try:
        response = httpx.get(
            f"{API_URL}/incidents/",
            params={"page": 1, "page_size": 1},
            headers={"Authorization": f"Bearer {token}"},
            timeout=httpx.Timeout(5.0, connect=3.0),
        )
    except httpx.RequestError as error:
        st.error(f"Could not validate the operator token: {error}")
        return False

    if response.status_code == 401:
        st.error("The operator token is invalid.")
        return False
    if not response.is_success:
        st.error(
            f"Token validation failed with backend status "
            f"{response.status_code}."
        )
        return False
    return True


def load_incidents():
    response = api_request(
        "/incidents/",
        params={"page": 1, "page_size": 100},
    )
    return response.get("incidents", []) if response else None


st.title("CloudPilot AI")
st.caption(
    "Infrastructure monitoring, incident triage, and human-reviewed remediation."
)

if APP_ENV == "production" and not st.session_state.get("operator_token"):
    with st.form("operator-login"):
        st.subheader("Operator sign-in")
        supplied_token = st.text_input(
            "Operator API token",
            type="password",
        )
        login_submitted = st.form_submit_button("Sign in")
    if login_submitted:
        if not supplied_token.strip():
            st.error("Enter the operator API token.")
        elif validate_operator_token(supplied_token.strip()):
            st.session_state["operator_token"] = supplied_token.strip()
            st.rerun()
    if not st.session_state.get("operator_token"):
        st.stop()

with st.sidebar:
    st.subheader("Backend")
    st.code(API_URL, language=None)
    if APP_ENV == "production" and st.button("Sign out"):
        st.session_state.pop("operator_token", None)
        st.rerun()
    if st.button("Check backend", width="stretch"):
        health = api_request("/health")
        if health:
            st.success(f"Backend: {health['status']}")
    st.caption("AI investigations require GEMINI_API_KEY on the backend.")

overview_tab, incidents_tab = st.tabs(["Overview", "Incidents"])

with overview_tab:
    st.subheader("Current infrastructure")

    @st.fragment(run_every="15s")
    def live_metrics():
        result = api_request("/monitoring/metrics")
        if result is None:
            return
        metrics = result["data"]
        columns = st.columns(5)
        columns[0].metric("CPU", f"{metrics['cpu_usage_percent']:.1f}%")
        columns[1].metric("Memory", f"{metrics['memory_usage_percent']:.1f}%")
        columns[2].metric("Disk", f"{metrics['disk_usage_percent']:.1f}%")
        ec2_cpu = metrics.get("aws_ec2_cpu_utilization_percent")
        columns[3].metric(
            "EC2 CPU",
            f"{ec2_cpu:.1f}%" if ec2_cpu is not None else "Unavailable",
        )
        ec2_status = metrics.get("aws_ec2_status_check_failed")
        columns[4].metric(
            "EC2 status",
            "Failing"
            if ec2_status == 1
            else "Healthy"
            if ec2_status == 0
            else "Unavailable",
        )
        st.caption(f"Last collected: {metrics['timestamp']}")
        if metrics.get("aws_ec2_source_status") == "not_configured":
            st.caption(
                "EC2 metrics are optional; configure AWS_REGION and "
                "AWS_EC2_INSTANCE_ID to enable CloudWatch."
            )
        if result["incidents"]:
            st.warning(
                f"{result['incident_count']} threshold incident(s) detected."
            )
        else:
            st.success("No threshold incidents detected in the latest collection.")

    live_metrics()

    predictions = api_request("/monitoring/predictions")
    if predictions and predictions["available"]:
        st.subheader(
            f"ML incident forecast · next {predictions['horizon_minutes']} minutes"
        )
        model_status = predictions["model_status"]
        st.caption(
            f"Model status: {'trained on metric history' if model_status == 'trained' else 'safe fallback until enough history is collected'} "
            f"· {predictions['snapshot_count']} snapshots"
        )
        top = predictions["predictions"][0]
        risk_cols = st.columns([1, 2])
        risk_cols[0].metric(
            top["incident_type"].replace("_", " ").title(),
            f"{top['probability']:.1f}%",
            top["risk_level"],
        )
        risk_cols[1].write(top["explanation"])
        for item in predictions["predictions"][1:]:
            st.progress(
                item["probability"] / 100,
                text=(
                    f"{item['incident_type'].replace('_', ' ').title()} "
                    f"· {item['probability']:.1f}% · {item['risk_level']}"
                ),
            )
        with st.expander("ML evaluation, drift, and model lineage"):
            st.caption(
                "Labels are currently rule-derived threshold outcomes. "
                "Backtesting becomes representative only after enough observed incidents exist."
            )
            st.json(predictions.get("drift", {}))
            st.json(predictions.get("evaluations", {}))
            st.json(predictions.get("prediction_monitoring", {}))
            st.json(top.get("local_feature_contributions", []))
            st.json(top.get("shap_feature_contributions", []))
            if st.button("Compare ML models"):
                benchmark = api_request(
                    "/monitoring/predictions/benchmark"
                )
                if benchmark:
                    st.json(benchmark)
            if st.button("Retrain model artifacts now"):
                retrained = api_request("/monitoring/predictions/retrain", "POST")
                if retrained:
                    st.success("Retraining complete or reported insufficient data.")
                    st.json(retrained)
    elif predictions:
        st.subheader("ML incident forecast")
        st.info(predictions["message"])

    statistics = api_request("/incidents/statistics")
    if statistics:
        st.subheader("Incident summary")
        values = statistics["statistics"]
        columns = st.columns(4)
        columns[0].metric("Total", values["total_incidents"])
        columns[1].metric("Open", values["status"]["OPEN"])
        columns[2].metric("Acknowledged", values["status"]["ACKNOWLEDGED"])
        columns[3].metric("Resolved", values["status"]["RESOLVED"])

with incidents_tab:
    st.subheader("Incident queue")
    incidents = load_incidents()
    if incidents is None:
        st.stop()
    if not incidents:
        st.info("No incidents have been recorded.")
    else:
        st.dataframe(
            [
                {
                    "ID": item["id"],
                    "Type": item["type"],
                    "Severity": item["severity"],
                    "Status": item["status"],
                    "Message": item["message"],
                    "Created": item["created_at"],
                }
                for item in incidents
            ],
            width="stretch",
            hide_index=True,
        )

        incident_ids = [item["id"] for item in incidents]
        selected_id = st.selectbox("Select incident", incident_ids)
        selected = next(item for item in incidents if item["id"] == selected_id)
        st.markdown(f"### {selected['type']} · {selected['severity']}")
        st.write(selected["message"])
        with st.expander("Audit history"):
            audit = api_request(f"/incidents/{selected_id}/audit")
            if audit and audit["history"]:
                st.dataframe(audit["history"], width="stretch")
            elif audit:
                st.info("No audit events have been recorded.")

        action_col, investigate_col = st.columns([1, 1])
        if selected["status"] == "OPEN":
            if action_col.button("Acknowledge", key=f"ack-{selected_id}"):
                result = api_request(
                    f"/incidents/{selected_id}/acknowledge",
                    "PATCH",
                )
                if result:
                    st.success(result["message"])
                    st.rerun()
        if selected["status"] in {"OPEN", "ACKNOWLEDGED"}:
            if action_col.button("Resolve", key=f"resolve-{selected_id}"):
                result = api_request(
                    f"/incidents/{selected_id}/resolve",
                    "PATCH",
                )
                if result:
                    st.success(result["message"])
                    st.rerun()

        st.warning(
            "Investigation sends incident details, host metrics, and recent "
            "logs to Google Gemini. Common credential patterns are redacted, "
            "but redaction is not exhaustive; only proceed if this data is "
            "safe to share."
        )
        consent = st.checkbox(
            "I authorize sending this incident context to Gemini.",
            key=f"consent-{selected_id}",
        )
        if investigate_col.button(
            "Investigate with Gemini",
            key=f"investigate-{selected_id}",
            type="primary",
            disabled=not consent,
        ):
            with st.spinner(
                "Collecting context and querying Gemini "
                "(up to about 40 seconds)..."
            ):
                result = api_request(
                    f"/incidents/{selected_id}/investigate",
                    "POST",
                    payload={"confirm_external_processing": True},
                )
            if result:
                st.session_state[f"latest-investigation-{selected_id}"] = (
                    result["investigation"]
                )

        investigation = st.session_state.get(
            f"latest-investigation-{selected_id}"
        )
        if investigation is None:
            response = api_request(
                f"/incidents/{selected_id}/investigations"
            )
            if response and response["investigations"]:
                investigation = response["investigations"][0]

        if investigation:
            st.divider()
            st.subheader("AI investigation")
            st.write(investigation["summary"])
            st.markdown(f"**Probable cause:** {investigation['root_cause']}")
            st.progress(investigation["confidence"] / 100)
            st.caption(f"Confidence: {investigation['confidence']}%")
            with st.expander("Evidence and source status"):
                st.json(
                    {
                        "evidence": investigation["evidence"],
                        "source_status": investigation["source_status"],
                        "metrics": investigation["metrics"],
                    }
                )
                if investigation["logs"]:
                    st.code("\n".join(investigation["logs"]), language="text")
                else:
                    st.info("No Loki log lines were available for this investigation.")

            st.markdown("#### Remediation proposals")
            for recommendation in investigation["recommendations"]:
                with st.container(border=True):
                    st.markdown(
                        f"**{recommendation['title']}** · "
                        f"Risk: {recommendation['risk_level']}"
                    )
                    st.write(recommendation["description"])
                    if recommendation["approval_status"] == "PENDING":
                        if st.button(
                            "Approve recommendation",
                            key=f"approve-{recommendation['id']}",
                        ):
                            approved = api_request(
                                f"/remediations/{recommendation['id']}/approve",
                                "POST",
                            )
                            if approved:
                                recommendation["approval_status"] = "APPROVED"
                                recommendation["approved_by"] = (
                                    "streamlit-operator"
                                )
                                st.success(approved["message"])
                                st.rerun()
                    else:
                        st.success(
                            f"Approved by {recommendation['approved_by']}. "
                            "No action has been executed yet."
                        )
                        st.warning(
                            "The allowlisted action restarts only the "
                            "CloudPilot backend service on the configured EC2 "
                            "instance. It does not execute AI-generated shell "
                            "commands or restart other infrastructure."
                        )
                        confirm_restart = st.checkbox(
                            "I understand this causes a brief backend interruption.",
                            key=f"confirm-restart-{recommendation['id']}",
                        )
                        if st.button(
                            "Submit approved backend restart",
                            key=f"execute-{recommendation['id']}",
                            disabled=not confirm_restart,
                        ):
                            execution = api_request(
                                f"/remediations/{recommendation['id']}/execute",
                                "POST",
                                payload={
                                    "action": "restart_cloudpilot_backend",
                                },
                            )
                            if execution:
                                st.session_state[
                                    f"execution-{recommendation['id']}"
                                ] = execution["execution"]
                                st.success(execution["message"])

                        last_execution = st.session_state.get(
                            f"execution-{recommendation['id']}"
                        )
                        if last_execution:
                            st.write(
                                f"Execution status: **{last_execution['status']}**"
                            )
                            if last_execution["result_summary"]:
                                st.caption(last_execution["result_summary"])
                            if st.button(
                                "Refresh execution status",
                                key=f"refresh-execution-{recommendation['id']}",
                            ):
                                refreshed = api_request(
                                    f"/remediations/{recommendation['id']}/execution"
                                )
                                if refreshed:
                                    st.session_state[
                                        f"execution-{recommendation['id']}"
                                    ] = refreshed["execution"]
                                    st.rerun()
