        const farmLabelStatus = document.querySelector('#farmLabelStatus');
        const farmLandLabel = document.querySelector('#farmLandLabel');
        const farmLandNote = document.querySelector('#farmLandNote');
        const farmSimilarResults = document.querySelector('#farmSimilarResults');
        const farmLabelLayers = L.layerGroup().addTo(map);
        let similarCellLayers = L.layerGroup().addTo(map);

        const showSimilarCells = (matches) => {
          map.removeLayer(similarCellLayers);
          similarCellLayers = L.layerGroup().addTo(map);
          farmSimilarResults.replaceChildren();
          farmSimilarResults.hidden = matches.length === 0;
          matches.forEach((match, index) => {
            const point = [match.center[1], match.center[0]];
            const marker = L.circleMarker(point, {
              radius: 7,
              color: '#13241c',
              weight: 2,
              fillColor: '#e0b65e',
              fillOpacity: 0.9
            }).bindPopup(`${match.sample_id} · ${match.similarity_pct}% similar`)
              .addTo(similarCellLayers);
            const row = document.createElement('button');
            row.type = 'button';
            row.className = 'farm-match-row';
            row.textContent = `${index + 1}. ${match.sample_id} · ${match.similarity_pct}% · cropland ${match.cropland_pct}% · built-up ${match.built_up_pct}%`;
            row.addEventListener('click', () => {
              map.setView(point, Math.max(map.getZoom(), 15));
              marker.openPopup();
            });
            farmSimilarResults.append(row);
          });
        };

        const loadFarmLabels = async () => {
          try {
            const response = await fetch('/api/farm-labels');
            if (!response.ok) throw new Error('Could not load saved labels.');
            const data = await response.json();
            (data.labels || []).forEach((label) => {
              if (!Array.isArray(label.boundary)) return;
              L.polygon(label.boundary.map(([lng, lat]) => [lat, lng]), {
                color: label.label === 'farm' ? '#8dd67c' : '#e28e76',
                weight: 2,
                fillOpacity: 0.16
              }).bindPopup(`${label.label === 'farm' ? 'Mapped farm land' : 'Mapped non-farm land'} · ${label.created_at}`)
                .addTo(farmLabelLayers);
            });
            farmLabelStatus.textContent = `${(data.labels || []).length} saved land label(s). Draw and finish another boundary to add a reference.`;
          } catch (error) {
            farmLabelStatus.textContent = error.message;
          }
        };

        document.querySelector('#saveFarmLabel').addEventListener('click', async (event) => {
          const button = event.currentTarget;
          if (boundaryPoints.length < 3 || drawingBoundary) {
            farmLabelStatus.textContent = 'Draw and finish the land boundary before saving.';
            return;
          }
          button.disabled = true;
          button.textContent = 'Saving label…';
          farmLabelStatus.textContent = 'Saving the mapped boundary and comparing satellite characteristics…';
          farmSimilarResults.hidden = true;
          try {
            const boundary = boundaryPoints.map(({ lng, lat }) => [lng, lat]);
            const areaHectares = Number(document.querySelector('#areaHectares').textContent.replaceAll(',', '')) || 0;
            const response = await fetch('/api/farm-labels', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({
                boundary,
                label: farmLandLabel.value,
                area_hectares: areaHectares,
                notes: farmLandNote.value.trim()
              })
            });
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || 'Could not save this label.');
            L.polygon(boundary.map(([lng, lat]) => [lat, lng]), {
              color: data.label === 'farm' ? '#8dd67c' : '#e28e76',
              weight: 2,
              fillOpacity: 0.16
            }).bindPopup(data.label === 'farm' ? 'Mapped farm land' : 'Mapped non-farm land').addTo(farmLabelLayers);
            showSimilarCells(data.matches || []);
            farmLabelStatus.textContent = data.message + (data.reference_cells?.length
              ? ` Reference grid cells: ${data.reference_cells.length}.`
              : ' This boundary did not cover any of the 200 historical grid cells, so no grid analogs could be ranked.');
            farmLandNote.value = '';
          } catch (error) {
            farmLabelStatus.textContent = error.message;
          } finally {
            button.textContent = 'Save land label & find similar';
            button.disabled = boundaryPoints.length < 3 || drawingBoundary;
          }
        });

        loadFarmLabels();
