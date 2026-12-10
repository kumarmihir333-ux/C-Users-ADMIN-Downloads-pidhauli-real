        const samplePackStorageKey = 'pidhauli.satellite-sample.v1';
        const sampleDistrict = document.querySelector('#sampleDistrict');
        const sampleCrop = document.querySelector('#sampleCrop');
        const exportSamplePack = document.querySelector('#exportSamplePack');
        const clearSamplePack = document.querySelector('#clearSamplePack');
        const samplePackStatus = document.querySelector('#samplePackStatus');
        const maxBrowserSampleFields = 50;
        let sampleFields = [];
        let samplePackReadError = null;

        const updateSamplePackControls = () => {
          const count = sampleFields.length;
          exportSamplePack.disabled = count === 0;
          clearSamplePack.disabled = count === 0;
          document.querySelector('#addSampleField').disabled =
            Boolean(samplePackReadError) || checkSatellite.disabled || count >= maxBrowserSampleFields;
          if (samplePackReadError) {
            exportSamplePack.disabled = true;
            clearSamplePack.disabled = true;
            samplePackStatus.textContent = samplePackReadError;
            return;
          }
          samplePackStatus.textContent = count
            ? `${count} field sample${count === 1 ? '' : 's'} stored only in this browser.`
            : 'No sample fields saved in this browser.';
        };

        try {
          const storedSampleFields = localStorage.getItem(samplePackStorageKey);
          if (storedSampleFields) {
            const parsedSampleFields = JSON.parse(storedSampleFields);
            if (
              !Array.isArray(parsedSampleFields)
              || parsedSampleFields.length > maxBrowserSampleFields
              || parsedSampleFields.some((feature) => (
                !feature
                || feature.type !== 'Feature'
                || typeof feature.id !== 'string'
                || !feature.properties
                || !feature.geometry
              ))
            ) {
              throw new Error('Stored sample pack is not a valid field list.');
            }
            sampleFields = parsedSampleFields;
          }
        } catch (error) {
          samplePackReadError = `Could not read the browser sample pack: ${error.message}`;
        }
        updateSamplePackControls();

        document.querySelector('#addSampleField').addEventListener('click', () => {
          if (samplePackReadError) {
            samplePackStatus.textContent = samplePackReadError;
            return;
          }
          if (checkSatellite.disabled || boundaryPoints.length < 3) {
            samplePackStatus.textContent = 'Finish mapping a field boundary before adding it.';
            return;
          }
          if (sampleFields.length >= maxBrowserSampleFields) {
            samplePackStatus.textContent = `A sample pack can contain at most ${maxBrowserSampleFields} fields.`;
            return;
          }

          const district = sampleDistrict.value;
          const cropLabel = sampleCrop.value;
          const ring = boundaryPoints.map((point) => [point.lng, point.lat]);
          const firstPoint = ring[0];
          const lastPoint = ring[ring.length - 1];
          if (firstPoint[0] !== lastPoint[0] || firstPoint[1] !== lastPoint[1]) {
            ring.push([...firstPoint]);
          }
          const districtCode = district === 'Begusarai' ? 'BEG' : 'PAT';
          const cropCode = cropLabel.toUpperCase().slice(0, 3);
          const sequence = String(sampleFields.length + 1).padStart(3, '0');
          const uniqueSuffix = window.crypto && typeof window.crypto.randomUUID === 'function'
            ? window.crypto.randomUUID().slice(0, 8)
            : `${Date.now()}-${sequence}`;
          const sampleId = `${districtCode}-${cropCode}-${new Date().toISOString().slice(0, 10)}-${uniqueSuffix}`;
          const nextSampleFields = [...sampleFields, {
            type: 'Feature',
            id: sampleId,
            properties: {
              sample_id: sampleId,
              district,
              crop_label: cropLabel,
              mapped_at: new Date().toISOString()
            },
            geometry: {
              type: 'Polygon',
              coordinates: [ring]
            }
          }];

          try {
            localStorage.setItem(samplePackStorageKey, JSON.stringify(nextSampleFields));
          } catch (error) {
            samplePackStatus.textContent = `Could not save this sample in the browser: ${error.message}`;
            return;
          }
          sampleFields = nextSampleFields;
          updateSamplePackControls();
        });

        exportSamplePack.addEventListener('click', () => {
          if (!sampleFields.length) return;
          const pack = {
            type: 'FeatureCollection',
            name: 'Pidhauli Begusarai-Patna satellite field sample',
            features: sampleFields
          };
          const blob = new Blob([JSON.stringify(pack, null, 2)], {
            type: 'application/geo+json;charset=utf-8'
          });
          const url = URL.createObjectURL(blob);
          const link = document.createElement('a');
          link.href = url;
          link.download = `pidhauli-satellite-samples-${new Date().toISOString().slice(0, 10)}.geojson`;
          document.body.append(link);
          link.click();
          link.remove();
          setTimeout(() => URL.revokeObjectURL(url), 1000);
          samplePackStatus.textContent = `Exported ${sampleFields.length} field sample${sampleFields.length === 1 ? '' : 's'}.`;
        });

        clearSamplePack.addEventListener('click', () => {
          if (!sampleFields.length || !window.confirm('Clear all field samples stored in this browser?')) return;
          try {
            localStorage.removeItem(samplePackStorageKey);
          } catch (error) {
            samplePackStatus.textContent = `Could not clear the browser sample pack: ${error.message}`;
            return;
          }
          sampleFields = [];
          updateSamplePackControls();
        });
