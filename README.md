# Reistijd naar afspraken

![Reistijd naar afspraken: kaart met de route naar Parijs, de knop heen/terug en meldingen uit Nederland, België en Frankrijk, en dezelfde kaart op een telefoon](https://raw.githubusercontent.com/sanderabbink/ha-reistijd-afspraken/main/docs/hero.jpg)

**Hoe lang rijd je naar je volgende afspraak, en wanneer moet je weg?** Deze Home Assistant-integratie
rekent het uit voor elke afspraak met een adres in je agenda's, met het verwachte verkeer, en toont
de route op een kaart met drukte, wegwerkzaamheden en flitsers. Gemaakt in Nederland, en werkt ook
over de grens: met meldingen uit België, Duitsland en Frankrijk (zie [Buiten Nederland](#buiten-nederland)).

[![Toevoegen aan Home Assistant](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=sanderabbink&repository=ha-reistijd-afspraken&category=integration)
[![Integratie instellen](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=reistijd_afspraken)
[![Laatste versie](https://img.shields.io/github/v/release/sanderabbink/ha-reistijd-afspraken?label=versie)](https://github.com/sanderabbink/ha-reistijd-afspraken/releases)
[![Probeer de kaart](https://img.shields.io/badge/probeer-de%20kaart-03a9f4?logo=homeassistant&logoColor=white)](https://sanderabbink.github.io/ha-reistijd-afspraken/)

🧪 **Zelf proberen zonder te installeren?** Open de [playground](https://sanderabbink.github.io/ha-reistijd-afspraken/): de echte kaart met
voorbeeldgegevens, waarin je alle opties kunt uitproberen en de YAML kunt kopiëren.

*[English summary below.](#english)*

## Inhoud

- [Wat je krijgt](#wat-je-krijgt)
- [Installeren](#installeren)
- [De kaart](#de-kaart)
  - [Alleen een lijst, kaart in een popup](#alleen-een-lijst-kaart-in-een-popup)
  - [Met de fiets of het OV](#met-de-fiets-of-het-ov)
  - [Agenda-items zonder route](#agenda-items-zonder-route)
  - [Terugreis](#terugreis)
  - [Nu naar huis](#nu-naar-huis)
  - [Afspraken achter elkaar](#afspraken-achter-elkaar)
  - [Laden met een elektrische auto of fiets](#laden-met-een-elektrische-auto-of-fiets)
  - [Navigeren](#navigeren)
  - [Hoogte en opties](#hoogte-en-opties)
  - [Op een telefoon](#op-een-telefoon)
- [Entiteiten en acties](#entiteiten-en-acties)
- [Voorbeelden van automations](#voorbeelden-van-automations)
- [Hoe de rijtijd wordt berekend](#hoe-de-rijtijd-wordt-berekend)
  - [Met of zonder TomTom](#met-of-zonder-tomtom)
  - [Buiten Nederland](#buiten-nederland)
- [Privacy](#privacy)
- [Overstappen van een eigen opzet](#overstappen-van-een-eigen-opzet)

## Wat je krijgt

- 🚗 **Rijtijd en vertrektijd** voor elke afspraak met een adres, zo dat je 10 minuten (instelbaar) te vroeg bent.
- 🔔 **Tijd om te vertrekken**: een binary sensor en een event op het moment dat je weg moet, voor je eigen meldingen.
- 🚦 **Verkeer meegerekend**: verwacht verkeer van TomTom (optioneel), extra marge voor de spits, gemeten reistijden van NDW en regen.
- 🗺️ **Dashboardkaart** met de route, drukte per stuk weg, wegwerkzaamheden, ongevallen en flitsers,
  of een compacte lijst die de kaart in een grote popup opent.
- 🚲🚆 **Ook met de fiets of het OV**: zet "fiets"/🚲 of "trein"/🚆 in een afspraak, of wissel op de kaart
  tussen auto, fiets en OV. Fietsroutes over echte fietspaden (OpenStreetMap), OV met bus, tram en trein
  volgens de dienstregeling.
- 🏠 **Ook de terugreis**: na een afspraak met een eindtijd zie je wanneer je terug vertrekt en hoe
  laat je thuis bent. Op de kaart wissel je tussen heen en terug.
- 🏡 **Nu naar huis** (optioneel): de reistijd naar huis vanaf waar je bent, ook met een lege agenda, met
  een melding bij vertraging.
- 🧭 **Navigeren**: open de rit met één knop in Google Maps, Apple Kaarten of Waze, met je laadstops erbij.
- 🔁 **Afspraken achter elkaar**: per agenda in te stellen. Rijd je van de ene afspraak door naar de
  volgende, dan rekent de integratie vanaf de vorige afspraak en zie je meteen of het krap wordt.
- 📅 **Elk agenda-item met een adres** staat op de kaart; zonder route krijgt het een knop *Route berekenen*.
  Per agenda kies je of afspraken standaard met de auto, fiets of het OV gaan, en of hele-dagitems meetellen.
- 🌍 **Ook over de grens**: adressen in heel Europa, meldingen van de Duitse snelwegen, het
  Verkeerscentrum Vlaanderen, GIPOD (wegenwerken in heel Vlaanderen), Trafiroutes (Wallonië), Brussel Mobiliteit en Bison Futé, en op lange ritten een kwartier pauze per 2 uur (uit te zetten).
- 📈 **Leert van je eigen ritten** hoe druk het in de spits echt is.
- 🔑 **Geen sleutel nodig**: alles werkt met open data (PDOK, NDW, OpenStreetMap, Transitous). Met een
  gratis TomTom-sleutel komt er verwacht verkeer bij (zie [Met of zonder TomTom](#met-of-zonder-tomtom)).

## Installeren

### Wat je nodig hebt

| | |
|---|---|
| **TomTom-sleutel** (optioneel, gratis) | Voor rijtijden met verwacht verkeer. Log in of maak een account op [my.tomtom.com](https://my.tomtom.com) en maak een API-sleutel aan met **Routing API** en **Traffic API** aangevinkt. Routing is voor de rijtijden, Traffic voor meldingen en files op de kaart. Het gratis tegoed is ruim genoeg. Zonder sleutel werkt het ook; zie [Met of zonder TomTom](#met-of-zonder-tomtom). |
| **Agenda** in Home Assistant | Google, CalDAV, Outlook, … met afspraken waarvan de locatie een adres of plaats is. |
| **Persoon** met een locatie | Bijvoorbeeld via de Companion-app, zodat de integratie weet waar je bent. |

### In vier stappen

1. **Downloaden.** Ga in Home Assistant naar *Marketplace*, zoek **Reistijd naar afspraken** en
   klik op **Downloaden**. Of open de integratie meteen met de knop hieronder.

   [![Toevoegen aan Home Assistant](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=sanderabbink&repository=ha-reistijd-afspraken&category=integration)

   Nog niet te vinden? Kies *Toevoegen via link*, plak
   `https://github.com/sanderabbink/ha-reistijd-afspraken` en kies de categorie *Integratie*.

2. **Herstart** Home Assistant.

3. **Instellen.** Klik op de knop hieronder, of ga naar *Instellingen* → *Apparaten en diensten* →
   *Integratie toevoegen* → *Reistijd naar afspraken*.

   [![Integratie instellen](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=reistijd_afspraken)

   - Plak je TomTom-sleutel, of laat het veld leeg om zonder TomTom te rekenen. Een sleutel wordt
     meteen getest en afgeschermd bewaard; toevoegen of weghalen kan later via *Opnieuw configureren*.
   - Kies **wie je bent** en **welke agenda's**. Thuis en 10 minuten marge staan al goed.
   - Meer hoeft niet. Wil je iets aanpassen, klap dan **Werk** (werkagenda's overslaan op vrije
     dagen) of **Meer instellingen** (spits, weer, NDW, flitsers, soort fiets, …) open.

4. **Kaart toevoegen.** Bewerk een dashboard → *Kaart toevoegen* → zoek **Reistijd naar afspraken**.
   De kaart heeft een eigen editor; YAML is niet nodig.

Alles is later aan te passen via *Configureren* bij de integratie, de sleutel via *Opnieuw configureren*.

## De kaart

<table><tr>
<td><img src="https://raw.githubusercontent.com/sanderabbink/ha-reistijd-afspraken/main/docs/kaart-licht.jpg" alt="Kaart in licht thema met een aangetikte melding" width="560"></td>
<td><img src="https://raw.githubusercontent.com/sanderabbink/ha-reistijd-afspraken/main/docs/kaart-mobiel.png" alt="Kaart op een smal scherm" width="200"></td>
</tr><tr><td>Licht thema, met een aangetikte melding</td><td>Smal scherm (telefoon)</td></tr></table>

Rechts (of op een telefoon eronder) staan vertrek, rijtijd, verkeer, meldingen onderweg, aankomst
(live als je onderweg bent), flitsers en de wegen (met de fiets ook wind en regen, met het OV alle
delen van de reis). Boven *Vertrek* staat de knop **Auto / Fiets / OV**, bovenaan de kaart
**Heen / Terug** (zie [Terugreis](#terugreis)). Met meer dan één afspraak staan ze bovenaan als
knoppen. Kies je een andere afspraak, heen of terug of ander vervoer, dan blijft de kaart staan: de
route wordt vervangen en de kaart schuift vloeiend naar de hele nieuwe route. Bij meldingen onderweg staat de ergste bovenaan, met de
weg, de vertraging en hoe lang hij nog geldt; met *en nog …* zie je ze allemaal.

| Op de kaart | Betekenis |
|---|---|
| Blauwe lijn (groen met de fiets) | De route; met het OV per deel een kleur (grijs lopen, paars bus, blauw trein); rode stip = bestemming. Op het startpunt je foto uit de persoon in Home Assistant, of een groene stip als je geen foto hebt. |
| Geel · oranje · rood | Iets drukker · druk · erg druk op het tijdstip van de rit: volgens de verwachting en files van TomTom, en vlak voor vertrek ook waar NDW nu langzamer meet. Donkerrood is een afsluiting. |
| Gestreepte lijn rechts | Wegwerkzaamheden, met een pylon aan het begin en een doorgestreepte pylon aan het einde. |
| Rondje met icoon | Een melding, zoals een ongeval. |
| Rondje met brug | Een brug die tijdens je rit open gaat (NDW), voor auto en fiets. |
| Rondje met ⇄ (OV) | Overstap: tik voor aankomst, vertrek en overstaptijd. Ook de halte waar je in- en uitstapt staat erop. |
| Paars rondje | Vaste flitser (camera) of trajectcontrole (stopwatch), uit OpenStreetMap. |
| Dunne stippellijn links | Stukken waar NDW meet (vlak voor vertrek): groen als het daar loopt zoals TomTom verwacht, geel/oranje/rood als het langzamer gaat. |

**Tik op een icoontje** voor de weg, de bron, de lengte en hoe lang het geldt. De legenda linksonder
toont alleen wat er op de kaart staat.

### Alleen een lijst, kaart in een popup

Met `display: list` toont de kaart alleen je afspraken: rijtijd, wanneer je weg moet en een
kleur voor de drukte. Tik op een afspraak en de kaart opent in een grote popup, net als
`large: true` bij browser_mod. Links de kaart met zoomknoppen en jouw foto als startpunt, rechts
de datum, vertrek, rijden, verkeer, meldingen onderweg, aankomst en de wegen. Op een telefoon
vult de popup het hele scherm en staan kaart en gegevens onder elkaar.

De popup kan ook vanzelf opengaan vanuit een automatisering, bijvoorbeeld een kwartier voor je weg
moet op de tablet in de keuken: zie de actie **`reistijd_afspraken.popup_openen`** onder
[Voorbeelden van automations](#voorbeelden-van-automations).

<img src="https://raw.githubusercontent.com/sanderabbink/ha-reistijd-afspraken/main/docs/lijst.png" alt="Lijstweergave met afspraken met auto, fiets en OV, en agenda-items zonder route" width="460">

<table><tr>
<td><img src="https://raw.githubusercontent.com/sanderabbink/ha-reistijd-afspraken/main/docs/popup-licht.jpg" alt="Grote popup met kaart en informatie" width="560"></td>
<td><img src="https://raw.githubusercontent.com/sanderabbink/ha-reistijd-afspraken/main/docs/popup-mobiel.png" alt="Popup schermvullend op een telefoon" width="200"></td>
</tr><tr><td>Popup op een groot scherm</td><td>Popup op een telefoon</td></tr></table>

### Met de fiets of het OV

Staat **"fiets"** of **🚲** in de titel of omschrijving van een afspraak, dan rekent de integratie
die afspraak met de fiets; met **"ov"**, **"trein"**, **🚆** of **🚌** met het openbaar vervoer. De
woorden stel je in bij *Configureren → Meer instellingen* (hele woorden: "fiets" telt,
"fietsenmaker" niet; "ov" telt, "overleg" niet).

Gaan de afspraken uit een agenda meestal met de fiets of het OV (de sportclub, school), kies die
agenda dan bij **Agenda's standaard met de fiets** of **met het OV**. Een woord in de titel gaat
voor: een OV-woord kiest het OV, een fietswoord de fiets, en **"auto"** of **🚗** weer de auto.

- **Fiets**: de route komt van [Valhalla](https://valhalla.github.io/valhalla/) op de kaart van
  OpenStreetMap, dus over echte fietspaden, zonder verkeer of spits. Kies bij *Soort fiets* een gewone
  fiets (~16 km/u), e-bike (~23 km/u) of racefiets (~25 km/u). Valhalla rekent fietsroutes tot
  150 km; is de rit langer, dan komt de route van [OSRM](https://routing.openstreetmap.de) (ook
  OpenStreetMap, zonder sleutel), met de tijd uit de afstand en je soort fiets. Lukt het daar ook
  niet (en heb je een TomTom-sleutel), dan rekent TomTom de fietsroute. Lukt Fiets of OV op de kaart
  niet, dan staat de reden erbij en toont de kaart de route van de afspraak zelf. Op de kaart staat voor de fiets ook:
  - **Wind**: windkracht en -richting rond je rit (uit de weer-entiteit bij *Meer instellingen*), met
    een pijl die laat zien waar hij heen waait. De wind van halverwege je rit telt; per stuk route
    kijkt de integratie hoeveel daarvan je tegen hebt;
    tegenwind maakt de rit langer en je vertrektijd eerder (windkracht 4 recht tegen: op een gewone
    fiets ongeveer 45 % langer, op een e-bike ongeveer 10 %). Wind mee noemt hij wel, maar rekent hij
    niet af: dat is speling.
  - **Regen**: binnen 2 uur voor vertrek per 5 minuten van [Buienradar](https://www.buienradar.nl),
    met een tip als het iets later de hele rit droog is; verder vooruit de neerslag uit de
    uurverwachting van je weer-entiteit.
  - **Bruggen**: brugopeningen van NDW (gepland, ongeveer een dag vooruit, en wat nu open staat) die
    tijdens je rit op je route liggen; NDW moet aan staan bij *Meer instellingen* (standaard aan).
    Wegwerkzaamheden, files en flitsers laat hij voor de fiets weg.

  <img src="https://raw.githubusercontent.com/sanderabbink/ha-reistijd-afspraken/main/docs/fiets.jpg" alt="Kaart met een fietsrit: wind, regen en een brug die open gaat" width="620">

- **OV**: de reis komt van [Transitous](https://transitous.org), een open reisplanner met de
  dienstregeling van heel Nederland. De integratie kiest de **kortste reis** die je nog *marge*
  minuten voor de afspraak aflevert. Lopen telt mee aan het begin en eind: tot 30 minuten naar en van
  de halte, en als helemaal lopen sneller is, wordt het lopen. Tussendoor alleen korte stukjes om
  over te stappen (hoogstens 5 minuten). Zijn twee reizen bijna even kort (binnen 2 minuten),
  dan gaat die met de minste overstappen voor, en daarna die het laatst vertrekt. Vertrek en
  aankomst zijn die van de reis zelf, dus je bent er soms iets eerder dan *marge*. In de kaart
  staan alle delen: lopen, IC15 naar Enschede, bus 7 naar Schothorst, met tijden en overstappen.
  Op de kaart zelf staan de halte waar je instapt, elke **overstap** (⇄) en de halte waar je
  uitstapt; tik erop voor de lijn, de tijden en hoeveel overstaptijd je hebt.
  Vertragingen van vandaag zitten er alleen in als Transitous ze heeft.

<img src="https://raw.githubusercontent.com/sanderabbink/ha-reistijd-afspraken/main/docs/ov.jpg" alt="Kaart met een OV-reis: lopen, bus en trein in eigen kleuren, met de delen en tijden" width="620">

Op de kaart wissel je met de knop **Auto / Fiets / OV** altijd tussen de drie; de afspraak zelf
verandert daar niet door. Met `travel_mode` kies je per kaart wat hij standaard toont:

| `travel_mode` | Toont |
|---|---|
| `appointment` (standaard) | Wat bij de afspraak hoort: fiets of OV bij zo'n woord, anders auto |
| `car` | Altijd de auto |
| `bicycle` | Altijd de fiets |
| `transit` | Altijd het OV |

Fiets en OV hangen niet van het verkeer af: ze worden hoogstens elk half uur opnieuw opgevraagd (je
startplek, de wind en de regen kunnen veranderen). Een fietsroute via de knop onthoudt de
integratie een week; wind en regen rekent hij dan wel steeds opnieuw.

### Terugreis

Heeft een afspraak in de agenda een eindtijd, dan rekent de integratie ook de reis terug naar huis:
vertrek een paar minuten na het einde, en hoe laat je thuis bent. Onder de vertrektijd staat dan
*Terug: vertrek 11:30 · thuis 12:05 · 35 min*; tik erop, of op **Terug** bovenaan de kaart, voor de
route naar huis met drukte, meldingen en flitsers.

- Ver vooruit met het verwachte verkeer van TomTom (zonder sleutel: de spitsschatting), eens per uur.
- Vanaf anderhalf uur voor het terugrijden elke ronde met het verkeer van nu, en het laatste uur
  ook met de metingen van NDW en het Verkeerscentrum.
- Is de afspraak begonnen, dan blijft hij op de kaart staan tot je thuis bent, en toont de kaart
  meteen de terugreis.
- Met de fiets tellen wind en regen mee; met het OV de eerste reis na het einde van de afspraak.
- De vervoerwissel (auto, fiets, OV) geldt heen en terug: kies je de fiets en wissel je naar
  **Terug**, dan rekent de integratie de terugreis ook met de fiets.
- Vanzelf voor de eerstvolgende afspraak en een afspraak die bezig is. Bij elke andere afspraak met een
  eindtijd staat *Afspraak tot 16:00 · terugreis berekenen*: tik erop (of op **Terug**) en de
  integratie rekent hem dan uit. Zo kost het alleen TomTom-verzoeken als je ernaar kijkt.
  Afspraken zonder eindtijd en hele-dagafspraken krijgen geen terugreis.
- Niet nodig? Zet onder *Meer instellingen* **Terugreis** uit.

### Nu naar huis

Hoe laat ben je thuis als je nu vertrekt? Zet onder *Configureren → Nu naar huis* de berekening aan, en
de integratie houdt dat bij vanaf de plek waar je bent, ook als er niets in je agenda staat. Dit staat
standaard uit.

<img src="https://raw.githubusercontent.com/sanderabbink/ha-reistijd-afspraken/main/docs/naar-huis.jpg" alt="Kaart met de reis naar huis als je nu vertrekt: thuis om 17:26, 17 minuten vertraging door omrijden en verkeer" width="640">

- **Wanneer**: op de dagen en tijden die je kiest (standaard ma t/m vr, 08:00–18:00), zolang je niet
  thuis bent. Is je locatie onbekend, dan rekent hij niet.
- **Hoe vaak**: standaard elk kwartier. Elke keer is één TomTom-verzoek, dus ongeveer 40 op een werkdag.
  Per vertrekplek komt er eens per week één bij voor je normale route; onderweg is dat er elke keer één.
- **Op de kaart**: een regel *Naar huis · 12 min vertraging · thuis om 17:26*, bovenaan de lijst en
  buiten `max_items` om. Tik erop voor de route met files en meldingen. Bij een lege agenda toont de
  kaart meteen deze route.
- **Vertraging** is hoeveel langer je erover doet dan via je snelste route op een lege weg. Een file die
  er elke dag staat telt dus ook mee.
- **Omrijden**: met een TomTom-sleutel krijg je steeds de snelste route met het verkeer van nu. Is
  omrijden sneller dan de file, dan zie je *omrijden via A27*, en telt de extra tijd mee als vertraging.
- **Melding**: komt de vertraging boven je grens (standaard 10 minuten), dan volgt een event. De
  blueprint [Vertraging naar huis](#kant-en-klaar-blueprints) maakt er een melding op je telefoon van.
  Je kunt ook een percentage invullen; staan ze er allebei, dan moeten ze allebei gehaald zijn.
- **Zonder TomTom-sleutel** is er alleen vertraging bekend waar NDW of het Verkeerscentrum meet. Anders
  zegt de kaart *verkeer onbekend* en komt er geen melding.
- Met de fiets of het OV zie je alleen de reistijd, zonder vertraging of melding.

### Afspraken achter elkaar

Heb je op een dag meer afspraken na elkaar (klanten, patiënten, lessen), kies dan onder *Meer
instellingen* bij **Afspraken achter elkaar** de agenda's waarvoor dat geldt. Voor een afspraak uit
zo'n agenda kijkt de integratie naar de afspraak die op dezelfde dag vlak daarvoor eindigt (uit elke
agenda, met een adres en een eindtijd):

- Ben je tussendoor minder dan een half uur thuis, dan rijd je door: de rit begint bij de vorige
  afspraak, en de kaart zegt *vanaf Klant A*. Ga je wel naar huis, dan rekent hij gewoon vanaf huis.
- Je kunt pas weg als de vorige afspraak afgelopen is. Is de rit daarvoor te krap, dan staat in het ritblok
  *2 min krap* (minder marge, aankomst in oranje) of *te laat* (in rood), en is de vertrektijd het
  einde van de vorige afspraak (*Vertrek, na Klant A*).
- De vorige afspraak krijgt geen terugreis maar *Daarna door naar Klant B*, en op de kaart wordt
  **Terug** dan **Door**. Tik op een van beide en de kaart springt naar Klant B, met de rit daarheen
  vanaf Klant A. De terugreis naar huis komt na de laatste afspraak van de reeks.
- `sensor.reistijd_vertrek` heeft de attributen `vanaf` en `krap` (hoeveel minuten marge je kwijt bent) voor je eigen automations.

### Agenda-items zonder route

Elk agenda-item met een adres staat in de kaart, ook als er (nog) geen route voor is:

| Reden | Wanneer |
|---|---|
| nieuw, route volgt zo | Net toegevoegd of verplaatst; de route volgt bij de volgende ronde (standaard binnen 10 minuten) |
| uitgesloten titel | De titel staat bij *Titels overslaan* (zoals *thuiswerken*) |
| dicht bij huis | Het adres ligt binnen 300 m van huis |
| adres niet gevonden | PDOK, Nominatim en (met sleutel) TomTom vinden het adres niet |
| geen route gevonden | De routeplanner (TomTom, Valhalla of Transitous) vond geen route |
| verder in de agenda | Na de eerste 25 afspraken |

Zo'n item heeft een gestippelde rand en een knop **Route berekenen**. Druk je erop, dan rekent de
integratie de route meteen uit en neemt hij de afspraak voortaan mee.

Staat een afspraak er helemaal niet in? Dan heeft hij geen begintijd (hele dag), staat het adres
niet in het veld *Locatie*, is de agenda niet gekozen bij de integratie, of ligt hij verder dan
31 dagen vooruit (instelbaar).

Hele-dag-afspraken (een beurs, een dagje uit) slaat de integratie standaard over. Vul onder
*Configureren → Meer instellingen* bij **Hele-dag-afspraken meenemen vanaf** een tijd in,
bijvoorbeeld 09:00: dan rekent ze alsof de afspraak dan begint. De kaart zegt dan *hele dag,
uitgegaan van 09:00*, en de afspraak heeft het attribuut `hele_dag`. Een afspraak van meer
dagen telt alleen op de eerste dag.

### Agenda-items zonder adres

<img src="https://raw.githubusercontent.com/sanderabbink/ha-reistijd-afspraken/main/docs/zonder-adres.jpg" alt="Lijst met afspraken, met daartussen een belafspraak en een verjaardag zonder adres" width="640">

Wil je je hele dag in de lijst zien, ook wat geen reis is (een belafspraak, een verjaardag)? Zet
onder *Configureren → Meer instellingen* **Agenda-items zonder adres tonen** aan. Agenda-items
zonder adres staan dan als gewone vermelding tussen je afspraken: de titel en wanneer (met de
eindtijd, of *hele dag*), zonder route of knop. Dat geldt voor de lijst en de rij boven de kaart.
Uitgesloten titels (*Titels overslaan*) blijven weg. Standaard staat dit uit. Staat dezelfde titel
op één dag meer keer in je agenda's (bijv. *Geen opkomst* bij twee groepen), dan is dat één regel
met alle tijden: *zaterdag 26 december 10:45–12:15 · 14:00–16:00*. Het attribuut `zonder_adres`
houdt de losse items.

### Laden met een elektrische auto of fiets

Optioneel: de kaart zegt of je heen en terug komt zonder te laden. Vul je niets in, dan zie je er
niets van. Onder *Configureren → Laden* kies je, voor de auto en de fiets apart:

- **Actieradius**: hoe ver je met een volle accu komt.
- **Sensor**: de actieradius van dit moment uit je auto of fiets, in km of mijl. Een sensor met het
  accupercentage kan ook; vul dan ook de actieradius in.

Je ziet de laadcheck bij elke rit met de auto of fiets. Vul je allebei in, dan telt de sensor voor
ritten van vandaag en de actieradius (volle accu) voor later, of als de sensor niets geeft. Kies je
alleen een sensor, dan rekent hij voor alle ritten met de stand van nu. Er blijft altijd 10 % over als reserve. Elke rit
wordt apart bekeken; alleen bij *Afspraken achter elkaar* tellen de kilometers op.

**Laadtijd** (auto): haal je de afspraak niet zonder te laden, dan vertrek je eerder. Haal je alleen
de terugreis niet, dan ben je later thuis. De kaart zegt erbij hoeveel, bijvoorbeeld *incl. ± 50 min
laden*. Zo wordt dat geschat:

- Je laadt bij wat je tekortkomt, met een verbruik van 20 kWh per 100 km.
- Vul bij **Laadvermogen auto** in hoeveel kW je auto maximaal aankan (standaard 100). Omdat het
  laden steeds langzamer gaat, telt gemiddeld 70 % daarvan. Aan een langzamere lader duurt het langer.
- Elke stop kost 5 minuten extra, en het totaal gaat naar boven af op 5 minuten.
- Een laadstop telt ook als pauze: die pauze komt er dan niet nog eens bij.
- Ben je al vertrokken, dan blijft de laadtijd staan. De *live* aankomst onderweg telt alleen het rijden.

Liever niet? Zet **Laadtijd meetellen** uit in hetzelfde blok.

<img src="https://raw.githubusercontent.com/sanderabbink/ha-reistijd-afspraken/main/docs/laadstops.jpg" alt="Kaart met de rit naar Parijs, met twee genummerde laadstops en de gekozen plekken bij Laden" width="640">

**Laadpalen op de kaart** (auto) zet je in hetzelfde blok aan; standaard staan ze uit. Je ziet dan
snelladers (vanaf 50 kW) langs de route en gewone laadpalen op loopafstand van je afspraak. Tik erop
voor de aanbieder, het vermogen en hoeveel er nu vrij zijn. Naast de kaart
staan de gekozen plekken bij *Laden*.

Moet je laden, dan kiest de kaart **laadstops op afstand**, genummerd langs de hele route:

- De eerste stop ligt binnen wat je met de accu van nu haalt, elke volgende binnen 70 % van je
  actieradius: je laadt onderweg tot 80 % en houdt 10 % over.
- Van de plekken in de tweede helft van dat stuk kiest hij de **snelste**, en bij gelijke snelheid
  een plek met minstens vier laadpunten en dan de verste. Een losse paal met één laadpunt komt
  achteraan. Vertrek je binnen twee uur, dan gaat een plek die vrij is voor.
- Ook bij je afspraak lichten de snelste laadpalen op, tot 600 meter lopen.
- Bij elke stop licht ook een alternatief op, minstens 5 km verderop of eerder.
- Haal je de afspraak wel maar de terugreis niet, dan zie je geen stops, maar goede plekken onderweg
  en bij je afspraak.
- Geen actieradius ingevuld? Dan komt er bij ritten boven de 200 km om de 200 km een stop.

| Land | Bron | Sleutel nodig |
|---|---|---|
| Nederland | NDW, met hoeveel er nu vrij zijn | nee |
| Duitsland | Bundesnetzagentur | nee |
| Vlaanderen | departement MOW | nee |
| Frankrijk | data.gouv.fr | nee |
| Brussel, Wallonië en andere landen | TomTom | ja, je eigen TomTom-sleutel |

- De laadpalen worden hooguit eens per tien minuten opgehaald, en alleen als je een kaart opent.
- Buiten Nederland is niet bekend hoeveel er vrij zijn.
- Of je pas, app of stekker er past, weet de kaart niet. Kijk dat na voor je vertrekt.

In de lijst staat een batterij-icoon als je moet laden: oranje voor de terugreis, rood als je de
afspraak zelf niet haalt. Voor automatiseringen heeft `sensor.reistijd_vertrek` de attributen `laden`
(`niet_nodig`, `terugreis` of `heenreis`), `bereik` en `bereik_over` (in km), en `laadtijd` (minuten,
al verwerkt in de vertrektijd).

### Navigeren

Met de knop **Navigeer** open je de rit in Google Maps, Apple Kaarten of Waze, vanaf de plek waar je
dan bent. Moet je laden, dan gaan de laadstops mee als tussenstop, behalve de stops die je al
voorbij bent. Daarvoor moeten de laadpalen op de kaart aanstaan.

- Google Maps neemt op een telefoon hooguit drie tussenstops mee, dus dan de eerste drie.
- Waze kan geen tussenstops meekrijgen en gaat direct naar je bestemming. Fiets en OV kan Waze niet.
- Apple Kaarten heeft minstens iOS 18.4 of macOS 15.4 nodig.

Gebruik je altijd dezelfde app, zet dan `navigation: google`, `apple` of `waze` (in de editor: **Knop
Navigeer**); de knop opent die dan meteen. Met `navigation: none` is er geen knop.

### Korte lijst

Met `max_items` toont de kaart hoogstens zoveel regels, de eerstvolgende eerst (in de editor:
**Hoogstens zoveel afspraken**). Handig voor een popup of je telefoon:

```yaml
type: custom:reistijd-afspraken-card
display: list
max_items: 2
```

Bij `display: map` geldt het voor de knoppen boven de kaart. `0` (standaard) toont alles. De sensor
en automatiseringen houden alle afspraken.

### Hoogte en opties

De hoogte van de kaart kan op drie manieren:

| `map_size` | Hoogte | Extra optie |
|---|---|---|
| `fixed` (standaard) | Vast aantal pixels | `map_height: 340` |
| `ratio` | Verhouding; schaalt mee met de breedte van de kaart | `map_aspect_ratio: "16:9"` |
| `screen` | Deel van de schermhoogte | `map_screen_height: 50` (procent) |

Alles is in de visuele editor in te stellen; die toont alleen het veld dat bij je keuze hoort.
In de [playground](https://sanderabbink.github.io/ha-reistijd-afspraken/) zie je meteen het effect.

**Lichte of donkere kaart.** De kaart volgt standaard de donkere modus van Home Assistant. Met
`map_theme: light` of `map_theme: dark` (in de editor: **Kaartstijl**) kies je hem zelf, handig als
je kaart via card-mod een andere achtergrond heeft dan je thema. Rechtsboven op de kaart kies je ook
zelf: **automatisch**, **licht** of **donker**. Je browser onthoudt die keuze. Licht of donker gaat
voor `map_theme`; automatisch volgt weer de instelling (of de donkere modus van Home Assistant).
Wil je die keuze niet op de kaart, zet dan `map_theme_button: false`.

**Groter op een muurscherm.** Met de CSS-variabele `--reistijd-schaal` (standaard 1) worden de
tekst, iconen en knoppen groter of kleiner; de kaart zelf blijft scherp. Zet hem in je thema
(`reistijd-schaal: 1.3`), of alleen voor deze kaart met card-mod:

```yaml
card_mod:
  style: ":host { --reistijd-schaal: 1.3; }"
```

Heb je al een eigen schaalvariabele, verwijs er dan naar, bijvoorbeeld
`reistijd-schaal: "var(--mijn-schaal)"` in je thema.

### Op een telefoon

Op een telefoon (tot 600 px breed) kan de kaart zich anders gedragen. In de visuele editor staan
deze opties onder **Telefoon**:

| Optie | Standaard | Wat het doet |
|---|---|---|
| `mobile_display` | `same` | `map` of `list`: bijvoorbeeld op de computer de kaart en op je telefoon alleen de lijst |
| `mobile_map_height` | – | Hoogte van de kaart op een telefoon in pixels (leeg = zelfde als op de computer) |
| `mobile_popup` | `fullscreen` | De popup schermvullend, of `dialog`: een groot venster met een rand eromheen |
| `mobile_popup_map_height` | `50` | Hoogte van de kaart in de popup, in % van het scherm; de gegevens staan eronder |

De popup houdt op een telefoon rekening met de statusbalk, de notch en de balk onderin, zodat het
kruisje om te sluiten altijd bereikbaar is.

<details>
<summary>Alle kaartopties (YAML)</summary>

```yaml
type: custom:reistijd-afspraken-card
entity: sensor.reistijd_volgende_afspraak  # optional: without it the card finds the sensor itself
travel_mode: appointment  # appointment = bicycle/transit with such a word in the appointment | car | bicycle | transit
display: map              # map = map with details; list = only a list, tap for the map in a large popup
show_list: true           # buttons at the top to switch between appointments (display: map)
max_items: 0              # at most this many rows in the list / buttons above the map; 0 = all
map_size: fixed           # fixed | ratio | screen
map_height: 340           # with fixed: height in pixels
map_aspect_ratio: "16:9"  # with ratio: width:height, scales with the width
map_screen_height: 50     # with screen: height in % of the screen height
map_theme: auto           # auto = follows the dark mode of Home Assistant | light | dark
map_theme_button: true    # auto/light/dark switch on the map (remembered per browser)
hs_route: false           # follow the appointment from window.__hsRoute (browser_mod popup; the map then fills the popup)
mobile_display: same      # on a phone: same | map | list
mobile_map_height: 260    # on a phone: map height in pixels (leave out = same as above)
mobile_popup: fullscreen  # on a phone: fullscreen | dialog (large window with a margin)
mobile_popup_map_height: 50  # on a phone: map height in the popup, % of the screen
```

In de popup vult de kaart op een groot scherm de hoogte van het venster; daar telt `map_size` niet.

De opties hebben Engelse namen. Oudere Nederlandse namen (`lijst`, `kaart_hoogte`, …) blijven werken.

De kaart haalt de route bij de integratie op; hij kent de TomTom-sleutel niet. Als achtergrond
gebruikt hij de kaart van Home Assistant zelf, en anders OpenFreeMap.
</details>

## Entiteiten en acties

| Entiteit | Inhoud |
|---|---|
| `sensor.reistijd_volgende_afspraak` | Rijtijd (min) naar de volgende afspraak. Attribuut `afspraken` met per afspraak o.a. titel, start, adres, minuten, km, route, vertrek, aankomst en vervoer; attribuut `zonder_route` met agenda-items met een adres maar zonder route (met de reden). |
| `sensor.reistijd_vertrek` | Tijdstip waarop je weg moet voor de volgende afspraak, met de attributen titel, start, adres, minuten, route en vervoer, voor de terugreis `terug_vertrek`, `thuis` en `terug_minuten`, bij afspraken achter elkaar `vanaf` en `krap`, en `veer` als je onderweg een veer neemt. |
| `binary_sensor.reistijd_tijd_om_te_vertrekken` | **Aan** van de vertrektijd tot het begin van de afspraak, met de attributen titel, start, vertrek, aankomst, locatie, adres, minuten, route en vervoer. Gaat ook aan als de vertrektijd door drukte opeens al voorbij is. |
| `sensor.reistijd_naar_huis` | Alleen met [Nu naar huis](#nu-naar-huis) aan: reistijd (min) naar huis als je nu vertrekt, met de attributen `vertraging` (min), `percentage`, `vertrek`, `thuis`, `km`, `route`, `vervoer`, `omweg` (min omrijden), `normale_route`, `veer` en `bijgewerkt`. *Onbekend* als je thuis bent of buiten je ingestelde tijden. |
| `sensor.reistijd_rit_ervaring` | Aantal gemeten ritten, met de geleerde `spitsfactor`. |

- De agenda wordt **elke minuut** gelezen (lokaal, zonder TomTom). Een nieuwe of verplaatste afspraak
  staat dan meteen in de kaart als *nieuw, route volgt zo*; een verwijderde verdwijnt meteen. De route
  zelf volgt bij de gewone ronde (standaard elke 10 minuten), of meteen met *Route berekenen*.
- Actie **`reistijd_afspraken.herberekenen`**: alles meteen opnieuw uitrekenen.
- Actie **`reistijd_afspraken.popup_openen`**: open de popup van de kaart met de volgende afspraak,
  op elk scherm waar Home Assistant openstaat, ook als er geen Reistijd-kaart op de pagina staat.
  Wissel je van pagina, dan blijft hij staan. Met `browser_id` (de Browser ID's uit
  [browser_mod](https://github.com/thomasloven/hass-browser_mod)) alleen op die schermen, met
  `entity_id` (bijv. `sensor.reistijd_vertrek`) de afspraken van die persoon, met `titel` (en
  eventueel `start`) een bepaalde afspraak in plaats van de volgende, en met `sluiten_na`
  (seconden) gaat hij vanzelf weer dicht. Staat er een Reistijd-kaart op de pagina, dan neemt de
  popup diens instellingen over. Er is altijd maar één popup: dezelfde als bij een tik in de lijst.
  Roep je de actie opnieuw aan terwijl de popup openstaat (ook als je hem zelf opende), dan blijft
  hij zoals hij is (handig om hem elke paar minuten in beeld te houden). Werkt ook voor
  gebruikers zonder beheerrechten.
- Actie **`reistijd_afspraken.popup_sluiten`**: sluit die popup weer, met dezelfde `browser_id` en
  `entity_id` om te kiezen welke schermen.
- Event **`reistijd_afspraken_vertrekken`** op de vertrektijd, eenmaal per afspraak (niet opnieuw na
  een herstart), met dezelfde velden als de binary sensor plus `persoon`.
- Event **`reistijd_afspraken_vertrek_verschoven`** als je vertrektijd in de laatste 2 uur voor vertrek
  minstens 5 minuten eerder of later wordt, bijvoorbeeld door een file of doordat je (minder) moet laden. Met dezelfde velden plus
  `vorig_vertrek`, `vorige_minuten`, `verschil` (minuten) en `richting` (`eerder` of `later`). Het
  aantal minuten stel je in onder *Meer instellingen* (0 = uit). Kleine verschuivingen tellen op.
  Verandert je startpunt (je bent al onderweg of ergens anders), dan komt er geen event.
- Event **`reistijd_afspraken_naar_huis`** (met [Nu naar huis](#nu-naar-huis) aan) als de vertraging naar
  huis boven je grens komt, met `soort`: `vertraging` (de eerste keer), `erger` (duidelijk meer dan bij
  de vorige melding) of `voorbij` (minder dan de helft van je grens over). Verder `minuten`,
  `vertraging`, `percentage`, `vertrek`, `thuis`, `km`, `route`, `vervoer`, `omweg`, `normale_route`, `veer`, `naar` en `persoon`.
- Event **`reistijd_afspraken_rit_gelogd`** bij elke gemeten rit.

<details>
<summary>Alle velden van een afspraak</summary>


titel, start, locatie, minuten, minuten_tomtom, minuten_rustig, spits_extra, ndw_extra, ndw_km,
regen_extra, km, route, straten, van, naar, adres, aankomst, vertrek, vanaf_huis, marge, marge_extra, laden, laadtijd, veer, bron,
berekend, voorspeld, vervoer (`auto`, `fiets` of `ov`), `verkeer_geschat` (alleen zonder TomTom, als
de spits geschat is); met het OV ook `delen` (soort, lijn, richting,
van, naar, vertrek, aankomst). Met de fiets ook `wind` (kmh, bft, van, tegen, extra), `wind_extra`
en `regen` (bron, mm, droog, droog_vanaf). `bron` is TomTom, Valhalla (fiets, of auto zonder
TomTom) of Transitous (OV). Met een eindtijd in de agenda ook `eind` en `terug` (vertrek, thuis,
minuten, km, route, bron, live en dezelfde verkeersvelden). Bij afspraken achter elkaar ook `vanaf`,
`vanaf_start`, `vanaf_eind`, `krap` en (bij de vorige afspraak) `door_naar`. Daarnaast heeft de sensor de attributen
`zonder_route` (titel, start, locatie, vervoer, reden), met de optie *Agenda-items zonder adres
tonen* ook `zonder_adres` (titel, start, eind of hele_dag, agenda), `persoon` en `bijgewerkt`.
</details>

## Voorbeelden van automations

### Kant-en-klaar: blueprints

Kies je telefoon, sla op en klaar. Klik op de knop om een blueprint in je eigen Home Assistant te zetten:

| Blueprint | Wat hij doet | |
|---|---|---|
| **Bijna weg** | Melding een aantal minuten voor vertrek, en op de vertrektijd zelf. Met een knop die de route opent. Kan ook alleen als je thuis bent, en met eigen extra acties. | [![Importeren](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fsanderabbink%2Fha-reistijd-afspraken%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Freistijd_afspraken%2Fvertrekmelding.yaml) |
| **Vertrektijd verschoven** | Melding als je in de laatste 2 uur eerder (of later) weg moet, bijvoorbeeld door een file. | [![Importeren](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fsanderabbink%2Fha-reistijd-afspraken%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Freistijd_afspraken%2Fvertrektijd_verschoven.yaml) |
| **'s Avonds laden** | Kijkt elke avond of je de volgende afspraak haalt zonder te laden, en waarschuwt anders. | [![Importeren](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fsanderabbink%2Fha-reistijd-afspraken%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Freistijd_afspraken%2Fladen_avond_tevoren.yaml) |
| **Vertraging naar huis** | Melding als de reis naar huis vanaf waar je bent langer duurt, bijvoorbeeld door een file. Zet eerst [Nu naar huis](#nu-naar-huis) aan. | [![Importeren](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fsanderabbink%2Fha-reistijd-afspraken%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Freistijd_afspraken%2Fvertraging_naar_huis.yaml) |

Ze werken met een telefoon met de Home Assistant-app. Gebruikt een tweede persoon de integratie ook,
kies dan de vertreksensor van die persoon.

### Zelf maken

Vervang `notify.mobile_app_jouw_telefoon` door je eigen meldingsdienst. Je kunt elk voorbeeld in
de automation-editor plakken via *⋮ → Bewerken in YAML*.

<details>
<summary>Melding een kwartier voor je weg moet</summary>

```yaml
alias: Reistijd – over 15 minuten vertrekken
triggers:
  - trigger: time
    at:
      entity_id: sensor.reistijd_vertrek
      offset: "-00:15:00"
actions:
  - action: notify.mobile_app_jouw_telefoon
    data:
      title: "Over 15 minuten weg naar {{ state_attr('sensor.reistijd_vertrek', 'titel') }}"
      message: >-
        {{ {'fiets': 'Fietsen', 'ov': 'Met het OV'}.get(state_attr('sensor.reistijd_vertrek', 'vervoer'), 'Rijden') }}:
        {{ state_attr('sensor.reistijd_vertrek', 'minuten') }} min naar
        {{ state_attr('sensor.reistijd_vertrek', 'adres') }}.
```
</details>

<img src="https://raw.githubusercontent.com/sanderabbink/ha-reistijd-afspraken/main/docs/popup-automatisering.jpg" alt="Tablet in de keuken waarop de popup met de route vanzelf opent, een kwartier voor vertrek" width="640">

<details>
<summary>Popup met de route een kwartier voor je weg moet, op één scherm</summary>

Opent de popup van de kaart zelf (zoals bij een tik in de lijst) op de tablet in de keuken, en sluit
hem na 15 minuten weer. Dat kan op elke pagina, ook zonder Reistijd-kaart. Zonder `browser_id` gaat
hij open op elk scherm waar Home Assistant openstaat. Het Browser ID van een scherm vind je in het
**Browser Mod**-paneel in de zijbalk op dat scherm.

```yaml
alias: Reistijd – route tonen op de keukentablet
triggers:
  - trigger: time
    at:
      entity_id: sensor.reistijd_vertrek
      offset: "-00:15:00"
actions:
  - action: reistijd_afspraken.popup_openen
    data:
      browser_id:
        - keuken_tablet
      sluiten_na: 900
```

Een bepaalde afspraak, bijvoorbeeld bij een tik op een eigen kaart met de agenda:

```yaml
tap_action:
  action: perform-action
  perform_action: reistijd_afspraken.popup_openen
  data:
    browser_id: keuken_tablet
    titel: Tandarts
    start: "2026-12-21T13:00:00+01:00"   # alleen nodig bij meer afspraken met die titel
```

Of laat hem dicht gaan zodra je echt vertrekt, met **`reistijd_afspraken.popup_sluiten`**:

```yaml
alias: Reistijd – route sluiten bij vertrek
triggers:
  - trigger: state
    entity_id: person.jouw_naam
    from: home
actions:
  - action: reistijd_afspraken.popup_sluiten
    data:
      browser_id:
        - keuken_tablet
```
</details>

<details>
<summary>Melding als je nu moet vertrekken</summary>

```yaml
alias: Reistijd – nu vertrekken
triggers:
  - trigger: state
    entity_id: binary_sensor.reistijd_tijd_om_te_vertrekken
    to: "on"
conditions:
  # Alleen als je thuis bent (vervang door je eigen persoon).
  - condition: state
    entity_id: person.jij
    state: home
actions:
  - action: notify.mobile_app_jouw_telefoon
    data:
      title: "Tijd om te gaan"
      message: >-
        {{ state_attr('binary_sensor.reistijd_tijd_om_te_vertrekken', 'titel') }} om
        {{ as_timestamp(state_attr('binary_sensor.reistijd_tijd_om_te_vertrekken', 'start')) | timestamp_custom('%H:%M') }}
        ({{ 'pak de fiets' if state_attr('binary_sensor.reistijd_tijd_om_te_vertrekken', 'vervoer') == 'fiets'
            else 'met ' ~ state_attr('binary_sensor.reistijd_tijd_om_te_vertrekken', 'route') if state_attr('binary_sensor.reistijd_tijd_om_te_vertrekken', 'vervoer') == 'ov'
            else 'via ' ~ state_attr('binary_sensor.reistijd_tijd_om_te_vertrekken', 'route') }}).
```
</details>

<details>
<summary>Melding als je eerder weg moet door een file</summary>

```yaml
alias: Reistijd – vertrektijd verschoven
triggers:
  - trigger: event
    event_type: reistijd_afspraken_vertrek_verschoven
    # Alleen als je eerder weg moet; haal deze twee regels weg voor allebei.
    event_data:
      richting: eerder
actions:
  - action: notify.mobile_app_jouw_telefoon
    data:
      title: "{{ trigger.event.data.titel }}: {{ trigger.event.data.verschil }} min {{ trigger.event.data.richting }} weg"
      message: >-
        Vertrek om {{ as_timestamp(trigger.event.data.vertrek) | timestamp_custom('%H:%M') }}
        in plaats van {{ as_timestamp(trigger.event.data.vorig_vertrek) | timestamp_custom('%H:%M') }}
        ({{ trigger.event.data.minuten }} min rijden).
```
</details>

<details>
<summary>Waarschuwing als de rijtijd flink oploopt</summary>

```yaml
alias: Reistijd – opeens drukker
triggers:
  - trigger: state
    entity_id: sensor.reistijd_volgende_afspraak
conditions:
  # Zelfde afspraak, en minstens 10 minuten langer dan bij de vorige berekening.
  - condition: template
    value_template: >-
      {{ trigger.from_state.attributes.get('afspraken', [{}])[:1] | map(attribute='titel') | list
         == trigger.to_state.attributes.get('afspraken', [{}])[:1] | map(attribute='titel') | list
         and trigger.to_state.state | int(0) - trigger.from_state.state | int(0) >= 10 }}
actions:
  - action: notify.mobile_app_jouw_telefoon
    data:
      title: "Het wordt drukker"
      message: >-
        Naar {{ state_attr('sensor.reistijd_vertrek', 'titel') }} nu
        {{ states('sensor.reistijd_volgende_afspraak') }} min; vertrek om
        {{ as_timestamp(states('sensor.reistijd_vertrek')) | timestamp_custom('%H:%M') }}.
```
</details>

<details>
<summary>Gemeten rit in het logboek zetten</summary>

```yaml
alias: Reistijd – rit gemeten
triggers:
  - trigger: event
    event_type: reistijd_afspraken_rit_gelogd
actions:
  - action: logbook.log
    data:
      name: Reistijd
      message: >-
        Rit van {{ trigger.event.data.km }} km in {{ trigger.event.data.werkelijk }} min
        (verwacht {{ trigger.event.data.voorspeld }} min).
```
</details>

## Hoe de rijtijd wordt berekend

### Met of zonder TomTom

| | Met TomTom-sleutel | Zonder sleutel |
|---|---|---|
| Autoroute | TomTom | Valhalla op OpenStreetMap |
| Verkeer voor een rit later | Verwacht verkeer van TomTom op dat tijdstip | In de spits een geschatte vertraging (20 % van de rijtijd) |
| Verkeer vlak voor vertrek | Live verkeer van TomTom + gemeten reistijden van NDW | Gemeten reistijden van NDW |
| Drukte op de kaart | TomTom-verwachting, files en NDW | NDW (vlak voor vertrek) |
| Meldingen op de kaart | NDW en TomTom | NDW (werkzaamheden, ongevallen, afsluitingen, bruggen) |
| Fiets en OV | Valhalla en Transitous | Valhalla en Transitous |

Zonder sleutel zie je in de kaart *route zonder verkeersdata* en, in de spits, *spits geschat*.
Wil je later toch TomTom, voeg dan de sleutel toe via *Instellingen → Apparaten en diensten →
Reistijd naar afspraken → ⋮ → Opnieuw configureren*.

Even zonder TomTom rekenen, bijvoorbeeld om te vergelijken? Zet onder *Configureren → Meer
instellingen* **TomTom gebruiken** uit. De integratie rekent dan meteen alles opnieuw alsof er geen
sleutel is; de sleutel blijft bewaard, en met het vinkje weer aan is TomTom terug.

<details>
<summary>Rijtijd en marges</summary>

- Afspraken van de komende 31 dagen (max. 25) met een tijd en een locatie. Het adres komt van de
  **PDOK Locatieserver**, voor een adres over de grens van Nominatim (OpenStreetMap) of TomTom
  (zie [Buiten Nederland](#buiten-nederland)), en wordt 30 dagen onthouden. Titels zoals "thuiswerken" en adressen binnen
  300 m van huis krijgen geen route, maar staan wel in de kaart (zie
  [Agenda-items zonder route](#agenda-items-zonder-route)).
- **Startpunt**: binnen 2 uur voor de afspraak je huidige plek, anders thuis.
- **TomTom** (met sleutel) rekent zo dat je *marge* minuten voor de afspraak aankomt. In de 90
  minuten voor aankomst met het verkeer van nu. **Zonder sleutel** komt de route van Valhalla
  (OpenStreetMap), zonder verkeer; vertrek je in de spits, dan komt er 20 % van de rijtijd bij als
  geschatte vertraging (daarna de spitsmarge zoals hieronder).
- **Extra marge per afspraak**: zet `+15` of `+15 min` in de titel (*Museum +15*) en je komt die
  minuten eerder aan, boven op je gewone marge. Handig als je moet parkeren en nog een stuk loopt.
  Van 5 tot en met 120 minuten; *Feest +1* of een telefoonnummer telt niet mee.
- **Lange ritten**: duurt de rit langer dan een half uur, dan telt het verkeer van nu al vanaf een
  uur voor vertrek mee.
- **Spitsmarge**: vertrek je op een werkdag in de spits (standaard 07:00–09:00 en 16:00–18:30), dan
  komt de verwachte vertraging × (spitsfactor − 1) erbij, max. 30 min.
- **NDW**: in de 90 minuten voor aankomst worden de gemeten reistijden van NDW naast TomTom gelegd.
  Meet NDW meer, dan komt het verschil erbij (max. 45 min). Het grootste van spits en NDW telt.
- **Regen** (optioneel, met een weer-entiteit met uurverwachting): bij regen 15 % extra (3–15 min),
  bij sneeuw of hagel 30 % (5–25 min).
- **Zuinig met TomTom**: afspraken verder dan 6 uur weg worden eens per uur opnieuw berekend,
  verder dan een week eens per dag. Een route van Valhalla (zonder verkeer) wordt per van–naar
  6 uur bewaard. Lukt het niet, dan blijft de vorige uitkomst staan.
- **Fiets en OV**: geen spits, NDW of regenmarge. Bij de fiets wel tegenwind: per stuk route de
  wind tegen de rijrichting in, 0,2 km/u langzamer per km/u tegenwind (racefiets 0,25, e-bike 0,08),
  nooit langzamer dan ruim de helft (55 %) van je gewone snelheid. Wind mee trekt hij er niet af. Fiets via Valhalla met de snelheid van je soort fiets;
  OV via Transitous: de kortste reis (lopen telt mee) met aankomst uiterlijk *marge* minuten voor
  de afspraak.
</details>

<details>
<summary>Ritten leren</summary>

Vertrek je van huis rond de vertrektijd van een afspraak, dan meet de integratie hoe lang je er
echt over doet (herkend aan de locatie van de persoon: weg van thuis en binnen 1 km van het adres).
Uit je spitsritten leert hij de spitsfactor: de mediaan van de laatste 10, tussen 1 en 3; tot er
3 ritten zijn geldt 2. Afspraken met de fiets of het OV tellen niet mee.
</details>

<details>
<summary>Drukte en meldingen op de kaart</summary>

- **Drukte per stuk route**, ook voor ritten later in de week. Het drukste telt: de
  verwachte snelheid op A-wegen (onder 70/45/25 km/u) en N-wegen (onder 45/28/15 km/u), een
  vergelijking met dezelfde route 's nachts (1,25× / 1,6× / 2,2× zo lang), de files van TomTom en,
  vlak voor vertrek, de metingen van NDW (1,25× / 1,6× / 2,2× zo lang als TomTom verwacht, of
  2 / 5 / 10 minuten extra).
  De nachtroute wordt een week onthouden.
- **Wegwerkzaamheden en meldingen**: elk uur het actuele beeld, de Melvin-afsluitingen en de
  geplande brugopeningen van NDW,
  plus de meldingen van TomTom rond de route als je de kaart opent. Alleen wat op je route ligt,
  in jouw rijrichting, en geldt tussen vertrek en aankomst.
</details>

### Buiten Nederland

PDOK kent alleen Nederlandse adressen en geeft bij een buitenlands adres een Nederlandse straat die
er een beetje op lijkt. Daarom:

- Noemt het adres een ander land (*Duitsland*, *Belgique*, …) of een postcode van 5 cijfers, dan
  slaat de integratie PDOK over.
- Staat je Home Assistant zelf buiten Nederland (*Instellingen → Systeem → Algemeen → Land*), dan
  zoekt de integratie elk adres wereldwijd, behalve als het adres zelf Nederland noemt of een
  Nederlandse postcode heeft.
- Ligt de plaats die PDOK vond niet in het adres, dan zoekt ze ook wereldwijd. Ligt die treffer
  buiten Nederland, dan wint hij.
- PDOK zoekt ook in Nederland vaag: *Hart van Holland* geeft *Hoek van Holland*. Staat de straat of
  plaats die PDOK vond niet in het adres, dan telt die treffer niet en zoekt de integratie via
  Nominatim (die kent ook zalen en bedrijven). Vindt niemand iets, dan zoekt ze op de rest van het
  adres (de naam vooraan weggelaten) of meldt ze *adres niet gevonden*: liever dat dan een
  verkeerde plek.
- Een straat die PDOK alleen in een andere plaats vindt dan het adres noemt, telt ook niet: dan
  zoekt de integratie verder, en vindt ze alleen de plaats, dan rekent ze naar de plaats (*alleen
  ongeveer*). Eén los woord zonder land, zoals *Thuis* of *Online*, zoekt ze niet in het buitenland.
- De kaart toont onder de locatie uit je agenda welke plek gevonden is (*Gevonden: …*), in oranje
  met *alleen ongeveer* als alleen de plaats of postcode gevonden is. Een foute plek zie je zo
  meteen. In de sensor staat hij als `adres` (en `adres_grof`).
- Wereldwijd zoeken gaat via **Nominatim** (OpenStreetMap, zonder sleutel, hooguit één vraag per
  seconde) en daarna **TomTom Search** als je een sleutel hebt. Staat de Search API niet aan voor
  je sleutel, dan wordt TomTom overgeslagen.
- Nominatim vindt vrije tekst niet als er één onbekend woord in staat (een wijknaam, een
  huisnummer als *21-7*). Dan zoekt de integratie op straat, postcode en land apart, en als niets
  helpt op het midden van de postcode.

Route en reistijd werken over de grens gewoon: TomTom en OpenStreetMap kennen heel Europa,
Transitous ook het OV in de meeste buurlanden. NDW-verkeer en -meldingen, Buienradar en flitsers
gelden alleen in Nederland; daarbuiten tellen ze niet mee.

- **Duitse snelwegen**: files, wegwerkzaamheden en afsluitingen van de open
  [Autobahn-dienst](https://verkehr.autobahn.de) (zonder sleutel) staan op de kaart, net als de
  NDW-meldingen: alleen op jouw route, in jouw rijrichting, en een file van nu alleen voor een rit
  binnen 2 uur. Een file noemt zijn vertraging, maar telt niet mee in de rijtijd.
- **Vlaanderen en Brussel**: files (met lengte), ongevallen, wegwerkzaamheden en afsluitingen van
  het [Verkeerscentrum Vlaanderen](https://www.verkeerscentrum.be) (open data, zonder sleutel)
  staan op dezelfde manier op de kaart, op snelwegen en een deel van de gewestwegen.
  Op de Vlaamse snelwegen meet de integratie ook de **drukte**, net als met NDW in Nederland: uit
  de snelheden die de meetlussen van het Verkeerscentrum elke minuut geven (open data, zonder
  sleutel) rekent ze de reistijd per stuk uit. Is dat langzamer dan de route verwacht, dan kleurt
  het stuk op de kaart en telt het verschil mee in de rijtijd (*extra volgens Verkeerscentrum*).
  Dat gebeurt, net als bij NDW, alleen voor een rit die binnenkort begint, en ook zonder TomTom.
  **Wegenwerken in de straten** van alle Vlaamse gemeenten (zoals Antwerpen, Gent en Leuven), waar
  het Verkeerscentrum niet kijkt, komen uit [GIPOD](https://www.vlaanderen.be/datavindplaats/catalogus/geplande-innames-en-mobiliteitshinder-publieke-geo-informatie-uit-gipod)
  van Digitaal Vlaanderen (open data, zonder sleutel): afgesloten straten, één rijrichting dicht,
  rijstroken dicht of versmald en wisselend verkeer, met begin- en eindtijd. Alleen werken waar je
  route echt doorheen rijdt tellen; een afgesloten zijstraat of een werf onder een brug niet.
- **Wallonië**: rijstroken die nu dicht zijn, afsluitingen, files, ongevallen, gladheid en slecht
  wegdek op de snelwegen en N-wegen, van [Trafiroutes](https://trafiroutes.wallonie.be), het
  verkeerscentrum van de Waalse overheid (zonder sleutel). Die meldingen hebben geen begin- of
  eindtijd: ze gelden nu, en staan dus alleen op de kaart bij een rit binnen 2 uur. Ze hebben ook
  geen rijrichting; op een snelweg kan er een van de andere kant tussen zitten.
- **Brussel**: wegenwerken in de straten van het Brussels Gewest (rijstrook dicht, één rijrichting
  of de hele straat afgesloten), met begin- en eindtijd, van
  [Brussel Mobiliteit](https://data.mobility.brussels) (open data, zonder sleutel).
- **Frankrijk**: wegwerkzaamheden, afsluitingen (ook bergpassen die 's winters dicht zijn),
  ongevallen, obstakels en sneeuw van [Bison Futé](https://www.bison-fute.gouv.fr) (open data,
  zonder sleutel), op de N-wegen en de snelwegen zonder tol (zoals de A31, A20, A75 en rond
  Parijs). De tolsnelwegen delen hun meldingen niet openlijk, en files staan er niet in; de lijst
  wordt eens per uur bijgewerkt. Voor files in Frankrijk heb je TomTom nodig.
- **Zonder TomTom-sleutel** weet de integratie buiten Nederland en de Vlaamse snelwegen niets over
  het verkeer; de kaart zegt dan *Verkeer: onbekend* in plaats van *Rustig*.
- **Pauzes**: met de auto en de fiets telt de integratie na elke volle 2 uur onderweg een kwartier
  pauze mee (niet als je daarna al aankomt); de kaart zegt hoeveel. Wil je dat niet, zet dan onder
  *Meer instellingen* **Pauzes meetellen** uit. Lange tijden staan in uren en
  minuten (*18 u 39 min*, *2 dagen 3 u*).
- **Veren**: een veer telt mee als dat de snelste route is, met de auto en de fiets. De kaart zegt dan
  *Veer: op je route*. Kijk zelf of het vaart, want wachttijd en vaartijden zitten er misschien niet
  (goed) in. Liever niet? Zet onder *Meer instellingen* **Veren vermijden** aan. Is er geen andere weg,
  zoals naar Texel, dan krijg je toch de route met het veer. Bij fietsritten van meer dan 150 km
  werkt vermijden niet. (Vanaf v1.7, nu nog als bètaversie.)
- Adressen die met een oudere versie (voor 1.0) zijn opgezocht, worden één keer opnieuw opgezocht.
  Teksten van TomTom-meldingen volgen de taal van Home Assistant.

## Privacy

- De TomTom-sleutel staat alleen in de integratie en verschijnt niet in de status, de diagnose of
  de logboeken.
- Naar TomTom (alleen met sleutel) of anders Valhalla gaan begin- en eindpunt van je ritten; naar PDOK alleen het adres uit je agenda.
- Loopt een autoroute over een Duitse snelweg, dan vraagt de kaart de meldingen van die snelweg op
  bij de Autobahn-dienst: alleen het wegnummer, geen punten van je route.
- Loopt een route door Vlaanderen, dan haalt de kaart de hele Vlaamse meldingenlijst (en voor een
  rit die binnenkort begint de snelheden van alle meetpunten) op bij het Verkeerscentrum, en de
  geplande hinder van de komende dagen in heel Vlaanderen bij GIPOD (hooguit eens per uur), en
  kiest er zelf uit. Er gaat niets van je route of afspraken naartoe.
  Door Wallonië, Brussel en Frankrijk gaat dat net zo bij Trafiroutes, Brussel Mobiliteit en
  Bison Futé.
- Een adres dat PDOK niet (zeker) vindt, gaat ook naar Nominatim (OpenStreetMap) en, met sleutel,
  naar TomTom Search. Alleen het adres, geen titel.
- Met de fiets gaan begin- en eindpunt naar Valhalla (FOSSGIS), bij ritten langer dan 150 km naar
  OSRM (ook FOSSGIS), met het OV ook de gewenste
  aankomsttijd naar Transitous. Geen namen of titels van afspraken.
- Voor de regen gaat het startpunt van een fietsrit, afgerond op ongeveer een kilometer, naar
  Buienradar, alleen binnen 2 uur voor vertrek.
- Staan de laadpalen aan en gaat een autorit de grens over, dan gaat alleen het stuk over de grens
  (en een bestemming in dat land) naar de laadpalendienst van dat land: Esri (Duits register), het
  departement MOW (Vlaanderen) of Opendatasoft (Frankrijk). De eerste 3 kilometer rond je huis gaan
  nooit mee. In de grensstreek kan er een stukje Nederland bij zitten. Met een TomTom-sleutel gaat
  het buitenlandse stuk ook naar TomTom.
- Staat **Nu naar huis** aan, dan gaat binnen je ingestelde tijden steeds je huidige plek (en je huis)
  naar TomTom, of zonder sleutel naar Valhalla. Ben je thuis, dan gaat er niets.
- Tik je op **Navigeer**, dan gaan je bestemming en de laadstops naar de app die je kiest (Google,
  Apple of Waze). De knop *Route openen* in de melding van de blueprint stuurt het adres naar Google.
- NDW en OpenStreetMap krijgen niets van jou: de integratie downloadt hun open data in zijn geheel.

## Overstappen van een eigen opzet

<details>
<summary>Had je dit al zelf gebouwd met scripts en automations?</summary>

De integratie raakt je bestaande opzet niet aan. Zo stap je over:

1. Kies bij het instellen onder *Meer instellingen* **Ritten overnemen van** → je bestaande sensor
   (bijv. `sensor.rit_ervaring`), zodat de geleerde ritten meekomen.
2. Vergelijk een paar dagen de nieuwe sensor met je oude.
3. Schakel daarna je eigen scripts en automations voor reistijden, NDW, flitsers en ritten uit.
4. Bestaat er al een `sensor.reistijd_volgende_afspraak`, dan heet de nieuwe
   `sensor.reistijd_volgende_afspraak_2`. Verwijder de oude en hernoem de nieuwe; automations en
   kaarten blijven dan werken, want de attributen zijn gelijk.
5. Gebruik in een browser_mod-popup de kaart met `hs_route: true`. Een TomTom-sleutel in de
   browser is dan niet meer nodig. De kaart vult dan de popup: links de kaart, rechts de gegevens,
   zo hoog als het venster min 208 px voor de titelbalk en marges. Past dat niet bij jouw popup,
   zet dan bijvoorbeeld `--reistijd-popup-rand: 180px` in de stijl van de popup.
</details>

---

## English

**How long is the drive to your next appointment, and when should you leave?** This Home Assistant
integration computes it for every calendar appointment with an address, with expected traffic, and
shows the route on a map with congestion, roadworks and speed cameras. Built for the Netherlands
(PDOK geocoding, NDW travel times and incidents, OpenStreetMap speed cameras), also by bicycle
(Valhalla) or public transport (Transitous). Appointments abroad work too: addresses PDOK cannot
place are looked up with Nominatim (OpenStreetMap) and, with a key, TomTom Search, and the card
shows which place was found. Incidents on the route also come from the German Autobahn service,
the Flemish Verkeerscentrum, GIPOD (roadworks in all Flemish streets), Trafiroutes (Wallonia), Brussels Mobility and Bison Futé (France), all open data without a key, filtered to
your route and driving direction. On Flemish motorways the measured speeds of the Verkeerscentrum
loop detectors add congestion and extra minutes, like NDW does in the Netherlands, also without
TomTom. Long drives get a 15-minute break per 2 hours (can be turned
off with *Pauzes meetellen*). Ferries are used when that is fastest and shown on the card; avoid them
with *Veren vermijden*. A binary sensor and an event tell you when it is time to leave.
The event `reistijd_afspraken_vertrek_verschoven` fires when traffic moves your departure by 5 minutes
or more (adjustable) in the last 2 hours before you leave. Put `+15` in an appointment's title to
arrive 15 minutes earlier, for example to park and walk. Optionally enter the range of your electric
car or bicycle, or pick its range or battery sensor, to see whether you can get there and back without
charging. Charging points along the route can be shown on the map, with numbered charging
stops spaced so that you can always reach the next one. If you have to charge on the way, the
estimated charging time makes you leave earlier (attribute `laadtijd`; set your car's charging power
or turn it off under *Laden*). The **Navigeer** button opens the trip in Google Maps, Apple Maps or
Waze, including the charging stops (not in Waze). Four [blueprints](#kant-en-klaar-blueprints) send
notifications: time to leave, departure moved, charge tonight, and a delay on the way home.
Optionally, *Nu naar huis* (Home now) keeps track of the travel time home from where you are, also with
an empty calendar: pick the days and times, see it on the card and in `sensor.reistijd_naar_huis`, and
get a notification when the delay passes your limit.
For appointments with an end time it also calculates the trip back home (when to leave, when you
are home; attributes `thuis` and `terug_minuten`), with a *Heen/Terug* switch on the map for every
appointment with an end time (later ones are calculated when you open them). With *Afspraken achter
elkaar* you pick calendars whose appointments are calculated from the previous appointment of the
day when going home in between makes no sense; the card shows when that gets tight (attribute `krap`:
minutes of margin lost). Turn the return trip
off with *Terugreis*.

1. Open the Marketplace in Home Assistant, search for **Reistijd naar afspraken** and download it,
   or use the *Toevoegen aan Home Assistant* button above. Not listed yet? Choose *Add via link*,
   enter `https://github.com/sanderabbink/ha-reistijd-afspraken` and pick the category
   *Integration*. Restart Home Assistant.
2. Add the integration (*Integratie instellen* button). A free TomTom key from
   [my.tomtom.com](https://my.tomtom.com) (with the **Routing API** and **Traffic API** enabled) is
   optional: with it you get expected traffic; without it the car route comes from Valhalla
   (OpenStreetMap), measured NDW traffic is used just before departure and rush hour uses an
   estimated 20 % delay. You can add or remove the key later via *Reconfigure*.
3. Pick a person and your calendars. Everything else has sensible defaults in collapsible sections.
4. Add the **Reistijd naar afspraken** card to a dashboard; it has a visual editor.

Bicycle and public transport: put "fiets"/🚲 or "ov"/"trein"/🚆/🚌 in an appointment's title or
description, or use the Auto/Fiets/OV button on the card. Bicycle routes come from Valhalla on
OpenStreetMap (real cycle paths; pick regular bike, e-bike or road bike in the settings, TomTom as
fallback). For the bicycle the card also shows wind along the route (headwind adds time, using the
weather entity), rain from Buienradar around departure, and NDW bridge openings on the route.
Public transport comes from Transitous: the shortest trip that still gets you there in time,
walking included at the start and end (up to 30 minutes to and from stops, or all the way when
that is faster), with only short transfer walks of at most 5 minutes in between. Every leg, line
and transfer is shown on the card, with boarding, transfer and alighting stops as tappable points
on the map. Calendar items with an address but no route get a *Route berekenen* (calculate route)
button; with *Agenda-items zonder adres tonen* on, events without an address appear in the list as a plain entry (no route). Calendars are read every minute, so new appointments show up right away; the route follows
in the next round. See *Voorbeelden van automations* for notification examples (leave in 15 minutes,
leave now, traffic getting worse). The action `reistijd_afspraken.popup_openen` opens the card's own
popup from an automation, on every screen with Home Assistant open (also without the card on the page)
or only on the browser_mod browsers in `browser_id`, optionally for one person (`entity_id`), a given
appointment (`titel`, `start`) and closing after `sluiten_na` seconds;
`reistijd_afspraken.popup_sluiten` closes it again.

Card options: `travel_mode: appointment | car | bicycle | transit`, `display: map | list` (list opens the map in a large popup), `show_list`,
`navigation: ask | google | apple | waze | none` (which app the navigate button opens),
`max_items` (show at most this many rows, e.g. `max_items: 2` for a short list; 0 = all),
`map_size: fixed | ratio | screen` with `map_height`, `map_aspect_ratio` or `map_screen_height`,
`map_theme: auto | light | dark` (light or dark map, regardless of the Home Assistant theme) and an
auto/light/dark switch on the map, remembered per browser (`map_theme_button: false` hides it).
Scale text, icons and buttons (not the map) with the CSS variable `--reistijd-schaal` (default 1),
e.g. `reistijd-schaal: 1.3` in your theme for a wall display. On a phone (up to 600 px): `mobile_display: same | map | list`, `mobile_map_height` (px),
`mobile_popup: fullscreen | dialog` and `mobile_popup_map_height` (%).
Try them all in the [playground](https://sanderabbink.github.io/ha-reistijd-afspraken/).

## Licentie

MIT
