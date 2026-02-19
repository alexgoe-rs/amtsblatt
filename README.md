# PDF → n8n → Bericht Webapp

Kleine Webapp, die eine PDF annimmt, an einen n8n-Webhook sendet und den erzeugten Bericht wieder zum Download bereitstellt.

## Voraussetzungen

- Python 3.10+
- laufender n8n Workflow mit Webhook-Trigger

## Erwartetes n8n Response-Format

Der Webhook sollte JSON zurückgeben mit **einem** dieser Felder:

- `reportBase64`: Base64-kodierter PDF-Inhalt
- `reportUrl`: URL, unter der die erzeugte PDF abgerufen werden kann

Optional:

- `reportFilename`: Dateiname für den Download

## Start

```bash
cp .env.example .env
# .env anpassen (N8N_WEBHOOK_URL setzen)
python3 app.py
```


Beispiel für deine lokale n8n-Instanz:

```env
N8N_WEBHOOK_URL=http://localhost:5678/form-test/82848bc4-5ea2-4e5a-8bb6-3c09b94a8c5d
```

Dann im Browser öffnen:

- `http://localhost:8080`

## Sicherheit / Hinweise

- Upload-Limit per `MAX_UPLOAD_SIZE`.
- Datei-Uploads werden lokal in `uploads/` abgelegt.
- Berichte werden lokal in `reports/` abgelegt.
- `REPORT_MAP` liegt nur im RAM; nach Neustart sind alte Download-Tokens ungültig.
