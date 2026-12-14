      const mapCenter = [25.5302806, 85.9195789];
      const map = L.map('map', { center: mapCenter, zoom: 15, zoomControl: true, scrollWheelZoom: true });

        const layers = {
          satellite: L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', {
            maxZoom: 19,
            attribution: 'Tiles © Esri'
          }),
          streets: L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
            maxZoom: 19,
            attribution: '© OpenStreetMap contributors'
          })
        };
        layers.satellite.addTo(map);

        document.querySelectorAll('[data-layer]').forEach((button) => {
          button.addEventListener('click', () => {
            document.querySelectorAll('[data-layer]').forEach((btn) => btn.classList.toggle('active', btn === button));
            Object.values(layers).forEach((layer) => map.removeLayer(layer));
            layers[button.dataset.layer].addTo(map);
          });
        });

        const locateButton = document.querySelector('#locateDevice');
        const mapStatus = document.querySelector('#mapStatus');
        let deviceMarker = null;
        let accuracyCircle = null;
        let locationWatchId = null;
        let locationWatchTimer = null;
        let bestLocationAccuracy = Infinity;

        const formatAccuracy = (accuracy) => accuracy >= 1000
          ? `about ${(accuracy / 1000).toFixed(1)} km`
          : `about ${Math.round(accuracy)} m`;

        const showLocationError = (error) => {
          const messages = {
            1: 'Location permission was denied. You can still move the map and draw your field.',
            2: 'Still looking for GPS. Turn on precise location and keep this page open for a few seconds.',
            3: 'GPS search timed out. Try again outdoors, or move the map yourself.'
          };
          if (error.code === 2) {
            mapStatus.textContent = messages[2];
            return;
          }
          if (error.code === 3 && Number.isFinite(bestLocationAccuracy)) {
            finishLocationSearch();
            mapStatus.textContent = `GPS stopped improving. Using the best fix found (${formatAccuracy(bestLocationAccuracy)}); adjust the map to your field edge.`;
            return;
          }
          if (locationWatchId !== null) navigator.geolocation.clearWatch(locationWatchId);
          if (locationWatchTimer !== null) window.clearTimeout(locationWatchTimer);
          locationWatchId = null;
          locationWatchTimer = null;
          locateButton.disabled = false;
          locateButton.textContent = 'Find my location';
          mapStatus.textContent = messages[error.code] || 'Could not find your location.';
        };

        const showDeviceLocation = (position, recenter = true) => {
          const { latitude, longitude, accuracy } = position.coords;
          if (!Number.isFinite(accuracy) || accuracy >= bestLocationAccuracy) return;
          bestLocationAccuracy = accuracy;
          const here = [latitude, longitude];
          if (!deviceMarker) {
            deviceMarker = L.marker(here, {
              icon: L.divIcon({ className: '', html: '<span class="device-marker"></span>', iconSize: [20, 20], iconAnchor: [10, 10] })
            }).addTo(map);
            deviceMarker.bindPopup('Your location');
          } else {
            deviceMarker.setLatLng(here);
          }
          if (!accuracyCircle) {
            accuracyCircle = L.circle(here, {
              radius: accuracy, className: 'device-accuracy', color: '#ff9a84', weight: 1,
              fillColor: '#ff9a84', fillOpacity: 0.12
            }).addTo(map);
          } else {
            accuracyCircle.setLatLng(here);
            accuracyCircle.setRadius(accuracy);
          }
          if (recenter) map.setView(here, 18);
          mapStatus.textContent = `Best phone location: ${formatAccuracy(accuracy)} accuracy. ${locationWatchId !== null ? 'Improving GPS for a few seconds…' : 'If needed, zoom in and adjust the map before marking field corners.'}`;
          document.querySelector('#measureInstructions').textContent =
            `Phone location is approximate (${formatAccuracy(accuracy)}). Zoom in and place each point on the field edge; the drawn boundary is what gets saved.`;
        };

        const finishLocationSearch = () => {
          if (locationWatchId !== null) navigator.geolocation.clearWatch(locationWatchId);
          if (locationWatchTimer !== null) window.clearTimeout(locationWatchTimer);
          locationWatchId = null;
          locationWatchTimer = null;
          locateButton.disabled = false;
          locateButton.textContent = 'Find my location again';
          if (Number.isFinite(bestLocationAccuracy)) {
            mapStatus.textContent = `Best phone location: ${formatAccuracy(bestLocationAccuracy)} accuracy. Adjust the map to your field edge before drawing; phone GPS is an estimate.`;
          }
        };

        const findDeviceLocation = () => {
          if (!navigator.geolocation) {
            mapStatus.textContent = 'Location is not available in this browser. Move the map to your field instead.';
            return;
          }
          locateButton.disabled = true;
          locateButton.textContent = 'Finding your location...';
          mapStatus.textContent = 'Finding your location, then refining it for up to 20 seconds… For best results, allow precise location and stand outdoors.';
          bestLocationAccuracy = Infinity;
          if (locationWatchId !== null) navigator.geolocation.clearWatch(locationWatchId);
          locationWatchId = navigator.geolocation.watchPosition(
            (position) => {
              showDeviceLocation(position);
              if (bestLocationAccuracy <= 10) finishLocationSearch();
            },
            showLocationError,
            { enableHighAccuracy: true, maximumAge: 0, timeout: 25000 }
          );
          locationWatchTimer = window.setTimeout(finishLocationSearch, 20000);
        };

        locateButton.addEventListener('click', findDeviceLocation);

        // Ask on page open, then stop the short high-accuracy GPS refinement window.
        if (navigator.geolocation) findDeviceLocation();

  
