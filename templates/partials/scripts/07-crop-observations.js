        const cropObservationForm = document.querySelector('#cropObservationForm');
        const cropObservationStatus = document.querySelector('#cropObservationStatus');
        const cropObservationReports = document.querySelector('#cropObservationReports');
        const cropYearSelect = document.querySelector('#cropObservationYear');
        const saleDateInput = cropObservationForm.querySelector('[name="sale_date"]');
        const today = new Date();
        saleDateInput.max = new Date(today.getTime() - today.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
        const cropMonths = [
          'January', 'February', 'March', 'April', 'May', 'June',
          'July', 'August', 'September', 'October', 'November', 'December'
        ];

        for (let year = 2026; year >= 2016; year -= 1) {
          const option = document.createElement('option');
          option.value = String(year);
          option.textContent = String(year);
          cropYearSelect.append(option);
        }
        const todayIso = new Date(today.getTime() - today.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
        cropObservationForm.querySelectorAll('[name="sowing_date"], [name="harvest_date"]').forEach((input) => {
          input.max = todayIso;
        });

        async function loadCropObservations(sampleId) {
          cropObservationReports.replaceChildren();
          try {
            const response = await fetch(`/api/satellite/crop-observations?sample_id=${encodeURIComponent(sampleId)}`);
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || 'Could not load crop observations.');
            cropObservationStatus.textContent = `${data.report_count} user-reported crop observation(s) for this place.`;
            (data.reports || []).forEach((report) => {
              const card = document.createElement('article');
              card.className = 'crop-observation-report';
              const title = document.createElement('strong');
              const seasonLabels = {
                rabi: 'Rabi / winter', kharif: 'Kharif / monsoon',
                summer: 'Summer', unknown: 'season not specified'
              };
              title.textContent = `${report.crop_type[0].toUpperCase()}${report.crop_type.slice(1)} · ${seasonLabels[report.crop_season] || seasonLabels.unknown} · ${report.crop_year}`;
              const timings = [
                report.sowing_date ? `sown ${new Date(`${report.sowing_date}T00:00:00`).toLocaleDateString('en-IN')}` : (report.sowing_month ? `sown ${cropMonths[report.sowing_month - 1]}` : null),
                report.harvest_date ? `harvested ${new Date(`${report.harvest_date}T00:00:00`).toLocaleDateString('en-IN')}` : (report.harvest_month ? `harvested ${cropMonths[report.harvest_month - 1]}` : null),
                report.yield_quintal_per_hectare !== null ? `${report.yield_quintal_per_hectare} q/ha` : null,
                report.irrigation === 'unknown' ? null : (report.irrigation === 'yes' ? 'irrigated' : 'rain-fed')
              ].filter(Boolean);
              const detail = document.createElement('p');
              detail.textContent = `${timings.join(' · ') || 'season details not provided'} · ${report.evidence_type.replaceAll('_', ' ')} · unverified`;
              card.append(title, detail);
              if (report.note) {
                const note = document.createElement('small');
                note.textContent = report.note;
                card.append(note);
              }
              cropObservationReports.append(card);
            });
          } catch (error) {
            cropObservationStatus.textContent = error.message;
          }
        }

        async function loadFieldAnalysisHistory(sampleId) {
          const container = document.querySelector('#fieldAnalysisHistory');
          const status = document.querySelector('#fieldAnalysisHistoryStatus');
          container.replaceChildren();
          try {
            const response = await fetch(`/api/satellite/analysis-history?sample_id=${encodeURIComponent(sampleId)}`);
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || 'Could not load saved analyses.');
            status.textContent = `${data.analysis_count} saved Sentinel-2 analysis record(s).`;
            (data.analyses || []).forEach((analysis) => {
              const card = document.createElement('article');
              card.className = 'crop-observation-report';
              const heading = document.createElement('strong');
              heading.textContent = new Date(`${analysis.created_at}Z`).toLocaleString('en-IN');
              const detail = document.createElement('p');
              const means = (analysis.season_summaries || []).map((item) => `${item.label}: NDVI ${item.mean_ndvi}`).join(' · ');
              detail.textContent = means || analysis.message || 'No clear satellite scenes were available.';
              card.append(heading, detail);
              container.append(card);
            });
          } catch (error) {
            status.textContent = error.message;
          }
        }

        async function loadFieldGridHistory(sampleId) {
          const container = document.querySelector('#fieldGridHistory');
          const status = document.querySelector('#fieldGridHistoryStatus');
          container.replaceChildren();
          try {
            const response = await fetch(`/api/satellite/research-fields/${encodeURIComponent(sampleId)}/observations`);
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || 'Could not load linked satellite history.');
            status.textContent = `${data.linked_observation_count.toLocaleString('en-IN')} existing observations across ${data.linked_grid_count} overlapping research grid(s).`;
            (data.observations || []).slice(0, 12).forEach((observation) => {
              const card = document.createElement('article');
              card.className = 'crop-observation-report';
              const heading = document.createElement('strong');
              heading.textContent = new Date(`${observation.observation_date}T00:00:00`).toLocaleDateString('en-IN', { year: 'numeric', month: 'long', day: 'numeric' });
              const detail = document.createElement('p');
              detail.textContent = `Average greenness (NDVI) ${Number(observation.mean_ndvi).toFixed(3)} across ${observation.grid_count} grid(s) · ${Number(observation.coverage_pct).toFixed(0)}% average usable coverage.`;
              card.append(heading, detail);
              container.append(card);
            });
            if (!data.observations?.length) {
              const empty = document.createElement('p');
              empty.textContent = 'No saved satellite observations overlap this field yet.';
              container.append(empty);
            }
            const note = document.createElement('small');
            note.textContent = data.note;
            container.append(note);
          } catch (error) {
            status.textContent = error.message;
          }
        }

        const fieldDiaryForm = document.querySelector('#fieldDiaryForm');
        const fieldDiaryStatus = document.querySelector('#fieldDiaryStatus');
        const fieldDiaryEntries = document.querySelector('#fieldDiaryEntries');
        const fieldDiaryEventLabels = {
          sowing: 'Sowing', irrigation: 'Irrigation', fertilizer: 'Fertilizer',
          manure: 'Manure / compost', harvest: 'Harvest', sale: 'Sale', other: 'Field activity'
        };
        const diaryDateInput = fieldDiaryForm.querySelector('[name="event_date"]');
        diaryDateInput.max = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);

        async function loadFieldDiary(sampleId) {
          fieldDiaryEntries.replaceChildren();
          try {
            const response = await fetch(`/api/satellite/field-diary?sample_id=${encodeURIComponent(sampleId)}`);
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || 'Could not load field activities.');
            fieldDiaryStatus.textContent = `${data.activities.length} farmer-reported activity record(s).`;
            data.activities.forEach((activity) => {
              const card = document.createElement('article');
              card.className = 'crop-observation-report';
              const heading = document.createElement('strong');
              const dateLabel = new Date(`${activity.event_date}T00:00:00`).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' });
              heading.textContent = `${fieldDiaryEventLabels[activity.event_type] || 'Field activity'} · ${dateLabel}`;
              const details = [activity.crop_type, activity.item_name, activity.quantity !== null ? `${Number(activity.quantity).toLocaleString('en-IN')} ${activity.unit}` : null, activity.sale_channel ? activity.sale_channel.replaceAll('_', ' ') : null].filter(Boolean);
              const detail = document.createElement('p');
              detail.textContent = details.join(' · ') || 'No extra details provided.';
              card.append(heading, detail);
              if (activity.note) {
                const note = document.createElement('small');
                note.textContent = activity.note;
                card.append(note);
              }
              fieldDiaryEntries.append(card);
            });
          } catch (error) {
            fieldDiaryStatus.textContent = error.message;
          }
        }

        fieldDiaryForm.addEventListener('submit', async (event) => {
          event.preventDefault();
          const sampleId = selectedWeatherMismatchCellId;
          if (!sampleId) {
            fieldDiaryStatus.textContent = 'Save or select a field before adding an activity.';
            return;
          }
          const submitButton = fieldDiaryForm.querySelector('button[type="submit"]');
          const formData = new FormData(fieldDiaryForm);
          const payload = {
            sample_id: sampleId,
            event_type: formData.get('event_type'),
            event_date: formData.get('event_date'),
            crop_type: formData.get('crop_type'),
            item_name: String(formData.get('item_name') || '').trim(),
            quantity: formData.get('quantity') || null,
            unit: formData.get('unit') || '',
            sale_channel: formData.get('sale_channel') || '',
            note: String(formData.get('note') || '').trim(),
            consent_to_research: formData.get('consent_to_research') === 'on'
          };
          submitButton.disabled = true;
          fieldDiaryStatus.textContent = 'Saving this activity…';
          try {
            const response = await fetch('/api/satellite/field-diary', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify(payload)
            });
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || 'Could not save this activity.');
            fieldDiaryForm.reset();
            fieldDiaryStatus.textContent = data.message;
            window.dispatchEvent(new CustomEvent('pidhauli:diary-saved', { detail: data }));
            await loadFieldDiary(sampleId);
          } catch (error) {
            fieldDiaryStatus.textContent = error.message;
          } finally {
            submitButton.disabled = false;
            diaryDateInput.max = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
          }
        });

        function showCustomFieldObservations(feature) {
          selectedWeatherMismatchCellId = feature.properties.sample_id;
          window.pidhauliSetSelectedField(selectedWeatherMismatchCellId);
          selectedCropObservationBoundary = null;
          document.querySelector('#weatherMismatchPanel').hidden = true;
          document.querySelector('#cropDetectionSaver').hidden = false;
          recordCustomField.hidden = true;
          document.querySelector('#cropDetectionSaverTitle').textContent = 'Saved field for crop detection';
          document.querySelector('.crop-detection-saver-copy > p').textContent = 'This saved boundary is linked to its own satellite data and can be used for crop analysis.';
          document.querySelector('#cropDetectionSaveStatus').textContent = `Selected field ${selectedWeatherMismatchCellId}.`;
          document.querySelector('#fieldResearchDetails').hidden = false;
          document.querySelector('#fieldResearchDetails').open = true;
          document.querySelector('#cropObservationSection').hidden = false;
          document.querySelector('#cropObservationContext').textContent =
            `Saved field ${selectedWeatherMismatchCellId}. Add the crop and dates you know. Leave uncertain dates blank; exact dates help compare the report with satellite and weather history.`;
          cropObservationStatus.textContent = '';
          loadCropObservations(selectedWeatherMismatchCellId);
          loadFieldAnalysisHistory(selectedWeatherMismatchCellId);
          loadFieldGridHistory(selectedWeatherMismatchCellId);
          loadFieldDiary(selectedWeatherMismatchCellId);
        }

        recordCustomField.addEventListener('click', async () => {
          if (!boundaryPoints || boundaryPoints.length < 3) return;
          const boundary = boundaryPoints.map((point) => [point.lng, point.lat]);
          recordCustomField.disabled = true;
          document.querySelector('#cropDetectionSaveStatus').textContent = 'Saving the boundary and linking available satellite history?';
          try {
            const response = await fetch('/api/satellite/research-fields', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ boundary })
            });
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || 'Could not save this field.');
            selectedWeatherMismatchCellId = data.sample_id;
            window.pidhauliSetSelectedField(data.sample_id);
            window.dispatchEvent(new CustomEvent('pidhauli:field-saved', { detail: data }));
            selectedCropObservationBoundary = null;
            recordCustomField.hidden = true;
            document.querySelector('#weatherMismatchPanel').hidden = true;
            document.querySelector('#cropDetectionSaver').hidden = false;
            document.querySelector('#cropDetectionSaverTitle').textContent = 'Field saved for crop detection';
            document.querySelector('.crop-detection-saver-copy > p').textContent = 'Your boundary is saved. We can fetch its satellite dates now; crop details can be added later.';
            document.querySelector('#cropDetectionSaveStatus').textContent = `Saved as ${data.sample_id}. Linked ${data.linked_grid_count} research grid(s) and ${data.linked_observation_count.toLocaleString('en-IN')} existing satellite observations.`;
            document.querySelector('#fieldResearchDetails').hidden = false;
            document.querySelector('#fieldResearchDetails').open = false;
            document.querySelector('#cropObservationSection').hidden = false;
            document.querySelector('#cropObservationContext').textContent =
              `Field saved. It links to ${data.linked_grid_count} research grid(s) and ${data.linked_observation_count.toLocaleString('en-IN')} existing satellite observations without duplicating them. Add the crop and dates you know.`;
            cropObservationReports.replaceChildren();
            document.querySelector('#fieldAnalysisHistory').replaceChildren();
            document.querySelector('#fieldAnalysisHistoryStatus').textContent = 'No saved analysis yet for this new boundary.';
            cropObservationStatus.textContent = `Field ${data.sample_id} is ready. Add crop-season details here when you have time.`;
            await loadCropObservations(data.sample_id);
            await loadFieldAnalysisHistory(data.sample_id);
            await loadFieldGridHistory(data.sample_id);
            await loadFieldDiary(data.sample_id);
            loadCustomResearchFields();
            document.querySelector('#cropDetectionSaver').scrollIntoView({ behavior: 'smooth', block: 'center' });
          } catch (error) {
            document.querySelector('#cropDetectionSaveStatus').textContent = error.message;
          } finally {
            recordCustomField.disabled = false;
          }
        });

        cropObservationForm.addEventListener('submit', async (event) => {
          event.preventDefault();
          if (!selectedWeatherMismatchCellId && !selectedCropObservationBoundary) {
            cropObservationStatus.textContent = 'Select a grid or a saved field, or draw a new field boundary first.';
            return;
          }
          const submitButton = cropObservationForm.querySelector('button[type="submit"]');
          const formData = new FormData(cropObservationForm);
          const optionalNumber = (name) => formData.get(name) ? Number(formData.get(name)) : null;
          const yieldInput = formData.get('yield_quintal_per_hectare');
          const contactPhone = String(formData.get('contact_phone') || '').trim();
          const saleFieldNames = [
            'sale_date', 'price_per_kg', 'quantity_quintal', 'sale_channel', 'market_name',
            'stored_before_sale', 'storage_cost_per_quintal', 'transport_cost_per_quintal'
          ];
          const hasSaleReport = saleFieldNames.some((name) => String(formData.get(name) || '').trim());
          const payload = {
            ...(selectedWeatherMismatchCellId ? { sample_id: selectedWeatherMismatchCellId } : { boundary: selectedCropObservationBoundary }),
            crop_type: formData.get('crop_type'),
            crop_season: formData.get('crop_season') || 'unknown',
            crop_year: Number(formData.get('crop_year')),
            sowing_date: formData.get('sowing_date') || null,
            harvest_date: formData.get('harvest_date') || null,
            yield_quintal_per_hectare: yieldInput ? Number(yieldInput) : null,
            irrigation: formData.get('irrigation'),
            evidence_type: formData.get('evidence_type'),
            note: formData.get('note'),
            contact_phone: contactPhone,
            contact_consent: formData.get('contact_consent') === 'on'
          };
          if (hasSaleReport) {
            payload.sale_report = {
              sale_date: formData.get('sale_date'),
              crop_season: formData.get('crop_season') || 'unknown',
              price_per_kg: optionalNumber('price_per_kg'),
              quantity_quintal: optionalNumber('quantity_quintal'),
              sale_channel: formData.get('sale_channel'),
              market_name: formData.get('market_name'),
              stored_before_sale: formData.get('stored_before_sale'),
              storage_cost_per_quintal: optionalNumber('storage_cost_per_quintal'),
              transport_cost_per_quintal: optionalNumber('transport_cost_per_quintal')
            };
          }
          submitButton.disabled = true;
          cropObservationStatus.textContent = 'Saving this crop-season report…';
          try {
            const response = await fetch('/api/satellite/crop-observations', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify(payload)
            });
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || 'Could not save this observation.');
            cropObservationForm.reset();
            selectedWeatherMismatchCellId = data.sample_id;
            window.pidhauliSetSelectedField(selectedWeatherMismatchCellId);
            selectedCropObservationBoundary = null;
            cropObservationStatus.textContent = data.message;
            await loadCropObservations(selectedWeatherMismatchCellId);
            await loadFieldAnalysisHistory(selectedWeatherMismatchCellId);
            loadCustomResearchFields();
          } catch (error) {
            cropObservationStatus.textContent = error.message;
          } finally {
            submitButton.disabled = false;
          }
        });
