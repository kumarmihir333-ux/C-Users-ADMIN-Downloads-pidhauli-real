      let drawingBoundary = false;
        let boundaryPoints = [];
        let boundaryPointLayers = [];
        let draftBoundaryLine = null;
        let measuredBoundary = null;
        const startMeasure = document.querySelector('#startMeasure');
        const undoMeasure = document.querySelector('#undoMeasure');
        const finishMeasure = document.querySelector('#finishMeasure');
        const clearMeasure = document.querySelector('#clearMeasure');
        const checkSatellite = document.querySelector('#checkSatellite');
        const recordCustomField = document.querySelector('#recordCustomField');
        const measureInstructions = document.querySelector('#measureInstructions');
        const measureResult = document.querySelector('#measureResult');
        const satelliteResult = document.querySelector('#satelliteResult');
        const satelliteTitle = document.querySelector('#satelliteTitle');
        const satelliteDetails = document.querySelector('#satelliteDetails');
        const satellitePreview = document.querySelector('#satellitePreview');
        const ndviChart = document.querySelector('#ndviChart');
        const ndviLegend = document.querySelector('#ndviLegend');
        const downloadAnalysisCsv = document.querySelector('#downloadAnalysisCsv');
        const downloadAnalysisXlsx = document.querySelector('#downloadAnalysisXlsx');
        const analysisExportStatus = document.querySelector('#analysisExportStatus');
        let ndviPixelLayer = null;
        let ndviPixelLegend = null;

        const clearNdviMap = () => {
          if (ndviPixelLayer) {
            map.removeLayer(ndviPixelLayer);
            ndviPixelLayer = null;
          }
          if (ndviPixelLegend) {
            map.removeControl(ndviPixelLegend);
            ndviPixelLegend = null;
          }
        };

        const clearDraftBoundary = () => {
          boundaryPointLayers.forEach((layer) => map.removeLayer(layer));
          boundaryPointLayers = [];
          if (draftBoundaryLine) {
            map.removeLayer(draftBoundaryLine);
            draftBoundaryLine = null;
          }
        };

        const clearMeasurement = () => {
          drawingBoundary = false;
          boundaryPoints = [];
          selectedCropObservationBoundary = null;
          document.querySelector('#cropObservationForm').reset();
          document.querySelector('#cropObservationStatus').textContent = '';
          document.querySelector('#fieldCropScreenResult').hidden = true;
          document.querySelector('#fieldCropScreenResult').replaceChildren();
          clearDraftBoundary();
          if (measuredBoundary) {
            map.removeLayer(measuredBoundary);
            measuredBoundary = null;
          }
          measureResult.hidden = true;
          satelliteResult.hidden = true;
          satellitePreview.hidden = true;
          ndviChart.hidden = true;
          ndviChart.replaceChildren();
          ndviLegend.replaceChildren();
          clearNdviMap();
          state.latestSeasonalResult = null;
          downloadAnalysisCsv.disabled = true;
          downloadAnalysisXlsx.disabled = true;
          analysisExportStatus.textContent = '';
          checkSatellite.disabled = true;
          recordCustomField.disabled = true;
          recordCustomField.hidden = true;
          recordCustomField.textContent = 'Save field for crop detection';
          document.querySelector('#cropDetectionSaver').hidden = true;
          document.querySelector('#cropDetectionSaverTitle').textContent = 'Save this field for crop detection';
          document.querySelector('.crop-detection-saver-copy > p').textContent = 'Save the boundary now. Crop, sowing, and harvest details can be added later.';
          document.querySelector('#cropDetectionSaveStatus').textContent = '';
          document.querySelector('#fieldResearchDetails').hidden = true;
          document.querySelector('#cropObservationSection').hidden = true;
          document.querySelector('#selectionStep').textContent = '1 · \u0905\u092a\u0928\u0940 \u091c\u0917\u0939 \u0922\u0942\u0901\u0922\u0947\u0902 \u092f\u093e \u0916\u0947\u0924 \u091a\u0941\u0928\u0947\u0902';
          checkSatellite.textContent = '\u092e\u094c\u0938\u092e \u0914\u0930 \u0939\u0930\u093f\u092f\u093e\u0932\u0940 \u0926\u0947\u0916\u0947\u0902 · Check field';
          measureInstructions.textContent = 'Start measuring, then click corners or press and drag along the field edge.';
          startMeasure.textContent = '\u0916\u0947\u0924 \u0915\u0940 \u092e\u0947\u095c \u092c\u0928\u093e\u090f\u0901 · Draw field boundary';
          undoMeasure.disabled = true;
          finishMeasure.disabled = true;
          clearMeasure.disabled = true;
          map.getContainer().style.cursor = '';
        };

        const updateBoundaryDraft = () => {
          clearDraftBoundary();
          const markerStride = Math.max(1, Math.ceil(boundaryPoints.length / 40));
          boundaryPoints.forEach((point, index) => {
            if (index % markerStride !== 0 && index !== boundaryPoints.length - 1) return;
            const marker = L.circleMarker(point, {
              radius: 5,
              color: '#15231b',
              weight: 2,
              fillColor: '#c5df7a',
              fillOpacity: 1
            }).addTo(map);
            marker.bindTooltip(`Boundary point ${index + 1}`);
            boundaryPointLayers.push(marker);
          });
          if (boundaryPoints.length > 1) {
            draftBoundaryLine = L.polyline(boundaryPoints, {
              color: '#c5df7a',
              weight: 2,
              dashArray: '6 5'
            }).addTo(map);
          }
          undoMeasure.disabled = boundaryPoints.length === 0;
          finishMeasure.disabled = boundaryPoints.length < 3;
          clearMeasure.disabled = false;
          measureInstructions.textContent = boundaryPoints.length < 3
            ? `${boundaryPoints.length} point${boundaryPoints.length === 1 ? '' : 's'} placed · add at least ${3 - boundaryPoints.length} more.`
            : `${boundaryPoints.length} points placed · finish when the boundary is complete.`;
        };

        const calculateBoundaryArea = () => {
          const semiMajorAxis = 6378137;
          const flattening = 1 / 298.257223563;
          const eccentricitySquared = flattening * (2 - flattening);
          const eccentricity = Math.sqrt(eccentricitySquared);
          const meridianArea = (latitude) => {
            const sine = Math.sin(latitude);
            const denominator = 1 - eccentricitySquared * sine * sine;
            const atanhArgument = eccentricity * sine;
            const atanh = 0.5 * Math.log((1 + atanhArgument) / (1 - atanhArgument));
            return semiMajorAxis ** 2 * (1 - eccentricitySquared) / 2 * (
              sine / denominator + atanh / eccentricity
            );
          };
          let ellipsoidArea = 0;
          let perimeter = 0;
          for (let index = 0; index < boundaryPoints.length; index += 1) {
            const current = boundaryPoints[index];
            const next = boundaryPoints[(index + 1) % boundaryPoints.length];
            const currentLatitude = current.lat * Math.PI / 180;
            const nextLatitude = next.lat * Math.PI / 180;
            let longitudeDifference = (next.lng - current.lng) * Math.PI / 180;
            if (longitudeDifference > Math.PI) longitudeDifference -= 2 * Math.PI;
            if (longitudeDifference < -Math.PI) longitudeDifference += 2 * Math.PI;

            const intervals = 8;
            const step = (nextLatitude - currentLatitude) / intervals;
            let meanMeridianArea = meridianArea(currentLatitude) + meridianArea(nextLatitude);
            for (let sample = 1; sample < intervals; sample += 1) {
              const weight = sample % 2 === 0 ? 2 : 4;
              meanMeridianArea += weight * meridianArea(currentLatitude + sample * step);
            }
            meanMeridianArea /= 3 * intervals;
            ellipsoidArea += longitudeDifference * meanMeridianArea;
            perimeter += map.distance(current, next);
          }
          const squareMeters = Math.abs(ellipsoidArea);
          const centerLatitude = boundaryPoints.reduce((sum, point) => sum + point.lat, 0) / boundaryPoints.length;
          const centerLongitude = boundaryPoints.reduce((sum, point) => sum + point.lng, 0) / boundaryPoints.length;
          const biharBighaResult = document.querySelector('#areaBighaResult');
          const inBihar = centerLatitude >= 24.2 && centerLatitude <= 27.6
            && centerLongitude >= 83.3 && centerLongitude <= 88.3;
          biharBighaResult.hidden = !inBihar;
          if (inBihar) {
            const kathas = squareMeters / 126.5;
            const bighas = Math.floor(kathas / 20);
            const remainingKathas = kathas - bighas * 20;
            document.querySelector('#areaBigha').textContent = `${bighas} · ${remainingKathas.toFixed(1)}`;
          }
          document.querySelector('#areaAcres').textContent =
            (squareMeters / 4046.8564224).toLocaleString('en-IN', { maximumFractionDigits: 2 });
          document.querySelector('#areaHectares').textContent =
            (squareMeters / 10000).toLocaleString('en-IN', { maximumFractionDigits: 4 });
          document.querySelector('#areaSqm').textContent =
            Math.round(squareMeters).toLocaleString('en-IN');
          document.querySelector('#measureNote').textContent = inBihar
            ? 'लगभग बीघा · कट्ठा। गाँव में बीघा की नाप बदल सकती है; यह सरकारी नाप नहीं।'
            : 'नक्शे से अनुमानित क्षेत्रफल। यह सरकारी नाप नहीं।';
          measureResult.hidden = false;
        };

        const renderBoundaryHandles = () => {
          if (measuredBoundary) map.removeLayer(measuredBoundary);
          boundaryPointLayers.forEach((layer) => map.removeLayer(layer));
          boundaryPointLayers = [];
          measuredBoundary = L.polygon(boundaryPoints, {
            color: '#c5df7a',
            weight: 2,
            fillColor: '#c5df7a',
            fillOpacity: 0.18
          }).addTo(map);
          boundaryPoints.forEach((point, index) => {
            const handle = L.marker(point, {
              draggable: true,
              icon: L.divIcon({
                className: '',
                html: '<span class="measure-handle"></span>',
                iconSize: [14, 14],
                iconAnchor: [7, 7]
              })
            }).addTo(map);
            handle.on('drag', (event) => {
              boundaryPoints[index] = event.target.getLatLng();
              selectedCropObservationBoundary = boundaryPoints.map((point) => [point.lng, point.lat]);
              measuredBoundary.setLatLngs(boundaryPoints);
              calculateBoundaryArea();
              clearNdviMap();
              state.latestSeasonalResult = null;
            });
            boundaryPointLayers.push(handle);
          });
          calculateBoundaryArea();
          clearMeasure.disabled = false;
          checkSatellite.disabled = false;
          recordCustomField.disabled = false;
          recordCustomField.hidden = false;
          recordCustomField.textContent = 'Save field for crop detection';
          document.querySelector('#cropDetectionSaver').hidden = false;
          document.querySelector('#cropDetectionSaverTitle').textContent = 'Save this field for crop detection';
          document.querySelector('.crop-detection-saver-copy > p').textContent = 'Save the boundary now. Crop, sowing, and harvest details can be added later.';
          document.querySelector('#cropDetectionSaveStatus').textContent = '';
          selectedWeatherMismatchCellId = null;
          window.pidhauliSetSelectedField(null);
          selectedCropObservationBoundary = boundaryPoints.map((point) => [point.lng, point.lat]);
          document.querySelector('#fieldResearchDetails').hidden = true;
          document.querySelector('#fieldResearchDetails').open = false;
          document.querySelector('#cropObservationSection').hidden = false;
          document.querySelector('#cropObservationContext').textContent =
            'Your boundary is ready. Add the crop and dates you know; exact sowing and harvest dates help us align reports with satellite and weather records. Leave anything uncertain blank.';
          document.querySelector('#selectionStep').textContent = '2 · \u092e\u094c\u0938\u092e \u0914\u0930 \u0939\u0930\u093f\u092f\u093e\u0932\u0940 \u0926\u0947\u0916\u0947\u0902 · Check field';
          startMeasure.textContent = '＋ Measure again';
          undoMeasure.disabled = true;
          finishMeasure.disabled = true;
          map.getContainer().style.cursor = '';
          measureInstructions.textContent = 'मेड़ ठीक करने के लिए हरे कोनों को खींचें। · Drag the green corners to adjust the boundary. Check every corner before saving; map area is an estimate.';
          measureResult.scrollIntoView({ behavior: 'smooth', block: 'center' });
        };

        startMeasure.addEventListener('click', () => {
          clearMeasurement();
          drawingBoundary = true;
          if (map.getZoom() < 18) map.setZoom(18);
          startMeasure.textContent = 'Drawing boundary…';
          map.getContainer().style.cursor = 'crosshair';
          mapStatus.textContent = 'खेत की मेड़ के हर कोने पर टैप करें। · Tap each corner of your field boundary.';
          measureInstructions.textContent = 'कम से कम 3 कोनों पर टैप करें, फिर नाप पूरी करें। · Tap at least 3 corners, then finish.';
        });

        undoMeasure.addEventListener('click', () => {
          if (!drawingBoundary || boundaryPoints.length === 0) return;
          boundaryPoints.pop();
          updateBoundaryDraft();
        });

        clearMeasure.addEventListener('click', () => {
          clearMeasurement();
          mapStatus.textContent = 'Land measurement cleared.';
        });

        finishMeasure.addEventListener('click', () => {
          if (!drawingBoundary || boundaryPoints.length < 3) return;
          drawingBoundary = false;
          clearDraftBoundary();
          renderBoundaryHandles();
          mapStatus.textContent = 'Land area estimated · drag green corner handles to refine.';
        });

  
