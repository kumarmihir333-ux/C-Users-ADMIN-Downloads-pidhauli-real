
      const state = {
        latestSeasonalResult: null
      };

      async function loadData() {
        fetch('/api/weather')
          .then(async (response) => {
            if (!response.ok) throw new Error('Weather service returned an error');
            return response.json();
          })
          .then(renderWeather)
          .catch((error) => {
            console.error('Weather data could not be loaded:', error);
            document.querySelector('#weatherCondition').textContent = 'Unavailable';
            document.querySelector('#weatherHumidity').textContent = '—';
            document.querySelector('#weatherWind').textContent = '—';
            document.querySelector('#weatherState').textContent = 'Weather service unavailable';
            document.querySelector('#forecast').textContent = 'Forecast unavailable';
          });

        const marketsResponse = await fetch('/api/markets');
        if (!marketsResponse.ok) throw new Error('Market locations could not be loaded');
        const marketData = await marketsResponse.json();
        renderMapMarkets(marketData);
      }

      function renderWeather(data) {
        const current = data.current || {};
        const forecast = data.forecast || [];

        document.querySelector('#weatherTemp').textContent = `${Math.round(current.temp || 0)}°`;
        document.querySelector('#weatherCondition').textContent = current.description || 'Unavailable';
        document.querySelector('#weatherHumidity').textContent = `${current.humidity || 0}%`;
        document.querySelector('#weatherWind').textContent = `${Math.round(current.windSpeed || 0)} km/h`;
        document.querySelector('#weatherIcon').textContent = weatherIcon(current.iconCode || 800);
        document.querySelector('#weatherState').textContent = `OpenWeather · updated ${new Date((current.time || Date.now() / 1000) * 1000).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })}`;

        document.querySelector('#forecast').innerHTML = forecast.map((day) => `
          <div class="forecast-day">
            ${new Date(`${day.date}T12:00:00`).toLocaleDateString('en-IN', { weekday: 'short' })}
            <span class="ficon" aria-hidden="true">${weatherIcon(day.iconCode)}</span>
            <b>${Math.round(day.max)}° / ${Math.round(day.min)}°</b>
            <small>${day.description}</small>
          </div>
        `).join('');
      }

      function weatherIcon(code) {
        if (code < 300) return 'ϟ';
        if (code < 600) return '☂';
        if (code < 700) return '❄';
        if (code === 800) return '☀';
        return '☁';
      }

      function toast(msg) {
        const el = document.querySelector('#toast');
        el.textContent = msg;
        el.classList.add('show');
        clearTimeout(window.toastTimer);
        window.toastTimer = setTimeout(() => el.classList.remove('show'), 2600);
      }

      document.querySelector('#refreshWeather').addEventListener('click', () => {
        fetch('/api/weather').then(res => res.json()).then(renderWeather).catch(() => toast('Weather service unavailable'));
      });

      function renderMapMarkets(markets) {
        if (!window.L) return;
        const dairyCenter = [25.5302806, 85.9195789];
  
