(() => {
  const app = document.getElementById("dj-austin-app");
  if (!app) return;

  const form = document.getElementById("chat-form");
  const input = document.getElementById("chat-input");
  const sendButton = document.getElementById("send-button");
  const conversation = document.getElementById("conversation");
  const endpoint = app.dataset.chatEndpoint;
  let conversationId = app.dataset.conversationId || "";
  let busy = false;

  const csrfInput = form.querySelector('input[name="csrfmiddlewaretoken"]');
  const csrfToken = csrfInput ? csrfInput.value : "";

  function scrollToBottom() {
    conversation.scrollTop = conversation.scrollHeight;
  }

  function addMessage(role, text) {
    const wrapper = document.createElement("div");
    wrapper.className = `message ${role === "user" ? "user-message" : "assistant-message"}`;
    if (role !== "user") {
      const avatar = document.createElement("div");
      avatar.className = "message-avatar";
      avatar.textContent = "♫";
      wrapper.appendChild(avatar);
    }

    const bubble = document.createElement("div");
    bubble.className = "message-bubble";

    const author = document.createElement("span");
    author.className = "message-author";
    author.textContent = role === "user" ? "تو" : "DJ Austin";

    const paragraph = document.createElement("p");
    paragraph.dir = "auto";
    paragraph.textContent = text;

    bubble.append(author, paragraph);
    wrapper.appendChild(bubble);
    conversation.appendChild(wrapper);
    scrollToBottom();
  }

  function addSongCards(songs) {
    if (!Array.isArray(songs) || !songs.length) return;

    const section = document.createElement("section");
    section.className = "song-results";

    const heading = document.createElement("h3");
    heading.textContent = "چند پیشنهاد برای تو";
    section.appendChild(heading);

    const grid = document.createElement("div");
    grid.className = "song-card-grid";

    songs.forEach((song) => {
      const card = document.createElement("article");
      card.className = "song-card";

      if (song.cover_url) {
        const image = document.createElement("img");
        image.src = song.cover_url;
        image.alt = `کاور ${song.title || "آهنگ"}`;
        image.loading = "lazy";
        card.appendChild(image);
      } else {
        const placeholder = document.createElement("div");
        placeholder.className = "song-cover-placeholder";
        placeholder.textContent = "♫";
        card.appendChild(placeholder);
      }

      const body = document.createElement("div");
      body.className = "song-card-body";

      const title = document.createElement("strong");
      title.textContent = song.title || "آهنگ";

      const artist = document.createElement("small");
      artist.textContent = Array.isArray(song.artists) ? song.artists.join("، ") : "";
      body.append(title, artist);

      if (song.status === "draft") {
        const preview = document.createElement("span");
        preview.className = "music-draft-pill";
        preview.textContent = "پیش‌نمایش آزمایشی · منتشرنشده";
        body.appendChild(preview);
      }

      if (Number.isFinite(song.match_score)) {
        const match = document.createElement("span");
        match.className = "match-score";
        match.textContent = `${song.match_score}% تناسب با ترجیحات`;
        body.appendChild(match);
      }

      if (Array.isArray(song.reasons) && song.reasons.length) {
        const reason = document.createElement("small");
        reason.className = "match-reason";
        reason.textContent = song.reasons.slice(0, 2).join(" · ");
        body.appendChild(reason);
      }

      const link = document.createElement("a");
      link.href = song.detail_url || "#";
      link.textContent = "مشاهده آهنگ ←";
      link.className = "song-detail-link";
      body.appendChild(link);

      card.appendChild(body);
      grid.appendChild(card);
    });

    section.appendChild(grid);
    conversation.appendChild(section);
    scrollToBottom();
  }

  function fitInput() {
    input.style.height = "auto";
    const maxHeight = 140;
    input.style.height = `${Math.min(input.scrollHeight, maxHeight)}px`;
    input.style.overflowY = input.scrollHeight > maxHeight ? "auto" : "hidden";
  }

  function setBusy(value) {
    busy = value;
    sendButton.disabled = value;
    sendButton.classList.toggle("is-loading", value);
    input.disabled = value;
  }

  async function sendMessage(message) {
    const cleaned = (message || "").trim();
    if (!cleaned || busy) return;

    addMessage("user", cleaned);
    input.value = "";
    fitInput();
    setBusy(true);

    const waiting = document.createElement("div");
    waiting.className = "typing-indicator";
    waiting.textContent = "DJ Austin داره فکر می‌کنه...";
    conversation.appendChild(waiting);
    scrollToBottom();

    try {
      const response = await fetch(endpoint, {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken,
          "X-Requested-With": "XMLHttpRequest"
        },
        body: JSON.stringify({ message: cleaned, conversation_id: conversationId })
      });

      const data = await response.json().catch(() => ({}));
      waiting.remove();

      if (data.conversation_id) conversationId = data.conversation_id;
      if (data.answer) addMessage("assistant", data.answer);
      if (Array.isArray(data.songs)) addSongCards(data.songs);

      if (!response.ok && !data.answer) {
        addMessage("assistant", data.error || "در ارتباط مشکلی رخ داد. دوباره تلاش کن.");
      }
    } catch (error) {
      waiting.remove();
      addMessage("assistant", "ارتباط با سرور برقرار نشد. اتصال و اجرای Django را بررسی کن.");
    } finally {
      setBusy(false);
      input.focus();
    }
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    sendMessage(input.value);
  });

  app.querySelectorAll(".suggestion-chip").forEach((button) => {
    button.addEventListener("click", () => sendMessage(button.textContent));
  });

  input.addEventListener("input", fitInput);
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      form.requestSubmit();
    }
  });

  fitInput();
  window.requestAnimationFrame(scrollToBottom);
})();
