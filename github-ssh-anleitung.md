# Anleitung: GitHub-Push per SSH unter Ubuntu einrichten

Diese Dokumentation fasst alle Schritte zusammen, die notwendig waren, um `git push` für das Repository `konto_auswertung` (`AnotherUser4711/konto_auswertung`) unter Ubuntu 26.04.1 LTS einzurichten und ein Hängen des SSH-Agenten zu beheben.

---

## 1. Ausgangssituation

Beim ersten Push über HTTPS trat folgender Fehler auf:

```text
remote: Invalid username or token. Password authentication is not supported for Git operations.
fatal: Authentication failed for 'https://github.com/AnotherUser4711/konto_auswertung.git/'
```

**Ursache:** GitHub unterstützt bei HTTPS-Git-Operationen kein normales Kontopasswort mehr (erforderlich wäre entweder ein Personal Access Token oder SSH). Gewählt wurde die Einrichtung per **SSH**.

---

## 2. Schritt-für-Schritt-Einrichtung

### Schritt 1: SSH-Schlüsselpaar erstellen
Falls noch kein Schlüssel vorhanden ist, ein ED25519-Schlüsselpaar erzeugen (optional mit Passphrase):

```bash
ssh-keygen -t ed25519
```

Dadurch werden zwei Dateien angelegt:
- `~/.ssh/id_ed25519` (privater Schlüssel – **niemals** weitergeben)
- `~/.ssh/id_ed25519.pub` (öffentlicher Schlüssel)

Den öffentlichen Schlüssel anzeigen und kopieren:

```bash
cat ~/.ssh/id_ed25519.pub
```

### Schritt 2: Öffentlichen Schlüssel auf GitHub hinterlegen
1. Auf GitHub anmelden.
2. Navigieren zu: **Settings → SSH and GPG keys → New SSH key**.
3. Einen Titel vergeben (z. B. `Ubuntu-Desktop`) und den Inhalt von `~/.ssh/id_ed25519.pub` einfügen.
4. Mit **Add SSH key** speichern.

### Schritt 3: Git-Remote von HTTPS auf SSH umstellen
Im Projektverzeichnis `/home/install/dev/konto_auswertung`:

```bash
git remote set-url origin git@github.com:AnotherUser4711/konto_auswertung.git
```

Prüfen mit:

```bash
git remote -v
```

Beim ersten Verbindungsaufbau fragt `ssh` nach der Bestätigung des GitHub-Host-Keys (`Are you sure you want to continue connecting?`). Mit `yes` bestätigen – der Schlüssel wird in `~/.ssh/known_hosts` gespeichert.

---

## 3. Fehlerbehebung: `git push` hängt nach `known_hosts`

### Diagnose
Nach der Umstellung auf SSH blieb `git push -u origin main` nach der `known_hosts`-Meldung ohne Ausgabe hängen. Die detaillierte Prüfung mit:

```bash
ssh -vT git@github.com
```

zeigte als letzte Zeile:

```text
debug1: Offering public key: /home/install/.ssh/id_ed25519 ED25519 ... agent
debug1: Server accepts key: /home/install/.ssh/id_ed25519 ED25519 ... agent
```

**Ursache:** GitHub hat den Schlüssel akzeptiert, aber der lokale Ubuntu-SSH-Agent (`agent`, z. B. Desktop-Keyring) blockierte bei der Signatur bzw. bei der Passphrase-Abfrage.

### Gegenprobe ohne SSH-Agent
```bash
SSH_AUTH_SOCK="" ssh -T git@github.com
```

Ergebnis: Das Terminal fragte direkt nach der Passphrase (`Enter passphrase for key '/home/install/.ssh/id_ed25519':`) und meldete anschließend:

```text
Hi AnotherUser4711! You've successfully authenticated, but GitHub does not provide shell access.
```

---

## 4. Dauerhafte Konfiguration (`~/.ssh/config`)

Damit `SSH_AUTH_SOCK=""` nicht bei jedem Git-Befehl nötig ist, wird der SSH-Agent für GitHub in `~/.ssh/config` deaktiviert:

```bash
cat <<'EOF' >> ~/.ssh/config
Host github.com
  IdentityFile ~/.ssh/id_ed25519
  IdentityAgent none
EOF
chmod 600 ~/.ssh/config
```

*(Die Berechtigung `600` ist wichtig, da `ssh` unsichere Dateirechte auf `~/.ssh/config` ablehnt.)*

---

## 5. Repository hochladen (`git push`)

Anschließend funktioniert der Upload direkt über:

```bash
git push -u origin main
```

Dabei wird im Terminal die Passphrase des Schlüssels `~/.ssh/id_ed25519` abgefragt.

> **Datenschutz-Hinweis:** Über `.gitignore` sind `data/` und `output/` ausgeschlossen, sodass lokale Kontoauszüge, bereinigte CSV/Excel-Dateien und manuelle Bargeld-Listen beim Push **nicht** auf GitHub hochgeladen werden.
