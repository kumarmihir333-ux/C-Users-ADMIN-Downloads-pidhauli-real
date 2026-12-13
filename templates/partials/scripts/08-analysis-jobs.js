        const analysisJobProgress = document.querySelector('#analysisJobProgress');
        const analyzeSelectedGridButton = document.querySelector('#analyzeSelectedGrid');
        const gridAnalysisStatus = document.querySelector('#gridAnalysisStatus');
        const selectNewGridButton = document.querySelector('#selectNewGrid');
        let selectingNewGrid = false;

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
          selectingNewGrid = !selectingNewGrid;
          selectNewGridButton.classList.toggle('active', selectingNewGrid);
          selectNewGridButton.textContent = selectingNewGrid ? 'Click the map to choose a grid…' : 'Select a new grid';
          mapStatus.textContent = selectingNewGrid
            ? 'Click inside Patna or Begusarai to add and analyze a new grid cell.'
            : 'Grid selection cancelled.';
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
