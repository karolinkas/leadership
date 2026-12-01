// Runs before first paint, so the saved skin does not flash.
try {
  if (window.FEATURES.icq && localStorage.getItem('skin') === 'icq') document.documentElement.classList.add('icq');
} catch { /* storage blocked: start in the default skin */ }
