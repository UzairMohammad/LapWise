// LapWise motion polish: scroll-reveal cards, a subtle hero glow that
// follows the pointer, and a gentle 3D tilt on the main cards.
// Everything degrades gracefully if JavaScript or IntersectionObserver
// is unavailable, and respects prefers-reduced-motion.
(() => {
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (reducedMotion) return;

  // --- Scroll reveal -------------------------------------------------------
  const revealTargets = document.querySelectorAll(
    '.feature-card, .category-card, .laptop-card, .panel, .stat, ' +
    '.section-block, .spec-block, .estimate-result, .page-head'
  );
  if ('IntersectionObserver' in window && revealTargets.length) {
    revealTargets.forEach((element, index) => {
      element.classList.add('will-reveal');
      element.style.transitionDelay = ((index % 6) * 70) + 'ms';
    });
    const observer = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) {
          entry.target.classList.add('revealed');
          observer.unobserve(entry.target);
        }
      });
    }, { threshold: 0.12, rootMargin: '0px 0px -40px 0px' });
    revealTargets.forEach((element) => observer.observe(element));
  }

  // --- Hero glow follows the pointer --------------------------------------
  const hero = document.querySelector('.hero');
  if (hero && window.matchMedia('(pointer: fine)').matches) {
    let frame = null;
    hero.addEventListener('pointermove', (event) => {
      if (frame) return;
      frame = requestAnimationFrame(() => {
        const rect = hero.getBoundingClientRect();
        hero.style.setProperty('--mx', ((event.clientX - rect.left) / rect.width * 100) + '%');
        hero.style.setProperty('--my', ((event.clientY - rect.top) / rect.height * 100) + '%');
        frame = null;
      });
    });
  }

  // --- Gentle tilt on feature / category cards ----------------------------
  if (window.matchMedia('(pointer: fine)').matches) {
    document.querySelectorAll('.feature-card, .category-card').forEach((card) => {
      card.addEventListener('pointermove', (event) => {
        const rect = card.getBoundingClientRect();
        const rotateY = ((event.clientX - rect.left) / rect.width - 0.5) * 6;
        const rotateX = (0.5 - (event.clientY - rect.top) / rect.height) * 6;
        card.style.transform =
          'perspective(800px) rotateX(' + rotateX.toFixed(2) + 'deg) ' +
          'rotateY(' + rotateY.toFixed(2) + 'deg) translateY(-6px)';
      });
      card.addEventListener('pointerleave', () => {
        card.style.transform = '';
      });
    });
  }
})();
