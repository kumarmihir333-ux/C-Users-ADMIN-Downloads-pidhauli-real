      (() => {
        const button = document.querySelector('#screenSelectedFieldCrop');
        const result = document.querySelector('#fieldCropScreenResult');

        window.addEventListener('pidhauli:field-selected', () => {
          result.hidden = true;
          result.replaceChildren();
        });

        const addLine = (tag, text, className = '') => {
          const element = document.createElement(tag);
          element.textContent = text;
          if (className) element.className = className;
          result.append(element);
          return element;
        };

        button.addEventListener('click', async () => {
          const sampleId = selectedWeatherMismatchCellId;
          if (!sampleId) {
            result.hidden = false;
            result.replaceChildren();
            addLine('p', 'Save this field boundary first so the seasonal view is attached to the right field.');
            return;
          }

          button.disabled = true;
          result.hidden = false;
          result.replaceChildren();
          addLine('p', 'Checking this field’s saved Sentinel-2 history…', 'screen-loading');
          try {
            const response = await fetch('/api/satellite/field-crop-screen', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ sample_id: sampleId })
            });
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || 'Could not screen this field.');

            result.replaceChildren();
            const isCandidate = data.status === 'candidate_pattern';
            addLine('strong', isCandidate
              ? 'A winter-crop pattern is possible · not a crop identification'
              : data.status === 'insufficient_data'
                ? 'Not enough clear history to screen this field yet'
                : 'No clear winter green-up pattern in the available history');
            addLine('p', data.interpretation);
            if (isCandidate) {
              const cropNames = (data.candidate_crops || []).map((crop) => ({
                wheat: 'wheat', maize: 'maize', mustard: 'mustard', lentil: 'lentil', potato: 'potato',
                'other rabi crops': 'other Rabi crops'
              }[crop] || crop));
              addLine('p', `Possible crops to ask about: ${cropNames.join(', ')}. The satellite curve cannot choose between them.`);
            }
            if (data.winter_rise_ndvi !== null && data.spring_decline_ndvi !== null) {
              const monthNames = ['', 'January', 'February', 'March'];
              addLine('p', `Greenness rose ${data.winter_rise_ndvi > 0 ? '+' : ''}${data.winter_rise_ndvi} NDVI from November–December to the ${monthNames[data.winter_peak_month] || 'winter'} peak, then changed ${data.spring_decline_ndvi > 0 ? '−' : '+'}${Math.abs(data.spring_decline_ndvi).toFixed(3)} by April–May.`, 'screen-metrics');
            }
            const spatialCoverage = Object.values(data.monthly_spatial_coverage_pct || {});
            const meanSpatialCoverage = spatialCoverage.length
              ? (spatialCoverage.reduce((sum, value) => sum + Number(value || 0), 0) / spatialCoverage.length).toFixed(0)
              : '0';
            addLine('small', `Historical years: ${data.years}; usable field-month estimates: ${data.field_month_observation_count}; overlapping research grids: ${data.overlapping_grid_count}; mean area represented in monthly estimates: ${meanSpatialCoverage}%. Grid values are weighted by overlap area and are not measurements from inside the boundary alone.`);
            await loadFieldAnalysisHistory(data.sample_id);
            button.textContent = 'Screen this field again';
          } catch (error) {
            result.replaceChildren();
            addLine('p', error.message);
          } finally {
            button.disabled = false;
          }
        });
      })();
