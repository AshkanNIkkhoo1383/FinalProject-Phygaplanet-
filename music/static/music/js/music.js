(function () {
  "use strict";

  const audio = document.getElementById("global-audio");
  if (!audio) return;

  const title = document.getElementById("player-title");
  const artist = document.getElementById("player-artist");
  let activeTrack = null;
  let progressTimer = null;
  let startSequence = 0;
  const PROGRESS_INTERVAL_MS = 15000;
  const PROGRESS_STEP_SECONDS = 12;

  function getCookie(name) {
    const prefix = `${name}=`;
    for (const part of document.cookie.split(";")) {
      const cookie = part.trim();
      if (cookie.startsWith(prefix)) {
        return decodeURIComponent(cookie.slice(prefix.length));
      }
    }
    return "";
  }

  function csrfToken() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    return (meta && meta.content) || getCookie("csrftoken");
  }

  function progressPayload(track) {
    return new URLSearchParams({
      interaction_id: String(track.interactionId),
      listened_seconds: String(Math.max(0, Math.floor(audio.currentTime || 0))),
      csrfmiddlewaretoken: csrfToken(),
    });
  }

  async function sendProgress(force) {
    const track = activeTrack;
    if (!track || !track.interactionId || !track.progressUrl) return;

    const seconds = Math.max(0, Math.floor(audio.currentTime || 0));
    if (seconds <= track.lastSentSeconds) return;
    if (!force && seconds - track.lastSentSeconds < PROGRESS_STEP_SECONDS) return;

    // Mark before sending to avoid duplicate overlapping requests.
    track.lastSentSeconds = seconds;
    try {
      const response = await fetch(track.progressUrl, {
        method: "POST",
        credentials: "same-origin",
        keepalive: Boolean(force),
        headers: {
          "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
          "X-CSRFToken": csrfToken(),
          "X-Requested-With": "XMLHttpRequest",
        },
        body: progressPayload(track),
      });
      if (!response.ok) {
        track.lastSentSeconds = Math.max(0, track.lastSentSeconds - PROGRESS_STEP_SECONDS);
      }
    } catch (_error) {
      // Playback should continue even if analytics cannot be saved.
    }
  }

  function sendProgressBeacon() {
    const track = activeTrack;
    if (!track || !track.interactionId || !track.progressUrl) return;
    const seconds = Math.max(0, Math.floor(audio.currentTime || 0));
    if (seconds <= track.lastSentSeconds) return;
    track.lastSentSeconds = seconds;
    if (navigator.sendBeacon) {
      navigator.sendBeacon(track.progressUrl, progressPayload(track));
    }
  }

  function startProgressTimer() {
    stopProgressTimer();
    progressTimer = window.setInterval(() => {
      if (!audio.paused && !audio.ended) sendProgress(false);
    }, PROGRESS_INTERVAL_MS);
  }

  function stopProgressTimer() {
    if (progressTimer !== null) {
      window.clearInterval(progressTimer);
      progressTimer = null;
    }
  }

  async function startTrack(button) {
    const sequence = ++startSequence;
    const audioUrl = button.dataset.audioUrl;
    if (!audioUrl) return;

    const previousTrack = activeTrack;
    if (previousTrack && previousTrack.interactionId) {
      audio.pause();
      await sendProgress(true);
    }

    // A newer click may have started while the previous progress request was pending.
    if (sequence !== startSequence) return;

    button.disabled = true;
    button.setAttribute("aria-busy", "true");
    const track = {
      playUrl: button.dataset.playUrl || "",
      progressUrl: button.dataset.progressUrl || "",
      interactionId: null,
      lastSentSeconds: 0,
    };
    activeTrack = track;

    if (title) title.textContent = button.dataset.title || "در حال پخش";
    if (artist) artist.textContent = button.dataset.artist || "PhygaPlanet";

    try {
      const absoluteAudioUrl = new URL(audioUrl, window.location.href).href;
      audio.pause();
      audio.src = absoluteAudioUrl;
      audio.currentTime = 0;
      await audio.play();

      // Do not let a stale async start overwrite a newer track selection.
      if (sequence !== startSequence || activeTrack !== track) {
        // A newer selection owns the shared audio element now; do not pause it.
        return;
      }

      startProgressTimer();

      // Record the play only after the browser confirms playback has started.
      if (track.playUrl) {
        try {
          const response = await fetch(track.playUrl, {
            method: "POST",
            credentials: "same-origin",
            headers: {
              "X-CSRFToken": csrfToken(),
              "X-Requested-With": "XMLHttpRequest",
            },
          });
          if (response.ok) {
            const data = await response.json();
            if (sequence === startSequence && activeTrack === track && data.ok && data.interaction_id) {
              track.interactionId = Number(data.interaction_id);
            }
          }
        } catch (_error) {
          // Do not stop a song because analytics tracking failed.
        }
      }
    } catch (_error) {
      if (sequence === startSequence && activeTrack === track) {
        if (title) title.textContent = "پخش انجام نشد؛ فایل صوتی یا مجوز آن را بررسی کن.";
        activeTrack = null;
        stopProgressTimer();
      }
    } finally {
      button.disabled = false;
      button.removeAttribute("aria-busy");
    }
  }

  document.addEventListener("click", (event) => {
    const target = event.target instanceof Element ? event.target.closest(".js-play-song") : null;
    if (!target || target.disabled) return;
    startTrack(target);
  });

  audio.addEventListener("pause", () => sendProgress(true));
  audio.addEventListener("ended", () => {
    sendProgress(true);
    stopProgressTimer();
  });
  audio.addEventListener("play", startProgressTimer);
  audio.addEventListener("error", () => {
    if (title) title.textContent = "خطا در بارگذاری فایل صوتی.";
    stopProgressTimer();
  });
  window.addEventListener("pagehide", sendProgressBeacon);
})();
