# Mockup bovenaan de README

`docs/hero.jpg` (2560 × 1280) is gemaakt van de echte kaart in de playground, met `hero.html`.

1. Zet de playground klaar zoals de workflow *Playground* dat doet: `docs/demo/*` en
   `custom_components/reistijd_afspraken/frontend/reistijd-afspraken-card.js` in één map, met
   `hero.html` erbij (het icoon zet de workflow er al bij als `icon.png`). `hero.html` laadt twee keer
   `dashboard.html` van de playground.
2. Serveer die map (bijv. `python3 -m http.server`) en open `hero.html` op 1280 × 640 met
   apparaatschaal 2. Wacht tot de kaarten geladen zijn (± 15 s) en maak een schermafbeelding.
3. `hero.html` zet de klok van de playground op 07:30 (`dashboard.html?klok=07:30`), zodat er
   gewone ochtendtijden in de voorbeelden staan, ongeacht wanneer je de afbeelding maakt.
4. Met headless Chrome: wacht echt (± 20 s) en maak dan de schermafbeelding, bijvoorbeeld via de
   DevTools (`Page.captureScreenshot`). Met `--virtual-time-budget` of `--timeout` zijn de kaarten
   vaak nog leeg.

## Popup vanuit een automatisering

`docs/popup-automatisering.jpg` (2560 × 1280) komt op dezelfde manier uit `popup.html`. Die zet de
klok op 07:59 en de playground op het moment `vertrek` (vertrek over een kwartier), en opent de
popup van de eerstvolgende afspraak zoals de actie `popup_openen` dat doet.

## Agenda-items zonder adres

`docs/zonder-adres.jpg` (2560 × 1280) komt op dezelfde manier uit `zonder-adres.html`: de
lijstweergave van de playground om 07:30, met de twee voorbeelditems zonder adres van de playground.

## Laadstops langs je route

`docs/laadstops.jpg` (2560 × 1280) komt op dezelfde manier uit `laadstops.html`: de rit naar Parijs
om 07:30, met de laadpalen uit `docs/demo/laadpalen.json` en een actieradius van 280 km.

## Nu naar huis

`docs/naar-huis.jpg` (2560 × 1280) komt op dezelfde manier uit `naar-huis.html`: de reis naar huis om
16:45, met de playground op het moment `omweg`.
