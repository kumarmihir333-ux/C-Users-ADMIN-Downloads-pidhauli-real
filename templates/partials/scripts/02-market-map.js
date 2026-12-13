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

        const formatAccuracy = (accuracy) => accuracy >= 1000
          ? `about ${(accuracy / 1000).toFixed(1)} km`
          : `about ${Math.round(accuracy)} m`;

        const showLocationError = (error) => {
          const messages = {
            1: 'Location permission was denied. You can still move the map and draw your field.',
            2: 'Your phone could not find its location. Check location settings and try again.',
            3: 'Location lookup timed out. Try again or move the map yourself.'
          };
          locateButton.disabled = false;
          locateButton.textContent = 'Find my location';
          mapStatus.textContent = messages[error.code] || 'Could not find your location.';
        };

        const showDeviceLocation = (position) => {
          const { latitude, longitude, accuracy } = position.coords;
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
          map.setView(here, 17);
          locateButton.disabled = false;
          locateButton.textContent = 'Find my location again';
          mapStatus.textContent = `Location found (${formatAccuracy(accuracy)}). Tap Draw field boundary to mark your land.`;
          document.querySelector('#measureInstructions').textContent =
            'Your location is only used to move the map. Draw your field boundary to measure and save it.';
        };

        const findDeviceLocation = () => {
          if (!navigator.geolocation) {
            mapStatus.textContent = 'Location is not available in this browser. Move the map to your field instead.';
            return;
          }
          locateButton.disabled = true;
          locateButton.textContent = 'Finding your location...';
          mapStatus.textContent = 'Allow location access to move the map to your field.';
          navigator.geolocation.getCurrentPosition(showDeviceLocation, showLocationError, {
            enableHighAccuracy: true,
            maximumAge: 0,
            timeout: 20000
          });
        };

        locateButton.addEventListener('click', findDeviceLocation);

        // Ask once on page open; do not continue tracking the phone afterward.
        if (navigator.geolocation) findDeviceLocation();

  
