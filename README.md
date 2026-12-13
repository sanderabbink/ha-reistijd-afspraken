# Reistijd naar afspraken

Home Assistant-integratie die voor elke afspraak met een locatie in je agenda's uitrekent
**hoe lang je rijdt en wanneer je weg moet**, met het verwachte verkeer. Gemaakt voor
Nederland: adressen via PDOK, gemeten reistijden van NDW, flitsers uit OpenStreetMap.
Alleen TomTom heeft een (gratis) sleutel nodig.

*English summary at the bottom.*

![Kaart: route naar de volgende afspraak met drukte, werkzaamheden, flitsers en een aangetikte melding](https://raw.githubusercontent.com/sanderabbink/ha-reistijd-afspraken/main/docs/kaart-licht.jpg)

<sub>Voorbeeld met verzonnen afspraken en meldingen (Utrecht → Amersfoort); het venster bovenin verschijnt als je een icoontje aantikt.</sub>

## Wat het doet

- Leest de afspraken van de komende 31 dagen (max. 25) die een tijd en een locatie hebben.
- Zoekt het adres op bij de **PDOK Locatieserver** (open data, adressen worden 30 dagen onthouden).
- Vraagt de rijtijd bij **TomTom** zo dat je *marge* minuten (standaard 10) vóór de afspraak
  aankomt (`arriveAt`). In de 90 minuten voor aankomst rekent hij met het verkeer van nu.
- **Spitsmarge**: vertrek je op een werkdag in de spits (standaard 07:00–09:00 en 16:00–18:30),
  dan komt de verwachte vertraging × (spitsfactor − 1) erbij, max. 30 min.
- **Ritten leren**: vertrek je van huis rond de vertrektijd van een afspraak, dan meet de
  integratie hoe lang je er echt over doet. Uit je eigen spitsritten leert hij de spitsfactor
  (mediaan van de laatste 10, tussen 1 en 3; tot 3 ritten bekend zijn geldt 2).
- **NDW**: in de 90 minuten voor aankomst legt hij de gemeten reistijden van NDW naast de
  TomTom-tijd voor dezelfde stukken route. Meet NDW meer, dan komt het verschil erbij (max. 45 min).
  Het grootste van spitsmarge en NDW-extra telt.
- **Regenmarge** (optioneel, met een weer-entiteit met uurverwachting): bij ≥ 0,3 mm regen per uur
  rond de rit 15 % van de rustige rijtijd (3–15 min), bij sneeuw of hagel 30 % (5–25 min).
- **Zuinig**: afspraken verder dan 6 uur weg worden eens per uur opnieuw berekend, verder dan een
  week eens per dag. Lukt een berekening niet, dan blijft de vorige uitkomst staan.
- **Drukte per stuk route** (op de kaart): ook voor ritten later in de week. Uit de verwachte
  snelheid op A- en N-wegen (A-weg onder 70/45/25 km/u, N-weg onder 45/28/15 km/u), uit een
  vergelijking met dezelfde route 's nachts (1,25× / 1,6× / 2,2× zo lang) en uit de files van
  TomTom; het drukste telt. De nachtroute wordt een week onthouden (één extra TomTom-vraag per
  bestemming per week, alleen als je de kaart opent).
- **Wegwerkzaamheden en meldingen** (op de kaart): elk uur het actuele beeld en de
  Melvin-afsluitingen van NDW, plus de meldingen van TomTom rond de route als je de kaart opent.
  Alleen wat op je route ligt, in jouw rijrichting, en geldt tussen vertrek en aankomst.
- Startpunt: binnen 2 uur voor de afspraak je huidige plek, anders thuis. Adressen binnen 300 m van
  huis worden overgeslagen.

## Entiteiten

| Entiteit | Inhoud |
|---|---|
| `sensor.reistijd_volgende_afspraak` | Rijtijd (min) naar de volgende afspraak. Attribuut **`afspraken`** met precies dezelfde velden als de oude `sensor.reistijd_volgende_afspraak` (titel, start, locatie, minuten, minuten_tomtom, minuten_rustig, spits_extra, ndw_extra, ndw_km, regen_extra, km, route, straten, van, naar, adres, aankomst, vertrek, vanaf_huis, marge, bron, berekend, voorspeld) en `bijgewerkt`. |
| `sensor.reistijd_vertrek` | Tijdstip waarop je weg moet voor de volgende afspraak. |
| `sensor.reistijd_rit_ervaring` | Aantal gelogde ritten; attributen `ritten` en `spitsfactor` (zoals de oude `sensor.rit_ervaring`). |

Bij elke gelogde rit komt er een event `reistijd_afspraken_rit_gelogd`.
Dienst: `reistijd_afspraken.herberekenen` rekent alles meteen opnieuw uit.

## Kaart

De integratie levert zelf een dashboardkaart mee; je hoeft niets apart te installeren.

```yaml
type: custom:reistijd-afspraken-card
entity: sensor.reistijd_volgende_afspraak
# hs_route: true     # toon de afspraak uit window.__hsRoute (voor een browser_mod-popup)
# kaart_hoogte: 340
# lijst: true
```

De kaart toont vertrek, rijtijd (met spits-, NDW- en regenmarge), aankomst (live als je onderweg
bent), meldingen onderweg, de wegen, en de route op de kaart met de drukte in kleur,
wegwerkzaamheden, meldingen en flitsers.

<table><tr>
<td><img src="https://raw.githubusercontent.com/sanderabbink/ha-reistijd-afspraken/main/docs/kaart-donker.jpg" alt="Kaart in donker thema" width="560"></td>
<td><img src="https://raw.githubusercontent.com/sanderabbink/ha-reistijd-afspraken/main/docs/kaart-mobiel.png" alt="Kaart op een smal scherm" width="200"></td>
</tr><tr><td>Donker thema</td><td>Smal scherm (telefoon)</td></tr></table>

Zo lees je de kaart:

- **Blauwe lijn**: de route van TomTom; groene stip = vertrek, rode stip = bestemming.
- **Geel, oranje, rood**: iets drukker, druk, erg druk (verwachte drukte op het tijdstip van de rit,
  of een file volgens TomTom); donkerrood is een afsluiting.
- **Gestreepte lijn rechts naast de route**: wegwerkzaamheden of een afsluiting, in de kleur van de
  hinder, met een pylon aan het begin en een doorgestreepte pylon aan het einde.
- **Rondjes met een icoon**: meldingen zoals een ongeval; paars met een camera of stopwatch zijn
  vaste flitsers en trajectcontroles uit OpenStreetMap. **Tik erop** voor een venster met de weg,
  de bron, de lengte en hoe lang het geldt.
- **Dunne stippellijn links van de route**: stukken waar NDW meet (binnen 90 min voor vertrek);
  rood als NDW duidelijk meer meet dan TomTom verwacht.
- **Legenda** linksonder: alleen wat er op de kaart te zien is. In het infopaneel staan de meldingen
  onder *Onderweg*, en de wegknoppen (A12, N317) kleuren mee met de drukte.
- Met meer dan één afspraak staan ze bovenaan als knoppen; tik er een aan om die route te zien.
De routelijn komt van de integratie zelf (websocket); de kaart kent de TomTom-sleutel niet en
gebruikt geen externe routeplanner. Als achtergrond gebruikt hij de kaart van Home Assistant
zelf, en anders OpenFreeMap.

## Installeren

Je hebt nodig:

- een **gratis TomTom-sleutel**: maak een account op [developer.tomtom.com](https://developer.tomtom.com),
  open je *Dashboard* → *Keys* en maak een sleutel aan (of bewerk de standaardsleutel) met
  **Routing API** en **Traffic API** aangevinkt. Routing is voor de rijtijden, Traffic voor de
  meldingen en files op de kaart. Het gratis tegoed is ruim genoeg;
- een **agenda in Home Assistant** (Google, CalDAV, Outlook, …) met afspraken waarvan de locatie
  een adres of plaats is;
- een **persoon** met een locatie (de Companion-app), zodat de integratie weet waar je bent.

Zo installeer je het:

1. Marketplace → **Toevoegen via link** → `https://github.com/sanderabbink/ha-reistijd-afspraken`
   (of in HACS als *custom repository*, categorie *Integration*) en download.
2. Herstart Home Assistant.
3. Instellingen → Apparaten en diensten → **Integratie toevoegen** → *Reistijd naar afspraken*.
4. Plak je TomTom-sleutel. Die wordt meteen getest en daarna afgeschermd bewaard.
5. Kies **wie je bent** en **welke agenda's** je wilt gebruiken. Thuis en 10 minuten marge staan
   al goed. Meer hoeft niet; de rest staat in twee blokken die je kunt openklappen:
   - **Werk**: werkagenda's die overgeslagen worden als een schakelaar "geen werk" aan staat;
   - **Meer instellingen**: spitstijden, een weer-entiteit voor regenmarge, NDW, flitsers,
     titels die je wilt overslaan en hoe vaak er gerekend wordt.
6. Zet de kaart op een dashboard: *Kaart toevoegen* → zoek **Reistijd naar afspraken**, of plak:

   ```yaml
   type: custom:reistijd-afspraken-card
   entity: sensor.reistijd_volgende_afspraak
   ```

Alles is later aan te passen via *Configureren* bij de integratie; de sleutel via
*Opnieuw configureren*.

## Overstappen van een eigen opzet

Heb je dit eerder zelf gebouwd met scripts, een template-sensor en automations (zoals de
opzet waar deze integratie uit voortkomt)? De integratie raakt die niet aan. Zo stap je over:

1. Installeer de integratie en kies bij het instellen **Ritten overnemen van** →
   `sensor.rit_ervaring`, zodat de geleerde ritten meekomen.
2. Vergelijk een paar dagen de nieuwe sensor met `sensor.reistijd_volgende_afspraak`.
3. Schakel daarna uit: het script `reistijden_afspraken` (en wat het aanroept), de automations
   *NDW reistijden ophalen*, *NDW – wegwerkzaamheden en meldingen ophalen*,
   *Flitsers (OpenStreetMap) wekelijks ophalen* en *Ritten naar afspraken bijhouden*.
4. Zolang de oude `sensor.reistijd_volgende_afspraak` bestaat, heet de nieuwe
   `sensor.reistijd_volgende_afspraak_2`. Verwijder de oude template-sensor en hernoem de nieuwe
   naar `sensor.reistijd_volgende_afspraak`. Dan blijven automations en kaarten die die naam
   gebruiken gewoon werken, want de attributen zijn gelijk.
5. Gebruik in de routepopup de nieuwe kaart met `hs_route: true`; de TomTom-sleutel in
   `input_text.tomtom_api_key` is dan niet meer nodig in de browser.

## Privacy

- De TomTom-sleutel staat alleen in de config entry, verschijnt niet in de status, de
  diagnose of de logboeken.
- Naar TomTom gaan begin- en eindpunt van de ritten; naar PDOK alleen het adres uit je agenda.
  NDW en OpenStreetMap krijgen niets van jou: de integratie downloadt hun open data in zijn geheel.

## Goed om te weten

- Ritten worden herkend via de locatie van de persoon (zone-wissel "thuis" → weg en binnen 1 km
  van het adres).

---

## English

Custom integration that computes the driving time with expected traffic to every calendar
appointment that has a location, and when to leave. Built for the Netherlands (PDOK geocoding,
NDW measured travel times, OpenStreetMap speed cameras); only TomTom needs a (free) API key.
Adds rush-hour, NDW and rain margins, learns a rush-hour factor from your own trips, and ships a
Lovelace card (`custom:reistijd-afspraken-card`) with rush-hour colouring and roadworks along
the route. Install via the Marketplace or HACS as a custom repository (category *Integration*),
then add the integration in the UI: paste a free TomTom key from developer.tomtom.com
(with the Routing API and Traffic API enabled), pick a
person and your calendars, done. Everything else has sensible defaults in collapsible sections.

## Licentie

MIT
