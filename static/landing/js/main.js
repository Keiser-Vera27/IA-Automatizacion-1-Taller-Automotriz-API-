import { GEOR_EXAMPLES } from "./geor-data.js";

// 1. Navegación móvil
function initMobileNav() {
  const toggle = document.getElementById("navToggle");
  const nav = document.getElementById("mainNav");
  if (!toggle || !nav) return;

  toggle.addEventListener("click", () => {
    const isOpen = nav.classList.toggle("open");
    toggle.setAttribute("aria-expanded", String(isOpen));
  });

  nav.querySelectorAll("a").forEach((link) => {
    link.addEventListener("click", () => {
      nav.classList.remove("open");
      toggle.setAttribute("aria-expanded", "false");
    });
  });
}

// 2. Simulador interactivo de Geor IA
function initGeorShowcase() {
  const tabs = document.querySelectorAll(".prompt-tab");
  const tagEl = document.getElementById("consoleTag");
  const questionEl = document.getElementById("consoleQuestion");
  const answerEl = document.getElementById("consoleAnswer");

  if (!tabs.length || !tagEl || !questionEl || !answerEl) return;

  tabs.forEach((tab) => {
    tab.addEventListener("click", () => {
      const key = tab.dataset.prompt;
      const data = GEOR_EXAMPLES[key];
      if (!data) return;

      tabs.forEach((item) => item.classList.remove("active"));
      tab.classList.add("active");

      tagEl.textContent = data.tag;
      questionEl.textContent = data.question;

      const listItems = data.items
        .map((item) => `<li><strong>${item.label}:</strong> ${item.value}</li>`)
        .join("");

      answerEl.innerHTML = `
        <p class="console-summary">${data.summary}</p>
        <ul class="console-list">${listItems}</ul>
      `;
    });
  });
}

// 3. Acordeón de Preguntas Frecuentes
function initFaqAccordion() {
  const items = document.querySelectorAll(".faq-item");
  items.forEach((item) => {
    const btn = item.querySelector(".faq-question");
    const panel = item.querySelector(".faq-answer");
    if (!btn || !panel) return;

    btn.addEventListener("click", () => {
      const willOpen = !item.classList.contains("open");

      items.forEach((other) => {
        other.classList.remove("open");
        const otherBtn = other.querySelector(".faq-question");
        const otherPanel = other.querySelector(".faq-answer");
        if (otherBtn) otherBtn.setAttribute("aria-expanded", "false");
        if (otherPanel) otherPanel.hidden = true;
      });

      if (willOpen) {
        item.classList.add("open");
        btn.setAttribute("aria-expanded", "true");
        panel.hidden = false;
      }
    });
  });
}

document.addEventListener("DOMContentLoaded", () => {
  initMobileNav();
  initGeorShowcase();
  initFaqAccordion();
});
