/* =========================
   LİMAN GÜNLÜĞÜ TR - UYGULAMA MANTIĞI
   ========================= */

(function() {
  'use strict';

  /* =========================
     MODAL & INTERACTION LOGIC
     ========================= */

  function openModal(id) {
    const modal = document.getElementById(id);
    if (!modal) return;
    modal.classList.add('open');
    modal.setAttribute('aria-hidden', 'false');
    document.body.style.overflow = 'hidden';
    const closeBtn = modal.querySelector('.modal-close');
    if (closeBtn) closeBtn.focus();
  }

  function closeModal(modal) {
    modal.classList.remove('open');
    modal.setAttribute('aria-hidden', 'true');
    document.body.style.overflow = '';
  }

  function closeAllModals() {
    document.querySelectorAll('.modal.open').forEach(closeModal);
  }

  // Status kartları -> modal bağlantısı
  document.querySelectorAll('.status-card[data-modal]').forEach(card => {
    card.addEventListener('click', (e) => {
      if (e.target.closest('a')) return;
      const modalId = card.dataset.modal;
      openModal(modalId);
    });
    card.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        const modalId = card.dataset.modal;
        openModal(modalId);
      }
    });
    card.setAttribute('tabindex', '0');
    card.setAttribute('role', 'button');
    card.setAttribute('aria-label', `${card.querySelector('.lbl')?.textContent} detaylarını aç`);
  });

  document.querySelectorAll('.modal-close').forEach(btn => {
    btn.addEventListener('click', () => closeModal(btn.closest('.modal')));
  });

  document.querySelectorAll('.modal-backdrop').forEach(backdrop => {
    backdrop.addEventListener('click', () => closeModal(backdrop.closest('.modal')));
  });

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') closeAllModals();
  });

  // Modal focus trap
  document.querySelectorAll('.modal').forEach(modal => {
    modal.addEventListener('keydown', (e) => {
      if (e.key === 'Tab') {
        const focusable = modal.querySelectorAll('button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])');
        const first = focusable[0];
        const last = focusable[focusable.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault(); last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault(); first.focus();
        }
      }
    });
  });

  /* =========================
     HARİTA / TABLO FİLTRELEME
     ========================= */
  document.querySelectorAll('.chip').forEach(chip => {
    chip.addEventListener('click', () => {
      document.querySelectorAll('.chip').forEach(c => c.classList.remove('on'));
      chip.classList.add('on');
      const filter = chip.dataset.filter;
      document.querySelectorAll('.ship-table tbody tr').forEach(row => {
        if (filter === 'all') {
          row.style.display = '';
          row.style.animation = 'fadeInRow 0.3s ease';
        } else {
          const match = row.dataset.type === filter || row.dataset.status === filter;
          row.style.display = match ? '' : 'none';
          if (match) row.style.animation = 'fadeInRow 0.3s ease';
        }
      });
    });
  });

  /* =========================
     SMOOTH SCROLL NAV
     ========================= */
  document.querySelectorAll('.main-nav a, .quick-links a, .btn-secondary').forEach(link => {
    link.addEventListener('click', (e) => {
      const href = link.getAttribute('href');
      if (href && href.startsWith('#')) {
        e.preventDefault();
        const target = document.querySelector(href);
        if (target) {
          const headerHeight = document.querySelector('.site-header').offsetHeight;
          const targetPos = target.getBoundingClientRect().top + window.scrollY - headerHeight - 16;
          window.scrollTo({ top: targetPos, behavior: 'smooth' });
          document.getElementById('nav-toggle').checked = false;
        }
      }
    });
  });

  /* =========================
     SCROLL REVEAL ANIMATION
     ========================= */
  const observer = new IntersectionObserver((entries) => {
    entries.forEach(entry => {
      if (entry.isIntersecting) {
        entry.target.classList.add('visible');
        observer.unobserve(entry.target);
      }
    });
  }, { threshold: 0.1, rootMargin: '0px 0px -50px 0px' });

  document.querySelectorAll('.card, .news-card, section > h2, .about, .map, .table-wrap, .map-section, .prep-stats').forEach(el => {
    el.classList.add('reveal');
    observer.observe(el);
  });

  /* =========================
     MOBILE MENU TOGGLE
     ========================= */
  const navToggle = document.getElementById('nav-toggle');
  if (navToggle) {
    navToggle.addEventListener('change', () => {
      document.body.style.overflow = navToggle.checked ? 'hidden' : '';
    });
  }

  /* =========================
     GEMİ VURGULAMA (TABLODAN HARİTAYA)
     ========================= */
  window.highlightShip = function(shipName) {
    // Modal'ı kapat
    closeAllModals();
    // Harita section'a scroll
    const mapSection = document.getElementById('harita');
    if (mapSection) {
      const headerHeight = document.querySelector('.site-header').offsetHeight;
      const targetPos = mapSection.getBoundingClientRect().top + window.scrollY - headerHeight - 16;
      window.scrollTo({ top: targetPos, behavior: 'smooth' });
    }
    // Haritada ilgili marker'ı bul ve popup aç
    if (window.limanMap && window.limanMarkers) {
      const marker = window.limanMarkers.find(m => m.ship.ad === shipName);
      if (marker) {
        marker.marker.openPopup();
        window.limanMap.setView(marker.marker.getLatLng(), 12, { animate: true });
      }
    }
    // Tabloda vurgula
    document.querySelectorAll('.ship-table tbody tr').forEach(row => {
      if (row.textContent.includes(shipName)) {
        row.classList.add('highlighted');
        setTimeout(() => row.classList.remove('highlighted'), 2000);
      }
    });
  };

  console.log('Liman Günlüğü TR app.js yüklendi ✓');
})();

/* =========================
   LEAFLET MAP INITIALIZATION
   ========================= */
(function() {
  'use strict';

  const mapEl = document.getElementById('map');
  if (!mapEl || !window.L) {
    console.warn('Harita elementi veya Leaflet bulunamadı');
    return;
  }

  // Harita nesnesi - her sayfa yüklemesinde yeniden oluşturulur
  var map = null;

  // Gemiler verisini docs/data/ships.json'dan çek
  async function loadShipsData() {
    try {
      // index.html ve day.html farklı yollarda olabilir
      const basePath = window.location.pathname.includes('/days/') ? '../..' : '.';
      const response = await fetch(`${basePath}/data/ships.json`);
      if (!response.ok) throw new Error('Ships data not found');
      const data = await response.json();
      return data;
    } catch (e) {
      console.warn('Ships JSON yüklenemedi, template verisi kullanılıyor:', e);
      // Fallback: template'den global değişken
      return { ships: window.SHIPS_DATA || [], error: null };
    }
  }

  // Türkiye sınırları için bounds (SW, NE) - [lat, lng]
  const turkeyBounds = L.latLngBounds(
    [35.8, 25.5],  // Güneybatı (Antalya Körfezi - Muğla)
    [42.1, 44.8]   // Kuzeydoğu (Doğu Karadeniz - Hopa)
  );

  // Her sayfa yüklemesinde yeni harita oluştur (testlerde sayfa geçişlerinde sorun olmaması için)
  // Eski harita varsa VE hâlâ mevcut DOM'da ise temizle
  if (window.limanMapInstance && window.limanMapInstance.getContainer && document.body.contains(window.limanMapInstance.getContainer())) {
    try { window.limanMapInstance.remove(); } catch (e) {}
  }
  map = L.map('map', {
    center: [39.0, 35.0],
    zoom: 6,
    minZoom: 5,
    maxZoom: 16,
    maxBounds: turkeyBounds,
    maxBoundsViscosity: 1.0,
    zoomControl: true,
    scrollWheelZoom: true
  });
  window.limanMapInstance = map;

  // Tip renkleri
  const typeColors = {
    tanker: '#0E7C86',
    cargo: '#14633A',
    other: '#6A1B9A'
  };

  // Durum ikonları (SVG marker)
  function createShipIcon(type, status) {
    const color = typeColors[type] || '#0E7C86';
    const statusClass = status || '';
    const svg = `
      <svg class="ship-marker ${type} ${statusClass}" viewBox="0 0 24 24" width="28" height="28" fill="none" stroke="${color}" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
        <path d="M22 18.5V6a2 2 0 0 0-1.18-1.82l-6.5-2.5a2 2 0 0 0-1.64 0l-6.5 2.5A2 2 0 0 0 2 6v12.5a2 2 0 0 0 1.18 1.82l6.5 2.5a2 2 0 0 0 1.64 0l6.5-2.5A2 2 0 0 0 22 18.5z"/>
        <path d="M6 14h12M12 10v8"/>
      </svg>
    `;
    return L.divIcon({
      className: 'ship-icon',
      html: svg,
      iconSize: [28, 28],
      iconAnchor: [14, 14],
      popupAnchor: [0, -14]
    });
  }

  // Harita başlatma ve gemileri yükle
  async function initMap() {
    // OpenStreetMap tile layer - OSM tile server URL + referrerPolicy
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors',
      maxZoom: 16,
      referrerPolicy: 'strict-origin-when-cross-origin'
    }).addTo(map);

    // Türkiye sınırları için bounds (SW, NE) - [lat, lng]
    const turkeyBounds = L.latLngBounds(
      [35.8, 25.5],  // Güneybatı (Antalya Körfezi - Muğla)
      [42.1, 44.8]   // Kuzeydoğu (Doğu Karadeniz - Hopa)
    );
    map.setMaxBounds(turkeyBounds);
    map.setMinZoom(5);
    map.setMaxZoom(16);

    const data = await loadShipsData();
    const shipsData = data.ships || [];
    const error = data.error;

    // Eğer hata varsa, hata mesajı göster
    if (error) {
      showMapError(error);
      return;
    }

    // Gemileri haritaya ekle
    let added = 0;
    const markers = [];

    shipsData.forEach(ship => {
      // Lat/lon varsa kullan, yoksa konum string'inden tahmin et
      let lat = ship.lat || ship.latitude;
      let lon = ship.lon || ship.longitude;

      // Eğer lat/lon yoksa, konum string'inden kabaca tahmin et
      if ((!lat || !lon) && ship.konum) {
        const loc = ship.konum.toLowerCase();
        if (loc.includes('istanbul') || loc.includes('boğaz') || loc.includes('marmara') || loc.includes('ambarlı') || loc.includes('kumport') || loc.includes('haydarpaşa') || loc.includes('yenikapı')) {
          lat = 41.0 + (Math.random() - 0.5) * 0.3; lon = 29.0 + (Math.random() - 0.5) * 0.3;
        } else if (loc.includes('izmir') || loc.includes('alıağa') || loc.includes('ege') || loc.includes('körfez')) {
          lat = 38.4 + (Math.random() - 0.5) * 0.2; lon = 26.8 + (Math.random() - 0.5) * 0.2;
        } else if (loc.includes('mersin') || loc.includes('iskenderun') || loc.includes('akdeniz') || loc.includes('mip') || loc.includes('petkim') || loc.includes('tuzla')) {
          lat = 36.8 + (Math.random() - 0.5) * 0.2; lon = 34.8 + (Math.random() - 0.5) * 0.2;
        } else if (loc.includes('samsun') || loc.includes('karadeniz')) {
          lat = 41.3 + (Math.random() - 0.5) * 0.1; lon = 36.3 + (Math.random() - 0.5) * 0.1;
        } else if (loc.includes('tekirdağ') || loc.includes('marmara ereğlisi') || loc.includes('pendik')) {
          lat = 40.9 + (Math.random() - 0.5) * 0.1; lon = 27.5 + (Math.random() - 0.5) * 0.1;
        } else if (loc.includes('kocaeli') || loc.includes('derince') || loc.includes('gebze') || loc.includes('yarımca')) {
          lat = 40.77 + (Math.random() - 0.5) * 0.1; lon = 29.83 + (Math.random() - 0.5) * 0.1;
        }
      }

      if (lat && lon) {
        const marker = L.marker([parseFloat(lat), parseFloat(lon)], {
          icon: createShipIcon(ship.tip_class, ship.durum_class)
        });

        const popupContent = `
          <div class="ship-popup">
            <h4>${ship.ad}</h4>
            <div class="row"><span class="label">Tip:</span> <span class="value">${ship.tip}</span></div>
            <div class="row"><span class="label">Durum:</span> <span class="value">${ship.durum}</span></div>
            <div class="row"><span class="label">Konum:</span> <span class="value">${ship.konum}</span></div>
            <div class="row"><span class="label">Hedef:</span> <span class="value">${ship.hedef}</span></div>
            <div class="row"><span class="label">AIS:</span> <span class="value">${ship.ais}</span></div>
            <div class="row"><span class="label">Boy:</span> <span class="value">${ship.boy} m</span></div>
          </div>
        `;
        marker.bindPopup(popupContent);
        marker.addTo(map);
        markers.push({ ship, marker });
        added++;
      }
    });

    console.log(`Haritaya ${added} gemi eklendi`);

    // Global erişim için
    window.limanMap = map;
    window.limanMarkers = markers;

    // Eğer hiç gemi eklenmedeyse, varsayılan görünüm
    if (added === 0) {
      showMapError('Gemi verisi bulunamadı');
      return;
    }
  }

  function showMapError(message) {
    if (map) {
      map.setView([39.0, 35.0], 6);
    }
    const placeholder = document.createElement('div');
    placeholder.className = 'map-placeholder';
    placeholder.innerHTML = `
      <svg viewBox="0 0 24 24" width="64" height="64" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M22 18.5V6a2 2 0 0 0-1.18-1.82l-6.5-2.5a2 2 0 0 0-1.64 0l-6.5 2.5A2 2 0 0 0 2 6v12.5a2 2 0 0 0 1.18 1.82l6.5 2.5a2 2 0 0 0 1.64 0l6.5-2.5A2 2 0 0 0 22 18.5z"/><path d="M6 14h12M12 10v8"/></svg>
      <p>Gemi verisi yüklenemedi</p>
      <small>${message}</small>
    `;
    mapEl.appendChild(placeholder);
  }

  initMap();
})();