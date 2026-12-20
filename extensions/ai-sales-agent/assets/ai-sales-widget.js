(function () {
  const root = document.getElementById("erp-ai-sales-root");
  if (!root) return;

  const baseUrl = (root.dataset.apiUrl || "").trim().replace(/\/+$/, "");
  const toggleBtn = document.getElementById("erp-ai-sales-toggle");
  const closeBtn = document.getElementById("erp-ai-sales-close");
  const drawer = document.getElementById("erp-ai-sales-drawer");
  const messagesEl = document.getElementById("erp-ai-sales-messages");
  const form = document.getElementById("erp-ai-sales-form");
  const input = document.getElementById("erp-ai-sales-input");

  function appendMessage(text, isUser) {
    const div = document.createElement("div");
    div.className = "erp-ai-msg " + (isUser ? "erp-ai-msg-user" : "erp-ai-msg-bot");
    div.textContent = text;
    messagesEl.appendChild(div);
    messagesEl.scrollTop = messagesEl.scrollHeight;
    return div;
  }

  function renderProducts(products) {
    if (!Array.isArray(products) || products.length === 0) return;
    const wrap = document.createElement("div");
    wrap.className = "erp-ai-products";

    products.forEach((p) => {
      const card = document.createElement("div");
      card.className = "erp-ai-card";

      if (p.image) {
        const img = document.createElement("img");
        img.src = p.image;
        img.alt = p.name || "Product";
        card.appendChild(img);
      }

      const body = document.createElement("div");
      body.className = "erp-ai-card-body";

      const title = document.createElement("div");
      title.className = "erp-ai-card-title";
      title.textContent = p.name || "";
      body.appendChild(title);

      const cat = document.createElement("div");
      cat.className = "erp-ai-card-cat";
      cat.textContent = p.category || "General";
      body.appendChild(cat);

      const priceRow = document.createElement("div");
      priceRow.className = "erp-ai-card-price";

      if (p.sale_price != null) {
        const sale = document.createElement("span");
        sale.className = "erp-ai-sale";
        sale.textContent = "$" + Number(p.sale_price).toFixed(2);
        priceRow.appendChild(sale);
      }

      if (p.discount_percentage > 0 && p.retail_price != null) {
        const retail = document.createElement("span");
        retail.className = "erp-ai-retail";
        retail.textContent = "$" + Number(p.retail_price).toFixed(2);
        priceRow.appendChild(retail);

        const disc = document.createElement("span");
        disc.className = "erp-ai-discount";
        disc.textContent = "-" + p.discount_percentage + "%";
        priceRow.appendChild(disc);
      }

      body.appendChild(priceRow);

      const avail = document.createElement("div");
      avail.className = "erp-ai-avail";
      avail.textContent = p.available ? "In Stock" : "Out of Stock";
      body.appendChild(avail);

      card.appendChild(body);
      wrap.appendChild(card);
    });

    messagesEl.appendChild(wrap);
    messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  toggleBtn.addEventListener("click", () => {
    drawer.hidden = !drawer.hidden;
    if (!drawer.hidden) input.focus();
  });

  closeBtn.addEventListener("click", () => {
    drawer.hidden = true;
  });

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const text = input.value.trim();
    if (!text) return;

    appendMessage(text, true);
    input.value = "";
    const loadingEl = appendMessage("Thinking...", false);

    try {
      const resp = await fetch(baseUrl + "/api/storefront/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: text }),
      });
      const data = await resp.json();
      if (!resp.ok) {
        loadingEl.textContent = data.detail || "Sorry, something went wrong.";
        return;
      }
      loadingEl.textContent = data.reply || "Here is what I found:";
      renderProducts(data.products);
    } catch {
      loadingEl.textContent = "Unable to reach the AI assistant right now.";
    }
  });
})();

