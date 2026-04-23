# pyright: reportMissingImports=false, reportOperatorIssue=false
# pyright: reportAttributeAccessIssue=false
"""Sentinel-Timer · Companion Dashboard.

A **Streamlit** web application that serves as the companion
digital interface for the Sentinel-Timer Smart Pomodoro system.

Capabilities:
    1. **Data Import** — reads CSV files from the CIRCUITPY drive
       (or a local copy) and displays raw session data.
    2. **Focus Analytics** — interactive charts showing focus
       trends, interruption patterns, and adaptation history.
    3. **ML Model Training** — trains a scikit-learn Linear
       Regression (+ Random Forest comparison) on collected
       session data to predict optimal focus-to-rest ratios.
    4. **Weight Export** — exports learned model weights as
       ``ml_weights.json`` for on-device inference by the
       ESP32-S3's ``MLEngine``.

Usage::

    cd companion
    pip install -r requirements.txt
    streamlit run dashboard.py

Then open http://localhost:8501 in your browser.
"""

import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.model_selection import cross_val_score
from sklearn.preprocessing import StandardScaler

# ─────────────────────────────────────────────────────────────
#  Page configuration
# ─────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="Sentinel-Timer · Companion",
    page_icon="🧠",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ─────────────────────────────────────────────────────────────
#  Sidebar — Data source
# ─────────────────────────────────────────────────────────────
st.sidebar.title("🛡️ Sentinel-Timer")
st.sidebar.markdown("**Companion Dashboard**")
st.sidebar.markdown("---")

data_source = st.sidebar.radio(
    "Data source",
    ["Upload CSV files", "CIRCUITPY drive path", "Generate sample data"],
    index=2,
)

data_csv = None
session_csv = None
adapt_csv = None

if data_source == "Upload CSV files":
    st.sidebar.markdown("Upload the CSV files from your device.")
    up_data = st.sidebar.file_uploader("data.csv", type="csv", key="data")
    up_session = st.sidebar.file_uploader(
        "session_log.csv", type="csv", key="session"
    )
    up_adapt = st.sidebar.file_uploader(
        "telemetry.csv", type="csv", key="adapt"
    )
    if up_data:
        data_csv = pd.read_csv(up_data)
    if up_session:
        session_csv = pd.read_csv(up_session)
    if up_adapt:
        adapt_csv = pd.read_csv(up_adapt)

elif data_source == "CIRCUITPY drive path":
    drive = st.sidebar.text_input(
        "Path to CIRCUITPY or data folder",
        value="D:/",
    )
    try:
        dp = Path(drive) / "data.csv"
        sp = Path(drive) / "session_log.csv"
        ap = Path(drive) / "telemetry.csv"
        if dp.exists():
            data_csv = pd.read_csv(dp)
        if sp.exists():
            session_csv = pd.read_csv(sp)
        if ap.exists():
            adapt_csv = pd.read_csv(ap)
    except Exception as exc:
        st.sidebar.error(f"Error reading files: {exc}")

else:
    # ── Generate realistic sample data ───────────────────────
    np.random.seed(42)
    n = 40

    session_ids = list(range(1, n + 1))
    desk_times = np.random.normal(1200, 300, n).clip(300, 2400)
    away_times = np.random.normal(200, 120, n).clip(30, 600)
    micro_breaks = np.random.poisson(2, n)
    avg_distances = np.random.normal(45, 15, n).clip(10, 100)
    total_times = desk_times + away_times
    presence_pcts = desk_times / total_times * 100

    data_csv = pd.DataFrame(
        {
            "timestamp_s": np.cumsum(total_times + 120),
            "session_id": session_ids,
            "pomodoro_state": ["WORK"] * n,
            "desk_time_s": desk_times.round(1),
            "away_time_s": away_times.round(1),
            "micro_break_count": micro_breaks,
            "avg_distance_cm": avg_distances.round(1),
            "presence_pct": presence_pcts.round(1),
        }
    )

    # Target durations correlated with behavior
    target_durations = 1500 + np.random.normal(0, 120, n)
    focus_densities = (desk_times / target_durations).clip(0, 1)

    session_csv = pd.DataFrame(
        {
            "session_start_time": data_csv["timestamp_s"]
            - total_times,
            "session_id": session_ids,
            "target_duration": target_durations.round(1),
            "actual_focus_time": desk_times.round(1),
            "interruption_count": micro_breaks,
            "final_state": ["WORK"] * n,
            "focus_density": focus_densities.round(4),
        }
    )

    # Adaptation events
    classifications = np.random.choice(
        ["HIGH", "MODERATE", "LOW", "COGNITIVE_FATIGUE"],
        n,
        p=[0.25, 0.45, 0.2, 0.1],
    )
    adapt_csv = pd.DataFrame(
        {
            "timestamp": data_csv["timestamp_s"],
            "session_id": session_ids,
            "focus_density": (
                total_times / (micro_breaks + 1)
            ).round(2),
            "focus_ratio": (
                desk_times / total_times
            ).round(4),
            "classification": classifications,
            "fatigue_slope": np.random.normal(0, 50, n).round(4),
            "fatigue_detected": (
                classifications == "COGNITIVE_FATIGUE"
            ).astype(int),
            "adapted_work_s": (
                1500 + np.random.normal(0, 120, n)
            )
            .clip(900, 2700)
            .round(1),
            "adapted_short_break_s": (
                300 + np.random.normal(0, 60, n)
            )
            .clip(180, 900)
            .round(1),
            "adapted_long_break_s": (
                900 + np.random.normal(0, 120, n)
            )
            .clip(300, 1500)
            .round(1),
        }
    )
    st.sidebar.success("✅ Sample data generated (40 sessions)")


# ─────────────────────────────────────────────────────────────
#  Tabs
# ─────────────────────────────────────────────────────────────
tab1, tab2, tab3, tab4 = st.tabs(
    ["📊 Overview", "🔍 Focus Analytics", "🤖 ML Model", "📤 Export"]
)

# ─────────────────────────────────────────────────────────────
#  Tab 1 — Overview
# ─────────────────────────────────────────────────────────────
with tab1:
    st.header("📊 Session Overview")

    if session_csv is not None and len(session_csv) > 0:
        col1, col2, col3, col4 = st.columns(4)
        col1.metric(
            "Total Sessions", len(session_csv)
        )
        col2.metric(
            "Avg Focus Density",
            f"{session_csv['focus_density'].mean():.1%}",
        )
        col3.metric(
            "Total Focus Time",
            f"{session_csv['actual_focus_time'].sum() / 3600:.1f} hrs",
        )
        col4.metric(
            "Avg Interruptions",
            f"{session_csv['interruption_count'].mean():.1f}",
        )

        st.subheader("Focus Density Over Sessions")
        fig = px.line(
            session_csv,
            x="session_id",
            y="focus_density",
            title="Focus Density Trend",
            labels={
                "session_id": "Session",
                "focus_density": "Focus Density",
            },
            markers=True,
        )
        fig.add_hline(
            y=0.8,
            line_dash="dash",
            line_color="green",
            annotation_text="Target (80%)",
        )
        fig.update_layout(yaxis_range=[0, 1.1])
        st.plotly_chart(fig, use_container_width=True)

        st.subheader("Raw Session Data")
        st.dataframe(session_csv, use_container_width=True)
    else:
        st.info(
            "No session data loaded. Upload CSV files or "
            "select 'Generate sample data'."
        )

    if data_csv is not None and len(data_csv) > 0:
        st.subheader("Behavioural Feature Data (data.csv)")
        st.dataframe(data_csv, use_container_width=True)

# ─────────────────────────────────────────────────────────────
#  Tab 2 — Focus Analytics
# ─────────────────────────────────────────────────────────────
with tab2:
    st.header("🔍 Focus Analytics")

    if data_csv is not None and len(data_csv) > 0:
        col1, col2 = st.columns(2)

        with col1:
            st.subheader("Desk vs Away Time")
            fig = go.Figure()
            fig.add_trace(
                go.Bar(
                    x=data_csv["session_id"],
                    y=data_csv["desk_time_s"] / 60,
                    name="Desk (min)",
                    marker_color="#2ecc71",
                )
            )
            fig.add_trace(
                go.Bar(
                    x=data_csv["session_id"],
                    y=data_csv["away_time_s"] / 60,
                    name="Away (min)",
                    marker_color="#e74c3c",
                )
            )
            fig.update_layout(
                barmode="stack",
                xaxis_title="Session",
                yaxis_title="Minutes",
            )
            st.plotly_chart(fig, use_container_width=True)

        with col2:
            st.subheader("Micro-Break Frequency")
            fig = px.bar(
                data_csv,
                x="session_id",
                y="micro_break_count",
                title="Interruptions per Session",
                labels={
                    "session_id": "Session",
                    "micro_break_count": "Micro-Breaks",
                },
                color="micro_break_count",
                color_continuous_scale="RdYlGn_r",
            )
            st.plotly_chart(fig, use_container_width=True)

        st.subheader("Presence Percentage Distribution")
        fig = px.histogram(
            data_csv,
            x="presence_pct",
            nbins=20,
            title="How often are you at your desk?",
            labels={"presence_pct": "Presence %"},
            color_discrete_sequence=["#3498db"],
        )
        st.plotly_chart(fig, use_container_width=True)
    else:
        st.info("No behavioural data loaded.")

    if adapt_csv is not None and len(adapt_csv) > 0:
        st.subheader("Adaptation History")

        col1, col2 = st.columns(2)
        with col1:
            st.markdown("**Classification Distribution**")
            class_counts = adapt_csv[
                "classification"
            ].value_counts()
            fig = px.pie(
                values=class_counts.values,
                names=class_counts.index,
                title="Cognitive Load Classifications",
                color_discrete_sequence=px.colors.qualitative.Set2,
            )
            st.plotly_chart(fig, use_container_width=True)

        with col2:
            st.markdown("**Adapted Work Duration Over Time**")
            fig = px.line(
                adapt_csv,
                x="session_id",
                y="adapted_work_s",
                title="Work Duration Adaptation (seconds)",
                markers=True,
            )
            fig.add_hline(
                y=1500,
                line_dash="dash",
                line_color="gray",
                annotation_text="Baseline (25 min)",
            )
            st.plotly_chart(fig, use_container_width=True)

        st.subheader("Adaptation Events (telemetry.csv)")
        st.dataframe(adapt_csv, use_container_width=True)

# ─────────────────────────────────────────────────────────────
#  Tab 3 — ML Model
# ─────────────────────────────────────────────────────────────
with tab3:
    st.header("🤖 Machine Learning Model")
    st.markdown(
        """
        This tab trains a **lightweight ML model** that predicts
        optimal focus-to-rest ratios based on your behavioural
        data.

        **Pipeline:**
        1. Merge `data.csv` and `session_log.csv` on `session_id`
        2. Extract features: desk time, away time, micro-breaks,
           presence %
        3. Train **Linear Regression** (exportable to device) and
           **Random Forest** (comparison benchmark)
        4. Evaluate with cross-validation
        5. Export weights as `ml_weights.json` for on-device
           inference
        """
    )

    if (
        data_csv is not None
        and session_csv is not None
        and len(data_csv) >= 10
        and len(session_csv) >= 10
    ):
        # ── Merge datasets ───────────────────────────────────
        merged = pd.merge(
            data_csv, session_csv, on="session_id", how="inner"
        )

        if len(merged) < 10:
            st.warning(
                f"Only {len(merged)} matched sessions — "
                "need at least 10 for reliable training."
            )
        else:
            st.success(
                f"✅ {len(merged)} sessions available for "
                "training"
            )

            # ── Feature matrix ───────────────────────────────
            feature_cols = [
                "desk_time_s",
                "away_time_s",
                "micro_break_count",
                "presence_pct",
            ]
            X = merged[feature_cols].values
            y_focus = merged["focus_density"].values

            # Target: optimal durations from adaptation data
            if (
                adapt_csv is not None
                and "adapted_work_s" in adapt_csv.columns
            ):
                adapt_merged = pd.merge(
                    merged,
                    adapt_csv[
                        [
                            "session_id",
                            "adapted_work_s",
                            "adapted_short_break_s",
                        ]
                    ],
                    on="session_id",
                    how="left",
                )
                y_work = adapt_merged["adapted_work_s"].fillna(
                    1500
                ).values
                y_break = adapt_merged[
                    "adapted_short_break_s"
                ].fillna(300).values
            else:
                # Derive targets from focus density
                y_work = 1500 * (
                    0.8 + 0.4 * y_focus
                )  # better focus → longer work
                y_break = 300 * (
                    1.4 - 0.4 * y_focus
                )  # better focus → shorter break

            # ── Scale features ───────────────────────────────
            scaler = StandardScaler()
            X_scaled = scaler.fit_transform(X)

            # ── Train / Evaluate ─────────────────────────────
            st.subheader("Model Training")

            if st.button("🚀 Train Models", type="primary"):
                with st.spinner("Training models..."):
                    # --- Linear Regression (work) ---
                    lr_work = LinearRegression()
                    lr_work.fit(X_scaled, y_work)
                    lr_work_pred = lr_work.predict(X_scaled)
                    lr_work_r2 = r2_score(y_work, lr_work_pred)
                    lr_work_mae = mean_absolute_error(
                        y_work, lr_work_pred
                    )

                    # --- Linear Regression (break) ---
                    lr_break = LinearRegression()
                    lr_break.fit(X_scaled, y_break)
                    lr_break_pred = lr_break.predict(X_scaled)
                    lr_break_r2 = r2_score(
                        y_break, lr_break_pred
                    )
                    lr_break_mae = mean_absolute_error(
                        y_break, lr_break_pred
                    )

                    # --- Random Forest (work, comparison) ---
                    rf_work = RandomForestRegressor(
                        n_estimators=50,
                        max_depth=5,
                        random_state=42,
                    )
                    rf_work.fit(X_scaled, y_work)
                    rf_work_pred = rf_work.predict(X_scaled)
                    rf_work_r2 = r2_score(y_work, rf_work_pred)

                    # --- Cross-validation ---
                    cv_folds = min(5, len(X))
                    lr_cv = cross_val_score(
                        LinearRegression(),
                        X_scaled,
                        y_work,
                        cv=cv_folds,
                        scoring="r2",
                    )

                # ── Display results ──────────────────────────
                st.subheader("📈 Model Performance")

                col1, col2, col3 = st.columns(3)
                col1.metric(
                    "LR Work R²",
                    f"{lr_work_r2:.3f}",
                )
                col2.metric(
                    "LR Break R²",
                    f"{lr_break_r2:.3f}",
                )
                col3.metric(
                    "RF Work R² (benchmark)",
                    f"{rf_work_r2:.3f}",
                )

                col1, col2, col3 = st.columns(3)
                col1.metric(
                    "LR Work MAE",
                    f"{lr_work_mae:.0f} s",
                )
                col2.metric(
                    "LR Break MAE",
                    f"{lr_break_mae:.0f} s",
                )
                col3.metric(
                    "Cross-Val R² (mean)",
                    f"{lr_cv.mean():.3f} ± {lr_cv.std():.3f}",
                )

                # ── Predicted vs Actual ──────────────────────
                st.subheader("Predicted vs Actual (Work Duration)")
                fig = go.Figure()
                fig.add_trace(
                    go.Scatter(
                        x=y_work,
                        y=lr_work_pred,
                        mode="markers",
                        name="Linear Regression",
                        marker=dict(color="#3498db", size=8),
                    )
                )
                fig.add_trace(
                    go.Scatter(
                        x=y_work,
                        y=rf_work_pred,
                        mode="markers",
                        name="Random Forest",
                        marker=dict(
                            color="#e74c3c",
                            size=8,
                            symbol="diamond",
                        ),
                    )
                )
                # Perfect prediction line
                min_v = min(y_work.min(), lr_work_pred.min())
                max_v = max(y_work.max(), lr_work_pred.max())
                fig.add_trace(
                    go.Scatter(
                        x=[min_v, max_v],
                        y=[min_v, max_v],
                        mode="lines",
                        name="Perfect",
                        line=dict(color="gray", dash="dash"),
                    )
                )
                fig.update_layout(
                    xaxis_title="Actual Work Duration (s)",
                    yaxis_title="Predicted Work Duration (s)",
                )
                st.plotly_chart(fig, use_container_width=True)

                # ── Feature Importance ───────────────────────
                st.subheader("Feature Importance")
                col1, col2 = st.columns(2)

                with col1:
                    st.markdown(
                        "**Linear Regression Coefficients**"
                    )
                    coef_df = pd.DataFrame(
                        {
                            "Feature": feature_cols,
                            "Work Weight": lr_work.coef_,
                            "Break Weight": lr_break.coef_,
                        }
                    )
                    fig = px.bar(
                        coef_df,
                        x="Feature",
                        y=["Work Weight", "Break Weight"],
                        barmode="group",
                        title="Learned Feature Weights",
                    )
                    st.plotly_chart(
                        fig, use_container_width=True
                    )

                with col2:
                    st.markdown(
                        "**Random Forest Feature Importance**"
                    )
                    imp_df = pd.DataFrame(
                        {
                            "Feature": feature_cols,
                            "Importance": (
                                rf_work.feature_importances_
                            ),
                        }
                    ).sort_values("Importance", ascending=True)
                    fig = px.bar(
                        imp_df,
                        x="Importance",
                        y="Feature",
                        orientation="h",
                        title="Which features matter most?",
                        color="Importance",
                        color_continuous_scale="Viridis",
                    )
                    st.plotly_chart(
                        fig, use_container_width=True
                    )

                # ── Store in session state for export ────────
                st.session_state["lr_work"] = lr_work
                st.session_state["lr_break"] = lr_break
                st.session_state["scaler"] = scaler
                st.session_state["lr_work_r2"] = lr_work_r2
                st.session_state["lr_break_r2"] = lr_break_r2
                st.session_state["n_samples"] = len(X)
                st.session_state["feature_cols"] = feature_cols

                st.success(
                    "✅ Models trained! Go to the **Export** "
                    "tab to download weights."
                )

    elif data_csv is not None and len(data_csv) < 10:
        st.warning(
            f"Only {len(data_csv)} sessions collected — "
            "need at least **10** for ML training.  "
            "Keep using the timer!"
        )
    else:
        st.info(
            "Load your CSV data to train the ML model."
        )

# ─────────────────────────────────────────────────────────────
#  Tab 4 — Export Weights
# ─────────────────────────────────────────────────────────────
with tab4:
    st.header("📤 Export ML Weights")
    st.markdown(
        """
        Export the trained Linear Regression weights as a JSON
        file.  Copy this file to the **root** of your CIRCUITPY
        USB drive as `ml_weights.json`.

        The ESP32-S3's `MLEngine` will load these weights on
        boot and use them to make real-time predictions.
        """
    )

    if "lr_work" in st.session_state:
        lr_work = st.session_state["lr_work"]
        lr_break = st.session_state["lr_break"]
        scaler = st.session_state["scaler"]
        feature_cols = st.session_state["feature_cols"]

        # Combined R² (average of work and break)
        combined_r2 = (
            st.session_state["lr_work_r2"]
            + st.session_state["lr_break_r2"]
        ) / 2

        weights_dict = {
            "model": "linear_regression",
            "version": 1,
            "feature_names": feature_cols,
            "scaler_mean": scaler.mean_.tolist(),
            "scaler_std": scaler.scale_.tolist(),
            "work_weights": lr_work.coef_.tolist(),
            "work_bias": float(lr_work.intercept_),
            "break_weights": lr_break.coef_.tolist(),
            "break_bias": float(lr_break.intercept_),
            "r2_score": round(combined_r2, 4),
            "trained_samples": st.session_state["n_samples"],
            "trained_at": pd.Timestamp.now().isoformat(),
        }

        # Preview
        st.subheader("Weight File Preview")
        st.json(weights_dict)

        # Blend factor preview
        samples = weights_dict["trained_samples"]
        r2 = weights_dict["r2_score"]
        sample_conf = min(1.0, samples / 30.0)
        blend = min(0.6, sample_conf * max(0.0, r2) * 0.6)
        st.info(
            f"**On-device blend factor:** {blend:.1%} "
            f"(ML influence on final recommendation). "
            f"Sample confidence: {sample_conf:.1%}, "
            f"R² confidence: {r2:.3f}"
        )

        # Download button
        json_str = json.dumps(weights_dict, indent=2)
        st.download_button(
            label="⬇️ Download ml_weights.json",
            data=json_str,
            file_name="ml_weights.json",
            mime="application/json",
            type="primary",
        )

        # Direct save option
        st.markdown("---")
        save_path = st.text_input(
            "Or save directly to path (e.g. D:/ml_weights.json)",
            value="",
        )
        if save_path and st.button("💾 Save to path"):
            try:
                with open(save_path, "w") as f:
                    json.dump(weights_dict, f, indent=2)
                st.success(f"✅ Saved to {save_path}")
            except Exception as exc:
                st.error(f"Failed: {exc}")

    else:
        st.warning(
            "No trained model available. Go to the "
            "**ML Model** tab and click **Train Models** first."
        )

# ─────────────────────────────────────────────────────────────
#  Footer
# ─────────────────────────────────────────────────────────────
st.sidebar.markdown("---")
st.sidebar.markdown(
    "**Sentinel-Timer** v3.0.0  \n"
    "Smart Pomodoro Timer"
)
