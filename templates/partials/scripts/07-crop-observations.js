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
        document.querySelectorAll('.crop-month').forEach((select) => {
          cropMonths.forEach((month, index) => {
            const option = document.createElement('option');
            option.value = String(index + 1);
            option.textContent = month;
            select.append(option);
          });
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
              title.textContent = `${report.crop_type[0].toUpperCase()}${report.crop_type.slice(1)} · ${report.crop_year}`;
              const timings = [
                report.sowing_month ? `sown ${cropMonths[report.sowing_month - 1]}` : null,
                report.harvest_month ? `harvested ${cropMonths[report.harvest_month - 1]}` : null,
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

        function showCustomFieldObservations(feature) {
          selectedWeatherMismatchCellId = feature.properties.sample_id;
          window.pidhauliSetSelectedField(selectedWeatherMismatchCellId);
          selectedCropObservationBoundary = null;
          document.querySelector('#weatherMismatchPanel').hidden = true;
          document.querySelector('#fieldResearchDetails').hidden = false;
          document.querySelector('#fieldResearchDetails').open = true;
          document.querySelector('#cropObservationSection').hidden = false;
          document.querySelector('#cropObservationContext').textContent =
            `Saved field ${selectedWeatherMismatchCellId}. Crop reports and future satellite analyses will be kept with this boundary.`;
          cropObservationStatus.textContent = '';
          loadCropObservations(selectedWeatherMismatchCellId);
          loadFieldAnalysisHistory(selectedWeatherMismatchCellId);
          loadFieldGridHistory(selectedWeatherMismatchCellId);
        }

        recordCustomField.addEventListener('click', async () => {
          if (!boundaryPoints || boundaryPoints.length < 3) return;
          const boundary = boundaryPoints.map((point) => [point.lng, point.lat]);
          recordCustomField.disabled = true;
          cropObservationStatus.textContent = 'Saving your field and connecting its existing satellite history…';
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
            selectedCropObservationBoundary = null;
            recordCustomField.hidden = true;
            document.querySelector('#weatherMismatchPanel').hidden = true;
            document.querySelector('#fieldResearchDetails').hidden = false;
            document.querySelector('#fieldResearchDetails').open = true;
            document.querySelector('#cropObservationSection').hidden = false;
            document.querySelector('#cropObservationContext').textContent =
              `Field saved. It overlaps ${data.linked_grid_count} research grid(s) with ${data.linked_observation_count.toLocaleString('en-IN')} existing satellite observations. These records are linked, not duplicated.`;
            cropObservationReports.replaceChildren();
            document.querySelector('#fieldAnalysisHistory').replaceChildren();
            document.querySelector('#fieldAnalysisHistoryStatus').textContent = 'No saved analysis yet for this new boundary.';
            cropObservationStatus.textContent = `Your field is saved as ${data.sample_id}. You can add crop-season details now or later.`;
            await loadCropObservations(data.sample_id);
            await loadFieldAnalysisHistory(data.sample_id);
            await loadFieldGridHistory(data.sample_id);
            loadCustomResearchFields();
            document.querySelector('#cropObservationSection').scrollIntoView({ behavior: 'smooth', block: 'start' });
          } catch (error) {
            cropObservationStatus.textContent = error.message;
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
          const monthValue = (name) => formData.get(name) ? Number(formData.get(name)) : null;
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
            crop_year: Number(formData.get('crop_year')),
            sowing_month: monthValue('sowing_month'),
            harvest_month: monthValue('harvest_month'),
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
