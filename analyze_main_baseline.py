"""
Main Study — Automated Initial Behavioral & Psycholinguistic Analysis
---------------------------------------------------------------------
Reads all *_trials.csv (and matching *_full.json) files from ./data/ and outputs:
  1. Sample hygiene, completion status & demographics summary
  2. Per-item & per-tier performance summary
  3. Confound checks:
     - Counterbalancing (MAIN_A vs. MAIN_B) via Mann-Whitney U
     - Conditional Moderate Challenge branch (Q06-reflected vs. Q07-reflected)
  4. Manipulation check (Within-subject Baseline vs. Induced Failure vs. Recovery)
     via Friedman test + pairwise Wilcoxon signed-rank tests
  5. Covariate & individual-differences structure:
     - Trial-level Spearman correlation matrix (rho + p-values)
     - Participant-level trait correlations & within-subject Delta (Δ) scores
  6. Clean transcript export (6_transcripts_for_coding.csv) with blank columns
     ready for manual pragmatic coding and future merging.

Outputs all reports to ./main_analysis_output/
"""

import glob
import json
import os
import numpy as np
import pandas as pd
from scipy import stats

DATA_DIR = "data"
OUTPUT_DIR = "main_analysis_output"

# Flip to False if you want to dry-run this script on TEST_* dummy sessions
EXCLUDE_TEST_IDS = False
EXPECTED_TRIALS = 11


# =============================================================================
# SAFE STATISTICAL HELPERS (Prevent crashes on small N or zero-variance data)
# =============================================================================
def safe_mannwhitneyu(group_a, group_b):
    a = pd.Series(group_a).dropna()
    b = pd.Series(group_b).dropna()
    if len(a) < 2 or len(b) < 2:
        return np.nan, np.nan
    try:
        u_stat, p_val = stats.mannwhitneyu(a, b, alternative="two-sided")
        return round(float(u_stat), 3), round(float(p_val), 4)
    except ValueError:
        return np.nan, np.nan


def safe_wilcoxon(x, y):
    df_pair = pd.DataFrame({"x": x, "y": y}).dropna()
    if len(df_pair) < 3 or (df_pair["x"] - df_pair["y"]).eq(0).all():
        return np.nan, np.nan, len(df_pair)
    try:
        w_stat, p_val = stats.wilcoxon(df_pair["x"], df_pair["y"])
        return round(float(w_stat), 3), round(float(p_val), 4), len(df_pair)
    except ValueError:
        return np.nan, np.nan, len(df_pair)


def safe_friedman(a, b, c):
    df_tri = pd.DataFrame({"a": a, "b": b, "c": c}).dropna()
    if len(df_tri) < 3:
        return np.nan, np.nan, len(df_tri)
    try:
        stat, p_val = stats.friedmanchisquare(df_tri["a"], df_tri["b"], df_tri["c"])
        return round(float(stat), 3), round(float(p_val), 4), len(df_tri)
    except ValueError:
        return np.nan, np.nan, len(df_tri)


def spearman_matrix(df, cols):
    """Returns two DataFrames: Spearman rho matrix and p-value matrix."""
    rho_mat = pd.DataFrame(index=cols, columns=cols, dtype=float)
    p_mat = pd.DataFrame(index=cols, columns=cols, dtype=float)

    for c1 in cols:
        for c2 in cols:
            if c1 == c2:
                rho_mat.loc[c1, c2] = 1.0 if df[c1].dropna().nunique() >= 2 else np.nan
                p_mat.loc[c1, c2] = 0.0 if df[c1].dropna().nunique() >= 2 else np.nan
                continue

            valid = df[[c1, c2]].dropna()
            if len(valid) < 3 or valid[c1].nunique() < 2 or valid[c2].nunique() < 2:
                rho_mat.loc[c1, c2] = np.nan
                p_mat.loc[c1, c2] = np.nan
            else:
                r, p = stats.spearmanr(valid[c1], valid[c2])
                rho_mat.loc[c1, c2] = round(float(r), 3)
                p_mat.loc[c1, c2] = round(float(p), 4)
    return rho_mat, p_mat


# =============================================================================
# DATA LOADING & FEATURE ENGINEERING
# =============================================================================
def load_dataset(data_dir):
    csv_files = sorted(glob.glob(os.path.join(data_dir, "*_trials.csv")))
    if not csv_files:
        raise FileNotFoundError(f"No *_trials.csv files found in '{data_dir}/'.")

    dfs = []
    session_statuses = {}

    for csv_path in csv_files:
        df = pd.read_csv(csv_path)
        if EXCLUDE_TEST_IDS:
            df = df[
                ~df["participant_id"]
                .astype(str)
                .str.upper()
                .str.startswith(("TEST", "P_TEST", "PILOT"))
            ]
        if df.empty:
            continue

        # Check companion _full.json for official completion status if available
        json_path = csv_path.replace("_trials.csv", "_full.json")
        sid = df["session_id"].iloc[0]
        if os.path.exists(json_path):
            with open(json_path, "r", encoding="utf-8") as jf:
                meta = json.load(jf)
            session_statuses[sid] = meta.get("status", "unknown")
        else:
            session_statuses[sid] = (
                "completed" if len(df) >= EXPECTED_TRIALS else "incomplete"
            )

        dfs.append(df)

    if not dfs:
        raise ValueError(
            "All CSV files were filtered out. Set EXCLUDE_TEST_IDS = False to test on dummy runs."
        )

    combined = pd.concat(dfs, ignore_index=True)
    combined["session_status"] = combined["session_id"].map(session_statuses)

    # Booleans & numerics
    for col in ["is_correct", "timed_out", "rigged", "trigger_reflection"]:
        combined[col] = combined[col].astype(bool)

    combined["is_correct_num"] = combined["is_correct"].astype(int)

    num_cols = [
        "age",
        "years_sg",
        "complexity_score",
        "time_on_task_ms",
        "strikes_triggered",
        "first_response_latency_ms",
        "total_reflection_time_ms",
        "total_keystroke_count",
        "total_backspace_count",
        "total_word_count",
    ]
    for col in num_cols:
        if col in combined.columns:
            combined[col] = pd.to_numeric(combined[col], errors="coerce")

    # Derived timing & editing features
    combined["time_on_task_sec"] = combined["time_on_task_ms"] / 1000.0
    combined["first_latency_sec"] = combined["first_response_latency_ms"] / 1000.0
    combined["reflection_time_sec"] = combined["total_reflection_time_ms"] / 1000.0

    hover_cols = [f"hover_opt_{i}_ms" for i in range(1, 9)]
    combined["total_hover_sec"] = combined[hover_cols].sum(axis=1) / 1000.0

    # Backspaces per word (controls for response length)
    combined["backspaces_per_word"] = np.where(
        combined["total_word_count"] > 0,
        combined["total_backspace_count"] / combined["total_word_count"],
        np.nan,
    )

    return combined


# =============================================================================
# MAIN ANALYSIS PIPELINE
# =============================================================================
def run_analysis():
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    df = load_dataset(DATA_DIR)

    # -------------------------------------------------------------------------
    # 1. SAMPLE HYGIENE & DEMOGRAPHICS
    # -------------------------------------------------------------------------
    session_meta = (
        df.groupby("session_id", as_index=False)
        .agg(
            participant_id=("participant_id", "first"),
            profile_key=("profile_key", "first"),
            session_status=("session_status", "first"),
            trials_completed=("trial_number", "count"),
            reflections_completed=("trigger_reflection", "sum"),
            age=("age", "first"),
            years_sg=("years_sg", "first"),
            language_bg=("language_bg", "first"),
            year_of_study=("year_of_study", "first"),
        )
    )
    session_meta.to_csv(os.path.join(OUTPUT_DIR, "0_sample_hygiene.csv"), index=False)

    print("=" * 76)
    print("MAIN STUDY INITIAL ANALYSIS")
    print("=" * 76)
    print(f"Total Sessions: {len(session_meta)} | Unique Participants: {df['participant_id'].nunique()}")
    print("Status Counts:\n" + session_meta["session_status"].value_counts().to_string())
    print("\nProfile Balance:\n" + session_meta["profile_key"].value_counts().to_string())
    if session_meta["age"].notna().any():
        print(
            f"\nAge: Mean = {session_meta['age'].mean():.1f}, "
            f"SD = {session_meta['age'].std():.1f}, "
            f"Range = {session_meta['age'].min():.0f}–{session_meta['age'].max():.0f}"
        )

    # -------------------------------------------------------------------------
    # 2. PER-ITEM & PER-TIER SUMMARY
    # -------------------------------------------------------------------------
    tier_order = [
        "Warm-up",
        "Baseline",
        "Moderate Challenge",
        "Buffer",
        "Induced Failure",
        "Recovery",
    ]

    tier_summary = (
        df.groupby("tier", as_index=False)
        .agg(
            n_trials=("pilot_id", "count"),
            accuracy_pct=("is_correct", lambda s: round(s.mean() * 100, 1)),
            timeout_pct=("timed_out", lambda s: round(s.mean() * 100, 1)),
            mean_solve_sec=("time_on_task_sec", lambda s: round(s.mean(), 1)),
            median_solve_sec=("time_on_task_sec", lambda s: round(s.median(), 1)),
            p85_solve_sec=("time_on_task_sec", lambda s: round(s.quantile(0.85), 1)),
            mean_hover_sec=("total_hover_sec", lambda s: round(s.mean(), 1)),
            mean_words=("total_word_count", lambda s: round(s.mean(), 1)),
            median_words=("total_word_count", lambda s: round(s.median(), 1)),
            mean_latency_sec=("first_latency_sec", lambda s: round(s.mean(), 1)),
            median_latency_sec=("first_latency_sec", lambda s: round(s.median(), 1)),
            mean_bpw=("backspaces_per_word", lambda s: round(s.mean(), 2)),
            mean_strikes=("strikes_triggered", lambda s: round(s.mean(), 2)),
        )
    )
    tier_summary["tier"] = pd.Categorical(tier_summary["tier"], categories=tier_order, ordered=True)
    tier_summary = tier_summary.sort_values("tier")
    tier_summary.to_csv(os.path.join(OUTPUT_DIR, "1_summary_by_tier.csv"), index=False)

    item_summary = (
        df.groupby(["pilot_id", "source_id", "tier", "complexity_score", "rigged"], as_index=False)
        .agg(
            n_trials=("participant_id", "count"),
            n_reflections=("trigger_reflection", "sum"),
            accuracy_pct=("is_correct", lambda s: round(s.mean() * 100, 1)),
            timeout_pct=("timed_out", lambda s: round(s.mean() * 100, 1)),
            mean_solve_sec=("time_on_task_sec", lambda s: round(s.mean(), 1)),
            median_solve_sec=("time_on_task_sec", lambda s: round(s.median(), 1)),
            mean_words=("total_word_count", lambda s: round(s.mean(), 1)),
            mean_latency_sec=("first_latency_sec", lambda s: round(s.mean(), 1)),
        )
        .sort_values("pilot_id")
    )
    item_summary.to_csv(os.path.join(OUTPUT_DIR, "2_summary_by_item.csv"), index=False)

    print("\n--- 1. SUMMARY BY TIER ---")
    print(tier_summary.to_string(index=False))

    # -------------------------------------------------------------------------
    # 3. CONFOUND CHECKS (MAIN_A vs MAIN_B & Conditional Q06 vs Q07)
    # -------------------------------------------------------------------------
    confound_rows = []

    # 3A. Counterbalancing: MAIN_A vs MAIN_B (participant-level means on Induced Failure)
    rigged_df = df[df["tier"] == "Induced Failure"]
    rigged_p = rigged_df.groupby(["participant_id", "profile_key"], as_index=False).agg(
        time_on_task_sec=("time_on_task_sec", "mean"),
        first_latency_sec=("first_latency_sec", "mean"),
        total_word_count=("total_word_count", "mean"),
        backspaces_per_word=("backspaces_per_word", "mean"),
    )

    for metric in ["time_on_task_sec", "first_latency_sec", "total_word_count", "backspaces_per_word"]:
        g_a = rigged_p[rigged_p["profile_key"] == "MAIN_A"][metric]
        g_b = rigged_p[rigged_p["profile_key"] == "MAIN_B"][metric]
        u_stat, p_val = safe_mannwhitneyu(g_a, g_b)
        confound_rows.append({
            "check": "Counterbalancing (MAIN_A vs MAIN_B on Rigged)",
            "metric": metric,
            "group_1_label": "MAIN_A",
            "group_1_median": round(g_a.median(), 2) if not g_a.empty else np.nan,
            "group_2_label": "MAIN_B",
            "group_2_median": round(g_b.median(), 2) if not g_b.empty else np.nan,
            "U_stat": u_stat,
            "p_value": p_val,
        })

    # 3B. Conditional Reflection Branch: Q06-reflected vs Q07-reflected -> carryover to Rigged
    mod_refl = df[(df["pilot_id"].isin(["Q06", "Q07"])) & (df["trigger_reflection"])]
    branch_map = mod_refl.groupby("participant_id")["pilot_id"].first().to_dict()
    rigged_p["mod_branch"] = rigged_p["participant_id"].map(branch_map)

    for metric in ["time_on_task_sec", "first_latency_sec", "total_word_count", "backspaces_per_word"]:
        g_q6 = rigged_p[rigged_p["mod_branch"] == "Q06"][metric]
        g_q7 = rigged_p[rigged_p["mod_branch"] == "Q07"][metric]
        u_stat, p_val = safe_mannwhitneyu(g_q6, g_q7)
        confound_rows.append({
            "check": "Conditional Branch (Q06-refl vs Q07-refl on Rigged)",
            "metric": metric,
            "group_1_label": "Reflected_Q06 (Q06 Wrong)",
            "group_1_median": round(g_q6.median(), 2) if not g_q6.empty else np.nan,
            "group_2_label": "Reflected_Q07 (Q06 Right)",
            "group_2_median": round(g_q7.median(), 2) if not g_q7.empty else np.nan,
            "U_stat": u_stat,
            "p_value": p_val,
        })

    confound_df = pd.DataFrame(confound_rows)
    confound_df.to_csv(os.path.join(OUTPUT_DIR, "3_confound_checks.csv"), index=False)

    print("\n--- 2. CONFOUND CHECKS (Mann-Whitney U) ---")
    print(confound_df.to_string(index=False))

    # -------------------------------------------------------------------------
    # 4. MANIPULATION CHECK: BASELINE vs INDUCED FAILURE vs RECOVERY
    # -------------------------------------------------------------------------
    core_phases = ["Baseline", "Induced Failure", "Recovery"]
    phase_df = (
        df[df["tier"].isin(core_phases)]
        .groupby(["participant_id", "tier"], as_index=False)
        .agg(
            time_on_task_sec=("time_on_task_sec", "mean"),
            total_hover_sec=("total_hover_sec", "mean"),
            first_latency_sec=("first_latency_sec", "mean"),
            total_word_count=("total_word_count", "mean"),
            total_backspace_count=("total_backspace_count", "mean"),
            backspaces_per_word=("backspaces_per_word", "mean"),
        )
    )

    manip_rows = []
    metrics_to_test = [
        "first_latency_sec",
        "total_word_count",
        "backspaces_per_word",
        "total_backspace_count",
        "time_on_task_sec",
        "total_hover_sec",
    ]

    for m in metrics_to_test:
        piv = phase_df.pivot(index="participant_id", columns="tier", values=m)
        for col in core_phases:
            if col not in piv.columns:
                piv[col] = np.nan

        f_stat, f_p, n_tri = safe_friedman(
            piv["Baseline"], piv["Induced Failure"], piv["Recovery"]
        )
        w_bf, p_bf, _ = safe_wilcoxon(piv["Baseline"], piv["Induced Failure"])
        w_fr, p_fr, _ = safe_wilcoxon(piv["Induced Failure"], piv["Recovery"])
        w_br, p_br, _ = safe_wilcoxon(piv["Baseline"], piv["Recovery"])

        manip_rows.append({
            "metric": m,
            "n_complete": n_tri,
            "baseline_median": round(piv["Baseline"].median(), 2),
            "rigged_median": round(piv["Induced Failure"].median(), 2),
            "recovery_median": round(piv["Recovery"].median(), 2),
            "friedman_stat": f_stat,
            "friedman_p": f_p,
            "wilcoxon_base_vs_rig_p": p_bf,
            "wilcoxon_rig_vs_rec_p": p_fr,
            "wilcoxon_base_vs_rec_p": p_br,
        })

    manip_df = pd.DataFrame(manip_rows)
    manip_df.to_csv(os.path.join(OUTPUT_DIR, "4_manipulation_check_within_subject.csv"), index=False)

    print("\n--- 3. MANIPULATION CHECK (Within-Subject: Baseline vs. Rigged vs. Recovery) ---")
    print(manip_df.to_string(index=False))

    # -------------------------------------------------------------------------
    # 5. COVARIATE STRUCTURE (SPEARMAN MATRIX) & WITHIN-SUBJECT DELTA SCORES
    # -------------------------------------------------------------------------
    corr_cols = [
        "complexity_score",
        "time_on_task_sec",
        "total_hover_sec",
        "is_correct_num",
        "first_latency_sec",
        "total_word_count",
        "total_backspace_count",
        "backspaces_per_word",
    ]
    rho_mat, p_mat = spearman_matrix(df[df["trigger_reflection"]], corr_cols)
    rho_mat.to_csv(os.path.join(OUTPUT_DIR, "5a_spearman_rho_trial_level.csv"))
    p_mat.to_csv(os.path.join(OUTPUT_DIR, "5b_spearman_p_trial_level.csv"))

    print("\n--- 4. TRIAL-LEVEL SPEARMAN CORRELATION MATRIX (Reflection Trials) ---")
    print(rho_mat.to_string())

    # Participant-level Delta (Δ) scores & individual difference traits
    solvable_main = df[(~df["rigged"]) & (df["tier"] != "Warm-up")]
    p_traits = (
        solvable_main.groupby("participant_id", as_index=False)
        .agg(
            profile_key=("profile_key", "first"),
            age=("age", "first"),
            solvable_acc_pct=("is_correct", lambda s: round(s.mean() * 100, 1)),
            mean_solvable_solve_sec=("time_on_task_sec", lambda s: round(s.mean(), 2)),
        )
    )

    for m in ["first_latency_sec", "total_word_count", "backspaces_per_word", "time_on_task_sec"]:
        piv = phase_df.pivot(index="participant_id", columns="tier", values=m)
        for col in core_phases:
            if col not in piv.columns:
                piv[col] = np.nan
        piv = piv.reset_index()
        piv[f"{m}_base"] = piv["Baseline"].round(2)
        piv[f"{m}_rig"] = piv["Induced Failure"].round(2)
        piv[f"{m}_rec"] = piv["Recovery"].round(2)
        piv[f"delta_{m}_rig_minus_base"] = (piv["Induced Failure"] - piv["Baseline"]).round(2)
        piv[f"delta_{m}_rec_minus_base"] = (piv["Recovery"] - piv["Baseline"]).round(2)
        keep = [
            "participant_id",
            f"{m}_base",
            f"{m}_rig",
            f"{m}_rec",
            f"delta_{m}_rig_minus_base",
            f"delta_{m}_rec_minus_base",
        ]
        p_traits = p_traits.merge(piv[keep], on="participant_id", how="left")

    p_traits.to_csv(os.path.join(OUTPUT_DIR, "5c_participant_traits_and_deltas.csv"), index=False)

    # -------------------------------------------------------------------------
    # 6. CLEAN TRANSCRIPT EXPORT FOR MANUAL PRAGMATIC CODING
    # -------------------------------------------------------------------------
    refl_only = df[df["trigger_reflection"]].copy()
    coding_cols = [
        "participant_id",
        "profile_key",
        "trial_number",
        "pilot_id",
        "tier",
        "rigged",
        "is_correct",
        "timed_out",
        "time_on_task_sec",
        "first_latency_sec",
        "total_word_count",
        "total_backspace_count",
        "backspaces_per_word",
        "strikes_triggered",
        "raw_transcript",
    ]
    coding_df = refl_only[coding_cols].sort_values(["participant_id", "trial_number"]).copy()
    # Blank placeholder columns for manual pragmatic coding
    for tag_col in ["code_affect", "code_hedging", "code_attribution", "code_withdrawal", "coding_notes"]:
        coding_df[tag_col] = ""

    coding_df.to_csv(os.path.join(OUTPUT_DIR, "6_transcripts_for_coding.csv"), index=False)

    print("\n" + "=" * 76)
    print(f"Done. All 8 reports exported to './{OUTPUT_DIR}/'.")
    print("=" * 76)


if __name__ == "__main__":
    run_analysis()