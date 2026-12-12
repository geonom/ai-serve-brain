"""German for the refusals the owner sees in the dashboard (ai-serve's settings format sends them as errors_i18n).
English is the source; a message missing here stays English."""
DE = {
    "choose Nextcloud or a folder on this computer": "wähle Nextcloud oder einen Ordner auf diesem Rechner",
    "German or English": "Deutsch oder Englisch",
    "give your Nextcloud's address starting with https:// (http only for this computer)":
        "gib die Adresse deiner Nextcloud mit https:// an (http nur für diesen Rechner)",
    "only the address, without user name, password or ?...": "nur die Adresse, ohne Benutzername, Passwort oder ?...",
    "give your Nextcloud user name": "gib deinen Nextcloud-Benutzernamen an",
    "give an app password (Nextcloud: Settings -> Security -> Create new app password)":
        "gib ein App-Passwort an (Nextcloud: Einstellungen -> Sicherheit -> Neues App-Passwort erstellen)",
    "a folder name like ai-serve-brain or Notes/brain (no hidden folders, no ..)":
        "ein Ordnername wie ai-serve-brain oder Notizen/brain (keine versteckten Ordner, kein ..)",
    "Nextcloud refused the login (user name or app password)":
        "Nextcloud hat die Anmeldung abgelehnt (Benutzername oder App-Passwort)",
    "give the folder's full path (e.g. /home/you/Documents)": "gib den vollständigen Pfad des Ordners an (z. B. /home/du/Dokumente)",
    "there is no folder at this path": "unter diesem Pfad gibt es keinen Ordner",
    "a system folder can't be opened": "ein Systemordner geht nicht",
    "the whole home folder can't be opened -- pick a folder inside it, e.g. Documents":
        "der ganze Benutzerordner geht nicht – wähle einen Ordner darin, z. B. Dokumente",
    "hidden folders (names starting with a dot) can't be opened":
        "versteckte Ordner (Namen mit Punkt am Anfang) gehen nicht",
}


def de(message: str) -> str:
    if message.startswith("Nextcloud can't be reached"):
        return "Nextcloud ist nicht erreichbar" + message[len("Nextcloud can't be reached"):]
    if message.startswith("Nextcloud answered"):
        return "Nextcloud antwortete" + message[len("Nextcloud answered"):]
    return DE.get(message, message)
