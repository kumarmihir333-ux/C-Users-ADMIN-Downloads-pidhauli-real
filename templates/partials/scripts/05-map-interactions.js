      map.on('click', (event) => {
        if (!drawingBoundary) return;
        boundaryPoints.push(event.latlng);
        updateBoundaryDraft();
      });

      document.querySelector('#mapStatus').textContent = 'Satellite imagery centered on Pidhauli, Begusarai.';
      document.querySelector('#mapStatusFooter').textContent = 'Pidhauli · 25.5302806, 85.9195789';
    }

    initializeMap();
