/* BhavSetu Landing Page — Scroll-driven story & reveal animations (zero dependencies) */
"use strict";

(() => {
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // 1. Top scroll progress bar
  const progressBar = document.getElementById("scroll-progress");
  function updateProgress() {
    if (!progressBar) return;
    const scrollTop = window.scrollY || document.documentElement.scrollTop;
    const maxScroll = document.documentElement.scrollHeight - window.innerHeight;
    const pct = maxScroll > 0 ? Math.min(100, Math.max(0, (scrollTop / maxScroll) * 100)) : 0;
    progressBar.style.width = `${pct.toFixed(1)}%`;
  }
  window.addEventListener("scroll", updateProgress, { passive: true });
  updateProgress();

  // 2. Scroll-triggered reveals
  const revealNodes = document.querySelectorAll("[data-reveal]");
  if (reducedMotion || !("IntersectionObserver" in window)) {
    revealNodes.forEach((el) => el.classList.add("is-visible"));
  } else {
    const revealObs = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (!entry.isIntersecting) continue;
          const delay = Number(entry.target.dataset.delay || 0);
          setTimeout(() => entry.target.classList.add("is-visible"), delay);
          revealObs.unobserve(entry.target);
        }
      },
      { threshold: 0.14, rootMargin: "0px 0px -40px 0px" }
    );
    revealNodes.forEach((el) => revealObs.observe(el));
  }

  // 3. Scroll-driven 4-act story stage
  const steps = Array.from(document.querySelectorAll(".story-step"));
  const scenes = Array.from(document.querySelectorAll(".stage-scene"));

  function activateStep(idx) {
    steps.forEach((s, i) => s.classList.toggle("is-active", i === idx));
    scenes.forEach((sc, i) => sc.classList.toggle("is-active", i === idx));
  }

  steps.forEach((step, idx) => {
    step.addEventListener("click", () => activateStep(idx));
    step.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        activateStep(idx);
      }
    });
  });

  if ("IntersectionObserver" in window && steps.length) {
    const stepObs = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            const idx = Number(entry.target.dataset.step || 0);
            activateStep(idx);
          }
        }
      },
      { rootMargin: "-35% 0px -45% 0px", threshold: 0.05 }
    );
    steps.forEach((step) => stepObs.observe(step));
  }

  // 4. Animated metric counters on scroll
  const counters = document.querySelectorAll("[data-count]");
  function animateCounter(el) {
    const target = Number(el.dataset.count || 0);
    const suffix = el.dataset.suffix || "";
    if (reducedMotion || target === 0) {
      el.textContent = `${target}${suffix}`;
      return;
    }
    const duration = 900;
    const start = performance.now();
    function tick(now) {
      const t = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - t, 3);
      const val = Math.round(eased * target);
      el.textContent = `${val}${suffix}`;
      if (t < 1) requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
  }

  if (reducedMotion || !("IntersectionObserver" in window)) {
    counters.forEach((el) => {
      el.textContent = `${el.dataset.count || 0}${el.dataset.suffix || ""}`;
    });
  } else {
    const countObs = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (!entry.isIntersecting) continue;
          animateCounter(entry.target);
          countObs.unobserve(entry.target);
        }
      },
      { threshold: 0.4 }
    );
    counters.forEach((el) => countObs.observe(el));
  }
})();
