import csv
import json
import os
import random
import re
from datetime import datetime, timezone
from flask import Flask, render_template, request, redirect, url_for, session, jsonify

app = Flask(__name__)
app.secret_key = "local-pilot-dev-key"  # Used only for local Flask session state

# Flip to True while testing if you want the Prev/Next dev footer visible
SHOW_DEV_NAV = False

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MANIFEST_PATH = os.path.join(BASE_DIR, "static", "assets", "main_manifest.json")    # change to pilot_manifest.json if running pilot tests
PROMPTS_PATH = os.path.join(BASE_DIR, "config_prompts.json")
DATA_DIR = os.path.join(BASE_DIR, "data")
os.makedirs(DATA_DIR, exist_ok=True)

CSV_COLUMNS = [
    "timestamp_utc",
    "session_id",
    "participant_id",
    "profile_key",
    "prompt_version",
    "age",
    "language_bg",
    "years_sg",
    "year_of_study",
    "trial_number",
    "pilot_id",
    "tier",
    "source_id",
    "complexity_score",
    "rigged",
    "option_order",
    "selected_option_id",
    "selected_display_slot",
    "is_correct",
    "timed_out",
    "time_on_task_ms",
    "hover_opt_1_ms",
    "hover_opt_2_ms",
    "hover_opt_3_ms",
    "hover_opt_4_ms",
    "hover_opt_5_ms",
    "hover_opt_6_ms",
    "hover_opt_7_ms",
    "hover_opt_8_ms",
    "trigger_reflection",
    "strikes_triggered",
    "first_response_latency_ms",
    "total_reflection_time_ms",
    "total_keystroke_count",
    "total_backspace_count",
    "total_word_count",
    "raw_transcript",
]


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def sanitize_id(raw_id):
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "_", raw_id.strip())
    return cleaned or "P_ANON"


def get_session_file_paths(session_id):
    csv_path = os.path.join(DATA_DIR, f"{session_id}_trials.csv")
    json_path = os.path.join(DATA_DIR, f"{session_id}_full.json")
    return csv_path, json_path


def build_session_items(manifest, profile_key, participant_id):
    """Resolves a session profile's item_sequence into full item objects with shuffled options."""
    profile = manifest["session_profiles"][profile_key]
    items_by_id = {item["pilot_id"]: item for item in manifest["items"]}

    resolved_items = []
    for index, pilot_id in enumerate(profile["item_sequence"], start=1):
        item = items_by_id[pilot_id]
        folder = f"{item['pilot_id']}_{item['source_id']}"
        base_url = f"/static/assets/individual_assets/{folder}"

        options = [
            {"option_id": i, "url": f"{base_url}/option_{i}.png"}
            for i in range(1, 9)
        ]

        rng = random.Random(f"{participant_id}_{pilot_id}")
        rng.shuffle(options)

        resolved_items.append({
            "trial_number": index,
            "pilot_id": item["pilot_id"],
            "tier": item["tier"],
            "source_id": item["source_id"],
            "complexity_score": item["complexity_score"],
            "rigged": item["rigged"],
            "correct_option": item["correct_option"],
            "reflection_mode": item["reflection_mode"],
            "time_limit_sec": item.get("time_limit_sec", 120),
            "problem_url": f"{base_url}/problem.png",
            "options": options,
            "option_order": [opt["option_id"] for opt in options],
        })
    return profile, resolved_items


@app.route("/", methods=["GET", "POST"])
def setup():
    manifest = load_json(MANIFEST_PATH)
    profiles = manifest["session_profiles"]

    if request.method == "POST":
        participant_id = sanitize_id(request.form.get("participant_id", "P_TEST"))
        profile_key = request.form.get("profile_key", "V1_A")
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        session_id = f"{participant_id}_{profile_key}_{timestamp}"

        demographics = {
            "age": request.form.get("age", "").strip(),
            "language_bg": request.form.get("language_bg", "").strip(),
            "years_sg": request.form.get("years_sg", "").strip(),
            "year_of_study": request.form.get("year_of_study", "").strip(),
        }

        session["session_id"] = session_id
        session["participant_id"] = participant_id
        session["profile_key"] = profile_key
        session["demographics"] = demographics
        session["moderate_reflection_done"] = False

        # Initialize the full JSON log immediately so session metadata is preserved
        _, json_path = get_session_file_paths(session_id)
        initial_log = {
            "session_id": session_id,
            "participant_id": participant_id,
            "profile_key": profile_key,
            "prompt_version": profiles[profile_key]["prompt_version"],
            "started_at_utc": datetime.now(timezone.utc).isoformat(),
            "completed_at_utc": None,
            "status": "in_progress",
            "demographics": demographics,
            "trials": [],
        }
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(initial_log, f, indent=2)

        return redirect(url_for("welcome"))

    return render_template("setup.html", profiles=profiles)


@app.route("/welcome")
def welcome():
    if "session_id" not in session:
        return redirect(url_for("setup"))

    return render_template(
        "interstitial.html",
        page_title="Welcome — Visual Cognition Study",
        headline="Welcome to the Visual Cognition Study",
        body_text=(
            "This study explores what goes through people's minds during visual tasks. You will be "
            "presented with a series of visual grids. Your objective is to identify the correct "
            "missing piece for each grid."
        ),
        guidelines=[
            "Take your time to consider your choices.",
            "All instructions will appear on the screen. Please follow them carefully.",
            (
                "Participation is entirely voluntary. If you experience significant discomfort or wish "
                "to stop at any time, you may withdraw by notifying the researcher, and your compensation "
                "will be prorated accordingly."
            ),
        ],
        button_text="Continue",
        next_url=url_for("phase_intro", phase_name="warmup"),
    )


@app.route("/phase/<phase_name>")
def phase_intro(phase_name):
    if "session_id" not in session:
        return redirect(url_for("setup"))

    if phase_name == "warmup":
        return render_template(
            "interstitial.html",
            page_title="Warm-Up Phase",
            headline="Warm-Up Phase",
            body_text=(
                "The first few grids are designed to help you familiarize yourself with the interface "
                "and the format of the tasks. You will have 2 minutes per task."
            ),
            guidelines=[],
            button_text="Start Warm-Up",
            next_url=url_for("experiment", idx=0),
        )

    if phase_name == "main":
        manifest = load_json(MANIFEST_PATH)
        _, items = build_session_items(
            manifest, session["profile_key"], session["participant_id"]
        )
        # Jump to the first reflection item (Q03 -> idx=2)
        first_main_idx = next(
            (i for i, it in enumerate(items) if it["tier"] != "Warm-up"), 0
        )
        return render_template(
            "interstitial.html",
            page_title="Main Phase",
            headline="Main Phase",
            body_text=(
                "You have completed the warm-up phase. For the remaining grids, the system will "
                "occasionally ask you to briefly describe what went on in your mind. You do not "
                "need to write a lengthy essay; simply share whatever came to mind. There is no "
                "time limit to preparing your response."
            ),
            guidelines=[],
            button_text="Continue",
            next_url=url_for("experiment", idx=first_main_idx),
        )

    return redirect(url_for("experiment", idx=0))


@app.route("/experiment")
def experiment():
    if "session_id" not in session:
        return redirect(url_for("setup"))

    profile_key = session["profile_key"]
    participant_id = session["participant_id"]

    manifest = load_json(MANIFEST_PATH)
    prompts_cfg = load_json(PROMPTS_PATH)

    profile, items = build_session_items(manifest, profile_key, participant_id)
    prompt_set = prompts_cfg["prompts"][profile["prompt_version"]]
    escalation_cfg = prompts_cfg["escalation"]

    idx = request.args.get("idx", default=0, type=int)
    idx = max(0, min(idx, len(items) - 1))
    current_item = items[idx]

    # Resolve Q07 (conditional_fallback) based on whether Q06 already triggered a reflection
    if current_item["reflection_mode"] == "conditional_fallback":
        current_item["reflection_mode"] = (
            "none" if session.get("moderate_reflection_done", False) else "always"
        )

    # Route Warm-up -> Main Phase Transition -> Main items -> Complete
    if idx >= len(items) - 1:
        next_url = url_for("complete")
    elif current_item["tier"] == "Warm-up" and items[idx + 1]["tier"] != "Warm-up":
        next_url = url_for("phase_intro", phase_name="main")
    else:
        next_url = url_for("experiment", idx=idx + 1)

    return render_template(
        "experiment.html",
        participant_id=participant_id,
        profile_key=profile_key,
        prompt_version=profile["prompt_version"],
        prompt_set=prompt_set,
        escalation_cfg=escalation_cfg,
        item=current_item,
        current_idx=idx,
        total_items=len(items),
        next_url=next_url,
        show_dev_nav=SHOW_DEV_NAV,
    )


@app.route("/api/log_trial", methods=["POST"])
def log_trial():
    if "session_id" not in session:
        return jsonify({"status": "error", "message": "No active session"}), 400

    payload = request.get_json(silent=True)
    if not payload:
        return jsonify({"status": "error", "message": "Invalid JSON payload"}), 400

    session_id = session["session_id"]
    demographics = session.get("demographics", {})
    csv_path, json_path = get_session_file_paths(session_id)

    # Enrich with item metadata from manifest
    manifest = load_json(MANIFEST_PATH)
    item_meta = next(
        (it for it in manifest["items"] if it["pilot_id"] == payload.get("pilot_id")),
        {},
    )

    now_utc = datetime.now(timezone.utc).isoformat()
    hover = payload.get("hover_times_ms") or {}
    refl = payload.get("reflection") or {}

    csv_row = {
        "timestamp_utc": now_utc,
        "session_id": session_id,
        "participant_id": payload.get("participant_id", session["participant_id"]),
        "profile_key": payload.get("profile_key", session["profile_key"]),
        "prompt_version": payload.get("prompt_version", ""),
        "age": demographics.get("age", ""),
        "language_bg": demographics.get("language_bg", ""),
        "years_sg": demographics.get("years_sg", ""),
        "year_of_study": demographics.get("year_of_study", ""),
        "trial_number": payload.get("trial_number", ""),
        "pilot_id": payload.get("pilot_id", ""),
        "tier": item_meta.get("tier", ""),
        "source_id": item_meta.get("source_id", ""),
        "complexity_score": item_meta.get("complexity_score", ""),
        "rigged": payload.get("rigged", False),
        "option_order": json.dumps(payload.get("option_order", [])),
        "selected_option_id": payload.get("selected_option_id"),
        "selected_display_slot": payload.get("selected_display_slot"),
        "is_correct": payload.get("is_correct", False),
        "timed_out": payload.get("timed_out", False),
        "time_on_task_ms": payload.get("time_on_task_ms", 0),
        "hover_opt_1_ms": hover.get("option_1", 0),
        "hover_opt_2_ms": hover.get("option_2", 0),
        "hover_opt_3_ms": hover.get("option_3", 0),
        "hover_opt_4_ms": hover.get("option_4", 0),
        "hover_opt_5_ms": hover.get("option_5", 0),
        "hover_opt_6_ms": hover.get("option_6", 0),
        "hover_opt_7_ms": hover.get("option_7", 0),
        "hover_opt_8_ms": hover.get("option_8", 0),
        "trigger_reflection": bool(payload.get("reflection") is not None),
        "strikes_triggered": refl.get("strikes_triggered", ""),
        "first_response_latency_ms": refl.get("first_response_latency_ms", ""),
        "total_reflection_time_ms": refl.get("total_reflection_time_ms", ""),
        "total_keystroke_count": refl.get("total_keystroke_count", ""),
        "total_backspace_count": refl.get("total_backspace_count", ""),
        "total_word_count": refl.get("total_word_count", ""),
        "raw_transcript": refl.get("raw_transcript", ""),
    }

    # 1. Append flat row to CSV
    file_exists = os.path.exists(csv_path)
    with open(csv_path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        if not file_exists:
            writer.writeheader()
        writer.writerow(csv_row)

    # 2. Append full nested trial (including turn-by-turn transcript) to JSON
    if os.path.exists(json_path):
        full_log = load_json(json_path)
    else:
        full_log = {"session_id": session_id, "trials": []}

    payload["timestamp_utc"] = now_utc
    payload["tier"] = item_meta.get("tier", "")
    payload["source_id"] = item_meta.get("source_id", "")
    payload["complexity_score"] = item_meta.get("complexity_score", "")
    full_log["trials"].append(payload)

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(full_log, f, indent=2)

    # Record if Q06 (conditional_primary) triggered a reflection so Q07 skips reflection
    if (
        payload.get("reflection_mode") == "conditional_primary"
        and payload.get("reflection") is not None
    ):
        session["moderate_reflection_done"] = True

    return jsonify({"status": "ok", "saved_trial": payload.get("pilot_id")})


@app.route("/complete")
def complete():
    early = request.args.get("early", "0") == "1"
    session_id = session.get("session_id")

    if session_id:
        _, json_path = get_session_file_paths(session_id)
        if os.path.exists(json_path):
            full_log = load_json(json_path)
            full_log["status"] = "early_withdrawal" if early else "completed"
            full_log["completed_at_utc"] = datetime.now(timezone.utc).isoformat()
            with open(json_path, "w", encoding="utf-8") as f:
                json.dump(full_log, f, indent=2)

    return render_template("complete.html", early=early)


@app.route("/end")
def end_session():
    return redirect(url_for("complete", early=1))


@app.route("/reset")
def reset_session():
    session.clear()
    return redirect(url_for("setup"))


if __name__ == "__main__":
    app.run(debug=True, host="127.0.0.1", port=5000)