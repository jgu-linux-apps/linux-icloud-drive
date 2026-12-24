"""Polish when the system language is Polish, otherwise English."""
import os


def _language():
    for var in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        if os.environ.get(var):
            return os.environ[var].split(":")[0].lower()
    return "en"


PL = {
    "Connected": "Połączono",
    "View only: nothing in iCloud will change": "Tylko podgląd: nic w iCloud się nie zmieni",
    "Connecting…": "Łączenie…",
    "No connection to iCloud": "Brak połączenia z iCloud",
    "Trying again every minute": "Kolejna próba co minutę",
    "Disconnected": "Rozłączono",
    "The folder is empty until you connect": "Folder jest pusty, dopóki się nie połączysz",
    "Something went wrong": "Coś poszło nie tak",
    "Open the iCloud Drive folder": "Otwórz folder iCloud Drive",
    "Connect": "Połącz",
    "Disconnect": "Rozłącz",
    "Folder": "Folder",
    "Change…": "Zmień…",
    "Choose where to put the “iCloud Drive” folder": "Wybierz, gdzie umieścić folder „iCloud Drive”",
    "Connect after logging in to the computer": "Łącz po zalogowaniu do systemu",
    "Downloaded files": "Pamięć podręczna",
    "%s of %d GB used": "%s z %d GB",
    "Limit (GB)": "Limit (GB)",
    "Clear": "Wyczyść",
    "Apple account": "Konto Apple",
    "Signed in on %s. Apple usually asks again after about 30 days.":
        "Zalogowano %s. Apple zwykle prosi o ponowne logowanie po ok. 30 dniach.",
    "Sign out": "Wyloguj",
    "Sign out?": "Wylogować?",
    "The folder will be disconnected, and the saved password and downloaded copies will be removed from this computer. "
    "Your files in iCloud stay as they are.":
        "Folder zostanie rozłączony, a zapisane hasło i pobrane kopie znikną z tego komputera. Pliki w iCloud zostaną bez zmian.",
    "Cancel": "Anuluj",
    "Sign in with your Apple Account": "Zaloguj się do konta Apple",
    "Apple ID": "Apple ID",
    "Password": "Hasło",
    "Remember the password in the system keyring": "Zapamiętaj hasło w pęku kluczy systemu",
    "Sign in": "Zaloguj",
    "The password goes only to Apple. The app never sends it by itself, only when you click Sign in.":
        "Hasło trafia tylko do Apple. Aplikacja nigdy nie wysyła go sama, tylko po kliknięciu „Zaloguj”.",
    "Enter the code from your iPhone": "Wpisz kod z iPhone’a",
    "6-digit code": "Kod (6 cyfr)",
    "Continue": "Dalej",
    "Allow the sign-in on your iPhone first, then type the code it shows.":
        "Najpierw zezwól na logowanie na iPhonie, potem wpisz pokazany kod.",
    "Please sign in again: the previous session has expired.": "Zaloguj się ponownie: poprzednia sesja wygasła.",
    "Apple rejected the sign-in. Usually this means a typo in the Apple ID or password: check them with the eye button.":
        "Apple odrzuciło logowanie. Zwykle to literówka w Apple ID lub haśle: sprawdź je przyciskiem z okiem.",
    "Apple rejected the sign-in twice. More tries could lock the account, so it is better to wait %d min.":
        "Apple dwa razy odrzuciło logowanie. Kolejne próby mogą zablokować konto, więc lepiej poczekać %d min.",
    "Try anyway?": "Spróbować mimo to?",
    "Try anyway": "Spróbuj mimo to",
    "Wait": "Poczekam",
    "Apple has just rejected two sign-ins. After several in a row it may lock the account until you unlock it at iforgot.apple.com.":
        "Apple właśnie odrzuciło dwa logowania. Po kilku z rzędu może zablokować konto, dopóki nie odblokujesz go na iforgot.apple.com.",
    "Use the sign-in from Linux iCloud Photos": "Użyj logowania z Linux iCloud Photos",
    "No password or code needed. The Photos app stays signed in.": "Bez hasła i kodu. Aplikacja Photos zostaje zalogowana.",
    "The sign-in of Linux iCloud Photos is no longer valid. Sign in there first, or use the password here.":
        "Logowanie w Linux iCloud Photos już wygasło. Zaloguj się najpierw tam albo użyj hasła tutaj.",
    "Signed in through Linux iCloud Photos": "Zalogowano przez Linux iCloud Photos",
    "Apple has locked the account. Unlock it at iforgot.apple.com.": "Apple zablokowało konto. Odblokuj je na iforgot.apple.com.",
    "Apple is not answering right now. The password was not rejected. Try again later.":
        "Apple teraz nie odpowiada. Hasło nie zostało odrzucone. Spróbuj później.",
    "The sign-in did not finish. Try again later.": "Logowanie nie zostało dokończone. Spróbuj później.",
    "Wrong code. Check it and type it again.": "Błędny kod. Sprawdź go i wpisz ponownie.",
    "The folder already contains files. Move them elsewhere or choose another place.":
        "W tym folderze są już pliki. Przenieś je gdzie indziej albo wybierz inne miejsce.",
    "Another drive is connected in this folder. Choose another place.":
        "W tym folderze jest podłączony inny dysk. Wybierz inne miejsce.",
    "The folder could not be connected.": "Nie udało się podłączyć folderu.",
    "iCloud Drive could not be opened.": "Nie udało się otworzyć iCloud Drive.",
    "Unexpected error. Try connecting again.": "Nieoczekiwany błąd. Spróbuj połączyć się ponownie.",
    "Open folder": "Otwórz folder",
    "Refresh file list": "Odśwież listę plików",
    "Settings…": "Ustawienia…",
    "Quit": "Zakończ",
    "Quit (disconnects the folder)": "Zakończ (rozłącza folder)",
    "About": "O aplikacji",
    "Aurora look": "Wygląd Aurora",
    "Main menu": "Menu główne",
    "Connected, view only": "Połączono, tylko podgląd",
    "Sign-in needed": "Potrzebne logowanie",
    "iCloud Drive: please sign in again": "iCloud Drive: zaloguj się ponownie",
    "Apple ended the session. The folder will work again after you sign in.":
        "Apple zakończyło sesję. Folder zadziała znowu po zalogowaniu.",
    "Unofficial app, not affiliated with Apple Inc. View only.": "Aplikacja nieoficjalna, niezwiązana z Apple Inc. Tylko podgląd.",
}
POLISH = _language().startswith("pl")


def _(text):
    return PL.get(text, text) if POLISH else text
