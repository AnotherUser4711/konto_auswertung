# Antigravity CLI (`agy`): Snap-Update vs. offizieller Installer

## Ausgangslage

- Aktuell installiertes Snap-Paket: **`antigravity-cli` 1.5.30** (Snap-Revision 29)
- Neueste Version im Snapcraft-Kanal `latest/stable`: **1.5.30**
- Deshalb meldet `sudo snap refresh antigravity-cli` aktuell, dass keine Updates verfügbar sind.
- Das Snap-Paket wird von der Community gepflegt und hinkt den offiziellen Releases (z. B. **1.5.32**) teilweise hinterher.

## Optionen

### Option 1: Beim Snap bleiben und warten

Mit folgendem Befehl lässt sich später prüfen, ob im Kanal `latest/stable` eine neuere Revision veröffentlicht wurde:

```bash
snap info antigravity-cli
```

Sobald eine neue Version verfügbar ist, erfolgt das Update wie gewohnt über:

```bash
sudo snap refresh antigravity-cli
```

### Option 2: Auf den offiziellen Installer wechseln

Der offizielle Installer erhält Updates direkt und unterstützt `agy update`.

1. *(Optional)* Bestehende Konfiguration und Gesprächsverlauf vor dem Entfernen des Snaps sichern bzw. übernehmen.
   Das Snap speichert Daten unter `~/snap/antigravity-cli/common/.gemini/antigravity-cli/`, die native Installation nutzt `~/.gemini/antigravity-cli/`:

   ```bash
   mkdir -p ~/.gemini
   cp -a ~/snap/antigravity-cli/common/.gemini/antigravity-cli ~/.gemini/
   ```

2. Snap entfernen (damit nicht zwei `agy`-Binaries im `PATH` liegen) und offiziellen Installer ausführen:

   ```bash
   sudo snap remove antigravity-cli
   curl -fsSL https://antigravity.google/cli/install.sh | bash
   ```

3. Zukünftige Updates jederzeit direkt über die CLI einspielen:

   ```bash
   agy update
   ```
