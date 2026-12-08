/* AgroAlerta Edge Playground v1.1 — Frontend Controller */
(() => {
  const state = {
    profiles: {},
    telemetryMode: "batch", // 'batch' | 'single'
    visionMode: "vari",     // 'vari' | 'sam'
    loadedImage: null,      // HTMLImageElement
    loadedImageBlob: null,  // Blob
    loadedImageName: "captura_maiz.png",
    roiNorm: null,          // [x1,y1,x2,y2] in 0..1
    samBoxes: [],           // [{plant_id, bbox_xyxy:[x1,y1,x2,y2]}] in image pixels
    drawing: null,
    metrics: { requests: 0, fallbacks: 0 },
    tasks: JSON.parse(localStorage.getItem("agroalerta_tasks_v1") || "[]"),
    map: null,
    mapLayerGroup: null,
  };

  // Pilot parcel coordinates (Zea mays L. plot) in EPSG:4326 when nodes lack explicit GPS
  const PILOT_PARCEL_POLYGON = [
    [4.6818, -74.0845],
    [4.6831, -74.0845],
    [4.6831, -74.0826],
    [4.6818, -74.0826],
  ];
  const DEFAULT_NODE_COORDS = {
    climatica: [4.6829, -74.0841],
    suelo: [4.6824, -74.0836],
    dron_contacto: [4.6821, -74.0830],
  };

  const $ = (id) => document.getElementById(id);

  function uuidV4() {
    if (crypto && crypto.randomUUID) return crypto.randomUUID();
    return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
      const r = (Math.random() * 16) | 0;
      return (c === "x" ? r : (r & 0x3) | 0x8).toString(16);
    });
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function levelBadgeClass(level) {
    return { high: "badge-high", medium: "badge-medium", low: "badge-low", ok: "badge-ok" }[level] || "badge-neutral";
  }

  function authHeaders(extra = {}) {
    const key = $("apiKeyInput")?.value.trim();
    return key ? { ...extra, "X-Playground-Key": key } : extra;
  }

  // ==================== NAVIGATION ====================
  document.querySelectorAll(".nav-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".nav-tab").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      $("tab-" + btn.dataset.tab).classList.add("active");
      if (btn.dataset.tab === "inicio" && state.map) {
        setTimeout(() => state.map.invalidateSize(), 60);
      }
    });
  });

  // ==================== EDGE STATUS & PROFILES ====================
  async function refreshStatus() {
    try {
      const res = await fetch("/api/status");
      const data = await res.json();

      const aiOn = Boolean(data.ai?.online);
      const visOn = Boolean(data.vision?.online);
      const ollama = data.ai?.ollama || {};

      setChip("chipAi", aiOn ? "online" : "offline", aiOn ? "Agricultor AI: OK" : "Agricultor AI: Off");
      if (ollama.reachable && ollama.model_installed) {
        setChip("chipOllama", "online", `Ollama: ${ollama.target_model}`);
      } else if (ollama.enabled) {
        setChip("chipOllama", "warn", "Ollama: Fallback");
      } else {
        setChip("chipOllama", "warn", "LLM: Off (Reglas)");
      }
      setChip(
        "chipVision",
        visOn ? "online" : "offline",
        visOn ? (data.vision.sam_enabled ? "Vision + SAM 2.1" : "Vision RGB") : "Vision: Off"
      );

      $("kpiEdgeState").textContent = aiOn && visOn ? "Edge Operativo (2/2)" : aiOn || visOn ? "Parcial (1/2)" : "Sin Conexión";
      $("kpiEdgeMeta").textContent = `AI ${aiOn ? "✓" : "✗"} · Vision ${visOn ? "✓" : "✗"} · SAM ${data.vision?.sam_enabled ? "✓" : "✗"}`;
    } catch {
      $("kpiEdgeState").textContent = "Error de estado";
    }
  }

  function setChip(id, cls, text) {
    const el = $(id);
    el.className = `status-chip ${cls}`;
    el.innerHTML = `<span class="dot"></span> ${escapeHtml(text)}`;
  }

  async function loadProfiles() {
    try {
      const res = await fetch("/api/profiles");
      if (!res.ok) return;
      const data = await res.json();
      if (!data.profiles) return;
      state.profiles = data.profiles;
      const sel = $("cropProfileSelect");
      const current = sel.value || "maiz_vegetativo";
      sel.innerHTML = "";
      Object.entries(state.profiles).forEach(([key, prof]) => {
        const opt = document.createElement("option");
        opt.value = key;
        opt.textContent = `${prof.label} (${key})`;
        if (key === current) opt.selected = true;
        sel.appendChild(opt);
      });
      updateProfileHint();
    } catch {
      /* fallback options already in HTML */
    }
  }

  function updateProfileHint() {
    const key = $("cropProfileSelect").value;
    const p = state.profiles[key];
    if (p) {
      $("profileDescHint").textContent = `${p.description} · Suelo [${p.soil_moisture_min_pct}–${p.soil_moisture_max_pct}%], Aire [${p.temperature_min_c ?? 2}–${p.temperature_max_c}°C], HR máx ${p.humidity_max_rh}%.`;
    }
  }
  $("cropProfileSelect").addEventListener("change", updateProfileHint);
  $("btnRefreshStatus").addEventListener("click", refreshStatus);

  // ==================== LEAFLET GIS MAP (with Offline SVG Fallback) ====================
  function initMap() {
    const box = $("parcelMap");
    if (window.L) {
      const map = L.map(box).setView([4.68245, -74.08355], 16);
      L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19,
        attribution: "&copy; OpenStreetMap · AgroAlerta GIS",
      }).addTo(map);
      L.polygon(PILOT_PARCEL_POLYGON, {
        color: "#146c43",
        weight: 2,
        fillColor: "#22c55e",
        fillOpacity: 0.18,
      })
        .addTo(map)
        .bindPopup("<strong>parcela_maiz_01</strong><br/>Cultivo piloto: Zea mays L.");
      state.map = map;
      state.mapLayerGroup = L.layerGroup().addTo(map);
      renderMapNodes([]);
    } else {
      box.innerHTML = `<div style="padding:1.2rem;font-size:0.85rem;color:#0f5132;">
        <strong>Modo Edge Offline (sin teselas externas):</strong> Polígono EPSG:4326 cargado localmente para <code>parcela_maiz_01</code>.
      </div>`;
    }
  }

  function renderMapNodes(nodes) {
    if (!state.map || !state.mapLayerGroup) return;
    state.mapLayerGroup.clearLayers();
    const list = nodes && nodes.length
      ? nodes
      : [
          { device_id: "baliza_clima_01", tipo_nodo: "climatica", level: "neutral" },
          { device_id: "baliza_suelo_01", tipo_nodo: "suelo", level: "neutral" },
          { device_id: "dron_sonda_01", tipo_nodo: "dron_contacto", level: "neutral" },
        ];

    const colors = { high: "#dc2626", medium: "#d97706", low: "#0284c7", ok: "#16a34a", neutral: "#4b5563" };
    list.forEach((n, idx) => {
      const loc = n.ubicacion || {};
      const lat = Number(loc.lat ?? loc.latitud ?? (DEFAULT_NODE_COORDS[n.tipo_nodo]?.[0] ?? 4.6824 + idx * 0.0003));
      const lon = Number(loc.lon ?? loc.lng ?? loc.longitud ?? (DEFAULT_NODE_COORDS[n.tipo_nodo]?.[1] ?? -74.0836));
      const color = colors[n.level] || colors.neutral;
      const marker = L.circleMarker([lat, lon], {
        radius: 10,
        color: "#ffffff",
        weight: 2,
        fillColor: color,
        fillOpacity: 0.95,
      });
      const measurementsHtml = n.measurements
        ? Object.entries(n.measurements).map(([k, v]) => `<div><code>${escapeHtml(k)}</code>: <strong>${escapeHtml(v)}</strong></div>`).join("")
        : "<em>Pendiente de evaluación</em>";
      marker.bindPopup(
        `<strong>${escapeHtml(n.device_id)}</strong> (${escapeHtml(n.tipo_nodo || "nodo")})<br/>Nivel: <strong>${escapeHtml((n.level || "pendiente").toUpperCase())}</strong><hr style="border:none;border-top:1px solid #e5e7eb;margin:4px 0;"/>${measurementsHtml}`
      );
      marker.addTo(state.mapLayerGroup);
    });
  }

  // ==================== TELEMETRY & QWEN AI ====================
  $("modeBatchBtn").addEventListener("click", () => {
    state.telemetryMode = "batch";
    $("modeBatchBtn").classList.add("active");
    $("modeSingleBtn").classList.remove("active");
    $("panelBatchTelemetry").classList.remove("hidden");
    $("panelSingleTelemetry").classList.add("hidden");
  });

  $("modeSingleBtn").addEventListener("click", () => {
    state.telemetryMode = "single";
    $("modeSingleBtn").classList.add("active");
    $("modeBatchBtn").classList.remove("active");
    $("panelSingleTelemetry").classList.remove("hidden");
    $("panelBatchTelemetry").classList.add("hidden");
  });

  [
    ["rngSoilM", "valSoilM"],
    ["rngTempA", "valTempA"],
    ["rngHumR", "valHumR"],
    ["rngSoilT", "valSoilT"],
  ].forEach(([rng, lbl]) => {
    $(rng).addEventListener("input", () => {
      $(lbl).textContent = $(rng).value;
    });
  });

  document.querySelectorAll("[data-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const presets = {
        normal: { sm: 54, ta: 25.5, hr: 66, st: 22.5 },
        drought: { sm: 17.5, ta: 35.5, hr: 42, st: 29.0 },
        wet: { sm: 89.0, ta: 23.0, hr: 93, st: 21.0 },
      };
      const p = presets[btn.dataset.preset];
      if (!p) return;
      $("rngSoilM").value = p.sm; $("valSoilM").textContent = p.sm;
      $("rngTempA").value = p.ta; $("valTempA").textContent = p.ta;
      $("rngHumR").value = p.hr;  $("valHumR").textContent = p.hr;
      $("rngSoilT").value = p.st; $("valSoilT").textContent = p.st;
    });
  });

  async function loadSampleJson(source = "example") {
    const res = await fetch(`/api/samples/telemetry?source=${source}`);
    const data = await res.json();
    if (res.ok && data.document) {
      $("batchJsonEditor").value = JSON.stringify(data.document, null, 2);
    }
  }

  $("btnLoadExampleJson").addEventListener("click", () => loadSampleJson("example"));
  $("btnLoadLocalJson").addEventListener("click", () => loadSampleJson("local"));
  $("uploadTelemetryFile").addEventListener("change", async (ev) => {
    const file = ev.target.files?.[0];
    if (!file) return;
    $("batchJsonEditor").value = await file.text();
  });

  async function runTelemetryRequest(endpoint, payloadObj) {
    $("aiLoadingBar").classList.remove("hidden");
    $("btnRunBatchAi").disabled = true;
    $("btnRunSingleAi").disabled = true;
    try {
      const res = await fetch(endpoint, {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify(payloadObj),
      });
      const data = await res.json();
      $("aiRawJson").textContent = JSON.stringify(data, null, 2);
      if (!res.ok) {
        $("aiResultContainer").innerHTML = `<div class="badge badge-high">HTTP ${res.status}</div> <p>${escapeHtml(data.error || JSON.stringify(data))}</p>`;
        return;
      }
      updateTelemetryUI(data);
    } catch (err) {
      $("aiResultContainer").innerHTML = `<div class="badge badge-high">Error de red</div> <p>${escapeHtml(err.message)}</p>`;
    } finally {
      $("aiLoadingBar").classList.add("hidden");
      $("btnRunBatchAi").disabled = false;
      $("btnRunSingleAi").disabled = false;
    }
  }

  $("btnRunBatchAi").addEventListener("click", () => {
    try {
      const doc = JSON.parse($("batchJsonEditor").value);
      doc.crop_profile = $("cropProfileSelect").value;
      runTelemetryRequest("/api/ai/analyze-batch", doc);
    } catch (err) {
      $("aiResultContainer").innerHTML = `<div class="badge badge-high">JSON Inválido</div> <p>${escapeHtml(err.message)}</p>`;
    }
  });

  $("btnRunSingleAi").addEventListener("click", () => {
    const payload = {
      parcel_id: $("singleParcelId").value.trim() || "parcela_maiz_01",
      device_id: $("singleDeviceId").value.trim() || "baliza_suelo_01",
      crop_profile: $("cropProfileSelect").value,
      measurements: {
        soil_moisture_pct: Number($("rngSoilM").value),
        temperature_c: Number($("rngTempA").value),
        humidity_rh: Number($("rngHumR").value),
        soil_temperature_c: Number($("rngSoilT").value),
      },
    };
    runTelemetryRequest("/api/ai/analyze", payload);
  });

  $("btnQuickRunDemo").addEventListener("click", async () => {
    if (!$("batchJsonEditor").value.trim()) {
      await loadSampleJson("example");
    }
    const doc = JSON.parse($("batchJsonEditor").value);
    doc.crop_profile = $("cropProfileSelect").value || "maiz_vegetativo";
    await runTelemetryRequest("/api/ai/analyze-batch", doc);
  });

  function updateTelemetryUI(data) {
    state.metrics.requests += 1;
    if (!data.model_used) state.metrics.fallbacks += 1;
    const fbPct = Math.round((state.metrics.fallbacks / state.metrics.requests) * 100);

    const level = data.level || "ok";
    const elapsed = data._elapsed_sec != null ? `${data._elapsed_sec}s` : "—";
    const modelLabel = data.model_used ? "Qwen 3.5 4B" : "Fallback Reglas";

    $("aiResultLevel").className = `badge ${levelBadgeClass(level)}`;
    $("aiResultLevel").textContent = `Nivel: ${level}`;
    $("aiResultModel").className = `badge ${data.model_used ? "badge-ok" : "badge-warn"} mono`;
    $("aiResultModel").textContent = `${modelLabel} · ${elapsed}`;

    // Update Home KPIs & Summary
    $("kpiAlertLevel").className = `badge ${levelBadgeClass(level)}`;
    $("kpiAlertLevel").textContent = level.toUpperCase();
    $("kpiAlertMeta").textContent = `Perfil: ${data.crop_profile || "demo"} · ${data.analyzed_at?.slice(11, 19) || ""} UTC`;
    $("kpiLatency").textContent = elapsed;
    $("kpiFallbackRate").textContent = `Peticiones: ${state.metrics.requests} · Fallback: ${fbPct}%`;
    $("homeModelBadge").className = `badge ${data.model_used ? "badge-ok" : "badge-warn"}`;
    $("homeModelBadge").textContent = modelLabel;

    const allAlerts = data.nodes
      ? data.nodes.flatMap((n) => (n.alerts || []).map((a) => ({ ...a, device_id: n.device_id })))
      : (data.alerts || []).map((a) => ({ ...a, device_id: data.device_id }));

    const msgHtml = `
      <div class="farmer-msg-box">
        <div class="farmer-msg-title">
          <span>Explicación para el Agricultor (${escapeHtml(data.crop_profile || "demo")})</span>
          <span class="mono">${escapeHtml(modelLabel)}</span>
        </div>
        <div>${escapeHtml(data.farmer_message)}</div>
        <div class="muted-small" style="margin-top:0.45rem;"><em>Incertidumbre / Disclaimer:</em> ${escapeHtml(data.disclaimer)}</div>
      </div>
    `;

    const alertsHtml = allAlerts.length
      ? allAlerts
          .map(
            (a) => `
        <div class="alert-item">
          <div class="alert-item-head">
            <div><strong>${escapeHtml(a.title)}</strong> <span class="mono muted-small">(${escapeHtml(a.device_id)} · ${escapeHtml(a.code)})</span></div>
            <span class="badge ${levelBadgeClass(a.severity)}">${escapeHtml(a.severity)}</span>
          </div>
          <div class="muted-small">${escapeHtml(a.evidence)}</div>
          <div style="font-size:0.83rem;margin-top:0.25rem;"><strong>Verificación:</strong> ${escapeHtml(a.recommendation)}</div>
          <div style="margin-top:0.45rem;">
            <button class="btn btn-secondary btn-xs" data-create-task="${escapeHtml(
              `${a.device_id}: ${a.recommendation}`
            )}" data-task-prio="${a.severity === "high" ? "alta" : "media"}">+ Crear Tarea de Campo</button>
          </div>
        </div>`
          )
          .join("")
      : `<div class="alert-item"><span class="badge badge-ok">OK</span> Sin alertas activas para el perfil seleccionado.</div>`;

    $("aiResultContainer").innerHTML = `${msgHtml}<div class="stack-list">${alertsHtml}</div>`;
    $("homeSummaryBox").innerHTML = msgHtml;
    $("homeAlertsList").innerHTML = alertsHtml;

    if (data.nodes) renderMapNodes(data.nodes);
    bindTaskButtons();
  }

  function bindTaskButtons() {
    document.querySelectorAll("[data-create-task]").forEach((btn) => {
      btn.onclick = () => {
        addTask(btn.dataset.createTask, "parcela_maiz_01", btn.dataset.taskPrio || "media");
        btn.textContent = "✓ Tarea Creada";
        btn.disabled = true;
      };
    });
  }

  // ==================== AERIAL VISION (VARI & SAM 2.1 CANVAS) ====================
  const canvas = $("visionCanvas");
  const ctx = canvas.getContext("2d");

  function setVisionMode(mode) {
    state.visionMode = mode;
    $("visModeVariBtn").classList.toggle("active", mode === "vari");
    $("visModeSamBtn").classList.toggle("active", mode === "sam");
    $("samControlsPanel").classList.toggle("hidden", mode !== "sam");
    $("visionModeHint").innerHTML =
      mode === "vari"
        ? "<strong>Modo VARI (`/v1/vision/analyze`):</strong> Arrastra el mouse para delimitar un ROI opcional de parcela. Calcula cobertura verde, VARI y anomalías foliares RGB."
        : "<strong>Modo SAM 2.1 (`/v1/vision/plant-instances`):</strong> Arrastra el mouse sobre cada planta para dibujar entre 1 y 12 cajas <code>bbox_xyxy</code>.";
    redrawCanvas();
  }

  $("visModeVariBtn").addEventListener("click", () => setVisionMode("vari"));
  $("visModeSamBtn").addEventListener("click", () => setVisionMode("sam"));

  function loadImageFromBlob(blob, name) {
    const url = URL.createObjectURL(blob);
    const img = new Image();
    img.onload = () => {
      state.loadedImage = img;
      state.loadedImageBlob = blob;
      state.loadedImageName = name;
      state.roiNorm = null;
      state.samBoxes = [];
      canvas.width = img.naturalWidth;
      canvas.height = img.naturalHeight;
      renderSamChips();
      redrawCanvas();
      URL.revokeObjectURL(url);
    };
    img.src = url;
  }

  $("visionFileInput").addEventListener("change", (ev) => {
    const f = ev.target.files?.[0];
    if (f) loadImageFromBlob(f, f.name);
  });

  // Synthetic test image generator (corn rows + yellowish anomaly patch) for instant testing without external files
  $("btnSyntheticImg").addEventListener("click", () => {
    const off = document.createElement("canvas");
    off.width = 640;
    off.height = 400;
    const c = off.getContext("2d");
    c.fillStyle = "#5b4636"; // soil background
    c.fillRect(0, 0, 640, 400);
    for (let row = 55; row < 360; row += 85) {
      for (let x = 45; x < 600; x += 55) {
        c.fillStyle = "#2e8b3c";
        c.beginPath();
        c.ellipse(x, row, 34, 22, 0.2, 0, Math.PI * 2);
        c.fill();
        c.fillStyle = "#3ca84b";
        c.beginPath();
        c.ellipse(x + 8, row - 6, 22, 14, -0.3, 0, Math.PI * 2);
        c.fill();
      }
    }
    // Simulated yellowish anomaly patch on two leaves
    c.fillStyle = "#d4b11e";
    c.beginPath();
    c.ellipse(265, 140, 20, 12, 0, 0, Math.PI * 2);
    c.fill();
    off.toBlob((blob) => {
      if (blob) loadImageFromBlob(blob, "parcela_sintetica_maiz.png");
    }, "image/png");
  });

  $("btnClearBoxes").addEventListener("click", () => {
    state.roiNorm = null;
    state.samBoxes = [];
    renderSamChips();
    redrawCanvas();
  });

  function canvasCoords(ev) {
    const rect = canvas.getBoundingClientRect();
    const scaleX = canvas.width / rect.width;
    const scaleY = canvas.height / rect.height;
    return {
      x: Math.max(0, Math.min(canvas.width, (ev.clientX - rect.left) * scaleX)),
      y: Math.max(0, Math.min(canvas.height, (ev.clientY - rect.top) * scaleY)),
    };
  }

  canvas.addEventListener("mousedown", (ev) => {
    if (!state.loadedImage) return;
    const p = canvasCoords(ev);
    state.drawing = { x0: p.x, y0: p.y, x1: p.x, y1: p.y };
  });

  canvas.addEventListener("mousemove", (ev) => {
    if (!state.drawing) return;
    const p = canvasCoords(ev);
    state.drawing.x1 = p.x;
    state.drawing.y1 = p.y;
    redrawCanvas();
  });

  window.addEventListener("mouseup", () => {
    if (!state.drawing || !state.loadedImage) return;
    const { x0, y0, x1, y1 } = state.drawing;
    state.drawing = null;
    const xa = Math.round(Math.min(x0, x1));
    const ya = Math.round(Math.min(y0, y1));
    const xb = Math.round(Math.max(x0, x1));
    const yb = Math.round(Math.max(y0, y1));
    if (xb - xa < 12 || yb - ya < 12) {
      redrawCanvas();
      return;
    }
    if (state.visionMode === "vari") {
      state.roiNorm = [
        +(xa / canvas.width).toFixed(4),
        +(ya / canvas.height).toFixed(4),
        +(xb / canvas.width).toFixed(4),
        +(yb / canvas.height).toFixed(4),
      ];
    } else if (state.samBoxes.length < 12) {
      const idx = state.samBoxes.length + 1;
      state.samBoxes.push({
        plant_id: `planta_${String(idx).padStart(2, "0")}`,
        bbox_xyxy: [xa, ya, xb, yb],
      });
      renderSamChips();
    }
    redrawCanvas();
  });

  function renderSamChips() {
    const wrap = $("samBoxList");
    if (!state.samBoxes.length) {
      wrap.textContent = "Sin cajas dibujadas";
      return;
    }
    wrap.innerHTML = state.samBoxes
      .map(
        (b, i) =>
          `<span class="box-chip">${escapeHtml(b.plant_id)} [${b.bbox_xyxy.join(",")}] <button type="button" data-del-box="${i}">×</button></span>`
      )
      .join("");
    wrap.querySelectorAll("[data-del-box]").forEach((btn) => {
      btn.onclick = () => {
        state.samBoxes.splice(Number(btn.dataset.delBox), 1);
        renderSamChips();
        redrawCanvas();
      };
    });
  }

  function redrawCanvas() {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    if (!state.loadedImage) {
      ctx.fillStyle = "#14221a";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.fillStyle = "#9fb3a7";
      ctx.font = "15px Inter, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText("Sube una foto RGB o pulsa 'Generar Imagen de Prueba'", canvas.width / 2, canvas.height / 2);
      return;
    }
    ctx.drawImage(state.loadedImage, 0, 0);
    const lw = Math.max(2, Math.round(canvas.width / 280));
    ctx.lineWidth = lw;

    if (state.visionMode === "vari" && state.roiNorm) {
      const [x1, y1, x2, y2] = state.roiNorm;
      ctx.strokeStyle = "#22c55e";
      ctx.strokeRect(x1 * canvas.width, y1 * canvas.height, (x2 - x1) * canvas.width, (y2 - y1) * canvas.height);
    }
    if (state.visionMode === "sam") {
      state.samBoxes.forEach((b) => {
        const [x1, y1, x2, y2] = b.bbox_xyxy;
        ctx.strokeStyle = "#fbbf24";
        ctx.strokeRect(x1, y1, x2 - x1, y2 - y1);
        ctx.fillStyle = "rgba(15, 81, 50, 0.88)";
        ctx.fillRect(x1, Math.max(0, y1 - 22), 92, 22);
        ctx.fillStyle = "#fff";
        ctx.font = "bold 12px Roboto Mono, monospace";
        ctx.textAlign = "left";
        ctx.fillText(b.plant_id, x1 + 6, Math.max(15, y1 - 7));
      });
    }
    if (state.drawing) {
      const { x0, y0, x1, y1 } = state.drawing;
      ctx.strokeStyle = "#38bdf8";
      ctx.setLineDash([6, 4]);
      ctx.strokeRect(Math.min(x0, x1), Math.min(y0, y1), Math.abs(x1 - x0), Math.abs(y1 - y0));
      ctx.setLineDash([]);
    }
  }

  $("btnRunVision").addEventListener("click", async () => {
    if (!state.loadedImageBlob) {
      $("visionResultContainer").innerHTML = `<div class="badge badge-warn">Falta Imagen</div> <p>Primero selecciona una foto RGB o pulsa "Generar Imagen de Prueba".</p>`;
      return;
    }
    if (state.visionMode === "sam" && !state.samBoxes.length) {
      $("visionResultContainer").innerHTML = `<div class="badge badge-warn">Dibuja al menos 1 planta</div> <p>Arrastra el mouse sobre la imagen para marcar la caja <code>bbox_xyxy</code> de al menos una planta.</p>`;
      return;
    }

    const fd = new FormData();
    fd.append("file", state.loadedImageBlob, state.loadedImageName);
    let url = "/api/vision/analyze";
    if (state.visionMode === "vari") {
      fd.append("include_images", "true");
      if (state.roiNorm) fd.append("roi", state.roiNorm.join(","));
    } else {
      url = "/api/vision/plant-instances";
      fd.append("plants_json", JSON.stringify({ plants: state.samBoxes }));
      fd.append("include_overlay", "true");
      fd.append("imgsz", $("samImgsz").value);
    }

    $("visionLoadingBar").classList.remove("hidden");
    $("btnRunVision").disabled = true;
    try {
      const res = await fetch(url, { method: "POST", headers: authHeaders(), body: fd });
      const data = await res.json();
      $("visionRawJson").textContent = JSON.stringify(data, null, 2);
      if (!res.ok) {
        $("visionResultContainer").innerHTML = `<div class="badge badge-high">HTTP ${res.status}</div> <p>${escapeHtml(data.detail || data.error || JSON.stringify(data))}</p>`;
        return;
      }
      if (state.visionMode === "vari") renderVariResults(data);
      else renderSamResults(data);
    } catch (err) {
      $("visionResultContainer").innerHTML = `<div class="badge badge-high">Error</div> <p>${escapeHtml(err.message)}</p>`;
    } finally {
      $("visionLoadingBar").classList.add("hidden");
      $("btnRunVision").disabled = false;
    }
  });

  function renderVariResults(data) {
    const m = data.metrics || {};
    const auto = data.automatic_leaf_review || {};
    $("visDiagBadge").textContent = data.assessment?.diagnosis || "no_concluyente";

    if (m.vari_mean_on_green != null) {
      $("kpiVariValue").textContent = String(m.vari_mean_on_green);
      $("kpiVariMeta").textContent = `Cobertura verde: ${m.green_cover_percent_heuristic}% · no_concluyente`;
    }

    const layers = data.visualizations_base64_png || {};
    const layerNames = Object.keys(layers);
    if (layerNames.length) {
      $("visionLayerTabs").classList.remove("hidden");
      $("visionPreviewWrap").classList.remove("hidden");
      $("visionLayerTabs").innerHTML = layerNames
        .map((name, i) => `<button class="btn btn-secondary btn-xs ${i === 0 ? "active" : ""}" data-layer="${escapeHtml(name)}">${escapeHtml(name)}</button>`)
        .join("");
      $("visionLayerImg").src = `data:image/png;base64,${layers[layerNames[0]]}`;
      $("visionLayerTabs").querySelectorAll("[data-layer]").forEach((btn) => {
        btn.onclick = () => {
          $("visionLayerImg").src = `data:image/png;base64,${layers[btn.dataset.layer]}`;
        };
      });
    }

    $("visionResultContainer").innerHTML = `
      <div class="metric-mini-grid">
        <div class="metric-mini"><span>Cobertura Verde</span><strong class="mono">${escapeHtml(m.green_cover_percent_heuristic)}%</strong></div>
        <div class="metric-mini"><span>VARI Promedio</span><strong class="mono">${escapeHtml(m.vari_mean_on_green ?? "N/A")}</strong></div>
        <div class="metric-mini"><span>VARI P10 / P90</span><strong class="mono">${escapeHtml(m.vari_p10_on_green ?? "—")} / ${escapeHtml(m.vari_p90_on_green ?? "—")}</strong></div>
        <div class="metric-mini"><span>Candidatos Hoja</span><strong class="mono">${escapeHtml(auto.leaf_candidates_detected ?? 0)}</strong></div>
      </div>
      <div class="alert-item">
        <div><strong>Nota agronómica:</strong> ${escapeHtml(data.assessment?.note || "")}</div>
        <div class="muted-small" style="margin-top:0.25rem;"><strong>Acción sugerida:</strong> ${escapeHtml(data.assessment?.recommendation || "")}</div>
      </div>
    `;
  }

  function renderSamResults(data) {
    $("visDiagBadge").textContent = data.diagnosis || "no_concluyente";
    $("visionLayerTabs").classList.add("hidden");
    if (data.overlay_base64_jpeg) {
      $("visionPreviewWrap").classList.remove("hidden");
      $("visionLayerImg").src = `data:image/jpeg;base64,${data.overlay_base64_jpeg}`;
    }

    const plantsHtml = (data.plants || [])
      .map((p) => {
        const leaves = (p.leaves || [])
          .slice(0, 6)
          .map((lf, idx) => {
            const c = lf.color_metrics || lf;
            const g = c.greenish_percent ?? 0;
            const y = c.yellowish_percent ?? 0;
            const b = c.brownish_percent ?? 0;
            return `<div style="margin-top:0.4rem;font-size:0.78rem;">
              <div class="slider-head"><span class="mono">Propuesta #${idx + 1}</span><span class="mono">Verde ${g}% · Amar. ${y}% · Marrón ${b}%</span></div>
              <div class="color-bar">
                <div style="width:${g}%;background:#16a34a;"></div>
                <div style="width:${y}%;background:#eab308;"></div>
                <div style="width:${b}%;background:#92400e;"></div>
              </div>
            </div>`;
          })
          .join("");
        return `<div class="alert-item">
          <div class="alert-item-head">
            <strong class="mono">${escapeHtml(p.plant_id)}</strong>
            <span class="badge badge-low">${escapeHtml(p.candidate_count ?? (p.leaves || []).length)} máscaras candidatas</span>
          </div>
          ${leaves || "<div class='muted-small'>Sin propuestas que superen el filtro heurístico.</div>"}
        </div>`;
      })
      .join("");

    $("visionResultContainer").innerHTML = `<div class="stack-list">${plantsHtml}</div>`;
  }

  // ==================== TASKS QUEUE (APK / SQLITE IDEMPOTENCY SIMULATION) ====================
  function saveTasks() {
    localStorage.setItem("agroalerta_tasks_v1", JSON.stringify(state.tasks));
    $("taskCountBadge").textContent = String(state.tasks.length);
    renderTasks();
  }

  function addTask(title, location, priority) {
    state.tasks.unshift({
      client_uuid: uuidV4(),
      title,
      location,
      priority,
      status: "pendiente_verificacion",
      created_at: new Date().toISOString(),
    });
    saveTasks();
  }

  function renderTasks() {
    const box = $("tasksListContainer");
    if (!state.tasks.length) {
      box.innerHTML = `<div class="empty-state">No hay tareas registradas. Puedes crearlas desde cualquier alerta de sensores o manualmente arriba.</div>`;
      return;
    }
    box.innerHTML = state.tasks
      .map(
        (t, idx) => `
      <div class="alert-item">
        <div class="alert-item-head">
          <strong>${escapeHtml(t.title)}</strong>
          <span class="badge ${t.status === "completada" ? "badge-ok" : t.priority === "alta" ? "badge-high" : "badge-medium"}">${escapeHtml(t.status)}</span>
        </div>
        <div class="mono muted-small">Parcela: ${escapeHtml(t.location)} · UUID: ${escapeHtml(t.client_uuid)}</div>
        <div style="margin-top:0.4rem;display:flex;gap:0.4rem;">
          <button class="btn btn-secondary btn-xs" data-toggle-task="${idx}">${t.status === "completada" ? "Reabrir" : "✓ Marcar Verificada"}</button>
          <button class="btn btn-ghost btn-xs" data-remove-task="${idx}">Eliminar</button>
        </div>
      </div>`
      )
      .join("");

    box.querySelectorAll("[data-toggle-task]").forEach((b) => {
      b.onclick = () => {
        const item = state.tasks[Number(b.dataset.toggleTask)];
        item.status = item.status === "completada" ? "pendiente_verificacion" : "completada";
        saveTasks();
      };
    });
    box.querySelectorAll("[data-remove-task]").forEach((b) => {
      b.onclick = () => {
        state.tasks.splice(Number(b.dataset.removeTask), 1);
        saveTasks();
      };
    });
  }

  $("manualTaskForm").addEventListener("submit", (ev) => {
    ev.preventDefault();
    addTask($("taskTitleInput").value.trim(), $("taskLocationInput").value.trim(), $("taskPriorityInput").value);
    $("taskTitleInput").value = "";
  });

  $("btnClearTasks").addEventListener("click", () => {
    state.tasks = [];
    saveTasks();
  });

  $("btnExportTasks").addEventListener("click", () => {
    const blob = new Blob([JSON.stringify(state.tasks, null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "agroalerta_tareas_campo.json";
    a.click();
  });

  // ==================== BOOT ====================
  initMap();
  redrawCanvas();
  saveTasks();
  refreshStatus();
  loadProfiles();
  loadSampleJson("example");
})();
