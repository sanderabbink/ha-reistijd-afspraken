/*
 * Reistijd naar afspraken – kaart (custom:reistijd-afspraken-card)
 *
 * Toont de afspraken van de sensor met rijtijd, vertrek en route. De routelijn, drukte,
 * NDW-stukken en flitsers komen via de websocket van de integratie: de kaart kent de
 * TomTom-sleutel niet en gebruikt geen externe routeplanner.
 *
 * Options (YAML, English keys; the old Dutch keys still work):
 *   entity:            sensor with the attribute `afspraken` (optional: found automatically)
 *   display:           map (default) | list = only a list; tap an appointment for the map in a popup
 *   travel_mode:       appointment (default: bicycle/transit when the appointment has such a word) | car | bicycle | transit
 *   show_list:         false = no buttons to switch between appointments (display: map)
 *   max_items:         show at most this many rows in the list (and the buttons above the map); 0 = all (default)
 *   map_size:          fixed (default) | ratio | screen
 *   map_height:        with 'fixed': height of the map in px (default 340)
 *   map_aspect_ratio:  with 'ratio': width:height, e.g. 16:9 (default)
 *   map_screen_height: with 'screen': height in % of the screen height (default 50)
 *   map_theme:         auto (default: follows the dark mode of Home Assistant) | light | dark
 *   map_theme_button:  false = no auto/light/dark switch on the map (the choice is remembered per
 *                      browser; light or dark wins over map_theme, auto follows map_theme again)
 *   navigation:        ask (default: the button shows a choice) | google | apple | waze = open that app at once | none
 *   hs_route:          true = show the appointment from window.__hsRoute (browser_mod popup); the map then
 *                      fills the popup (map left, details right), like the card's own popup
 */

const VERSIE = "1.7.0-beta.3";
const DOMEIN = "reistijd_afspraken";
const KLEUR = ["#5b8def", "#d8b45a", "#d98e4a", "#c96b6b", "#8e3b3b"];
// MapLibre komt mee met de integratie (map maplibre naast deze kaart), niet van een externe site.
const MAPLIBRE_VERSIE = "5.24.2";
const maplibreUrl = (naam) => new URL(`maplibre/${naam}?v=${MAPLIBRE_VERSIE}`, import.meta.url).href;

const hm = (d) => new Date(d).toLocaleTimeString("nl-NL", { hour: "2-digit", minute: "2-digit" });
const dag = (d) => {
  const x = new Date(d), n = new Date(), m = new Date(Date.now() + 864e5);
  if (x.toDateString() === n.toDateString()) return "vandaag";
  if (x.toDateString() === m.toDateString()) return "morgen";
  return x.toLocaleDateString("nl-NL", { weekday: "long", day: "numeric", month: "long" });
};
// Begin van een agenda-item: een hele dag ("2026-12-22") telt vanaf middernacht hier, niet in UTC.
const beginVan = (s) => new Date(String(s).length === 10 ? s + "T00:00" : s);
// Laadcheck (actieradius ingesteld in de integratie): kleur, korte tekst en uitleg.
const laadTekst = (l) => ({
  kl: l.status === "heenreis" ? KLEUR[3] : l.status === "terugreis" ? KLEUR[2] : "#7fb38f",
  kort: l.status === "heenreis" ? "Nodig voor aankomst" : l.status === "terugreis" ? "Nodig voor de terugreis" : "Niet nodig",
  sub: [`${l.bron === "sensor" ? "actieradius nu" : "actieradius met volle accu"} ${l.bereik} km`,
    [l.heen > 0 ? `heen ${l.heen} km` : "", l.terug != null ? `terug ${l.terug} km` : ""].filter(Boolean).join(" + ")
      + (l.over < 0 ? ` · ${-l.over} km te kort` : ` · ${l.status === "niet_nodig" ? "" : "maar "}${l.over} km over`)],
});
// Agenda-item zonder adres (vermelding): wanneer, zonder route. Samengevoegd: alle tijden van die dag.
const vermeldTijd = (v) => `${dag(beginVan(v.start))} ${v.hele_dag ? "hele dag"
  : (v.tijden || [v]).map((t) => hm(t.start) + (t.eind ? "–" + hm(t.eind) : "")).join(" · ")}`;
// Dezelfde titel op dezelfde dag (bijv. uit twee agenda's, op verschillende tijden): één vermelding.
const voegSamen = (lijst) => {
  const groepen = new Map();
  for (const v of lijst) {
    const k = v.titel.trim().toLowerCase() + "|" + beginVan(v.start).toDateString();
    const g = groepen.get(k);
    if (!g) { groepen.set(k, { ...v, tijden: v.hele_dag ? [] : [{ start: v.start, eind: v.eind }] }); continue; }
    if (v.hele_dag) g.hele_dag = true;
    else if (!g.tijden.some((t) => t.start === v.start && t.eind === v.eind)) g.tijden.push({ start: v.start, eind: v.eind });
  }
  return [...groepen.values()].map((g) => {
    g.tijden.sort((a, b) => new Date(a.start) - new Date(b.start));
    if (!g.hele_dag && g.tijden.length) g.start = g.tijden[0].start;
    return g;
  });
};
const dagtijd = (t) => new Date(t * 1000).toLocaleDateString("nl-NL", { weekday: "short" }) + " " + hm(t * 1000);
const wanneer = (m) => {
  const nu = Date.now() / 1000;
  if (m.begin && m.begin > nu) return dagtijd(m.begin) + (m.eind ? " – " + dagtijd(m.eind) : "");
  if (m.eind) return "tot " + dagtijd(m.eind);
  return "nu";
};
// Wie de reistijd meet: NDW, het Verkeerscentrum (Vlaanderen) of allebei (attribuut meetbron).
const meetbron = (a) => a.meetbron || "NDW";
const nl = (v, d = 1) => Number(v).toFixed(d).replace(".", ",");
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
// Niveau van een NDW-stuk: hoeveel langzamer NDW nu meet dan TomTom verwacht (zelfde grenzen als
// de vergelijking met de nachtroute: 1,25× / 1,6× / 2,2×), of minstens 2 / 5 / 10 minuten extra.
const ndwNiveau = (s) => {
  if (!(s.ndw > 0 && s.tomtom > 0)) return 0;
  const f = s.ndw / s.tomtom, x = s.ndw - s.tomtom;
  return f >= 2.2 || x >= 600 ? 3 : f >= 1.6 || x >= 300 ? 2 : f >= 1.25 || x >= 120 ? 1 : 0;
};

// Duur leesbaar: 45 min, 3 u 25 min, 1 dag 4 u (langer dan een dag: zonder minuten).
const duur = (min) => {
  const m = Math.round(Number(min) || 0);
  if (m < 60) return `${m} min`;
  if (m < 1440) return `${Math.floor(m / 60)} u${m % 60 ? ` ${m % 60} min` : ""}`;
  const uren = Math.round(m / 60), d = Math.floor(uren / 24), u = uren % 24;
  return `${d} ${d === 1 ? "dag" : "dagen"}${u ? ` ${u} u` : ""}`;
};

const pauzeTekst = (a) => a.pauze_extra > 0
  ? ` · incl. ${duur(a.pauze_extra)} pauze (${a.pauze_extra / 15}× een kwartier)` : "";
const laadtijdTekst = (a) => a.laadtijd > 0 ? `incl. ± ${duur(a.laadtijd)} laden` : "";
// Pauzes en laden: geen rijtijd en geen drukte.
const stilstand = (a) => (a.pauze_extra || 0) + (a.laadtijd || 0);

// Navigeren in een andere app: vanaf waar je bent, naar de bestemming, via de laadstops.
const NAVIGATIE = {
  google: { t: "Google Maps", ic: "mdi:google-maps", stops: true, modus: { auto: "driving", fiets: "bicycling", ov: "transit" },
    url: (doel, via, m) => `https://www.google.com/maps/dir/?api=1&destination=${doel}&travelmode=${m}${via.length ? "&waypoints=" + via.join("%7C") : ""}` },
  apple: { t: "Apple Kaarten", ic: "mdi:apple", stops: true, modus: { auto: "driving", fiets: "cycling", ov: "transit" },
    url: (doel, via, m) => `https://maps.apple.com/directions?destination=${doel}&mode=${m}${via.map((v) => "&waypoint=" + v).join("")}` },
  waze: { t: "Waze", ic: "mdi:waze", stops: false, modus: { auto: "driving" }, url: (doel) => `https://waze.com/ul?ll=${doel}&navigate=yes` },
};
// Google neemt op een telefoon hooguit drie tussenpunten mee.
const NAV_STOPS_MOBIEL = 3;
const kmTussen = ([a, b], [c, d]) => {
  const r = Math.PI / 180, x = (d - b) * r * Math.cos(((a + c) / 2) * r), y = (c - a) * r;
  return Math.hypot(x, y) * 6371;
};
// Hoeveel km van de route je al gehad hebt, als je er (binnen 5 km) op zit.
const kmGereden = (punten, plek) => {
  if (!plek || !punten || punten.length < 2) return 0;
  let km = 0, beste = 5, uit = 0;
  punten.forEach((p, i) => {
    if (i) km += kmTussen(punten[i - 1], p);
    const x = kmTussen(p, plek);
    if (x < beste) { beste = x; uit = km; }
  });
  return uit;
};
// Onderregel in twee regels: eerst waar de tijd op gebaseerd is, dan wat erbij is geteld.
const tweeRegels = (basis, erbij) => {
  const delen = erbij.split(" · ").filter(Boolean);
  return [basis.replace(/^ · /, ""), delen.join(" · ")];
};

// Is het gevonden adres hetzelfde als wat in de agenda staat? Spaties in de postcode, komma's,
// hoofdletters, het land en een huisnummer-reeks (6-42 tegenover 6) tellen niet als verschil.
const adresDelen = (t) => {
  const s = String(t || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase()
    .replace(/\b(\d{4})\s+([a-z]{2})\b/g, "$1$2")
    .replace(/[,.;()]/g, " ").replace(/\b(nederland|netherlands|the netherlands|nl|belgie|belgique|belgien|belgium|deutschland|duitsland|germany|france|frankrijk|luxembourg|luxemburg)\b/g, " ");
  const postcode = (s.match(/\b\d{4}[a-z]{2}\b/) || [""])[0];
  const rest = s.replace(postcode, " ");
  const nummer = (rest.match(/\b(\d+)/) || [, ""])[1];
  // Woorden zonder cijfers (straat, plaats); huisnummers en toevoegingen (6-42, 6a, bis) vallen weg.
  const woorden = new Set(rest.split(/[\s-]+/).filter((w) => w && !/\d/.test(w) && w.length > 1));
  return { postcode, nummer, woorden };
};
// Herkenning van een route: begin, eind en aantal punten (een nieuwe berekening van dezelfde rit
// geeft hetzelfde; heen of terug, of ander vervoer, iets anders).
const routeId = (ll) => (ll && ll.length ? [ll[0], ll[ll.length - 1], ll.length].map(String).join("|") : "");

// Waar de rit begint, als dat niet thuis is: de vorige afspraak (achter elkaar) of je huidige plek.
const vanafTekst = (a) => (a.vanaf ? "vanaf " + esc(a.vanaf) : a.vanaf_huis ? "" : "vanaf je huidige plek");

const zelfdeAdres = (agenda, gevonden) => {
  if (!agenda || !gevonden) return !gevonden;
  if (String(agenda).trim() === String(gevonden).trim()) return true;
  const x = adresDelen(agenda), y = adresDelen(gevonden);
  if (x.postcode && y.postcode && x.postcode !== y.postcode) return false;
  // Een ander huisnummer, of een huisnummer dat er in de agenda niet bij stond: wel laten zien.
  if (y.nummer && x.nummer !== y.nummer) return false;
  if (x.woorden.size !== y.woorden.size) return false;
  for (const w of x.woorden) if (!y.woorden.has(w)) return false;
  return true;
};

const drukte = (a) => {
  // Pauzes en laden zijn geen drukte.
  // Naar huis: vergeleken met je gewone route, zodat omrijden voor een file meetelt.
  const n = a.minuten_normaal || a.minuten_rustig, x = n ? a.minuten - n - stilstand(a) : 0, f = n ? x / n : 0;
  if (!n) return null;
  if (x >= 25 || f >= 0.6) return { k: KLEUR[3], t: "Erg druk", x };
  if (x >= 10 || f >= 0.25) return { k: KLEUR[2], t: "Druk", x };
  if (x >= 3) return { k: KLEUR[1], t: "Iets drukker", x };
  return { k: "#7fb38f", t: "Rustig", x };
};

let maplibreBelofte = null;
function laadMaplibre() {
  if (window.maplibregl) return Promise.resolve(window.maplibregl);
  if (!maplibreBelofte) {
    maplibreBelofte = new Promise((ok, fout) => {
      const s = document.createElement("script");
      s.src = maplibreUrl("maplibre-gl.js");
      s.onload = () => (window.maplibregl ? ok(window.maplibregl) : fout(new Error("geen maplibre")));
      s.onerror = () => { maplibreBelofte = null; fout(new Error("maplibre niet te laden")); };
      document.head.appendChild(s);
    });
  }
  return maplibreBelofte;
}

const STIJL_OPSLAG = "reistijd-afspraken-kaartstijl";
let stijlGeheugen = null; // zelfde keuze als in localStorage, voor als dat niet mag
const STANDAARD = { display: "map", travel_mode: "appointment", map_size: "fixed", map_height: 340, map_aspect_ratio: "16:9", map_screen_height: 50, map_theme: "auto", map_theme_button: true, show_list: true, hs_route: false, max_items: 0, navigation: "ask",
  mobile_display: "same", mobile_popup: "fullscreen", mobile_popup_map_height: 50 };
// Telefoon: tot 600 px breed (of liggend tot 500 px hoog).
const MOBIEL = "(max-width: 600px), (max-height: 500px) and (max-width: 950px)";
// Kaarten die op het scherm staan; een popup vanuit een automatisering neemt hun instellingen over.
const geplaatst = new Set();
// Eén gedeelde popup per pagina, wie hem ook opent (een tik in de lijst of een automatisering). Een
// losse kaart (drager, niet in de pagina) houdt hem vast, zodat hij blijft staan als je van pagina wisselt.
let popupDrager = null, popupSleutel = null, popupBron = null;
function toonPopup(bron, config, hass, a) {
  const cfg = { ...config, display: "list", mobile_display: "same", hs_route: false };
  const sleutel = JSON.stringify(cfg);
  if (!popupDrager || popupSleutel !== sleutel) {
    if (popupDrager) popupDrager._ruimPopup();
    popupDrager = document.createElement("reistijd-afspraken-card");
    popupDrager._drager = true;
    popupDrager.setConfig(cfg);
    popupSleutel = sleutel;
  }
  popupDrager._vervoer = bron ? bron._vervoer : undefined;
  popupDrager.hass = hass;
  popupDrager._maakPopup(a);
  popupBron = bron;  // na _maakPopup: dat ruimt een vorige popup op (en zet de bron terug)
}
const popupOpen = () => popupDrager && popupDrager._popup;
function sluitGedeeldePopup() { if (popupDrager) popupDrager._ruimPopup(); popupBron = null; }

// Browser ID van browser_mod (als dat geïnstalleerd is), om de popup op één apparaat te openen.
function browserId() {
  try { return (window.browser_mod && window.browser_mod.browserID) || localStorage.getItem("browser_mod-browser-id") || null; }
  catch (e) { return null; }
}
const isMobiel = () => window.matchMedia(MOBIEL).matches;
// Welke hoogte-optie bij welk formaat hoort (de andere worden uit de YAML gehaald).
const FORMAAT_VELD = { fixed: "map_height", ratio: "map_aspect_ratio", screen: "map_screen_height" };

// Oude Nederlandse sleutels (t/m 0.3.9) blijven werken: omzetten naar de Engelse.
const FIETS_KLEUR = "#3fae6a";
const OV_KLEUR = "#3b82d6";
// Per vervoer: icoon, kleur, woord.
const VERVOER = {
  auto: { ic: "mdi:car", klok: "mdi:car-clock", t: "Auto" },
  fiets: { ic: "mdi:bicycle", klok: "mdi:bike-fast", k: FIETS_KLEUR, t: "Fiets" },
  ov: { ic: "mdi:train-bus", klok: "mdi:train-bus", k: OV_KLEUR, t: "OV" },
};
// OV-delen: kleur op de kaart en icoon in de lijst.
const DEEL = {
  lopen: { k: "#8a9096", ic: "mdi:walk" }, trein: { k: "#2f6fd6", ic: "mdi:train" }, bus: { k: "#8e5bd0", ic: "mdi:bus" },
  tram: { k: "#d0742f", ic: "mdi:tram" }, metro: { k: "#d0742f", ic: "mdi:subway-variant" }, veer: { k: "#1b9aaa", ic: "mdi:ferry" },
  fiets: { k: FIETS_KLEUR, ic: "mdi:bicycle" },
};
// Windrichting in het Nederlands (waar hij vandaan komt).
const kompas = (g) => ["noorden", "noordoosten", "oosten", "zuidoosten", "zuiden", "zuidwesten", "westen", "noordwesten"][Math.round(((g % 360) + 360) % 360 / 45) % 8];
const deel = (soort) => DEEL[soort] || { k: OV_KLEUR, ic: "mdi:transit-connection-variant" };
// Waarom een agenda-item met een adres (nog) geen route heeft.
const REDEN = { uitgesloten: "uitgesloten titel", dicht_bij_huis: "dicht bij huis", niet_gevonden: "adres niet gevonden",
  geen_route: "geen route gevonden", later: "verder in de agenda", nieuw: "nieuw, route volgt zo" };
const OUDE_SLEUTELS = { weergave: "display", lijst: "show_list", kaart_formaat: "map_size", kaart_hoogte: "map_height",
  kaart_verhouding: "map_aspect_ratio", kaart_scherm: "map_screen_height" };
const OUDE_WAARDEN = { display: { kaart: "map", lijst: "list" }, map_size: { vast: "fixed", verhouding: "ratio", scherm: "screen" } };
const normaliseer = (config) => {
  const c = { ...config };
  for (const [oud, nieuw] of Object.entries(OUDE_SLEUTELS)) {
    if (oud in c) { if (!(nieuw in c)) c[nieuw] = c[oud]; delete c[oud]; }
  }
  for (const [k, w] of Object.entries(OUDE_WAARDEN)) if (c[k] in w) c[k] = w[c[k]];
  return c;
};

// "16:9", "4/3", "21x9" of "1.5" → [breedte, hoogte]; ongeldig → null.
const verhouding = (v) => {
  const m = String(v ?? "").trim().replace(/,/g, ".").match(/^(\d+(?:\.\d+)?)\s*(?:[:/x×]\s*(\d+(?:\.\d+)?))?$/i);
  if (!m) return null;
  const b = Number(m[1]), h = m[2] ? Number(m[2]) : 1;
  return b > 0 && h > 0 ? [b, h] : null;
};

// CSS voor de hoogte van de kaart volgens de gekozen optie.
const kaartHoogteCss = (c) => {
  if (c.map_size === "ratio") {
    const r = verhouding(c.map_aspect_ratio) || [16, 9];
    return `aspect-ratio: ${r[0]} / ${r[1]}; height: auto; min-height: 160px;`;
  }
  if (c.map_size === "screen") {
    const p = Math.min(100, Math.max(10, Number(c.map_screen_height) || 50));
    return `height: ${p}vh; height: ${p}dvh; min-height: 160px;`;
  }
  return `height: ${Math.max(120, Number(c.map_height) || 340)}px;`;
};

class ReistijdAfsprakenCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._keuze = null;
    this._details = {};
    this._detailFout = {}; // waarom ander vervoer niet lukte (niet steeds opnieuw vragen)
    this._live = null;
    this._vervoer = null; // keuze met de wisselknop
    this._richting = null; // heen of terug (wissel op de kaart); null: terug zodra de afspraak bezig is
    this._altLijst = {}; // afspraken met ander vervoer (lijstweergave)
    this._bezig = {}; // 'Route berekenen' loopt
    this._fout = {};
    this._kaart = null;
    this._kaartSleutel = null;
  }

  // De sensor zonder 'entity' in de configuratie: liefst sensor.reistijd_volgende_afspraak, anders de
  // sensor van deze integratie, anders een sensor met het attribuut 'afspraken'.
  static zoekSensor(hass) {
    const standaard = "sensor.reistijd_volgende_afspraak";
    if (!hass) return standaard;
    const isOns = (k) => hass.states[k] && Array.isArray(hass.states[k].attributes.afspraken);
    if (isOns(standaard)) return standaard;
    const reg = hass.entities || {};
    const metAfspraken = Object.keys(hass.states).filter((k) => k.startsWith("sensor.") && isOns(k));
    return metAfspraken.find((k) => reg[k] && reg[k].platform === DOMEIN) || metAfspraken[0] || standaard;
  }

  static getStubConfig(hass) {
    return { entity: ReistijdAfsprakenCard.zoekSensor(hass) };
  }

  // De sensor uit de configuratie, of (zonder 'entity') de gevonden sensor.
  get _entity() {
    return (this._config && this._config.entity) || ReistijdAfsprakenCard.zoekSensor(this._hass);
  }

  static getConfigElement() {
    return document.createElement("reistijd-afspraken-card-editor");
  }

  setConfig(config) {
    if (!config) throw new Error("Geen configuratie voor de kaart.");
    this._ruweConfig = config;
    this._config = { ...STANDAARD, ...normaliseer(config) };
    // Andere instellingen (bijvoorbeeld een andere kaartstijl): de kaart opnieuw opbouwen.
    if (this._kaart) this._verwijderKaart();
    this._vingerafdruk = null;
    // In een browser_mod-popup (hs_route): zelfde indeling als de eigen popup, kaart zo groot als het venster.
    if (this._config.hs_route) { this.setAttribute("popup", ""); this.setAttribute("hs", ""); }
    this._tekenBasis();
  }

  // Weergave voor dit scherm: op een telefoon eventueel een andere (mobile_display).
  _weergave() {
    if (this._inPopup) return "map";
    const m = this._config.mobile_display;
    return m && m !== "same" && isMobiel() ? m : this._config.display;
  }

  getCardSize() { return 7; }
  getGridOptions() {
    const lijst = this._config && this._weergave() === "list";
    return { columns: 12, min_columns: lijst ? 3 : 6, rows: "auto", min_rows: lijst ? 1 : 5 };
  }

  set hass(hass) {
    this._hass = hass;
    if (this._popup) this._popup.kaart.hass = hass;
    if (!this._drager && popupBron === this && popupDrager) popupDrager.hass = hass;  // gedeelde popup bijwerken
    // Donkere modus van HA omgezet (bij map_theme: auto): de kaart in de nieuwe stijl opbouwen.
    if (this._kaart && this._kaartDonker !== undefined && this._donker() !== this._kaartDonker) {
      this._verwijderKaart();
      this._vingerafdruk = null;
    }
    this._bijwerken();
  }

  connectedCallback() {
    if (!this._inPopup) geplaatst.add(this);  // de popup vanuit een automatisering neemt deze instellingen over
    this._klok = setInterval(() => this._bijwerken(true), 30000);
    // Telefoon gedraaid of venster smaller/breder: opnieuw tekenen als de weergave daardoor verandert.
    this._mq = window.matchMedia(MOBIEL);
    this._mqWeergave = this._config && this._weergave();
    this._opMq = () => {
      if (!this._config || this._inPopup || this._weergave() === this._mqWeergave) return;
      this._mqWeergave = this._weergave();
      this._verwijderKaart();
      this._tekenBasis();
      this._vingerafdruk = null;
      this._bijwerken();
    };
    this._mq.addEventListener("change", this._opMq);
  }

  disconnectedCallback() {
    clearInterval(this._klok);
    geplaatst.delete(this);
    if (this._mq) this._mq.removeEventListener("change", this._opMq);
    // De popup blijft staan (andere pagina); hij krijgt zijn gegevens dan van de pagina zelf.
    if (popupBron === this) popupBron = null;
    this._vingerafdruk = null;
    this._verwijderKaart();
  }

  // ---------- gegevens ----------

  _afspraken() {
    const st = this._hass && this._hass.states[this._entity];
    return (st && st.attributes.afspraken) || [];
  }

  // Nu naar huis (optie in de integratie): de reis vanaf waar je bent, alsof je op dit moment vertrekt.
  // Null als het uit staat, je thuis bent of buiten je ingestelde tijden.
  _naarHuis() {
    const st = this._hass && this._hass.states[this._entity];
    const r = st && st.attributes.naar_huis;
    return r ? this._vanafNu(r) : null;
  }

  // Tussen twee berekeningen door schuiven vertrek en thuiskomst mee met de klok (het OV niet: dat rijdt op tijd).
  _vanafNu(r) {
    if (r.vervoer === "ov") return r;
    const nu = Math.max(Date.now(), new Date(r.vertrek).getTime());
    const thuis = new Date(nu + r.minuten * 60000).toISOString();
    return { ...r, vertrek: new Date(nu).toISOString(), thuis, aankomst: thuis };
  }

  // Bij meer personen met een gedeelde agenda: de route van de persoon van deze sensor.
  _entryId() {
    const st = this._hass && this._hass.states[this._entity];
    const id = st && st.attributes.entry_id;
    return id ? { entry_id: id } : {};
  }

  _zonder() {
    const st = this._hass && this._hass.states[this._entity];
    return (st && st.attributes.zonder_route) || [];
  }

  // max_items: hoeveel regels de lijst (en de knoppen boven de kaart) hooguit toont; 0 = alles.
  _maxRijen() {
    const n = Math.floor(Number(this._config.max_items));
    return n > 0 ? n : undefined;
  }

  // Agenda-items zonder adres (optie in de integratie): alleen als vermelding in de lijst.
  _zonderAdres() {
    const st = this._hass && this._hass.states[this._entity];
    return voegSamen((st && st.attributes.zonder_adres) || []);
  }

  // Auto, fiets of OV: de wisselknop, anders de kaartinstelling, anders wat bij de afspraak hoort.
  _modus(a) {
    if (this._vervoer) return this._vervoer;
    if (this._config.travel_mode === "car") return "auto";
    if (this._config.travel_mode === "bicycle") return "fiets";
    if (this._config.travel_mode === "transit") return "ov";
    return (a && a.vervoer) || "auto";
  }

  async _berekenZonder(z) {
    const k = z.titel + "|" + z.start;
    if (this._bezig[k] || !this._hass) return;
    this._bezig[k] = true;
    delete this._fout[k];
    this._vingerafdruk = null;
    this._bijwerken();
    try {
      const r = await this._hass.callWS({ type: `${DOMEIN}/bereken`, titel: z.titel, start: z.start, ...this._entryId() });
      if (r && r.afspraak) {
        this._keuze = { titel: z.titel, start: z.start };
        if (this._weergave() === "list") this._openPopup(r.afspraak);
      } else this._fout[k] = REDEN[r && r.reden] || REDEN.geen_route;
    } catch (e) {
      this._fout[k] = REDEN.geen_route;
    }
    delete this._bezig[k];
    this._vingerafdruk = null;
    this._bijwerken();
  }

  _gekozen() {
    const lijst = this._afspraken();
    let sel = this._keuze;
    if (this._config.hs_route && window.__hsRoute) sel = window.__hsRoute;
    const huis = this._naarHuis();
    if (sel && sel.naar_huis) {
      // In de popup niet naar een afspraak springen als je intussen thuis bent.
      if (huis || this._inPopup) return huis;
    } else if (sel) {
      const r = lijst.find((x) => x.titel === sel.titel && x.start === sel.start);
      if (r) return r;
    }
    // Een afspraak die bezig is (met een terugreis) gaat voor: dan is de reis naar huis het belangrijkst.
    return lijst.find((x) => x.terug && new Date(x.start) <= Date.now())
      || lijst.find((x) => new Date(x.start) > Date.now()) || huis;
  }

  // Heen of terug: de wissel op de kaart, anders terug zodra de afspraak begonnen is.
  _richtingVan(a) {
    if (!a || !(a.terug || a.eind) || a.door_naar) return "heen";
    if (this._richting) return this._richting;
    return new Date(a.start) <= Date.now() ? "terug" : "heen";
  }

  // Sleutel van de terugreis met dit vervoer (de terugreis uit de lijst geldt alleen voor het eigen vervoer).
  _terugSleutel(a, modus) {
    const eigen = modus === (a.vervoer || "auto");
    return a.titel + "|" + a.start + "|terug|" + modus + "|" + (eigen && a.terug ? a.terug.berekend : a.berekend + a.eind);
  }

  async _haalTerug(a, modus) {
    // Zonder terugreis in de lijst (een afspraak verder weg, of ander vervoer) rekent de integratie hem op verzoek.
    const k = this._terugSleutel(a, modus);
    const anders = modus !== (a.vervoer || "auto");
    if (this._details[k] || !this._hass || k in this._detailFout) return this._details[k] || null;
    try {
      const d = await this._hass.callWS({ type: `${DOMEIN}/route`, titel: a.titel, start: a.start, richting: "terug", ...this._entryId(), ...(anders ? { vervoer: modus } : {}) });
      this._details = { [k]: d };
      return d;
    } catch (e) {
      this._detailFout[k] = (e && e.message) || "";
      return null;
    }
  }

  async _haalNaarHuis(a, modus) {
    const k = "naar_huis|" + a.berekend + "|" + modus;
    if (this._details[k] || !this._hass || k in this._detailFout) return this._details[k] || null;
    try {
      const d = await this._hass.callWS({ type: `${DOMEIN}/naar_huis`, ...this._entryId(), ...(modus !== a.vervoer ? { vervoer: modus } : {}) });
      this._details = { [k]: d };
      return d;
    } catch (e) {
      this._detailFout[k] = (e && e.message) || "";
      return null;
    }
  }

  async _haalDetails(a, modus) {
    const anders = modus && modus !== (a.vervoer || "auto");
    const k = a.titel + "|" + a.start + "|" + a.berekend + "|" + (anders ? modus : "");
    if (this._details[k] || !this._hass || k in this._detailFout) return this._details[k] || null;
    try {
      const d = await this._hass.callWS({ type: `${DOMEIN}/route`, titel: a.titel, start: a.start, ...this._entryId(), ...(anders ? { vervoer: modus } : {}) });
      this._details = { [k]: d };
      return d;
    } catch (e) {
      if (anders) this._detailFout[k] = (e && e.message) || "";
      return null;
    }
  }

  async _haalLive(a, modus) {
    const v = new Date(a.vertrek).getTime(), s = new Date(a.start).getTime(), n = Date.now();
    if (n < v - 20 * 60000 || n > s + 10 * 60000) { this._live = null; return; }
    const lk = a.titel + a.start + modus;
    if (this._live && this._live.k === lk && n - this._live.t < 60000) return;
    try {
      const d = await this._hass.callWS({ type: `${DOMEIN}/live`, titel: a.titel, start: a.start, vervoer: modus, ...this._entryId() });
      // Alleen een bruikbaar antwoord tonen (anders "NaN km" en "Invalid Date" op de kaart).
      this._live = d && Number.isFinite(d.minuten) ? { ...d, k: lk, t: n } : null;
    } catch (e) {
      this._live = null;
    }
  }

  // ---------- weergave ----------

  _tekenBasis() {
    this.shadowRoot.innerHTML = `
      <style>
        :host { display: block; }
        ha-card { overflow: hidden; }
        /* Schaal voor tekst, iconen en knoppen (niet de kaart zelf): zet --reistijd-schaal in je thema of
           via card-mod, bijvoorbeeld 1.3 op een groot muurscherm. */
        .lijst, .rijen, .info, .kaart > .legenda, .kaart > .melding { zoom: var(--reistijd-schaal, 1); }
        .lijst { display: flex; gap: 8px; overflow-x: auto; padding: 12px 12px 0; }
        .chip { flex: none; border: 1px solid var(--divider-color); border-radius: 12px; padding: 6px 10px; cursor: pointer;
                background: var(--card-background-color); color: var(--primary-text-color); font: inherit; text-align: left; }
        .chip.aan { border-color: var(--primary-color); box-shadow: 0 0 0 1px var(--primary-color) inset; }
        .chip small { display: block; color: var(--secondary-text-color); font-size: 12px; }
        .hoofd { display: grid; grid-template-columns: minmax(0, 3fr) minmax(220px, 2fr); gap: 12px; padding: 12px; }
        @container (max-width: 560px) { .hoofd { grid-template-columns: 1fr; } }
        .kaart { position: relative; ${kaartHoogteCss(this._config)} border-radius: 12px; overflow: hidden; background: var(--secondary-background-color); }
        ${Number(this._config.mobile_map_height) > 0 ? `@media ${MOBIEL} { :host(:not([popup])) .kaart { height: ${Math.round(Number(this._config.mobile_map_height))}px !important; aspect-ratio: auto !important; } }` : ""}
        .kaart > div { position: absolute; inset: 0; }
        .kaart > .melding { inset: auto; position: absolute; z-index: 3; right: 10px; top: 10px; max-width: 60%; padding: 10px 14px;
                 border-radius: 10px; background: rgba(18,20,24,.94); border: 1px solid rgba(255,255,255,.1);
                 box-shadow: 0 2px 8px rgba(0,0,0,.5); font-size: 15px; line-height: 1.35; color: #e3e6ea; display: none; }
        .kaart > .melding .kop { font-size: 12px; color: #9aa1a9; }
        .kaart > .legenda { inset: auto; position: absolute; z-index: 2; left: 10px; bottom: 10px; width: max-content; max-width: calc(100% - 64px); box-sizing: border-box;
                 display: flex; flex-wrap: wrap; gap: 4px 12px; padding: 6px 12px; border-radius: 14px; background: rgba(18,20,24,.94);
                 border: 1px solid rgba(255,255,255,.1); box-shadow: 0 2px 8px rgba(0,0,0,.5); font-size: 13px; color: #cfd3d8; pointer-events: none; }
        .kaart > .stijlknop { inset: auto; position: absolute; z-index: 2; right: 10px; top: 10px; display: flex; gap: 2px; padding: 2px;
                 border-radius: 10px; background: rgba(18,20,24,.85); border: 1px solid rgba(255,255,255,.15);
                 box-shadow: 0 2px 8px rgba(0,0,0,.4); zoom: var(--reistijd-schaal, 1); }
        .kaart > .stijlknop button { width: 30px; height: 28px; padding: 0; display: flex; align-items: center; justify-content: center;
                 border: 0; border-radius: 8px; background: none; color: #9aa1a9; cursor: pointer; }
        .kaart > .stijlknop button:hover { color: #e3e6ea; }
        .kaart > .stijlknop button.aan { background: rgba(255,255,255,.16); color: #fff; }
        .kaart > .stijlknop ha-icon { --mdc-icon-size: 17px; }
        .kaart > .richtingknop { inset: auto; position: absolute; z-index: 2; left: 50%; top: 10px; transform: translateX(-50%); display: flex; gap: 2px; padding: 2px;
                 border-radius: 10px; background: rgba(18,20,24,.85); border: 1px solid rgba(255,255,255,.15);
                 box-shadow: 0 2px 8px rgba(0,0,0,.4); zoom: var(--reistijd-schaal, 1); }
        .kaart > .richtingknop button { height: 28px; padding: 0 10px; display: flex; align-items: center; gap: 5px; border: 0; border-radius: 8px;
                 background: none; color: #9aa1a9; font: inherit; font-size: 13px; font-weight: 500; cursor: pointer; white-space: nowrap; }
        .kaart > .richtingknop button:hover { color: #e3e6ea; }
        .kaart > .richtingknop button.aan { background: rgba(255,255,255,.16); color: #fff; }
        .kaart > .richtingknop ha-icon { --mdc-icon-size: 16px; }
        /* Smalle kaart (telefoon): alleen icoontjes, anders botst de wissel met de kaartstijlknop. */
        @container (max-width: 520px) {
          .kaart > .richtingknop button { padding: 0 9px; }
          .kaart > .richtingknop button span { display: none; }
        }
        .ritterug { display: flex; align-items: center; gap: 6px; margin-top: 2px; padding: 8px 0 0; border: 0; border-top: 1px solid var(--divider-color);
                background: none; font: inherit; font-size: 13px; color: var(--secondary-text-color); text-align: left; cursor: pointer; width: 100%; }
        .ritterug b { color: var(--primary-text-color); font-weight: 600; }
        .ritterug ha-icon { --mdc-icon-size: 16px; flex: none; }
        .ritterug:hover b { text-decoration: underline; }
        .navigeer { display: flex; flex-direction: column; gap: 6px; }
        .navknop, .navkeuze a { display: flex; align-items: center; justify-content: center; gap: 6px; box-sizing: border-box; min-height: 40px; padding: 8px 12px;
                border-radius: 12px; font: inherit; font-size: 14px; font-weight: 500; text-decoration: none; cursor: pointer; }
        .navknop { width: 100%; border: none; background: var(--primary-color); color: var(--text-primary-color, #fff); }
        .navknop ha-icon, .navkeuze ha-icon { --mdc-icon-size: 18px; flex: none; }
        .navkeuze { display: flex; flex-wrap: wrap; gap: 6px; }
        .navkeuze[hidden] { display: none; }
        .navkeuze a { flex: 1 1 100px; border: 1px solid var(--divider-color); color: var(--primary-text-color); white-space: nowrap; }
        .navkeuze a:hover { border-color: var(--primary-color); }
        .navnoot { font-size: 12px; text-align: center; color: var(--secondary-text-color); }
        .kaart > .legenda span { display: flex; align-items: center; gap: 5px; }
        .kaart > .legenda i { display: inline-block; }
        .info { display: flex; flex-direction: column; gap: 14px; min-width: 0; font-variant-numeric: tabular-nums; }
        .info .titel { font-size: 20px; font-weight: 600; line-height: 1.2; margin-top: 4px; letter-spacing: -.01em; color: var(--primary-text-color); }
        .info .adres { font-size: 13px; color: var(--secondary-text-color); margin-top: 2px; }
        /* De rit: vertrek en aankomst groot, een balk met de drukte ertussen. */
        .rit { padding: 14px 16px; border-radius: 16px; background: rgba(127,127,127,.09); display: flex; flex-direction: column; gap: 8px; }
        .ritkop { display: flex; justify-content: space-between; align-items: flex-end; gap: 12px; }
        .ritkop .rechts { text-align: right; }
        .rlabel { font-size: 12px; color: var(--secondary-text-color); }
        .rtijd { font-size: 34px; font-weight: 600; line-height: 1.05; letter-spacing: -.02em; color: var(--primary-text-color); }
        .rtijd.klein { font-size: 22px; font-weight: 500; }
        .ritlijn { display: flex; align-items: center; gap: 0; margin: 2px 0; }
        .ritlijn .stip { width: 10px; height: 10px; border-radius: 50%; flex: none; box-shadow: 0 0 0 3px rgba(127,127,127,.12); }
        .ritlijn .stip.doel { background: var(--primary-text-color); }
        .balk { position: relative; flex: 1; height: 6px; margin: 0 4px; border-radius: 3px; background: var(--basis); overflow: hidden; }
        .balk i { position: absolute; top: 0; bottom: 0; }
        .ritkop .rduur { display: flex; align-items: center; gap: 4px; padding-bottom: 4px; font-size: 13px; font-weight: 500;
                color: var(--primary-text-color); text-align: center; }
        .ritkop .rduur ha-icon { --mdc-icon-size: 16px; color: var(--secondary-text-color); flex: none; }
        .ritonder { display: flex; align-items: center; justify-content: space-between; gap: 4px 8px; flex-wrap: wrap; font-size: 13px; }
        .ritonder .rsub { color: var(--secondary-text-color); margin-left: auto; text-align: right; }
        .ritnoot { font-size: 12px; color: var(--secondary-text-color); line-height: 1.4; }
        .ritnoot:empty { display: none; }
        .titel ha-icon.laad { display: inline-flex; --mdc-icon-size: 16px; width: 16px; height: 16px; margin-left: 6px; vertical-align: -2px; }
        .pil { display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: 12px; font-weight: 600; white-space: nowrap; }
        /* Secties: rustige lijst met dunne scheidingslijnen. */
        .secties { display: flex; flex-direction: column; }
        .sectie { padding: 10px 2px; }
        .sectie + .sectie { border-top: 1px solid var(--divider-color); }
        .skop { display: flex; align-items: center; gap: 8px; min-width: 0; }
        .skop ha-icon { --mdc-icon-size: 18px; flex: none; }
        .slabel { font-size: 14px; color: var(--secondary-text-color); flex: 1; min-width: 0; }
        .swaarde { font-size: 14px; font-weight: 600; color: var(--primary-text-color); text-align: right; }
        .ssub { margin: 4px 0 0 26px; font-size: 12px; line-height: 1.45; color: var(--secondary-text-color); }
        .let-op { display: flex; gap: 10px; align-items: flex-start; padding: 10px 12px; border-radius: 12px; font-size: 13px;
                background: ${KLEUR[2]}1f; color: var(--primary-text-color); }
        .let-op ha-icon { color: ${KLEUR[2]}; flex: none; }
        .voet { display: flex; flex-direction: column; gap: 8px; }
        .meldlijst { margin: 6px 0 0 26px; display: grid; gap: 4px; font-size: 12px; color: var(--secondary-text-color); }
        .mr { display: flex; align-items: baseline; gap: 6px; min-width: 0; }
        .mr i { flex: none; width: 7px; height: 7px; border-radius: 50%; transform: translateY(-1px); }
        .mr b { flex: none; color: var(--primary-text-color); font-weight: 600; }
        .mr .mt { flex: 1; min-width: 0; overflow-wrap: break-word; color: var(--primary-text-color); }
        .mr .mt small { display: block; font-size: 11px; color: var(--secondary-text-color); }
        .mr em { font-style: normal; font-weight: 600; }
        .mr .mw { flex: none; white-space: nowrap; }
        .mr .keer { font-size: 11px; font-weight: 600; padding: 0 5px; border-radius: 6px; background: rgba(127,127,127,.18); color: var(--secondary-text-color); }
        .meldlijst .meer { justify-self: start; border: none; background: none; padding: 2px 0; font: inherit; font-size: 12px;
                color: var(--primary-color); cursor: pointer; }
        .sub .regel, .ssub .regel { display: block; }
        .gevonden { margin-top: 2px; display: flex; align-items: center; gap: 4px; }
        .gevonden ha-icon { --mdc-icon-size: 14px; flex: none; }
        .wegen { display: flex; flex-wrap: wrap; gap: 6px; }
        .wegen { align-items: center; gap: 4px 6px; }
        .wegen .via, .wegen .pijl { font-size: 13px; color: var(--secondary-text-color); }
        .weg { display: inline-flex; align-items: center; gap: 5px; padding: 3px 10px; border-radius: 999px; background: rgba(127,127,127,.15); font-size: 13px; font-weight: 600; }
        .weg i { width: 7px; height: 7px; border-radius: 50%; }
        .leeg { padding: 24px; color: var(--secondary-text-color); }
        .rijen { display: flex; flex-direction: column; padding: 4px 0; }
        .item { display: flex; align-items: center; gap: 12px; width: 100%; box-sizing: border-box; padding: 10px 12px 10px 16px; border: none; background: none;
                color: var(--primary-text-color); font: inherit; text-align: left; cursor: pointer; }
        .item + .item { border-top: 1px solid var(--divider-color); }
        .item:hover { background: rgba(127,127,127,.08); }
        .item .tekst { flex: 1; min-width: 0; }
        .item .titel { font-size: 15px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
        .item .sub { font-size: 12px; color: var(--secondary-text-color); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
        .item .rechts { text-align: right; flex: none; }
        .item .min { font-size: 16px; font-weight: 500; }
        .item .pijl { color: var(--secondary-text-color); flex: none; }
        .bron { font-size: 11px; color: var(--secondary-text-color); }
        button.bron { align-self: flex-start; display: inline-flex; align-items: center; gap: 4px; border: none; background: none; padding: 0; font: inherit; font-size: 11px; cursor: pointer; }
        button.bron ha-icon { --mdc-icon-size: 13px; }
        .bronnen { font-size: 11px; color: var(--secondary-text-color); }
        .chip.zonder { border-style: dashed; color: var(--secondary-text-color); }
        .chip.vermelding { cursor: default; border-color: transparent; background: rgba(127,127,127,.08); }
        .datum { font-size: 12px; letter-spacing: .04em; text-transform: uppercase; color: var(--secondary-text-color); }
        /* In de grote popup: kaart links (3/4), gegevens rechts, even hoog als het venster (zoals de oude popup). */
        @media (min-width: 1000px) {
          :host([popup]) .hoofd { grid-template-columns: minmax(0, 3fr) minmax(0, 1fr); gap: 20px; height: calc(100dvh - 150px); padding: 0; }
          :host([popup]) .kaart { height: 100% !important; aspect-ratio: auto !important; }
          :host([popup]) .info { overflow-y: auto; gap: 10px; }
          /* browser_mod-popup: titelbalk en marges van de popup gaan van de hoogte af (instelbaar). */
          :host([hs]) .hoofd { height: calc(100dvh - var(--reistijd-popup-rand, 208px)); }
        }
        :host([hs]) ha-card { background: transparent; box-shadow: none; border: none; }
        @media (max-width: 999px) {
          :host([popup]) .hoofd { grid-template-columns: minmax(0, 1fr); padding: 0 0 12px; }
          :host([popup]) .kaart { height: 50vh !important; aspect-ratio: auto !important; }
        }
        @media ${MOBIEL} {
          :host([popup]) .kaart { height: ${Math.min(90, Math.max(20, Number(this._config.mobile_popup_map_height) || 50))}dvh !important; }
        }
        .kopregel { display: flex; flex-wrap: wrap-reverse; align-items: flex-start; justify-content: space-between; gap: 8px; }
        .kopregel > div:first-child { flex: 1 1 170px; }
        .wissel { display: flex; gap: 2px; padding: 3px; border-radius: 12px; background: rgba(127,127,127,.12); }
        .wissel button { flex: 1; display: flex; align-items: center; justify-content: center; gap: 6px; border: none; border-radius: 9px;
                background: none; color: var(--secondary-text-color); font: inherit; font-size: 13px; font-weight: 500; padding: 6px 8px; cursor: pointer; }
        .wissel button ha-icon { --mdc-icon-size: 16px; }
        .wissel button:hover { color: var(--primary-text-color); }
        .wissel button.aan { background: var(--card-background-color, #fff); color: var(--primary-text-color); box-shadow: 0 1px 3px rgba(0,0,0,.18); }
        .reis { display: flex; flex-direction: column; gap: 6px; margin: 8px 0 2px 26px; }
        .deel { display: grid; grid-template-columns: 18px 40px 1fr; gap: 6px; align-items: start; font-size: 13px; line-height: 1.35; }
        .deel ha-icon { --mdc-icon-size: 18px; }
        .deel > span:nth-child(2) { color: var(--secondary-text-color); font-variant-numeric: tabular-nums; }
        .deel b { color: #fff; border-radius: 4px; padding: 0 5px; font-weight: 600; font-size: 12px; }
        .deel small { color: var(--secondary-text-color); }
        .deel.lopen { color: var(--secondary-text-color); }
        .item.zonder, .item.vermelding { cursor: default; }
        .item.vermelding:hover { background: none; }
        .item.zonder:hover { background: none; }
        .item.zonder .titel { color: var(--secondary-text-color); }
        .bereken { flex: none; border: 1px solid var(--primary-color); color: var(--primary-color); background: none; border-radius: 999px;
                padding: 6px 12px; font: inherit; font-size: 13px; cursor: pointer; display: flex; align-items: center; gap: 4px; }
        .bereken[disabled] { opacity: .6; cursor: default; }
        .bereken ha-icon { --mdc-icon-size: 16px; }
      </style>
      <ha-card style="container-type: inline-size">
        <div class="lijst" id="lijst"></div>
        <div id="inhoud"></div>
      </ha-card>`;
    this._verwijderKaart();
  }

  async _bijwerken(klok = false) {
    if (!this._hass || !this._config) return;
    if (this._weergave() === "list") { this._tekenAlleenLijst(klok); return; }
    const lijst = this._afspraken();
    const a = this._gekozen();
    this._tekenLijst(lijst, a);
    const inhoud = this.shadowRoot.getElementById("inhoud");
    if (!a) {
      inhoud.innerHTML = `<div class="leeg">${this._keuze && this._keuze.naar_huis ? "Je bent thuis, of buiten de ingestelde tijden." : "Geen afspraken met een rijtijd."}</div>`;
      this._huidig = null;
      return;
    }
    const richting = this._richtingVan(a);
    // De vervoerkeuze geldt heen en terug.
    const modus = this._modus(a);
    const sleutel = a.titel + "|" + a.start + "|" + a.berekend + "|" + modus + (richting === "terug" ? "|" + this._terugSleutel(a, modus) : "");
    if (!this.shadowRoot.getElementById("kaart")) {
      inhoud.innerHTML = `<div class="hoofd"><div class="kaart"><div id="kaart"></div></div><div class="info" id="info"></div></div>`;
      this._huidig = a.titel + a.start;
      this._vingerafdruk = null;
      this._verwijderKaart();
    } else if (this._huidig !== a.titel + a.start) {
      // Ander agenda-item: de kaart blijft staan; de route wordt vervangen en de kaart schuift
      // (vloeiend) naar de nieuwe route.
      this._huidig = a.titel + a.start;
      this._vingerafdruk = null;
      this._live = null;
    }
    // Alleen opnieuw tekenen als de afspraak veranderde of de klok tikt (niet bij elke HA-update).
    const vingerafdruk = sleutel + "|" + a.minuten + "|" + a.vertrek + "|" + (a.terug ? a.terug.minuten + a.terug.vertrek : "");
    if (!klok && this._vingerafdruk === vingerafdruk) return;
    this._vingerafdruk = vingerafdruk;
    let fout = "";
    if (a.naar_huis) { await this._toonNaarHuis(a, modus, sleutel); return; }
    if (richting === "terug") {
      // Terugreis wordt uitgerekend: zeg dat (dat kan een paar seconden duren).
      if (!a.terug) {
        const r = this.shadowRoot.querySelector(".kaart > .richtingknop button[data-richting='terug']");
        if (r) r.classList.add("aan");
      }
      const dt = await this._haalTerug(a, modus);
      if (dt && dt.afspraak) {
        this._live = null;
        this._modusNu = dt.afspraak.vervoer || "auto";
        this._tekenInfo(dt.afspraak, dt, this._modusNu, "", a);
        this._tekenKaart(dt.afspraak, dt, sleutel);
        this._richtingKnop(a, "terug");
        return;
      }
      const reden = this._detailFout[this._terugSleutel(a, modus)];
      fout = "Geen terugreis" + (reden ? ": " + reden : "");
    }
    await this._haalLive(a, modus);
    let d = await this._haalDetails(a, modus);
    // Ander vervoer lukte niet (bijv. een fietsroute die te lang is): zeg dat, en toon de route
    // van de afspraak zelf in plaats van een rechte lijn.
    if (!d && modus !== (a.vervoer || "auto")) {
      const reden = this._detailFout[a.titel + "|" + a.start + "|" + a.berekend + "|" + modus];
      fout = `Geen ${VERVOER[modus].t.toLowerCase()}route${reden ? ": " + reden : ""}`;
      d = await this._haalDetails(a, a.vervoer || "auto");
    }
    // Ander vervoer dan de afspraak zelf: de integratie gaf de afspraak met dat vervoer terug.
    const toon = modus !== (a.vervoer || "auto") && d && d.afspraak && (d.afspraak.vervoer || "auto") === modus ? d.afspraak : a;
    this._modusNu = (toon.vervoer || "auto");
    this._tekenInfo(toon, d, this._modusNu, fout, a);
    this._tekenKaart(toon, d, sleutel);
    this._richtingKnop(a, richting === "terug" && !fout ? "terug" : "heen");
  }

  async _toonNaarHuis(a, modus, sleutel) {
    let d = await this._haalNaarHuis(a, modus), fout = "";
    if (!d && modus !== a.vervoer) {
      const reden = this._detailFout["naar_huis|" + a.berekend + "|" + modus];
      fout = `Geen ${VERVOER[modus].t.toLowerCase()}route${reden ? ": " + reden : ""}`;
      d = await this._haalNaarHuis(a, a.vervoer);
    }
    // Intussen iets anders gekozen: dat staat er dan al.
    const nu = this._gekozen();
    if (!nu || !nu.naar_huis) return;
    const toon = d && d.afspraak ? this._vanafNu(d.afspraak) : a;
    this._live = null;
    this._modusNu = toon.vervoer || "auto";
    this._tekenInfo(toon, d, this._modusNu, fout, null);
    this._tekenKaart(toon, d, sleutel);
    this._richtingKnop(null);
  }

  _zetRichting(r) {
    // Rijd je na deze afspraak door: naar de volgende afspraak springen, met de heenreis daarheen.
    const a = this._gekozen();
    if (r === "terug" && a && a.door_naar) {
      this._keuze = { titel: a.door_naar, start: a.door_naar_start };
      this._richting = null;
      this._vingerafdruk = null;
      this._bijwerken();
      return;
    }
    this._richting = r;
    this._vingerafdruk = null;
    this._bijwerken();
  }

  // Heen of terug: een wissel bovenaan de kaart, alleen als er een terugreis is.
  _richtingKnop(a, nu) {
    const doos = this.shadowRoot.getElementById("kaart");
    const ouder = doos && doos.parentElement;
    if (!ouder) return;
    let groep = ouder.querySelector(".richtingknop");
    if (!a || !(a.terug || a.eind)) { if (groep) groep.remove(); return; }
    if (!groep) {
      groep = document.createElement("div");
      groep.className = "richtingknop";
      groep.setAttribute("role", "radiogroup");
      groep.setAttribute("aria-label", "Heen of terug");
      for (const [waarde, icoon, tekst] of [["heen", "mdi:map-marker-right-outline", "Heen"], ["terug", "mdi:home-import-outline", "Terug"]]) {
        const knop = document.createElement("button");
        knop.dataset.richting = waarde;
        knop.setAttribute("role", "radio");
        knop.title = tekst;
        knop.setAttribute("aria-label", tekst);
        knop.innerHTML = `<ha-icon icon="${icoon}"></ha-icon><span>${tekst}</span>`;
        knop.addEventListener("click", (e) => {
          e.stopPropagation();
          if (knop.classList.contains("aan")) return;
          this._zetRichting(waarde);
        });
        groep.appendChild(knop);
      }
      ouder.appendChild(groep);
    }
    // Rijd je na deze afspraak door, dan is de tweede knop de rit naar de volgende afspraak.
    const tweede = groep.querySelector("button[data-richting='terug']");
    const door = !!a.door_naar;
    if (tweede.dataset.door !== String(door)) {
      tweede.dataset.door = String(door);
      tweede.innerHTML = door ? `<ha-icon icon="mdi:arrow-right-bold-outline"></ha-icon><span>Door</span>` : `<ha-icon icon="mdi:home-import-outline"></ha-icon><span>Terug</span>`;
      tweede.title = door ? `Door naar ${a.door_naar} (de rit daarheen)` : "Terug naar huis";
      tweede.setAttribute("aria-label", door ? "Door" : "Terug");
    }
    groep.setAttribute("aria-label", door ? "Heen of door" : "Heen of terug");
    for (const knop of groep.querySelectorAll("button")) {
      const aan = knop.dataset.richting === nu;
      knop.classList.toggle("aan", aan);
      knop.setAttribute("aria-checked", aan ? "true" : "false");
    }
  }

  // ---------- weergave 'lijst': alleen afspraken, kaart in een popup ----------

  _tekenAlleenLijst(klok) {
    const lijst = this._afspraken();
    const zonder = this._zonder();
    const inhoud = this.shadowRoot.getElementById("inhoud");
    this.shadowRoot.getElementById("lijst").style.display = "none";
    // Met een ander vervoer dan de afspraak: die rijtijd bij de integratie opvragen (eenmalig).
    for (const a of lijst) {
      const m = this._modus(a), k = a.titel + "|" + a.start + "|" + a.berekend + "|" + m;
      if (m !== (a.vervoer || "auto") && !(k in this._altLijst) && this._hass) {
        this._altLijst[k] = null;
        this._hass.callWS({ type: `${DOMEIN}/route`, titel: a.titel, start: a.start, vervoer: m, ...this._entryId() })
          .then((d) => { this._altLijst[k] = (d && d.afspraak) || false; this._vingerafdruk = null; this._bijwerken(); })
          .catch(() => { this._altLijst[k] = false; });
      }
    }
    const vermeld = this._zonderAdres(), huis = this._naarHuis();
    const vingerafdruk = JSON.stringify([huis && huis.berekend, lijst.map((a) => [a.titel, a.start, a.minuten, a.vertrek, this._modus(a)]), zonder, vermeld,
      this._bezig, this._fout, Object.values(this._altLijst).filter(Boolean).length]) + (klok ? Date.now() : this._lijstKlok || "");
    if (!klok && this._vingerafdruk === vingerafdruk) return;
    this._lijstKlok = klok ? Date.now() : this._lijstKlok;
    this._vingerafdruk = vingerafdruk;
    if (!huis && !lijst.length && !zonder.length && !vermeld.length) { inhoud.innerHTML = `<div class="leeg">Geen afspraken met een adres.</div>`; return; }
    const rijen = [...lijst.map((a, i) => ({ a, i, t: new Date(a.start).getTime() })),
      ...zonder.map((z, j) => ({ z, j, t: new Date(z.start).getTime() })),
      ...vermeld.map((v) => ({ v, t: beginVan(v.start).getTime() }))].sort((x, y) => x.t - y.t).slice(0, this._maxRijen());
    inhoud.innerHTML = `<div class="rijen">${huis ? this._huisRij(huis) : ""}${rijen.map((r) => {
      if (r.v) {
        return `<div class="item vermelding">
          <div class="bol" style="background:rgba(127,127,127,.12)"><ha-icon icon="${r.v.hele_dag ? "mdi:calendar-today-outline" : "mdi:calendar-clock-outline"}" style="color:var(--secondary-text-color)"></ha-icon></div>
          <div class="tekst"><div class="titel">${esc(r.v.titel)}</div><div class="sub">${vermeldTijd(r.v)}</div></div></div>`;
      }
      if (r.z) {
        const z = r.z, k = z.titel + "|" + z.start, bezig = this._bezig[k];
        return `<div class="item zonder">
          <div class="bol" style="background:rgba(127,127,127,.15)"><ha-icon icon="mdi:map-marker-question-outline" style="color:var(--secondary-text-color)"></ha-icon></div>
          <div class="tekst"><div class="titel">${esc(z.titel)}</div><div class="sub">${dag(z.start)} ${z.hele_dag ? "hele dag" : hm(z.start)} · ${esc(z.locatie)}${this._fout[k] ? " · " + esc(this._fout[k]) : ""}</div></div>
          <button class="bereken" data-z="${r.j}"${bezig ? " disabled" : ""}><ha-icon icon="mdi:map-search-outline"></ha-icon>${bezig ? "Bezig…" : "Route berekenen"}</button></div>`;
      }
      const a = r.a, m = this._modus(a), fiets = m !== "auto";
      const k = a.titel + "|" + a.start + "|" + a.berekend + "|" + m;
      const alt = m !== (a.vervoer || "auto") ? this._altLijst[k] : a;
      const toon = alt || a;
      const dr = fiets ? null : drukte(toon);
      const kl = fiets ? VERVOER[m].k : dr ? dr.k : KLEUR[0];
      const over = (new Date(toon.vertrek).getTime() - Date.now()) / 60000;
      // Is de afspraak al begonnen, dan gaat het om de terugreis (of hij is gewoon bezig).
      const begonnen = !a.hele_dag && new Date(a.start).getTime() <= Date.now();
      const weg = !alt ? "…" : begonnen ? (a.terug ? `terug ${new Date(a.terug.vertrek) <= Date.now() ? "nu" : "om " + hm(a.terug.vertrek)}` : "bezig")
        : over < 0 ? "had al weg gemoeten" : over < 90 ? `weg over ${Math.round(over)} min` : `weg om ${hm(toon.vertrek)}`;
      const laad = toon.laden && toon.laden.status !== "niet_nodig" ? laadTekst(toon.laden) : null;
      return `<button class="item" data-i="${r.i}">
        <div class="bol" style="background:${kl}26"><ha-icon icon="${VERVOER[m] ? VERVOER[m].klok : "mdi:car-clock"}" style="color:${kl}"></ha-icon></div>
        <div class="tekst"><div class="titel">${esc(a.titel)}${laad ? `<ha-icon class="laad" icon="mdi:battery-alert-variant-outline" style="color:${laad.kl}" title="Laden: ${laad.kort.toLowerCase()}"></ha-icon>` : ""}</div><div class="sub">${dag(a.start)} ${a.hele_dag ? "hele dag" : hm(a.start)}${a.adres || a.locatie ? " · " + esc(a.adres || a.locatie) : ""}</div></div>
        <div class="rechts"><div class="min">${alt ? duur(toon.minuten) : "…"}</div><div class="sub" style="color:${alt && over < 60 && !begonnen ? kl : ""}">${weg}</div></div>
        <ha-icon class="pijl" icon="mdi:chevron-right"></ha-icon></button>`;
    }).join("")}</div>`;
    const naarHuis = inhoud.querySelector("button.naarhuis");
    if (naarHuis) naarHuis.addEventListener("click", () => this._openPopup(this._naarHuis() || huis));
    inhoud.querySelectorAll("button.item[data-i]").forEach((b) => b.addEventListener("click", () => this._openPopup(lijst[Number(b.dataset.i)])));
    inhoud.querySelectorAll("button.bereken").forEach((b) => b.addEventListener("click", () => this._berekenZonder(zonder[Number(b.dataset.z)])));
  }

  // Hoeveel langer dan op een lege weg. Fiets en OV hebben geen files; zonder meting weten we het niet.
  _vertraging(r) {
    if (r.vertraging == null) return r.vervoer === "auto" ? "verkeer onbekend" : "";
    return r.vertraging >= 1 ? `${duur(r.vertraging)} vertraging` : "geen vertraging";
  }

  // TomTom stuurt je om: "omrijden via A27" (of zonder wegnummer als dat niets zegt).
  _omweg(r) {
    if (!r.omweg) return "";
    return r.route && r.route !== r.normale_route ? "omrijden via " + r.route.split("; ").join(", ") : "omrijden is nu sneller";
  }

  _huisRij(r) {
    const dr = r.vervoer === "auto" && r.vertraging != null ? drukte(r) : null;
    const kl = r.vervoer !== "auto" ? VERVOER[r.vervoer].k : dr ? dr.k : KLEUR[0];
    const extra = [this._vertraging(r), this._omweg(r), r.veer ? "met veer" : ""].filter(Boolean).map(esc).join(" · ");
    return `<button class="item naarhuis">
      <div class="bol" style="background:${kl}26"><ha-icon icon="mdi:home-import-outline" style="color:${kl}"></ha-icon></div>
      <div class="tekst"><div class="titel">Naar huis</div><div class="sub" style="white-space:normal">${extra || "als je nu vertrekt"}</div></div>
      <div class="rechts"><div class="min">${duur(r.minuten)}</div><div class="sub">thuis om ${hm(r.thuis)}</div></div>
      <ha-icon class="pijl" icon="mdi:chevron-right"></ha-icon></button>`;
  }

  // Popup zoals een grote browser_mod-popup (large: true): 90% van de breedte, kop met sluitknop
  // en titel, en schermvullend op een telefoon.
  _openPopup(a) {
    toonPopup(this, { ...this._ruweConfig, entity: this._entity }, this._hass, a);
  }

  _sluitPopup() {
    if (popupBron === this) sluitGedeeldePopup();
  }

  _maakPopup(a) {
    this._ruimPopup();
    const laag = document.createElement("div");
    laag.className = "reistijd-popup" + (this._config.mobile_popup === "dialog" ? " venster" : "");
    laag.innerHTML = `<style>
      .reistijd-popup { position: fixed; inset: 0; z-index: 9999; display: flex; align-items: center; justify-content: center;
        background: var(--mdc-dialog-scrim-color, rgba(0,0,0,.32)); animation: reistijd-in .15s ease-out; }
      .reistijd-popup .paneel { display: flex; flex-direction: column; width: 90vw; max-height: calc(100dvh - 48px); overflow: hidden;
        border-radius: var(--ha-dialog-border-radius, 28px); color: var(--primary-text-color);
        background: var(--ha-dialog-surface-background, var(--mdc-theme-surface, var(--card-background-color, #1c1c1c)));
        box-shadow: 0 11px 15px -7px rgba(0,0,0,.2), 0 24px 38px 3px rgba(0,0,0,.14), 0 9px 46px 8px rgba(0,0,0,.12); }
      .reistijd-popup .kop { display: flex; align-items: center; gap: 8px; padding: 12px 16px 4px 8px; flex: none; }
      .reistijd-popup .kop button { width: 48px; height: 48px; border: none; border-radius: 50%; background: none; cursor: pointer;
        color: var(--primary-text-color); display: flex; align-items: center; justify-content: center; flex: none; }
      .reistijd-popup .kop button:hover { background: rgba(127,127,127,.15); }
      .reistijd-popup .titel { font-size: 22px; line-height: 28px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
      .reistijd-popup .sub { font-size: 14px; color: var(--secondary-text-color); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
      .reistijd-popup .gevonden { margin-top: 2px; display: flex; align-items: center; gap: 4px; }
      .reistijd-popup .gevonden ha-icon { --mdc-icon-size: 16px; flex: none; }
      .reistijd-popup .inhoud { overflow: auto; flex: 1; padding: 4px 24px 24px;
        --ha-card-background: transparent; --ha-card-box-shadow: none; --ha-card-border-width: 0; }
      @media ${MOBIEL} {
        /* Telefoon: schermvullend, of een groot venster met wat rand (mobile_popup: dialog). Met ruimte voor
           de statusbalk/notch en de balk onderin, zodat het kruisje altijd bereikbaar is. */
        .reistijd-popup .paneel { width: 100vw; height: 100dvh; max-height: none; border-radius: 0; box-sizing: border-box;
          padding: env(safe-area-inset-top, 0px) env(safe-area-inset-right, 0px) env(safe-area-inset-bottom, 0px) env(safe-area-inset-left, 0px); }
        .reistijd-popup.venster .paneel { width: calc(100vw - 16px); height: auto; padding: 0;
          max-height: calc(100dvh - 16px - env(safe-area-inset-top, 0px) - env(safe-area-inset-bottom, 0px));
          border-radius: var(--ha-dialog-border-radius, 28px); }
        .reistijd-popup .kop { padding: 8px 12px 4px 4px; }
        .reistijd-popup .inhoud { padding: 0 12px 12px; }
      }
      @keyframes reistijd-in { from { opacity: 0; } }
    </style>
    <div class="paneel" role="dialog" aria-modal="true">
      <div class="kop"><button title="Sluiten" aria-label="Sluiten"><ha-icon icon="mdi:close"></ha-icon></button>
        <div style="min-width:0"><div class="titel">Route</div>
        </div></div>
      <div class="inhoud"></div></div>`;
    const kaart = document.createElement("reistijd-afspraken-card");
    kaart.setAttribute("popup", "");
    kaart.setConfig({ ...this._config, display: "map", mobile_display: "same", show_list: false, hs_route: false });
    kaart._keuze = a.naar_huis ? { naar_huis: true } : { titel: a.titel, start: a.start };
    kaart._vervoer = this._vervoer;
    kaart._inPopup = true;
    laag.querySelector(".inhoud").appendChild(kaart);
    const toets = (e) => { if (e.key === "Escape") this._ruimPopup(); };
    laag.addEventListener("click", (e) => { if (e.target === laag) this._ruimPopup(); });
    laag.querySelector(".kop button").addEventListener("click", () => this._ruimPopup());
    document.addEventListener("keydown", toets);
    document.body.appendChild(laag);
    this._popup = { laag, kaart, toets };
    kaart.hass = this._hass;
  }

  _ruimPopup() {
    if (this._drager) popupBron = null;
    if (!this._popup) return;
    clearTimeout(this._popup.sluiten);
    document.removeEventListener("keydown", this._popup.toets);
    this._popup.laag.remove();
    this._popup = null;
  }

  _tekenLijst(lijst, gekozen) {
    const el = this.shadowRoot.getElementById("lijst");
    const zonder = this._zonder();
    const vermeld = this._zonderAdres(), huis = this._naarHuis();
    if (!this._config.show_list || this._config.hs_route || (huis ? 1 : 0) + lijst.length + zonder.length + vermeld.length < 2) { el.innerHTML = ""; el.style.display = "none"; return; }
    el.style.display = "";
    const chips = [...lijst.map((a, i) => ({ a, i, t: new Date(a.start).getTime() })),
      ...zonder.map((z, j) => ({ z, j, t: new Date(z.start).getTime() })),
      ...vermeld.map((v) => ({ v, t: beginVan(v.start).getTime() }))].sort((x, y) => x.t - y.t).slice(0, this._maxRijen());
    const huisChip = !huis ? "" : `<button class="chip${gekozen && gekozen.naar_huis ? " aan" : ""}" data-huis="1">Naar huis<small>nu · ${duur(huis.minuten)}${huis.vertraging >= 1 ? ` · +${duur(huis.vertraging)}` : ""}</small></button>`;
    el.innerHTML = huisChip + chips.map((c) => {
      if (c.v) return `<div class="chip vermelding">${esc(c.v.titel)}<small>${vermeldTijd(c.v)}</small></div>`;
      if (c.z) {
        const k = c.z.titel + "|" + c.z.start;
        const tekst = this._bezig[k] ? "bezig…" : this._fout[k] || "route berekenen";
        return `<button class="chip zonder" data-z="${c.j}" title="${esc(c.z.locatie)}">${esc(c.z.titel)}<small>${dag(c.z.start)} ${c.z.hele_dag ? "hele dag" : hm(c.z.start)} · ${esc(tekst)}</small></button>`;
      }
      const a = c.a;
      const aan = gekozen && a.titel === gekozen.titel && a.start === gekozen.start;
      return `<button class="chip${aan ? " aan" : ""}" data-i="${c.i}">${a.vervoer === "fiets" && !a.titel.includes("🚲") ? "🚲 " : a.vervoer === "ov" && !/[🚆🚌🚋]/u.test(a.titel) ? "🚆 " : ""}${esc(a.titel)}<small>${a.terug && new Date(a.start) <= Date.now() ? `bezig · thuis ${hm(a.terug.thuis)}` : `${dag(a.start)} ${a.hele_dag ? "hele dag" : hm(a.start)} · ${duur(a.minuten)}`}</small></button>`;
    }).join("");
    const hk = el.querySelector("button[data-huis]");
    if (hk) hk.addEventListener("click", () => { this._keuze = { naar_huis: true }; this._richting = null; this._bijwerken(); });
    el.querySelectorAll("button[data-i]").forEach((b) => b.addEventListener("click", () => {
      const a = lijst[Number(b.dataset.i)];
      this._keuze = { titel: a.titel, start: a.start };
      this._richting = null;
      this._bijwerken();
    }));
    el.querySelectorAll("button[data-z]").forEach((b) => b.addEventListener("click", () => this._berekenZonder(zonder[Number(b.dataset.z)])));
  }

  // Meldingen onderweg: ernstigste eerst, één regel per melding met weg, wat en wanneer.
  _meldRij(meld) {
    const ernstig = meld.reduce((x, m) => Math.max(x, m.niveau || 1), 0);
    const kl = KLEUR[Math.min(3, Math.max(1, ernstig))];
    const extra = meld.reduce((x, m) => x + (m.vertraging || 0), 0);
    const ic = meld.every((m) => m.icoon === "mdi:bridge") ? "mdi:bridge" : "mdi:alert-outline";
    // Dezelfde melding op dezelfde weg (drie keer "Snelheidsbeperking" op de A12) wordt één regel,
    // met hoe vaak, de grootste vertraging, het vroegste begin en het laatste eind.
    const groepen = new Map();
    for (const m of meld) {
      const sl = `${m.weg || ""}|${m.tekst}|${m.niveau || 1}`;
      const g = groepen.get(sl);
      if (!g) { groepen.set(sl, { ...m, aantal: 1 }); continue; }
      g.aantal += 1;
      g.vertraging = Math.max(g.vertraging || 0, m.vertraging || 0);
      g.van = Math.min(g.van, m.van);
      g.nu = g.nu && m.nu;
      g.begin = g.begin && m.begin ? Math.min(g.begin, m.begin) : null;
      g.eind = g.eind && m.eind ? Math.max(g.eind, m.eind) : null;
    }
    const lijst = [...groepen.values()].sort((a, b) => (b.niveau || 1) - (a.niveau || 1) || (b.vertraging || 0) - (a.vertraging || 0) || a.van - b.van);
    const zicht = this._alleMeld ? lijst : lijst.slice(0, 4);
    // Staat "nu" al in de kop, dan niet nog eens per regel.
    const allesNu = meld.every((m) => m.nu);
    // Het wegnummer staat al vooraan: niet nog eens in de tekst ("File · A3 Köln – Bonn").
    const zonderWeg = (m) => m.weg ? m.tekst.replace(` · ${m.weg} `, " · ").replace(new RegExp(` · ${m.weg}$`), "") : m.tekst;
    const regels = zicht.map((m) => {
      const k = KLEUR[Math.min(3, Math.max(1, m.niveau || 1))];
      return `<div class="mr"><i style="background:${k}"></i>${m.weg ? `<b>${esc(m.weg)}</b>` : ""}`
        + `<span class="mt">${esc(zonderWeg(m))}${m.aantal > 1 ? ` <span class="keer">${m.aantal}×</span>` : ""}${m.vertraging ? ` <em style="color:${k}">+${m.vertraging} min</em>` : ""}`
        // "nu" rechts (behalve als de kop het al zegt); een periode (werkzaamheden) op een eigen regeltje eronder.
        + `${wanneer(m) === "nu" ? "" : `<small>${wanneer(m)}</small>`}</span>${wanneer(m) === "nu" && !allesNu ? `<span class="mw">nu</span>` : ""}</div>`;
    }).join("");
    const meer = lijst.length > 4
      ? `<button class="meer">${this._alleMeld ? "minder tonen" : `en nog ${lijst.length - 4}`}</button>` : "";
    const titel = meld.length === 1 ? "1 melding" : `${meld.length} meldingen`;
    return this._sectie(ic, kl, "Onderweg" + (allesNu ? " · nu" : ""),
      `${titel}${extra ? ` <span style="color:${kl}">+${duur(extra)}</span>` : ""}`, "", `<div class="meldlijst">${regels}${meer}</div>`);
  }

  // Eén blok in de rechterkolom: klein icoon en label links, de waarde rechts, uitleg eronder.
  _sectie(ic, kl, label, waarde, sub, inhoud = "") {
    const onder = Array.isArray(sub) ? sub.filter(Boolean).map((x) => `<span class="regel">${x}</span>`).join("") : sub;
    return `<div class="sectie"><div class="skop"><ha-icon icon="${ic}" style="color:${kl}"></ha-icon>`
      + `<span class="slabel">${label}</span><span class="swaarde">${waarde}</span></div>`
      + `${onder ? `<div class="ssub">${onder}</div>` : ""}${inhoud}</div>`;
  }

  // Waarde als gekleurd label (Druk · +12 min).
  _pil(tekst, kl) {
    return `<span class="pil" style="color:${kl};background:${kl}24">${tekst}</span>`;
  }

  // De rit als balk: drukte, files en OV-delen op hun plek, van vertrek tot aankomst.
  _balk(a, d, modus) {
    const n = Math.max(1, ((d && d.punten) || []).length - 1);
    const pct = (i) => Math.min(100, Math.max(0, (i / n) * 100)).toFixed(2);
    const basis = (VERVOER[modus] || {}).k || KLEUR[0];
    const stukken = [];
    if (modus === "ov") for (const x of a.delen || []) {
      if (x.eind > x.begin) stukken.push({ van: x.begin, tot: x.eind, k: x.soort === "lopen" ? "#8a909680" : deel(x.soort).k });
    } else if (modus === "auto" && d) {
      const lijst = [];
      for (const s of (d.drukte && d.drukte.stukken) || []) if (s.van < s.tot) lijst.push({ n: Math.min(3, Math.max(1, s.niveau)), van: s.van, tot: s.tot });
      for (const s of d.ndw || []) { const v = ndwNiveau(s); if (v && s.van < s.tot) lijst.push({ n: v, van: s.van, tot: s.tot }); }
      for (const s of d.secties || []) if (s.van < s.tot) lijst.push({ n: s.soort === "ROAD_CLOSURE" ? 4 : Math.min(4, Math.max(1, s.niveau || 1)), van: s.van, tot: s.tot });
      lijst.sort((x, y) => x.n - y.n).forEach((x) => stukken.push({ van: x.van, tot: x.tot, k: KLEUR[x.n] }));
    }
    const delen = d && d.punten && d.punten.length > 1
      ? stukken.map((x) => `<i style="left:${pct(x.van)}%;width:${Math.max(0.8, pct(x.tot) - pct(x.van))}%;background:${x.k}"></i>`).join("") : "";
    return `<div class="balk" style="--basis:${basis}">${delen}</div>`;
  }

  // De knop Navigeer: opent de rit in Google Maps, Apple Kaarten of Waze. Moet je laden, dan gaan de
  // laadstops mee die je nog niet voorbij bent.
  _navigeer(a, d, modus) {
    const keuze = this._config.navigation;
    if (keuze === "none" || !a.naar || typeof a.naar.lat !== "number") return "";
    const st = this._hass && this._hass.states[this._entity];
    const p = st && st.attributes.persoon && this._hass.states[st.attributes.persoon];
    const plek = p && typeof p.attributes.latitude === "number" ? [p.attributes.latitude, p.attributes.longitude] : null;
    const nodig = modus === "auto" && a.laden && a.laden.status !== "niet_nodig";
    const gehad = nodig ? kmGereden(d && d.punten, plek) : 0;
    let stops = nodig ? ((d && d.laadpalen) || []).filter((x) => x.stop && x.km > gehad + 1).sort((x, y) => x.km - y.km) : [];
    if (isMobiel()) stops = stops.slice(0, NAV_STOPS_MOBIEL);
    const via = stops.map((x) => `${x.lat},${x.lon}`), doel = `${a.naar.lat},${a.naar.lon}`;
    const apps = Object.entries(NAVIGATIE).filter(([, n]) => n.modus[modus]);
    const link = (n, klasse, tekst) => `<a class="${klasse}" href="${esc(n.url(doel, n.stops ? via : [], n.modus[modus]))}" target="_blank" rel="noopener noreferrer">`
      + `<ha-icon icon="${klasse ? "mdi:navigation-variant" : n.ic}"></ha-icon>${tekst}</a>`;
    const aantal = `${via.length} ${via.length === 1 ? "laadstop" : "laadstops"}`;
    const vast = apps.find(([k]) => k === keuze);
    if (vast) {
      return `<div class="navigeer">${link(vast[1], "navknop", "Navigeer")}${via.length ? `<div class="navnoot">${vast[1].stops ? `via ${aantal}` : "zonder de laadstops"}</div>` : ""}</div>`;
    }
    return `<div class="navigeer"><button class="navknop" aria-expanded="${!!this._navOpen}"><ha-icon icon="mdi:navigation-variant"></ha-icon>Navigeer</button>
      <div class="navkeuze"${this._navOpen ? "" : " hidden"}>${apps.map(([, n]) => link(n, "", n.t)).join("")}
      ${via.length ? `<div class="navnoot" style="flex:1 1 100%">via ${aantal}; Waze gaat direct naar je bestemming</div>` : ""}</div></div>`;
  }

  _tekenInfo(a, d, modus = "auto", fout = "", origineel = null) {
    const info = this.shadowRoot.getElementById("info");
    if (!info) return;
    const fiets = modus !== "auto", ov = modus === "ov";
    // De terugreis: van de afspraak naar huis, vertrek na het einde van de afspraak.
    const terug = a.richting === "terug";
    const over = (new Date(a.vertrek).getTime() - Date.now()) / 60000;
    const kv = terug ? (over < 15 ? KLEUR[2] : "#7fb38f") : over < 0 ? KLEUR[3] : over < 60 ? KLEUR[2] : "#7fb38f";
    const tot = terug && over < 1 ? "nu" : over < 0 ? "had al weg gemoeten" : over < 90 ? `over ${Math.round(over)} min` : dag(a.vertrek);
    const dr = fiets ? null : drukte(a);
    const wegen = [...new Set((a.straten || []).map((x) => x.split(" - ")[0].trim()).filter(Boolean))];
    // Europese nummers (E35) lopen over dezelfde weg als een A-weg: alleen tonen als er geen A- of N-weg is.
    const an = wegen.filter((x) => /^[AN]\d+/.test(x));
    const groot = an.length ? an : wegen.filter((x) => /^E\d+/.test(x));
    const flits = fiets ? [] : (d && d.flitsers) || [];
    const wegDrukte = (d && d.drukte && d.drukte.wegen) || {};
    // Fiets: alleen bruggen die open staan (de integratie geeft dan niets anders terug).
    const meld = ov ? [] : (d && d.meldingen) || [];
    const wissel = `<div class="wissel">${Object.entries(VERVOER).map(([v, { ic, t }]) =>
      `<button data-v="${v}" class="${v === modus ? "aan" : ""}" title="${t}"><ha-icon icon="${ic}"></ha-icon>${t}</button>`).join("")}</div>`;

    // ---- De rit: vertrek, duur en aankomst in één blok ----
    const delen = ov ? (a.delen || []) : [];
    const ritten = delen.filter((x) => x.soort !== "lopen");
    const overstap = Math.max(0, ritten.length - 1);
    let aankomst = hm(a.aankomst || a.start), aankomstLabel = "Aankomst";
    const voor = a.aankomst ? Math.round((new Date(a.start) - new Date(a.aankomst)) / 60000) : a.marge ?? 10;
    let aankomstSub = voor < 0 ? `${-voor} min te laat` : `${voor} min voor de afspraak`;
    let aankomstKl = "";
    if (terug) {
      aankomst = hm(a.thuis);
      aankomstLabel = "Thuis";
      aankomstSub = a.naar_huis ? this._vertraging(a) : a.eind ? `afspraak tot ${hm(a.eind)}` : "";
    } else if (this._live) {
      const marge = Math.round((new Date(a.start) - new Date(this._live.aankomst)) / 60000);
      aankomstKl = marge < 0 ? KLEUR[3] : marge < 5 ? KLEUR[2] : "#7fb38f";
      aankomst = hm(this._live.aankomst);
      aankomstLabel = "Aankomst · live";
      aankomstSub = `nog ${duur(this._live.minuten)} · ${marge < 0 ? -marge + " min te laat" : marge + " min voor de afspraak"}`;
    }
    // Doorrijden en te krap: je kunt pas weg als de vorige afspraak afgelopen is. Dat staat in het
    // ritblok zelf: de aankomst in oranje (minder marge) of rood (te laat), met een pil erbij.
    let krapPil = "";
    if (!terug && !this._live && a.krap) {
      const laat = voor < 0;
      aankomstKl = laat ? KLEUR[3] : KLEUR[2];
      aankomstSub = laat ? `${-voor} min te laat` : `${voor} min voor de afspraak`;
      krapPil = this._pil(laat ? "te laat" : `${a.krap} min krap`, aankomstKl);
    }
    const midden = ov
      ? `${duur(a.minuten)} · ${ritten.length ? (overstap ? overstap + "× overstappen" : "direct") : "lopen"}`
      : `${duur(a.minuten)} · ${nl(a.km)} km`;
    const noot = ov
      ? ["volgens de dienstregeling", !ritten.length ? "lopen is het snelst" : "", vanafTekst(a)]
      : fiets
        ? ["zonder verkeer", a.wind_extra ? `incl. ${a.wind_extra} min tegenwind` : "", pauzeTekst(a).replace(/^ · /, ""), vanafTekst(a)]
        : [(a.bron || "TomTom") !== "TomTom" ? "route zonder verkeersdata (OpenStreetMap)" + (a.verkeer_geschat ? ", spits geschat" : "")
            : a.voorspeld ? "verwacht verkeer om " + hm(a.vertrek) : "met het verkeer van nu",
          a.ndw_extra > 0 && a.ndw_extra >= (a.spits_extra || 0) ? `incl. ${a.ndw_extra} min extra volgens ${meetbron(a)}`
            : a.spits_extra > 0 ? `incl. ${a.spits_extra} min extra marge` : "",
          laadtijdTekst(a), pauzeTekst(a).replace(/^ · /, ""), vanafTekst(a)];
    const rit = `<div class="rit">
        <div class="ritkop">
          <div><div class="rlabel">${a.naar_huis ? "Vertrek" : terug ? "Vertrek terug" : a.krap && a.vanaf_eind ? "Vertrek, na " + esc(a.vanaf || "vorige") : "Vertrek"}</div><div class="rtijd">${hm(a.vertrek)}</div></div>
          <span class="rduur"><ha-icon icon="${(VERVOER[modus] || VERVOER.auto).ic}"></ha-icon>${midden}</span>
          <div class="rechts"><div class="rlabel">${aankomstLabel}</div><div class="rtijd klein"${aankomstKl ? ` style="color:${aankomstKl}"` : ""}>${aankomst}</div></div>
        </div>
        <div class="ritlijn"><span class="stip" style="background:${kv}"></span>${this._balk(a, d, modus)}<span class="stip doel"></span></div>
        <div class="ritonder">${this._pil(tot, kv)}${krapPil}<span class="rsub"${krapPil ? ` style="color:${aankomstKl}"` : ""}>${aankomstSub}</span></div>
        <div class="ritnoot">${noot.filter(Boolean).join(" · ")}</div>
        ${!terug && origineel && origineel.door_naar ? `<button class="ritterug ritdoor" title="Rit naar ${esc(origineel.door_naar)} tonen"><ha-icon icon="mdi:arrow-right-bold-outline"></ha-icon><span>Daarna door naar <b>${esc(origineel.door_naar)}</b></span></button>`
          : terug || !origineel ? "" : origineel.terug && modus === (origineel.vervoer || "auto")
          ? `<button class="ritterug" title="Terugreis tonen"><ha-icon icon="mdi:home-import-outline"></ha-icon><span>Terug: vertrek <b>${hm(origineel.terug.vertrek)}</b> · thuis <b>${hm(origineel.terug.thuis)}</b> · ${duur(origineel.terug.minuten)}</span></button>`
          : origineel.eind && !fout
            ? `<button class="ritterug" title="Terugreis berekenen"><ha-icon icon="mdi:home-import-outline"></ha-icon><span>Afspraak tot <b>${hm(origineel.eind)}</b> · terugreis berekenen</span></button>` : ""}
      </div>`;

    // ---- Secties eronder ----
    const secties = [];
    if (ov && ritten.length) {
      secties.push(this._sectie("mdi:transit-connection-variant", OV_KLEUR, "Reis", `${ritten.length} ${ritten.length === 1 ? "rit" : "ritten"}`, "",
        `<div class="reis">${delen.map((x) => {
          const dl = deel(x.soort), min = Math.round((new Date(x.aankomst) - new Date(x.vertrek)) / 60000);
          return x.soort === "lopen"
            ? `<div class="deel lopen"><ha-icon icon="${dl.ic}" style="color:${dl.k}"></ha-icon><span>${hm(x.vertrek)}</span><span>${min} min lopen${x.naar ? " naar " + esc(x.naar) : ""}</span></div>`
            : `<div class="deel"><ha-icon icon="${dl.ic}" style="color:${dl.k}"></ha-icon><span>${hm(x.vertrek)}</span><span><b style="background:${dl.k}">${esc(x.lijn || x.soort)}</b>${x.richting ? " → " + esc(x.richting) : ""}<br><small>${esc(x.van)} → ${esc(x.naar)} · ${hm(x.aankomst)}</small></span></div>`;
        }).join("")}</div>`));
    }
    // Fiets: wind langs de route en regen rond de rit.
    if (modus === "fiets" && a.wind) {
      const w = a.wind, naar = (w.van + 180) % 360;
      const kl = w.tegen > 8 ? KLEUR[2] : w.tegen > 3 ? KLEUR[1] : "#7fb38f";
      const sub = w.tegen > 3 ? `vooral tegenwind${w.extra > 0 ? `, ${w.extra} min langer` : ""}`
        : w.tegen < -3 ? `vooral wind mee${w.extra < 0 ? `, misschien ${-w.extra} min sneller` : ""}` : "vooral zijwind";
      secties.push(this._sectie("mdi:navigation", kl, "Wind", `${w.bft} Bft uit het ${kompas(w.van)}`, sub)
        .replace('icon="mdi:navigation" style="', `icon="mdi:navigation" style="transform:rotate(${naar}deg);`));
    }
    if (modus === "fiets" && a.regen) {
      const r = a.regen;
      const kl = r.droog ? "#7fb38f" : r.mm >= 2 ? KLEUR[3] : KLEUR[2];
      secties.push(this._sectie(r.droog ? "mdi:weather-partly-cloudy" : "mdi:weather-pouring", kl, "Regen",
        this._pil(r.droog ? "Droog" : `${r.bron === "Buienradar" ? "tot " : "± "}${nl(r.mm)} mm/u`, kl),
        [r.bron === "Buienradar" ? "volgens Buienradar" : "volgens de verwachting" + (r.kans ? ` · ${r.kans}% kans` : ""),
          r.droog_vanaf ? `de hele rit droog als je om ${hm(r.droog_vanaf)} vertrekt` : ""]));
    }
    // Route zonder verkeersgegevens (Valhalla, zonder TomTom-sleutel) en ook geen spitsschatting
    // of NDW-meting: dan weten we niets over het verkeer, dus niet "Rustig" zeggen.
    const zonderVerkeer = dr && (a.bron || "TomTom") === "Valhalla" && !(a.spits_extra > 0) && !(a.ndw_extra > 0) && !(a.ndw_km > 0);
    if (zonderVerkeer) {
      secties.push(this._sectie("mdi:traffic-light", "#9aa1a9", "Verkeer", this._pil("Onbekend", "#9aa1a9"),
        ["rijtijd zonder files of drukte", "met een TomTom-sleutel komt het verwachte verkeer erbij"]));
    } else if (dr) {
      const tt = a.minuten_tomtom != null ? a.minuten_tomtom - a.minuten_rustig : 0, rg = a.regen_extra || 0;
      const marge = a.minuten_tomtom != null ? a.minuten - a.minuten_tomtom - rg - stilstand(a) : 0, stuk = [];
      if (a.omweg) stuk.push(`${a.omweg} min omrijden`);
      if (tt > 0) stuk.push(tt + (a.verkeer_geschat ? " min drukte (geschat)" : " min verkeer"));
      if (marge > 0) stuk.push(marge + " min " + ((a.ndw_extra || 0) > 0 && a.ndw_extra >= (a.spits_extra || 0) ? "extra volgens " + meetbron(a) : "extra marge"));
      if (rg > 0) stuk.push(rg + " min regenmarge");
      secties.push(this._sectie("mdi:traffic-light", dr.k, "Verkeer", this._pil(dr.t + (dr.x >= 3 ? ` · +${duur(dr.x)}` : ""), dr.k),
        [`normaal ${duur(a.minuten_normaal || a.minuten_rustig)}` + (a.omweg && a.normale_route ? ` via ${esc(a.normale_route.split("; ").join(", "))}` : "") + (stuk.length ? "" : ", als het rustig is op de weg"),
          stuk.length ? stuk.join(" + ") : "",
          a.ndw_km ? `${meetbron(a)} ${meetbron(a).includes(" en ") ? "meten" : "meet"} ${a.ndw_km} km` : ""]));
    }
    if (a.veer) {
      secties.push(this._sectie("mdi:ferry", "#1b9aaa", "Veer", this._pil("Op je route", "#1b9aaa"),
        ["kijk of het vaart: wachten telt misschien niet mee", a.zonder_veren ? "geen route zonder veer gevonden" : ""]));
    }
    const plan = d && d.laadplan;
    if (a.laden || plan) {
      const l = a.laden ? laadTekst(a.laden) : { kl: "#7fb38f", kort: `Om de ${plan.om_de} km`, sub: ["vul je actieradius in voor een plan op maat"] };
      // Eerst de laadstops, dan de plekken bij de afspraak; zonder stops de plekken onderweg.
      const alle = ((d && d.laadpalen) || []).filter((p) => p.tip);
      const tips = alle.filter((p) => p.stop || p.bij_doel || !(plan && plan.stops)).slice(0, 8).map((p) =>
        `⚡ ${p.stop ? `<b>Stop ${p.stop}</b> · ` : ""}${p.bij_doel ? "bij je afspraak" : `na ${Math.round(p.km)} km`}: ${esc(p.naam)}, ${p.kw} kW${p.totaal && p.vrij != null ? `, nu ${p.vrij} van ${p.totaal} vrij` : ""}`);
      if (plan && !plan.compleet) tips.push("⚠️ niet genoeg snelladers gevonden voor de hele route");
      secties.push(this._sectie(modus === "fiets" ? "mdi:battery-charging" : "mdi:ev-station", l.kl, "Laden", this._pil(l.kort, l.kl), [...l.sub, ...tips]));
    }
    if (meld.length) secties.push(this._meldRij(meld));
    if (!this._inPopup && flits.length) {
      secties.push(this._sectie("mdi:cctv", KLEUR[1], "Flitsers onderweg", `${flits.length}`,
        flits.filter((f) => f.max).slice(0, 4).map((f) => (f.soort === "traject" ? "trajectcontrole " : "") + esc(f.max) + " km/u").join(" · ")));
    }
    const chips = (groot.length ? groot : wegen.slice(0, 5));
    info.innerHTML = `
      <div class="kopregel"><div style="min-width:0">
        <div class="datum">${a.naar_huis ? "Als je nu vertrekt" : terug ? `Terug naar huis · ${dag(a.eind || a.vertrek)} na ${hm(a.eind || a.vertrek)}` : `${dag(a.start)} · ${a.hele_dag ? `hele dag, uitgegaan van ${hm(a.start)}` : hm(a.start)}`}</div>
        <div class="titel">${esc(a.titel)}</div>
        <div class="adres">${esc(a.locatie || a.adres)}</div>
        ${a.adres && (a.adres_grof || !zelfdeAdres(a.locatie, a.adres)) ? `<div class="adres gevonden"${a.adres_grof ? ` style="color:${KLEUR[2]}"` : ""}><ha-icon icon="mdi:map-marker-check-outline"></ha-icon>Gevonden: ${esc(a.adres)}${a.adres_grof ? " · alleen ongeveer" : ""}</div>` : ""}</div></div>
      ${wissel}
      ${fout ? `<div class="let-op"><ha-icon icon="mdi:alert-circle-outline"></ha-icon><div><b>${esc(fout)}</b><br>hieronder de route ${a.naar_huis ? a.vervoer === "ov" ? "met het OV" : a.vervoer === "fiets" ? "met de fiets" : "met de auto" : "van de afspraak zelf"}</div></div>` : ""}
      ${rit}
      ${this._navigeer(a, d, fout ? a.vervoer || "auto" : modus)}
      ${secties.length ? `<div class="secties">${secties.join("")}</div>` : ""}
      <div class="voet">
        ${!fiets && chips.length ? `<div class="wegen"><span class="via">via</span>${chips.map((w) => {
          const n = wegDrukte[w], t = n ? ["", "iets drukker", "druk", "erg druk"][Math.min(3, n)] : "";
          return `<span class="weg"${n ? ` title="${esc(w)}: ${t}"` : ""}>${n ? `<i style="background:${KLEUR[Math.min(4, n)]}"></i>` : ""}${esc(w)}</span>`;
        }).join(`<span class="pijl">›</span>`)}</div>` : ""}
        <button class="bron" title="Bronnen">Bijgewerkt ${hm(a.berekend)}<ha-icon icon="mdi:information-outline"></ha-icon></button>
        <div class="bronnen" hidden>Bronnen: ${esc(a.bron || "TomTom")}${modus === "fiets" && (a.bron || "TomTom") === "TomTom" ? " (fiets)" : ""}${ov ? " · OpenStreetMap" : ""}${this._bronnen(a, meld)}</div>
      </div>`;
    const nav = info.querySelector("button.navknop");
    if (nav) nav.addEventListener("click", (ev) => {
      ev.stopPropagation();
      this._navOpen = !this._navOpen;
      nav.setAttribute("aria-expanded", String(this._navOpen));
      info.querySelector(".navkeuze").hidden = !this._navOpen;
    });
    const bron = info.querySelector("button.bron");
    if (bron) bron.addEventListener("click", (ev) => { ev.stopPropagation(); const b = info.querySelector(".bronnen"); b.hidden = !b.hidden; });
    const meer = info.querySelector(".meldlijst .meer");
    if (meer) meer.addEventListener("click", (ev) => { ev.stopPropagation(); this._alleMeld = !this._alleMeld; this._tekenInfo(a, d, modus, fout, origineel); });
    const naarTerug = info.querySelector(".ritterug:not(.ritdoor)");
    if (naarTerug) naarTerug.addEventListener("click", (ev) => { ev.stopPropagation(); this._zetRichting("terug"); });
    // Doorrijden: naar de volgende afspraak van de reeks.
    const door = info.querySelector(".ritdoor");
    if (door && origineel) door.addEventListener("click", (ev) => { ev.stopPropagation(); this._zetRichting("terug"); });
    info.querySelectorAll(".wissel button").forEach((b) => b.addEventListener("click", () => {
      if (b.dataset.v === this._modusNu) return;
      this._vervoer = b.dataset.v;
      this._vingerafdruk = null;
      this._bijwerken();
    }));
  }

  // ---------- kaart ----------

  _geo(a, d) {
    const punten = (d && d.punten && d.punten.length > 1) ? d.punten : [[a.van.lat, a.van.lon], [a.naar.lat, a.naar.lon]];
    const ll = punten.map(([la, lo]) => [lo, la]);
    const stuk = (van, tot) => ll.slice(Math.max(0, van), Math.min(ll.length, tot + 1));
    const feats = [{ type: "Feature", properties: { k: (VERVOER[this._modusNu] || {}).k || KLEUR[0], b: 5 }, geometry: { type: "LineString", coordinates: ll } }];
    // OV: elk deel in zijn eigen kleur (lopen dun en grijs).
    if (this._modusNu === "ov") for (const x of a.delen || []) {
      if (x.eind > x.begin) feats.push({ type: "Feature", properties: { k: deel(x.soort).k, b: x.soort === "lopen" ? 3 : 6 },
        geometry: { type: "LineString", coordinates: stuk(x.begin, x.eind) } });
    }
    // Drukte op de lijn zelf: de verwachting van TomTom, de files van TomTom én wat NDW nu meet.
    // Het hoogste niveau komt bovenop, zodat een rood stuk niet onder een geel stuk verdwijnt.
    const kleur = [];
    for (const s of (d && d.drukte && d.drukte.stukken) || []) {
      if (s.van < s.tot) kleur.push({ n: Math.min(3, Math.max(1, s.niveau)), b: 5, van: s.van, tot: s.tot });
    }
    for (const s of (d && d.ndw) || []) {
      const n = ndwNiveau(s);
      if (n && s.van < s.tot) kleur.push({ n, b: 5, van: s.van, tot: s.tot });
    }
    for (const s of (d && d.secties) || []) {
      if (s.van >= s.tot) continue;
      kleur.push({ n: s.soort === "ROAD_CLOSURE" ? 4 : Math.min(4, Math.max(1, s.niveau || 1)), b: 6, van: s.van, tot: s.tot });
    }
    kleur.sort((x, y) => x.n - y.n).forEach((x) => feats.push({ type: "Feature", properties: { k: KLEUR[x.n], b: x.b },
      geometry: { type: "LineString", coordinates: stuk(x.van, x.tot) } }));
    const ndw = ((d && d.ndw) || []).map((s) => ({ type: "Feature", properties: { k: ndwNiveau(s) ? KLEUR[ndwNiveau(s)] : "#7fb38f" },
      geometry: { type: "LineString", coordinates: stuk(s.van, s.tot) } }));
    // Werkzaamheden en afsluitingen: gestreepte lijn aan de andere kant van de route.
    const werk = ((d && d.meldingen) || []).filter((m) => m.tot > m.van).map((m) => ({ type: "Feature",
      properties: { k: KLEUR[Math.min(4, Math.max(1, m.niveau || 1))] }, geometry: { type: "LineString", coordinates: stuk(m.van, m.tot) } }));
    const meld = ((d && d.meldingen) || []).map((m) => ({ ...m, ll: [m.lijn[0][1], m.lijn[0][0]] }));
    const punt = (lo, la, soort) => ({ type: "Feature", properties: { soort }, geometry: { type: "Point", coordinates: [lo, la] } });
    // Met een foto van de persoon staat die op het startpunt (zoals op de kaart van HA), anders een groene stip.
    const pt = [...(this._jij() ? [] : [punt(a.van.lon, a.van.lat, "start")]), punt(a.naar.lon, a.naar.lat, "doel")];
    const flits = (d && d.flitsers) || [], palen = (d && d.laadpalen) || [];
    const druk = kleur.length > 0;
    const ov = this._modusNu === "ov" ? [...new Set((a.delen || []).map((x) => x.soort))] : [];
    // OV: instappen, overstappen en uitstappen als punten op de kaart (tik voor lijn, perron-tijd).
    const haltes = [];
    if (this._modusNu === "ov") {
      const ritten = (a.delen || []).filter((x) => x.soort !== "lopen");
      const op = (k) => ll[Math.min(ll.length - 1, Math.max(0, k))];
      const lijn = (x) => `${deel(x.soort).ic === "mdi:train" ? "" : esc(x.soort) + " "}<b>${esc(x.lijn || x.soort)}</b>${x.richting ? " → " + esc(x.richting) : ""}`;
      ritten.forEach((x, i) => {
        const vorige = ritten[i - 1];
        if (!op(x.begin)) return;
        haltes.push(vorige
          ? { c: op(x.begin), kl: deel(x.soort).k, ic: "mdi:swap-horizontal", kop: `Overstappen · ${esc(x.van)}`,
              tekst: `Aankomst ${hm(vorige.aankomst)} met ${lijn(vorige)}<br>Vertrek ${hm(x.vertrek)} met ${lijn(x)}`
                + `<div style="font-size:12px;color:#9aa1a9;margin-top:3px">${Math.round((new Date(x.vertrek) - new Date(vorige.aankomst)) / 60000)} min overstaptijd${vorige.naar && vorige.naar !== x.van ? " · lopen vanaf " + esc(vorige.naar) : ""}</div>` }
          : { c: op(x.begin), kl: deel(x.soort).k, ic: deel(x.soort).ic, kop: `Instappen · ${esc(x.van)}`,
              tekst: `Vertrek ${hm(x.vertrek)} met ${lijn(x)}` });
      });
      const laatste = ritten[ritten.length - 1];
      if (laatste && op(laatste.eind)) haltes.push({ c: op(laatste.eind), kl: deel(laatste.soort).k, ic: "mdi:exit-run",
        kop: `Uitstappen · ${esc(laatste.naar)}`, tekst: `Aankomst ${hm(laatste.aankomst)} met ${lijn(laatste)}` });
    }
    return { ll, meld, flits, palen, druk, ov, haltes, werk: { type: "FeatureCollection", features: werk },
      lijnen: { type: "FeatureCollection", features: feats }, ndw: { type: "FeatureCollection", features: ndw },
      punten: { type: "FeatureCollection", features: pt } };
  }

  // Licht of donker: met de knop op de kaart gekozen (per browser), anders map_theme, anders zoals HA.
  _donker() {
    if (this._config && this._config.map_theme_button !== false) {
      let eigen = stijlGeheugen;
      try { eigen = localStorage.getItem(STIJL_OPSLAG); } catch (e) { /* geen opslag: het geheugen */ }
      if (eigen === "dark" || eigen === "light") return eigen === "dark";
    }
    return this._donkerVolgensConfig();
  }

  _donkerVolgensConfig() {
    const keuze = this._config && this._config.map_theme;
    if (keuze === "dark") return true;
    if (keuze === "light") return false;
    return !!(this._hass && this._hass.themes && this._hass.themes.darkMode);
  }

  async _stijl() {
    const H = this._hass, o = location.origin;
    const donker = this._donker();
    this._kaartDonker = donker;
    // Volledig adres maken, maar {z}/{x}/{y}/{fontstack}/{range} niet laten coderen door URL().
    const abs = (u) => (typeof u === "string"
      ? new URL(u, o + "/").href.replace(/%7B/gi, "{").replace(/%7D/gi, "}") : u);
    try {
      // HA's eigen kaartstijl gebruikt relatieve adressen; MapLibre wil volledige. We halen de stijl
      // en de tilejson zelf op (met inlog) en maken alle adressen volledig.
      const t = await H.fetchWithAuth("/api/map_tiles/tilejson.json", { cache: "no-store" });
      if (t.ok) {
        const tj = await t.json();
        const st = await (await fetch(`${o}/static/map/${donker ? "dark" : "light"}.json`)).json();
        for (const bron of Object.values(st.sources || {})) {
          if (bron.url && bron.url.includes("/api/map_tiles/tilejson.json")) {
            delete bron.url;
            Object.assign(bron, { ...tj, tiles: (tj.tiles || []).map(abs) });
          } else if (bron.url) bron.url = abs(bron.url);
          if (bron.tiles) bron.tiles = bron.tiles.map(abs);
        }
        if (st.glyphs) st.glyphs = abs(st.glyphs);
        if (Array.isArray(st.sprite)) st.sprite = st.sprite.map((x) => ({ ...x, url: abs(x.url) }));
        else if (st.sprite) st.sprite = abs(st.sprite);
        return { stijl: st, ha: true };
      }
    } catch (e) { /* HA-kaart niet beschikbaar */ }
    return { stijl: `https://tiles.openfreemap.org/styles/${donker ? "dark" : "liberty"}`, ha: false };
  }

  // Rechtsboven op de kaart: automatisch / licht / donker. Automatisch = de instelling (map_theme) of HA.
  _stijlKeuze() {
    let eigen = stijlGeheugen;
    try { eigen = localStorage.getItem(STIJL_OPSLAG); } catch (e) { /* geen opslag: het geheugen */ }
    return eigen === "light" || eigen === "dark" ? eigen : "auto";
  }

  _stijlKnop(doos) {
    const ouder = doos.parentElement;
    if (!ouder) return;
    let groep = ouder.querySelector(".stijlknop");
    if (this._config.map_theme_button === false) { if (groep) groep.remove(); return; }
    const nl = !((this._hass && this._hass.locale && this._hass.locale.language) || "nl").startsWith("en");
    const keuzes = [
      ["auto", "mdi:theme-light-dark", nl ? "Kaart automatisch licht of donker" : "Map light or dark automatically"],
      ["light", "mdi:weather-sunny", nl ? "Lichte kaart" : "Light map"],
      ["dark", "mdi:weather-night", nl ? "Donkere kaart" : "Dark map"],
    ];
    if (!groep) {
      groep = document.createElement("div");
      groep.className = "stijlknop";
      groep.setAttribute("role", "radiogroup");
      groep.setAttribute("aria-label", nl ? "Kaartstijl" : "Map style");
      for (const [waarde, icoon, titel] of keuzes) {
        const knop = document.createElement("button");
        knop.dataset.stijl = waarde;
        knop.title = titel;
        knop.setAttribute("role", "radio");
        knop.setAttribute("aria-label", titel);
        knop.innerHTML = `<ha-icon icon="${icoon}"></ha-icon>`;
        knop.addEventListener("click", (e) => {
          e.stopPropagation();
          if (this._stijlKeuze() === waarde) return;
          stijlGeheugen = waarde === "auto" ? null : waarde;
          try {
            if (stijlGeheugen) localStorage.setItem(STIJL_OPSLAG, stijlGeheugen);
            else localStorage.removeItem(STIJL_OPSLAG);
          } catch (err) { /* geen opslag: alleen tot de pagina herladen wordt */ }
          this._stijlKnop(doos);
          if (this._donker() !== this._kaartDonker) {
            this._verwijderKaart();
            this._vingerafdruk = null;
            this._bijwerken();
          }
        });
        groep.appendChild(knop);
      }
      ouder.appendChild(groep);
    }
    const nu = this._stijlKeuze();
    for (const knop of groep.children) {
      const aan = knop.dataset.stijl === nu;
      knop.classList.toggle("aan", aan);
      knop.setAttribute("aria-checked", aan ? "true" : "false");
    }
  }

  // Kaart weg, met zijn ResizeObserver (anders blijft die een verwijderde kaart aanroepen).
  // Open bronnen van de meldingen onder de kaart: " · NDW · Verkeerscentrum".
  _bronnen(a, meld) {
    const namen = new Set(meld.map((m) => m.bron === "Melvin" ? "NDW" : m.bron).filter((b) => b && b !== "TomTom"));
    if (a.ndw_km) for (const b of meetbron(a).split(" en ")) namen.add(b);
    return [...namen].map((n) => " · " + esc(n)).join("");
  }

  _verwijderKaart() {
    if (this._kijker) { this._kijker.disconnect(); this._kijker = null; }
    if (this._kaart) { this._kaart.remove(); this._kaart = null; }
    this._kaartSleutel = null;
  }

  async _tekenKaart(a, d, sleutel) {
    const doos = this.shadowRoot.getElementById("kaart");
    if (!doos || this._kaartSleutel === sleutel) return;
    const g = this._geo(a, d);
    if (this._kaart) {
      const m = this._kaart;
      if (m.getSource("lijnen")) {
        m.getSource("lijnen").setData(g.lijnen);
        m.getSource("ndw").setData(g.ndw);
        m.getSource("werk").setData(g.werk);
        m.getSource("punten").setData(g.punten);
        this._meldMarkers(m, g);
        this._kaartSleutel = sleutel;
        // Andere route (heen/terug, ander vervoer): de hele nieuwe route in beeld. Bij een gewone
        // update van dezelfde route (elke paar minuten) blijft je eigen zoom staan.
        const id = routeId(g.ll);
        if (id !== this._routeId) { this._routeId = id; this._pas(m, g.ll, true); }
        return;
      }
      this._verwijderKaart(); // nog aan het laden: opnieuw beginnen
    }
    this._kaartSleutel = sleutel; // meteen claimen: geen tweede kaart tijdens het laden
    let ml;
    try {
      ml = await laadMaplibre();
      if (!this.shadowRoot.querySelector("link[data-ml]")) {
        const l = document.createElement("link");
        l.rel = "stylesheet"; l.href = maplibreUrl("maplibre-gl.css"); l.dataset.ml = "1";
        this.shadowRoot.appendChild(l);
      }
    } catch (e) {
      this._svg(doos, g);
      return;
    }
    const { stijl } = await this._stijl();
    // Tijdens het laden naar een andere afspraak gesprongen of de kaart weggehaald: niets meer tekenen.
    if (!doos.isConnected || this._kaartSleutel !== sleutel) return;
    const o = location.origin;
    const m = new ml.Map({
      container: doos, style: stijl, attributionControl: { compact: true },
      transformRequest: (url) => {
        // HA's kaartstijl gebruikt relatieve adressen (/api/map_tiles/...): eerst volledig maken.
        const vol = new URL(url, location.href).href;
        const A = this._hass && this._hass.auth;
        return vol.startsWith(o + "/api/") && A && A.data
          ? { url: vol, headers: { Authorization: "Bearer " + A.data.access_token } } : { url: vol };
      },
    });
    this._kaart = m;
    this._stijlKnop(doos);
    if (this._inPopup) m.addControl(new ml.NavigationControl({ showCompass: false }), "top-left");
    m.on("load", () => {
      m.addSource("lijnen", { type: "geojson", data: g.lijnen });
      m.addSource("ndw", { type: "geojson", data: g.ndw });
      m.addSource("werk", { type: "geojson", data: g.werk });
      m.addSource("punten", { type: "geojson", data: g.punten });
      m.addLayer({ id: "rand", type: "line", source: "lijnen", layout: { "line-cap": "round", "line-join": "round" },
        paint: { "line-color": "#000", "line-opacity": 0.35, "line-width": ["+", ["get", "b"], 3] } });
      m.addLayer({ id: "lijn", type: "line", source: "lijnen", layout: { "line-cap": "round", "line-join": "round" },
        paint: { "line-color": ["get", "k"], "line-width": ["get", "b"] } });
      m.addLayer({ id: "ndw", type: "line", source: "ndw", paint: { "line-color": ["get", "k"], "line-width": 2, "line-dasharray": [1, 1.5], "line-offset": -6 } });
      m.addLayer({ id: "werk", type: "line", source: "werk", paint: { "line-color": ["get", "k"], "line-width": 4, "line-dasharray": [1.6, 1], "line-offset": 7 }, layout: { "line-cap": "butt", "line-join": "round" } });
      m.addLayer({ id: "punt", type: "circle", source: "punten", paint: {
        "circle-radius": ["match", ["get", "soort"], "flitser", 4, 7],
        "circle-color": ["match", ["get", "soort"], "start", "#7fb38f", "doel", "#c96b6b", "#d8b45a"],
        "circle-stroke-color": "#fff", "circle-stroke-width": 2 } });
      this._routeId = routeId(g.ll);
      this._pas(m, g.ll);
      this._meldMarkers(m, g);
      // Bronvermelding ingeklapt (het ⓘ-knopje blijft); anders bedekt hij op een kleine kaart de route.
      doos.querySelectorAll(".maplibregl-compact-show").forEach((e) => e.classList.remove("maplibregl-compact-show"));
    });
    if (this._kijker) this._kijker.disconnect();
    this._kijker = new ResizeObserver(() => m.resize());
    this._kijker.observe(doos);
  }

  _jij() {
    const st = this._hass && this._hass.states[this._entity];
    const p = st && st.attributes.persoon && this._hass.states[st.attributes.persoon];
    const foto = p && p.attributes.entity_picture;
    if (!foto) return null;
    const la = p.attributes.latitude, lo = p.attributes.longitude;
    return { foto, ll: typeof la === "number" && typeof lo === "number" ? [lo, la] : null };
  }

  _meldMarkers(m, g) {
    // Icoontjes langs de route zoals in de oorspronkelijke popup: begin en einde van werkzaamheden
    // (met de lengte), ongevallen en andere meldingen, en flitsers. Tik erop voor een infovenster.
    (this._markers || []).forEach((x) => x.remove());
    this._markers = [];
    const ml = window.maplibregl, doos = this.shadowRoot.querySelector(".kaart");
    if (!ml || !doos) return;
    const ll = g.ll;
    const meter = (van, tot) => {
      let t = 0;
      for (let q = Math.max(1, van + 1); q <= Math.min(ll.length - 1, tot); q++) {
        const [x0, y0] = ll[q - 1], [x1, y1] = ll[q];
        t += Math.hypot((x1 - x0) * Math.cos((y0 * Math.PI) / 180) * 111320, (y1 - y0) * 110540);
      }
      return t;
    };
    const lengte = (L) => (L >= 1000 ? nl(L / 1000, 1) + " km" : Math.round(L / 10) * 10 + " m");
    const bron = (b) => (b === "NDW" ? "NDW (Rijkswaterstaat)" : b === "Melvin" ? "Melvin (NDW)" : b);
    const items = [];
    for (const x of (g.meld || []).slice(0, 25)) {
      const kl = KLEUR[Math.min(4, Math.max(1, x.niveau || 1))];
      const kop = `${esc(x.weg || "Onderweg")}${x.nu && !x.eind ? " · nu, kan bij vertrek anders zijn" : ""}${x.bron ? " · bron: " + esc(bron(x.bron)) : ""}`;
      const rest = `${esc(x.tekst)}${x.vertraging ? ` · +${x.vertraging} min` : ""} · ${wanneer(x)}`;
      const L = x.tot > x.van ? meter(x.van, x.tot) : 0;
      const plek = (k) => ll[Math.min(ll.length - 1, Math.max(0, k))] || x.ll;
      if (L >= 150) {
        const wat = x.werk ? "werkzaamheden" : "melding";
        items.push({ c: plek(x.van), kl, ic: x.werk ? "mdi:cone" : x.icoon || "mdi:alert", kop, tekst: `<b>Begin ${wat}</b> · ${lengte(L)}<br>${rest}` });
        items.push({ c: plek(x.tot), kl, ic: x.werk ? "mdi:cone-off" : "mdi:flag-checkered", kop, tekst: `<b>Einde ${wat}</b> · ${lengte(L)}<br>${rest}` });
      } else {
        items.push({ c: x.tot >= x.van && x.van != null ? plek(x.van) : x.ll, kl, ic: x.werk ? "mdi:cone" : x.icoon || "mdi:alert", kop,
          tekst: `<b>${esc(x.tekst)}</b>${x.vertraging ? ` · +${x.vertraging} min` : ""}<br>${wanneer(x)}` });
      }
    }
    for (const h of g.haltes || []) items.push(h);
    for (const f of (g.flits || []).slice(0, 40)) {
      const mx = f.max ? ` · ${esc(f.max)} km/u` : "";
      const traject = f.soort === "traject";
      items.push({ c: [f.lon, f.lat], kl: "#9b8cff", ic: traject ? "mdi:timer-outline" : "mdi:camera", klein: true,
        kop: "Onderweg · bron: OpenStreetMap",
        tekst: `<b>${traject ? "Trajectcontrole" : "Vaste flitser"}</b>${mx}<div style="font-size:12px;color:#9aa1a9;margin-top:3px">Mobiele controles staan hier niet in.</div>` });
    }
    // Laadpalen: klein en rustig; de beste plekken groot en groen als je moet laden.
    // De gewone komen vooraan in de lijst, zodat meldingen en flitsers erboven liggen.
    for (const p of g.palen || []) {
      const vrij = !p.totaal ? "" : p.vrij == null ? `${p.totaal} ${p.totaal === 1 ? "plek" : "plekken"}` : `nu <b>${p.vrij} van ${p.totaal}</b> vrij`;
      items[p.tip ? "push" : "unshift"]({ c: [p.lon, p.lat], kl: p.tip ? "#3ecf6e" : "#6f8f7c", ic: "mdi:ev-station", mini: !p.tip, tip: p.tip,
        nr: p.stop, kop: `${p.stop ? `Laadstop ${p.stop}` : p.tip ? "Goede laadplek" : p.kw >= 50 ? "Snellader" : "Laadpaal"} · bron: ${esc(p.bron)}`,
        tekst: `<b>${esc(p.naam)}</b> · ${p.kw} kW${vrij ? " · " + vrij : ""}<br>${p.bij_doel ? `${p.lopen} m van je afspraak` : `na ${Math.round(p.km)} km`}${p.adres ? " · " + esc(p.adres) : ""}` });
    }
    let info = doos.querySelector(".melding");
    if (!info) {
      info = document.createElement("div");
      info.className = "melding";
      doos.appendChild(info);
      m.on("click", () => { info.style.display = "none"; });
    }
    info.style.display = "none";
    for (const x of items) {
      const el = document.createElement("div"), gr = x.mini ? 18 : x.klein ? 24 : 30;
      el.style.cssText = `width:${gr}px;height:${gr}px;border-radius:50%;background:#1b1e22;border:${x.mini ? 1 : 2}px solid ${x.kl};box-shadow:${x.tip ? `0 0 0 3px ${x.kl}55, 0 0 10px ${x.kl}` : "0 0 6px rgba(0,0,0,.6)"};${x.tip ? "z-index:2;" : ""}display:flex;align-items:center;justify-content:center;cursor:pointer`;
      if (x.nr) { el.style.background = x.kl; el.style.zIndex = 3; }
      el.innerHTML = x.nr ? `<b style="font:700 15px/1 sans-serif;color:#10240f">${x.nr}</b>` : `<ha-icon icon="${x.ic}" style="--mdc-icon-size:${x.mini ? 11 : x.klein ? 13 : 17}px;color:${x.kl};display:flex"></ha-icon>`;
      const toon = (ev) => {
        ev.stopPropagation();
        info.innerHTML = `<div class="kop">${x.kop}</div>${x.tekst}`;
        clearTimeout(info._t);
        info.style.display = "block";
        info._t = setTimeout(() => { info.style.display = "none"; }, 8000);
      };
      el.addEventListener("click", toon);
      this._markers.push(new ml.Marker({ element: el }).setLngLat(x.c).addTo(m));
    }
    // Legenda linksonder: alleen wat er op deze kaart te zien is.
    let lg = doos.querySelector(".legenda");
    if (!lg) { lg = document.createElement("div"); lg.className = "legenda"; doos.appendChild(lg); }
    const delen = [];
    if ((g.werk.features || []).length) delen.push(`<span><i style="width:14px;height:4px;background:repeating-linear-gradient(90deg,${KLEUR[1]} 0 5px,transparent 5px 8px)"></i>werk</span>`);
    (g.ov || []).forEach((soort) => delen.push(`<span><i style="width:12px;height:5px;border-radius:2px;background:${deel(soort).k}"></i>${esc(soort)}</span>`));
    if (g.druk) [[1, "iets drukker"], [2, "druk"], [3, "erg druk"]].forEach(([n, t]) => delen.push(`<span><i style="width:12px;height:5px;border-radius:2px;background:${KLEUR[n]}"></i>${t}</span>`));
    if ((g.flits || []).length) delen.push(`<span><i style="width:10px;height:10px;border-radius:50%;border:2px solid #9b8cff;box-sizing:border-box"></i>flitser</span>`);
    const tips = (g.palen || []).filter((p) => p.tip).length;
    if (tips) delen.push(`<span><i style="width:10px;height:10px;border-radius:50%;background:#3ecf6e"></i>${(g.palen || []).some((p) => p.stop) ? "laadstop" : "goede laadplek"}</span>`);
    if ((g.palen || []).length > tips) delen.push(`<span><i style="width:10px;height:10px;border-radius:50%;border:2px solid #6f8f7c;box-sizing:border-box"></i>laadpaal</span>`);
    lg.innerHTML = delen.join("");
    lg.style.display = delen.length ? "flex" : "none";
    const jij = this._jij();
    if (jij) {
      const el = document.createElement("div");
      el.title = "Jij";
      el.style.cssText = `width:44px;height:44px;border-radius:10px;border:2px solid #fff;box-shadow:0 0 8px rgba(0,0,0,.7);background:#2a2f36 center/cover no-repeat url('${jij.foto.replace(/'/g, "%27")}')`;
      this._markers.push(new ml.Marker({ element: el }).setLngLat(jij.ll || ll[0]).addTo(m));
    }
  }

  _pas(m, ll, vloeiend = false) {
    if (!ll || !ll.length) return;
    let [w, s, e, n] = [180, 90, -180, -90];
    for (const [lo, la] of ll) { w = Math.min(w, lo); e = Math.max(e, lo); s = Math.min(s, la); n = Math.max(n, la); }
    const zacht = vloeiend && !(window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches);
    // Bovenin meer ruimte: daar staan de knoppen (heen/terug, kaartstijl).
    m.fitBounds([[w, s], [e, n]], { padding: { top: 64, bottom: 40, left: 40, right: 40 }, duration: zacht ? 600 : 0, maxZoom: 15 });
  }

  _svg(doos, g) {
    // Noodweergave zonder kaart: alleen de lijn, in de juiste verhoudingen.
    const ll = g.ll;
    let [w, s, e, n] = [180, 90, -180, -90];
    for (const [lo, la] of ll) { w = Math.min(w, lo); e = Math.max(e, lo); s = Math.min(s, la); n = Math.max(n, la); }
    const kx = Math.cos(((s + n) / 2) * Math.PI / 180), bx = Math.max((e - w) * kx, 1e-4), by = Math.max(n - s, 1e-4);
    const sc = 90 / Math.max(bx, by), xy = ([lo, la]) => [5 + (lo - w) * kx * sc + (90 - bx * sc) / 2, 5 + (n - la) * sc + (90 - by * sc) / 2];
    const pad = (c) => c.map(xy).map((p) => p.map((x) => x.toFixed(2)).join(",")).join(" ");
    const lijnen = g.lijnen.features.map((f) => `<polyline points="${pad(f.geometry.coordinates)}" fill="none" stroke="${f.properties.k}" stroke-width="${f.properties.b / 3}" stroke-linecap="round" stroke-linejoin="round"/>`).join("");
    const pts = g.punten.features.map((f) => { const [x, y] = xy(f.geometry.coordinates); const k = f.properties.soort === "start" ? "#7fb38f" : f.properties.soort === "doel" ? "#c96b6b" : "#d8b45a";
      return `<circle cx="${x}" cy="${y}" r="${f.properties.soort === "flitser" ? 0.9 : 1.6}" fill="${k}" stroke="#fff" stroke-width=".4"/>`; }).join("");
    doos.innerHTML = `<svg viewBox="0 0 100 100" preserveAspectRatio="xMidYMid meet" style="width:100%;height:100%">${lijnen}${pts}</svg>`;
  }
}

// Visuele editor: een ha-form waarin de standaardwaarden zichtbaar zijn (aan/340 px), zodat je
// ziet wat de kaart nu doet. Alleen wat afwijkt van de standaard komt in de YAML.
const EDITOR_TEKST = {
  nl: {
    entity: ["Sensor", "De sensor 'Volgende afspraak' van Reistijd naar afspraken."],
    show_list: ["Lijst met afspraken", "Knoppen bovenaan om tussen afspraken te wisselen."],
    max_items: ["Hoogstens zoveel afspraken", "Aantal regels in de lijst (of knoppen boven de kaart), de eerstvolgende eerst. 0 = alles."],
    travel_mode: ["Vervoer", "Volgens de afspraak: fiets of OV als er zo'n woord (zoals 'fiets', 🚲, 'trein' of 🚆) in de afspraak staat. Met de knop in de kaart wissel je altijd tussen auto, fiets en OV."],
    display: ["Weergave", "Kaart met informatie, of alleen een lijst waarbij een tik op een afspraak de kaart in een popup opent."],
    map_size: ["Hoogte van de kaart", "Vast aantal pixels, een verhouding (schaalt mee met de breedte) of een deel van de schermhoogte."],
    map_height: ["Hoogte", "In pixels."],
    map_aspect_ratio: ["Verhouding", "Breedte:hoogte, bijvoorbeeld 16:9 of 4:3."],
    map_screen_height: ["Deel van het scherm", "Percentage van de schermhoogte."],
    map_theme_button: ["Keuze licht/donker op de kaart", "Automatisch, licht of donker rechtsboven op de kaart. Je browser onthoudt de keuze; licht of donker gaat voor de kaartstijl hierboven, automatisch volgt die weer."],
    map_theme: ["Kaartstijl", "Licht of donker, of automatisch zoals Home Assistant. Handig als je kaart via card-mod een andere achtergrond heeft dan je thema."],
    navigation: ["Knop Navigeer", "Opent de rit in een navigatie-app, met de laadstops als je moet laden (Waze kan dat niet). Kies een app, of laat de kaart het elke keer vragen. Met Waze openen fiets en OV een keuze."],
    hs_route: ["Afspraak uit popup volgen", "Voor een popup (browser_mod) die een afspraak kiest via window.__hsRoute. De kaart vult dan de popup."],
    mobile_display: ["Weergave op een telefoon", "Bijvoorbeeld op de computer de kaart en op je telefoon alleen de lijst."],
    mobile_map_height: ["Hoogte van de kaart op een telefoon", "In pixels; 0 = zelfde als hierboven."],
    mobile_popup: ["Popup op een telefoon", "Schermvullend of als groot venster met een rand eromheen."],
    mobile_popup_map_height: ["Kaart in de popup op een telefoon", "Percentage van de schermhoogte; de gegevens staan eronder."],
  },
  en: {
    entity: ["Sensor", "The 'Next appointment' sensor of Reistijd naar afspraken."],
    show_list: ["List of appointments", "Buttons at the top to switch between appointments."],
    max_items: ["At most this many appointments", "Number of rows in the list (or buttons above the map), the next ones first. 0 = all."],
    travel_mode: ["Travel mode", "Per appointment: bicycle or public transport when the appointment contains such a word (such as 'fiets', 🚲, 'trein' or 🚆). The button on the card always switches between car, bicycle and public transport."],
    display: ["Display", "Map with details, or just a list where tapping an appointment opens the map in a popup."],
    map_size: ["Map height", "Fixed pixels, an aspect ratio (scales with the width) or a share of the screen height."],
    map_height: ["Height", "In pixels."],
    map_aspect_ratio: ["Aspect ratio", "Width:height, for example 16:9 or 4:3."],
    map_screen_height: ["Share of screen", "Percentage of the screen height."],
    map_theme_button: ["Light/dark switch on the map", "Automatic, light or dark at the top right of the map. Your browser remembers the choice; light or dark wins over the map style above, automatic follows it again."],
    map_theme: ["Map style", "Light or dark, or automatic like Home Assistant. Useful when card-mod gives your card a different background than your theme."],
    navigation: ["Navigate button", "Opens the trip in a navigation app, including charging stops when you need to charge (Waze cannot do that). Pick an app, or let the card ask every time. With Waze, bicycle and transit show a choice."],
    hs_route: ["Follow appointment from popup", "For a popup (browser_mod) that picks an appointment via window.__hsRoute. The map then fills the popup."],
    mobile_display: ["Display on a phone", "For example the map on a computer and only the list on your phone."],
    mobile_map_height: ["Map height on a phone", "In pixels; 0 = same as above."],
    mobile_popup: ["Popup on a phone", "Full screen or as a large window with a margin."],
    mobile_popup_map_height: ["Map in the popup on a phone", "Percentage of the screen height; the details are below it."],
  },
};
const VERVOER_OPTIES = {
  nl: [["appointment", "Volgens de afspraak"], ["car", "Altijd auto"], ["bicycle", "Altijd fiets"], ["transit", "Altijd OV"]],
  en: [["appointment", "Per appointment"], ["car", "Always car"], ["bicycle", "Always bicycle"], ["transit", "Always public transport"]],
};
const WEERGAVE_OPTIES = {
  nl: [["map", "Kaart met informatie"], ["list", "Alleen een lijst (kaart in een popup)"]],
  en: [["map", "Map with details"], ["list", "List only (map in a popup)"]],
};
const FORMAAT_OPTIES = {
  nl: [["fixed", "Vaste hoogte"], ["ratio", "Verhouding"], ["screen", "Percentage van het scherm"]],
  en: [["fixed", "Fixed height"], ["ratio", "Aspect ratio"], ["screen", "Percentage of the screen"]],
};
const STIJL_OPTIES = {
  nl: [["auto", "Automatisch (zoals Home Assistant)"], ["light", "Licht"], ["dark", "Donker"]],
  en: [["auto", "Automatic (like Home Assistant)"], ["light", "Light"], ["dark", "Dark"]],
};
const NAVIGATIE_OPTIES = {
  nl: [["ask", "Elke keer kiezen"], ["google", "Google Maps"], ["apple", "Apple Kaarten"], ["waze", "Waze"], ["none", "Geen knop"]],
  en: [["ask", "Choose every time"], ["google", "Google Maps"], ["apple", "Apple Maps"], ["waze", "Waze"], ["none", "No button"]],
};
const MOBIEL_WEERGAVE = {
  nl: [["same", "Zelfde als hierboven"], ["map", "Kaart met informatie"], ["list", "Alleen een lijst (kaart in een popup)"]],
  en: [["same", "Same as above"], ["map", "Map with details"], ["list", "List only (map in a popup)"]],
};
const MOBIEL_POPUP = {
  nl: [["fullscreen", "Schermvullend"], ["dialog", "Groot venster met rand"]],
  en: [["fullscreen", "Full screen"], ["dialog", "Large window with margin"]],
};
const editorSchema = (formaat, taal, weergave) => [
  { name: "entity", selector: { entity: { domain: "sensor", integration: DOMEIN } } },
  { name: "travel_mode", selector: { select: { mode: "dropdown", options: VERVOER_OPTIES[taal].map(([value, label]) => ({ value, label })) } } },
  { name: "display", selector: { select: { mode: "dropdown", options: WEERGAVE_OPTIES[taal].map(([value, label]) => ({ value, label })) } } },
  ...(weergave === "list" ? [] : [{ name: "show_list", selector: { boolean: {} } }]),
  { name: "max_items", selector: { number: { min: 0, max: 50, step: 1, mode: "box" } } },
  { name: "map_size", selector: { select: { mode: "dropdown", options: FORMAAT_OPTIES[taal].map(([value, label]) => ({ value, label })) } } },
  formaat === "ratio"
    ? { name: "map_aspect_ratio", selector: { select: { custom_value: true, mode: "dropdown",
        options: ["16:9", "3:2", "4:3", "1:1", "21:9", "2:1"].map((v) => ({ value: v, label: v })) } } }
    : formaat === "screen"
      ? { name: "map_screen_height", selector: { number: { min: 10, max: 100, step: 5, mode: "slider", unit_of_measurement: "%" } } }
      : { name: "map_height", selector: { number: { min: 150, max: 1200, step: 10, mode: "box", unit_of_measurement: "px" } } },
  { name: "map_theme", selector: { select: { mode: "dropdown", options: STIJL_OPTIES[taal].map(([value, label]) => ({ value, label })) } } },
  { name: "map_theme_button", selector: { boolean: {} } },
  { name: "navigation", selector: { select: { mode: "dropdown", options: NAVIGATIE_OPTIES[taal].map(([value, label]) => ({ value, label })) } } },
  ...(weergave === "list" ? [] : [{ name: "hs_route", selector: { boolean: {} } }]),
  { type: "expandable", name: "", title: taal === "nl" ? "Telefoon" : "Phone", flatten: true, schema: [
    { name: "mobile_display", selector: { select: { mode: "dropdown", options: MOBIEL_WEERGAVE[taal].map(([value, label]) => ({ value, label })) } } },
    { name: "mobile_map_height", selector: { number: { min: 0, max: 1200, step: 10, mode: "box", unit_of_measurement: "px" } } },
    { name: "mobile_popup", selector: { select: { mode: "dropdown", options: MOBIEL_POPUP[taal].map(([value, label]) => ({ value, label })) } } },
    { name: "mobile_popup_map_height", selector: { number: { min: 20, max: 90, step: 5, mode: "slider", unit_of_measurement: "%" } } },
  ] },
];

class ReistijdAfsprakenCardEditor extends HTMLElement {
  setConfig(config) {
    this._config = config;
    this._teken();
  }

  set hass(hass) {
    this._hass = hass;
    this._teken();
  }

  _taal() {
    return ((this._hass && this._hass.locale && this._hass.locale.language) || "nl").startsWith("nl") ? "nl" : "en";
  }

  _teken() {
    if (!this._hass || !this._config) return;
    if (!this._form) {
      this._form = document.createElement("ha-form");
      const t = () => EDITOR_TEKST[this._taal()];
      this._form.computeLabel = (s) => (t()[s.name] || [s.name])[0];
      this._form.computeHelper = (s) => (t()[s.name] || [])[1];
      this._form.addEventListener("value-changed", (e) => {
        const nieuw = { ...normaliseer(this._config), ...e.detail.value };
        // Alleen de hoogte-optie van het gekozen formaat bewaren.
        const formaat = nieuw.map_size || STANDAARD.map_size;
        for (const [f, veld] of Object.entries(FORMAAT_VELD)) if (f !== formaat) delete nieuw[veld];
        if (nieuw.map_aspect_ratio !== undefined && !verhouding(nieuw.map_aspect_ratio)) delete nieuw.map_aspect_ratio;
        for (const [k, v] of Object.entries(STANDAARD)) if (nieuw[k] === v || nieuw[k] === undefined || nieuw[k] === "") delete nieuw[k];
        if (!(Number(nieuw.mobile_map_height) > 0)) delete nieuw.mobile_map_height;
        this._config = nieuw;
        this.dispatchEvent(new CustomEvent("config-changed", { detail: { config: nieuw }, bubbles: true, composed: true }));
      });
      this.appendChild(this._form);
    }
    this._form.hass = this._hass;
    const c = normaliseer(this._config);
    this._form.schema = editorSchema(c.map_size || STANDAARD.map_size, this._taal(), c.display || STANDAARD.display);
    this._form.data = { ...STANDAARD, ...c };
  }
}

if (!customElements.get("reistijd-afspraken-card-editor")) {
  customElements.define("reistijd-afspraken-card-editor", ReistijdAfsprakenCardEditor);
}

if (!customElements.get("reistijd-afspraken-card")) {
  customElements.define("reistijd-afspraken-card", ReistijdAfsprakenCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "reistijd-afspraken-card",
    name: "Reistijd naar afspraken",
    description: "Rijtijd, vertrek en route naar je afspraken (met verkeer, NDW en flitsers).",
    preview: false,
    documentationURL: "https://github.com/sanderabbink/ha-reistijd-afspraken",
  });
  popupLuisteraar();
  console.info(`%c REISTIJD-AFSPRAKEN-CARD %c ${VERSIE} `, "background:#5b8def;color:#fff", "background:#333;color:#fff");
}

// ---------- Popup vanuit een automatisering ----------
// Acties reistijd_afspraken.popup_openen en popup_sluiten. Eén luisteraar per pagina, los van de
// kaart: de integratie laadt dit script op elke pagina van Home Assistant, dus de popup gaat ook
// open op een pagina (of een scherm) zonder Reistijd-kaart, en blijft staan als je van pagina wisselt.
// De integratie stuurt het bericht alleen naar de browsers (browser_mod) die de actie noemt.
function popupLuisteraar() {
  if (window.__reistijdPopupLuisteraar) return;
  window.__reistijdPopupLuisteraar = true;
  let abo = null, wachtTot = 0, laatsteHass = null;
  const haHass = () => { const ha = document.querySelector("home-assistant"); return ha && ha.hass; };

  const opdracht = (m) => {
    if (m.actie === "sluiten") { sluitGedeeldePopup(); return; }
    const hass = haHass();
    if (!hass) return;
    // De sensor van de goede persoon; staat er een Reistijd-kaart op het scherm, dan diens instellingen.
    const entries = m.entry_id || [];
    const past = (e) => {
      const st = hass.states[e];
      return !!(st && st.attributes.afspraken && (!entries.length || entries.includes(st.attributes.entry_id)));
    };
    const kaart = [...geplaatst].find((k) => k._config && k._hass && past(k._entity));
    const gevonden = ReistijdAfsprakenCard.zoekSensor(hass);
    const entity = kaart ? kaart._entity
      : past(gevonden) ? gevonden : Object.keys(hass.states).find((e) => e.startsWith("sensor.") && past(e));
    if (!entity) return;

    const lijst = hass.states[entity].attributes.afspraken;
    let a;
    if (m.titel) {
      const t = String(m.titel).trim().toLowerCase();
      const start = m.start ? new Date(m.start).getTime() : null;
      a = lijst.find((x) => x.titel.trim().toLowerCase() === t && (start === null || new Date(x.start).getTime() === start));
    } else {
      a = lijst.find((x) => new Date(x.start) > Date.now()) || lijst.find((x) => x.terug && new Date(x.start) <= Date.now());
    }
    if (!a) return;
    // Staat de popup al open (opnieuw openen om hem in beeld te houden), ook als je hem zelf opende:
    // laten staan zoals hij is, met de afspraak die je er misschien zelf in gekozen hebt. Alleen een
    // andere titel wisselt.
    const open = popupOpen() && popupDrager._popup.kaart._keuze;
    const zelfde = open && (!m.titel || (open.titel === a.titel && open.start === a.start));
    if (!zelfde) toonPopup(kaart || null, { ...(kaart ? kaart._ruweConfig : {}), entity }, hass, a);
    laatsteHass = hass;
    clearTimeout(popupDrager._popup.sluiten);
    if (m.sluiten_na > 0) popupDrager._popup.sluiten = setTimeout(sluitGedeeldePopup, m.sluiten_na * 1000);
  };

  const tik = () => {
    const hass = haHass();
    if (!hass) return;
    // Gedeelde popup bijwerken als er geen kaart meer is die dat doet (andere pagina).
    if (popupOpen() && !popupBron && hass !== laatsteHass) popupDrager.hass = laatsteHass = hass;
    if (abo || Date.now() < wachtTot || !hass.connection || !hass.connection.subscribeMessage) return;
    const bericht = { type: "reistijd_afspraken/popup" };
    const browser = browserId();
    if (browser) bericht.browser_id = browser;
    // Lukt het niet (oudere integratie): over een minuut opnieuw.
    abo = hass.connection.subscribeMessage(opdracht, bericht).catch(() => { abo = null; wachtTot = Date.now() + 60000; });
  };
  setInterval(tik, 1000);
  tik();
}
