const tg = window.Telegram?.WebApp;
const state = {
  categories: [],
  activeCategoryId: null,
  selected: {},
};

if (tg) {
  tg.ready();
  tg.expand();
}

const categoriesEl = document.querySelector("#categories");
const contentEl = document.querySelector("#content");
const refreshEl = document.querySelector("#refresh");
const toastEl = document.querySelector("#toast");

function showToast(text) {
  toastEl.textContent = text;
  toastEl.hidden = false;
  setTimeout(() => {
    toastEl.hidden = true;
  }, 2600);
}

function money(value) {
  return `${value} сом`;
}

function firstImage(product) {
  return product.images?.[0] ? `/api/photo/${encodeURIComponent(product.images[0])}` : "";
}

async function loadCatalog() {
  contentEl.innerHTML = '<div class="state">Загружаем товары...</div>';
  const response = await fetch("/api/catalog");
  if (!response.ok) {
    contentEl.innerHTML = '<div class="state">Не удалось загрузить каталог.</div>';
    return;
  }
  const data = await response.json();
  state.categories = data.categories || [];
  state.activeCategoryId = state.activeCategoryId || state.categories[0]?.id || null;
  renderCategories();
  renderProducts();
}

function renderCategories() {
  categoriesEl.innerHTML = "";
  for (const category of state.categories) {
    const button = document.createElement("button");
    button.className = `category-tab${category.id === state.activeCategoryId ? " active" : ""}`;
    button.type = "button";
    button.textContent = category.name;
    button.addEventListener("click", () => {
      state.activeCategoryId = category.id;
      renderCategories();
      renderProducts();
    });
    categoriesEl.append(button);
  }
}

function renderProducts() {
  const category = state.categories.find((item) => item.id === state.activeCategoryId);
  if (!category) {
    contentEl.innerHTML = '<div class="state">Каталог пока пуст.</div>';
    return;
  }
  if (!category.products.length) {
    contentEl.innerHTML = '<div class="state">В этой категории товары закончились.</div>';
    return;
  }

  contentEl.innerHTML = "";
  for (const product of category.products) {
    const card = document.createElement("article");
    card.className = "product";

    const image = firstImage(product);
    const price = product.old_price
      ? `<span class="sale-label">Скидка</span><span class="old-price">${money(product.old_price)}</span>${money(product.price)}`
      : money(product.price);

    card.innerHTML = `
      ${image ? `<img class="product-image" src="${image}" alt="">` : '<div class="product-image"></div>'}
      <div class="product-body">
        <h2 class="product-title"></h2>
        ${product.description ? '<p class="description"></p>' : ""}
        <p class="price">${price}</p>
        <div class="sizes"></div>
        <button class="order-button" type="button" disabled>Отправить заказ</button>
      </div>
    `;

    card.querySelector(".product-title").textContent = product.title;
    const descriptionEl = card.querySelector(".description");
    if (descriptionEl) {
      descriptionEl.textContent = product.description;
    }

    const sizesEl = card.querySelector(".sizes");
    const orderButton = card.querySelector(".order-button");
    for (const size of product.sizes) {
      const sizeButton = document.createElement("button");
      sizeButton.className = "size";
      sizeButton.type = "button";
      sizeButton.textContent = size.name;
      sizeButton.addEventListener("click", () => {
        state.selected[product.id] = size.name;
        sizesEl.querySelectorAll(".size").forEach((node) => node.classList.remove("selected"));
        sizeButton.classList.add("selected");
        orderButton.disabled = false;
      });
      sizesEl.append(sizeButton);
    }

    orderButton.addEventListener("click", () => submitOrder(product, state.selected[product.id]));
    contentEl.append(card);
  }
}

async function submitOrder(product, size) {
  if (!size) {
    showToast("Выберите размер");
    return;
  }
  if (!tg?.initData) {
    showToast("Откройте каталог внутри Telegram");
    return;
  }

  const response = await fetch("/api/order", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({
      initData: tg.initData,
      product_id: product.id,
      size,
    }),
  });

  if (!response.ok) {
    showToast("Не удалось отправить заказ");
    return;
  }

  showToast("Заказ отправлен менеджеру");
  tg.HapticFeedback?.notificationOccurred("success");
}

refreshEl.addEventListener("click", loadCatalog);
loadCatalog();
