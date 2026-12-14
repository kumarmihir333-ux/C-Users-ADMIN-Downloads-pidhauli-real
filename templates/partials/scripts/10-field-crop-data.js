      (() => {
        const panel = document.querySelector('#fieldCropDataFetcher');
        const button = document.querySelector('#fetchFieldCropData');
        const status = document.querySelector('#fieldCropDataStatus');
        const pollingJobs = new Set();
        const autoFetchStarted = new Set();
        const pause = (milliseconds) => new Promise((resolve) => window.setTimeout(resolve, milliseconds));

        const showProgress = (job) => {
          const parts = [job.message || 'Fetching satellite data...'];
          if (job.scenes_found) parts.push(`${job.scenes_processed || 0}/${job.scenes_found} dates checked`);
          if (job.scenes_saved) parts.push(`${job.scenes_saved} field observations saved`);
          status.textContent = parts.join(' | ');
        };

        async function loadSavedData(sampleId) {
          try {
            const response = await fetch(`/api/satellite/field-crop-data/${encodeURIComponent(sampleId)}`);
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || 'Could not load field satellite data.');
            if (window.pidhauliSelectedFieldId !== sampleId) return;
            status.textContent = data.observation_count
              ? `${data.observation_count} field-specific L2A dates saved (${data.first_date} to ${data.last_date}).`
              : 'No field-specific L2A dates saved yet. Fetch imagery to begin this field dataset.';
            if (data.latest_job && ['queued', 'processing'].includes(data.latest_job.status)) {
              pollJob(data.latest_job.job_id, sampleId);
            } else if (!data.observation_count && !data.latest_job && !autoFetchStarted.has(sampleId)) {
              autoFetchStarted.add(sampleId);
              startFetch(sampleId);
            }
          } catch (error) {
            if (window.pidhauliSelectedFieldId === sampleId) status.textContent = error.message;
          }
        }

        async function pollJob(jobId, sampleId) {
          if (pollingJobs.has(jobId)) return;
          pollingJobs.add(jobId);
          try {
            for (let attempt = 0; attempt < 1200; attempt += 1) {
              await pause(3000);
              if (window.pidhauliSelectedFieldId !== sampleId) return;
              try {
                const response = await fetch(`/api/satellite/field-crop-data/jobs/${encodeURIComponent(jobId)}`);
                const job = await response.json();
                if (!response.ok) throw new Error(job.error || 'Could not check data-fetch progress.');
                showProgress(job);
                if (job.status === 'ready') {
                  await loadSavedData(sampleId);
                  if (job.scenes_saved) status.textContent = job.message;
                  return;
                }
                if (job.status === 'failed') return;
              } catch (error) {
                status.textContent = error.message;
                return;
              }
            }
            status.textContent = 'The fetch is still running on the server. Reopen this field to check its saved data.';
          } finally {
            pollingJobs.delete(jobId);
          }
        }

        const refreshForSelectedField = (sampleId) => {
          const isSavedField = typeof sampleId === 'string' && sampleId.startsWith('CUSTOM-');
          panel.hidden = !isSavedField;
          if (isSavedField) loadSavedData(sampleId);
        };

        window.addEventListener('pidhauli:field-selected', (event) => {
          refreshForSelectedField(event.detail?.sampleId || window.pidhauliSelectedFieldId);
        });

        async function startFetch(sampleId) {
          button.disabled = true;
          status.textContent = 'Queueing a two-year Sentinel-2 Level-2A fetch for this boundary...';
          try {
            const response = await fetch('/api/satellite/field-crop-data/fetch', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ sample_id: sampleId })
            });
            const job = await response.json();
            if (!response.ok) throw new Error(job.error || 'Could not start the satellite data fetch.');
            showProgress(job);
            if (job.status === 'ready') {
              await loadSavedData(sampleId);
              status.textContent = job.message || 'Field satellite data is ready.';
              return;
            }
            await pollJob(job.job_id, sampleId);
          } catch (error) {
            status.textContent = error.message;
          } finally {
            button.disabled = false;
          }
        }

        button.addEventListener('click', async () => {
          const sampleId = window.pidhauliSelectedFieldId;
          if (!sampleId || !sampleId.startsWith('CUSTOM-')) {
            status.textContent = 'Select or save one drawn field first.';
            return;
          }
          await startFetch(sampleId);
        });
      })();
