document.addEventListener("DOMContentLoaded", () => {
  const root = document.getElementById("experiment-root");

  // 1. Parse trial configuration from HTML data-* attributes
  const config = {
    participantId: root.dataset.participantId,
    profileKey: root.dataset.profileKey,
    promptVersion: root.dataset.promptVersion,
    pilotId: root.dataset.pilotId,
    trialNumber: parseInt(root.dataset.trialNumber, 10),
    timeLimitSec: parseInt(root.dataset.timeLimit, 10),
    isRigged: JSON.parse(root.dataset.rigged),
    correctOption: JSON.parse(root.dataset.correct),
    reflectionMode: root.dataset.reflectionMode,
    optionOrder: JSON.parse(root.dataset.optionOrder),
    promptSet: JSON.parse(root.dataset.promptSet),
    escalation: JSON.parse(root.dataset.escalation),
  };

  // 2. DOM references
  const timerEl = document.getElementById("timer");
  const optionsGrid = document.getElementById("options-grid");
  const cards = document.querySelectorAll(".option-card");
  const submitBtn = document.getElementById("submit-btn");
  const feedbackSec = document.getElementById("feedback-section");
  const feedbackPrefix = document.getElementById("feedback-prefix");
  const selectedPreviewImg = document.getElementById("selected-preview-img");
  const feedbackVerdict = document.getElementById("feedback-verdict");
  const feedbackStatus = document.getElementById("feedback-status");
  const scrollHint = document.getElementById("scroll-hint");
  const nextQuestionRow = document.getElementById("next-question-row");
  const lightbox = document.getElementById("lightbox");
  const lightboxImg = document.getElementById("lightbox-img");

  // Chat DOM references
  const chatSec = document.getElementById("chat-section");
  const chatThread = document.getElementById("chat-thread");
  const chatInputWrapper = document.getElementById("chat-input-wrapper");
  const chatInput = document.getElementById("chat-input");
  const chatSendBtn = document.getElementById("chat-send-btn");
  const chatNextRow = document.getElementById("chat-next-row");
  const warmupNextBtn = document.getElementById("warmup-next-btn");
  const chatNextBtn = document.getElementById("chat-next-btn");
  const endSessionBtn = document.getElementById("end-session-btn");
  const isLastItem = root.dataset.nextUrl.includes("/complete");
  
  if (endSessionBtn) {
    endSessionBtn.addEventListener("click", (e) => {
        const ok = window.confirm(
            "Are you sure you want to end the session early? Your progress so far will be saved."
        );
        if (!ok) e.preventDefault();
    });
}

async function saveTrialData(targetBtn) {
  try {
    const res = await fetch("/api/log_trial", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(window.currentTrialTelemetry),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    console.log("Saved to server:", data);

    if (targetBtn) {
      targetBtn.textContent = isLastItem ? "Finish Session →" : "Next Question →";
      targetBtn.classList.remove("btn-disabled");
    }
  } catch (err) {
    console.error("Failed to save trial data:", err);
    alert("Warning: Could not save this trial to disk. Please alert the researcher before continuing.");
  }
}

  // 3. Matrix trial state & telemetry
  const trialStartTime = performance.now();
  let remainingSec = config.timeLimitSec;
  let timerInterval = null;
  let isSubmitted = false;

  let selectedOptionId = null;
  let selectedDisplaySlot = null;
  let selectedSrc = "";

  const hoverTimesMs = {};
  for (let i = 1; i <= 8; i++) {
    hoverTimesMs[`option_${i}`] = 0;
  }
  let activeHover = { optionId: null, enterTime: null };

  // 4. Countdown Timer
  function formatTime(totalSeconds) {
    const hrs = Math.floor(totalSeconds / 3600);
    const mins = Math.floor((totalSeconds % 3600) / 60);
    const secs = totalSeconds % 60;
    return [hrs, mins, secs].map((v) => String(v).padStart(2, "0")).join(":");
  }

  function updateTimerDisplay() {
    timerEl.textContent = formatTime(remainingSec);
    timerEl.classList.remove("timer-amber", "timer-red-flash");
    if (remainingSec <= 15) {
      timerEl.classList.add("timer-red-flash");
    } else if (remainingSec <= 30) {
      timerEl.classList.add("timer-amber");
    }
  }

  updateTimerDisplay();
  timerInterval = setInterval(() => {
    remainingSec -= 1;
    updateTimerDisplay();
    if (remainingSec <= 0) {
      clearInterval(timerInterval);
      finalizeTrial(true);
    }
  }, 1000);

  // 5. Option Selection & Hover-Time Tracking
  function flushActiveHover() {
    if (activeHover.optionId !== null && activeHover.enterTime !== null) {
      const elapsed = Math.round(performance.now() - activeHover.enterTime);
      hoverTimesMs[`option_${activeHover.optionId}`] += elapsed;
      activeHover = { optionId: null, enterTime: null };
    }
  }

  cards.forEach((card) => {
    const optionId = parseInt(card.dataset.optionId, 10);
    const displaySlot = parseInt(card.dataset.displaySlot, 10);

    card.addEventListener("mouseenter", () => {
      if (isSubmitted) return;
      activeHover = { optionId, enterTime: performance.now() };
    });

    card.addEventListener("mouseleave", () => {
      if (isSubmitted) return;
      flushActiveHover();
    });

    card.addEventListener("click", () => {
      if (isSubmitted) return;
      cards.forEach((c) => c.classList.remove("selected"));
      card.classList.add("selected");
      selectedOptionId = optionId;
      selectedDisplaySlot = displaySlot;
      selectedSrc = card.querySelector("img").src;
      submitBtn.disabled = false;
    });

    card.addEventListener("dblclick", () => {
      openLightbox(card.querySelector("img").src);
    });
  });

  // 6. Lightbox Enlargement
  function openLightbox(src) {
    lightboxImg.src = src;
    lightbox.classList.remove("hidden");
  }

  document.getElementById("problem-img").addEventListener("click", (e) => {
    openLightbox(e.target.src);
  });
  document.getElementById("expand-matrix-btn").addEventListener("click", () => {
    openLightbox(document.getElementById("problem-img").src);
  });
  document.getElementById("lightbox-close").addEventListener("click", () => {
    lightbox.classList.add("hidden");
  });
  lightbox.addEventListener("click", (e) => {
    if (e.target === lightbox) lightbox.classList.add("hidden");
  });

  // 7. Chatbot Reflection Engine & Keystroke Telemetry
  const IGNORED_KEYS = new Set([
    "Shift", "Control", "Alt", "Meta", "CapsLock", "Tab", "Escape",
    "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight",
  ]);

  const chatState = {
    active: false,
    completed: false,
    currentStrike: 1,
    reflectionStartTime: null,
    turnPromptTime: null,
    turnFirstKeyTime: null,
    turnKeystrokes: 0,
    turnBackspaces: 0,
    turns: [],
  };

  function appendChatBubble(sender, text) {
    const bubble = document.createElement("div");
    bubble.className = `chat-bubble ${sender}`;
    bubble.textContent = text;
    chatThread.appendChild(bubble);
    bubble.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  function countWords(text) {
    const cleaned = text.trim();
    if (!cleaned) return 0;
    return cleaned.split(/\s+/).length;
  }

  function isMinimalOrWithdrawal(text) {
    const normalized = text.trim().toLowerCase().replace(/[.,!?;:]+$/g, "");
    if (!normalized) return true;

    const words = countWords(normalized);
    if (config.escalation.withdrawal_phrases.includes(normalized)) return true;
    if (words < config.escalation.min_words_to_pass) return true;

    // Catch short copycat replies like "same as prev qn" without flagging long reflections
    const maxShortcutWords = config.escalation.shortcut_max_words || 10;
    const shortcuts = config.escalation.shortcut_substrings || [];
    if (words <= maxShortcutWords) {
      if (shortcuts.some((phrase) => normalized.includes(phrase))) return true;
    }

    return false;
  }

  function startReflection() {
    chatState.active = true;
    chatState.currentStrike = 1;
    chatState.reflectionStartTime = performance.now();
    chatState.turnPromptTime = chatState.reflectionStartTime;
    chatState.turnFirstKeyTime = null;
    chatState.turnKeystrokes = 0;
    chatState.turnBackspaces = 0;

    chatSec.classList.remove("hidden");
    appendChatBubble("bot", config.promptSet.strike_1);
    chatInput.focus({ preventScroll: true });
  }

  chatInput.addEventListener("keydown", (e) => {
    if (!chatState.active || chatState.completed) return;

    // Submit on Enter (without Shift)
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleChatSubmit();
      return;
    }

    if (IGNORED_KEYS.has(e.key)) return;

    if (chatState.turnFirstKeyTime === null) {
      chatState.turnFirstKeyTime = performance.now();
    }

    chatState.turnKeystrokes += 1;
    if (e.key === "Backspace" || e.key === "Delete") {
      chatState.turnBackspaces += 1;
    }
  });

  function handleChatSubmit() {
    if (!chatState.active || chatState.completed) return;

    const rawText = chatInput.value.trim();

    // Prevent accidental blank Enter on Strike 1/2 unless user clicks Send with text
    // On Strike 3, allow empty submission so participant is never trapped
    if (!rawText && chatState.currentStrike < 3) {
      chatInput.focus();
      return;
    }

    const now = performance.now();
    const latencyMs =
      chatState.turnFirstKeyTime !== null
        ? Math.round(chatState.turnFirstKeyTime - chatState.turnPromptTime)
        : Math.round(now - chatState.turnPromptTime);

    const activePromptKey = `strike_${chatState.currentStrike}`;

    // Log this turn
    chatState.turns.push({
      strike_level: chatState.currentStrike,
      bot_prompt: config.promptSet[activePromptKey],
      user_text: rawText,
      word_count: countWords(rawText),
      response_latency_ms: latencyMs,
      keystroke_count: chatState.turnKeystrokes,
      backspace_count: chatState.turnBackspaces,
    });

    appendChatBubble("user", rawText || "(No response)");
    chatInput.value = "";

    const withdrew = isMinimalOrWithdrawal(rawText);

    // Decide next escalation step
    if (chatState.currentStrike === 1) {
      if (withdrew || config.escalation.always_ask_followup) {
        advanceToStrike(2);
      } else {
        finishReflection();
      }
    } else if (chatState.currentStrike === 2) {
      if (withdrew) {
        advanceToStrike(3);
      } else {
        finishReflection();
      }
    } else {
      // Strike 3 always accepts the reply and advances
      finishReflection();
    }
  }

  function advanceToStrike(nextStrike) {
    chatState.currentStrike = nextStrike;
    chatState.turnPromptTime = performance.now();
    chatState.turnFirstKeyTime = null;
    chatState.turnKeystrokes = 0;
    chatState.turnBackspaces = 0;

    appendChatBubble("bot", config.promptSet[`strike_${nextStrike}`]);
    chatInput.focus();
  }

  function finishReflection() {
    chatState.completed = true;
    chatInput.disabled = true;
    chatSendBtn.disabled = true;
    chatInputWrapper.classList.add("hidden");

    appendChatBubble("bot", config.escalation.closing_message);
    chatNextRow.classList.remove("hidden");
    chatNextRow.scrollIntoView({ behavior: "smooth", block: "nearest" });

    // Aggregate reflection telemetry
    const totalReflectionTimeMs = Math.round(
      performance.now() - chatState.reflectionStartTime
    );
    const totalKeystrokes = chatState.turns.reduce((s, t) => s + t.keystroke_count, 0);
    const totalBackspaces = chatState.turns.reduce((s, t) => s + t.backspace_count, 0);
    const totalWords = chatState.turns.reduce((s, t) => s + t.word_count, 0);
    const combinedTranscript = chatState.turns
      .map((t) => t.user_text)
      .filter((txt) => txt.length > 0)
      .join(" || ");

    window.currentTrialTelemetry.reflection = {
      prompt_version: config.promptVersion,
      strikes_triggered: chatState.turns.length,
      first_response_latency_ms: chatState.turns[0].response_latency_ms,
      total_reflection_time_ms: totalReflectionTimeMs,
      total_keystroke_count: totalKeystrokes,
      total_backspace_count: totalBackspaces,
      total_word_count: totalWords,
      raw_transcript: combinedTranscript,
      turns: chatState.turns,
    };

    console.log("Stage 3 Complete Trial Telemetry:", window.currentTrialTelemetry);
    saveTrialData(chatNextBtn);
  }

  chatSendBtn.addEventListener("click", handleChatSubmit);

  // 8. Matrix Submission & Timeout Handling
  function finalizeTrial(timedOut) {
    if (isSubmitted) return;
    isSubmitted = true;

    clearInterval(timerInterval);
    timerEl.classList.remove("timer-red-flash");
    flushActiveHover();

    const timeOnTaskMs = Math.round(performance.now() - trialStartTime);
    optionsGrid.classList.add("locked");
    submitBtn.classList.add("hidden");

    const isCorrect =
      !timedOut &&
      !config.isRigged &&
      selectedOptionId !== null &&
      selectedOptionId === config.correctOption;

    if (timedOut && selectedOptionId === null) {
      feedbackPrefix.textContent = "Time is up. No answer was selected.";
      selectedPreviewImg.classList.add("hidden");
      feedbackVerdict.innerHTML =
        'This item was marked <strong class="status-incorrect">incorrect</strong>.';
    } else if (timedOut && selectedOptionId !== null) {
      feedbackPrefix.textContent = "Time is up. Your last selection was:";
      selectedPreviewImg.src = selectedSrc;
      selectedPreviewImg.classList.remove("hidden");
      feedbackStatus.textContent = "incorrect (timed out)";
      feedbackStatus.className = "status-incorrect";
    } else {
      feedbackPrefix.textContent = "Your answer was:";
      selectedPreviewImg.src = selectedSrc;
      selectedPreviewImg.classList.remove("hidden");
      feedbackStatus.textContent = isCorrect ? "correct" : "incorrect";
      feedbackStatus.className = isCorrect ? "status-correct" : "status-incorrect";
    }

    feedbackSec.classList.remove("hidden");

    window.currentTrialTelemetry = {
      participant_id: config.participantId,
      profile_key: config.profileKey,
      prompt_version: config.promptVersion,
      trial_number: config.trialNumber,
      pilot_id: config.pilotId,
      rigged: config.isRigged,
      option_order: config.optionOrder,
      selected_option_id: selectedOptionId,
      selected_display_slot: selectedDisplaySlot,
      is_correct: isCorrect,
      timed_out: timedOut,
      time_on_task_ms: timeOnTaskMs,
      hover_times_ms: hoverTimesMs,
      reflection: null,
      reflection_mode: config.reflectionMode,
    };

    let shouldReflect = false;
    if (config.reflectionMode === "always") {
      shouldReflect = true;
    } else if (config.reflectionMode === "conditional_primary") {
      shouldReflect = !isCorrect; // Q06: reflect only if incorrect or timed out
    }

    if (shouldReflect) {
      scrollHint.classList.remove("hidden");
      startReflection();
    } else {
      nextQuestionRow.classList.remove("hidden");
      saveTrialData(warmupNextBtn);
    }

    feedbackSec.scrollIntoView({ behavior: "smooth" });
  }

  submitBtn.addEventListener("click", () => finalizeTrial(false));
});