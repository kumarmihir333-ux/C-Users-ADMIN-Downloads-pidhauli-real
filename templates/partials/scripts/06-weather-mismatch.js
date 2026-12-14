        const weatherMismatchButton = document.querySelector('#toggleWeatherMismatch');
        const weatherMismatchPanel = document.querySelector('#weatherMismatchPanel');
        const weatherMismatchTitle = document.querySelector('#weatherMismatchTitle');
        const weatherMismatchSummary = document.querySelector('#weatherMismatchSummary');
        const weatherMismatchEvents = document.querySelector('#weatherMismatchEvents');
        let weatherMismatchLayer = null;
        let weatherMismatchLegend = null;
        let selectedWeatherMismatchCellId = null;
        let selectedCropObservationBoundary = null;
        let customResearchFieldsLayer = null;

        const monthName = (month) => new Date(2000, month - 1, 1)
          .toLocaleDateString('en-IN', { month: 'long' });

        const renderMismatchDetails = (feature) => {
          const properties = feature.properties;
          selectedWeatherMismatchCellId = properties.sample_id;
          window.pidhauliSetSelectedField(selectedWeatherMismatchCellId);
          selectedCropObservationBoundary = null;
          weatherMismatchPanel.hidden = false;
          weatherMismatchTitle.textContent = `${properties.sample_id} · ${properties.district}`;
          weatherMismatchSummary.textContent =
            `${properties.low_greenness_events} unusually low and ${properties.high_greenness_events} unusually high greenness months across ${properties.matched_months} weather analog comparisons. Select a month below to inspect its reference periods.`;
          weatherMismatchEvents.replaceChildren();
          document.querySelector('#cropObservationSection').hidden = false;
          document.querySelector('#fieldResearchDetails').hidden = false;
          document.querySelector('#fieldResearchDetails').open = true;
          document.querySelector('#cropObservationContext').textContent = 'Pidhauli is starting with Begusarai maize; reports of other crops are welcome. Choose the season and actual sowing/harvest months if known. Records are farmer-reported until checked; do not enter names or contact details.';
          document.querySelector('#cropObservationStatus').textContent = '';
          loadCropObservations(selectedWeatherMismatchCellId);
          loadFieldAnalysisHistory(selectedWeatherMismatchCellId);
          loadFieldDiary(selectedWeatherMismatchCellId);
          const events = properties.events || [];
          if (!events.length) {
            const empty = document.createElement('p');
            empty.textContent = properties.matched_months
              ? 'No month crossed the anomaly threshold in the available record.'
              : 'There were not enough comparable weather periods for this cell.';
            weatherMismatchEvents.append(empty);
            return;
          }
          events.forEach((event) => {
            const card = document.createElement('article');
            card.className = event.difference < 0 ? 'weather-mismatch-event is-low' : 'weather-mismatch-event is-high';
            const heading = document.createElement('strong');
            heading.textContent = `${monthName(event.month)} ${event.year} · ${event.difference > 0 ? '+' : ''}${event.difference.toFixed(3)} NDVI vs analog`;
            const context = document.createElement('p');
            context.textContent = `Observed NDVI ${event.observed_ndvi} (cell anomaly ${event.observed_anomaly > 0 ? '+' : ''}${event.observed_anomaly}); similar-weather analog mean ${event.analog_ndvi_anomaly > 0 ? '+' : ''}${event.analog_ndvi_anomaly}. Rain anomaly ${event.rain_z > 0 ? '+' : ''}${event.rain_z} SD, temperature anomaly ${event.temp_z > 0 ? '+' : ''}${event.temp_z} SD. ${event.analog_count} periods matched.`;
            const references = document.createElement('small');
            references.textContent = `Reference years: ${(event.analogs || []).map((item) => `${item.year} (NDVI anomaly ${item.ndvi_anomaly > 0 ? '+' : ''}${item.ndvi_anomaly})`).join(' · ')}`;
            card.append(heading, context, references);
            weatherMismatchEvents.append(card);
          });
        };

        const loadCustomResearchFields = async () => {
          try {
            const response = await fetch('/api/satellite/research-fields');
            const collection = await response.json();
            if (!response.ok) return;
            if (customResearchFieldsLayer) map.removeLayer(customResearchFieldsLayer);
            customResearchFieldsLayer = L.geoJSON(collection, {
              style: { color: '#d9e7a4', weight: 2, fillColor: '#a7c76a', fillOpacity: 0.2 },
              onEachFeature: (feature, layer) => {
                const properties = feature.properties || {};
                layer.bindTooltip(`${properties.sample_id} · ${Number(properties.linked_observation_count || 0).toLocaleString('en-IN')} linked satellite observations · ${properties.report_count || 0} crop report(s)`);
                layer.on('click', () => showCustomFieldObservations(feature));
              }
            }).addTo(map);
          } catch (_) { /* Saved user fields are optional when offline. */ }
        };

        loadCustomResearchFields();

        const makeMismatchLayer = (collection) => L.geoJSON(collection, {
          style: (feature) => {
            const rate = feature.properties.low_greenness_rate || 0;
            const hasComparisons = feature.properties.matched_months > 0;
            return {
              color: !hasComparisons ? '#414b45' : rate >= 0.2 ? '#7d2924' : rate > 0 ? '#a96232' : '#667269',
              weight: 1,
              fillColor: !hasComparisons ? '#68736b' : rate >= 0.2 ? '#e26a54' : rate > 0 ? '#e7ad52' : '#aab6a4',
              fillOpacity: !hasComparisons ? 0.08 : rate > 0 ? Math.min(0.78, 0.25 + rate) : 0.12
            };
          },
          onEachFeature: (feature, layer) => {
            const properties = feature.properties;
            layer.bindTooltip(`${properties.sample_id} · ${properties.low_greenness_events} low-greenness month(s)`);
            layer.on('click', () => renderMismatchDetails(feature));
          }
        });

        const addMismatchLegend = () => {
          if (weatherMismatchLegend) return;
          weatherMismatchLegend = L.control({ position: 'bottomright' });
          weatherMismatchLegend.onAdd = () => {
            const element = L.DomUtil.create('div', 'weather-mismatch-legend');
            element.innerHTML = '<strong>Low greenness vs weather analogs</strong><span><i class="mismatch-low"></i> Frequent lower NDVI</span><span><i class="mismatch-mid"></i> Occasional lower NDVI</span><span><i class="mismatch-none"></i> No repeated low signal</span><span><i class="mismatch-na"></i> Insufficient matches</span>';
            L.DomEvent.disableClickPropagation(element);
            return element;
          };
          weatherMismatchLegend.addTo(map);
        };

        weatherMismatchButton.addEventListener('click', async () => {
          if (!weatherMismatchLayer) {
            weatherMismatchButton.disabled = true;
            weatherMismatchButton.textContent = 'Comparing historical weather…';
            mapStatus.textContent = 'Matching each month to similar-weather periods from other years and locations…';
            try {
              const response = await fetch('/api/satellite/weather-mismatch');
              const collection = await response.json();
              if (!response.ok) throw new Error(collection.error || 'Historical comparisons are unavailable.');
              window.dispatchEvent(new CustomEvent('pidhauli:weather-ready'));
              weatherMismatchLayer = makeMismatchLayer(collection);
              weatherMismatchLayer.addTo(map);
              addMismatchLegend();
              const bounds = weatherMismatchLayer.getBounds();
              if (bounds.isValid()) map.fitBounds(bounds, { padding: [24, 24], maxZoom: 11 });
              const summary = collection.summary || {};
              const lowCount = (collection.features || []).reduce(
                (total, feature) => total + (feature.properties.low_greenness_events || 0), 0
              );
              weatherMismatchSummary.textContent =
                `${summary.cells_with_analogs || 0} cells compared · ${lowCount} lower-greenness flags. Colors show the share of matched months with NDVI at least 0.15 below the similar-weather reference.`;
              weatherMismatchTitle.textContent = 'When weather doesn’t explain greenness';
              weatherMismatchEvents.replaceChildren();
              weatherMismatchPanel.hidden = false;
              document.querySelector('#cropObservationSection').hidden = true;
              document.querySelector('#fieldResearchDetails').hidden = true;
              weatherMismatchButton.textContent = 'Hide weather mismatches';
              mapStatus.textContent = 'Click a grid cell to inspect its historical weather analogs.';
            } catch (error) {
              mapStatus.textContent = error.message;
              weatherMismatchButton.textContent = 'Retry weather comparison';
            } finally {
              weatherMismatchButton.disabled = false;
            }
            return;
          }

          if (map.hasLayer(weatherMismatchLayer)) {
            map.removeLayer(weatherMismatchLayer);
            weatherMismatchButton.textContent = 'Show weather mismatches';
            weatherMismatchPanel.hidden = true;
            if (weatherMismatchLegend) map.removeControl(weatherMismatchLegend);
            weatherMismatchLegend = null;
          } else {
            weatherMismatchLayer.addTo(map);
            addMismatchLegend();
            const bounds = weatherMismatchLayer.getBounds();
            if (bounds.isValid()) map.fitBounds(bounds, { padding: [24, 24], maxZoom: 11 });
            weatherMismatchButton.textContent = 'Hide weather mismatches';
            weatherMismatchPanel.hidden = false;
          }
        });
