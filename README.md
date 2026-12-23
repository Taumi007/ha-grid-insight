# GridInsight – Stromkosten & Tarife für Home Assistant

Berechnet die tatsächlichen Stromkosten für **illwerke vkw**-Kunden im Netz der
**Vorarlberger Energienetze** – inkl. aller verbrauchsabhängigen Netzentgelte
und Abgaben – sowie die PV-Einspeisevergütung.

## Tarifmodelle

| Produkt | Energiepreis (netto) | Grundpreis |
|---|---|---|
| **Strom Duo** | 12,20 ct Normaltarif · 11,20 ct red. Sommertarif (1.4.–30.9., 10–16 Uhr) · Sonderrabatt −2,80 ct bis 31.3.2027 | 36,00 €/a |
| **Strom Flex** | Phelix-AT Base Month (Ø 1.–15. Vormonat) × 1,1 + Aufschlag 1,20 ct (ab 1.6.2027: 1,24 ct) | 36,00 €/a (ab 1.6.2027: 37,20 €) |
| **Strom Dynamisch** | EPEX Spot Day-Ahead AT (¼-h) + 1,24 ct | 37,20 €/a |
| **Strom TagNacht** (Bestand) | Tag 17,90 / Nacht 15,75 ct − Sonderrabatt 7,30 ct (bis 31.3.2026), danach 8,00 / 5,85 ct bis 31.3.2027 (= 9,90 ct). Tagstrom So–Fr 6–22 Uhr, Sa 6–13 Uhr | 21,00 €/a |
| **Strom Einfach / Wärme** (Bestand, ab 1.4.2026) | 17,20 / 16,25 ct − Sonderrabatt 7,30 / 6,35 ct bis 31.3.2027 | 21,00 / 10,50 €/a |
| **mbs Privat 24** (Montafonerbahn, 2015–2020) | Tag 5,80–6,45 / Nacht 4,22–4,95 ct aus Jahresrechnungen; eine gemeinsame USt-Zeile | 8,88–18,00 €/a |
| **mbs Strom TagNacht** (Montafonerbahn, 2021–10/2025) | Preisverlauf aus Rechnungen, z. B. 2024: Tag 17,90 / Nacht 15,75 ct − Sonderrabatt 5,00–6,50 ct; eine gemeinsame USt-Zeile | 18,00–21,00 €/a |
| **Öko+** (Option) | +0,70 ct netto (0,84 ct brutto) | – |
| **PV-Einspeisetarif Flex** | Referenzmarktwert PV (E-Control) − 0,62 ct | – |
| **PV-Einspeisetarif Flex mit Fixpreis 2027** (Umstieg) | 7,00 ct fix für 2027, ab 2028 PV-Einspeisetarif Flex (zweiten Vertrag ab 1.1.2028 anlegen) | – |
| **PV-Einspeisetarif Dynamisch** | EPEX Spot Day-Ahead AT (¼-h) − 0,62 ct | – |
| **PV-Einspeisetarif Öko+** (Bestand, endet 31.12.2026) | Staffel je Kalenderjahr: 9,00 ct für die ersten 3.500 kWh, danach 7,00 ct (aus Gutschriften). Nur gültig mit Öko+ beim Bezug | – |
| **PV-Einspeisetarif Standard** (Bestand) | 7,00 ct + Sonderbonus 15 ct (2023), 6 ct (2024), 1 ct (2025) | – |

**Netz Vorarlberg, NE 7 (2026, netto):** Netznutzung 4,96 ct (SNAP 3,97 ct im
Sommerfenster mit Smart Meter) · Netzverlust 0,393 ct · Erneuerbaren-Förderbeitrag
0,583 + 0,037 ct · Elektrizitätsabgabe 0,1 ct (2026) · Grundpreis 54 €/a · EFB-LP
3,796 €/a · Förderpauschale 19,02 €/a · Messentgelt 1,60 €/Monat (Drehstrom).
2015–2025 sind ebenfalls hinterlegt (2015–2024 nur Doppeltarif, aus
Rechnungen; bis 2020 mit Ökostrompauschale und KWK-Pauschale als Förderpauschale). Mit Doppeltarif kostet der Zähler 2,60 €/Monat (Drehstrom).
Alles zuzüglich 20 % USt.

**Stromkostenzuschüsse** (umsatzsteuerfrei, nach der USt abgezogen):

* Bund (SKZG), 12/2022–2024: der Energiepreis netto über 10 ct/kWh wird bis
  30 ct ersetzt, für höchstens 2.900 kWh/Jahr. Gerechnet wird je Abschnitt mit
  gleichen Preisen.
* Land Vorarlberg, 4/2023–3/2025: 3 ct/kWh.

Die Integration rechnet die Zuschüsse immer ein. Im Python-API lassen sie
sich mit `CustomerSettings(subsidies=False)` abschalten, etwa ohne
Hauptwohnsitz.

Kontrolle: Für Strom Duo Öko+ liefert die Engine 19,41 ct/kWh (Normal) bzw.
17,02 ct/kWh (Sommer) brutto inkl. Netz und Abgaben sowie 158,42 €/a Fixkosten.
Das deckt sich exakt mit dem Preisrechner auf vkw.at.

Alle Werte stehen in `custom_components/gridinsight/tariff_data.yaml`. Jede
Preisänderung ist eine Version mit Stichtag.

## Sensoren

| Sensor | Bedeutung |
|---|---|
| Energiepreis | aktueller Energiepreis (inkl. Öko+), €/kWh brutto |
| Strompreis inkl. Nebenkosten | + Netznutzung, Netzverlust, Förderbeitrag, Elektrizitätsabgabe, €/kWh brutto |
| Stromkosten heute / Monat / Jahr | Verbrauchskosten + anteilige Fixkosten, € brutto |
| Jährliche Fixkosten | Grundpreis Energie + Netz-Grundpreis + Messentgelt + EFB-LP + Förderpauschale |
| Kosten pro Stunde | aktuelle Leistung × Preis inkl. Nebenkosten (Attribut: inkl. Fixkosten) |
| Verbrauchskosten gesamt | laufende Summe, geeignet für das Energie-Dashboard |
| Einspeisevergütung / Erlös heute·Monat·Jahr / pro Stunde / gesamt | PV-Einspeisung |
| Einspeiseerlös Prognose Jahr | bisheriger Erlös + erwartete Einspeisung bis 31.12. (Menge aus dem Vorjahr, sonst Tagesschnitt des Jahres) × Vergütung inkl. Vertragswechsel und Staffel |
| Strombilanz heute / Monat / Jahr | Stromkosten (inkl. anteiliger Fixkosten) minus Einspeiseerlös |

Die Attribute enthalten jeweils die Zerlegung nach Bestandteilen.

**Energie-Dashboard:** Beim Netz unter „Einspeisung“ als Vergütung
„Entität mit aktuellem Preis“ → *Einspeisevergütung* wählen; für den Bezug
entsprechend *Strompreis inkl. Nebenkosten* (Fixkosten sind darin nicht enthalten).

## Dashboard

Die Integration bringt einen eigenen Eintrag **GridInsight** in der
Seitenleiste mit (im Stil von *Power Tree*, hell/dunkel nach HA-Theme):

* **Übersicht** – aktueller Preis und Kosten pro Stunde, Kosten heute/Monat/Jahr,
  Zusammensetzung des Preises (Energie, Netz, Abgaben, USt), Fixkosten,
  Einspeise-Staffel mit Jahresmenge und Preisverlauf heute/morgen.
* **Monate** – Kosten je Monat nach Gruppen und Einspeisevergütung, aus der
  Langzeitstatistik mit den hinterlegten Tarifen nachgerechnet, plus Tabelle
  (6 Monate bis 5 Jahre). Die Gruppen (Energie, Netz, Abgaben, Grundpreise)
  lassen sich per Klick in der Legende aus- und einblenden; „ct je kWh“ zeigt
  die Kosten je bezogener kWh, also die Preisentwicklung unabhängig von der
  Menge. Darunter die **Bilanz** je Monat: Stromkosten nach Zuschuss minus
  Einspeisevergütung. Monate ohne hinterlegten Liefertarif sind mit `*`
  markiert (nur Netz und Abgaben).
* **Verbrauch** – Bezug bzw. Einspeisung in kWh ohne Preise: je Monat eine
  Säule pro Jahr (Jahresvergleich), Verlauf aller Monate, Jahre als Tabelle.
  Monate mit weniger als 80 % der Stundenwerte werden als Datenlücke markiert.
* **Tarife** – Vertragsverlauf mit Stichtagen, **eigene Tarife**, **eigene Preisänderungen**,
  Vergleich aller vkw-Tarife mit dem eigenen Verbrauch (fehlende Börsenmonate
  werden hochgerechnet und gekennzeichnet) und die heutigen Preise je
  Tarifmodell. Eine Preisänderung gilt ab einem Stichtag für einen Tarif mit
  festen Preisen (Arbeitspreis, Nachtstrom, Grundpreis, Rabatt/Bonus mit
  Enddatum); nicht eingetragene Werte werden von den bisherigen Preisen
  übernommen. **Eigene Tarife** (z. B. Angebote anderer Lieferanten) gibt es als
  Fixpreis, Tag/Nacht (nach dem Nachtstrom-Zählwerk) oder dynamisch
  (Börsenpreis + Aufschlag bzw. − Abschlag bei der Einspeisung), jeweils mit
  Grundpreis und Rabatt/Bonus. Sie erscheinen im Tarifvergleich, lassen sich
  später mit Preisänderungen fortschreiben und direkt als Vertrag ab einem
  Datum übernehmen (die Integration lädt dann neu). Beides gespeichert in
  `.storage/gridinsight.<entry>.preise`.
* **Rechnungen** – eigene Strom- und Einspeiserechnungen erfassen, filterbar
  nach Bezug/Einspeisung/Zählergebühr und nach Tarif. Rechnungen über das
  Messentgelt des Einspeisezählers (Art „Zählergebühr“) werden mit dem
  Messpreis des Netzbetreibers für die Tage mit Einspeisevertrag verglichen
  (Einstellung „Einspeisezähler“ muss gesetzt sein). Einzutragen
  sind Zeitraum, kWh (optional Tag/Nacht), Betrag brutto und optional die
  Netto-Summen je Gruppe. Jede Rechnung wird zweimal nachgerechnet:
  * **mit Rechnungsmengen:** prüft die hinterlegten Tarife. Das geht auch für
    Zeiträume ohne Zählerdaten in HA.
  * **aus dem Zähler:** zeigt zusätzlich, ob der Zähler in HA mehr oder
    weniger misst.

  Aufgeklappt zeigt jede Rechnung die Gruppen im Vergleich und die
  berechneten Positionen. Die Rechnungen bleiben nur lokal in HA gespeichert
  (`.storage/gridinsight.<entry>.rechnungen`) und werden mit der Integration
  entfernt.

Das Panel spricht über die WebSocket-Befehle `gridinsight/overview`,
`gridinsight/price_curve`, `gridinsight/months`, `gridinsight/consumption`,
`gridinsight/compare`, `gridinsight/invoices`, `gridinsight/invoice/save`,
`gridinsight/invoice/delete`, `gridinsight/prices`, `gridinsight/price/save`,
`gridinsight/price/delete`, `gridinsight/tariff/save` und
`gridinsight/tariff/delete`. Speichern und Löschen erfordern Admin-Rechte.

## Installation

1. `custom_components/gridinsight` nach `<config>/custom_components/` kopieren, HA neu starten.
2. *Einstellungen → Geräte & Dienste → Integration hinzufügen → GridInsight*.
3. Zähler wählen (z. B. `sensor.stromnetz_hausanschluss_bezug`,
   `sensor.stromnetz_hausanschluss_einspeisung`, Leistung
   `sensor.smart_meter_ts_65a_3_power_real`), Netz und Vertrag angeben.

**Tarifwechsel:** Unter *Konfigurieren → Tarifwechsel Bezug/Einspeisung
hinzufügen* ein neues Produkt mit Stichtag eintragen. Vergangene Zeiträume
werden weiter mit dem alten Vertrag gerechnet.

**Eigene Werte** (PV Öko+, fehlende Flex-Monate, Korrekturen, Tarife mit
Zeitfenstern, Staffeln oder Monatsindex, die das Formular nicht abdeckt):
`gridinsight_tarife.example.yaml` als `<config>/gridinsight_tarife.yaml` ablegen
und anpassen.

## Marktdaten

* EPEX Spot AT (¼-h): `api.energy-charts.info` (Fraunhofer ISE), ohne API-Key.
  Alternativ kann ein vorhandener Spotpreis-Sensor gewählt werden.
* Strom-Flex-Monatspreise: werden von vkw.at/strom-flex gelesen.
* PV-Flex: wird von vkw.at/pv-einspeisetarif-flex gelesen. Der laufende Monat
  ist erst im Folgemonat bekannt und wird bis dahin mit dem Vormonat geschätzt
  (Attribut `geschaetzt`).

## Bisherige Kosten aus der Statistik

Beim ersten Start baut GridInsight die Kosten seit 1.1. des laufenden Jahres aus
der Langzeitstatistik der Zähler auf (Stundenwerte, die laufende Stunde aus den
5-Minuten-Werten). Danach zählt es live weiter. Nach einer Tarifänderung, die
auch in die Vergangenheit wirkt, mit der Aktion `gridinsight.statistik_nachladen`
(optional `ab`) neu aufbauen. Sprünge in der Statistik (z. B. eine auf 0
zurückgesetzte Summe) werden übersprungen und gemeldet.

## Rechnung nachrechnen

**In HA:** Aktion `gridinsight.rechnung_berechnen` (von/bis). Sie rechnet aus der
Langzeitstatistik der Zähler und liefert die Rechnungspositionen.

**Ohne HA:**

```bash
python3 tools/rechnung.py --von 2026-04-01 --bis 2026-09-30 \
  --vertrag 2026-04-01:strom_duo:oeko --kwh 1850 --kwh-sommer 420
```

Mehrere `--vertrag` für Tarifwechsel; `--csv` für ¼-h-Werte, `--json` für
maschinenlesbare Ausgabe. `--kwh` ist die Menge im Normaltarif, `--kwh-sommer`
die im Sommer-Niedertarif (10–16 Uhr, April–September).

Für TagNacht: `--kwh` = Tagstrom, `--kwh-nacht` = Nachtstrom, `--netztarif dt`.

Gerundet wird wie auf der Rechnung:

* Jede Position wird kaufmännisch auf den Cent gerundet: Tag/Nacht, Öko+,
  Rabatte, EAG Netznutzung/Netzverlust, je Preisstand.
* Die USt wird getrennt für Energie (Lieferant) und Netz + Abgaben
  (Netzbetreiber) berechnet; bei mbs als eine Zeile.

Als Tests nachgerechnet (`tests/test_tariff.py`), jeweils auf den Cent:

* vkw Juni 2026, brutto 124,20 €.
* vkw November 2025 bis März 2026, alle Gruppen.
* mbs April–August 2024, mit beiden Zuschüssen in zwei Preisabschnitten.
* mbs Dezember 2024, brutto 220,55 €.
* mbs März 2025.
* mbs Privat 24, Jahresrechnungen 2016/17 bis 2018/19 auf den Cent; 2015/16 und
  2019/20 bis 0,41 €, weil mbs in Schaltjahren die Tagespreise für 365 Tage verrechnete.

vkw teilt bei der Energie Tag und Nacht etwas anders auf als der
Netzbetreiber. Rechnet man nur mit den Netz-Zählwerken, liegt die Energie
höchstens etwa 1 € pro Monat daneben.

## Offene Punkte

* **2027:** Neue Netztarifstruktur (SNE-G-V). Die Elektrizitätsabgabe steigt
  wieder auf 1,5 ct, die Erneuerbaren-Förderungen sollen ausgesetzt werden. Das
  Preisblatt 2027 ist noch nicht veröffentlicht, deshalb gelten ab 1.1.2027
  vorerst die Werte von 2026 weiter.
* Strom-Flex-Börsenpreise Jänner–Juni 2026 sind nicht veröffentlicht. Sie
  werden von der Rechnung übernommen.
* Strom Dynamisch: Ob für Bestandskunden bis 31.5.2027 ebenfalls 1,20 ct gilt,
  ist nicht belegt. Aktuell sind 1,24 ct hinterlegt.

## Tests

```bash
pip install pytest-homeassistant-custom-component
pytest
```

Vorschau des Panels ohne Home Assistant:

```bash
GI_WRITE_HARNESS=1 pytest tests/ha/test_panel_api.py   # Testdaten erzeugen
python3 -m http.server 8766                             # im Repo-Verzeichnis
# http://localhost:8766/tests/harness/index.html  (#light für helles Theme)
```

## Releases

Bei jedem Push auf `main` laufen die Tests (GitHub Actions). Ist die `version`
in `custom_components/gridinsight/manifest.json` neu, entsteht automatisch der
Tag `vX.Y.Z` mit GitHub-Release, und HACS zeigt das Update an. Für ein neues
Release also nur die Version im Manifest erhöhen.
