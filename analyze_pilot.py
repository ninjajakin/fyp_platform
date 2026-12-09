"""
Pilot Data Analysis Script
--------------------------
Reads all *_trials.csv files from ./data/, computes calibration metrics for:
  1. Difficulty & Timing (Accuracy, Timeouts, Mean/Median/85th-percentile solve times)
  2. Reflection Fatigue (Baseline Q03-Q05 vs. Fatigue Check Q19-Q20 + trial trajectory)
  3. Prompt Comparison (V1 vs. V2 across Solvable vs. Rigged items)
  4. Rigged Plausibility (Single-element rigs vs. Multi-element rigs)
  5. Qualitative Transcript Export (clean table for reading V1 vs. V2 responses)

Outputs summary CSVs to ./analysis_output/
"""

import glob
import os
import pandas as pd

DATA_DIR = "data"
OUTPUT_DIR = "analysis_output"

# Set to True to automatically skip participant IDs starting with "TEST" or "P_TEST"
EXCLUDE_TEST_IDS = True
EXCLUDE_PILOT_IDS = False


def load_all_pilot_data(data_dir):
    pattern = os.path.join(data_dir, "*_trials.csv")
    files = sorted(glob.glob(pattern))

    if not files:
        raise FileNotFoundError(f"No *_trials.csv files found in '{data_dir}/'.")

    dfs = []
    for f in files:
        df = pd.read_csv(f)
        if EXCLUDE_TEST_IDS:
            df = df[~df["participant_id"].astype(str).str.upper().str.startswith(("TEST"))]
        if EXCLUDE_PILOT_IDS:
            df = df[~df["participant_id"].astype(str).str.upper().str.startswith(("PILOT"))]
        if not df.empty:
            dfs.append(df)

    if not dfs:
        raise ValueError("All CSV files were filtered out as TEST IDs. Set EXCLUDE_TEST_IDS = False to include them.")

    combined = pd.concat(dfs, ignore_index=True)

    # Convert milliseconds to seconds for easier reading
    combined["time_on_task_sec"] = combined["time_on_task_ms"] / 1000.0
    combined["first_latency_sec"] = pd.to_numeric(combined["first_response_latency_ms"], errors="coerce") / 1000.0
    combined["reflection_time_sec"] = pd.to_numeric(combined["total_reflection_time_ms"], errors="coerce") / 1000.0

    # Ensure boolean & numeric types
    for col in ["is_correct", "timed_out", "rigged", "trigger_reflection"]:
        combined[col] = combined[col].astype(bool)

    for col in ["strikes_triggered", "total_keystroke_count", "total_backspace_count", "total_word_count"]:
        combined[col] = pd.to_numeric(combined[col], errors="coerce")

    # Compute total hover time across all 8 options (in seconds)
    hover_cols = [f"hover_opt_{i}_ms" for i in range(1, 9)]
    combined["total_hover_sec"] = combined[hover_cols].sum(axis=1) / 1000.0

    return combined


def p85(series):
    return series.quantile(0.85)


def run_analysis():
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    df = load_all_pilot_data(DATA_DIR)

    n_participants = df["participant_id"].nunique()
    n_sessions = df["session_id"].nunique()
    print("=" * 72)
    print(f"PILOT ANALYSIS SUMMARY | Participants: {n_participants} | Sessions: {n_sessions} | Total Trials: {len(df)}")
    print("=" * 72)

    # -------------------------------------------------------------------------
    # 1. DIFFICULTY & TIMING BY TIER
    # -------------------------------------------------------------------------
    tier_order = [
        "Warm-up",
        "Baseline",
        "Ramp 1",
        "Ramp 2",
        "Rigged Check (Single)",
        "Rigged Check (Multi)",
        "Fatigue Check",
    ]

    tier_summary = (
        df.groupby("tier", as_index=False)
        .agg(
            n_trials=("pilot_id", "count"),
            accuracy_pct=("is_correct", lambda s: round(s.mean() * 100, 1)),
            timeout_pct=("timed_out", lambda s: round(s.mean() * 100, 1)),
            mean_solve_sec=("time_on_task_sec", lambda s: round(s.mean(), 1)),
            median_solve_sec=("time_on_task_sec", lambda s: round(s.median(), 1)),
            p85_solve_sec=("time_on_task_sec", lambda s: round(p85(s), 1)),
            max_solve_sec=("time_on_task_sec", lambda s: round(s.max(), 1)),
            mean_words=("total_word_count", lambda s: round(s.mean(), 1)),
            mean_latency_sec=("first_latency_sec", lambda s: round(s.mean(), 1)),
            mean_strikes=("strikes_triggered", lambda s: round(s.mean(), 2)),
        )
    )
    tier_summary["tier"] = pd.Categorical(tier_summary["tier"], categories=tier_order, ordered=True)
    tier_summary = tier_summary.sort_values("tier")
    tier_summary.to_csv(os.path.join(OUTPUT_DIR, "1_summary_by_tier.csv"), index=False)

    print("\n--- 1. SUMMARY BY TIER (Difficulty, Timing & Reflection) ---")
    print(tier_summary.to_string(index=False))

    # Recommended timer calibration based on 85th percentile of CORRECT Baseline/Ramp 1/Ramp 2 trials
    solvable_correct = df[(~df["rigged"]) & (df["is_correct"]) & (df["tier"].isin(["Baseline", "Ramp 1", "Ramp 2"]))]
    if not solvable_correct.empty:
        rec_p85 = solvable_correct["time_on_task_sec"].quantile(0.85)
        rec_p90 = solvable_correct["time_on_task_sec"].quantile(0.90)
        print(f"\n[Timer Calibration] Correct solvable trials (Baseline/Ramp1/Ramp2): "
              f"85th pct = {rec_p85:.1f}s | 90th pct = {rec_p90:.1f}s")

    # -------------------------------------------------------------------------
    # 2. PER-ITEM BREAKDOWN
    # -------------------------------------------------------------------------
    item_summary = (
        df.groupby(["pilot_id", "source_id", "tier", "complexity_score", "rigged"], as_index=False)
        .agg(
            n_trials=("participant_id", "count"),
            accuracy_pct=("is_correct", lambda s: round(s.mean() * 100, 1)),
            timeout_pct=("timed_out", lambda s: round(s.mean() * 100, 1)),
            mean_solve_sec=("time_on_task_sec", lambda s: round(s.mean(), 1)),
            p85_solve_sec=("time_on_task_sec", lambda s: round(p85(s), 1)),
            mean_words=("total_word_count", lambda s: round(s.mean(), 1)),
        )
        .sort_values("pilot_id")
    )
    item_summary.to_csv(os.path.join(OUTPUT_DIR, "2_summary_by_item.csv"), index=False)

    # -------------------------------------------------------------------------
    # 3. REFLECTION FATIGUE CHECK (Baseline Q03-Q05 vs. Fatigue Check Q19-Q20)
    # -------------------------------------------------------------------------
    fatigue_df = df[df["tier"].isin(["Baseline", "Fatigue Check"])].copy()
    fatigue_summary = (
        fatigue_df.groupby(["participant_id", "prompt_version", "tier"], as_index=False)
        .agg(
            mean_words=("total_word_count", lambda s: round(s.mean(), 1)),
            mean_latency_sec=("first_latency_sec", lambda s: round(s.mean(), 1)),
            mean_backspaces=("total_backspace_count", lambda s: round(s.mean(), 1)),
            mean_strikes=("strikes_triggered", lambda s: round(s.mean(), 2)),
        )
    )
    fatigue_summary.to_csv(os.path.join(OUTPUT_DIR, "3_fatigue_check_by_participant.csv"), index=False)

    print("\n--- 2. FATIGUE CHECK: BASELINE (Q03-Q05) vs. FATIGUE CHECK (Q19-Q20) ---")
    fatigue_overall = (
        fatigue_df.groupby("tier", as_index=False)
        .agg(
            mean_words=("total_word_count", lambda s: round(s.mean(), 1)),
            median_words=("total_word_count", lambda s: round(s.median(), 1)),
            mean_latency_sec=("first_latency_sec", lambda s: round(s.mean(), 1)),
            mean_strikes=("strikes_triggered", lambda s: round(s.mean(), 2)),
        )
    )
    print(fatigue_overall.to_string(index=False))

    # -------------------------------------------------------------------------
    # 4. PROMPT COMPARISON: V1 vs. V2 (Solvable vs. Rigged)
    # -------------------------------------------------------------------------
    refl_df = df[df["trigger_reflection"]].copy()
    refl_df["condition"] = refl_df.apply(
        lambda r: r["tier"] if r["rigged"] else ("Solvable - Correct" if r["is_correct"] else "Solvable - Incorrect"),
        axis=1,
    )

    prompt_summary = (
        refl_df.groupby(["prompt_version", "condition"], as_index=False)
        .agg(
            n_trials=("pilot_id", "count"),
            mean_words=("total_word_count", lambda s: round(s.mean(), 1)),
            median_words=("total_word_count", lambda s: round(s.median(), 1)),
            mean_latency_sec=("first_latency_sec", lambda s: round(s.mean(), 1)),
            mean_backspaces=("total_backspace_count", lambda s: round(s.mean(), 1)),
            mean_strikes=("strikes_triggered", lambda s: round(s.mean(), 2)),
        )
    )
    prompt_summary.to_csv(os.path.join(OUTPUT_DIR, "4_prompt_v1_vs_v2.csv"), index=False)

    print("\n--- 3. PROMPT COMPARISON (V1 vs. V2 across Outcomes) ---")
    print(prompt_summary.to_string(index=False))

    # -------------------------------------------------------------------------
    # 5. QUALITATIVE TRANSCRIPT EXPORT (For Pragmalinguistic Inspection)
    # -------------------------------------------------------------------------
    transcript_cols = [
        "prompt_version",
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
        "strikes_triggered",
        "raw_transcript",
    ]
    transcripts = refl_df[transcript_cols].sort_values(["prompt_version", "pilot_id", "participant_id"])
    transcripts.to_csv(os.path.join(OUTPUT_DIR, "5_transcripts_for_review.csv"), index=False)

    print("\n" + "=" * 72)
    print(f"All 5 reports exported to './{OUTPUT_DIR}/'.")
    print("Open '5_transcripts_for_review.csv' in Excel/Sheets to compare V1 vs. V2 language.")
    print("=" * 72)


if __name__ == "__main__":
    run_analysis()