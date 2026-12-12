Energy Control V0.2
Alle Dateien entpacken und im bestehenden GitHub-Repository ersetzen.
Einstellungen bleiben unter ec01 gespeichert. Quartalstarife sind Testwerte bis zur Eingabe bestätigter Werte. Keine Gerätesteuerung.
Tibber: Oberfläche erwartet GET ./api/prices mit JSON-Array aus startsAt (ISO-Zeitstempel), total (EUR/kWh), optional energy. Nur lückenlose Viertelstundenwerte. Der lokale Server und die authentifizierte Tibber-Anbindung sind noch nicht implementiert. Keine Tokens auf GitHub speichern.
Planung verwendet simulierte Last und PV, gleiche Start-/Endladung und keine Batterieeinspeisung. Begründungen sind heuristische Beschreibungen, keine mathematischen Nachweise. Basispreis ist kein reiner Börsenpreis. Bei Live-Preisen Tarifkorrektur nur aktivieren, wenn sie nicht bereits enthalten ist.

V0.3: Manuelle Tageswerte nach Werktag/Wochenende, manuelle Solarprognose, geplante Speicherreserve. Keine Live-Daten.
