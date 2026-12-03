(() => {
  "use strict";

  const shell = document.querySelector(".page-shell[data-message-url]");
  if (!shell) return;

  const messageUrl = shell.dataset.messageUrl;
  const clearUrl = shell.dataset.clearUrl;
  const form = document.querySelector("[data-chat-form]");
  const input = document.querySelector("[data-message-input]");
  const sendButton = document.querySelector("[data-send-button]");
  const list = document.querySelector("[data-message-list]");
  const typing = document.querySelector("[data-typing]");
  const productsList = document.querySelector("[data-recommend-list]");
  const emptyProducts = document.querySelector("[data-recommend-empty]");
  const clearButton = document.querySelector("[data-clear-chat]");
  const csrfInput = form.querySelector('input[name="csrfmiddlewaretoken"]');
  const csrfToken = csrfInput ? csrfInput.value : "";

  function scrollToBottom() {
    list.scrollTop = list.scrollHeight;
  }

  function appendMessage(role, text) {
    const row = document.createElement("div");
    row.className = `message-row ${role === "user" ? "user-row" : "assistant-row"}`;

    if (role !== "user") {
      const avatar = document.createElement("div");
      avatar.className = "bubble-avatar";
      avatar.textContent = "M";
      row.appendChild(avatar);
    }

    const content = document.createElement("div");
    content.className = "message-content";
    const meta = document.createElement("div");
    meta.className = "message-meta";
    meta.textContent = role === "user" ? "تو" : "مایک";
    const bubble = document.createElement("div");
    bubble.className = "message-bubble";
    bubble.textContent = text;
    content.append(meta, bubble);
    row.appendChild(content);
    list.appendChild(row);
    scrollToBottom();
  }

  function clearRecommendations() {
    productsList.replaceChildren();
    emptyProducts.hidden = false;
  }

  function renderProducts(products) {
    productsList.replaceChildren();
    const entries = Array.isArray(products) ? products : [];
    if (!entries.length) {
      emptyProducts.hidden = false;
      return;
    }
    emptyProducts.hidden = true;

    entries.forEach((product) => {
      const card = document.createElement("article");
      card.className = "product-card";

      if (product.image_url) {
        const image = document.createElement("img");
        image.className = "product-thumb";
        image.src = product.image_url;
        image.alt = product.name || "تصویر محصول";
        image.loading = "lazy";
        image.onerror = () => image.remove();
        card.appendChild(image);
      } else {
        const placeholder = document.createElement("div");
        placeholder.className = "product-thumb placeholder";
        placeholder.textContent = "✦";
        card.appendChild(placeholder);
      }

      const info = document.createElement("div");
      info.className = "product-info";
      const category = document.createElement("div");
      category.className = "product-category";
      category.textContent = product.category || product.type || "یادگاری موسیقی";
      const title = document.createElement("h3");
      title.textContent = product.name || "محصول فروشگاه";
      const summary = document.createElement("div");
      summary.className = "product-summary";
      summary.textContent = product.summary || "";
      const bottom = document.createElement("div");
      bottom.className = "product-bottom";
      const price = document.createElement("span");
      price.className = "product-price";
      price.textContent = product.price || "قیمت ثبت نشده";
      const stock = document.createElement("span");
      stock.className = `stock-badge ${product.in_stock ? "" : "out"}`;
      stock.textContent = product.stock_label || (product.in_stock ? "موجود" : "ناموجود");
      bottom.append(price, stock);
      const link = document.createElement("a");
      link.className = "product-open";
      link.href = product.url || "/shop/products/";
      link.textContent = "مشاهده محصول ←";
      info.append(category, title, summary, bottom, link);
      card.appendChild(info);
      productsList.appendChild(card);
    });
  }

  async function sendMessage(text) {
    const message = (text || "").trim();
    if (!message || sendButton.disabled) return;

    appendMessage("user", message);
    input.value = "";
    input.style.height = "auto";
    sendButton.disabled = true;
    typing.hidden = false;
    scrollToBottom();

    try {
      const response = await fetch(messageUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken,
          "X-Requested-With": "XMLHttpRequest"
        },
        body: JSON.stringify({ message })
      });
      const data = await response.json();
      if (!response.ok && !data.answer) {
        throw new Error("Request failed");
      }
      appendMessage("assistant", data.answer || "پاسخی دریافت نشد.");
      if (data.status === "human_handoff") {
        clearRecommendations();
      } else {
        renderProducts(data.products || []);
      }
    } catch (_error) {
      appendMessage("assistant", "ارتباط با مایک برقرار نشد. اتصال سرور را بررسی کن و دوباره امتحان کن.");
    } finally {
      typing.hidden = true;
      sendButton.disabled = false;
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
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      form.requestSubmit();
    }
  });

  document.querySelectorAll("[data-prompt]").forEach((button) => {
    button.addEventListener("click", () => sendMessage(button.dataset.prompt));
  });

  clearButton.addEventListener("click", async () => {
    try {
      await fetch(clearUrl, {
        method: "POST",
        headers: { "X-CSRFToken": csrfToken, "X-Requested-With": "XMLHttpRequest" }
      });
      list.replaceChildren();
      clearRecommendations();
      appendMessage("assistant", "سلام دوباره! من مایکم. این بار دنبال چه چیزی بگردیم؟ 🛍️");
    } catch (_error) {
      appendMessage("assistant", "پاک کردن گفت‌وگو انجام نشد. لطفاً دوباره تلاش کن.");
    }
  });

  scrollToBottom();
})();
