# Cosa cambia

Le versioni sono i tag della repo. Qui trovi soprattutto ciò che cambia nel comportamento: regole, valori di partenza e cose da fare quando aggiorni.

## 0.3.1

- L'installazione non si ferma più se manca `ufw`.
- I messaggi nel terminale sono in inglese se il sistema non è in italiano.
- Le 22 fonti di partenza hanno il nome tradotto nella lingua della pagina. Quelli che hai cambiato tu restano come sono.
- Traduzioni inglese, cinese e russa riviste.
- Il README principale è in inglese, quello italiano è `README.it.md`.

## 0.3.0

- **Scelta un po' a sorte.** Tanti Custode con le stesse fonti sceglievano tutti gli stessi archivi. Ora ognuno ha il suo sorteggio: con **Più rari** le copie uniche restano sempre davanti, e chi ha più persone in attesa esce più spesso. L'ordine delle proposte può cambiare; gli archivi già presi no.
- **Uscita in giorni diversi.** Quando un archivio è al sicuro, ogni Custode tira a sorte a ogni lettura se tocca a lui lasciarlo. Con tante copie in più bastano di solito pochi giorni; se sono appena sufficienti, può volerci qualche settimana. Così non lo lasciano tutti insieme, facendolo tornare raro.
- **Letture sparse.** Ogni lettura ritarda a caso fino a mezz'ora. Se SciOp non risponde, l'attesa raddoppia a ogni tentativo, fino a metà del tempo tra due letture, più altrettanto a caso.

## 0.2.0

- La pagina è in italiano, inglese, cinese e russo. La prima volta segue la lingua del browser, poi quella che scegli in alto. Anche gli avvisi sul telefono si possono cambiare, da **Lingua degli avvisi**: in partenza sono in italiano.
- Per aggiornare basta `sudo custode-aggiorna`: installa l'ultima versione, controlla che funzioni e, se non parte, rimette quella di prima. Regole e valori di partenza non cambiano.
- Per arrivare a questa versione dalla 0.1.0 serve ancora `git pull` e `sudo sh installa.sh`, un'ultima volta.
- La disinstallazione toglie anche i comandi `custode-chiave` e `custode-aggiorna`.

## 0.1.0

La prima versione numerata.

### Cosa fa

- Legge 7 siti, propone i torrent rimasti con poche copie, li scarica e li condivide.
- Si comanda da una pagina nella rete di casa. Guardare è libero, ogni modifica chiede la password.
- VPN WireGuard facoltativa: se cade, i torrent si fermano. Con `letture_solo_vpn = si` si fermano anche siti e avvisi.
- Controlla il disco, rilegge i file custoditi e copia lo storico ogni notte.
- Dopo uno stacco di corrente rimette da solo i torrent che Transmission ha dimenticato.

### Valori di partenza

- Raro: da 1 a 3 copie complete, per almeno 3 letture su circa 24 ore. Una lettura ogni 6 ore.
- Al sicuro: almeno 14 giorni di custodia e almeno altre 5 copie per 7 giorni, confermate da almeno due tracker, o dall'unico che risponde.
- Spazio: fino a 200 GB, 50 GB sempre liberi, 80 GB al massimo per archivio.
- File riletti un giorno dopo il download, poi ogni 30 giorni. Si comincia solo di notte (dalle 3 alle 6), uno alla volta.
- Controllo della porta: acceso senza VPN, spento con la VPN.
- Modalità automatica spenta: non scarica niente senza il tuo sì.

### Se usavi il codice prima di questa versione

- Rilancia `sudo sh installa.sh`: aggiunge da solo la sezione `[casa]` a `custode.conf`. Password, storico e archivi restano.
- Gli archivi già completi vengono riletti tutti una volta, uno alla volta, a partire dalla prima notte.
- Un archivio può restare più a lungo di prima, perché adesso serve la conferma dei tracker.
