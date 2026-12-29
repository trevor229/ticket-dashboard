/**
 * 811 Ticket Dashboard - Frontend Logic
 * OpenLayers map, display cities, notification WKT areas, ticket pins, bookmarks, sidebar
 */

// ==================== Globals ====================

let map;
let mainVectorSource;
let ticketVectorSource;
let wktFormat = new ol.format.WKT();
let cityModal, areaModal, deleteModal, ticketModal;
let drawMap, drawVectorSource, drawInteraction;

// Ticket dig-site shapes rendered on pin click (temporary)
let ticketShapesSource;
let selectedTicketNumber = null;

// ==================== Toast Notifications ====================

function showToast(message, type = 'info') {
  const container = document.getElementById('toast-container') || (() => {
    const el = document.createElement('div');
    el.id = 'toast-container';
    el.style.cssText = 'position:fixed;top:15px;right:15px;z-index:9999;display:flex;flex-direction:column;gap:8px;';
    document.body.appendChild(el);
    return el;
  })();

  const toast = document.createElement('div');
  const bgClass = { success: 'text-bg-success', warning: 'text-bg-warning', danger: 'text-bg-danger', info: 'text-bg-info' }[type] || 'text-bg-info';
  toast.className = `toast align-items-center border-0 ${bgClass}`;
  toast.setAttribute('role', 'alert');
  toast.innerHTML = `
    <div class="d-flex">
      <div class="toast-body">${message}</div>
      <button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast"></button>
    </div>
  `;
  container.appendChild(toast);

  const bsToast = new bootstrap.Toast(toast, { delay: 4000 });
  bsToast.show();
  toast.addEventListener('hidden.bs.toast', () => toast.remove());
}

// ==================== Age Filter Slider ====================

function initAgeSlider() {
  const slider = document.getElementById('age-slider');
  const label = document.getElementById('age-slider-label');
  const maxDays = window.INITIAL_CONFIG.retention_days || 7;
  const defaultVal = window.INITIAL_CONFIG.age_slider_default || maxDays;

  slider.max = maxDays;
  // Clamp default between min (1) and max (retention_days)
  slider.value = Math.min(Math.max(1, defaultVal), maxDays);
  slider.step = maxDays <= 3 ? 0.5 : (maxDays <= 14 ? 1 : 2);

  const val = parseFloat(slider.value);
  label.textContent = `Show tickets \u2264 ${val % 1 === 0 ? val : val.toFixed(1)} day${val == 1 ? '' : 's'}`;

  slider.addEventListener('input', () => {
    const v = parseFloat(slider.value);
    label.textContent = `Show tickets \u2264 ${v % 1 === 0 ? v : v.toFixed(1)} day${v == 1 ? '' : 's'}`;
    applyAgeFilter();
  });
}

function applyAgeFilter() {
  const slider = document.getElementById('age-slider');
  if (!slider) return;
  const maxAgeDays = parseFloat(slider.value);

  ticketVectorSource.getFeatures().forEach(feature => {
    const age = feature.get('age');
    const bookmarked = feature.get('bookmarked');
    // Bookmarked tickets always visible; others filtered by age
    if (bookmarked || age === null || age <= maxAgeDays) {
      feature.set('_filteredOut', false);
    } else {
      feature.set('_filteredOut', true);
    }
  });

  // Trigger layer re-render so the style function re-evaluates
  ticketVectorSource.changed();
}

// ==================== Address Search (Geocoding) ====================

let addressMarkerSource = null;

function initAddressSearch() {
  const searchBtn = document.getElementById('address-search-btn');
  const searchBar = document.getElementById('address-search-bar');
  const input = document.getElementById('address-input');
  const goBtn = document.getElementById('address-search-go');
  const closeBtn = document.getElementById('address-search-close');
  const mobileBtn = document.getElementById('address-search-btn-mobile');

  // Create a dedicated source for the address marker
  addressMarkerSource = new ol.source.Vector();
  const markerLayer = new ol.layer.Vector({
    source: addressMarkerSource,
    style: new ol.style.Style({
      image: new ol.style.Circle({
        radius: 8,
        fill: new ol.style.Fill({ color: 'rgba(16, 185, 129, 0.9)' }),
        stroke: new ol.style.Stroke({ color: '#fff', width: 2 }),
      }),
    }),
  });
  map.addLayer(markerLayer);

  function toggleSearchBar() {
    searchBar.classList.toggle('d-none');
    if (!searchBar.classList.contains('d-none')) {
      input.focus();
    }
  }

  // Toggle search bar (desktop button)
  if (searchBtn) {
    searchBtn.addEventListener('click', toggleSearchBar);
  }

  // Toggle search bar (mobile sidebar button)
  if (mobileBtn) {
    mobileBtn.addEventListener('click', () => {
      toggleSearchBar();
      // Close sidebar after opening search on mobile
      const sidebar = document.getElementById('sidebar');
      if (sidebar && sidebar.classList.contains('open')) {
        sidebar.classList.remove('open');
        document.body.classList.remove('sidebar-open');
      }
    });
  }

  closeBtn.addEventListener('click', () => {
    searchBar.classList.add('d-none');
    addressMarkerSource.clear();
  });

  // Search on button click or Enter
  goBtn.addEventListener('click', () => doAddressSearch());
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') doAddressSearch();
  });
}

async function doAddressSearch() {
  const input = document.getElementById('address-input');
  const query = input.value.trim();
  if (!query) return;

  goBtn_disabled(true);

  try {
    const url = `https://nominatim.openstreetmap.org/search?q=${encodeURIComponent(query)}&format=json&limit=1`;
    const resp = await fetch(url, {
      headers: { 'Accept': 'application/json' }
    });

    if (!resp.ok) throw new Error(`Geocoder returned ${resp.status}`);

    const results = await resp.json();

    if (results.length === 0) {
      showToast('Address not found. Try adding city/state.', 'warning');
      goBtn_disabled(false);
      return;
    }

    const result = results[0];
    const lon = parseFloat(result.lon);
    const lat = parseFloat(result.lat);

    // Clear previous marker and add new one
    addressMarkerSource.clear();
    const feature = new ol.Feature({
      geometry: new ol.geom.Point(ol.proj.fromLonLat([lon, lat])),
    });
    feature.set('addressLabel', result.display_name);
    addressMarkerSource.addFeature(feature);

    // Pan/zoom to the result
    map.getView().animate({
      center: ol.proj.fromLonLat([lon, lat]),
      zoom: 16,
      duration: 600,
    });

  } catch (err) {
    console.error('Address search error:', err);
    showToast('Address search failed: ' + err.message, 'danger');
  } finally {
    goBtn_disabled(false);
  }
}

function goBtn_disabled(disabled) {
  const btn = document.getElementById('address-search-go');
  if (disabled) {
    btn.disabled = true;
    btn.innerHTML = '<span class="spinner-border spinner-border-sm"></span>';
  } else {
    btn.disabled = false;
    btn.innerHTML = '&#128269;';
  }
}

// ==================== Initialization ====================

document.addEventListener('DOMContentLoaded', () => {
  applyTheme();
  initMap();
  initModals();
  initSidebar();
  initAgeSlider();
  initAddressSearch();
  loadTickets();
});


// ==================== Theme (Dark/Light) ====================

function applyTheme() {
  const saved = localStorage.getItem('ticket-dash-theme') || 'dark';
  document.documentElement.setAttribute('data-theme', saved);
  updateThemeIcon(saved);

  // Toggle button handler
  const toggleBtn = document.getElementById('theme-toggle');
  if (toggleBtn) {
    toggleBtn.addEventListener('click', () => {
      const current = document.documentElement.getAttribute('data-theme');
      const next = current === 'dark' ? 'light' : 'dark';
      document.documentElement.setAttribute('data-theme', next);
      localStorage.setItem('ticket-dash-theme', next);
      updateThemeIcon(next);
    });
  }
}

function updateThemeIcon(theme) {
  const icon = document.getElementById('theme-icon');
  if (icon) {
    icon.innerHTML = theme === 'dark' ? '&#9790;' : '&#9728;';
  }
}


// ==================== Map Setup ====================

function initMap() {
  const raster = new ol.layer.Tile({
    source: new ol.source.OSM(),
  });

  mainVectorSource = new ol.source.Vector();
  ticketVectorSource = new ol.source.Vector();
  ticketShapesSource = new ol.source.Vector();

  // Notification areas layer (polygons) - below pins
  const areasLayer = new ol.layer.Vector({
    source: mainVectorSource,
    style: feature => {
      return new ol.style.Style({
        fill: new ol.style.Fill({ color: 'rgba(245, 158, 11, 0.15)' }),
        stroke: new ol.style.Stroke({ color: '#F59E0B', width: 2 }),
      });
    },
  });

  // Ticket dig-site shapes layer (shown when a pin is selected) - below pins
  const ticketShapesLayer = new ol.layer.Vector({
    source: ticketShapesSource,
    style: new ol.style.Style({
      fill: new ol.style.Fill({ color: 'rgba(16, 185, 129, 0.2)' }),
      stroke: new ol.style.Stroke({ color: '#10B981', width: 2 }),
    }),
  });

  // Tickets layer (pins) - on top
  const ticketsLayer = new ol.layer.Vector({
    source: ticketVectorSource,
    style: feature => {
      // Hide if filtered out by age slider
      if (feature.get('_filteredOut')) return [];

      const type = feature.get('ticketType');
      const bookmarked = feature.get('bookmarked');
      const age = feature.get('age'); // days since releasedAt
      const retentionDays = window.INITIAL_CONFIG.retention_days;

      // Color based on type
      let color = window.INITIAL_CONFIG.colors.normal;
      if (type === 'emergency') color = window.INITIAL_CONFIG.colors.emergency;
      else if (type === 'damage') color = window.INITIAL_CONFIG.colors.damage;

      // Opacity: full if bookmarked, else fade with age
      let opacity = 1.0;
      if (!bookmarked && age !== null) {
        opacity = Math.max(0.2, 1.0 - (age / retentionDays));
      }

      return new ol.style.Style({
        image: new ol.style.Circle({
          radius: window.INITIAL_CONFIG.colors.pin_radius,
          fill: new ol.style.Fill({ color: hexToRgba(color, opacity) }),
          stroke: new ol.style.Stroke({
            color: bookmarked ? '#FBBF24' : '#fff',
            width: bookmarked ? 3 : 2,
          }),
        }),
      });
    },
  });

  map = new ol.Map({
    layers: [raster, areasLayer, ticketShapesLayer, ticketsLayer],
    target: 'map',
    controls: ol.control.defaults().extend([
      new ol.control.ScaleLine(),
    ]),
    view: new ol.View({
      center: [-9900000, 4600000], // Roughly Illinois center
      zoom: 7,
    }),
  });

  // Load saved notification areas from server-rendered data
  loadAreasFromData();

  // Fit map to all areas if any exist
  fitMapToAreas();
}


// ==================== Area Loading (notification WKT areas) ====================

function loadAreasFromData() {
  mainVectorSource.clear();

  // Notification areas
  window.INITIAL_AREAS.forEach(area => {
    addAreaToMap(area);
  });
}


function addAreaToMap(area) {
  try {
    const feature = wktFormat.readFeature(area.wkt, {
      dataProjection: 'EPSG:4326',
      featureProjection: 'EPSG:3857',
    });
    feature.set('areaId', area.id);
    feature.set('areaName', area.name);
    mainVectorSource.addFeature(feature);
  } catch (err) {
    console.error(`Failed to parse WKT for area "${area.name}":`, err);
  }
}


function fitMapToAreas() {
  const features = mainVectorSource.getFeatures();
  if (features.length === 0) return;

  const extent = ol.extent.createEmpty();
  features.forEach(f => {
    ol.extent.extend(extent, f.getGeometry().getExtent());
  });

  map.getView().fit(extent, {
    padding: [50, 50, 50, 50],
    maxZoom: 12,
  });
}


// ==================== Ticket Loading ====================

async function loadTickets() {
  try {
    const response = await fetch('/api/tickets');
    const data = await response.json();

    ticketVectorSource.clear();

    data.tickets.forEach(ticket => {
      if (ticket.latitude === null || ticket.longitude === null) return;

      const feature = new ol.Feature({
        geometry: new ol.geom.Point(
          ol.proj.fromLonLat([ticket.longitude, ticket.latitude])
        ),
      });

      feature.set('ticketNumber', ticket.ticket_number);
      feature.set('ticketType', ticket.ticket_type);
      feature.set('status', ticket.status);
      feature.set('city', ticket.city);
      feature.set('county', ticket.county);
      feature.set('address', ticket.address);
      feature.set('crossStreet', ticket.cross_street);
      feature.set('bookmarked', ticket.bookmarked);
      feature.set('rawData', ticket.raw_data || {});

      // Calculate age in days
      const releasedAt = ticket.released_at ? new Date(ticket.released_at) : null;
      const ageDays = releasedAt ? (Date.now() - releasedAt.getTime()) / (1000 * 3600 * 24) : null;
      feature.set('age', ageDays);

      // Popup content
      const popupContent = buildPopupContent(ticket, ageDays);
      feature.set('popupContent', popupContent);

      ticketVectorSource.addFeature(feature);
    });

    // Attach click handler for popups
    attachTicketClickHandler();

    // Apply current age filter to newly loaded tickets
    applyAgeFilter();

  } catch (err) {
    console.error('Failed to load tickets:', err);
  }
}


function buildPopupContent(ticket, ageDays) {
  const ageStr = formatAge(ageDays);
  const bookmarkIcon = ticket.bookmarked ? '&#9733;' : '&#9734;';
  const typeLabel = capitalizeFirst(ticket.ticket_type);
  const ticketUrl = buildTicketUrl(ticket.ticket_number);

  return `
    <div class="ticket-popup">
      <h6 class="mb-2">
        Ticket ${ticket.ticket_number}
        ${ticketUrl ? `<a href="${ticketUrl}" target="_blank" rel="noopener" class="small ms-1" title="Open in JULIE/iPrism">&#8599;</a>` : ''}
      </h6>
      <table class="table table-sm mb-2">
        <tr><td><strong>Type:</strong></td><td>${typeLabel}</td></tr>
        <tr><td><strong>Status:</strong></td><td>${ticket.status}</td></tr>
        <tr><td><strong>Address:</strong></td><td>${ticket.address || 'N/A'}</td></tr>
        <tr><td><strong>Cross Street:</strong></td><td>${ticket.cross_street || 'N/A'}</td></tr>
        <tr><td><strong>City:</strong></td><td>${ticket.city || 'N/A'}</td></tr>
        <tr><td><strong>County:</strong></td><td>${ticket.county || 'N/A'}</td></tr>
        <tr><td><strong>Type of Work:</strong></td><td>${(ticket.raw_data && ticket.raw_data.details && ticket.raw_data.details.typeOfWork) || 'N/A'}</td></tr>
        <tr><td><strong>Work Done For:</strong></td><td>${(ticket.raw_data && ticket.raw_data.details && ticket.raw_data.details.workDoneFor) || 'N/A'}</td></tr>
        <tr><td><strong>Age:</strong></td><td>${ageStr}</td></tr>
      </table>
      <div class="d-flex gap-2">
        <button class="btn btn-sm btn-outline-primary ticket-details-btn" data-ticket="${ticket.ticket_number}">
          View Full Details
        </button>
        <button class="btn btn-sm btn-${ticket.bookmarked ? 'warning' : 'outline-warning'} ticket-bookmark-btn" data-ticket="${ticket.ticket_number}" data-bookmarked="${ticket.bookmarked}">
          ${bookmarkIcon}
        </button>
      </div>
    </div>
  `;
}


function attachTicketClickHandler() {
  // Fixed-position ticket popup (detached from pin, stays in viewport)
  const popupEl = document.createElement('div');
  popupEl.className = 'ol-popup';
  popupEl.style.display = 'none';

  // Append to the map container element (getTarget returns the ID string in OL 4.x)
  const mapContainer = document.getElementById(map.getTarget());
  mapContainer.appendChild(popupEl);

  function showTicketPopup(feature) {
    popupEl.innerHTML = feature.get('popupContent');
    popupEl.style.display = 'block';

    // Render this ticket's dig-site shapes on the map
    renderTicketShapes(feature.get('ticketNumber'));

    // Fit view to show the full shape with room for the popup at bottom
    fitToShapeExtent();

    // Attach button handlers
    const detailsBtn = popupEl.querySelector('.ticket-details-btn');
    const bookmarkBtn = popupEl.querySelector('.ticket-bookmark-btn');

    if (detailsBtn) {
      detailsBtn.addEventListener('click', () => {
        openTicketModal(detailsBtn.dataset.ticket);
        hideTicketPopup();
      });
    }

    if (bookmarkBtn) {
      bookmarkBtn.addEventListener('click', async () => {
        const ticketNum = bookmarkBtn.dataset.ticket;
        const isBookmarked = bookmarkBtn.dataset.bookmarked === 'true';

        await toggleBookmark(ticketNum, !isBookmarked);

        // Update button and feature
        bookmarkBtn.dataset.bookmarked = (!isBookmarked).toString();
        bookmarkBtn.className = `btn btn-sm btn-${!isBookmarked ? 'warning' : 'outline-warning'}`;
        bookmarkBtn.innerHTML = !isBookmarked ? '&#9733;' : '&#9734;';

        feature.set('bookmarked', !isBookmarked);

        // Update sidebar
        updateBookmarkSidebar(ticketNum, !isBookmarked);
      });
    }
  }

  function hideTicketPopup() {
    popupEl.style.display = 'none';
    clearTicketShapes();
  }

  map.on('singleclick', evt => {
    const feature = map.forEachFeatureAtPixel(evt.pixel, f => f);

    if (feature && feature.get('ticketNumber')) {
      showTicketPopup(feature);
    } else {
      hideTicketPopup();
    }
  });

  // Change cursor on hover
  map.on('pointermove', evt => {
    const feature = map.forEachFeatureAtPixel(evt.pixel, f => f);
    document.getElementById(map.getTarget()).style.cursor = feature && feature.get('ticketNumber') ? 'pointer' : '';
  });
}


/**
 * Fit the map view to show the full dig-site shape extent, with extra
 * bottom padding reserved for the fixed-position popup at the viewport bottom.
 */
function fitToShapeExtent() {
  const view = map.getView();
  const size = map.getSize();

  const shapeFeatures = ticketShapesSource.getFeatures();
  if (shapeFeatures.length === 0) return; // no shapes, nothing to fit

  // Build extent from all shape features
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;

  shapeFeatures.forEach(f => {
    const geom = f.getGeometry();
    if (!geom) return;
    const type = geom.getType();
    if (type === 'Polygon') {
      const rings = geom.getCoordinates();
      rings.forEach(ring => {
        ring.forEach(coord => {
          if (coord[0] < minX) minX = coord[0];
          if (coord[1] < minY) minY = coord[1];
          if (coord[0] > maxX) maxX = coord[0];
          if (coord[1] > maxY) maxY = coord[1];
        });
      });
    }
  });

  if (!isFinite(minX) || !isFinite(minY) || !isFinite(maxX) || !isFinite(maxY)) return;

  const extent = [minX, minY, maxX, maxY];

  // Reserve space at bottom for the fixed popup.
  // Measure the actual popup height if visible, otherwise use a reasonable default.
  const popupEl = document.querySelector('.ol-popup');
  let popupReservePx = 300; // default fallback
  if (popupEl && popupEl.style.display !== 'none') {
    const rect = popupEl.getBoundingClientRect();
    if (rect.height > 0) popupReservePx = Math.round(rect.height) + 20;
  }
  const paddingPx = 40;

  view.fit(extent, {
    padding: [paddingPx, paddingPx, popupReservePx + paddingPx, paddingPx],
    maxZoom: 18,
    duration: 350,
  });
}


// ==================== Ticket Dig-Site Shapes (pin click) ====================

function renderTicketShapes(ticketNumber) {
  clearTicketShapes();
  selectedTicketNumber = ticketNumber;

  // Find the ticket's raw data from the loaded features
  let shapes = null;
  ticketVectorSource.getFeatures().forEach(f => {
    if (f.get('ticketNumber') === ticketNumber) {
      const rawData = f.get('rawData');
      if (rawData && rawData.details) {
        shapes = rawData.details.digSiteShapes;
      }
    }
  });

  if (!shapes || !Array.isArray(shapes) || shapes.length === 0) return;

  shapes.forEach(shape => {
    const outline = shape.outline || [];
    if (outline.length < 3) return;

    // Build ring coordinates in EPSG:3857
    const ringCoords = outline.map(p => ol.proj.fromLonLat([p.longitude, p.latitude]));
    ringCoords.push(ringCoords[0]); // close the ring

    const feature = new ol.Feature({
      geometry: new ol.geom.Polygon([ringCoords]),
    });
    ticketShapesSource.addFeature(feature);

    // Add holes
    (shape.holes || []).forEach(hole => {
      if (!Array.isArray(hole) || hole.length < 3) return;
      const holeCoords = hole.map(p => ol.proj.fromLonLat([p.longitude, p.latitude]));
      holeCoords.push(holeCoords[0]);

      const holeFeature = new ol.Feature({
        geometry: new ol.geom.Polygon([holeCoords]),
      });
      ticketShapesSource.addFeature(holeFeature);
    });
  });
}


function clearTicketShapes() {
  selectedTicketNumber = null;
  if (ticketShapesSource) {
    ticketShapesSource.clear();
  }
}


// ==================== Ticket Modal ====================

async function openTicketModal(ticketNumber) {
  ticketModal.show();
  document.getElementById('ticketModalTitle').textContent = `Ticket ${ticketNumber}`;
  document.getElementById('ticketModalBody').innerHTML = '<div class="text-center py-4"><div class="spinner-border"></div></div>';

  try {
    const response = await fetch(`/api/tickets/${ticketNumber}`);
    const ticket = await response.json();

    const raw = ticket.raw_data || {};
    const details = raw.details || {};
    const responses = details.responses || [];
    const typeLabel = capitalizeFirst(ticket.ticket_type);
    const ticketUrl = buildTicketUrl(ticket.ticket_number);
    const mapEmbedUrl = buildMapEmbedUrl(ticket.ticket_number);

    // Group responses by member code
    const responsesByMember = {};
    responses.forEach(r => {
      if (!responsesByMember[r.memberCode]) {
        responsesByMember[r.memberCode] = [];
      }
      responsesByMember[r.memberCode].push(r);
    });

    let responsesHtml = '';
    for (const [member, respList] of Object.entries(responsesByMember)) {
      respList.forEach(r => {
        responsesHtml += `
          <tr>
            <td>${r.memberCode}</td>
            <td>${r.facilityType || 'N/A'}</td>
            <td>${r.label}</td>
            <td>${r.postedAt ? r.postedAt.substring(0, 19).replace('T', ' ') : 'N/A'}</td>
          </tr>
        `;
      });
    }

    const html = `
      <div class="row mb-3">
        <div class="col-md-6">
          <h6>Ticket Information</h6>
          <table class="table table-sm">
            <tr><td><strong>Ticket #:</strong></td><td>${ticket.ticket_number}${ticketUrl ? ` <a href="${ticketUrl}" target="_blank" rel="noopener" class="small" title="Open in JULIE/iPrism">&#8599;</a>` : ''}</td></tr>
            <tr><td><strong>Type:</strong></td><td>${typeLabel}</td></tr>
            <tr><td><strong>Status:</strong></td><td>${ticket.status}</td></tr>
            <tr><td><strong>Call Date:</strong></td><td>${ticket.call_date || 'N/A'}</td></tr>
            <tr><td><strong>Released:</strong></td><td>${formatTimestamp(ticket.released_at)}</td></tr>
            <tr><td><strong>Type of Work:</strong></td><td>${details.typeOfWork || 'N/A'}</td></tr>
            <tr><td><strong>Work Done For:</strong></td><td>${details.workDoneFor || 'N/A'}</td></tr>
          </table>
        </div>
        <div class="col-md-6">
          <h6>Location</h6>
          <table class="table table-sm">
            <tr><td><strong>Address:</strong></td><td>${ticket.address || 'N/A'}</td></tr>
            <tr><td><strong>Cross Street:</strong></td><td>${ticket.cross_street || 'N/A'}</td></tr>
            <tr><td><strong>City:</strong></td><td>${ticket.city || 'N/A'}</td></tr>
            <tr><td><strong>County:</strong></td><td>${ticket.county || 'N/A'}</td></tr>
          </table>
        </div>
      </div>

      ${mapEmbedUrl ? `
        <div class="mb-3">
          <h6>Ticket Map</h6>
          <div class="text-center">
            <img src="${mapEmbedUrl}" alt="Ticket ${ticket.ticket_number} map" class="img-fluid rounded border" style="max-height: 400px;" onerror="this.parentElement.innerHTML='<p class=&quot;text-muted small&quot;>Map image unavailable</p>'">
          </div>
        </div>
      ` : ''}

      ${details.locationOfWork ? `
        <div class="mb-3">
          <h6>Location of Work</h6>
          <p class="small">${details.locationOfWork}</p>
        </div>
      ` : ''}

      ${details.caller && details.caller.name ? `
        <div class="mb-3">
          <h6>Caller Information</h6>
          <table class="table table-sm">
            <tr><td><strong>Name:</strong></td><td>${details.caller.name}</td></tr>
            <tr><td><strong>Company:</strong></td><td>${details.caller.company || 'N/A'}</td></tr>
          </table>
        </div>
      ` : ''}

      ${responses.length > 0 ? `
        <div>
          <h6>Member Responses (${responses.length})</h6>
          <div class="table-responsive">
            <table class="table table-sm table-hover">
              <thead>
                <tr>
                  <th>Member Code</th>
                  <th>Facility Type</th>
                  <th>Status</th>
                  <th>Posted At</th>
                </tr>
              </thead>
              <tbody>
                ${responsesHtml}
              </tbody>
            </table>
          </div>
        </div>
      ` : ''}
    `;

    document.getElementById('ticketModalBody').innerHTML = html;

  } catch (err) {
    console.error('Failed to load ticket details:', err);
    document.getElementById('ticketModalBody').innerHTML = '<div class="alert alert-danger">Failed to load ticket details.</div>';
  }
}


// ==================== Bookmarks ====================

async function toggleBookmark(ticketNumber, bookmark) {
  const method = bookmark ? 'POST' : 'DELETE';
  const url = `/api/tickets/${ticketNumber}/bookmark`;

  try {
    await fetch(url, { method });
  } catch (err) {
    console.error('Failed to toggle bookmark:', err);
  }
}


function updateBookmarkSidebar(ticketNumber, bookmarked) {
  const list = document.getElementById('bookmark-list');
  const emptyMsg = document.getElementById('bookmark-empty');

  if (bookmarked) {
    // Add to sidebar (simplified - just show ticket number)
    const item = document.createElement('div');
    item.className = 'bookmark-item';
    item.dataset.ticketNumber = ticketNumber;
    item.innerHTML = `
      <div class="d-flex justify-content-between align-items-center">
        <div>
          <strong>${ticketNumber}</strong>
        </div>
        <button class="btn btn-sm btn-outline-warning bookmark-remove" title="Remove bookmark">&#9733;</button>
      </div>
    `;
    list.appendChild(item);

    // Attach remove handler
    item.querySelector('.bookmark-remove').addEventListener('click', async () => {
      await toggleBookmark(ticketNumber, false);
      item.remove();
      if (list.children.length === 0) emptyMsg.classList.remove('d-none');
    });

    emptyMsg.classList.add('d-none');
  } else {
    // Remove from sidebar
    const item = list.querySelector(`[data-ticket-number="${ticketNumber}"]`);
    if (item) {
      item.remove();
      if (list.children.length === 0) emptyMsg.classList.remove('d-none');
    }
  }
}


// ==================== Sidebar ====================

function initSidebar() {
  const toggle = document.getElementById('sidebar-toggle');
  const sidebar = document.getElementById('sidebar');
  const refreshBtn = document.getElementById('refresh-btn');

  // Toggle sidebar
  toggle.addEventListener('click', () => {
    sidebar.classList.toggle('open');
    document.body.classList.toggle('sidebar-open', sidebar.classList.contains('open'));
  });

  // Refresh button — trigger a poll, then reload tickets
  refreshBtn.addEventListener('click', async () => {
    refreshBtn.disabled = true;
    refreshBtn.innerHTML = '<span class="spinner-border spinner-border-sm"></span> Polling...';
    try {
      const resp = await fetch('/api/refresh', { method: 'POST' });
      if (!resp.ok) {
        const err = await resp.json();
        showToast(err.detail || 'Refresh failed', 'warning');
      } else {
        showToast('Poll complete — tickets updated', 'success');
      }
    } catch (e) {
      showToast('Refresh failed: ' + e.message, 'danger');
    } finally {
      refreshBtn.disabled = false;
      refreshBtn.innerHTML = '&#8635; Refresh';
      loadTickets();
    }
  });

  // Section collapse toggles
  document.querySelectorAll('.sidebar-section-header').forEach(header => {
    header.addEventListener('click', () => {
      const targetId = header.dataset.target;
      const target = document.getElementById(targetId);
      const chevron = header.querySelector('.chevron');

      target.classList.toggle('show');
      chevron.innerHTML = target.classList.contains('show') ? '&#9662;' : '&#9656;';
    });
  });

  // Notification area toggles (enable/disable)
  document.querySelectorAll('.area-toggle').forEach(checkbox => {
    checkbox.addEventListener('change', async () => {
      const areaId = parseInt(checkbox.dataset.areaId);
      const item = checkbox.closest('.area-item');
      const enabled = checkbox.checked;

      // Update on server
      const area = window.INITIAL_AREAS.find(a => a.id === areaId);
      if (area) {
        area.enabled = enabled ? 1 : 0;

        await fetch(`/api/notification-areas/${areaId}`, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ name: area.name, wkt: area.wkt, enabled }),
        });

        // Toggle feature visibility on map
        mainVectorSource.getFeatures().forEach(f => {
          if (f.get('areaId') === areaId) {
            f.set('enabled', enabled);
          }
        });
      }
    });
  });

  // Notification area edit buttons
  document.querySelectorAll('.area-edit').forEach(btn => {
    btn.addEventListener('click', () => {
      const item = btn.closest('.area-item');
      const areaId = parseInt(item.dataset.areaId);

      const area = window.INITIAL_AREAS.find(a => a.id === areaId);
      if (area) openAreaModal(area);
    });
  });

  // Notification area delete buttons
  document.querySelectorAll('.area-delete').forEach(btn => {
    btn.addEventListener('click', () => {
      const item = btn.closest('.area-item');
      const areaId = parseInt(item.dataset.areaId);

      const area = window.INITIAL_AREAS.find(a => a.id === areaId);
      if (area) openDeleteModal(area, 'notification');
    });
  });

  // City toggles (enable/disable)
  document.querySelectorAll('.city-toggle').forEach(checkbox => {
    checkbox.addEventListener('change', async () => {
      const cityId = parseInt(checkbox.dataset.cityId);
      const enabled = checkbox.checked;

      const city = window.INITIAL_CITIES.find(c => c.id === cityId);
      if (city) {
        city.enabled = enabled ? 1 : 0;

        await fetch(`/api/display-cities/${cityId}`, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ name: city.name, enabled }),
        });
      }
    });
  });

  // City edit buttons
  document.querySelectorAll('.city-edit').forEach(btn => {
    btn.addEventListener('click', () => {
      const item = btn.closest('.city-item');
      const cityId = parseInt(item.dataset.cityId);

      const city = window.INITIAL_CITIES.find(c => c.id === cityId);
      if (city) openCityModal(city);
    });
  });

  // City delete buttons
  document.querySelectorAll('.city-delete').forEach(btn => {
    btn.addEventListener('click', () => {
      const item = btn.closest('.city-item');
      const cityId = parseInt(item.dataset.cityId);

      const city = window.INITIAL_CITIES.find(c => c.id === cityId);
      if (city) openDeleteModal(city, 'display');
    });
  });

  // Bookmark remove buttons (initial load)
  document.querySelectorAll('.bookmark-remove').forEach(btn => {
    btn.addEventListener('click', async () => {
      const item = btn.closest('.bookmark-item');
      const ticketNumber = item.dataset.ticketNumber;

      await toggleBookmark(ticketNumber, false);
      item.remove();

      const list = document.getElementById('bookmark-list');
      const emptyMsg = document.getElementById('bookmark-empty');
      if (list.children.length === 0) emptyMsg.classList.remove('d-none');
    });
  });
}


// ==================== Area Modal ====================

function initModals() {
  areaModal = new bootstrap.Modal(document.getElementById('areaModal'));
  deleteModal = new bootstrap.Modal(document.getElementById('deleteModal'));
  ticketModal = new bootstrap.Modal(document.getElementById('ticketModal'));

  // Draw polygon button
  document.getElementById('drawPolygonBtn').addEventListener('click', () => {
    initDrawMap();
  });

  // Clear drawing button
  document.getElementById('clearDrawBtn').addEventListener('click', () => {
    if (drawVectorSource) drawVectorSource.clear();
    document.getElementById('areaWktInput').value = '';
  });

  // Plot WKT button
  document.getElementById('plotWktBtn').addEventListener('click', () => {
    const wkt = document.getElementById('areaWktInput').value.trim();
    if (!wkt) return;

    try {
      const feature = wktFormat.readFeature(wkt, {
        dataProjection: 'EPSG:4326',
        featureProjection: 'EPSG:3857',
      });

      if (!drawVectorSource) initDrawMap();
      drawVectorSource.clear();
      drawVectorSource.addFeature(feature);

      // Fit map to feature
      const extent = feature.getGeometry().getExtent();
      drawMap.getView().fit(extent, { padding: [20, 20, 20, 20] });
    } catch (err) {
      alert('Invalid WKT geometry');
    }
  });

  // Save area button
  document.getElementById('areaModalSave').addEventListener('click', saveArea);

  // City modal
  cityModal = new bootstrap.Modal(document.getElementById('cityModal'));
  document.getElementById('cityModalSave').addEventListener('click', saveCity);
}


// ==================== City CRUD ====================

function openAddCityModal() {
  document.getElementById('cityModalTitle').textContent = 'Add City';
  document.getElementById('cityModalId').value = '';
  document.getElementById('cityNameInput').value = '';
  cityModal.show();
}


function openCityModal(city) {
  document.getElementById('cityModalTitle').textContent = 'Edit City';
  document.getElementById('cityModalId').value = city.id;
  document.getElementById('cityNameInput').value = city.name;
  cityModal.show();
}


async function saveCity() {
  const cityId = document.getElementById('cityModalId').value;
  const name = document.getElementById('cityNameInput').value.trim();

  if (!name) {
    alert('City name is required');
    return;
  }

  const url = cityId ? `/api/display-cities/${cityId}` : '/api/display-cities';
  const method = cityId ? 'PUT' : 'POST';

  try {
    const response = await fetch(url, {
      method,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, enabled: true }),
    });

    if (!response.ok) {
      const err = await response.json();
      alert(err.detail || 'Failed to save city');
      return;
    }

    // Reload page to refresh cities (simple approach)
    window.location.reload();

  } catch (err) {
    console.error('Failed to save city:', err);
    alert('Failed to save city');
  }
}


// ==================== Area CRUD (notification WKT areas) ====================

function openAddAreaModal() {
  document.getElementById('areaModalTitle').textContent = 'Add Notification Area';
  document.getElementById('areaModalType').value = 'notification';
  document.getElementById('areaModalId').value = '';
  document.getElementById('areaNameInput').value = '';
  document.getElementById('areaWktInput').value = '';

  areaModal.show();
}


function openAreaModal(area) {
  document.getElementById('areaModalTitle').textContent = 'Edit Notification Area';
  document.getElementById('areaModalType').value = 'notification';
  document.getElementById('areaModalId').value = area.id;
  document.getElementById('areaNameInput').value = area.name;
  document.getElementById('areaWktInput').value = area.wkt;

  areaModal.show();

  // Init draw map and plot existing WKT
  setTimeout(() => {
    initDrawMap();
    const feature = wktFormat.readFeature(area.wkt, {
      dataProjection: 'EPSG:4326',
      featureProjection: 'EPSG:3857',
    });
    drawVectorSource.clear();
    drawVectorSource.addFeature(feature);

    const extent = feature.getGeometry().getExtent();
    drawMap.getView().fit(extent, { padding: [20, 20, 20, 20] });
  }, 300);
}


function initDrawMap() {
  if (drawMap) return; // Already initialized

  const raster = new ol.layer.Tile({
    source: new ol.source.OSM(),
  });

  drawVectorSource = new ol.source.Vector();

  const vectorLayer = new ol.layer.Vector({
    source: drawVectorSource,
    style: new ol.style.Style({
      fill: new ol.style.Fill({ color: 'rgba(59, 130, 246, 0.2)' }),
      stroke: new ol.style.Stroke({ color: '#3B82F6', width: 2 }),
    }),
  });

  drawMap = new ol.Map({
    layers: [raster, vectorLayer],
    target: 'areaDrawMap',
    view: new ol.View({
      center: [-9900000, 4600000],
      zoom: 7,
    }),
  });

  // Draw interaction
  drawInteraction = new ol.interaction.Draw({
    source: drawVectorSource,
    type: 'Polygon',
  });

  drawMap.addInteraction(drawInteraction);

  // Update WKT textarea when drawing completes
  drawInteraction.on('drawend', evt => {
    const feature = evt.feature;
    const wkt = wktFormat.writeFeature(feature, {
      dataProjection: 'EPSG:4326',
      featureProjection: 'EPSG:3857',
    });
    document.getElementById('areaWktInput').value = wkt;
  });
}


async function saveArea() {
  const areaId = document.getElementById('areaModalId').value;
  const name = document.getElementById('areaNameInput').value.trim();
  const wkt = document.getElementById('areaWktInput').value.trim();

  if (!name || !wkt) {
    alert('Name and WKT are required');
    return;
  }

  const url = areaId ? `/api/notification-areas/${areaId}` : '/api/notification-areas';
  const method = areaId ? 'PUT' : 'POST';

  try {
    const response = await fetch(url, {
      method,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, wkt, enabled: true }),
    });

    if (!response.ok) {
      const err = await response.json();
      alert(err.detail || 'Failed to save area');
      return;
    }

    // Reload page to refresh areas (simple approach)
    window.location.reload();

  } catch (err) {
    console.error('Failed to save area:', err);
    alert('Failed to save area');
  }
}


// ==================== Delete Modal ====================

function openDeleteModal(item, type) {
  document.getElementById('deleteAreaName').textContent = item.name;
  document.getElementById('deleteAreaId').value = item.id;
  document.getElementById('deleteAreaType').value = type;

  deleteModal.show();

  document.getElementById('deleteConfirmBtn').onclick = async () => {
    const itemId = item.id;

    try {
      if (type === 'display') {
        await fetch(`/api/display-cities/${itemId}`, { method: 'DELETE' });

        // Remove from sidebar
        const list = document.getElementById('display-city-list');
        const cityItem = list.querySelector(`[data-city-id="${itemId}"]`);
        if (cityItem) cityItem.remove();

        // Update initial data
        window.INITIAL_CITIES = window.INITIAL_CITIES.filter(c => c.id !== itemId);

        // Show empty message if list is empty
        const emptyMsg = document.getElementById('display-city-empty');
        if (list.children.length === 0) emptyMsg.classList.remove('d-none');
      } else {
        await fetch(`/api/notification-areas/${itemId}`, { method: 'DELETE' });

        // Remove from sidebar
        const list = document.getElementById('notification-area-list');
        const areaItem = list.querySelector(`[data-area-id="${itemId}"]`);
        if (areaItem) areaItem.remove();

        // Remove from map
        mainVectorSource.getFeatures().forEach(f => {
          if (f.get('areaId') === itemId) {
            mainVectorSource.removeFeature(f);
          }
        });

        // Update initial data
        window.INITIAL_AREAS = window.INITIAL_AREAS.filter(a => a.id !== itemId);

        // Show empty message if list is empty
        const emptyMsg = document.getElementById('notification-area-empty');
        if (list.children.length === 0) emptyMsg.classList.remove('d-none');
      }

      deleteModal.hide();

    } catch (err) {
      console.error('Failed to delete:', err);
      alert('Failed to delete');
    }
  };
}


// ==================== Utility Functions ====================

function hexToRgba(hex, alpha) {
  const r = parseInt(hex.slice(1, 3), 16);
  const g = parseInt(hex.slice(3, 5), 16);
  const b = parseInt(hex.slice(5, 7), 16);
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}


function capitalizeFirst(str) {
  if (!str) return 'N/A';
  return str.charAt(0).toUpperCase() + str.slice(1).toLowerCase();
}


function buildTicketUrl(ticketNumber) {
  const template = window.INITIAL_CONFIG.ticket_url_template;
  if (!template) return null;
  return template.replace('###', ticketNumber);
}


function buildMapEmbedUrl(ticketNumber) {
  const template = window.INITIAL_CONFIG.map_embed_url_template;
  if (!template) return null;
  return template.replace('###', ticketNumber);
}


/**
 * Format an ISO 8601 timestamp to local timezone: YYYY-MM-DD HH:MM:SS AM/PM
 */
function formatTimestamp(isoStr) {
  if (!isoStr) return 'N/A';
  const d = new Date(isoStr);
  if (isNaN(d.getTime())) return 'N/A';

  const year = d.getFullYear();
  const month = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  let hours = d.getHours();
  const minutes = String(d.getMinutes()).padStart(2, '0');
  const seconds = String(d.getSeconds()).padStart(2, '0');
  const ampm = hours >= 12 ? 'PM' : 'AM';
  hours = hours % 12 || 12;

  return `${year}-${month}-${day} ${String(hours).padStart(2, '0')}:${minutes}:${seconds} ${ampm}`;
}


function formatAge(days) {
  if (days === null) return 'Unknown';

  if (days < 1 / 24) {
    // Less than 1 hour
    const minutes = Math.floor(days * 24 * 60);
    return `${minutes}m`;
  } else if (days < 1) {
    // Less than 1 day
    const hours = Math.floor(days * 24);
    const minutes = Math.floor((days * 24 - hours) * 60);
    return `${hours}h ${minutes}m`;
  } else {
    // Days
    const d = Math.floor(days);
    const h = Math.floor((days - d) * 24);
    return `${d}d ${h}h`;
  }
}
