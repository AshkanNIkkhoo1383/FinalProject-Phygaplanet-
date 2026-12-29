(() => {
  "use strict";

  const shell = document.querySelector(".page-shell[data-message-url][data-clear-url]");
  if (!shell) return;

  const messageUrl = shell.dataset.messageUrl;
  const clearUrl = shell.dataset.clearUrl;
  const form = document.querySelector("[data-chat-form]");
  const input = document.querySelector("[data-message-input]");
  const sendButton = document.querySelector("[data-send-button]");
  const messageList = document.querySelector("[data-message-list]");
  const typing = document.querySelector("[data-typing]");
  const productsList = document.querySelector("[data-recommend-list]");
  const emptyProducts = document.querySelector("[data-recommend-empty]");
  const clearButton = document.querySelector("[data-clear-chat]");
  const statusRegion = document.querySelector("[data-chat-status]");
  const csrfInput = form?.querySelector('input[name="csrfmiddlewaretoken"]');
  const csrfToken = csrfInput?.value || "";

  if (!form || !input || !sendButton || !messageList || !typing || !productsList || !emptyProducts || !clearButton) {
    console.error("Mike chat UI is missing one or more required elements.");
    return;
  }

  const MAX_MESSAGE_LENGTH = 2000;
  const MAX_PRODUCTS = 3;
  // Scope classification and answer generation may each consume the 300-second server timeout.
  const REQUEST_TIMEOUT_MS = 610000;
  let isSending = false;
  let isClearing = false;
  let activeController = null;

  function setStatus(message, kind = "info") {
    if (!statusRegion) return;
    statusRegion.textContent = message || "";
    statusRegion.dataset.kind = kind;
    statusRegion.hidden = !message;
  }

  function scrollToBottom() {
    messageList.scrollTop = messageList.scrollHeight;
  }

  function appendMessage(role, text) {
    const safeRole = role === "user" ? "user" : "assistant";
    const safeText = String(text || "").slice(0, 4000);
    if (!safeText) return;

    const row = document.createElement("div");
    row.className = `message-row ${safeRole === "user" ? "user-row" : "assistant-row"}`;

    if (safeRole !== "user") {
      const avatar = document.createElement("div");
      avatar.className = "bubble-avatar";
      avatar.textContent = "M";
      avatar.setAttribute("aria-hidden", "true");
      row.appendChild(avatar);
    }

    const content = document.createElement("div");
    content.className = "message-content";

    const meta = document.createElement("div");
    meta.className = "message-meta";
    meta.textContent = safeRole === "user" ? "تو" : "مایک";

    const bubble = document.createElement("div");
    bubble.className = "message-bubble";
    // Never use innerHTML for model-generated or user-supplied text.
    bubble.textContent = safeText;

    content.append(meta, bubble);
    row.appendChild(content);
    messageList.appendChild(row);
    scrollToBottom();
  }

  function clearRecommendations() {
    productsList.replaceChildren();
    emptyProducts.hidden = false;
  }

  function safeSameOriginUrl(value) {
    if (typeof value !== "string" || !value.trim()) return null;
    try {
      const url = new URL(value, window.location.origin);
      if (!/^https?:$/.test(url.protocol) || url.origin !== window.location.origin) return null;
      return url.href;
    } catch (_error) {
      return null;
    }
  }

  function renderProducts(products) {
    productsList.replaceChildren();
    const entries = Array.isArray(products) ? products.slice(0, MAX_PRODUCTS) : [];
    if (!entries.length) {
      emptyProducts.hidden = false;
      return;
    }

    emptyProducts.hidden = true;
    entries.forEach((product) => {
      if (!product || typeof product !== "object") return;

      const card = document.createElement("article");
      card.className = "product-card";

      const imageUrl = safeSameOriginUrl(product.image_url);
      if (imageUrl) {
        const image = document.createElement("img");
        image.className = "product-thumb";
        image.src = imageUrl;
        image.alt = String(product.name || "تصویر محصول").slice(0, 180);
        image.loading = "lazy";
        image.decoding = "async";
        image.onerror = () => {
          const placeholder = document.createElement("div");
          placeholder.className = "product-thumb placeholder";
          placeholder.textContent = "✦";
          image.replaceWith(placeholder);
        };
        card.appendChild(image);
      } else {
        const placeholder = document.createElement("div");
        placeholder.className = "product-thumb placeholder";
        placeholder.textContent = "✦";
        placeholder.setAttribute("aria-hidden", "true");
        card.appendChild(placeholder);
      }

      const info = document.createElement("div");
      info.className = "product-info";

      const category = document.createElement("div");
      category.className = "product-category";
      category.textContent = String(product.category || product.type || "یادگاری موسیقی").slice(0, 80);

      const title = document.createElement("h3");
      title.textContent = String(product.name || "محصول فروشگاه").slice(0, 200);

      const summary = document.createElement("p");
      summary.className = "product-summary";
      summary.textContent = String(product.summary || "").slice(0, 280);

      const bottom = document.createElement("div");
      bottom.className = "product-bottom";

      const price = document.createElement("span");
      price.className = "product-price";
      price.textContent = String(product.price || "قیمت ثبت نشده").slice(0, 80);

      const inStock = product.in_stock === true;
      const stock = document.createElement("span");
      stock.className = `stock-badge${inStock ? "" : " out"}`;
      stock.textContent = String(product.stock_label || (inStock ? "موجود" : "ناموجود")).slice(0, 40);
      stock.setAttribute("aria-label", `وضعیت موجودی: ${stock.textContent}`);
      bottom.append(price, stock);

      const link = document.createElement("a");
      link.className = "product-open";
      link.href = safeSameOriginUrl(product.url) || "/shop/products/";
      link.textContent = "مشاهده محصول ←";

      info.append(category, title);
      if (summary.textContent) info.appendChild(summary);
      info.append(bottom, link);
      card.appendChild(info);
      productsList.appendChild(card);
    });

    if (!productsList.children.length) emptyProducts.hidden = false;
  }

  function setBusy(busy) {
    isSending = busy;
    sendButton.disabled = busy || isClearing;
    input.disabled = busy || isClearing;
    clearButton.disabled = busy || isClearing;
    form.setAttribute("aria-busy", busy ? "true" : "false");
    messageList.setAttribute("aria-busy", busy ? "true" : "false");
    document.querySelectorAll("[data-prompt]").forEach((button) => {
      button.disabled = busy || isClearing;
    });
    typing.hidden = !busy;
  }

  async function readJsonResponse(response) {
    try {
      return await response.json();
    } catch (_error) {
      throw new Error("پاسخ سرور JSON معتبر نبود.");
    }
  }

  async function sendMessage(rawText) {
    const message = String(rawText || "").trim();
    if (!message || isSending || isClearing) return;
    if (message.length > MAX_MESSAGE_LENGTH) {
      setStatus("پیام بیش از حد طولانی است.", "error");
      return;
    }
    if (!csrfToken) {
      setStatus("توکن امنیتی فرم پیدا نشد. صفحه را تازه‌سازی کن.", "error");
      return;
    }

    setStatus("");
    appendMessage("user", message);
    input.value = "";
    input.style.height = "auto";
    clearRecommendations();
    setBusy(true);

    activeController = new AbortController();
    const timeoutId = window.setTimeout(() => activeController?.abort(), REQUEST_TIMEOUT_MS);

    try {
      const response = await fetch(messageUrl, {
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken,
          "X-Requested-With": "XMLHttpRequest",
        },
        body: JSON.stringify({ message }),
        signal: activeController.signal,
      });

      const data = await readJsonResponse(response);
      const answer = typeof data.answer === "string" && data.answer.trim()
        ? data.answer
        : "پاسخ قابل‌نمایشی دریافت نشد.";
      appendMessage("assistant", answer);

      if (!response.ok || data.status === "temporarily_unavailable") {
        clearRecommendations();
        setStatus("در پردازش درخواست مشکلی پیش آمد؛ پیام سرور را بررسی کن.", "error");
      } else if (data.status === "human_handoff") {
        clearRecommendations();
        setStatus("درخواستت برای بررسی به پشتیبانی انسانی ارجاع شد.", "info");
      } else if (data.status === "no_results") {
        clearRecommendations();
        setStatus("محصول یا راهنمای مرتبطی در فروشگاه پیدا نشد.", "info");
      } else {
        setStatus("");
        renderProducts(data.products || []);
      }
    } catch (error) {
      clearRecommendations();
      if (error?.name === "AbortError") {
        appendMessage("assistant", "پاسخ‌گویی بیش از حد طول کشید. لطفاً دوباره تلاش کن.");
        setStatus("زمان انتظار درخواست تمام شد.", "error");
      } else {
        appendMessage("assistant", "ارتباط با مایک برقرار نشد. اتصال سرور را بررسی کن و دوباره امتحان کن.");
        setStatus("خطای ارتباط با سرور.", "error");
      }
    } finally {
      window.clearTimeout(timeoutId);
      activeController = null;
      setBusy(false);
      input.focus();
    }
  }

  async function clearChat() {
    if (isSending || isClearing) return;
    if (!csrfToken) {
      setStatus("توکن امنیتی فرم پیدا نشد. صفحه را تازه‌سازی کن.", "error");
      return;
    }

    isClearing = true;
    clearButton.disabled = true;
    sendButton.disabled = true;
    input.disabled = true;
    document.querySelectorAll("[data-prompt]").forEach((button) => {
      button.disabled = true;
    });
    setStatus("در حال پاک کردن گفت‌وگو...", "info");

    try {
      const response = await fetch(clearUrl, {
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
        headers: {
          "X-CSRFToken": csrfToken,
          "X-Requested-With": "XMLHttpRequest",
        },
      });
      const data = await readJsonResponse(response);
      if (!response.ok || data.status !== "cleared") {
        throw new Error("Clear request failed");
      }

      messageList.replaceChildren();
      clearRecommendations();
      appendMessage("assistant", "سلام دوباره! من مایکم. این بار دنبال چه چیزی بگردیم؟ 🛍️");
      setStatus("گفت‌وگو پاک شد.", "success");
    } catch (_error) {
      setStatus("پاک کردن گفت‌وگو انجام نشد. لطفاً دوباره تلاش کن.", "error");
    } finally {
      isClearing = false;
      sendButton.disabled = false;
      input.disabled = false;
      clearButton.disabled = false;
      document.querySelectorAll("[data-prompt]").forEach((button) => {
        button.disabled = false;
      });
      input.focus();
    }
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    sendMessage(input.value);
  });

  input.addEventListener("input", () => {
    input.style.height = "auto";
    input.style.height = `${Math.min(input.scrollHeight, 110)}px`;
  });

  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      form.requestSubmit();
    }
  });

  document.querySelectorAll("[data-prompt]").forEach((button) => {
    button.addEventListener("click", () => sendMessage(button.dataset.prompt));
  });

  clearButton.addEventListener("click", clearChat);
  scrollToBottom();
})();
