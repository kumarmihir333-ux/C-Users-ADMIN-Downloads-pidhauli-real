      const state = { latestSeasonalResult: null };

      function toast(message) {
        const element = document.querySelector('#toast');
        element.textContent = message;
        element.classList.add('show');
        clearTimeout(window.toastTimer);
        window.toastTimer = setTimeout(() => element.classList.remove('show'), 2600);
      }

      function initializeMap() {
        if (!window.L) {
          document.querySelector('#mapStatus').textContent = 'Map library could not be loaded.';
          return;
        }
