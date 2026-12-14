        const analysisJobProgress = document.querySelector('#analysisJobProgress');
        const analyzeSelectedGridButton = document.querySelector('#analyzeSelectedGrid');
        const gridAnalysisStatus = document.querySelector('#gridAnalysisStatus');
        const selectNewGridButton = document.querySelector('#selectNewGrid');
        const researchToolsDetails = document.querySelector('.research-tools');
        let selectingNewGrid = false;
        let researchGridModeEnabled = false;
        let researchGridLayer = null;
        let gridLoadTimer = null;
        let gridLoadController = null;
        let lastGridBoundsKey = '';

        const waitForAnalysisJob = (milliseconds) =>
          new Promise((resolve) => window.setTimeout(resolve, milliseconds));

        async function queueSatelliteAnalysis(payload, button, statusElement) {
          if (button) button.disabled = true;
          if (statusElement) {
            statusElement.hidden = false;
            statusElement.textContent = 'Checking for a recent saved analysis…';
          }
          try {
            const response = await fetch('/api/satellite/analysis-jobs', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify(payload)
            });
            const data = await response.json();
            if (!response.ok && response.status !== 202) {
              throw new Error(data.error || 'Could not queue this analysis.');
            }

            selectedWeatherMismatchCellId = data.sample_id || selectedWeatherMismatchCellId;
            window.pidhauliSetSelectedField(selectedWeatherMismatchCellId);
            loadCustomResearchFields();
            if (data.status === 'ready' && data.result) {
              if (statusElement) statusElement.textContent = data.cached
                ? 'Loaded a recent saved analysis.'
                : 'Analysis is ready.';
              renderSeasonalResults(data.result);
              return;
            }

            if (statusElement) statusElement.textContent = 'Queued on the server. You can leave this page; the result will be saved.';
            let attempts = 0;
            while (data.job_id && attempts < 720) {
              await waitForAnalysisJob(5000);
              attempts += 1;
              const statusResponse = await fetch(`/api/satellite/analysis-jobs/${encodeURIComponent(data.job_id)}`);
              const job = await statusResponse.json();
              if (!statusResponse.ok) throw new Error(job.error || 'Could not check analysis status.');
              if (statusElement) {
                statusElement.textContent = job.status === 'processing'
                  ? 'Processing Sentinel-2 scenes and weather context…'
                  : job.status === 'queued'
                    ? 'Waiting for an analysis worker…'
                    : 'Analysis queued.';
              }
              if (job.status === 'ready' && job.result) {
                if (statusElement) statusElement.textContent = 'Analysis complete and saved for this field.';
                renderSeasonalResults(job.result);
                return;
              }
              if (job.status === 'failed') throw new Error(job.error_message || 'Analysis failed. Try again later.');
            }
            if (statusElement) statusElement.textContent = 'This analysis is still queued. Reopen this field to see its saved result.';
          } catch (error) {
            if (statusElement) statusElement.textContent = error.message;
            if (satelliteTitle) satelliteTitle.textContent = 'Analysis unavailable';
          } finally {
            if (button) button.disabled = false;
          }
        }

        async function loadResearchGridTiles() {
          if (!researchGridModeEnabled || map.getZoom() < 14) {
            if (researchGridLayer && map.hasLayer(researchGridLayer)) map.removeLayer(researchGridLayer);
            lastGridBoundsKey = '';
            if (gridLoadController) gridLoadController.abort();
            return;
          }
          const bounds = map.getBounds();
          const bboxValues = [bounds.getWest(), bounds.getSouth(), bounds.getEast(), bounds.getNorth()];
          const boundsKey = bboxValues.map((value) => value.toFixed(3)).join(',');
          if (boundsKey === lastGridBoundsKey) return;
          lastGridBoundsKey = boundsKey;
          if (gridLoadController) gridLoadController.abort();
          gridLoadController = new AbortController();
          try {
            const response = await fetch(`/api/satellite/research-grids?bbox=${encodeURIComponent(boundsKey)}`, {
              signal: gridLoadController.signal
            });
            const collection = await response.json();
            if (!response.ok) throw new Error(collection.error || 'Could not load this map grid.');
            if (researchGridLayer) map.removeLayer(researchGridLayer);
            researchGridLayer = L.geoJSON(collection, {
              style: { color: '#c8e98a', weight: 1, opacity: 0.68, fillColor: '#b4d477', fillOpacity: 0.035 },
              onEachFeature: (feature, layer) => {
                const properties = feature.properties || {};
                layer.bindTooltip(`${properties.district} · 500 m grid · click to analyze`);
                layer.on('click', (event) => {
                  if (drawingBoundary) return;
                  L.DomEvent.stopPropagation(event);
                  if (event.originalEvent) L.DomEvent.stopPropagation(event.originalEvent);
                  event.target.setStyle({ weight: 2, fillOpacity: 0.16 });
                  selectingNewGrid = false;
                  selectNewGridButton.classList.remove('active');
                  selectNewGridButton.textContent = 'Select a new grid';
                  selectedWeatherMismatchCellId = properties.sample_id;
                  window.pidhauliSetSelectedField(selectedWeatherMismatchCellId);
                  satelliteResult.hidden = false;
                  satelliteTitle.textContent = `${properties.district} grid selected`;
                  satelliteDetails.textContent = 'Checking for a recent saved analysis; otherwise the server will download and process Sentinel-2 scenes.';
                  queueSatelliteAnalysis({
                    grid_cell: {
                      district: properties.district,
                      center_latitude: properties.center_latitude,
                      center_longitude: properties.center_longitude,
                      sample_id: properties.sample_id
                    }
                  }, null, analysisJobProgress);
                });
              }
            }).addTo(map);
            researchGridLayer.bringToBack();
          } catch (error) {
            if (error.name !== 'AbortError') {
              lastGridBoundsKey = '';
              mapStatus.textContent = error.message;
            }
          }
        }

        map.on('moveend zoomend', () => {
          window.clearTimeout(gridLoadTimer);
          gridLoadTimer = window.setTimeout(loadResearchGridTiles, 250);
        });
        researchToolsDetails.addEventListener('toggle', () => {
          if (researchToolsDetails.open) return;
          researchGridModeEnabled = false;
          selectingNewGrid = false;
          selectNewGridButton.classList.remove('active');
          selectNewGridButton.textContent = 'Select a research grid';
          loadResearchGridTiles();
        });
        loadResearchGridTiles();

        analyzeSelectedGridButton.addEventListener('click', () => {
          if (!selectedWeatherMismatchCellId) {
            gridAnalysisStatus.textContent = 'Select a grid on the map first.';
            return;
          }
          queueSatelliteAnalysis(
            { sample_id: selectedWeatherMismatchCellId },
            analyzeSelectedGridButton,
            gridAnalysisStatus
          );
        });

        selectNewGridButton.addEventListener('click', () => {
          researchGridModeEnabled = true;
          loadResearchGridTiles();
          selectingNewGrid = !selectingNewGrid;
          selectNewGridButton.classList.toggle('active', selectingNewGrid);
          selectNewGridButton.textContent = selectingNewGrid ? 'Click the map to choose a grid…' : 'Select a new grid';
          mapStatus.textContent = selectingNewGrid
            ? 'Click inside Patna or Begusarai to add and analyze a new grid cell.'
            : 'Grid selection cancelled.';
        });

        document.querySelector('#exploreGridResearch').addEventListener('click', () => {
          const mapSection = document.querySelector('.map-section');
          researchToolsDetails.open = true;
          mapSection.scrollIntoView({ behavior: 'smooth', block: 'start' });
          window.setTimeout(() => {
            const compareButton = document.querySelector('#toggleWeatherMismatch');
            if (compareButton && !compareButton.disabled && !compareButton.textContent.includes('Hide')) {
              compareButton.click();
            }
          }, 450);
        });

        map.on('click', (event) => {
          if (!selectingNewGrid || drawingBoundary) return;
          selectingNewGrid = false;
          selectNewGridButton.classList.remove('active');
          selectNewGridButton.textContent = 'Select a new grid';
          satelliteResult.hidden = false;
          satelliteTitle.textContent = 'Adding a research grid';
          satelliteDetails.textContent = 'The server will reuse a recent result or fetch and save this grid’s satellite data.';
          queueSatelliteAnalysis(
            { location: { latitude: event.latlng.lat, longitude: event.latlng.lng } },
            selectNewGridButton,
            analysisJobProgress
          );
        });
