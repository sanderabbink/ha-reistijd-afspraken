# Mockup bovenaan de README

`docs/hero.jpg` (2560 × 1280) is gemaakt van de echte kaart in de playground, met `hero.html`.

1. Zet de playground klaar zoals de workflow *Playground* dat doet: `docs/demo/*` en
   `custom_components/reistijd_afspraken/frontend/reistijd-afspraken-card.js` in één map, met
   `hero.html` erbij (het icoon zet de workflow er al bij als `icon.png`). `hero.html` laadt twee keer
   `dashboard.html` van de playground.
2. Serveer die map (bijv. `python3 -m http.server`) en open `hero.html` op 1280 × 640 met
   apparaatschaal 2. Wacht tot de kaarten geladen zijn (± 15 s) en maak een schermafbeelding.
3. Zet de klok van de browser op een ochtend, anders rekent de playground vanaf het moment van
   maken en staan er nachtelijke tijden in de voorbeelden.
