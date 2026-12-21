// GaggiMate Lovelace card: custom:gaggimate-card
const CARD_VERSION = "0.1.0";

const KEYS = {
  temp: "sensor.current_temperature",
  targetTemp: "sensor.target_temperature",
  setpoint: "number.target_temperature_setpoint",
  pressure: "sensor.current_pressure",
  targetPressure: "sensor.target_pressure",
  flow: "sensor.pump_flow",
  puckFlow: "sensor.puck_flow",
  heater: "sensor.heater_power",
  weight: "sensor.current_weight",
  shotProgress: "sensor.shot_volume_progress",
  targetVolume: "sensor.target_shot_volume",
  status: "sensor.status",
  phase: "sensor.process_phase",
  tank: "sensor.tank_level",
  steamTemp: "sensor.steam_temperature",
  targetSteamTemp: "sensor.target_steam_temperature",
  modeSelect: "select.mode",
  profileSelect: "select.profile",
  active: "switch.machine_active",
  steamHeater: "switch.steam_heater",
  grind: "switch.grind",
  startBrew: "button.start_brew",
  stopBrew: "button.stop_brew",
  flush: "button.flush",
  tare: "button.tare_scale",
  confirmPending: "binary_sensor.brew_confirmation_pending",
  confirmBrew: "button.confirm_brew",
  cancelConfirm: "button.cancel_brew_confirmation",
  sysState: "sensor.system_state",
};

const WARNINGS = {
  water_tank_low: "Water tank low",
  temperature_not_stable: "Temperature not stable",
  steam_switch_left_on: "Steam switch left on",
  flush_recommended: "Flush recommended",
  scale_not_connected: "Scale not connected",
  scale_battery_low: "Scale battery low",
  backflush_due: "Backflush due",
  descaling_due: "Descaling due",
};

const WARNING_KEY_LABELS = {
  waterTank: "Water tank low",
  tempStable: "Temperature not stable",
  steamSwitch: "Steam switch left on",
  flush: "Flush recommended",
  scaleConnected: "Scale not connected",
  scaleBattery: "Scale battery low",
  backflush: "Backflush due",
  descaling: "Descaling due",
};

const MODE_ICONS = {
  Standby: "mdi:power-standby",
  Brew: "mdi:coffee",
  Steam: "mdi:weather-windy",
  "Hot Water": "mdi:water",
  Grind: "mdi:grain",
};

const STATUS_TONE = {
  Idle: "idle",
  Brewing: "brew",
  Steaming: "steam",
  Grinding: "grind",
  "Pouring Water": "water",
};

const BAD = new Set(["unavailable", "unknown", "", undefined, null]);
const num = (s) => (s && !BAD.has(s.state) && !isNaN(parseFloat(s.state)) ? parseFloat(s.state) : null);
const fmt = (v, d = 1) => (v === null || v === undefined ? "–" : v.toFixed(d));
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));

class GaggiMateCard extends HTMLElement {
  static getStubConfig() {
    return {};
  }

  static getConfigElement() {
    return document.createElement("gaggimate-card-editor");
  }

  setConfig(config) {
    this._config = { show_chart: true, show_stats: true, ...config };
    this._ids = null;
    this._built = false;
    this._shot = { points: [], active: false, start: 0, lastElapsed: 0, lastAt: 0 };
  }

  getCardSize() {
    return 7;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6, rows: "auto" };
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._ids) this._ids = this._resolve(hass);
    if (!this._ids) {
      this._renderMissing();
      return;
    }
    if (!this._built) this._build();
    this._update();
  }

  connectedCallback() {
    this._tick = setInterval(() => this._tickTimer(), 100);
  }

  disconnectedCallback() {
    clearInterval(this._tick);
  }

  // Finds the entity-id prefix from config, the device, or the first gaggimate entity.
  _resolve(hass) {
    let prefix = this._config.entity_prefix;
    if (!prefix) {
      const reg = Object.values(hass.entities || {});
      const anchor = reg.find(
        (e) =>
          e.entity_id.startsWith("sensor.") &&
          e.entity_id.endsWith("_current_temperature") &&
          (this._config.device ? e.device_id === this._config.device : e.platform === "gaggimate"),
      );
      if (anchor) {
        prefix = anchor.entity_id.slice("sensor.".length, -"_current_temperature".length);
        this._deviceId = anchor.device_id;
      }
    }
    if (!prefix || !hass.states[`sensor.${prefix}_current_temperature`]) return null;
    const ids = {};
    for (const [k, v] of Object.entries(KEYS)) {
      const [domain, key] = v.split(".");
      ids[k] = `${domain}.${prefix}_${key}`;
    }
    ids.warnings = Object.keys(WARNINGS).map((k) => [k, `sensor.${prefix}_${k}`]);
    this._prefix = prefix;
    return ids;
  }

  _s(key) {
    return this._hass.states[this._ids[key]];
  }

  _has(key) {
    return !!this._hass.states[this._ids[key]];
  }

  _call(domain, service, entityKey, data = {}) {
    const entity_id = this._ids[entityKey];
    this._hass.callService(domain, service, { entity_id, ...data }).catch?.((err) => this._toast(err.message || String(err)));
  }

  _toast(message) {
    this.dispatchEvent(new CustomEvent("hass-notification", { detail: { message }, bubbles: true, composed: true }));
  }

  _renderMissing() {
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    this.shadowRoot.innerHTML = `<ha-card><div style="padding:16px">No GaggiMate machine found. Install the GaggiMate integration, or set <code>entity_prefix</code> (e.g. <code>gaggimate</code>) in the card config.</div></ha-card>`;
  }

  _build() {
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    const c = this._config;
    const R = 84;
    const arcLen = 2 * Math.PI * R * 0.75;
    this._arcLen = arcLen;
    this.shadowRoot.innerHTML = `
      <style>${STYLES}</style>
      <ha-card>
        <div class="card" data-tone="idle">
          <header>
            <div class="title">
              <div class="name"></div>
              <div class="sub"><span class="pill"><i></i><span class="status">Idle</span></span><span class="phase"></span></div>
            </div>
            <button class="icon power" title="Machine on/off"><ha-icon icon="mdi:power"></ha-icon></button>
          </header>

          <nav class="modes"></nav>

          <section class="confirm" hidden>
            <ha-icon icon="mdi:alert-octagon"></ha-icon>
            <div class="msg"><b>Brew needs confirmation</b><span class="why"></span></div>
            <button class="ghost cancel">Cancel</button>
            <button class="solid confirm-btn">Brew anyway</button>
          </section>

          <section class="hero">
            <div class="gauge">
              <svg viewBox="0 6 200 172">
                <circle class="track" cx="100" cy="100" r="${R}" stroke-dasharray="${arcLen} 999" transform="rotate(135 100 100)"/>
                <circle class="fill" cx="100" cy="100" r="${R}" stroke-dasharray="0 999" transform="rotate(135 100 100)"/>
                <g class="target-tick"><line x1="100" y1="${100 - R - 9}" x2="100" y2="${100 - R + 9}"/></g>
              </svg>
              <div class="readout">
                <div class="big"><span class="temp">–</span><small>°C</small></div>
                <div class="tgt">
                  <button class="icon sm minus" title="Lower target"><ha-icon icon="mdi:minus"></ha-icon></button>
                  <span>target <b class="target">–</b>°</span>
                  <button class="icon sm plus" title="Raise target"><ha-icon icon="mdi:plus"></ha-icon></button>
                </div>
                <div class="heater"><span style="width:0%"></span></div>
                <div class="heater-l">heater <b class="heater-v">0</b>%</div>
              </div>
              <div class="steam-chip" hidden><ha-icon icon="mdi:weather-windy"></ha-icon><span class="steam-v">–</span>°</div>
            </div>

            <div class="shot" hidden>
              <div class="shot-head">
                <div class="timer"><span class="secs">0.0</span><small>s</small></div>
                <div class="yield">
                  <div class="yield-v"><b class="w">–</b> <span class="wt"></span> g</div>
                  <div class="bar"><span style="width:0%"></span></div>
                </div>
              </div>
              ${c.show_chart ? `<svg class="chart" viewBox="0 0 300 120" preserveAspectRatio="none">
                <g class="grid"></g>
                <path class="tp"/><path class="wa"/><path class="w"/><path class="f"/><path class="p"/>
              </svg>
              <div class="legend"><span class="lp">pressure</span><span class="lf">flow</span><span class="lw">weight</span><span class="last"></span></div>` : ""}
            </div>
          </section>

          ${c.show_stats ? `<section class="stats">
            <div class="stat s-p"><label>Pressure</label><div><b>–</b><small>bar</small></div><i><span></span></i></div>
            <div class="stat s-f"><label>Flow</label><div><b>–</b><small>ml/s</small></div><i><span></span></i></div>
            <div class="stat s-w"><label>Weight</label><div><b>–</b><small>g</small></div><i><span></span></i></div>
            <div class="stat s-t"><label>Tank</label><div><b>–</b><small>%</small></div><i><span></span></i></div>
          </section>` : ""}

          <section class="warnings"></section>

          <section class="profile">
            <ha-icon icon="mdi:chart-bell-curve-cumulative"></ha-icon>
            <select class="profile-sel"></select>
            <span class="vol"></span>
          </section>

          <footer>
            <button class="primary"><ha-icon icon="mdi:coffee"></ha-icon><span>Start brew</span></button>
            <button class="secondary flush" title="Flush"><ha-icon icon="mdi:water-sync"></ha-icon><span>Flush</span></button>
            <button class="secondary tare" title="Tare scale" hidden><ha-icon icon="mdi:scale-balance"></ha-icon><span>Tare</span></button>
          </footer>

          <div class="offline" hidden><ha-icon icon="mdi:lan-disconnect"></ha-icon><span>Machine offline</span></div>
        </div>
      </ha-card>`;
    const $ = (s) => this.shadowRoot.querySelector(s);
    this._el = {
      card: $(".card"), name: $(".name"), status: $(".status"), phase: $(".phase"), power: $(".power"),
      modes: $(".modes"), confirm: $(".confirm"), why: $(".why"), fill: $(".fill"), tick: $(".target-tick"),
      temp: $(".temp"), target: $(".target"), heaterBar: $(".heater span"), heaterV: $(".heater-v"),
      steamChip: $(".steam-chip"), steamV: $(".steam-v"), gauge: $(".gauge"), shot: $(".shot"),
      secs: $(".secs"), w: $(".yield .w"), wt: $(".wt"), yieldBar: $(".yield .bar span"),
      chart: $(".chart"), last: $(".last"), warnings: $(".warnings"), profileSel: $(".profile-sel"),
      vol: $(".vol"), primary: $(".primary"), flush: $(".flush"), tare: $(".tare"), offline: $(".offline"),
    };
    const e = this._el;
    e.power.onclick = () => this._call("switch", "toggle", "active");
    $(".minus").onclick = () => this._nudgeTarget(-1);
    $(".plus").onclick = () => this._nudgeTarget(1);
    $(".cancel").onclick = () => this._call("button", "press", "cancelConfirm");
    $(".confirm-btn").onclick = () => this._call("button", "press", "confirmBrew");
    e.flush.onclick = () => this._call("button", "press", "flush");
    e.tare.onclick = () => this._call("button", "press", "tare");
    e.primary.onclick = () => this._primaryAction();
    e.profileSel.onchange = (ev) => this._call("select", "select_option", "profileSelect", { option: ev.target.value });
    this._built = true;
  }

  _nudgeTarget(delta) {
    const s = this._s("setpoint");
    const v = num(s) ?? num(this._s("targetTemp"));
    if (v === null) return;
    const step = s?.attributes?.step || 1;
    this._call("number", "set_value", "setpoint", { value: v + delta * step });
  }

  _primaryAction() {
    const st = this._s("status")?.state;
    const mode = this._s("modeSelect")?.state;
    if (st === "Grinding" && this._has("grind")) return this._call("switch", "turn_off", "grind");
    if (st && st !== "Idle") return this._call("button", "press", "stopBrew");
    if (mode === "Standby") return this._call("switch", "turn_on", "active");
    if (mode === "Grind" && this._has("grind")) return this._call("switch", "turn_on", "grind");
    return this._call("button", "press", "startBrew");
  }

  _update() {
    const e = this._el;
    const h = this._hass;
    const temp = num(this._s("temp"));
    const rawTarget = num(this._s("setpoint")) ?? num(this._s("targetTemp"));
    const target = rawTarget > 0 ? rawTarget : null;
    const status = this._s("status")?.state || "Idle";
    const mode = this._s("modeSelect")?.state || this._s("status")?.state;
    const offline = BAD.has(this._s("temp")?.state);

    e.offline.hidden = !offline;
    e.card.dataset.tone = offline ? "off" : mode === "Standby" && status === "Idle" ? "standby" : STATUS_TONE[status] || "idle";

    const dev = this._deviceId && h.devices?.[this._deviceId];
    e.name.textContent = this._config.name || dev?.name_by_user || dev?.name || "GaggiMate";
    e.status.textContent = offline ? "Offline" : mode === "Standby" && status === "Idle" ? "Standby" : status;
    const phase = this._s("phase")?.state;
    e.phase.textContent = status !== "Idle" && phase && !BAD.has(phase) ? phase : "";
    e.power.classList.toggle("on", this._s("active")?.state === "on");

    this._updateModes(mode);

    // Temperature gauge (scale 0..max(160, target+10)).
    const max = 160;
    const frac = temp === null ? 0 : clamp(temp / max, 0, 1);
    e.fill.setAttribute("stroke-dasharray", `${frac * this._arcLen} 999`);
    e.tick.style.display = target === null ? "none" : "";
    if (target !== null) e.tick.setAttribute("transform", `rotate(${-135 + clamp(target / max, 0, 1) * 270} 100 100)`);
    e.temp.textContent = fmt(temp, 1);
    e.target.textContent = target === null ? "–" : Math.round(target);
    const near = temp !== null && target !== null && Math.abs(temp - target) <= 1.5;
    e.gauge.classList.toggle("ready", near);
    const heater = num(this._s("heater")) ?? 0;
    e.heaterBar.style.width = `${clamp(heater, 0, 100)}%`;
    e.heaterV.textContent = Math.round(heater);
    const steamT = num(this._s("steamTemp"));
    e.steamChip.hidden = steamT === null;
    e.steamV.textContent = fmt(steamT, 0);

    // Shot tracking.
    const pressure = num(this._s("pressure"));
    const flow = num(this._s("puckFlow")) ?? num(this._s("flow"));
    const weight = num(this._s("weight")) ?? num(this._s("shotProgress"));
    const targetVol = num(this._s("targetVolume"));
    const brewing = status === "Brewing";
    const elapsed = this._s("status")?.attributes?.elapsed_seconds;
    this._trackShot(brewing, elapsed, pressure, flow, weight, num(this._s("targetPressure")));
    const showShot = brewing || (this._shot.points.length > 3 && Date.now() - this._shot.endedAt < 120000);
    e.gauge.hidden = showShot;
    e.shot.hidden = !showShot;
    e.w.textContent = fmt(weight, 1);
    e.wt.textContent = targetVol ? `/ ${fmt(targetVol, 0)}` : "";
    e.yieldBar.style.width = targetVol && weight !== null ? `${clamp((weight / targetVol) * 100, 0, 100)}%` : "0%";
    if (showShot) this._drawChart(targetVol);
    if (e.last) e.last.textContent = brewing ? "" : "last shot";

    // Stats.
    const stat = (cls, v, d, scale) => {
      const el = this.shadowRoot.querySelector(`.${cls}`);
      if (!el) return;
      el.querySelector("b").textContent = fmt(v, d);
      el.querySelector("i span").style.width = `${v === null ? 0 : clamp((v / scale) * 100, 0, 100)}%`;
    };
    stat("s-p", pressure, 1, 12);
    stat("s-f", flow, 1, 8);
    stat("s-w", weight, 1, targetVol || 40);
    const tank = num(this._s("tank"));
    stat("s-t", tank, 0, 100);
    this.shadowRoot.querySelector(".s-t")?.classList.toggle("low", tank !== null && tank < 20);

    this._updateConfirm();
    this._updateWarnings();
    this._updateProfile(targetVol);
    this._updateActions(status, mode, offline);
  }

  _updateModes(current) {
    const sel = this._s("modeSelect");
    const opts = sel?.attributes?.options || ["Standby", "Brew", "Steam", "Hot Water", "Grind"];
    const key = opts.join("|");
    if (this._modesKey !== key) {
      this._modesKey = key;
      this._el.modes.innerHTML = opts
        .map((o) => `<button data-mode="${o}"><ha-icon icon="${MODE_ICONS[o] || "mdi:circle"}"></ha-icon><span>${o}</span></button>`)
        .join("");
      this._el.modes.querySelectorAll("button").forEach((b) => {
        b.onclick = () => this._call("select", "select_option", "modeSelect", { option: b.dataset.mode });
      });
    }
    this._el.modes.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.mode === current));
  }

  _updateConfirm() {
    const s = this._s("confirmPending");
    const on = s?.state === "on";
    this._el.confirm.hidden = !on;
    if (on) {
      const keys = (s.attributes.warnings || []).map((w) => WARNING_KEY_LABELS[w.key] || w.key);
      this._el.why.textContent = keys.length ? keys.join(" · ") : "A warning is active";
    }
  }

  _updateWarnings() {
    const active = this._ids.warnings
      .filter(([, id]) => this._hass.states[id]?.state === "Active")
      .map(([k]) => WARNINGS[k]);
    const key = active.join("|");
    if (this._warnKey === key) return;
    this._warnKey = key;
    this._el.warnings.innerHTML = active.map((w) => `<span class="warn"><ha-icon icon="mdi:alert-circle-outline"></ha-icon>${w}</span>`).join("");
  }

  _updateProfile(targetVol) {
    const sel = this._s("profileSelect");
    const el = this._el.profileSel;
    const opts = sel?.attributes?.options || [];
    const key = opts.join("|");
    if (this._profKey !== key) {
      this._profKey = key;
      el.innerHTML = opts.map((o) => `<option></option>`).join("");
      [...el.options].forEach((o, i) => (o.value = o.textContent = opts[i]));
    }
    if (sel && el.value !== sel.state && this.shadowRoot.activeElement !== el) el.value = sel.state;
    this._el.vol.textContent = targetVol ? `${fmt(targetVol, 0)} g` : "";
  }

  _updateActions(status, mode, offline) {
    const e = this._el;
    let icon = "mdi:coffee";
    let label = "Start brew";
    let tone = "go";
    if (status === "Grinding") [icon, label, tone] = ["mdi:stop", "Stop grind", "stop"];
    else if (status !== "Idle") [icon, label, tone] = ["mdi:stop", `Stop ${status.toLowerCase()}`, "stop"];
    else if (mode === "Standby") [icon, label, tone] = ["mdi:power", "Wake up", "wake"];
    else if (mode === "Grind" && this._has("grind")) [icon, label] = ["mdi:grain", "Grind"];
    else if (mode === "Steam") [icon, label] = ["mdi:weather-windy", "Start steam"];
    else if (mode === "Hot Water") [icon, label] = ["mdi:water", "Pour water"];
    e.primary.dataset.tone = tone;
    e.primary.disabled = offline || tone === "hint";
    e.primary.querySelector("ha-icon").setAttribute("icon", icon);
    e.primary.querySelector("span").textContent = label;
    e.flush.disabled = offline || status !== "Idle";
    e.tare.hidden = !this._has("tare");
  }

  _trackShot(brewing, elapsed, p, f, w, tp) {
    const shot = this._shot;
    const now = Date.now();
    if (brewing && !shot.active) {
      shot.active = true;
      shot.points = [];
      shot.start = now - (elapsed || 0) * 1000;
    }
    if (!brewing && shot.active) {
      shot.active = false;
      shot.endedAt = now;
    }
    if (!brewing) return;
    if (typeof elapsed === "number") {
      shot.lastElapsed = elapsed;
      shot.lastAt = now;
    }
    const t = typeof elapsed === "number" ? elapsed : (now - shot.start) / 1000;
    const last = shot.points[shot.points.length - 1];
    if (!last || t - last.t >= 0.2) shot.points.push({ t, p, f, w, tp });
  }

  _tickTimer() {
    if (!this._built || !this._shot) return;
    const s = this._shot;
    let t;
    if (s.active) t = s.lastAt ? s.lastElapsed + (Date.now() - s.lastAt) / 1000 : (Date.now() - s.start) / 1000;
    else t = s.points.length ? s.points[s.points.length - 1].t : 0;
    this._el.secs.textContent = t.toFixed(1);
  }

  _drawChart(targetVol) {
    const svg = this._el.chart;
    if (!svg) return;
    const pts = this._shot.points;
    const W = 300;
    const H = 120;
    const tMax = Math.max(30, Math.ceil((pts[pts.length - 1]?.t || 0) / 5) * 5);
    const wMax = Math.max(targetVol ? targetVol * 1.15 : 40, ...pts.map((q) => q.w || 0));
    const x = (t) => (t / tMax) * W;
    const y = (v, m) => H - 4 - (clamp(v, 0, m) / m) * (H - 10);
    const line = (key, m) =>
      pts.filter((q) => q[key] !== null && q[key] !== undefined).map((q, i) => `${i ? "L" : "M"}${x(q.t).toFixed(1)},${y(q[key], m).toFixed(1)}`).join("");
    const wl = line("w", wMax);
    svg.querySelector(".p").setAttribute("d", line("p", 12));
    svg.querySelector(".f").setAttribute("d", line("f", 12));
    svg.querySelector(".tp").setAttribute("d", line("tp", 12));
    svg.querySelector(".w").setAttribute("d", wl);
    const wpts = pts.filter((q) => q.w !== null && q.w !== undefined);
    svg.querySelector(".wa").setAttribute("d", wl && wpts.length ? `${wl}L${x(wpts[wpts.length - 1].t)},${H}L${x(wpts[0].t)},${H}Z` : "");
    if (this._gridMax !== tMax) {
      this._gridMax = tMax;
      let g = "";
      for (let b = 3; b < 12; b += 3) g += `<line x1="0" x2="${W}" y1="${y(b, 12)}" y2="${y(b, 12)}"/>`;
      for (let t = 10; t < tMax; t += 10) g += `<line y1="0" y2="${H}" x1="${x(t)}" x2="${x(t)}"/>`;
      svg.querySelector(".grid").innerHTML = g;
    }
  }
}

const STYLES = `
:host { display:block; }
ha-card { overflow:hidden; }
.card {
  --ink:var(--primary-text-color, #e1e1e1); --mute:var(--secondary-text-color, #9b9b9b);
  --line:var(--divider-color, rgba(127,127,127,.2)); --surface:var(--secondary-background-color, rgba(127,127,127,.1));
  --on:var(--text-primary-color, #fff); --accent:var(--primary-color, #03a9f4); --err:var(--error-color, #db4437);
  --p:#2196f3; --f:#4caf50; --w:#ff9800;
  position:relative; padding:16px; color:var(--ink); display:flex; flex-direction:column; gap:14px;
  font-family: var(--paper-font-body1_-_font-family, inherit); container-type:inline-size;
}
.card[data-tone="brew"] { --accent:var(--state-active-color, #ff9800); }
.card[data-tone="steam"] { --accent:#9e9e9e; }
.card[data-tone="water"] { --accent:#2196f3; }
.card[data-tone="grind"] { --accent:#8d6e63; }
.card[data-tone="standby"] { --accent:var(--disabled-text-color, #8a8a8a); }
button { font:inherit; color:inherit; cursor:pointer; border:0; background:none; -webkit-tap-highlight-color:transparent; }
button:disabled { opacity:.38; cursor:default; }
ha-icon { --mdc-icon-size:20px; display:inline-flex; }

header { display:flex; align-items:center; gap:12px; }
.title { flex:1; min-width:0; }
.name { font-size:1.15rem; font-weight:600; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.sub { display:flex; align-items:center; gap:8px; margin-top:4px; font-size:.8rem; color:var(--mute); }
.pill { display:inline-flex; align-items:center; gap:6px; padding:2px 9px 2px 7px; border-radius:99px; background:var(--surface); color:var(--ink); font-weight:600; }
.pill i { width:7px; height:7px; border-radius:50%; background:var(--accent); }
.icon { width:40px; height:40px; border-radius:50%; display:grid; place-items:center; background:var(--surface); transition:background .2s; }
.icon:hover { background:var(--line); }
.icon.sm { width:28px; height:28px; } .icon.sm ha-icon { --mdc-icon-size:16px; }
.power.on { background:var(--accent); color:var(--on); }

.modes { display:flex; gap:4px; padding:4px; border-radius:14px; background:var(--surface); }
.modes button { flex:1; display:flex; flex-direction:column; align-items:center; gap:2px; padding:7px 2px; border-radius:10px;
  font-size:.7rem; color:var(--mute); transition:.2s; min-width:0; }
.modes button span { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; max-width:100%; }
.modes button:hover { color:var(--ink); }
.modes button.on { background:var(--accent); color:var(--on); }

.confirm { display:flex; align-items:center; gap:10px; padding:10px 12px; border-radius:12px; background:var(--surface); }
.confirm > ha-icon { color:var(--err); }
.confirm .msg { flex:1; display:flex; flex-direction:column; font-size:.82rem; }
.confirm .why { color:var(--mute); }
.ghost, .solid { padding:7px 12px; border-radius:9px; font-size:.8rem; font-weight:600; }
.ghost { border:1px solid var(--line); }
.solid { background:var(--err); color:#fff; }

.hero { position:relative; min-height:190px; display:grid; }
.gauge { position:relative; display:grid; place-items:center; }
.gauge svg { width:min(230px, 100%); }
.gauge circle { fill:none; stroke-width:12; stroke-linecap:round; }
.track { stroke:var(--surface); }
.fill { stroke:var(--accent); transition: stroke-dasharray .8s cubic-bezier(.2,.8,.2,1); }
.target-tick line { stroke:var(--ink); stroke-width:3; stroke-linecap:round; opacity:.85; }
.target-tick { transition: transform .5s; }
.readout { position:absolute; inset:0; display:flex; flex-direction:column; align-items:center; justify-content:center; gap:4px; padding-top:6px; }
.big { font-size:3rem; font-weight:300; line-height:1; letter-spacing:-.03em; font-variant-numeric:tabular-nums; }
.big small { font-size:1rem; color:var(--mute); margin-left:2px; vertical-align:top; }
.tgt { display:flex; align-items:center; gap:8px; color:var(--mute); font-size:.82rem; }
.tgt b { color:var(--ink); font-variant-numeric:tabular-nums; }
.heater { width:84px; height:3px; border-radius:3px; background:var(--surface); overflow:hidden; margin-top:6px; }
.heater span { display:block; height:100%; background:var(--accent); transition: width .6s; }
.heater-l { font-size:.68rem; color:var(--mute); text-transform:uppercase; letter-spacing:.08em; }
.steam-chip { position:absolute; right:0; top:4px; display:flex; align-items:center; gap:4px; font-size:.8rem; color:var(--mute);
  padding:4px 9px; border-radius:99px; background:var(--surface); }

.shot { display:flex; flex-direction:column; gap:8px; }
.shot-head { display:flex; align-items:flex-end; gap:16px; }
.timer { font-size:3rem; font-weight:300; line-height:1; letter-spacing:-.03em; font-variant-numeric:tabular-nums; min-width:5ch; }
.timer small { font-size:1rem; color:var(--mute); margin-left:2px; }
.yield { flex:1; display:flex; flex-direction:column; gap:6px; padding-bottom:6px; }
.yield-v { font-size:.9rem; color:var(--mute); font-variant-numeric:tabular-nums; }
.yield-v b { color:var(--w); font-size:1.4rem; font-weight:600; }
.bar { height:6px; border-radius:6px; background:var(--surface); overflow:hidden; }
.bar span { display:block; height:100%; border-radius:6px; background:var(--w); transition: width .4s; }
.chart { width:100%; height:120px; border-radius:10px; background:var(--surface); }
.chart path { fill:none; stroke-width:2; vector-effect:non-scaling-stroke; stroke-linejoin:round; stroke-linecap:round; }
.chart .p { stroke:var(--p); stroke-width:2.4; } .chart .f { stroke:var(--f); }
.chart .w { stroke:var(--w); stroke-dasharray:4 3; } .chart .wa { display:none; }
.chart .tp { stroke:var(--p); opacity:.35; stroke-dasharray:2 4; }
.chart .grid line { stroke:var(--line); vector-effect:non-scaling-stroke; }
.legend { display:flex; gap:12px; font-size:.7rem; color:var(--mute); }
.legend span::before { content:""; display:inline-block; width:10px; height:3px; border-radius:2px; margin-right:5px; vertical-align:middle; }
.legend .lp::before { background:var(--p); } .legend .lf::before { background:var(--f); } .legend .lw::before { background:var(--w); }
.legend .last { margin-left:auto; } .legend .last::before { display:none; }

.stats { display:grid; grid-template-columns:repeat(4,1fr); gap:8px; }
.stat { padding:9px 10px 10px; border-radius:12px; background:var(--surface); display:flex; flex-direction:column; gap:3px; min-width:0; }
.stat label { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; font-size:.65rem; text-transform:uppercase; letter-spacing:.08em; color:var(--mute); }
.stat div { font-variant-numeric:tabular-nums; white-space:nowrap; }
.stat b { font-size:1.15rem; font-weight:600; } .stat small { font-size:.7rem; color:var(--mute); margin-left:3px; }
.stat i { height:3px; border-radius:3px; background:var(--line); overflow:hidden; margin-top:3px; }
.stat i span { display:block; height:100%; transition: width .5s; }
.s-p i span { background:var(--p); } .s-f i span { background:var(--f); } .s-w i span { background:var(--w); } .s-t i span { background:var(--mute); }
.s-t.low i span { background:var(--err); } .s-t.low b { color:var(--err); }

.warnings { display:flex; flex-wrap:wrap; gap:6px; } .warnings:empty { display:none; }
.warn { display:inline-flex; align-items:center; gap:5px; font-size:.75rem; padding:4px 10px 4px 7px; border-radius:99px;
  background:var(--surface); color:var(--warning-color, #ffa600); }
.warn ha-icon { --mdc-icon-size:15px; }

.profile { display:flex; align-items:center; gap:10px; padding:4px 6px 4px 12px; border-radius:12px; background:var(--surface); color:var(--mute); }
.profile select { flex:1; min-width:0; appearance:none; background:transparent; color:var(--ink); border:0; font:inherit; font-weight:600; padding:9px 4px; cursor:pointer; outline:none; }
.profile select option { background:var(--card-background-color, #1c1c1c); color:var(--ink); }
.vol { font-size:.78rem; font-variant-numeric:tabular-nums; padding-right:8px; }

footer { display:flex; gap:8px; }
.primary { flex:1; display:flex; align-items:center; justify-content:center; gap:8px; padding:13px; border-radius:14px; font-weight:600;
  background:var(--accent); color:var(--on); transition:filter .2s; }
.primary:hover:not(:disabled) { filter:brightness(1.07); }
.primary[data-tone="stop"] { background:var(--err); color:#fff; }
.primary[data-tone="wake"] { background:var(--surface); color:var(--ink); }
.secondary { display:flex; align-items:center; gap:6px; padding:0 14px; border-radius:14px; background:var(--surface); font-size:.85rem; }
.secondary:hover:not(:disabled) { background:var(--line); }

.offline { position:absolute; inset:0; display:flex; flex-direction:column; align-items:center; justify-content:center; gap:8px;
  background:color-mix(in srgb, var(--ha-card-background, var(--card-background-color, #1c1c1c)) 85%, transparent); color:var(--mute); font-weight:600; z-index:2; }
.offline ha-icon { --mdc-icon-size:32px; }
[hidden] { display:none !important; }

@container (max-width: 380px) { .secondary { padding:0 13px; } .secondary span { display:none; } .stat { padding:8px; } .stat label { letter-spacing:.03em; } .modes button span { font-size:.64rem; } }
@container (max-width: 300px) { .stats { grid-template-columns:repeat(2,1fr); } }
`;

const editorSchema = (machines) => [
  { name: "device", selector: { select: { mode: "dropdown", options: machines } } },
  { name: "name", selector: { text: {} } },
  {
    type: "grid",
    name: "",
    schema: [
      { name: "show_chart", selector: { boolean: {} } },
      { name: "show_stats", selector: { boolean: {} } },
    ],
  },
];

const EDITOR_LABELS = {
  device: "Machine",
  name: "Title",
  show_chart: "Live shot graph",
  show_stats: "Pressure, flow, weight and tank tiles",
};

class GaggiMateCardEditor extends HTMLElement {
  setConfig(config) {
    this._config = config;
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  _render() {
    if (!this._hass || !this._config) return;
    if (!this._form) {
      this._form = document.createElement("ha-form");
      this._form.computeLabel = (s) => EDITOR_LABELS[s.name] ?? s.name;
      this._form.addEventListener("value-changed", (ev) => this._changed(ev.detail.value));
      this.appendChild(this._form);
    }
    const machines = this._machines();
    const key = machines.map((m) => m.value + m.label).join("|");
    if (this._machinesKey !== key) {
      this._machinesKey = key;
      this._form.schema = editorSchema(machines);
    }
    this._form.hass = this._hass;
    this._form.data = { show_chart: true, show_stats: true, ...this._config };
  }

  // Devices that own a GaggiMate current-temperature sensor, i.e. the machines the card can show.
  _machines() {
    const ids = new Set(
      Object.values(this._hass.entities || {})
        .filter((e) => e.platform === "gaggimate" && e.device_id && e.entity_id.endsWith("_current_temperature"))
        .map((e) => e.device_id),
    );
    return [...ids]
      .map((id) => {
        const d = this._hass.devices?.[id];
        return { value: id, label: d?.name_by_user || d?.name || id };
      })
      .sort((x, y) => x.label.localeCompare(y.label));
  }

  _changed(value) {
    const config = { ...value };
    // A picked machine replaces a hand-written prefix; empty fields drop out of the YAML.
    if (config.device !== this._config.device) delete config.entity_prefix;
    for (const k of ["device", "name"]) if (!config[k]) delete config[k];
    for (const k of ["show_chart", "show_stats"]) if (config[k] === true) delete config[k];
    this._config = config;
    this.dispatchEvent(new CustomEvent("config-changed", { detail: { config }, bubbles: true, composed: true }));
  }
}

customElements.define("gaggimate-card", GaggiMateCard);
customElements.define("gaggimate-card-editor", GaggiMateCardEditor);
window.customCards = window.customCards || [];
window.customCards.push({
  type: "gaggimate-card",
  name: "GaggiMate",
  description: "Espresso machine control: temperature, live shot graph, modes and profiles.",
  preview: true,
});
console.info(`%c GAGGIMATE-CARD %c v${CARD_VERSION} `, "background:#d4873f;color:#1d120a;font-weight:700", "background:#1d1612;color:#f6ece4");
