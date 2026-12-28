/* ESPHome Blackbox card: every node's outages on one time line, and what the
 * selected one is known to be. Reads `esphome_blackbox/outages`; sends nothing
 * to the nodes. Plain JavaScript, no build step. All text goes through
 * textContent: log lines and node names are never treated as markup. */

const DOMAIN = "esphome_blackbox";
const REFRESH_MS = 5 * 60 * 1000;
const SHORT_LINES = 4;
// From this many nodes at once, the card says to look at the network.
const NETWORK_NODES = 3;

const STRINGS = {
  en: {
    title: "ESPHome outages",
    none: "No outage in this period",
    count: (n) => (n === 1 ? "1 outage" : `${n} outages`),
    over: (h) => (h % 24 || h === 24 ? `over ${h} hours` : `over ${h / 24} days`),
    calm: (n) => (n === 1 ? "1 node without an outage: " : `${n} nodes without an outage: `),
    now: "now",
    network: "Connection lost",
    unexpected_restart: "Unexpected restart",
    chosen: "Update or requested restart",
    unknown: "Unknown cause",
    firmware_update: "Firmware update",
    restart: "Requested restart",
    ongoing: "Not back yet",
    group: (n, all) => `${n} nodes out of ${all} dropped off together`,
    why_group: "Look at the router or the access point rather than at this node.",
    why_network: "The node kept running, only its connection dropped.",
    why_unexpected_restart: "The node restarted without warning.",
    why_firmware_update: "The node came back with a different firmware.",
    why_restart: "The node said goodbye before restarting.",
    why_unknown: "The node has nothing that tells a restart from a lost connection. An uptime sensor would.",
    why_unknown_uptime: "Its uptime sensor did not answer in time to tell a restart from a lost connection.",
    why_ongoing: "The cause will be known once it is back.",
    lasted: (d) => `for ${d}`,
    since: (d) => `for ${d} so far`,
    reason: "Reason given by the node",
    signal: "Wi-Fi just before",
    others: "Dropped off at the same time",
    lines: "What it was saying before",
    no_lines: "It logged nothing before this outage.",
    before: (d) => `${d} before`,
    all_lines: (n) => `Show all ${n} lines`,
    prev: "Previous outage",
    next: "Next outage",
    loading: "Loading…",
    error: "ESPHome Blackbox does not answer. Is the integration set up?",
    editor_title: "Title",
    editor_hours: "Period",
    hours: (h) => (h <= 24 ? `${h} hours` : `${h / 24} days`),
    day: "d",
  },
  fr: {
    title: "Coupures ESPHome",
    none: "Aucune coupure sur cette période",
    count: (n) => (n === 1 ? "1 coupure" : `${n} coupures`),
    over: (h) => (h % 24 || h === 24 ? `sur ${h} heures` : `sur ${h / 24} jours`),
    calm: (n) => (n === 1 ? "1 nœud sans coupure : " : `${n} nœuds sans coupure : `),
    now: "maintenant",
    network: "Connexion perdue",
    unexpected_restart: "Redémarrage inattendu",
    chosen: "Mise à jour ou redémarrage demandé",
    unknown: "Cause inconnue",
    firmware_update: "Mise à jour du firmware",
    restart: "Redémarrage demandé",
    ongoing: "Pas encore revenu",
    group: (n, all) => `${n} nœuds sur ${all} coupés ensemble`,
    why_group: "Regardez plutôt du côté de la box ou du point d'accès que de ce nœud.",
    why_network: "Le nœud a continué de tourner, seule la connexion a lâché.",
    why_unexpected_restart: "Le nœud a redémarré sans prévenir.",
    why_firmware_update: "Le nœud est revenu avec un autre firmware.",
    why_restart: "Le nœud a prévenu avant de redémarrer.",
    why_unknown: "Rien sur ce nœud ne permet de distinguer un redémarrage d'une connexion perdue. Un capteur uptime le permettrait.",
    why_unknown_uptime: "Son capteur uptime n'a pas répondu à temps pour distinguer un redémarrage d'une connexion perdue.",
    why_ongoing: "La cause sera connue à son retour.",
    lasted: (d) => `pendant ${d}`,
    since: (d) => `depuis ${d}`,
    reason: "Raison donnée par le nœud",
    signal: "Wi-Fi juste avant",
    others: "Coupés au même moment",
    lines: "Ce qu'il disait avant",
    no_lines: "Il n'a rien écrit avant cette coupure.",
    before: (d) => `${d} avant`,
    all_lines: (n) => `Voir les ${n} lignes`,
    prev: "Coupure précédente",
    next: "Coupure suivante",
    loading: "Chargement…",
    error: "ESPHome Blackbox ne répond pas. L'intégration est-elle configurée ?",
    editor_title: "Titre",
    editor_hours: "Période",
    hours: (h) => (h <= 24 ? `${h} heures` : `${h / 24} jours`),
    day: "j",
  },
};

const stringsFor = (language) => STRINGS[String(language || "en").split("-")[0]] || STRINGS.en;

const CSS = `
:host { --net: #d95926; --boot: #8b2a6b; --own: #2a78d6; }
.dark { --net: #e8743b; --boot: #c65aa8; --own: #4a8fe0; }
ha-card { height: 100%; box-sizing: border-box; overflow: hidden; }
.body { padding: 16px; display: flex; flex-direction: column; gap: 14px; color: var(--primary-text-color); }
h2, h3 { margin: 0; font-weight: 500; }
h2 { font-size: 20px; line-height: 26px; }
h3 { font-size: 16px; line-height: 22px; }
.soft { color: var(--secondary-text-color); font-size: 14px; line-height: 20px; }
.row { display: flex; align-items: center; min-height: 36px; }
.name { flex: 0 0 36%; max-width: 140px; padding-right: 8px; box-sizing: border-box; font-size: 13px; line-height: 17px; overflow-wrap: anywhere; }
.track { flex: 1; min-width: 0; position: relative; align-self: stretch; min-height: 36px; margin: 0 8px; }
.track::before { content: ""; position: absolute; left: 0; right: 0; top: calc(50% - 1px); height: 2px; background: var(--divider-color); }
.band { position: absolute; top: 0; bottom: 0; width: 24px; margin-left: -12px; background: var(--net); opacity: .16; }
.n { flex: 0 0 28px; text-align: right; font-size: 14px; font-weight: 500; }
.axis { display: flex; justify-content: space-between; margin: -10px 36px 0 min(36%, 140px); padding-left: 8px; font-size: 12px; color: var(--secondary-text-color); }
button { font: inherit; color: inherit; cursor: pointer; }
button:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 1px; border-radius: 4px; }
.mark { position: absolute; top: calc(50% - 18px); height: 36px; min-width: 16px; margin-left: -8px; padding: 0 5px; border: 0; background: none; display: flex; align-items: center; }
.mark span { flex: 1; min-width: 6px; height: 18px; border-radius: 3px; box-sizing: border-box; }
.mark[aria-pressed="true"] { z-index: 1; }
.mark[aria-pressed="true"] span { height: 32px; box-shadow: 0 0 0 2px var(--ha-card-background, var(--card-background-color)), 0 0 0 3px var(--primary-text-color); }
.network { background: var(--net); }
.unexpected_restart { background: var(--boot); }
.chosen, .firmware_update, .restart { background: var(--own); }
.ongoing { background: var(--secondary-text-color); }
.unknown { background: var(--ha-card-background, var(--card-background-color)); border: 2px solid var(--secondary-text-color); }
.legend { display: flex; flex-wrap: wrap; gap: 4px 16px; font-size: 13px; line-height: 18px; color: var(--secondary-text-color); }
.legend > span { display: inline-flex; align-items: center; gap: 6px; }
.legend i { width: 6px; height: 14px; border-radius: 3px; box-sizing: border-box; }
.detail { border-top: 1px solid var(--divider-color); padding-top: 14px; display: flex; flex-direction: column; gap: 10px; }
.head { display: flex; align-items: center; gap: 8px; }
.head > div { flex: 1; min-width: 0; }
.nav { flex: none; width: 44px; height: 44px; border: 1px solid var(--divider-color); border-radius: 22px; background: none; font-size: 22px; line-height: 1; }
.nav:disabled { opacity: .35; cursor: default; }
.why { font-size: 15px; line-height: 21px; }
.facts { display: flex; flex-wrap: wrap; gap: 8px 24px; }
.facts b { display: block; font-size: 15px; line-height: 21px; font-weight: 500; overflow-wrap: anywhere; }
.lines { background: var(--secondary-background-color); border-radius: 8px; padding: 10px 12px; display: flex; flex-direction: column; gap: 6px; }
.line { display: flex; flex-wrap: wrap; gap: 0 12px; font-size: 13px; line-height: 18px; }
.line span { flex: 0 0 92px; color: var(--secondary-text-color); }
.line code { flex: 1 1 200px; min-width: 0; font-family: ui-monospace, Consolas, monospace; overflow-wrap: anywhere; }
.more { align-self: flex-start; min-height: 44px; margin: -6px 0 -10px; padding: 0; border: 0; background: none; color: var(--primary-color); font-size: 14px; }
`;

const el = (tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
};

const span = (seconds, t) => {
  if (seconds < 1) return "< 1 s";
  const s = Math.round(seconds);
  if (s < 60) return `${s} s`;
  if (s < 3600) return s < 600 && s % 60 ? `${Math.floor(s / 60)} min ${s % 60} s` : `${Math.floor(s / 60)} min`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ${String(Math.floor((s % 3600) / 60)).padStart(2, "0")}`;
  return `${Math.floor(s / 86400)} ${t.day} ${Math.floor((s % 86400) / 3600)} h`;
};

const kindOf = (outage) => (outage.end === null ? "ongoing" : outage.cause || "unknown");
const LEGEND = {
  network: "network",
  unexpected_restart: "unexpected_restart",
  firmware_update: "chosen",
  restart: "chosen",
  unknown: "unknown",
  ongoing: "ongoing",
};

class ESPHomeBlackboxCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    this._data = null;
    this._error = false;
    this._selected = null;
    this._allLines = false;
    this._signature = null;
    this._request = 0;
  }

  static getStubConfig() {
    return { hours: 24 };
  }

  static getConfigForm() {
    const t = stringsFor(document.documentElement && document.documentElement.lang);
    return {
      schema: [
        { name: "title", selector: { text: {} } },
        {
          name: "hours",
          default: 24,
          selector: {
            select: { mode: "dropdown", options: [24, 72, 168].map((h) => ({ value: String(h), label: t.hours(h) })) },
          },
        },
      ],
      computeLabel: (field) => (field.name === "hours" ? t.editor_hours : t.editor_title),
    };
  }

  setConfig(config) {
    const hours = config.hours === undefined ? 24 : Number(config.hours);
    if (!Number.isInteger(hours) || hours < 1 || hours > 720) {
      throw new Error("hours must be a whole number from 1 to 720");
    }
    this._config = { ...config, hours };
    this._signature = null;
    if (this._hass) this.hass = this._hass;
  }

  getCardSize() {
    return 8;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6 };
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    // Home Assistant hands over a new `hass` on every state change in the
    // house. Only a change of Blackbox's own entities calls for a new read.
    const signature = Object.values(hass.entities || {})
      .filter((entity) => entity.platform === DOMAIN)
      .map((entity) => hass.states[entity.entity_id])
      .map((state) => (state ? state.last_updated : ""))
      .join();
    const look = `${hass.language}/${Boolean(hass.themes && hass.themes.darkMode)}`;
    if (signature !== this._signature) {
      this._signature = signature;
      this._load();
    }
    if (first || look !== this._look) {
      this._look = look;
      this._render();
    }
  }

  connectedCallback() {
    this._timer = setInterval(() => this._load(), REFRESH_MS);
    if (this._data) this._load();
  }

  disconnectedCallback() {
    clearInterval(this._timer);
  }

  async _load() {
    if (!this._hass) return;
    const request = ++this._request;
    let data = null;
    try {
      data = await this._hass.callWS({ type: `${DOMAIN}/outages`, hours: this._config.hours });
    } catch (err) {
      data = null;
    }
    // A slower, older answer must not replace a newer one.
    if (request !== this._request) return;
    this._error = data === null;
    if (data) this._data = data;
    this._render();
  }

  _outages() {
    const all = this._data.nodes.flatMap((node) => node.outages.map((outage) => ({ ...outage, node, key: `${node.id}@${outage.start}` })));
    return all.sort((a, b) => a.start - b.start);
  }

  _select(key, focus) {
    this._selected = key;
    this._allLines = false;
    this._render(focus);
  }

  _clock(ts, withDay) {
    const { locale, config, language } = this._hass;
    const options = { hour: "2-digit", minute: "2-digit" };
    if (withDay) Object.assign(options, { weekday: "short", day: "numeric" });
    if (locale && locale.time_zone === "server" && config) options.timeZone = config.time_zone;
    if (locale && (locale.time_format === "12" || locale.time_format === "24")) options.hour12 = locale.time_format === "12";
    return new Date(ts * 1000).toLocaleString(language, options);
  }

  _render(focus) {
    if (!this._hass) return;
    const t = stringsFor(this._hass.language);
    // The DOM is rebuilt, so whatever had the focus is put back by its key.
    const active = this.shadowRoot.activeElement;
    const wanted = focus || (active && active.dataset ? active.dataset.key : undefined);

    const card = el("ha-card");
    if (this._hass.themes && this._hass.themes.darkMode) card.classList.add("dark");
    const body = el("div", "body");
    card.appendChild(body);
    const head = el("div");
    head.appendChild(el("h2", "", this._config.title || t.title));
    body.appendChild(head);

    if (this._error || !this._data) {
      body.appendChild(el("div", "soft", this._error ? t.error : t.loading));
    } else {
      const outages = this._outages();
      const total = outages.length ? `${t.count(outages.length)} ${t.over(this._data.hours)}` : t.none;
      head.appendChild(el("div", "soft", total));
      if (outages.length) {
        let index = outages.findIndex((outage) => outage.key === this._selected);
        if (index < 0) index = outages.length - 1;
        this._drawTimeline(body, outages, outages[index], t);
        this._drawDetail(body, outages, index, t);
      }
      const calm = this._data.nodes.filter((node) => !node.outages.length).map((node) => node.name);
      if (calm.length) body.appendChild(el("div", "soft", t.calm(calm.length) + calm.join(", ")));
    }

    const style = el("style", "", CSS);
    this.shadowRoot.replaceChildren(style, card);
    if (wanted) {
      const target = [...this.shadowRoot.querySelectorAll("button")].find((button) => button.dataset.key === wanted);
      if (target) target.focus();
    }
  }

  _drawTimeline(body, outages, selected, t) {
    const { now, hours } = this._data;
    const length = hours * 3600;
    const from = now - length;
    const place = (ts) => Math.min(100, Math.max(0, ((ts - from) / length) * 100));
    // One band per group of nodes that fell together, on every row it touches.
    const bands = [];
    for (const outage of outages) {
      if (outage.together.length + 1 < NETWORK_NODES) continue;
      if (!bands.some((start) => Math.abs(start - outage.start) <= 180)) bands.push(outage.start);
    }

    const rows = el("div");
    const nodes = this._data.nodes
      .filter((node) => node.outages.length)
      .sort((a, b) => b.outages.length - a.outages.length || a.name.localeCompare(b.name));
    for (const node of nodes) {
      const row = el("div", "row");
      row.appendChild(el("div", "name", node.name));
      const track = el("div", "track");
      for (const start of bands) {
        const band = el("div", "band");
        band.style.left = `${place(start)}%`;
        track.appendChild(band);
      }
      for (const outage of outages.filter((one) => one.node === node)) {
        const kind = kindOf(outage);
        const mark = el("button", "mark");
        const left = place(outage.start);
        mark.type = "button";
        mark.dataset.key = outage.key;
        mark.style.left = `${left}%`;
        mark.style.width = `calc(${place(outage.end === null ? now : outage.end) - left}% + 10px)`;
        mark.setAttribute("aria-pressed", String(outage === selected));
        mark.setAttribute("aria-label", `${node.name}, ${this._clock(outage.start, true)}, ${t[kind]}`);
        mark.title = `${this._clock(outage.start, hours > 24)} · ${t[kind]}`;
        mark.appendChild(el("span", kind));
        mark.addEventListener("click", () => this._select(outage.key, outage.key));
        track.appendChild(mark);
      }
      row.appendChild(track);
      row.appendChild(el("div", "n", String(node.outages.length)));
      rows.appendChild(row);
    }
    body.appendChild(rows);

    const axis = el("div", "axis");
    axis.appendChild(el("span", "", this._clock(from, true)));
    axis.appendChild(el("span", "", t.now));
    body.appendChild(axis);

    const legend = el("div", "legend");
    for (const kind of new Set(outages.map((outage) => LEGEND[kindOf(outage)]))) {
      const item = el("span");
      item.appendChild(el("i", kind));
      item.appendChild(el("span", "", t[kind]));
      legend.appendChild(item);
    }
    body.appendChild(legend);
  }

  _drawDetail(body, outages, index, t) {
    const outage = outages[index];
    const kind = kindOf(outage);
    const group = outage.together.length + 1;
    const wide = group >= NETWORK_NODES;
    const detail = el("section", "detail");

    const head = el("div", "head");
    const words = el("div");
    words.appendChild(el("h3", "", `${outage.node.name} · ${t[kind]}`));
    const length = (outage.end === null ? this._data.now : outage.end) - outage.start;
    const lasted = outage.end === null ? t.since(span(length, t)) : t.lasted(span(length, t));
    words.appendChild(el("div", "soft", `${this._clock(outage.start, true)}, ${lasted}`));
    head.appendChild(words);
    for (const [step, key, sign] of [[-1, "prev", "‹"], [1, "next", "›"]]) {
      const button = el("button", "nav", sign);
      const target = outages[index + step];
      button.type = "button";
      button.dataset.key = key;
      button.disabled = !target;
      button.setAttribute("aria-label", t[key]);
      if (target) button.addEventListener("click", () => this._select(target.key, key));
      head.appendChild(button);
    }
    detail.appendChild(head);

    if (wide) {
      detail.appendChild(el("div", "why", `${t.group(group, this._data.nodes.length)}. ${t.why_group}`));
    } else {
      const why = kind === "unknown" && outage.node.restart_detection ? "why_unknown_uptime" : `why_${kind}`;
      detail.appendChild(el("div", "why", t[why]));
    }

    const facts = [];
    if (outage.reset_reason) facts.push([t.reason, outage.reset_reason]);
    if (outage.wifi_signal !== null) facts.push([t.signal, `${Math.round(outage.wifi_signal)} dBm`]);
    if (outage.together.length) facts.push([t.others, outage.together.join(", ")]);
    if (facts.length) {
      const list = el("div", "facts");
      for (const [label, value] of facts) {
        const fact = el("div");
        fact.appendChild(el("span", "soft", label));
        fact.appendChild(el("b", "", value));
        list.appendChild(fact);
      }
      detail.appendChild(list);
    }

    const box = el("div", "lines");
    box.appendChild(el("div", "soft", outage.lines.length ? t.lines : t.no_lines));
    const shown = this._allLines ? outage.lines : outage.lines.slice(-SHORT_LINES);
    for (const [ts, , text] of shown) {
      const line = el("div", "line");
      line.appendChild(el("span", "", t.before(span(Math.max(0, outage.start - ts), t))));
      line.appendChild(el("code", "", text));
      box.appendChild(line);
    }
    if (shown.length < outage.lines.length) {
      const more = el("button", "more", t.all_lines(outage.lines.length));
      more.type = "button";
      more.dataset.key = "more";
      more.addEventListener("click", () => {
        this._allLines = true;
        this._render();
      });
      box.appendChild(more);
    }
    detail.appendChild(box);
    body.appendChild(detail);
  }
}

if (!customElements.get("esphome-blackbox-card")) {
  customElements.define("esphome-blackbox-card", ESPHomeBlackboxCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "esphome-blackbox-card",
    name: "ESPHome Blackbox",
    description: "Every ESPHome node's outages on one time line, and why each one happened.",
    preview: true,
    documentationURL: "https://github.com/dasimon135/ha-esphome-blackbox#the-card",
  });
}
