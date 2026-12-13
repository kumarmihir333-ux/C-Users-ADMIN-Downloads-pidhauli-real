        const cropObservationForm = document.querySelector('#cropObservationForm');
        const cropObservationStatus = document.querySelector('#cropObservationStatus');
        const cropObservationReports = document.querySelector('#cropObservationReports');
        const cropYearSelect = document.querySelector('#cropObservationYear');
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
            cropObservationStatus.textContent = `${data.report_count} user-reported crop observation(s) for this grid.`;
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

        cropObservationForm.addEventListener('submit', async (event) => {
          event.preventDefault();
          if (!selectedWeatherMismatchCellId) {
            cropObservationStatus.textContent = 'Select a grid cell on the map first.';
            return;
          }
          const submitButton = cropObservationForm.querySelector('button[type="submit"]');
          const formData = new FormData(cropObservationForm);
          const monthValue = (name) => formData.get(name) ? Number(formData.get(name)) : null;
          const yieldInput = formData.get('yield_quintal_per_hectare');
          const payload = {
            sample_id: selectedWeatherMismatchCellId,
            crop_type: formData.get('crop_type'),
            crop_year: Number(formData.get('crop_year')),
            sowing_month: monthValue('sowing_month'),
            harvest_month: monthValue('harvest_month'),
            yield_quintal_per_hectare: yieldInput ? Number(yieldInput) : null,
            irrigation: formData.get('irrigation'),
            evidence_type: formData.get('evidence_type'),
            note: formData.get('note')
          };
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
            cropObservationStatus.textContent = data.message;
            await loadCropObservations(selectedWeatherMismatchCellId);
          } catch (error) {
            cropObservationStatus.textContent = error.message;
          } finally {
            submitButton.disabled = false;
          }
        });
