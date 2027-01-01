# Lastcopy

<picture><source media="(prefers-color-scheme: dark)" srcset="images/it/header-dark.svg"><img src="images/it/header.svg" alt="Lastcopy: tiene in vita archivi pubblici rari, da un disco di casa"></picture>

[![tests](https://github.com/thousandflowers/lastcopy/actions/workflows/tests.yml/badge.svg)](https://github.com/thousandflowers/lastcopy/actions/workflows/tests.yml) [English](README.md)

Lastcopy tiene in vita archivi pubblici che rischiano di sparire. Cerca i torrent rimasti con pochissime copie complete, li scarica su un disco di casa e li condivide finché servono.

**Serve Linux, sempre acceso:** un Raspberry Pi, un NAS o un piccolo server, con Debian 13 o [Docker](#con-docker). Non gira su Mac o Windows: da lì si apre solo la pagina.

È scritto in Python, senza librerie da installare. Si comanda da una pagina web visibile solo nella rete di casa.

La pagina è in italiano, inglese, cinese e russo. I messaggi nel terminale sono in italiano o in inglese. Il codice e i nomi nel file di configurazione sono in inglese. Segnalazioni e modifiche sono benvenute, anche in italiano: vedi [CONTRIBUTING.md](CONTRIBUTING.md).

Non scarica niente senza il tuo sì, a meno che tu non accenda **Fai da solo**.

Vai subito a: [installazione](#installazione), [Docker](#con-docker), [aggiornare](#aggiornare), [se qualcosa non va](#se-qualcosa-non-va).

> **Progetto giovane.** Gira su un solo Raspberry Pi 3B dal 26 dicembre 2026, più le prove in macchine virtuali e in Docker. È [scritto con l'AI](#fatto-con-lai). Non farne l'unico posto dove tieni qualcosa.

> **Prima di iniziare.** Chi condivide un torrent ne risponde. Lastcopy non può controllare le licenze: accendi solo fonti con contenuti che hai il diritto di condividere. Chi partecipa vede il tuo indirizzo IP, come con ogni torrent, a meno di [usare una VPN](docs/it/network.md#usare-una-vpn).

<picture><source media="(prefers-color-scheme: dark)" srcset="images/it/page-dark.png"><img src="images/it/page.png" alt="La pagina di Lastcopy con 335 archivi: cosa aspetta da te, lo spazio usato e le copie complete di ogni archivio"></picture>

## Perché non condividere e basta da SciOp?

Si può, e aiuta: apri [SciOp](https://sciop.net), prendi un torrent e lascialo acceso. Lastcopy fa tre cose in più:

1. **Sceglie ciò che è raro.** Guarda nel tempo quante copie complete ci sono e va dove ne restano poche, non dove sono già tutti.
2. **Se ne va quando non serve più.** Quando un archivio è al sicuro propone di lasciarlo, e lo spazio passa a un altro.
3. **Tanti Lastcopy si dividono il lavoro, senza un server in mezzo.** Ognuno tira a sorte per conto suo, sia per scegliere sia per lasciare: così non prendono tutti lo stesso archivio e non lo lasciano tutti lo stesso giorno.

Se vuoi scegliere ogni torrent a mano, basta un normale programma per torrent.

<picture><source media="(prefers-color-scheme: dark)" srcset="images/it/together-dark.svg"><img src="images/it/together.svg" alt="Sei Lastcopy e sei archivi con una sola copia: se tutti prendessero lo stesso, cinque resterebbero a rischio. Tirando a sorte, quattro sono più al sicuro"></picture>

## Cosa non fa

- Non prende niente da fonti spente o bloccate.
- Non scende sotto lo spazio da lasciare libero (50 GB in partenza): se manca posto, ferma i download.
- Non lavora su un disco che non sta bene: se è staccato o in sola lettura ferma tutto, se il sistema ha segnato errori ti avvisa.
- Non scarica se i dati sulle copie sono vecchi.
- Da solo toglie al massimo un archivio completo al giorno, e mai se ci sono meno di altre 3 copie complete. I download mai finiti possono andarsene tutti insieme.

I torrent con zero copie complete li mostra, ma non li prende: non c'è nessuno da cui scaricarli per intero.

Non prende mai, da nessuna fonte, Common Voice e MS-Celeb-1M, la cui licenza [vieta di darlo ad altri](https://arxiv.org/abs/2108.02922).

Alcuni dataset sono fatti di volti e video di persone riconoscibili. Quelli in [questo elenco](people.json) non vengono mai proposti né scaricati da soli: oggi VGGFace2, i volti dei detenuti dell'Illinois, Duke MTMC e 80 Million Tiny Images. Hanno un elenco a parte nella pagina. La prima volta che ne scegli uno, Lastcopy ti dice cosa c'è dentro, chi l'ha ritirato se qualcuno l'ha fatto, e dove è scritto. Poi decidi tu.

Li riconosce tutti dal nome, dal codice del torrent (hash) o dai nomi dei file dentro. **Con i link magnet c'è un limite:** i file dentro non si vedono prima del download, quindi una copia con un altro nome e un altro codice può passare.

Lascia fuori i torrent di SciOp fatti solo per BitTorrent v2, perché Transmission non li apre. Quelli sia v1 sia v2 funzionano.

## Installazione

Servono:

- un Linux con systemd e `apt`, con `git`, Python 3 e Transmission 4: Debian 13, o un Raspberry Pi OS basato su quello. Debian 12 ha Transmission 3, che non va bene: lì usa [Docker](#con-docker);
- un disco sempre montato sotto `/srv`, `/mnt` o `/media`. Lastcopy lo cerca in `/srv/storage`, ma si può cambiare. `findmnt /srv/storage` dice se c'è.

`ufw` non è necessario. Se c'è, lo script aggiunge la regola che fa aprire la pagina dalla rete di casa. Non accende il firewall.

Non è ancora stato provato su computer veri diversi da un Raspberry Pi 3B: se lo provi, [raccontami com'è andata](https://github.com/thousandflowers/lastcopy/issues).

### Quanto consuma

Misurato su un Raspberry Pi 3B (1 GB di RAM) mentre condivide 335 archivi, 200 GB in tutto: 5 grandi e 330 articoli scientifici.

- **Lastcopy:** circa 45 MB di memoria, di cui 10 in swap, e circa l'1% di un core su quattro.
- **Transmission:** circa 100 MB di memoria, metà in swap, e circa il 4% di un core. Mentre scaricava a 2,5 MB/s, con 5 archivi, era il 20%.

Con così tanti archivi, su quel Raspberry la pagina si apre in 2 o 3 secondi.

Più di così non può prendere: 240 MB per Transmission e 96 MB per Lastcopy. Servono quindi circa 350 MB di RAM liberi. Tutti e due lasciano la precedenza agli altri programmi.

### Come si installa

Sul Raspberry:

```sh
git clone https://github.com/thousandflowers/lastcopy.git
cd lastcopy
sudo sh install.sh
```

Lo script trova da solo l'indirizzo del computer e la sua rete, e li scrive in `/etc/lastcopy/lastcopy.conf`. Se il disco è altrove o vuoi cambiare qualcosa, modifica la sezione `[home]` con `sudo nano /etc/lastcopy/lastcopy.conf` e rilancialo:

| Voce | Cosa decide |
|---|---|
| `address`, `port` | Dove si apre la pagina |
| `network` | Chi può aprirla. Vale anche per la regola del firewall |
| `disk` | Dove è montato il disco |
| `torrent_port` | La porta su cui arrivano gli altri |
| `vpn`, `vpn_dns`, `readings_vpn_only` | Facoltativi, vedi [Usare una VPN](docs/it/network.md#usare-una-vpn) |

Lo script crea l'utente `lastcopy`, chiede quale programma torrent usare, genera la password e avvia i servizi.

**Se usi già Transmission:** il tuo non viene toccato. Lastcopy ne avvia uno suo, separato, con le sue impostazioni e la sua porta. Se non ce l'hai, lo script installa il pacchetto e blocca il suo servizio `transmission-daemon`, che altrimenti partirebbe per conto suo.

Per leggere la password della pagina:

```sh
sudo grep password /etc/lastcopy/secrets.conf
```

Infine apri l'indirizzo che lo script stampa alla fine. La pagina chiede come scegliere: uno di questi cinque modi. Sceglie sempre tra archivi con poche copie rimaste, e a ogni persona ne toccano di diversi:

- **Misto** (di partenza): uno alla volta da ognuno dei tre successivi.
- **Difficili da rifare:** archivi scelti a mano, ognuno con il perché, chi l'ha scelto e lo studio, se c'è. [Puoi proporne uno](CONTRIBUTING.md).
- **Utili alla ricerca:** molti studi li citano, ma restano poche copie. Con il link allo studio.
- **Più rari:** i più vicini all'ultima copia.
- **Argomenti di interesse:** solo gli argomenti che spunti, prima i più rari.

Parte da 22 fonti scelte tra clima, scienza, storia e dati pubblici. Se scegli **Argomenti di interesse**, usa solo le fonti sugli argomenti che scegli, e aggiunge quelle nuove quando compaiono. Le fonti segnate come sensibili non si accendono mai da sole, e da LinuxTracker ne prende al massimo 40, per non sovraccaricare il sito.

<picture><source media="(prefers-color-scheme: dark)" srcset="images/it/first-dark.png"><img src="images/it/first.png" alt="La prima schermata: quattro modi di scegliere, oppure gli argomenti che ti interessano"></picture>

Scegli quanto spazio dare e premi **Avvia**. Le prime proposte arrivano dopo circa un giorno di letture, e ognuna aspetta il tuo sì.

### Il tuo programma torrent (sperimentale)

Alla prima installazione lo script chiede: **Preparalo tu** (la scelta normale) o **Collego la mia app**. Con la seconda non installa Transmission, e colleghi il tuo programma dalla pagina, alla voce **Programma torrent**.

- Funziona con Transmission 4 e qBittorrent 5, o più recenti. Il programma deve poter scrivere nella cartella di Lastcopy.
- Lastcopy tocca solo i suoi torrent, mai i tuoi, e mai le impostazioni del tuo programma.
- Lì la VPN e i limiti di velocità di Lastcopy non valgono: valgono quelli del tuo programma.
- Puoi cambiare idea dalla pagina, ma solo quando non custodisce archivi.
- È nuovo, quindi consideralo sperimentale: provato su Debian 13 con Transmission 4.1 e qBittorrent 5.1, sulla stessa macchina di Lastcopy.

Per far scrivere il tuo programma, Lastcopy apre la sua cartella a tutti gli utenti della macchina: possono aggiungere file e modificare le copie fatte da Lastcopy, non cancellare i file degli altri. I tuoi file tengono i loro permessi.

### Con Docker

Per un NAS, o qualsiasi Linux con Docker. Non funziona con Docker Desktop per Mac e Windows, perché usa la rete del computer.

1. Scarica [compose.yaml](compose.yaml) in una cartella vuota.
2. Aprilo e scrivi dov'è il tuo disco, il tuo utente (`id` mostra i numeri) e il fuso orario.
3. Avvialo: `docker compose up -d`
4. Leggi l'indirizzo della pagina: `docker logs lastcopy`
5. Leggi la password: `sudo grep password config/secrets.conf`

Le impostazioni sono in `config/lastcopy.conf`, accanto a `compose.yaml`. Cosa cambia rispetto all'installazione normale:

- **Aggiornare:** `docker compose pull && docker compose up -d --wait`. Finisce con un errore se la pagina non risponde. Non torna indietro da solo: per farlo, scrivi la versione precedente al posto di `latest`, con la `v`: per esempio `v0.7.2`.
- **Sta bene?** `docker ps` dice `healthy` quando la pagina risponde. Docker lo mostra e basta: non riavvia un contenitore per questo.
- **Riavviare:** dove qui c'è scritto `systemctl restart lastcopy`, usa `docker restart lastcopy`. Fallo anche dopo aver staccato e riattaccato il disco.
- **File che hai già:** aggiungi a `compose.yaml` una riga per ogni disco, per esempio `- /percorso/del/disco:/disks/foto:ro`. `ro` significa che si può solo leggere.
- **Account Academic Torrents:** `docker exec -it lastcopy lastcopy-key`
- **VPN:** usa [compose-vpn.yaml](compose-vpn.yaml) al posto dell'altro, vedi [Con una VPN in Docker](docs/it/network.md#con-una-vpn-in-docker).
- **Firewall:** non viene toccato. Se ne hai uno, apri la porta 8100 solo alla rete di casa.
- **Provato su:** una macchina virtuale ARM. Non ancora su un NAS vero.

### Le prime cose da guardare

1. **Spazio**, in fondo alla pagina. In partenza Lastcopy usa fino a 200 GB, ne lascia sempre liberi 50 e prende archivi fino a 80 GB l'uno. Con un disco da 100 GB puoi mettere 40, 20 e 20.
2. **Fonti.** Guarda quali sono accese, spegni quelle che non vuoi condividere e accendine altre: sono tutte nello stesso elenco.

### Aggiornare

```sh
sudo lastcopy-update
```

Scarica l'ultima versione, la installa e controlla che funzioni. Se non parte, rimette da solo quella di prima. Configurazione, password e archivi restano. Cosa cambia è scritto in [CHANGELOG.md](CHANGELOG.md).

### Facoltativo

- **Account Academic Torrents:** `sudo lastcopy-key` chiede la chiave API, la prova e la salva. I torrent custoditi risultano così ospitati dal tuo account.
- **Avvisi sul telefono:** in `/etc/lastcopy/secrets.conf`, `ntfy_channel` è il canale da seguire nell'app [ntfy](https://ntfy.sh). Gli avvisi sono frasi fisse, senza nomi di archivi.
- **Connessioni in arrivo:** vedi [Farsi raggiungere da fuori](docs/it/network.md#farsi-raggiungere-da-fuori).

## Come funziona

<picture><source media="(prefers-color-scheme: dark)" srcset="images/it/how-dark.svg"><img src="images/it/how.svg" alt="Cinque passi: legge, sceglie, propone, custodisce, lascia"></picture>

1. **Legge.** Ogni 6 ore controlla quante copie complete ha ogni torrent delle fonti accese.
2. **Sceglie.** Un torrent è raro se ha da 1 a 3 copie complete. Deve restare raro per almeno 3 letture su circa 24 ore: un calo di un momento non basta.
3. **Propone.** Mostra le proposte che entrano nello spazio concesso e aspetta il tuo sì. Con **Fai da solo** decide lui.
4. **Custodisce.** Scarica e condivide. Ogni 30 giorni rilegge i file, per controllare che siano intatti.
5. **Lascia.** Dopo almeno 14 giorni di custodia, e 7 giorni di fila con altre 5 copie complete, propone di togliere l'archivio. Se torna raro, lo ripropone con le regole del punto 2. Se l'hai tolto tu, resta fuori.

Questi numeri sono quelli di partenza e si cambiano dalla pagina.

### Cosa prende prima

Si sceglie dalla pagina, anche fonte per fonte:

- **Misto** (di partenza): a turno un archivio scelto a mano, uno utile alla ricerca e uno raro. Anche da dove si comincia è sorteggiato.
- **Difficili da rifare**: prima gli archivi scelti a mano, poi i più rari.
- **Più rari**: prima i torrent con una sola copia. Tra questi si tira a sorte, e chi ha più persone in attesa esce più spesso.
- **Più richiesti:** più spesso chi ha più persone in attesa, anche se ha due o tre copie.
- **Prima i più piccoli:** per tenere più archivi possibile nello spazio che hai.
- **Più utili per GB:** conta quanto spazio costa ogni salvataggio. Un archivio da 5 GB passa davanti a uno da 60 GB con le stesse copie.
- **Utili alla ricerca:** prima i dati la cui pubblicazione è più citata da altre ricerche, poi i più rari. Il numero si conosce per pochi archivi: solo quelli che sulla pagina indicano una pubblicazione.

Ogni Lastcopy ha il suo sorteggio, così tanti Lastcopy salvano archivi diversi.

### Quanto condivide

<picture><source media="(prefers-color-scheme: dark)" srcset="images/it/life-dark.svg"><img src="images/it/life.svg" alt="La vita di un archivio, giorno per giorno: poche copie, il tuo OK, la tua copia, poi altre cinque e propone di lasciare"></picture>

- **Finché servono** (di partenza): fino a quando l'archivio è al sicuro, come al punto 5.
- **Per sempre:** non propone mai di lasciarlo.
- **Fino a un obiettivo:** fino a ridare un certo numero di volte il suo peso. In partenza tiene comunque gli archivi ancora rari.

### Come custodisce

- È più veloce di notte e più lento di giorno.
- Il primo controllo è un giorno dopo il download. I controlli si fanno di notte, un archivio alla volta.
- Se un file è rovinato, ti avvisa e lo riscarica.
- Se un download non avanza per 7 giorni, rinuncia e lo spazio passa a un altro archivio.

### Come lascia

- Le copie devono essere confermate da almeno due tracker, o dall'unico che risponde: uno solo può gonfiare il numero.
- Se nessuno risponde, l'archivio resta.
- A ogni lettura tira a sorte, così tanti Lastcopy non escono insieme.
- Di solito servono pochi giorni, o qualche settimana se le copie sono appena sufficienti.

### Quando ti avvisa

La pagina mostra sempre lo stato. Sul telefono arriva un avviso se:

- c'è una proposta o una scelta da guardare;
- il disco non risponde, ha segnato errori o è quasi pieno;
- ci sono file rovinati;
- il download è fermo, SciOp non risponde da un giorno, o lo storico non viene copiato da tre giorni.

## Le fonti

Lastcopy legge 7 siti. Ogni sito è diviso in **fonti**: una fonte è una raccolta di torrent, per esempio "Dati NASA" o "Partite di scacchi, atomic". Si accendono e si spengono le fonti, non i siti interi.

| Sito | Cosa contiene |
|---|---|
| [SciOp](https://sciop.net) | Dati pubblici e scientifici a rischio |
| [Academic Torrents](https://academictorrents.com) | Raccolte di dati per la ricerca e corsi |
| [LinuxTracker](https://linuxtracker.org) | Sistemi operativi liberi |
| [Arch Linux](https://archlinux.org/releng/releases/) | Versioni di Arch Linux |
| [Lichess](https://database.lichess.org) | Partite di scacchi |
| [OpenFace](https://openface.co) | Modelli di intelligenza artificiale |
| [Wikimedia](https://meta.wikimedia.org/wiki/Data_dump_torrents) | Vecchie copie di Wikipedia |

A dicembre 2026 i 7 siti hanno in tutto circa 820 fonti. Si cercano per parola, argomento o sito, e si accendono una per una. Per SciOp e Academic Torrents si può anche incollare il link di una raccolta.

**Aggiungi solo contenuti che hai il diritto di condividere.** Lastcopy non può controllarlo, e chi condivide un torrent ne risponde.

<picture><source media="(prefers-color-scheme: dark)" srcset="images/it/sources-dark.png"><img src="images/it/sources.png" alt="La ricerca &quot;clima&quot; tra le fonti, con i filtri per argomento"></picture>

## La pagina

In alto, il titolo dice quanti archivi sono completi e cosa aspetta una tua risposta. Quando lo spazio di Lastcopy è pieno lo dice, perché finché non c'è posto non arrivano nuove proposte. Se un archivio raro non ci sta, dice quanto spazio serve. Se è pieno il disco stesso, ti mostra il più al sicuro tra quelli che tieni, e decidi tu.

Sotto ci sono tre elenchi:

- **Sul disco:** quello che hai già, sempre in vista.
- **Da approvare:** le proposte che aspettano il tuo sì.
- **In coda:** quello che sta scaricando o aspetta il suo turno. Parte chiusa, e dice perché aspetta anche senza aprirla.

Ogni elenco mostra 10 righe, poi "Mostra 10 in più". Con **Righe per elenco** scegli da 5 a 100, e il browser se lo ricorda.

Premi un archivio per vedere cosa c'è dentro: quanti file, di che tipo, e i più grandi. Se non ce l'hai ancora, Lastcopy lo chiede al sito da cui arriva. Con i link magnet l'elenco c'è solo dopo l'inizio del download. Ci sono anche il link alla sua pagina originale e, per gli archivi che tieni, come sono cambiate nel tempo le copie e le persone collegate.

Più in basso trovi le fonti, i file che hai già, le regole, lo spazio e l'attività.

### Lingue

La pagina è in italiano, inglese, cinese e russo. La lingua si sceglie in alto, e ogni browser ricorda la sua. Gli avvisi sul telefono hanno una scelta a parte, **Lingua degli avvisi**, e partono in inglese. I messaggi nel terminale sono in italiano se il sistema è in italiano, altrimenti in inglese. I nomi degli archivi non sono tradotti.

Le traduzioni inglese, cinese e russa sono fatte con l'aiuto dell'intelligenza artificiale: se una frase suona male, correggila in `languages.json`. Per aggiungere una lingua serve una colonna in più in quel file, e una voce in `language.js`, in `languages.py` e nella scelta degli avvisi in `page.html`.

### File che hai già

Forse l'archivio raro è già su uno dei tuoi dischi. In **File che hai già**, in fondo alla pagina, premi Cerca accanto a un disco. Lastcopy cerca file e cartelle che pesano esattamente quanto un torrent raro, ne confronta il contenuto e mostra quelli giusti. Per ognuno scegli tu:

- **Usa da qui:** niente viene spostato e non occupa altro spazio, ma il disco deve restare collegato.
- **Copia su Lastcopy:** copia l'archivio sul suo disco e controlla ogni file. Poi puoi staccare il disco, o cancellare l'originale.

Se il disco è collegato al computer, usa **Scegli una cartella**: il confronto avviene nel browser, che invia solo gli archivi scelti da te. I nomi dei tuoi file non lasciano mai il computer.

I tuoi file vengono solo letti. Prima di condividere, tutto viene confrontato con il torrent, e ciò che non è identico viene scartato. La ricerca riguarda solo le fonti che hai acceso.

Un disco USB collegato al Raspberry viene montato da solo, in sola lettura, a meno che qualcos'altro non lo usi già. Funziona con ext4, exFAT, FAT, NTFS, XFS, Btrfs e HFS+. Un disco del Mac in APFS va collegato al Mac: poi usa Scegli una cartella.

### Adotta un archivio

La pagina `/adopt` fa tre domande (cosa ti interessa, quanto spazio hai, come vuoi aiutare) e propone fino a tre archivi. Chi non ha Lastcopy può aprire il sito originale e condividere il torrent con un programma qualsiasi.

<picture><source media="(prefers-color-scheme: dark)" srcset="images/it/adopt-dark.png"><img src="images/it/adopt.png" alt="Il risultato del test: tre archivi proposti"></picture>

## Altra documentazione

- [Rete e VPN](docs/it/network.md): farsi raggiungere da fuori, usare una VPN
- [Configurazione e copie](docs/it/configuration.md): il file delle impostazioni, ripristinare la cronologia
- [Com'è fatto](docs/it/how-it-is-built.md): cosa fa ogni file, le prove

## Se qualcosa non va

- **La pagina non si apre:** `systemctl status lastcopy`, poi `journalctl -u lastcopy -n 30`.
- **"Download spento":** `systemctl status lastcopy-download`. Se usi la VPN, controlla anche `systemctl status wg-quick@wg-vpn`.
- **"Il disco non risponde":** `journalctl -u lastcopy -n 30` dice perché: staccato, non montato o in sola lettura. Riattaccato e montato il disco, Lastcopy riparte da solo.
- **"Il disco ha segnato degli errori":** salva ciò che ti serve, poi controlla il disco da smontato con `fsck`.
- **È andata via la corrente:** non devi fare niente. Lo storico resta integro, un torrent che Transmission ha dimenticato viene rimesso, e gli ultimi pezzi scaricati vengono riletti il giorno dopo la fine del download.
- **Avvisi appena installato:** `systemctl status lastcopy-download` può dire che manca `queue.json`. Al primo avvio è normale.
- **Nessuna proposta:** è normale nel primo giorno. Dopo, guarda il titolo: se lo spazio è pieno, lo dice. Altrimenti può darsi che le tue fonti ora non abbiano archivi rari: accendine altre.
- **Un archivio resta allo 0%:** i siti possono contare copie su computer che ora sono spenti. Non devi fare niente: Lastcopy continua a provare, e rinuncia dopo 7 giorni senza progressi. Lo trovi in **Rinunciati**, da dove puoi rimetterlo.
- **Centinaia di archivi approvati insieme:** partono uno alla volta, ad almeno 2 secondi l'uno dall'altro: per 330 servono circa 11 minuti. Se un sito rifiuta (errore 429), Lastcopy aspetta quanto chiede, e ogni volta di più. Gli altri siti vanno avanti.

Se segnali un problema, scrivi la versione: `journalctl -u lastcopy | grep "Lastcopy [0-9]" | tail -1`.

## Sicurezza

- **Senza VPN, in partenza.** Come con ogni torrent, chi partecipa vede il tuo indirizzo IP. Si può [usare una VPN](docs/it/network.md#usare-una-vpn).
- La pagina risponde solo alla rete di casa. Guardare è libero, ma ogni modifica chiede la password, e così i percorsi dei tuoi file e l'indirizzo del tuo programma torrent.
- La pagina usa HTTP, non HTTPS: non esporla su internet.
- I due servizi possono scrivere solo nella cartella `lastcopy` del disco. I dischi USB che Lastcopy monta da solo sono in sola lettura per tutti.
- Una volta al giorno legge da GitHub liste più nuove: fonti consigliate, argomenti e citazioni. Non manda niente su di te, e si può [spegnere](docs/it/configuration.md).
- Password e chiavi stanno solo in `/etc/lastcopy/secrets.conf`, fuori dalla repo.

## Disinstallazione

```sh
sudo sh /opt/lastcopy/uninstall.sh
```

Toglie programma, configurazione e storico. I file scaricati restano nella cartella `lastcopy` del disco, le copie dello storico in `lastcopy-backups`. Se il pacchetto `transmission-daemon` l'ha installato lo script, resta, bloccato: per usarlo tu, `sudo systemctl unmask transmission-daemon`.

## Cosa verrà dopo

Le idee per le prossime versioni sono nella [roadmap](ROADMAP.md), in inglese. Se lavori con dati di ricerca, il tuo parere è il più utile.

## Fatto con l'AI

Il codice, le prove, le traduzioni e questo file sono scritti con Claude, un'AI di Anthropic. Io decido cosa fa e come, e lo tengo acceso in casa sul mio Raspberry Pi. Cosa è stato controllato è scritto qui: le [prove](docs/it/how-it-is-built.md#prove), i tentativi in macchine virtuali e in Docker, e un Raspberry Pi. Nessun altro programmatore ha ancora riletto il codice: se lo fai, [dimmi cosa trovi](https://github.com/thousandflowers/lastcopy/issues).

Lastcopy in sé non usa AI: sceglie con regole fisse e un sorteggio, e non manda niente a nessun servizio di AI.

## Licenza

[GPL-3.0](LICENSE): puoi usarlo, modificarlo e ridistribuirlo. Se distribuisci una versione modificata, devi darne il codice con la stessa licenza. Il carattere della pagina è [Schibsted Grotesk](https://github.com/schibsted/schibsted-grotesk), con licenza [OFL 1.1](font-license.txt).
