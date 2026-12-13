      const state = { latestSeasonalResult: null };

      window.pidhauliSetSelectedField = (sampleId) => {
        window.pidhauliSelectedFieldId = typeof sampleId === 'string' && sampleId ? sampleId : null;
        if (typeof window.pidhauliSetField === 'function') {
          window.pidhauliSetField(window.pidhauliSelectedFieldId);
        }
        if (window.pidhauliSelectedFieldId) {
          window.dispatchEvent(new CustomEvent('pidhauli:field-selected', { detail: { sampleId: window.pidhauliSelectedFieldId } }));
        }
      };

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
